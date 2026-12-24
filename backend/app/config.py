import json
import os
from pathlib import Path

from .ai_client import Endpoint

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


def _flag(name: str, default: str = "true") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _json(name: str) -> dict:
    try:
        value = json.loads(_env(name, "{}"))
    except ValueError as exc:
        raise RuntimeError(f"{name}: неверный JSON в .env") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{name}: нужен JSON-объект")
    return value


def _url(value: str) -> str:
    """Принимаем и базовый адрес, и полный путь метода."""
    value = value.rstrip("/")
    for tail in ("/chat/completions", "/images/generations"):
        value = value.removesuffix(tail)
    return value


LLM_PROVIDER = _env("LLM_PROVIDER", "openai").lower()   # "mock" — без обращений к API

def _endpoint(name, prefix, timeout, fallback=None):
    url, key, model = _url(_env(f"{prefix}_BASE_URL")), _env(f"{prefix}_API_KEY"), _env(f"{prefix}_MODEL")
    headers = {}
    if not url and fallback and model:      # один провайдер на текст и картинки
        url, key, headers = fallback.base_url, key or fallback.api_key, dict(fallback.headers)
    headers.update({k: str(v) for k, v in _json(f"{prefix}_HEADERS").items()})
    return Endpoint(name, url, key, model, int(_env(f"{prefix}_TIMEOUT", str(timeout))),
                    headers, _json(f"{prefix}_EXTRA_BODY"), _flag(f"{prefix}_NO_KEY", "false"))


TEXT = _endpoint("текст", "TEXT", 90)
IMAGE = _endpoint("картинки", "IMAGE", 120, fallback=TEXT)
TEXT_MAX_TOKENS = int(_env("TEXT_MAX_TOKENS", "6000"))
# "images" — /images/generations, "chat" — картинка в ответе /chat/completions
IMAGE_API = _env("IMAGE_API", "images").lower()
# Допустимые размеры у модели картинок; "none" — не отправлять size вообще
IMAGE_SIZES = [tuple(map(int, s.strip().split("x")))
               for s in _env("IMAGE_SIZES", "1536x1024,1024x1536,1024x1024").split(",")
               if s.strip().lower() != "none"]
IMAGE_PROMPT_MAX = int(_env("IMAGE_PROMPT_MAX", "500"))

ENABLE_IMAGES = _flag("ENABLE_IMAGES")
ENABLE_PDF = _flag("ENABLE_PDF")
SOFFICE_PATH = os.getenv("SOFFICE_PATH", "").strip().strip('"')
PDF_TIMEOUT = int(os.getenv("PDF_TIMEOUT") or 120)
PDF_PARALLEL = int(os.getenv("PDF_PARALLEL") or 2)

# Хранилище держим вне папки фронтенда (иначе Live Server перезагрузит страницу во время запроса)
STORAGE_DIR = Path(os.getenv("STORAGE_DIR") or BASE_DIR / "storage")
FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR") or BASE_DIR.parent / "frontend")

MAX_TEMPLATE_BYTES = 50 * 1024 * 1024
MAX_UNZIPPED_BYTES = 500 * 1024 * 1024
MAX_TEMPLATE_SLIDES = 100  # защита от слишком тяжёлых файлов
MAX_SLIDES = 12            # предел генерации в любом режиме, совпадает с формой
MAX_PROMPT_CHARS = 12000
MAX_IMAGES = 6
FILE_TTL_SECONDS = 24 * 3600