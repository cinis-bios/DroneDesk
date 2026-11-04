"""Name lookup tolerant of Russian case endings and Latin/Cyrillic spelling.

"Открой музыку" has to find the alias saved as "музыка"; "открой Telegram"
and "открой телеграм" are the same program. Rather than teaching every
catalogue every form, a lookup tries a short, ordered list of candidate
spellings of the spoken name until one is known.
"""

from __future__ import annotations

from .normalize import normalize

# Accusative/genitive/prepositional endings -> nominative, tried in order.
_ENDINGS = (
    ("ку", "ка"), ("гу", "га"), ("ху", "ха"), ("цу", "ца"),
    ("ую", "ая"), ("юю", "яя"),
    ("у", "а"), ("ю", "я"), ("у", ""), ("а", ""), ("е", "а"), ("е", ""), ("и", "а"), ("ы", "а"), ("и", "я"),
    ("ов", ""), ("ей", "ь"), ("ой", "а"), ("ом", ""),
)

_LATIN_TO_CYR = [
    ("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("yu", "ю"), ("ya", "я"),
    ("oo", "у"), ("ee", "и"), ("ou", "ау"), ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"),
    ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"), ("j", "дж"), ("k", "к"), ("l", "л"), ("m", "м"),
    ("n", "н"), ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"),
    ("v", "в"), ("w", "в"), ("x", "кс"), ("y", "и"), ("z", "з"),
]


def to_cyrillic(text: str) -> str:
    """Rough phonetic transliteration, only ever used as one more lookup key."""
    out = text
    for latin, cyr in _LATIN_TO_CYR:
        out = out.replace(latin, cyr)
    return out


def candidates(name: str) -> list[str]:
    """Spellings to try, most literal first."""
    base = normalize(name)
    for prefix in ("папку ", "программу ", "приложение ", "сайт "):
        if base.startswith(prefix):
            base = base[len(prefix):]
    out: list[str] = []

    def add(value: str) -> None:
        value = value.strip()
        if value and value not in out:
            out.append(value)

    add(base)
    words = base.split()
    if words:
        last = words[-1]
        for ending, replacement in _ENDINGS:
            if last.endswith(ending) and len(last) - len(ending) >= 2:
                add(" ".join(words[:-1] + [last[: -len(ending)] + replacement]))
    for value in list(out):
        if any("a" <= ch <= "z" for ch in value):
            add(to_cyrillic(value))
    for value in list(out):
        add(value.replace(" ", ""))
    return out
