async function sendData() {
    // Название презентации
    const title = document.getElementById("title").value.trim();

    // Шаблон .pptx
    const template = document.getElementById("template").files[0];

    // Режим ввода промпта
    const isFileMode = document.getElementById("pm-file").checked;
    let text = "";

    if (isFileMode) {
        const promptFile = document.getElementById("promptFile").files[0];
        if (!promptFile) {
            alert("Выберите .txt файл с промптом!");
            return;
        }
        text = await promptFile.text();
        if (!text.trim()) {
            alert("Файл с промптом пустой!");
            return;
        }
    } else {
        text = document.getElementById("text").value;
        if (!text.trim()) {
            alert("Введите текст!");
            return;
        }
    }

    // Количество слайдов
    const rawSlides = document.getElementById("slides").value.trim();
    let slides = null;
    if (rawSlides !== "") {
        slides = Number(rawSlides);
        if (!Number.isInteger(slides) || slides < 1 || slides > 12) {
            alert("Введите целое число от 1 до 12!");
            return;
        }
    }

    const formData = new FormData();
    formData.append("title", title);
    formData.append("template", template);
    formData.append("text", text);
    if (slides !== null) formData.append("slides", slides);

    try {
        const response = await fetch("http://localhost:8000/upload", {
            method: "POST",
            body: formData
        });

        if (!response.ok) {
            const errText = await response.text();
            alert("Backend вернул ошибку: " + response.status + "\n" + errText);
            return;
        }

        const result = await response.json();
        sessionStorage.setItem("presentationResult", JSON.stringify(result));
        window.location.href = "final.html";
    } catch (error) {
        alert("Ошибка подключения к Backend: " + error);
    }
}
/* --- Валидация обязательных полей: Название + Шаблон --- */
(function () {
    const titleInput    = document.getElementById("title");
    const templateInput = document.getElementById("template");
    const submitBtn     = document.getElementById("submitBtn");
    const titleField    = document.getElementById("field-title");
    const templateField = document.getElementById("field-template");
    const errTitle      = document.getElementById("err-title");
    const errTemplate   = document.getElementById("err-template");
    const hintTitle     = document.getElementById("hint-title");
    const hintTemplate  = document.getElementById("hint-template");

    const titleValid    = () => titleInput.value.trim().length > 0;
    const templateValid = () => templateInput.files.length > 0;

    function updateButtonState() {
        const ok = titleValid() && templateValid();
        submitBtn.setAttribute("aria-disabled", String(!ok));
        submitBtn.classList.toggle("is-disabled", !ok);
    }
    function setTitleError(show) {
        titleField.classList.toggle("invalid", show);
        errTitle.hidden = !show;
    }
    function setTemplateError(show) {
        templateField.classList.toggle("invalid", show);
        errTemplate.hidden = !show;
    }
    /* Подсказка видна, только пока поле пустое */
    function updateTitleHint()    { hintTitle.hidden    = titleValid(); }
    function updateTemplateHint() { hintTemplate.hidden = templateValid(); }

    titleInput.addEventListener("input", () => {
        updateTitleHint();
        if (titleValid()) setTitleError(false);
        updateButtonState();
    });
    titleInput.addEventListener("blur", () => setTitleError(!titleValid()));

    templateInput.addEventListener("change", () => {
        updateTemplateHint();
        setTemplateError(!templateValid());
        updateButtonState();
    });

    updateTitleHint();
    updateTemplateHint();
    updateButtonState();

    /* Вызывается из onclick кнопки */
    window.handleGenerate = function () {
        const okT = titleValid();
        const okF = templateValid();
        setTitleError(!okT);
        setTemplateError(!okF);
        if (!okT || !okF) return;
        sendData();
    };
})();
/* --- Drag-and-drop для .pptx и .txt --- */
(function () {
    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, c => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
        }[c]));
    }

    function initDropzone(dz) {
        const input = document.getElementById(dz.dataset.input);
        if (!input) return;

                const iconEl = dz.querySelector(".dz-icon");
        const iconHTML = iconEl ? iconEl.outerHTML : "";
        const placeholderHTML = dz.innerHTML;
        const accept = dz.dataset.accept || "";

        const showName = (name) => {
            dz.classList.add("has-file");
            dz.innerHTML =
                iconHTML +
                '<span class="dz-text">Файл выбран: <b>' + escapeHtml(name) + '</b><br>' +
                'Перетащите другой или <b>нажмите для замены</b></span>';
        };
        const clearName = () => {
            dz.classList.remove("has-file");
            dz.innerHTML = placeholderHTML;
        };

        /* Клик по зоне → системный диалог выбора файла */
        dz.addEventListener("click", () => input.click());
        dz.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                input.click();
            }
        });

        /* Drag-and-drop */
        ["dragenter", "dragover"].forEach(evt =>
            dz.addEventListener(evt, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dz.classList.add("dragover");
            })
        );
        ["dragleave", "dragend", "drop"].forEach(evt =>
            dz.addEventListener(evt, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dz.classList.remove("dragover");
            })
        );

        dz.addEventListener("drop", (e) => {
            const files = e.dataTransfer && e.dataTransfer.files;
            if (!files || !files.length) return;
            const file = files[0];

            /* Простая проверка расширения */
            if (accept) {
                const exts = accept
                    .split(",")
                    .map(s => s.trim().replace(/^\./, "").toLowerCase());
                const ok = exts.some(ext => file.name.toLowerCase().endsWith("." + ext));
                if (!ok) {
                    alert("Неверный формат файла. Ожидается: " + accept);
                    return;
                }
            }

            /* Кладём файл в input через DataTransfer */
            const dt = new DataTransfer();
            dt.items.add(file);
            input.files = dt.files;

            /* Уведомляем валидацию / sendData о смене файла */
            input.dispatchEvent(new Event("change", { bubbles: true }));
        });

        /* Синхронизация внешнего вида с input.files */
        const sync = () => {
            const f = input.files && input.files[0];
            if (f) showName(f.name); else clearName();
        };
        input.addEventListener("change", sync);
        sync();
    }

    document.querySelectorAll(".dropzone").forEach(initDropzone);
})();
