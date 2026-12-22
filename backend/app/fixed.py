"""Служебные надписи (колонтитулы, дата, автор) заполняет код, а не модель."""
import re
from collections import Counter
from datetime import date

SEP = re.compile(r"(\s*[•|·]\s*|\s+[—–]\s+)")
AUTHOR = re.compile(r"(?:(?:автор|организация|компания|спикер|докладчик|фио|имя фамилия|"
                    r"author|speaker|company|organization)(?:\s*/\s*)?)+", re.I)
NAME = re.compile(r"(?:название|тема)(?: вашего| вашей)? (?:проекта|презентации|доклада)|"
                  r"project (?:name|title)|presentation title", re.I)
DATE = re.compile(r"дата|date|\d{1,2}[./]\d{1,2}[./]\d{2,4}", re.I)
YEAR = re.compile(r"(?:19|20)\d\d(?:\s*г\.?)?")
THANKS = re.compile(r"(?:спасибо(?: за внимание)?|вопросы\??|thank you[\w ]*|q\s*&\s*a)[!.]?", re.I)
PREFIX = re.compile(r"^\d{1,2}\s*[•·.)—–|]\s*")


def repeated_texts(infos):
    """Тексты, повторяющиеся на трёх и более слайдах."""
    count = Counter()
    for info in infos:
        count.update({s.original for s in info.slots if s.original})
    return {text for text, n in count.items() if n >= 3}


def fixed_text(slot, slide_height, repeated, title, template_title, today=None):
    """Готовый текст для служебного блока или None, если блок должна заполнить модель."""
    today = today or date.today()
    text = slot.original
    if slot.kind in ("title", "cell") or not text or len(text) > 120:
        return None
    if THANKS.fullmatch(text):
        return text
    pos = slot.top / slide_height
    if 0.08 <= pos <= 0.8:            # середина слайда — это содержимое (например, годы на таймлайне)
        return None
    parts, recognized = SEP.split(text), False
    out = []
    for i in range(0, len(parts), 2):
        seg = parts[i].strip()
        new = seg
        if AUTHOR.fullmatch(seg):
            new = ""                  # автора мы не знаем и не выдумываем
        elif DATE.fullmatch(seg):
            new = today.strftime("%d.%m.%Y")
        elif YEAR.fullmatch(seg):
            new = str(today.year)
        elif NAME.fullmatch(seg) or (template_title and seg.casefold() == template_title.casefold()):
            new = title.upper() if seg.isupper() else title
        recognized |= new != seg
        if new:
            out += [parts[i - 1] if out else "", new]
    if recognized:
        return "".join(out)
    return text if text in repeated else None      # постоянную подпись оставляем как есть
