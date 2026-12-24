"""Картинки через OpenAI-совместимый Images API. Ошибка картинки не ломает презентацию."""
import base64
import io
import logging
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
from PIL import Image

from . import ai_client, config

log = logging.getLogger(__name__)
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def _size(width: int, height: int) -> str | None:
    """Ближайший по пропорциям размер из разрешённых."""
    if not config.IMAGE_SIZES:
        return None
    ratio = max(1, width) / max(1, height)
    w, h = min(config.IMAGE_SIZES, key=lambda s: abs(math.log(s[0] / s[1] / ratio)))
    return f"{w}x{h}"


def _download(url: str) -> bytes:
    """Картинка по ссылке. Ключ API на этот адрес не передаётся."""
    if url.startswith("data:"):
        return base64.b64decode(url.split(",", 1)[1])
    if not url.startswith(("https://", "http://")):
        raise ValueError("неподдерживаемая ссылка")
    data = bytearray()
    with httpx.stream("GET", url, timeout=60, follow_redirects=True) as resp:
        resp.raise_for_status()
        for chunk in resp.iter_bytes():
            data += chunk
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError("картинка слишком большая")
    return bytes(data)


def _normalize(data: bytes) -> bytes:
    """Проверяет, что это картинка; WebP и прочее переводит в PNG (python-pptx их не вставит)."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        if img.format in ("PNG", "JPEG"):
            return data
        out = io.BytesIO()
        img.convert("RGBA").save(out, "PNG")
        return out.getvalue()


def _chat_url(message: dict) -> str:
    """Ссылка на картинку из ответа chat/completions (провайдеры кладут её по-разному)."""
    content = message.get("content")
    parts = list(message.get("images") or [])
    if isinstance(content, list):
        parts += content
    for part in parts:
        if isinstance(part, dict):
            image = part.get("image_url")
            url = image.get("url") if isinstance(image, dict) else image or part.get("url")
            if url:
                return url
    if isinstance(content, str):          # data URL или markdown-ссылка прямо в тексте
        found = re.search(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]+", content)
        if found:
            return found[0]
        found = re.search(r"!\[[^\]]*\]\((https?://[^\s)]+)\)", content)
        if found:
            return found[1]
    raise ValueError(f"в ответе нет картинки, поля message: {list(message)}")


def _generate_chat(prompt: str, width: int, height: int) -> bytes:
    shape = "горизонтальная" if width > height else "вертикальная" if height > width else "квадратная"
    payload = {"model": config.IMAGE.model, "modalities": ["text", "image"],
               "messages": [{"role": "user", "content":
                             f"Нарисуй картинку ({shape}), без надписей и текста: {prompt}"}]}
    data = ai_client.post(config.IMAGE, "/chat/completions", payload, paid_once=True)
    return _normalize(_download(_chat_url(data["choices"][0]["message"])))


def generate_image(prompt: str, width: int, height: int) -> bytes:
    if config.IMAGE_API == "chat":
        return _generate_chat(prompt[:config.IMAGE_PROMPT_MAX], width, height)
    payload = {"model": config.IMAGE.model,
               "prompt": f"Без надписей и текста. {prompt}"[:config.IMAGE_PROMPT_MAX]}
    size = _size(width, height)
    if size:
        payload["size"] = size
    # response_format не отправляем: часть моделей его отвергает; читаем и b64_json, и url
    data = ai_client.post(config.IMAGE, "/images/generations", payload, paid_once=True)
    item = data["data"][0]
    raw = base64.b64decode(item["b64_json"]) if item.get("b64_json") else _download(item["url"])
    return _normalize(raw)


def generate_many(requests: list) -> tuple[list, str | None]:
    """(картинки или None по порядку, причина общего отказа или None)."""
    stop, reason = threading.Event(), []

    def one(request):
        if stop.is_set():
            return None
        try:
            return generate_image(*request)
        except ai_client.APIError as exc:
            log.warning("Генерация картинки: %s", exc)
            if exc.fatal:               # ключ, модель, баланс: остальные не запрашиваем
                reason.append(str(exc))
                stop.set()
        except Exception as exc:
            log.warning("Генерация картинки: %r", exc)
        return None

    with ThreadPoolExecutor(max_workers=3) as pool:
        pictures = list(pool.map(one, requests))
    return pictures, reason[0] if reason else None
