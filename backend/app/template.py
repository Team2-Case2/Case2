"""Проверка шаблона и анализ слайдов: что это за слайд и куда в нём можно писать."""
import hashlib
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER as PH
from pptx.oxml.ns import qn

from . import config, metrics
from .errors import UserError

EMU_PT = 12700
SERVICE_PH = {PH.DATE, PH.FOOTER, PH.SLIDE_NUMBER, PH.HEADER}
TITLE_PH = {PH.TITLE, PH.CENTER_TITLE, PH.VERTICAL_TITLE}
CLOSING_RE = re.compile(r"спасибо|вывод|заключени|итог|вопросы|thank|conclusion|summary|q\s*&\s*a", re.I)
MARKER_RE = re.compile(r"^(\d{1,2}[.)]?|[^\w\s]{1,3})$")
AGENDA_RE = re.compile(r"(содержание|оглавление|план( презентации)?|повестка|agenda|contents)", re.I)
NUMBER_RE = re.compile(r"^\s*\d{1,2}(\s*/\s*\d{1,2})?\s*$")


def load_template(data: bytes):
    if not data:
        raise UserError("Файл шаблона пустой.")
    if len(data) > config.MAX_TEMPLATE_BYTES:
        raise UserError("Шаблон слишком большой (максимум 50 МБ).")
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise UserError("Это старый формат .ppt или файл защищён паролем. Сохраните его как обычный .pptx.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > config.MAX_UNZIPPED_BYTES:
                raise UserError("Шаблон слишком большой после распаковки.")
            names = set(z.namelist())
            if "ppt/presentation.xml" not in names:
                raise UserError("Файл не является презентацией PowerPoint (.pptx).")
            if "ppt/vbaProject.bin" in names:
                raise UserError("Презентации с макросами не поддерживаются.")
        prs = Presentation(io.BytesIO(data))
        slides = list(prs.slides)
        for slide in slides:
            _fix_duplicate_ids(slide)
        if not prs.slide_width or not prs.slide_height:
            raise ValueError("no slide size")
    except UserError:
        raise
    except Exception as exc:
        raise UserError("Не удалось прочитать шаблон: файл повреждён или имеет неверную структуру.") from exc
    if len(slides) > config.MAX_TEMPLATE_SLIDES:
        raise UserError(f"В шаблоне больше {config.MAX_TEMPLATE_SLIDES} слайдов.")
    return prs


def _fix_duplicate_ids(slide):
    nodes = list(slide._element.iter(qn("p:cNvPr")))
    top = max((int(n.get("id", 0)) for n in nodes), default=0)
    seen = set()
    for n in nodes:
        if n.get("id") in seen:
            top += 1
            n.set("id", str(top))
        seen.add(n.get("id"))


@dataclass
class Slot:
    key: str
    shape_id: int
    kind: str            # title | subtitle | body | label | cell
    width: float         # pt
    height: float        # pt
    size: float          # pt
    spacing: float
    original: str
    top: float = 0
    left: float = 0
    cell: tuple | None = None
    indent: float = 0
    before: float = 0     # отступ перед абзацем
    bold: bool = False
    caps: bool = False

    @property
    def chars_per_line(self):
        return max(1, int(self.width / (self.size * 0.55)))

    @property
    def max_lines(self):
        return max(1, int(self.height / (self.size * 1.2 * self.spacing)))

    @property
    def max_chars(self):
        cap = {"title": 90, "subtitle": 140, "body": 420, "label": 40, "cell": 60}[self.kind]
        return max(3, min(cap, int(self.chars_per_line * self.max_lines * 0.85)))


@dataclass
class SlideInfo:
    index: int
    slide: object
    role: str = "content"    # title | content | section | closing
    slots: list = field(default_factory=list)
    pictures: list = field(default_factory=list)   # shape_id заменяемых картинок
    numbers: list = field(default_factory=list)    # shape_id «ручных» номеров слайда
    complex: bool = False                          # диаграмма / SmartArt / OLE

    def capacity(self):
        return sum(s.max_chars for s in self.slots if s.kind in ("body", "cell"))

    def has_title(self):
        return any(s.kind == "title" for s in self.slots)


def _cell_size(cell):
    sizes = [int(n.get("sz")) / 100 for n in cell.text_frame._txBody.iter(qn("a:rPr"), qn("a:endParaRPr"))
             if n.get("sz")]
    return sizes[0] if sizes else 18.0


def walk(shapes, sx=1.0, sy=1.0):
    """Все фигуры, включая вложенные в группы, с масштабом групп."""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            ext = shape._element.find(f"{qn('p:grpSpPr')}/{qn('a:xfrm')}")
            gx = gy = 1.0
            if ext is not None:
                e, c = ext.find(qn("a:ext")), ext.find(qn("a:chExt"))
                if e is not None and c is not None:
                    gx = int(e.get("cx")) / max(1, int(c.get("cx")))
                    gy = int(e.get("cy")) / max(1, int(c.get("cy")))
            yield from walk(shape.shapes, sx * gx, sy * gy)
        else:
            yield shape, sx, sy


def _ph_type(shape):
    return shape.placeholder_format.type if shape.is_placeholder else None


def _text_slot(shape, slide, prs, sx, sy):
    tf = shape.text_frame
    ph = _ph_type(shape)
    kind = "title" if ph in TITLE_PH else "subtitle" if ph == PH.SUBTITLE else "body"
    size, spacing, before, indent, bold, caps = metrics.text_style(shape, slide, prs)
    left, top = shape.left or 0, shape.top or 0
    box_w, box_h = (shape.width or 0) * sx, (shape.height or 0) * sy
    if sx == 1 and sy == 1:        # блок, выходящий за слайд, считаем только по видимой части
        box_w = min(box_w, prs.slide_width - left)
        box_h = min(box_h, prs.slide_height - top)
    width = (box_w - tf.margin_left - tf.margin_right) / EMU_PT - indent
    height = (box_h - tf.margin_top - tf.margin_bottom) / EMU_PT
    if width <= 0:
        return None
    return Slot(f"s{shape.shape_id}", shape.shape_id, kind, width, max(height, size * 1.2),
                size, spacing, tf.text.strip(), top, left, None, indent, before, bold, caps)


def analyze(prs):
    W, H = prs.slide_width, prs.slide_height
    slides = list(prs.slides)
    # Картинка, повторяющаяся на многих слайдах, — это логотип/декор, её не меняем
    usage = Counter()
    for slide in slides:
        usage.update({_digest(s, slide) for s, _, _ in walk(slide.shapes)} - {None})
    repeated = {d for d, n in usage.items() if n >= 3 and n >= len(slides) / 2}
    return [analyze_slide(prs, s, i, len(slides), repeated) for i, s in enumerate(slides)]


def _digest(shape, slide):
    blip = shape._element.find(f"{qn('p:blipFill')}/{qn('a:blip')}")
    rid = blip.get(qn("r:embed")) if blip is not None else None
    if not rid:
        return None
    try:
        return hashlib.sha1(slide.part.related_part(rid).blob).hexdigest()
    except (KeyError, AttributeError):
        return None


def analyze_slide(prs, slide, index, total, repeated=frozenset()):
    W, H = prs.slide_width, prs.slide_height
    info = SlideInfo(index, slide)
    for shape, sx, sy in walk(slide.shapes):
        ph = _ph_type(shape)
        if ph in SERVICE_PH:
            continue
        w, h = (shape.width or 0) * sx, (shape.height or 0) * sy
        area = w * h / (W * H)
        if ph == PH.PICTURE and shape._element.tag == qn("p:sp"):
            info.pictures.append(shape.shape_id)      # пустой плейсхолдер картинки
        elif shape._element.tag == qn("p:pic"):
            video = shape._element.find(".//" + qn("a:videoFile")) is not None
            if not video and 0.05 <= area <= 0.85 and _digest(shape, slide) not in repeated | {None}:
                info.pictures.append(shape.shape_id)
        elif getattr(shape, "has_table", False) and shape.has_table:
            table = shape.table
            for r, row in enumerate(table.rows):
                for c, cell in enumerate(row.cells):
                    if cell.is_spanned or len(info.slots) >= 30:
                        continue
                    info.slots.append(Slot(
                        f"s{shape.shape_id}_r{r}c{c}", shape.shape_id, "cell",
                        table.columns[c].width * sx / EMU_PT - 14, max(14, row.height * sy / EMU_PT - 7),
                        _cell_size(cell), 1.0, cell.text.strip(), shape.top, shape.left, (r, c)))
        elif shape._element.tag == qn("p:graphicFrame"):
            info.complex = True
        elif shape.has_text_frame:
            text = shape.text_frame.text.strip()
            fields = [f.get("type", "") for f in shape._element.iter(qn("a:fld"))]
            top = (shape.top or 0) / H
            if any(t.startswith(("slidenum", "datetime")) for t in fields) and len(text) < 20:
                continue
            if NUMBER_RE.match(text) and w < 0.15 * W and (top > 0.84 or top < 0.1):
                info.numbers.append(shape.shape_id)
                continue
            if not text and not shape.is_placeholder:
                continue                              # декоративная фигура
            if text and MARKER_RE.match(text):
                continue                              # «1», «02», «✓» в кружках: оставляем как есть
            slot = _text_slot(shape, slide, prs, sx, sy)
            if slot:
                info.slots.append(slot)
    _assign_kinds(info, H)
    _assign_role(info, total)
    return info


def _assign_kinds(info, H):
    if not info.has_title():
        candidates = [s for s in info.slots
                      if s.kind == "body" and s.top < 0.55 * H and len(s.original) <= 120]
        if candidates:
            max(candidates, key=lambda s: (s.size, -s.top)).kind = "title"
    for s in info.slots:
        if s.kind == "body" and s.max_lines * s.chars_per_line < 35 and len(s.original) < 35:
            s.kind = "label"
    info.slots.sort(key=lambda s: (s.top, s.left))


def _assign_role(info, total):
    layout = info.slide.slide_layout.name.lower()
    title = next((s.original for s in info.slots if s.kind == "title"), "")
    center = any(_ph_type(s) == PH.CENTER_TITLE for s, _, _ in walk(info.slide.shapes))
    bodies = sum(s.kind in ("body", "cell") for s in info.slots)
    if AGENDA_RE.fullmatch(title):
        info.role = "agenda"
    elif info.index > 0 and CLOSING_RE.search(f"{title} {layout}"):
        info.role = "closing"
    elif "section" in layout or "раздел" in layout:
        info.role = "section"
    elif center or "title slide" in layout or "титул" in layout or info.index == 0:
        info.role = "title"
