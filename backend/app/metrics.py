"""Оценка размера текста: унаследованное оформление и ширина строк."""
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.oxml.ns import qn

TITLES = (PH.TITLE, PH.CENTER_TITLE, PH.VERTICAL_TITLE)


def style_chain(shape, slide, prs):
    """Описания абзаца от самого конкретного к общему: фигура -> макет -> мастер -> презентация."""
    paragraphs = shape.text_frame._txBody.findall(qn("a:p"))
    first = next((p for p in paragraphs if p.find(qn("a:r")) is not None),
                 paragraphs[0] if paragraphs else None)
    ppr = first.find(qn("a:pPr")) if first is not None else None
    level = f"a:lvl{int(ppr.get('lvl', 0)) + 1 if ppr is not None else 1}pPr"
    chain = []
    if first is not None:
        for tag in (f"{qn('a:r')}/{qn('a:rPr')}", qn("a:endParaRPr")):
            node = first.find(tag)
            if node is not None:
                chain.append(("run", node))
                break
    if ppr is not None:
        chain.append(("par", ppr))

    def add_list_style(element):
        node = element.find(f".//{qn('a:lstStyle')}/{qn(level)}")
        if node is not None:
            chain.append(("par", node))

    add_list_style(shape._element)
    master = slide.slide_layout.slide_master
    group = None
    if shape.is_placeholder:
        idx, kind = shape.placeholder_format.idx, shape.placeholder_format.type
        group = "title" if kind in TITLES else "body"
        for ph in slide.slide_layout.placeholders:
            if ph.placeholder_format.idx == idx:
                add_list_style(ph._element)
        wanted = TITLES if group == "title" else (PH.BODY, PH.OBJECT)
        for ph in master.placeholders:
            if ph.placeholder_format.type in wanted:
                add_list_style(ph._element)
                break
    if group:
        node = master._element.find(f"{qn('p:txStyles')}/{qn(f'p:{group}Style')}/{qn(level)}")
        if node is not None:
            chain.append(("par", node))
    default = prs.part._element.find(f"{qn('p:defaultTextStyle')}/{qn(level)}")
    if default is not None:
        chain.append(("par", default))
    return chain


def _rpr(kind, node):
    return node if kind == "run" else node.find(qn("a:defRPr"))


def text_style(shape, slide, prs):
    """(кегль, межстрочный, отступ перед абзацем, отступ слева, жирный, прописные) в пунктах."""
    chain = style_chain(shape, slide, prs)

    def attr(name, default):
        for kind, node in chain:
            rpr = _rpr(kind, node)
            if rpr is not None and rpr.get(name) is not None:
                return rpr.get(name)
        return default

    def par(name):
        for kind, node in chain:
            if kind == "par" and node.find(qn(name)) is not None:
                return node.find(qn(name))[0]
        return None

    size = int(attr("sz", 1800)) / 100
    autofit = shape._element.find(f".//{qn('a:normAutofit')}")
    if autofit is not None:
        size *= int(autofit.get("fontScale", "100000").rstrip("%")) / 100000

    spacing, before = 1.0, 0.0
    line = par("a:lnSpc")
    if line is not None:
        value = int(line.get("val").rstrip("%"))
        spacing = value / 100000 if line.tag == qn("a:spcPct") else value / 100 / (size * 1.2)
    gap = par("a:spcBef")
    if gap is not None:
        value = int(gap.get("val").rstrip("%"))
        before = size * value / 100000 if gap.tag == qn("a:spcPct") else value / 100
    indent = next((int(n.get("marL")) / 12700 for k, n in chain if k == "par" and n.get("marL")), 0.0)
    return (size, max(0.8, spacing), before, max(0.0, indent),
            attr("b", "0") in ("1", "true"), attr("cap", "none") == "all")


def text_width(text, size, bold=False, caps=False):
    """Ширина строки с запасом (для кириллицы и латиницы)."""
    total = 0.0
    for ch in (text.upper() if caps else text):
        if ch in " .,:;!|'iIlj1()[]-":
            total += 0.32
        elif ch in "MWШЩЖЮФЫМmwшщжюфым@%—":
            total += 0.82
        elif ch.isupper():
            total += 0.68
        else:
            total += 0.54
    return total * size * (1.07 if bold else 1.0)


def wrap_rows(text, width, size, bold=False, caps=False):
    """Сколько строк займёт абзац при переносе по словам."""
    rows, used = 1, 0.0
    space = text_width(" ", size, bold)
    for word in text.split():
        w = text_width(word, size, bold, caps)
        if used and used + space + w > width:
            rows, used = rows + 1, 0.0
        used += (space if used else 0) + w
        while used > width:
            rows, used = rows + 1, used - width
    return rows
