(function () {
    "use strict";

    const progressWrap = document.getElementById("progressWrap");
    const resultBlock  = document.getElementById("resultBlock");
    const errorBlock   = document.getElementById("errorBlock");
    const errorText    = document.getElementById("errorText");
    const pageSub      = document.getElementById("pageSub");
    const btnPptx      = document.getElementById("btnPptx");
    const btnPdf       = document.getElementById("btnPdf");

    /* ===== IndexedDB ===== */
    const DB_NAME = "presentationDB";
    const DB_VERSION = 1;
    const STORE_NAME = "formData";
    const FORM_KEY = "current";

    function openDB() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open(DB_NAME, DB_VERSION);
            req.onupgradeneeded = () => {
                const db = req.result;
                if (!db.objectStoreNames.contains(STORE_NAME)) {
                    db.createObjectStore(STORE_NAME);
                }
            };
            req.onsuccess = () => resolve(req.result);
            req.onerror   = () => reject(req.error);
        });
    }

    async function loadFormData() {
        const db = await openDB();
        try {
            return await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_NAME, "readonly");
                const req = tx.objectStore(STORE_NAME).get(FORM_KEY);
                req.onsuccess = () => resolve(req.result || null);
                req.onerror   = () => reject(req.error);
            });
        } finally {
            db.close();
        }
    }

    async function clearFormData() {
        const db = await openDB();
        try {
            await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_NAME, "readwrite");
                tx.objectStore(STORE_NAME).delete(FORM_KEY);
                tx.oncomplete = () => resolve();
                tx.onerror    = () => reject(tx.error);
            });
        } finally {
            db.close();
        }
    }

    /* ===== Загрузка на backend ===== */
    async function uploadPresentation(payload) {
        const formData = new FormData();
        formData.append("title", payload.title);
        formData.append("template", payload.template);
        formData.append("text", payload.text);
        if (payload.slides !== null && payload.slides !== undefined) {
            formData.append("slides", payload.slides);
        }

        const response = await fetch("http://localhost:8000/upload", {
            method: "POST",
            body: formData
        });
        if (!response.ok) {
            const errText = await response.text();
            throw new Error("Backend вернул ошибку: " + response.status + "\n" + errText);
        }
        return response.json();
    }

    /* ===== Разбор ответа backend ===== */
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

        const nestedKeys = ["result", "data", "payload", "presentation"];
        for (const k of nestedKeys) {
            if (obj[k] && obj[k] !== obj) {
                const v = pickUrl(obj[k], type, depth + 1);
                if (v) return v;
            }
        }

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

    /* ===== Показ результата ===== */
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

        progressWrap.hidden = true;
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

    /* ===== Старт ===== */
    (async function start() {
        const cached = sessionStorage.getItem("presentationResult");

        let payload = null;
        try {
            payload = await loadFormData();
        } catch (_) {
            payload = null;
        }

        if (!payload) {
            if (cached) {
                try {
                    const result = JSON.parse(cached);
                    revealResult(result);
                    return;
                } catch (_) { /* идём к ошибке */ }
            }
            showError("Не удалось получить данные формы. Вернитесь на страницу генерации и попробуйте снова.");
            return;
        }

        // Показываем спиннер (он уже виден по умолчанию), отправляем запрос
        progressWrap.hidden = false;
        resultBlock.hidden  = true;
        errorBlock.hidden   = true;

        uploadPresentation(payload)
            .then(result => {
                sessionStorage.setItem("presentationResult", JSON.stringify(result));
                clearFormData().catch(() => {});
                revealResult(result);
            })
            .catch(err => {
                showError(err && err.message ? err.message : "Ошибка подключения к Backend");
            });
    })();
})();
