(function () {
    const $ = id => document.getElementById(id);
    const submitBtn = $("submitBtn");
    const hasExt = (file, exts) => exts.split(",").some(e => file.name.toLowerCase().endsWith(e.trim()));

    const save = data => new Promise((resolve, reject) => {
        const req = indexedDB.open("presentationDB", 1);
        req.onupgradeneeded = () => req.result.createObjectStore("formData");
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
            const db = req.result, tx = db.transaction("formData", "readwrite");
            tx.objectStore("formData").put(data, "current");
            tx.oncomplete = () => { db.close(); resolve(); };
            tx.onabort = () => { db.close(); reject(tx.error); };
        };
    });

    for (let i = 1; i <= 12; i++) $("slides").add(new Option(i, i));

    /* Валидация обязательных полей */
    const fields = ["title", "template"].map(id => ({ id, input: $(id) }));
    const isValid = ({ input }) => input.type === "file" ? input.files.length > 0 : input.value.trim() !== "";
    const showError = (f, show) => {
        $("field-" + f.id).classList.toggle("invalid", show);
        $("err-" + f.id).hidden = !show;
    };
    const update = () => {
        fields.forEach(f => $("hint-" + f.id).hidden = isValid(f));
        const ok = fields.every(isValid);
        submitBtn.setAttribute("aria-disabled", !ok);
        submitBtn.classList.toggle("is-disabled", !ok);
    };
    fields.forEach(f => f.input.addEventListener(f.input.type === "file" ? "change" : "input", () => {
        if (f.input.type === "file" || isValid(f)) showError(f, !isValid(f));
        update();
    }));
    $("title").addEventListener("blur", () => showError(fields[0], !isValid(fields[0])));
    update();

    /* Отправка */
    submitBtn.addEventListener("click", async e => {
        e.preventDefault();
        fields.forEach(f => showError(f, !isValid(f)));
        if (!fields.every(isValid)) return;

        const template = $("template").files[0];
        if (!hasExt(template, ".pptx")) return alert("Шаблон должен быть в формате .pptx. Выбран: " + template.name);

        let text = $("text").value;
        if ($("pm-file").checked) {
            const file = $("promptFile").files[0];
            text = "";
            if (file) {
                if (!hasExt(file, ".txt,.docx")) return alert("Файл с промптом должен быть .txt или .docx. Выбран: " + file.name);
                try {
                    text = hasExt(file, ".txt")
                        ? await file.text()
                        : (await mammoth.extractRawText({ arrayBuffer: await file.arrayBuffer() })).value;
                } catch (err) {
                    return alert("Не удалось прочитать файл: " + err.message);
                }
            }
        }

        const payload = {
            title: $("title").value.trim(), template, text,
            slides: Number($("slides").value) || null, createdAt: Date.now()
        };
        try {
            await save(payload);
            location.href = "final.html";
        } catch (err) {
            alert("Не удалось сохранить данные формы: " + err);
        }
    });

    /* Удаление файла с промптом */
    const promptInput = $("promptFile");
    const removeBtn = $("removePrompt");
    const toggleRemove = () => removeBtn.hidden = !promptInput.files.length;
    promptInput.addEventListener("change", toggleRemove);
    removeBtn.addEventListener("click", () => {
        promptInput.value = "";
        promptInput.dispatchEvent(new Event("change"));
    });
    toggleRemove();

    /* Drag-and-drop */
    document.querySelectorAll(".dropzone").forEach(dz => {
        const input = $(dz.dataset.input);
        const label = dz.querySelector(".dz-text");
        const placeholder = label.innerHTML;
        const sync = () => {
            const file = input.files[0];
            dz.classList.toggle("has-file", !!file);
            label.innerHTML = placeholder;
            if (!file) return;
            label.innerHTML = "Файл выбран: <b></b><br>Перетащите другой или <b>нажмите для замены</b>";
            label.querySelector("b").textContent = file.name;
        };
        input.addEventListener("change", sync);
        sync();

        dz.addEventListener("click", () => input.click());
        dz.addEventListener("keydown", e => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); }
        });
        ["dragenter", "dragover", "dragleave", "dragend", "drop"].forEach(type => dz.addEventListener(type, e => {
            e.preventDefault();
            e.stopPropagation();
            dz.classList.toggle("dragover", type === "dragenter" || type === "dragover");
        }));
        dz.addEventListener("drop", e => {
            const file = e.dataTransfer?.files[0];
            if (!file) return;
            if (!hasExt(file, dz.dataset.accept)) return alert("Неверный формат файла. Ожидается: " + dz.dataset.accept);
            const dt = new DataTransfer();
            dt.items.add(file);
            input.files = dt.files;
            input.dispatchEvent(new Event("change", { bubbles: true }));
        });
    });
})();
