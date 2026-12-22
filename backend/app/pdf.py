"""PPTX -> PDF через LibreOffice. Ошибка конвертации не должна ломать выдачу PPTX."""
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from . import config

log = logging.getLogger(__name__)
_limit = threading.Semaphore(config.PDF_PARALLEL)   # LibreOffice прожорлив по памяти


def find_soffice() -> str | None:
    """SOFFICE_PATH, затем PATH, затем стандартные папки установки."""
    if config.SOFFICE_PATH:
        return config.SOFFICE_PATH if Path(config.SOFFICE_PATH).is_file() else None
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    candidates = [Path(os.environ[v]) / "LibreOffice/program/soffice.exe"
                  for v in ("PROGRAMFILES", "PROGRAMFILES(X86)") if v in os.environ]
    candidates.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))
    return next((str(p) for p in candidates if p.is_file()), None)


def _run(command):
    """Запуск с таймаутом; по таймауту завершаем и дочерний soffice.bin."""
    windows = os.name == "nt"
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               start_new_session=not windows)
    try:
        output, _ = process.communicate(timeout=config.PDF_TIMEOUT)
    except subprocess.TimeoutExpired:
        if windows:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise
    return process.returncode, output.decode(errors="replace")


def convert(pptx_path: Path) -> str | None:
    """Кладёт PDF рядом с pptx. Возвращает None или причину неудачи для пользователя."""
    if not config.ENABLE_PDF:
        return "PDF отключён в настройках сервера."
    soffice = find_soffice()
    if not soffice:
        log.warning("PDF не создан: LibreOffice не найден (укажите SOFFICE_PATH)")
        return "PDF недоступен: на сервере не найден LibreOffice."
    with _limit:
        for attempt in (1, 2):          # первый запуск с новым профилем иногда падает
            try:
                # Отдельный профиль и короткие латинские имена: параллельные запросы не мешают друг другу
                with tempfile.TemporaryDirectory(prefix="pdf_", ignore_cleanup_errors=True) as tmp:
                    work = Path(tmp)
                    source = work / "in.pptx"
                    shutil.copyfile(pptx_path, source)
                    code, output = _run([soffice, f"-env:UserInstallation={(work / 'profile').as_uri()}",
                                         "--headless", "--norestore", "--convert-to",
                                         "pdf:impress_pdf_Export", "--outdir", str(work), str(source)])
                    result = work / "in.pdf"
                    # LibreOffice может вернуть код 0 и ничего не создать — проверяем сам файл
                    if result.is_file() and result.read_bytes()[:5] == b"%PDF-":
                        shutil.move(result, pptx_path.with_suffix(".pdf"))
                        return None
                    log.warning("PDF, попытка %s: код %s, %s", attempt, code, output[-500:])
            except subprocess.TimeoutExpired:
                log.warning("PDF не создан: превышено %s с", config.PDF_TIMEOUT)
                break
            except OSError as exc:
                log.warning("PDF, попытка %s: %s", attempt, exc)
    return "Не удалось создать PDF, доступен только PPTX."
