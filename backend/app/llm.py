"""Текстовая модель: сначала общий план, затем тексты блоков порциями."""
import json
import logging
import re
from datetime import date

from . import ai_client, config
from .errors import ServiceError

log = logging.getLogger(__name__)

SYSTEM = (
    "Ты составляешь презентации. Пиши на языке запроса пользователя (по умолчанию на русском), "
    "конкретно и без выдуманной статистики. Строго соблюдай max_chars и max_lines: лучше короче. "
    "Строки списка разделяй \\n, без маркеров. original — это старый текст шаблона: "
    "он показывает только роль и объём блока, его тему не используй. "
    "Не выдумывай даты, годы, имена и названия организаций. "
    "Соседние однотипные блоки (колонки, карточки) делай близкими по объёму. "
    "Не повторяй заголовок слайда в других блоках. Отвечай только JSON без пояснений."
)


def _content(choice) -> str:
    content = (choice.get("message") or {}).get("content")
    if isinstance(content, list):               # часть провайдеров отдаёт список блоков
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def _parse(raw: str) -> dict | None:
    """Достаёт JSON со slides из ответа с пояснениями, ```-блоками или <think>."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", raw):
        try:
            value, _ = decoder.raw_decode(raw, match.start())
        except (ValueError, RecursionError):
            continue
        if isinstance(value, dict) and isinstance(value.get("slides"), list):
            return value
    return None


def _ask(task: dict) -> dict:
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(task, ensure_ascii=False)}]
    truncated = False
    for _ in range(2):
        data = ai_client.post(config.TEXT, "/chat/completions", {
            "model": config.TEXT.model, "messages": messages, "temperature": 0.4,
            "max_tokens": config.TEXT_MAX_TOKENS, "response_format": {"type": "json_object"},
        })
        try:
            choice = data["choices"][0]
            finish = choice.get("finish_reason")
            refused = finish == "content_filter" or (choice.get("message") or {}).get("refusal")
            raw = _content(choice)
        except (KeyError, IndexError, TypeError, AttributeError):
            log.warning("Неожиданный ответ: %s", str(data)[:500])
            continue
        if refused:
            raise ServiceError("Модель отказалась отвечать на этот запрос. Переформулируйте тему.")
        result = _parse(raw)
        if result:
            return result
        truncated = finish == "length"
        log.warning("Неверный формат (finish_reason=%s): %s", finish, raw[:300])
    if truncated:
        raise ServiceError("Ответ модели обрезан по длине. Увеличьте TEXT_MAX_TOKENS.")
    raise ServiceError("Модель вернула ответ в неверном формате. Попробуйте ещё раз.")


def _by_number(result):
    return {int(s["n"]): s for s in result["slides"]
            if isinstance(s, dict) and str(s.get("n", "")).isdigit()}


def _slots(answer):
    """Модель может вернуть slots словарём или списком [{id, text}]."""
    raw = answer.get("slots")
    if isinstance(raw, list):
        raw = {str(x.get("id")): x.get("text", "") for x in raw if isinstance(x, dict)}
    if not isinstance(raw, dict):
        return {}
    return {k: "\n".join(map(str, v)) if isinstance(v, list) else str(v or "").strip()
            for k, v in raw.items()}


def _bad(block, text):
    return not text or len(text) > block["max_chars"] * 1.15


def _repair(base, outline, spec, result):
    """До трёх дозапросов только по пустым или слишком длинным блокам."""
    for attempt in range(3):
        todo = []
        for s in spec:
            done = result[s["n"]]["slots"]
            blocks = [b for b in s["slots"] if _bad(b, done.get(b["id"], ""))]
            if blocks:
                todo.append({**s, "slots": blocks})
        if not todo:
            return
        for start in range(0, len(todo), 3):
            chunk = todo[start:start + 3]
            answer = _by_number(_ask({
                **base,
                "task": "Эти блоки остались пустыми или текст не помещается. Заполни КАЖДЫЙ, "
                        "законченной фразой без многоточий, строго не длиннее max_chars.",
                "plan": list(outline.values()),
                "slides": chunk,
                "answer_format": {"slides": [{"n": 1, "slots": {"id блока": "текст"}}]},
            }))
            for s in chunk:
                new = _slots(answer.get(s["n"], {}))
                for b in s["slots"]:
                    text = new.get(b["id"], "")
                    old = result[s["n"]]["slots"].get(b["id"], "")
                    if text and (not old or len(text) < len(old)):
                        result[s["n"]]["slots"][b["id"]] = text
    for s in spec:
        if any(not result[s["n"]]["slots"].get(b["id"]) for b in s["slots"]):
            raise ServiceError(f"Модель не заполнила все блоки слайда {s['n']}. Повторите генерацию.")


def suggest_count(title: str, wishes: str) -> int:
    """Режим «Автоматическая генерация»: модель сама решает, сколько нужно слайдов."""
    limit = config.MAX_SLIDES
    if config.LLM_PROVIDER == "mock":
        return min(5, limit)
    result = _ask({
        "title": title, "wishes": wishes,
        "task": f"Реши, сколько слайдов нужно для этой темы, и перечисли их. От 1 до {limit}, "
                "считая титульный и выводы. Число зависит от объёма и сложности материала: "
                "короткой теме хватит нескольких слайдов, подробной нужно больше. "
                "Один слайд — одна мысль, не добавляй слайды ради количества.",
        "answer_format": {"slides": [{"n": 1, "heading": "..."}]},
    })
    count = sum(isinstance(s, dict) for s in result["slides"])
    if not count:
        raise ServiceError("Модель не смогла определить число слайдов. Попробуйте ещё раз.")
    return min(count, limit)


def generate(title: str, wishes: str, spec: list) -> dict:
    """spec: [{n, role, slots:[...], need_image}] -> {n: {heading, thesis, slots, image_prompt}}"""
    if config.LLM_PROVIDER == "mock":
        return {s["n"]: {"heading": f"{title}: часть {s['n']}", "thesis": wishes[:200] or title,
                         "image_prompt": title,
                         "slots": {b["id"]: f"Тестовый текст про {title}" for b in s["slots"]}}
                for s in spec}

    base = {"title": title, "wishes": wishes, "today": date.today().isoformat()}
    outline = _by_number(_ask({
        **base,
        "task": "Составь связный план. Роли: title — титульный; content — основная часть; "
                "conclusion — выводы; agenda — содержание: пункты это названия следующих слайдов; single — название и всё содержание на одном слайде. "
                "heading — короткий заголовок до 50 символов, не предложение.",
        "slides": [{"n": s["n"], "role": s["role"]} for s in spec],
        "answer_format": {"slides": [{"n": 1, "heading": "...", "thesis": "..."}]},
    }))
    result = {}
    for start in range(0, len(spec), 3):
        chunk = spec[start:start + 3]
        filled = _by_number(_ask({
            **base,
            "task": "Заполни все блоки перечисленных слайдов по плану. На слайде agenda перечисли разделы из плана. Если need_image, дай "
                    "image_prompt: что нарисовать, без текста на картинке.",
            "plan": list(outline.values()),
            "slides": chunk,
            "answer_format": {"slides": [{"n": 1, "slots": {"id блока": "текст"}, "image_prompt": "..."}]},
        }))
        for s in chunk:
            merged = {**outline.get(s["n"], {}), **filled.get(s["n"], {})}
            merged["slots"] = _slots(merged)
            result[s["n"]] = merged
    # заголовки берём из плана или от пользователя, поэтому их не переспрашиваем
    body = [{**s, "slots": [b for b in s["slots"] if b["type"] != "title"]} for s in spec]
    _repair(base, outline, body, result)
    return result