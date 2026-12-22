import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


def _flag(name: str, default: str = "true") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


API_KEY = os.getenv("YANDEX_API_KEY", "")
FOLDER_ID = os.getenv("YANDEX_FOLDER_ID", "")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "yandex").lower()
GPT_MODEL = os.getenv("YANDEX_GPT_MODEL", "yandexgpt-5.1")
IMAGE_MODEL = os.getenv("YANDEX_IMAGE_MODEL", "aliceai-image-art-3.0")
GPT_URL = os.getenv("YANDEX_GPT_URL", "https://ai.api.cloud.yandex.net/foundationModels/v1/completion")
IMAGE_URL = os.getenv("YANDEX_IMAGE_URL", "https://ai.api.cloud.yandex.net/v1/images/generations")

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