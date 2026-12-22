"""Операции над слайдами: копирование, порядок, запись текста и картинок."""
import copy
import io
import math
import re

from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn

from .metrics import text_width, wrap_rows
from .template import walk

R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
BAD_XML = re.compile(r"[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def duplicate_slide(prs, source):
    new = prs.slides.add_slide(source.slide_layout)
    rids = {}
    for rid, rel in source.part.rels.items():
        if rel.reltype in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            continue
        if rel.is_external:
            rids[rid] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            rids[rid] = new.part.relate_to(rel.target_part, rel.reltype)

    src_csld, dst_csld = source._element.find(qn("p:cSld")), new._element.find(qn("p:cSld"))
    tree = new.shapes._spTree
    for child in list(tree):
        tree.remove(child)
    for child in source.shapes._spTree:
        tree.append(copy.deepcopy(child))
    bg = src_csld.find(qn("p:bg"))
    if bg is not None:
        dst_csld.insert(0, copy.deepcopy(bg))
    for name, value in source._element.attrib.items():
        new._element.set(name, value)
    for el in new._element.iter():
        for name, value in el.attrib.items():
            if name.startswith(R_NS) and value in rids:
                el.set(name, rids[value])
    # Диаграммы/SmartArt нельзя делить между слайдами — в копии убираем
    for frame in list(tree.iter(qn("p:graphicFrame"))):
        if frame.find(".//" + qn("a:tbl")) is None:
            frame.getparent().remove(frame)
    return new


def arrange(prs, slides):
    """Оставляет только slides и располагает их в заданном порядке."""
    lst = prs.slides._sldIdLst
    by_part = {prs.part.related_part(e.get(qn("r:id"))): e for e in lst}
    keep = [s.part for s in slides]
    for el in list(lst):
        lst.remove(el)
    for part in keep:
        lst.append(by_part[part])
    for slide in slides:          # скрытые слайды не попали бы в PDF
        slide._element.attrib.pop("show", None)
    dropped = set(by_part) - set(keep)
    for slide in slides:          # ссылки на удалённые слайды иначе «воскресят» их
        for rid, rel in list(slide.part.rels.items()):
            if rel.reltype == RT.SLIDE and rel.target_part in dropped:
                for el in list(slide._element.iter(qn("a:hlinkClick"), qn("a:hlinkHover"))):
                    if el.get(qn("r:id")) == rid:
                        el.getparent().remove(el)
                slide.part.drop_rel(rid)
    for part in dropped:
        prs.part.drop_rel(by_part[part].get(qn("r:id")))
    # Разделы и произвольные показы ссылаются на старые ID слайдов
    for el in list(prs.part._element.iter()):
        if isinstance(el.tag, str) and el.tag.endswith(("}sectionLst", "}custShowLst")):
            target = el.getparent() if el.getparent().tag == qn("p:ext") else el
            target.getparent().remove(target)


def shapes_by_id(slide):
    return {s.shape_id: s for s, _, _ in walk(slide.shapes)}


def fit(text, slot):
    """Подбирает кегль, а если не помогло — обрезает текст. Оценка по средней ширине буквы."""
    lines = [re.sub(r"^\s*(?:[•●▪*]|[-–—](?=\s))\s*", "", x).strip()
             for x in BAD_XML.sub("", text).split("\n")]
    lines = [x for x in lines if x]
    if not lines:
        return [], slot.size

    def overflow(size, items):
        rows = sum(wrap_rows(x, slot.width, size, slot.bold, slot.caps) for x in items)
        gaps = slot.before * size / slot.size * (len(items) - 1)
        return rows * size * 1.2 * slot.spacing + gaps > slot.height + 2

    def too_wide(size):
        return max(text_width(w, size, slot.bold, slot.caps)
                   for x in lines for w in x.split()) > slot.width

    size, minimum = slot.size, min(slot.size, max(10, math.floor(slot.size * 0.6)))
    while size > minimum and (overflow(size, lines) or too_wide(size)):
        size = max(minimum, size - 1)
    while overflow(size, lines):            # крайний случай: убираем абзацы, предложения, слова
        if len(lines) > 1:
            lines.pop()
            continue
        sentences = re.split(r"(?<=[.!?])\s+", lines[0])
        if len(sentences) > 1:
            lines = [" ".join(sentences[:-1])]
            continue
        words = lines[0].rstrip("…").split()
        if len(words) <= 1:
            cut = lines[0].rstrip("…")
            while len(cut) > 1 and overflow(size, [cut + "…"]):
                cut = cut[:-1]
            return [cut + "…"], size
        lines = [" ".join(words[:-1]).rstrip(",;:—-") + "…"]
    return lines, size


def write_text(txBody, lines, size=None):
    """Заменяет текст, сохраняя оформление абзацев и первого фрагмента каждого из них."""
    old = txBody.findall(qn("a:p"))
    protos = [p for p in old if "".join(t.text or "" for t in p.iter(qn("a:t"))).strip()] or old
    new = []
    for i, line in enumerate(lines or [""]):
        p = copy.deepcopy(protos[min(i, len(protos) - 1)])
        rpr = p.find(f"{qn('a:r')}/{qn('a:rPr')}")
        if rpr is None:
            rpr = p.find(qn("a:endParaRPr"))
        rpr = copy.deepcopy(rpr) if rpr is not None else p.makeelement(qn("a:rPr"), {})
        rpr.tag = qn("a:rPr")
        for link in rpr.findall(qn("a:hlinkClick")):
            rpr.remove(link)
        if size:
            rpr.set("sz", str(int(size * 100)))
        for child in list(p):
            if child.tag != qn("a:pPr"):
                p.remove(child)
        run = p.makeelement(qn("a:r"), {})
        t = run.makeelement(qn("a:t"), {})
        t.text = line
        run.append(rpr)
        run.append(t)
        p.append(run)
        new.append(p)
    for p in old:
        txBody.remove(p)
    for p in new:
        txBody.append(p)


def fill_slot(shape, slot, text):
    lines, size = fit(text, slot)
    if slot.cell:
        write_text(shape.table.cell(*slot.cell).text_frame._txBody, lines, size)
        return
    if not lines and shape.is_placeholder:
        shape._element.getparent().remove(shape._element)   # без «Щёлкните, чтобы добавить»
        return
    tf = shape.text_frame
    write_text(tf._txBody, lines, size)    # кегль задаём явно: по нему и считали
    tf.word_wrap = True
    tf.auto_size = None


def put_picture(slide, shape, data: bytes):
    if shape._element.tag == qn("p:sp"):
        shape.insert_picture(io.BytesIO(data))
        return
    image_part, rid = slide.part.get_or_add_image_part(io.BytesIO(data))
    blip = shape._element.find(f"{qn('p:blipFill')}/{qn('a:blip')}")
    blip.set(qn("r:embed"), rid)
    for ext in blip.findall(qn("a:extLst")):      # иначе покажется старый SVG
        blip.remove(ext)
    # обрезка по центру без искажения пропорций
    iw, ih = image_part.image.size
    box, img = shape.width / shape.height, iw / ih
    cut_x = max(0, (1 - box / img) / 2)
    cut_y = max(0, (1 - img / box) / 2)
    shape.crop_left = shape.crop_right = cut_x
    shape.crop_top = shape.crop_bottom = cut_y


def set_number(shape, position, total):
    old = shape.text_frame.text.strip()
    first = old.split("/")[0].strip()
    new = str(position).zfill(len(first) if first.startswith("0") else 1)
    if "/" in old:
        new += f" / {total}"
    write_text(shape.text_frame._txBody, [new])


def clear_leftovers(slide):
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        slide.notes_slide.notes_text_frame.text = ""    # заметки про старую тему
    timing = slide._element.find(qn("p:timing"))
    if timing is not None:                              # анимации могли ссылаться на удалённое
        slide._element.remove(timing)
