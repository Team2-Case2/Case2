import io
import logging
import re
import shutil
import time
import uuid

from docx import Document
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import config, generator, pdf
from .errors import ServiceError, UserError

log = logging.getLogger("app")
MEDIA_TYPES = {".pdf": "application/pdf",   # в Windows тип .pptx часто не определяется сам
               ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
app = FastAPI(title="Генератор презентаций")
# "*" нужен, если фронтенд открыт как file://. Перед публикацией в интернет ограничьте.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])


def read_prompt_file(upload: UploadFile) -> str:
    name = (upload.filename or "").lower()
    data = upload.file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise UserError("Файл с промптом больше 2 МБ.")
    if name.endswith(".docx"):
        try:
            return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
        except Exception as exc:
            raise UserError("Не удалось прочитать .docx с промптом.") from exc
    if name.endswith(".txt"):
        for encoding in ("utf-8-sig", "cp1251"):   # Блокнот в Windows часто даёт cp1251
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    raise UserError("Промпт можно загрузить только в формате .txt или .docx.")


def cleanup():
    if config.STORAGE_DIR.exists():
        for path in config.STORAGE_DIR.iterdir():
            if path.is_dir() and time.time() - path.stat().st_mtime > config.FILE_TTL_SECONDS:
                shutil.rmtree(path, ignore_errors=True)


# Обычный def: FastAPI выполнит долгую работу в пуле потоков
@app.post("/upload")
def upload(title: str = Form(...), template: UploadFile = File(...), text: str = Form(""),
           slides: str = Form(""), prompt_file: UploadFile | None = File(None)):
    try:
        title = " ".join(title.split())
        if not title or len(title) > 120:
            raise UserError("Название обязательно и не длиннее 120 символов.")
        if not (template.filename or "").lower().endswith(".pptx"):
            raise UserError("Шаблон должен быть в формате .pptx.")
        count = None
        if slides.strip().lower() not in ("", "auto"):
            if not slides.strip().isdecimal() or not 1 <= int(slides) <= config.MAX_SLIDES:
                raise UserError(f"Количество слайдов: от 1 до {config.MAX_SLIDES}.")
            count = int(slides)
        wishes = text.strip()
        if prompt_file and prompt_file.filename:
            wishes = f"{wishes}\n{read_prompt_file(prompt_file)}".strip()
        if len(wishes) > config.MAX_PROMPT_CHARS:
            raise UserError(f"Промпт длиннее {config.MAX_PROMPT_CHARS} символов.")

        data = template.file.read(config.MAX_TEMPLATE_BYTES + 1)
        result, total, warnings = generator.build(data, title, wishes, count)
    except UserError as exc:
        raise HTTPException(400, str(exc))
    except ServiceError as exc:
        log.error("%s", exc)
        raise HTTPException(502, str(exc))
    except Exception:
        log.exception("Generation failed")
        raise HTTPException(500, "Не удалось собрать презентацию из этого шаблона.")

    cleanup()
    job = uuid.uuid4().hex
    folder = config.STORAGE_DIR / job
    folder.mkdir(parents=True)
    path = folder / "presentation.pptx"
    path.write_bytes(result)
    response = {"pptx_url": f"/files/{job}/presentation.pptx",
                "filename": re.sub(r"[^\w\- ]+", "", title).strip() or "presentation",
                "slides": total, "warnings": warnings}
    error = pdf.convert(path)
    if error:
        warnings.append(error)          # без pdf_url фронтенд не покажет кнопку PDF
    else:
        response["pdf_url"] = f"/files/{job}/presentation.pdf"
    return response


@app.get("/health")
def health():
    soffice = pdf.find_soffice() if config.ENABLE_PDF else None
    # Только локальная проверка настроек: платных запросов здесь нет, ключи не показываем
    return {"status": "ok", "pdf": bool(soffice), "soffice": soffice,
            "text_ai": config.TEXT.problem() or "настроен",
            "image_ai": config.IMAGE.problem() or "настроен"}


@app.get("/files/{job}/{name}")
def download(job: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{32}", job) or name not in ("presentation.pptx", "presentation.pdf"):
        raise HTTPException(404, "Файл не найден")
    path = config.STORAGE_DIR / job / name
    if not path.is_file():
        raise HTTPException(404, "Файл не найден или уже удалён")
    return FileResponse(path, filename=name, media_type=MEDIA_TYPES[path.suffix])


if config.FRONTEND_DIR.is_dir():
    @app.get("/")
    def home():
        return RedirectResponse("/main.html")

    app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
