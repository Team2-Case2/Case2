"""Сколько слайдов делать: поле формы -> число из промпта -> число слайдов шаблона."""
import re

from . import config

_WORDS = [
    "один|одного|одном|одним|one", "два|две|двух|two", "три|трех|three", "четыре|четырех|four",
    "пять|пяти|five", "шесть|шести|six", "семь|семи|seven", "восемь|восьми|eight",
    "девять|девяти|nine", "десять|десяти|ten", "одиннадцать|одиннадцати|eleven",
    "двенадцать|двенадцати|twelve", "тринадцать|тринадцати|thirteen",
    "четырнадцать|четырнадцати|fourteen", "пятнадцать|пятнадцати|fifteen",
    "шестнадцать|шестнадцати|sixteen", "семнадцать|семнадцати|seventeen",
    "восемнадцать|восемнадцати|eighteen", "девятнадцать|девятнадцати|nineteen",
    "двадцать|двадцати|twenty",
]
VALUES = {word: n for n, group in enumerate(_WORDS, 1) for word in group.split("|")}
NUM = r"(?:\d{1,3}|\b(?:%s)\b)" % "|".join(sorted(VALUES, key=len, reverse=True))

# «количество слайдов: 8», «slides: 8»
LABELED = re.compile(
    rf"(?:(?:количество|число|кол-во)\s+слайдов\s*[:=—–-]?|слайдов\s*[:=—–]|"
    rf"number of slides\s*[:=]?|slides\s*[:=])\s*({NUM})(?![\d.,]\d)")
# «8 слайдов», «10-12 слайдов», «8-слайдовую», «ten slides»
COUNTED = re.compile(
    rf"(?<![\d.,])(?:{NUM}\s*(?:[-–—]|до)\s*)?({NUM})(?:\s*-\s*|\s+)"
    rf"(слайдов\w*|слайдами|слайда|слайд|slides?)\b")
# Речь о части презентации, а не об общем объёме
PARTIAL = re.compile(r"(?:первы[ех]|последни[ех]|еще|добавь\w*|выдели\w*|посвяти\w*|по|"
                     r"кажд\w+|из них|first|last|add|another)\s*$")
# Явно речь об общем объёме
TOTAL = re.compile(r"(?:презентаци\w*(?:\s+(?:на|из|в))?|всего|из|на|в|объем\w*(?:\s+в)?|"
                   r"сделай|создай|нужн\w+|make|create)\s*(?:ровно\s+|exactly\s+)?(?:от\s+)?$")


def _value(token):
    return int(token) if token.isdigit() else VALUES[token]


def from_prompt(text: str) -> int | None:
    """Общее число слайдов из промпта или None, если оно не названо однозначно."""
    text = text.lower().replace("ё", "е")
    labeled = LABELED.findall(text)
    if labeled:
        return _value(labeled[-1]) or None
    strong, weak = [], []
    for match in COUNTED.finditer(text):
        number, noun = _value(match[1]), match[2]
        before = text[max(0, match.start() - 40):match.start()]
        # «на 3 слайде», «3 слайд сделай таблицей» — это номер слайда
        if not number or (noun in ("слайд", "slide") and number != 1 and "-" not in match[0]):
            continue
        if PARTIAL.search(before):
            continue
        (strong if TOTAL.search(before) else weak).append(number)
    if strong:
        return strong[-1]
    # «3 слайда про команду, 2 слайда про рынок» — общий объём неизвестен
    return weak[0] if len(set(weak)) == 1 else None


def resolve(form_count: int | None, wishes: str, template_total: int, warnings: list) -> int:
    """Итоговое число слайдов, всегда от 1 до MAX_SLIDES."""
    limit = config.MAX_SLIDES
    wanted = from_prompt(wishes)
    if form_count:
        if wanted and wanted != form_count:
            warnings.append(f"В промпте указано {wanted} слайдов, в поле — {form_count}. "
                            "Использовано значение из поля.")
        return form_count          # диапазон уже проверен в main.py
    if wanted:
        if wanted > limit:
            warnings.append(f"В промпте указано слайдов: {wanted}. Максимум — {limit}, "
                            f"создано {limit}.")
        return min(wanted, limit)
    if template_total > limit:
        warnings.append(f"Слайдов в шаблоне: {template_total}. Максимум для генерации — {limit}, "
                        "поэтому отобраны наиболее подходящие.")
    return min(template_total, limit)