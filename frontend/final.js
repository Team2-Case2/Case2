(function () {
    "use strict";

    const raw = sessionStorage.getItem("presentationResult");

    const progressWrap    = document.getElementById("progressWrap");
    const progressFill    = document.getElementById("progressFill");
    const progressLabel   = document.getElementById("progressLabel");
    const progressPercent = document.getElementById("progressPercent");
    const progressBar     = document.getElementById("progressBar");
    const progressSteps   = document.getElementById("progressSteps");
    const resultBlock     = document.getElementById("resultBlock");
    const errorBlock      = document.getElementById("errorBlock");
    const errorText       = document.getElementById("errorText");
    const pageSub         = document.getElementById("pageSub");
    const btnPptx         = document.getElementById("btnPptx");
    const btnPdf          = document.getElementById("btnPdf");

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // --- Разбор ответа ---
    let result = null;
    if (raw) {
        try { result = JSON.parse(raw); } catch (_) { result = null; }
    }
    if (!result) {
        showError("Не удалось получить данные о презентации. Вернитесь на страницу генерации и попробуйте снова.");
        return;
    }

    // --- Шаги прогресса ---
    // ВАЖНО: backend отдаёт результат синхронно (sendData делает один POST и сразу редирект),
    // поэтому прогресс — косметический. Если появится стриминг/поллинг — замените runProgress()
    // на реальное отслеживание статуса с сервера.
    const STEPS = [
        { label: "Анализ темы и шаблона",           to: 22,  duration: 600 },
        { label: "Формирование структуры слайдов",  to: 52,  duration: 700 },
        { label: "Заполнение макетов шаблона",      to: 82,  duration: 700 },
        { label: "Экспорт в PPTX и PDF",            to: 100, duration: 550 }
    ];
    const stepEls = Array.from(progressSteps.children);

    function setProgress(pct) {
        const p = Math.max(0, Math.min(100, pct));
        progressFill.style.width = p + "%";
        progressPercent.textContent = Math.round(p) + "%";
        progressBar.setAttribute("aria-valuenow", String(Math.round(p)));
    }

    function runProgress() {
        if (reducedMotion) {
            stepEls.forEach(el => el.classList.add("done"));
            setProgress(100);
            progressLabel.textContent = "Готово";
            finishAndReveal();
            return;
        }

        let idx = 0;
        let current = 0;

        const next = () => {
            if (idx >= STEPS.length) { finishAndReveal(); return; }

            const step = STEPS[idx];
            stepEls.forEach((el, i) => {
                el.classList.toggle("active", i === idx);
                el.classList.toggle("done", i < idx);
            });
            progressLabel.textContent = step.label;

            const startVal  = current;
            const startTime = performance.now();
            const duration  = step.duration;

            const tick = (now) => {
                const t = Math.min((now - startTime) / duration, 1);
                const eased = 1 - Math.pow(1 - t, 3); // ease-out cubic
                setProgress(startVal + (step.to - startVal) * eased);
                if (t < 1) {
                    requestAnimationFrame(tick);
                } else {
                    current = step.to;
                    idx++;
                    setTimeout(next, 90);
                }
            };
            requestAnimationFrame(tick);
        };

        setTimeout(next, 250);
    }

    function finishAndReveal() {
        stepEls.forEach(el => {
            el.classList.remove("active");
            el.classList.add("done");
        });
        progressLabel.textContent = "Готово";
        setProgress(100);

        setTimeout(() => {
            progressWrap.hidden = true;
            revealResult(result);
        }, 350);
    }

    // --- Извлечение URL из ответа backend (устойчиво к разным форматам) ---
    function tryVal(v) {
        if (typeof v === "string" && v.trim()) return v.trim();
        if (v && typeof v === "object") {
            if (typeof v.url  === "string" && v.url.trim())  return v.url.trim();
            if (typeof v.href === "string" && v.href.trim()) return v.href.trim();
        }
        return null;
    }

    function pickUrl(obj, type, depth) {
        depth = depth || 0;
        if (!obj || typeof obj !== "object" || depth > 3) return null;

        // 1) Прямые ключи
        const directKeys = [
            type, type + "_url", type + "Url", type + "URL",
            type + "_path", type + "Path"
        ];
        for (const k of directKeys) {
            if (k in obj) {
                const v = tryVal(obj[k]);
                if (v) return v;
            }
        }

        // 2) Вложенные контейнеры
        const nestedKeys = ["result", "data", "payload", "presentation"];
        for (const k of nestedKeys) {
            if (obj[k] && obj[k] !== obj) {
                const v = pickUrl(obj[k], type, depth + 1);
                if (v) return v;
            }
        }

        // 3) files: массив или объект
        if (obj.files) {
            if (Array.isArray(obj.files)) {
                for (const f of obj.files) {
                    if (!f) continue;
                    const t = String(f.type || "").toLowerCase();
                    const n = String(f.name || f.filename || f.url || "").toLowerCase();
                    if (t.includes(type) || n.endsWith("." + type)) {
                        const v = tryVal(f);
                        if (v) return v;
                    }
                }
            } else if (typeof obj.files === "object") {
                for (const k of [type, type + "_url", type + "Url"]) {
                    if (obj.files[k]) {
                        const v = tryVal(obj.files[k]);
                        if (v) return v;
                    }
                }
            }
        }

        // 4) links / urls
        const links = obj.links || obj.urls;
        if (links && typeof links === "object") {
            for (const k of [type, type + "_url"]) {
                if (links[k]) {
                    const v = tryVal(links[k]);
                    if (v) return v;
                }
            }
        }

        return null;
    }

    function normalizeUrl(u) {
        if (!u) return null;
        if (/^(https?:|blob:|data:)/i.test(u)) return u;
        // Относительный путь считаем от backend
        const base = "http://localhost:8000";
        return base + (u.startsWith("/") ? u : "/" + u);
    }

    function buildFilename(res, ext) {
        const rawName = (res && (res.filename || res.title || res.name)) || "presentation";
        const clean = String(rawName)
            .replace(/\.[a-z0-9]+$/i, "")
            .replace(/[^\w\u0400-\u04FF\-]+/g, "_")
            .slice(0, 80);
        return (clean || "presentation") + "." + ext;
    }

    function revealResult(res) {
        const pptxUrl = normalizeUrl(pickUrl(res, "pptx"));
        const pdfUrl  = normalizeUrl(pickUrl(res, "pdf"));

        let any = false;

        if (pptxUrl) {
            btnPptx.hidden = false;
            btnPptx.dataset.url      = pptxUrl;
            btnPptx.dataset.filename = buildFilename(res, "pptx");
            any = true;
        }
        if (pdfUrl) {
            btnPdf.hidden = false;
            btnPdf.dataset.url      = pdfUrl;
            btnPdf.dataset.filename = buildFilename(res, "pdf");
            any = true;
        }

        // Один общий файл (zip / единственный pptx)
        if (!any) {
            const single = normalizeUrl(
                pickUrl(res, "file") ||
                pickUrl(res, "download") ||
                pickUrl(res, "presentation") ||
                (typeof res === "string" ? res : null)
            );
            if (single) {
                btnPptx.hidden = false;
                btnPptx.dataset.url      = single;
                btnPptx.dataset.filename = buildFilename(res, "pptx");
                const lbl = btnPptx.querySelector(".btn-label");
                if (lbl) lbl.textContent = "Скачать файл";
                btnPdf.hidden = true;
                any = true;
            }
        }

        if (!any) {
            showError("Презентация собрана, но ссылки для скачивания не найдены в ответе сервера.");
            return;
        }

        [btnPptx, btnPdf].forEach(btn => {
            if (btn.hidden) return;
            btn.addEventListener("click", (e) => {
                e.preventDefault();
                downloadFile(btn.dataset.url, btn.dataset.filename, btn);
            });
        });

        resultBlock.hidden = false;
        pageSub.textContent = "Файлы собраны — можно скачивать";
    }

    async function downloadFile(url, filename, btn) {
        btn.classList.add("is-loading");
        try {
            const resp = await fetch(url);
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            const blob = await resp.blob();
            const objUrl = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = objUrl;
            a.download = filename || "download";
            a.style.display = "none";
            document.body.appendChild(a);
            a.click();
            setTimeout(() => {
                URL.revokeObjectURL(objUrl);
                a.remove();
            }, 1500);
        } catch (err) {
            // Фолбэк — прямая навигация (pptx скачается, pdf откроется во вкладке)
            window.location.href = url;
        } finally {
            btn.classList.remove("is-loading");
        }
    }

    function showError(msg) {
        progressWrap.hidden = true;
        resultBlock.hidden  = true;
        errorText.textContent = msg;
        errorBlock.hidden   = false;
        pageSub.textContent = "Не удалось завершить генерацию";
    }

    // --- Старт ---
    runProgress();
})();
