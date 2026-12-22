"""Картинки через Images API (Alice AI ART). Ошибка картинки не ломает презентацию."""
import base64
import logging
from concurrent.futures import ThreadPoolExecutor

from . import config
from .llm import yandex_post

log = logging.getLogger(__name__)


def generate_image(prompt: str, width: int, height: int) -> bytes | None:
    ratio = width / max(1, height)
    size = "1536x1024" if ratio > 1.2 else "1024x1536" if ratio < 0.83 else "1024x1024"
    try:
        data = yandex_post(config.IMAGE_URL, {
            "model": f"art://{config.FOLDER_ID}/{config.IMAGE_MODEL}",
            "prompt": f"Без надписей и текста. {prompt}"[:500],
            "size": size,
        }, timeout=120, attempts=1)          # повтор после таймаута мог бы оплатить картинку дважды
        return base64.b64decode(data["data"][0]["b64_json"])
    except Exception as exc:
        log.warning("Генерация картинки: %s", exc)
    return None


def generate_many(requests: list) -> list:
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(lambda r: generate_image(*r), requests))
