"""Сколько слайдов делать: поле формы -> число из промпта -> решает модель."""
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
NUM = r"(?:\d+|\b(?:%s)\b)" % "|".join(sorted(VALUES, key=len, reverse=True))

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


# Десятки и сотня словами: «двадцать пять», «пятидесяти», «thirty-five»
_TENS = [
    "двадцать|двадцати|twenty", "тридцать|тридцати|thirty", "сорок|сорока|forty",
    "пятьдесят|пятидесяти|fifty", "шестьдесят|шестидесяти|sixty",
    "семьдесят|семидесяти|seventy", "восемьдесят|восьмидесяти|eighty",
    "девяносто|девяноста|ninety", "сто|ста|hundred",
]
TENS = {word: n * 10 for n, group in enumerate(_TENS, 2) for word in group.split("|")}
_UNITS = "|".join(sorted((w for w, n in VALUES.items() if n <= 9), key=len, reverse=True))
COMPOUND = re.compile(
    rf"\b({'|'.join(TENS)})\b(?:[\s-]+({_UNITS})\b)?")


def _digits(text):
    """Заменяет составные числительные цифрами: «двадцать пять» -> «25»."""
    return COMPOUND.sub(lambda m: str(TENS[m[1]] + VALUES.get(m[2], 0)), text)


def _value(token):
    return int(token) if token.isdigit() else VALUES[token]


def from_prompt(text: str) -> int | None:
    """Общее число слайдов из промпта или None, если оно не названо однозначно."""
    text = _digits(text.lower().replace("ё", "е"))
    labeled = LABELED.findall(text)
    if labeled:
        return _value(labeled[-1]) or None
    strong, weak = [], []
    for match in COUNTED.finditer(text):
        number, noun = _value(match[1]), match[2]
        before = text[max(0, match.start() - 40):match.start()]
        # «на 3 слайде», «3 слайд сделай таблицей» — это номер слайда
        if not number or (noun in ("слайд", "slide") and 1 < number <= config.MAX_SLIDES
                          and "-" not in match[0]):
            continue
        if PARTIAL.search(before):
            continue
        (strong if TOTAL.search(before) else weak).append(number)
    if strong:
        return strong[-1]
    # «3 слайда про команду, 2 слайда про рынок» — общий объём неизвестен
    return weak[0] if len(set(weak)) == 1 else None


def resolve(form_count: int | None, wishes: str, warnings: list) -> int | None:
    """Число слайдов, заданное пользователем (от 1 до MAX_SLIDES), или None — решает модель."""
    limit = config.MAX_SLIDES
    wanted = from_prompt(wishes)
    if form_count:
        if wanted and wanted != form_count:
            warnings.append(f"В промпте указано {wanted} слайдов, в поле — {form_count}. "
                            "Использовано значение из поля.")
        return form_count          # диапазон уже проверен в main.py
    if wanted and wanted > limit:
        warnings.append(f"В промпте указано слайдов: {wanted}. Максимум — {limit}, "
                        f"создано {limit}.")
        return limit
    return wanted