(function () {
    const $ = id => document.getElementById(id);
    const submitBtn = $("submitBtn"); // кнопка сгенерировать
    const hasExt = (file, exts) => exts.split(",").some(e => file.name.toLowerCase().endsWith(e.trim())); // проверка расширения файла

    const save = data => new Promise((resolve, reject) => {
        const req = indexedDB.open("presentationDB", 1);//открываем бд, версия 1; возвращает запрос (не базу) — база придёт в req.result
        req.onupgradeneeded = () => req.result.createObjectStore("formData");// при первом создании базы создать хранилище formData
        req.onerror = () => reject(req.error); // база не открылась
        req.onsuccess = () => { // база открыта
            const db = req.result, tx = db.transaction("formData", "readwrite"); //открыть транзакцию на запись
            tx.objectStore("formData").put(data, "current"); // положить data под ключом "current"
            tx.oncomplete = () => { db.close(); resolve(); }; // транзакция зафиксирована
            tx.onabort = () => { db.close(); reject(tx.error); };// транзакция откатилась
        };
    });

    for (let i = 1; i <= 12; i++) $("slides").add(new Option(i, i)); // заполнение списка слайдов

    /* Валидация обязательных полей */
    const fields = ["title", "template"].map(id => ({ id, input: $(id) })); // id + input
    const isValid = ({ input }) => input.type === "file" ? input.files.length > 0 : input.value.trim() !== ""; // для file — выбран ли файл; для текста — не пустая ли строка после trim
    const showError = (f, show) => { // отражение ошибок у одного поля
        $("field-" + f.id).classList.toggle("invalid", show); // подсветка контейнера
        $("err-" + f.id).hidden = !show; // показ/скрытие ошибки
    };
    const update = () => {
        fields.forEach(f => $("hint-" + f.id).hidden = isValid(f)); // видна или не видна подсказка
        const ok = fields.every(isValid); // все ли поля валидны
        submitBtn.setAttribute("aria-disabled", !ok); // делает кнопку недоступной
        submitBtn.classList.toggle("is-disabled", !ok); // серая кнопка, нельзя нажать
    };
    fields.forEach(f => f.input.addEventListener(f.input.type === "file" ? "change" : "input", () => {
        if (f.input.type === "file" || isValid(f)) showError(f, !isValid(f)); // если это файл ИЛИ поле валидно — покажи/скрой ошибку
        update();
    }));
    $("title").addEventListener("blur", () => showError(fields[0], !isValid(fields[0]))); // потеря фокуса, показ или скрытие ошибки
    update(); // начальное состояние: подсказки видны, кнопка выключена

    /* Отправка */
    submitBtn.addEventListener("click", async e => { // отменяет переход по href="final.html" — перейдём только после сохранения
        e.preventDefault();
        fields.forEach(f => showError(f, !isValid(f))); // показать ошибки по всем невалидным полям
        if (!fields.every(isValid)) return; // прерваться, если что-то невалидно

        const template = $("template").files[0]; // достаем файл
        if (!hasExt(template, ".pptx")) return alert("Шаблон должен быть в формате .pptx. Выбран: " + template.name); // проверка расширения

        let text = $("text").value; // по умолчанию промпт — из textarea #text
        if ($("pm-file").checked) { // проверка режима true, если радио
            const file = $("promptFile").files[0]; // первый выбранный файл промпта
            text = ""; // обнуляем текст
            if (file) { // если файл выбран — читаем; если нет — text остаётся ""
                if (!hasExt(file, ".txt,.docx")) return alert("Файл с промптом должен быть .txt или .docx. Выбран: " + file.name); // проверка расширения
                try {
                    text = hasExt(file, ".txt")
                        ? await file.text() // встроенный метод читает файл как строку
                        : (await mammoth.extractRawText({ arrayBuffer: await file.arrayBuffer() })).value; // чистый текст из docx
                } catch (err) {
                    return alert("Не удалось прочитать файл: " + err.message);
                }
            }
        }

        const payload = { // В него кладутся 5 полей: title, template, text, slides, createdAt
            title: $("title").value.trim(), template, text,
            slides: Number($("slides").value) || null, createdAt: Date.now() // текущее время в миллисекундах
        };
        try {
            await save(payload); // сохранить, ниже перейти или показать ошибку
            location.href = "final.html"; // переход только после успешной записи
        } catch (err) {
            alert("Не удалось сохранить данные формы: " + err);
        }
    });

    /* Удаление файла с промптом */
    const promptInput = $("promptFile");
    const removeBtn = $("removePrompt");
    const toggleRemove = () => removeBtn.hidden = !promptInput.files.length; // переключение видимости кнопки: если файл выбран — показать кнопку удаления, если нет — скрыть
    promptInput.addEventListener("change", toggleRemove); // если пользователь выбрал/сбросил/заменил файл, срабатывает toggleRemove
    removeBtn.addEventListener("click", () => { // обработчик клика по кнопке «Удалить»
        promptInput.value = ""; // очищает выбранный файл
        promptInput.dispatchEvent(new Event("change")); // сообщает, что что-то изменилось
    });
    toggleRemove(); // файла нет — кнопка скрыта

    /* Drag-and-drop */
    document.querySelectorAll(".dropzone").forEach(dz => { // находит все элементы с классом .dropzone
        const input = $(dz.dataset.input); // получаем значение атрибута data-input
        const label = dz.querySelector(".dz-text"); // ищет внутри зоны первый элемент с классом .dz-text
        const placeholder = label.innerHTML; // строка со всем HTML внутри label
        const sync = () => { // приводит вид зоны к состоянию input.files: класс has-file + подпись
            const file = input.files[0]; // текущий файл
            dz.classList.toggle("has-file", !!file); // has-file → зелёная рамка/фон (файл выбран)
            label.innerHTML = placeholder; // сброс подписи
            if (!file) return; // выход, если не файл
            label.innerHTML = "Файл выбран: <b></b><br>Перетащите другой или <b>нажмите для замены</b>"; // новая подпись
            label.querySelector("b").textContent = file.name; // вставляем строку как текст
        };
        input.addEventListener("change", sync); // если пользователь выбрал/сменил/сбросил файл, вызывается sync
        sync(); // сразу вызываем при инициализации

        dz.addEventListener("click", () => input.click()); // клик по прямоугольнику для выбора файла
        dz.addEventListener("keydown", e => { // выбор файла с клавиатуры
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); }
        });
        ["dragenter", "dragover", "dragleave", "dragend", "drop"].forEach(type => dz.addEventListener(type, e => {
            e.preventDefault(); // обязательно на dragover/drop: иначе drop не сработает / браузер откроет файл в новой вкладке
            e.stopPropagation(); // не пустить событие родителям
            dz.classList.toggle("dragover", type === "dragenter" || type === "dragover"); // если true — добавляется подсветка
        }));
        // обработчик смотрит, какое событие пришло (type) и что делать
        dz.addEventListener("drop", e => {
            const file = e.dataTransfer?.files[0]; // достаем перетащенный файл; если dataTransfer вдруг null/undefined — получаем undefined
            if (!file) return; // проверка, что файл есть
            if (!hasExt(file, dz.dataset.accept)) return alert("Неверный формат файла. Ожидается: " + dz.dataset.accept); // проверить расширение
            const dt = new DataTransfer(); // создаем пустой контейнер для файлов
            dt.items.add(file); // добавить файл в контейнер
            input.files = dt.files; // кладём файл в инпут
            input.dispatchEvent(new Event("change", { bubbles: true })); // сообщаем, что файл изменился, приводит к зеленой рамке
        });
    });
})();