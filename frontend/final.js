(function () {
    "use strict";
    const $ = id => document.getElementById(id);
    const API = "http://localhost:8000";

    async function formStore(mode, action) {
        const db = await new Promise((resolve, reject) => {
            const req = indexedDB.open("presentationDB", 1);
            req.onupgradeneeded = () => req.result.createObjectStore("formData");
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => reject(req.error);
        });
        return new Promise((resolve, reject) => {
            const tx = db.transaction("formData", mode);
            const req = action(tx.objectStore("formData"));
            tx.oncomplete = () => { db.close(); resolve(req.result); };
            tx.onabort = () => { db.close(); reject(tx.error); };
        });
    }

    async function upload({ title, template, text, slides }) {
        const body = new FormData();
        Object.entries({ title, template, text, slides }).forEach(([k, v]) => v != null && body.append(k, v));
        const res = await fetch(API + "/upload", { method: "POST", body });
        if (!res.ok){
            const raw= ((await res.text()).trim());
            let reason=raw;
            try {
                reason=JSON.parse(raw).detail || raw;
            }catch {/* не JSON - оставляем как есть */}
            reason=String(reason).replace(/\s*\[.*$/,"").replace(/\.\s*$/,"").trim();
            throw new Error(reason|| "Ошибка запроса к Backend");
        }
        return res.json();
    }

    async function download(url, name, btn) {
        btn.classList.add("is-loading");
        try {
            const res = await fetch(url);
            if (!res.ok) throw new Error("HTTP " + res.status);
            const a = document.createElement("a");
            a.href = URL.createObjectURL(await res.blob());
            a.download = name;
            document.body.appendChild(a);
            a.click();
            setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
        } catch {
            location.href = url;
        } finally {
            btn.classList.remove("is-loading");
        }
    }

    /* Ответ backend: { pptx_url, pdf_url?, filename } */
    function reveal(res) {
        if (!res.pptx_url) return fail("Презентация собрана, но ссылки для скачивания не найдены в ответе сервера.");
        const name = res.filename.replace(/[^\w\u0400-\u04FF\-]+/g, "_").slice(0, 80);
        for (const [id, ext] of [["btnPptx", "pptx"], ["btnPdf", "pdf"]]) {
            const path = res[ext + "_url"], btn = $(id);
            if (!path) continue;
            btn.hidden = false;
            btn.onclick = e => { e.preventDefault(); download(API + path, name + "." + ext, btn); };
        }
        $("progressWrap").hidden = true;
        $("resultBlock").hidden = false;
        $("pageSub").textContent = "";
    }

    function fail(message) {
        $("progressWrap").hidden = true;
        $("resultBlock").hidden = true;
        $("errorBlock").hidden = false;
        $("errorText").textContent = message;
        $("pageSub").textContent = "Не удалось завершить генерацию";
    }

    (async function start() {
        const cached = sessionStorage.getItem("presentationResult");
        const payload = await formStore("readonly", s => s.get("current")).catch(() => null);
        if (!payload) {
            if (cached) {
                try { return reveal(JSON.parse(cached)); } catch { /* показываем ошибку */ }
            }
            return fail("Не удалось получить данные формы. Вернитесь на страницу генерации и попробуйте снова.");
        }
        try {
            const result = await upload(payload);
            sessionStorage.setItem("presentationResult", JSON.stringify(result));
            formStore("readwrite", s => s.delete("current")).catch(() => {});
            reveal(result);
        } catch (err) {
            fail(err?.message || "Ошибка подключения к Backend");
        }
    })();
})();