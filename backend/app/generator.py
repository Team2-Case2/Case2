"""Полный цикл: шаблон -> план -> тексты и картинки -> готовый pptx."""
import io
import logging
from datetime import date

from pptx.enum.shapes import PP_PLACEHOLDER as PH

from . import config, fixed, images, llm, pptx_ops, slide_count, template
from .errors import UserError
from .planner import plan

log = logging.getLogger(__name__)


def _fallback_prototypes(prs, warnings):
    """Нет ни одного слайда с текстовыми блоками: строим прототипы из макетов шаблона."""
    layouts = [lay for master in prs.slide_masters for lay in master.slide_layouts]
    if not layouts:
        raise UserError("В шаблоне нет ни слайдов, ни макетов. Добавьте хотя бы один слайд.")

    def types(layout):
        return {p.placeholder_format.type for p in layout.placeholders}

    title = max(layouts, key=lambda x: (PH.CENTER_TITLE in types(x), PH.TITLE in types(x)))
    content = max(layouts, key=lambda x: (PH.TITLE in types(x) and bool(types(x) & {PH.BODY, PH.OBJECT}),
                                          PH.TITLE in types(x)))
    W, H = prs.slide_width, prs.slide_height
    infos = []
    for i, layout in enumerate((title, content)):
        slide = prs.slides.add_slide(layout)
        info = template.analyze_slide(prs, slide, i, 2)
        if not info.slots:          # пустой макет — добавляем свои блоки поверх дизайна
            for top, height, size in ((0.08, 0.18, 32), (0.32, 0.55, 18)):
                box = slide.shapes.add_textbox(int(W * .08), int(H * top), int(W * .84), int(H * height))
                box.text_frame.word_wrap = True
                box.text_frame.text = "Текст"
                box.text_frame.paragraphs[0].runs[0].font.size = size * 12700
            info = template.analyze_slide(prs, slide, i, 2)
        info.role = "title" if i == 0 else "content"
        infos.append(info)
    warnings.append("В слайдах шаблона не найдено текстовых блоков — использованы макеты шаблона. "
                    "Проверьте контраст и расположение.")
    return infos


def build(data: bytes, title: str, wishes: str, count: int | None):
    """Возвращает (байты pptx, число слайдов, предупреждения)."""
    prs = template.load_template(data)
    infos, warnings = template.analyze(prs), []
    count = slide_count.resolve(count, wishes, warnings) or llm.suggest_count(title, wishes)
    if not any(i.slots for i in infos):
        infos = _fallback_prototypes(prs, warnings)

    pairs = plan(infos, count)
    # Все копии делаем ДО изменения оригиналов
    used, slides = set(), []
    for _, info in pairs:
        if info.index in used:
            slides.append(pptx_ops.duplicate_slide(prs, info.slide))
        else:
            slides.append(info.slide)
            used.add(info.index)

    repeated = fixed.repeated_texts(infos)
    template_title = next((s.original for s in infos[0].slots if s.kind == "title"), "")
    ready = {(i.index, s.key): text for i in infos for s in i.slots
             if (text := fixed.fixed_text(s, prs.slide_height, repeated, title, template_title)) is not None}

    spec = [{"n": n, "role": role, "need_image": bool(info.pictures),
             "slots": [{"id": s.key, "type": s.kind, "max_chars": s.max_chars,
                        "max_lines": s.max_lines, "original": s.original[:80]}
                       for s in info.slots if (info.index, s.key) not in ready]}
            for n, (role, info) in enumerate(pairs, 1)]
    content = llm.generate(title, wishes, spec)

    wanted = []   # (slide, shape, prompt)
    for n, ((role, info), slide) in enumerate(zip(pairs, slides), 1):
        answer = content.get(n) or {}
        texts = answer.get("slots") if isinstance(answer.get("slots"), dict) else {}
        shapes = pptx_ops.shapes_by_id(slide)
        first_body = next((s.key for s in info.slots if s.kind == "body"), None)
        for slot in info.slots:
            value = texts.get(slot.key, "")
            if isinstance(value, list):
                value = "\n".join(map(str, value))
            value = str(value)
            if (info.index, slot.key) in ready:
                value = ready[info.index, slot.key]
            elif slot.kind == "title" and role == "agenda":
                value = slot.original
            elif slot.kind == "title":
                value = title if role in ("title", "single") else str(answer.get("heading") or value)
            elif slot.key == first_body and not value:
                value = str(answer.get("thesis", ""))
            prefix = fixed.PREFIX.match(slot.original)
            if prefix and value and (info.index, slot.key) not in ready:
                value = prefix.group() + fixed.PREFIX.sub("", value)
            if slot.shape_id in shapes:
                pptx_ops.fill_slot(shapes[slot.shape_id], slot, value)
        for shape_id in info.numbers:
            if shape_id in shapes:
                pptx_ops.set_number(shapes[shape_id], n, len(pairs))
        for shape_id in info.pictures:
            if shape_id in shapes:
                wanted.append((slide, shapes[shape_id], str(answer.get("image_prompt") or title)))
        if info.complex and slide is info.slide:
            warnings.append(f"Слайд {n}: диаграмма или SmartArt оставлены как в шаблоне.")
        pptx_ops.clear_leftovers(slide)

    if wanted and config.ENABLE_IMAGES and config.LLM_PROVIDER != "mock":
        batch = wanted[:config.MAX_IMAGES]
        pictures, problem = images.generate_many([(p, s.width, s.height) for _, s, p in batch])
        failed = 0
        for (slide, shape, _), picture in zip(batch, pictures):
            if not picture:
                failed += 1
                continue
            try:
                pptx_ops.put_picture(slide, shape, picture)
            except Exception:           # картинка не должна ломать готовую презентацию
                log.exception("Не удалось вставить картинку")
                failed += 1
        if failed or len(wanted) > len(batch):
            warnings.append("Часть картинок осталась из шаблона (ошибка генерации или лимит)."
                            + (f" {problem}" if problem else ""))

    pptx_ops.arrange(prs, slides)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue(), len(slides), warnings