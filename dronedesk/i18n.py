"""Which language she speaks, and how the clock is read.

Two settings (ui.language, ui.clock_format) and one rule: in English nothing Russian reaches the voice or the bubble.

How the English version works (see also dronedesk/commands/english.py):
- in: an English phrase is rewritten into the Russian command phrase the engine already knows;
- the tools keep their Russian sentences (every fact, test and framing rule stays as it is), and
- out: `localize` turns what is about to be said or shown into English, sentence by sentence, from the catalog in
  dronedesk/i18n_en.py. A sentence the catalog does not know is never spoken in Russian: it is dropped and logged, and if
  nothing is left she says plainly that this answer is not translated yet.

Her own lines are written in English from the start (dronedesk/voicelines/en_*.py), so they pass through untouched.

The clock: "auto" is 24 hours in Russian (the CIS and Europe) and 12 hours in English (the US); either can be set by hand
in the settings. Russian 12-hour times read "7:30 вечера".
"""

from __future__ import annotations

import logging
import re
import threading

log = logging.getLogger("dronedesk.i18n")

LANGUAGES = ("ru", "en")
CLOCKS = ("auto", "24h", "12h")

_state = {"lang": "ru", "clock": "auto"}
_lock = threading.Lock()
_missed: list[str] = []  # the Russian sentences the catalog did not know, for the log and the tests


def set_language(lang: str, clock: str = "auto") -> None:
    with _lock:
        _state["lang"] = lang if lang in LANGUAGES else "ru"
        _state["clock"] = clock if clock in CLOCKS else "auto"


def lang() -> str:
    return _state["lang"]


def en() -> bool:
    return _state["lang"] == "en"


def twelve_hour() -> bool:
    clock = _state["clock"]
    return clock == "12h" or (clock == "auto" and _state["lang"] == "en")


def T(ru: str, english: str) -> str:
    """The text in the current language: T("Настройки", "Settings")."""
    return english if en() else ru


# ---------------------------------------------------------------- the clock

def clock(hour: int, minute: int) -> str:
    """"19:30", "7:30 PM" or "7:30 вечера", by the language and the setting."""
    if not twelve_hour():
        return f"{hour}:{minute:02d}"
    h12 = hour % 12 or 12
    if en():
        return f"{h12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"
    part = "ночи" if hour < 5 else "утра" if hour < 12 else "дня" if hour < 17 else "вечера"
    return f"{h12}:{minute:02d} {part}"


def clock_text(text: str) -> str:
    """"19:30" in a sentence of hers -> the reading the setting asks for."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m:
        return text
    h, mm = int(m.group(1)), int(m.group(2))
    return clock(h, mm) if h < 24 and mm < 60 else text


_RU_CLOCK = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?!\d|:\d)")
_RU_CLOCK_BEFORE = re.compile(r"(?:\bв|\bна|\bдо|\bк|\bСейчас|\bсейчас)\s$")
_RU_NOT_A_CLOCK = re.compile(r"\b(?:Ставлю|ставлю|Перематываю|перематываю|Осталось|осталось|секундомер\w*|Видео|видео)\b")


def _ru_twelve(text: str) -> str:
    """Russian with the 12-hour clock: a time of day after "в", "на", "до", "сейчас" ("в 19:30" -> "в 7:30 вечера"). A
    sentence about a position in a video or a countdown ("ставлю на 3:14", "осталось 4:12") is left as it is."""
    if _RU_NOT_A_CLOCK.search(text):
        return text

    def swap(m: re.Match[str]) -> str:
        if not _RU_CLOCK_BEFORE.search(text[:m.start()]):
            return m.group(0)
        h, mm = int(m.group(1)), int(m.group(2))
        return clock(h, mm) if h < 24 and mm < 60 else m.group(0)
    return _RU_CLOCK.sub(swap, text)


# ---------------------------------------------------------------- what is said and shown

_CYRILLIC = re.compile(r"[А-Яа-яЁё]")
_SENTENCE = re.compile(r"(?<=[.!?…])\s+(?=[«\"(A-ZА-ЯЁ0-9])")


def has_russian(text: str) -> bool:
    return bool(_CYRILLIC.search(text))


_EN_QUOTED = re.compile(r"“[^”]*”")
_LATIN = re.compile(r"[A-Za-z]")


def english_with_names(text: str) -> bool:
    """Her English with the user's own Russian names in it ("Clicked “Файл”.", "Oh, I'm seeing File Explorer, in the
    “Загрузки” folder."): every Russian letter sits inside “…”, the quotes of her English (her Russian uses «…»), and
    the rest is English. No catalog knows such a sentence, and none is needed: it is said as it is."""
    outside = _EN_QUOTED.sub("", text)
    return not has_russian(outside) and bool(_LATIN.search(outside))


# English sentences of hers that carry a Russian name ("Opening Википедия."). A text is localized more than once on its
# way to the bubble and the voice; the second time such a sentence looked untranslated and was thrown away, and she said
# "I can't say that in English yet" about a command she had just carried out (nori.log, 13.11.2026).
_said: list[str] = []


def localize(text: str, kind: str = "") -> str:
    """What she is about to say or show, in her language. Russian: as it is (with the 12-hour clock if chosen). English:
    each Russian sentence through the catalog; one it does not know is left out (and logged), never said in Russian."""
    if not text:
        return text
    if not en():
        return _ru_twelve(text) if twelve_hour() else text
    from .i18n_en import translate_sentence

    lines_out: list[str] = []
    for line in text.split("\n"):
        if not has_russian(line) or english_with_names(line):
            lines_out.append(line)
            continue
        kept: list[str] = []
        for sentence in _SENTENCE.split(line.strip()):
            if not has_russian(sentence) or english_with_names(sentence):
                kept.append(sentence)
                continue
            english = translate_sentence(sentence)
            if english is None and any(known.rstrip(".!?…") in sentence for known in _said):  # her manner may have added ", boss"
                kept.append(sentence)  # "Opening Википедия, boss.": English already, only the name is the user's own
                continue
            if english is None:
                with _lock:
                    if sentence not in _missed:
                        _missed.append(sentence)
                        del _missed[:-200]
                log.warning("no English for: %s", sentence)
                continue
            if english:
                kept.append(english)
                if has_russian(english):  # a name the user gave in Russian stays as it is inside her English
                    with _lock:
                        if english not in _said:
                            _said.append(english)
                            del _said[:-200]
        if kept:
            lines_out.append(" ".join(kept))
    out = "\n".join(lines_out).strip()
    if out:
        return out
    return "Sorry, that didn't work." if kind == "error" else "I can't say that in English yet."


def missed() -> list[str]:
    with _lock:
        return list(_missed)


# ---------------------------------------------------------------- the interface

_STATES_EN = {"Отключён": "Off", "Сплю": "Sleeping", "Жду обращения": "Waiting to be called", "Слушаю...": "Listening...",
              "Думаю...": "Thinking...", "Выполняю команду...": "Running a command...", "Говорю": "Speaking",
              "Ошибка": "Error"}


def state_label(state) -> str:
    """The assistant's state as the tray and the bubble write it ("Слушаю..." / "Listening...")."""
    value = getattr(state, "value", str(state))
    return _STATES_EN.get(value, value) if en() else value
