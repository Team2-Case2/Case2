"""HTTP-клиент для любого OpenAI-совместимого API: повторы, разбор ошибок, отличия провайдеров."""
import logging
import random
import threading
import time
from dataclasses import dataclass, field

import httpx

from .errors import ServiceError

log = logging.getLogger(__name__)
MAX_WAIT = 30          # дольше пользователь ждать не станет
# Необязательные параметры: если провайдер их отвергает, убираем и запоминаем
OPTIONAL = ("response_format", "temperature", "size")
_unsupported: dict = {}
_lock = threading.Lock()


@dataclass(frozen=True)
class Endpoint:
    name: str                       # "текст" | "картинки"
    base_url: str
    api_key: str
    model: str
    timeout: int
    headers: dict = field(default_factory=dict, hash=False)
    extra: dict = field(default_factory=dict, hash=False)   # доп. поля тела запроса
    keyless: bool = False           # локальные серверы (Ollama, vLLM) без ключа

    def problem(self) -> str | None:
        """Чего не хватает в настройках (None — всё в порядке)."""
        prefix = "TEXT" if self.name == "текст" else "IMAGE"
        if not self.base_url.startswith(("http://", "https://")):
            return f"не задан или неверен {prefix}_BASE_URL"
        if not self.model:
            return f"не задана {prefix}_MODEL"
        if not self.api_key and not self.keyless:
            return f"не задан {prefix}_API_KEY"
        if not all(v.isascii() for v in (self.api_key, *self.headers.values())):
            return f"в {prefix}_API_KEY или заголовках есть не латинские символы"
        return None


class APIError(ServiceError):
    """fatal=True: повторять такой же запрос бессмысленно (ключ, модель, баланс)."""

    def __init__(self, message, fatal=False):
        super().__init__(message)
        self.fatal = fatal


def _error_text(resp) -> str:
    try:
        body = resp.json()
        err = body.get("error", body)
        if isinstance(err, dict):
            return " ".join(str(err.get(k) or "") for k in ("code", "type", "param", "message", "detail")).strip() or str(body)
        return str(err)
    except (ValueError, AttributeError):
        return resp.text


def _adapt(payload: dict, detail: str) -> str | None:
    """Подстраивает запрос под провайдера по тексту ошибки 400/422. Возвращает имя изменённого поля."""
    low = detail.lower()
    if "max_tokens" in payload and "max_completion_tokens" in low:
        payload["max_completion_tokens"] = payload.pop("max_tokens")
        return "max_tokens"
    for name in OPTIONAL:
        aliases = (name, "json_object") if name == "response_format" else (name,)
        if name in payload and any(a in low for a in aliases):
            del payload[name]
            return name
    return None


def _wait(attempt, resp=None):
    try:
        delay = float(resp.headers["retry-after"])
    except (AttributeError, KeyError, ValueError):
        delay = 2 ** attempt + random.random()
    time.sleep(min(max(delay, 0), MAX_WAIT))


def post(ep: Endpoint, path: str, payload: dict, attempts: int = 3, paid_once: bool = False) -> dict:
    """POST {base_url}{path}. paid_once: не повторять, если сервер уже мог начать платную работу."""
    problem = ep.problem()
    if problem:
        raise APIError(f"Сервис ИИ ({ep.name}) не настроен: {problem}.", fatal=True)

    payload = {**payload, **ep.extra}
    cache_key = (ep.base_url, ep.model, path)
    with _lock:
        known = set(_unsupported.get(cache_key, ()))
    if "max_tokens" in known and "max_tokens" in payload:
        payload["max_completion_tokens"] = payload.pop("max_tokens")
    for name in known - {"max_tokens"}:
        payload.pop(name, None)

    headers = {"Authorization": f"Bearer {ep.api_key}", **ep.headers} if ep.api_key else dict(ep.headers)
    attempt, reason = 0, ""
    while attempt < attempts:
        try:
            resp = httpx.post(ep.base_url + path, json=payload, headers=headers, timeout=ep.timeout)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            reason, retry, resp = "нет соединения с сервером", True, None
            log.warning("%s: %s", ep.name, exc)
        except httpx.TimeoutException:
            reason, retry, resp = "сервер не ответил вовремя", not paid_once, None
        except (httpx.UnsupportedProtocol, httpx.InvalidURL) as exc:
            raise APIError(f"Неверный адрес сервиса ИИ ({ep.name}).", fatal=True) from exc
        except httpx.HTTPError as exc:
            reason, retry, resp = "ошибка сети", not paid_once, None
            log.warning("%s: %s", ep.name, exc)
        else:
            code = resp.status_code
            if code == 200:
                try:
                    data = resp.json()
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    raise APIError(f"Сервис ИИ ({ep.name}) прислал не JSON. Проверьте BASE_URL.", fatal=True)
                if data.get("error"):               # некоторые прокси кладут ошибку в ответ 200
                    log.error("%s: %s", ep.name, str(data["error"])[:500])
                    raise APIError(f"Сервис ИИ ({ep.name}) вернул ошибку.")
                return data

            detail = _error_text(resp)[:500]
            if ep.api_key:
                detail = detail.replace(ep.api_key, "***")
            log.warning("%s: HTTP %s: %s", ep.name, code, detail)   # подробности только в лог
            low = detail.lower()

            if code in (400, 422):
                changed = _adapt(payload, detail)
                if changed:
                    with _lock:
                        _unsupported.setdefault(cache_key, set()).add(changed)
                    continue                        # попытку не тратим; полей конечное число
                if any(w in low for w in ("content_policy", "content_filter", "moderation", "safety")):
                    raise APIError("Модель отклонила запрос по правилам безопасности. Переформулируйте тему.")
                if "context_length" in low or "context length" in low:
                    raise APIError("Запрос слишком длинный для модели. Сократите промпт или число слайдов.")
                raise APIError(f"Сервис ИИ ({ep.name}) не принял запрос (HTTP {code}).")
            if code == 401:
                raise APIError(f"Неверный API-ключ ({ep.name}).", fatal=True)
            if code == 402 or "insufficient_quota" in low:
                raise APIError(f"Закончился баланс или квота ({ep.name}).", fatal=True)
            if code == 403:
                raise APIError(f"Доступ запрещён ({ep.name}): проверьте права ключа и регион.", fatal=True)
            if code == 404 or 300 <= code < 400:
                raise APIError(f"Не найдены адрес или модель ({ep.name}). Проверьте BASE_URL и MODEL.", fatal=True)
            if code == 413:
                raise APIError(f"Запрос слишком большой ({ep.name}).")

            busy = code == 429
            reason = "превышен лимит запросов" if busy else f"ошибка сервера HTTP {code}"
            retry = busy or (not paid_once and (code >= 500 or code in (408, 409)))

        attempt += 1
        if not retry:
            break
        if attempt < attempts:
            _wait(attempt - 1, resp)
    raise APIError(f"Сервис ИИ ({ep.name}) недоступен: {reason}. Повторите позже.")
