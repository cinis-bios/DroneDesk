"""Text normalisation for spoken Russian.

Speech recognisers disagree about surface form: Vosk writes everything as
lowercase words ("три минуты четырнадцать секунд"), Whisper writes digits and
punctuation ("3:14", "Открой Chrome."). Everything downstream works on one
shape: lowercase, ё folded to е, punctuation stripped except the ':' inside a
timestamp, and runs of number words collapsed into number tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PUNCT = re.compile(r"[^\w\s:%.,-]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, fold ё, drop punctuation that carries no meaning, squash spaces."""
    t = text.lower().replace("ё", "е")
    t = _PUNCT.sub(" ", t)
    # A trailing sentence stop is noise; a dot or comma between digits is not.
    t = re.sub(r"(?<!\d)[.,]|[.,](?!\d)", " ", t)
    t = re.sub(r"(?<!\d)-|-(?!\d)", " ", t)
    t = re.sub(r"(?<!\d):|:(?!\d)", " ", t)  # "запиши заметку: купить молоко": only the colon of a time stays
    return _SPACES.sub(" ", t).strip()


# ---------------------------------------------------------------- numbers

# Cardinal forms, every case a recogniser is likely to produce. Explicit word
# lists rather than stems: a stem like "сем" would read "семья" as 7.
_CARDINALS: dict[int, tuple[str, ...]] = {
    0: ("ноль", "нуль", "нуля", "нулю", "нулем"),
    1: ("один", "одна", "одно", "одну", "одного", "одной", "одному", "одним", "одном"),
    2: ("два", "две", "двух", "двум", "двумя"),
    3: ("три", "трех", "трем", "тремя"),
    4: ("четыре", "четырех", "четырем", "четырьмя"),
    5: ("пять", "пяти", "пятью"),
    6: ("шесть", "шести", "шестью"),
    7: ("семь", "семи", "семью"),
    8: ("восемь", "восьми", "восемью", "восьмью"),
    9: ("девять", "девяти", "девятью"),
    10: ("десять", "десяти", "десятью"),
    11: ("одиннадцать", "одиннадцати"),
    12: ("двенадцать", "двенадцати"),
    13: ("тринадцать", "тринадцати"),
    14: ("четырнадцать", "четырнадцати"),
    15: ("пятнадцать", "пятнадцати"),
    16: ("шестнадцать", "шестнадцати"),
    17: ("семнадцать", "семнадцати"),
    18: ("восемнадцать", "восемнадцати"),
    19: ("девятнадцать", "девятнадцати"),
    20: ("двадцать", "двадцати"),
    30: ("тридцать", "тридцати"),
    40: ("сорок", "сорока"),
    50: ("пятьдесят", "пятидесяти"),
    60: ("шестьдесят", "шестидесяти"),
    70: ("семьдесят", "семидесяти"),
    80: ("восемьдесят", "восьмидесяти"),
    90: ("девяносто", "девяноста"),
    100: ("сто", "ста"),
    200: ("двести", "двухсот"),
    300: ("триста", "трехсот"),
    400: ("четыреста", "четырехсот"),
    500: ("пятьсот", "пятисот"),
    600: ("шестьсот", "шестисот"),
    700: ("семьсот", "семисот"),
    800: ("восемьсот", "восьмисот"),
    900: ("девятьсот", "девятисот"),
    1000: ("тысяча", "тысячи", "тысячу", "тысяч", "тысячей"),
}

# Ordinal stems; endings are appended below ("двадцать седьмую минуту").
_ORDINAL_STEMS: dict[int, tuple[str, ...]] = {
    1: ("перв",), 2: ("втор",), 4: ("четверт",), 5: ("пят",), 6: ("шест",),
    7: ("седьм",), 8: ("восьм",), 9: ("девят",), 10: ("десят",),
    11: ("одиннадцат",), 12: ("двенадцат",), 13: ("тринадцат",), 14: ("четырнадцат",),
    15: ("пятнадцат",), 16: ("шестнадцат",), 17: ("семнадцат",), 18: ("восемнадцат",),
    19: ("девятнадцат",), 20: ("двадцат",), 30: ("тридцат",), 40: ("сороков",),
    50: ("пятидесят",), 60: ("шестидесят",), 70: ("семидесят",), 80: ("восьмидесят",),
    90: ("девяност",), 100: ("сот",),
}
_ORDINAL_ENDINGS = ("ый", "ой", "ая", "ую", "ое", "ого", "ому", "ым", "ом", "ые", "ых", "ыми", "ий", "ее", "ие")
_THIRD = ("третий", "третья", "третье", "третью", "третьего", "третьей", "третьему", "третьим", "третьем")

_WORD_VALUE: dict[str, tuple[int, bool]] = {}
for _value, _forms in _CARDINALS.items():
    for _form in _forms:
        _WORD_VALUE[_form] = (_value, False)
for _value, _stems in _ORDINAL_STEMS.items():
    for _stem in _stems:
        for _ending in _ORDINAL_ENDINGS:
            _WORD_VALUE.setdefault(_stem + _ending, (_value, True))
for _form in _THIRD:
    _WORD_VALUE[_form] = (3, True)

_HALF = {"полтора": 1.5, "полторы": 1.5, "полутора": 1.5}


def _place(value: int) -> int:
    if value >= 1000:
        return 4
    if value >= 100:
        return 3
    if value >= 20:
        return 2
    if value >= 10:
        return 1  # teens fill the tens *and* units slots
    return 0


@dataclass(frozen=True)
class Token:
    text: str
    number: float | None = None
    ordinal: bool = False

    @property
    def is_number(self) -> bool:
        return self.number is not None


def tokenize(text: str) -> list[Token]:
    """Split normalised text into words, merging spoken number runs into one token.

    "сто девяносто четвертую" -> Token(number=194, ordinal=True).
    "три четырнадцать" stays two numbers (3, 14): a second units-or-teens word
    after a units word starts a new number rather than being added - which is
    what makes "поставь на три четырнадцать" readable as 3:14.
    """
    words = normalize(text).split()
    out: list[Token] = []
    run: list[tuple[int, bool, str]] = []

    def flush() -> None:
        if not run:
            return
        total, current, ordinal = 0, 0, False
        for value, is_ordinal, _w in run:
            if value == 1000:
                total += (current or 1) * 1000
                current = 0
            else:
                current += value
            ordinal = is_ordinal
        out.append(Token(" ".join(w for _v, _o, w in run), float(total + current), ordinal))
        run.clear()

    for word in words:
        if word in _HALF:
            flush()
            out.append(Token(word, _HALF[word], False))
            continue
        hit = _WORD_VALUE.get(word)
        if hit is None and re.fullmatch(r"\d+(?:[.,]\d+)?", word):
            flush()
            out.append(Token(word, float(word.replace(",", "."))))
            continue
        if hit is None:
            flush()
            out.append(Token(word))
            continue
        value, is_ordinal = hit
        if run:
            last_value, last_ordinal, _ = run[-1]
            joins = (
                not last_ordinal
                and (
                    (value == 1000 and last_value < 1000)
                    or (_place(value) < _place(last_value) and not (_place(value) == 1 and _place(last_value) != 3))
                )
                and not (last_value < 10 and value < 1000)
            )
            if not joins:
                flush()
        run.append((value, is_ordinal, word))
        if is_ordinal:
            flush()  # an ordinal always closes its number: "двадцать седьмую"
    flush()
    return out


def as_int(value: float | None) -> int | None:
    if value is None or value != int(value):
        return None
    return int(value)
