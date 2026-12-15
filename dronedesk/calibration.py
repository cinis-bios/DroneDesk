"""Name calibration: how the recogniser writes THIS drone's name when THIS user says it.

The short names are the weak spot: a synthetic voice through Qwen3-ASR gave "Ви" as "день", "две" or "ви", "Эн" as "н",
"Син" as "тим", "тень" or nothing at all, and the same name came out differently depending on the words after it. Typing
more spellings in by hand does not scale, so the user says the name a few times and the spellings that came out are
learned.

The user says "<имя>, <фраза>" three times, a different harmless phrase each time ("который час", "какая сегодня дата",
"сколько времени"). A name alone is a bad sample (a one-word clip is where the recogniser guesses or drops it); a fixed
phrase teaches only how the name sounds in front of that phrase. What stands in front of the phrase is the name as
heard. Nothing is stored but those few words: no audio, no full phrase.

What is kept is decided strictly. A spelling must come out at least twice (a different one every time is the
recogniser guessing), it must not be something that may never be a name (the assistant's `rejects`: another drone's
name, a word that starts a command, a conjunction), and it must actually help: with it added the phrase has to wake her
(the assistant's `would_wake_with`). A learned spelling is WEAK: it wakes her only in front of a command that would
actually run, so an ordinary word that the recogniser makes of a name never wakes her on its own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .commands.normalize import normalize
from . import i18n
from .i18n import T

# Harmless commands the engine knows (so the whole chain can be judged), and that nothing runs for during calibration.
PROMPTS = ("который час", "какая сегодня дата", "сколько времени")
PROMPTS_EN = ("what time is it", "what is the date", "how much battery is left")  # no apostrophes: normalize() drops them
_AFTER_NAME = re.compile(r"^(?P<name>.*?)\s*(?:" + "|".join(re.escape(p) for p in PROMPTS) + r")$")
_AFTER_NAME_EN = re.compile(r"^(?P<name>.*?)\s*(?:" + "|".join(re.escape(p) for p in PROMPTS_EN) + r")$")


def _prompts() -> tuple[str, ...]:
    return PROMPTS_EN if i18n.en() else PROMPTS
MAX_NAME_WORDS = 2
MIN_REPEATS = 2  # a spelling heard once is a guess
MAX_LEARNED = 8  # per drone: the newest stay


@dataclass
class Attempt:
    heard: str  # the whole phrase as written (normalised); "" when nothing was written
    name: str = ""  # the part in front of the phrase
    status: str = ""  # silent | unclear | no_name | known | new | rejected
    why: str = ""  # for "rejected": why this spelling cannot be learned
    wakes: bool = False  # would she have woken for this phrase with what she knows now


@dataclass
class NameCalibration:
    character_name: str
    call_name: str
    judge: Callable[[str], str]  # the name part alone -> "strong" | "weak" | "" (what she already knows)
    would_wake: Callable[[str], bool]  # the whole phrase -> would she have woken
    would_wake_with: Callable[[list[str], str], bool]  # ... if these spellings were known as well
    rejects: Callable[[str], str]  # a spelling -> why it may not be learned ("" = fine)
    rounds: int = 3
    max_attempts: int = 6
    attempts: list[Attempt] = field(default_factory=list)
    live: str = ""  # the phrase being said right now (partial reading)
    on_change: Callable[[], None] | None = None

    # ------------------------------------------------------------ hearing

    @property
    def prompt(self) -> str:
        """What to say next: the name and the next phrase ("" when it is over)."""
        if self.done:
            return ""
        prompts = _prompts()
        return f"{self.call_name}, {prompts[len(self.attempts) % len(prompts)]}"

    @property
    def done(self) -> bool:
        """Three tries are enough when they settled something. When new spellings came out but none came out twice, the
        recogniser may only need more samples to show a pattern: up to `max_attempts`."""
        n = len(self.attempts)
        if n >= self.max_attempts:
            return True
        return n >= self.rounds and not self._wants_more()

    def _wants_more(self) -> bool:
        return bool(self._counts()) and not self.repeated()

    @property
    def progress(self) -> str:
        if self.done:
            return T("Готово.", "Done.")
        n = len(self.attempts)
        if n >= self.rounds:
            return T(f"Попытка {n + 1} из {self.max_attempts}: написание пока каждый раз разное, нужно ещё несколько образцов.",
                     f"Attempt {n + 1} of {self.max_attempts}: the spelling differs every time so far, a few more samples are needed.")
        return T(f"Попытка {n + 1} из {self.rounds}", f"Attempt {n + 1} of {self.rounds}")

    def partial(self, text: str) -> None:
        self.live = normalize(text)
        self._changed()

    def hear(self, text: str, _second: str = "") -> Attempt | None:
        """One phrase, as the recogniser wrote it. None once the calibration is over."""
        if self.done:
            return None
        self.live = ""
        heard = normalize(text)
        attempt = Attempt(heard=heard)
        m = (_AFTER_NAME_EN if i18n.en() else _AFTER_NAME).match(heard)
        if not heard:
            attempt.status = "silent"
        elif m:
            attempt.name = m.group("name").strip()
        elif len(heard.split()) <= MAX_NAME_WORDS:
            attempt.name = heard  # only the name was said (or only the name was written)
        else:
            attempt.status = "unclear"  # a longer phrase that is not the prompt
        if heard and not attempt.status:
            words = attempt.name.split()
            if not words:
                attempt.status = "no_name"  # the phrase and nothing in front of it: the name was not written at all
            elif len(words) > MAX_NAME_WORDS:
                attempt.status = "unclear"
            elif self.judge(attempt.name):
                attempt.status = "known"
            else:
                attempt.why = self.rejects(attempt.name)
                attempt.status = "rejected" if attempt.why else "new"
        attempt.wakes = bool(heard) and self.would_wake(heard)
        self.attempts.append(attempt)
        self._changed()
        return attempt

    # ------------------------------------------------------------ result

    def _counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for a in self.attempts:
            if a.status == "new":
                counts[a.name] = counts.get(a.name, 0) + 1
        return counts

    def _helps(self, name: str) -> bool:
        """With this spelling known, does a phrase that did not wake her now wake her?"""
        return any(not a.wakes and self.would_wake_with([name], a.heard) for a in self.attempts if a.name == name)

    def repeated(self) -> list[str]:
        counts = self._counts()
        return sorted((n for n, c in counts.items() if c >= MIN_REPEATS), key=lambda n: -counts[n])

    def learnable(self) -> list[str]:
        """The spellings worth keeping: heard at least twice, and helping, the most often heard first."""
        return [n for n in self.repeated() if self._helps(n)][:4]

    @property
    def understood_now(self) -> int:
        return sum(1 for a in self.attempts if a.wakes)

    @property
    def understood_after(self) -> int:
        learn = self.learnable()
        return sum(1 for a in self.attempts if a.wakes or (learn and self.would_wake_with(learn, a.heard)))

    def summary(self) -> str:
        n = len(self.attempts)
        if not n:
            return ""
        learn = self.learnable()
        if i18n.en():
            return self._summary_en(n, learn)
        if learn:
            forms = ", ".join(f"«{f}»" for f in learn)
            return (f"Сейчас она откликнулась бы на {self.understood_now} из {n}. Я запомню написание {forms}: "
                    f"тогда {self.understood_after} из {n}. Оно работает перед командой («{self.call_name}, открой ютуб»), "
                    "а одно имя без команды по-прежнему будит только клик или горячая клавиша.")
        if self.understood_now == n:
            return f"Имя «{self.call_name}» и так узнаётся: {n} из {n}. Добавлять нечего."
        if all(a.status in ("silent", "no_name") for a in self.attempts):
            return ("Имя не записалось ни разу: распознаватель его теряет. Говорите ближе и чётче; если не помогает, "
                    "зовите кликом по персонажу или горячей клавишей.")
        lead = f"Сейчас она откликнулась бы на {self.understood_now} из {n}. " if self.understood_now else ""
        rejected = [a for a in self.attempts if a.status == "rejected"]
        repeated = self.repeated()
        if repeated:
            return (f"{lead}«{repeated[0]}» повторяется, но не помогает: распознаватель сливает его со следующим словом. "
                    "Звать надёжнее кликом по персонажу или горячей клавишей.")
        seen = [name for name in self._counts()][:3]
        if seen:
            return (f"{lead}{'Остальные разы' if lead else 'Каждый раз'} написание выходило разным "
                    f"({', '.join(f'«{s}»' for s in seen)}): запоминать нечего, "
                    "это угадывание. Попробуйте ещё раз, говоря ближе, а звать надёжнее кликом или горячей клавишей.")
        if rejected:
            return f"{lead}«{rejected[0].name}» запомнить нельзя: {rejected[0].why}. Звать лучше кликом или горячей клавишей."
        return f"{lead}Нового написания не набралось. Попробуйте ещё раз."

    def _summary_en(self, n: int, learn: list[str]) -> str:
        if learn:
            forms = ", ".join(f"“{f}”" for f in learn)
            return (f"Right now she would answer {self.understood_now} of {n}. I'll remember the spelling {forms}: then "
                    f"{self.understood_after} of {n}. It works in front of a command (“{self.call_name}, open YouTube”); her name "
                    "alone still wakes her only with a click or the hotkey.")
        if self.understood_now == n:
            return f"The name “{self.call_name}” is already recognised: {n} of {n}. Nothing to add."
        if all(a.status in ("silent", "no_name") for a in self.attempts):
            return ("The name was never written down: the recogniser loses it. Speak closer and more clearly; if that "
                    "doesn't help, call her with a click or the hotkey.")
        lead = f"Right now she would answer {self.understood_now} of {n}. " if self.understood_now else ""
        rejected = [a for a in self.attempts if a.status == "rejected"]
        repeated = self.repeated()
        if repeated:
            return (f"{lead}“{repeated[0]}” repeats but doesn't help: the recogniser merges it with the next word. "
                    "A click or the hotkey is a more reliable way to call her.")
        seen = [name for name in self._counts()][:3]
        if seen:
            spellings = ", ".join(f"“{s}”" for s in seen)
            return (f"{lead}{'The other times' if lead else 'Every time'} the spelling came out different ({spellings}): "
                    "nothing to remember, it's guessing. Try again speaking closer; a click or the hotkey is more reliable.")
        if rejected:
            return f"{lead}“{rejected[0].name}” can't be learned: {rejected[0].why}. Better call her with a click or the hotkey."
        return f"{lead}No new spelling came up. Try again."

    def describe(self, attempt: Attempt) -> str:
        """One line for the dialog."""
        if i18n.en():
            if attempt.status == "silent":
                return "heard nothing"
            if attempt.status == "no_name":
                return f"“{attempt.heard}”: the name wasn't written"
            if attempt.status == "unclear":
                return f"“{attempt.heard}”: couldn't tell where the name is"
            if attempt.status == "known":
                how = "at once" if self.judge(attempt.name) == "strong" else "in front of a command"
                return f"“{attempt.name}”: already known, calls her {how}"
            if attempt.status == "rejected":
                return f"“{attempt.name}”: {attempt.why}"
            return f"“{attempt.name}”: a new spelling"
        if attempt.status == "silent":
            return "ничего не услышала"
        if attempt.status == "no_name":
            return f"«{attempt.heard}»: имя не записалось"
        if attempt.status == "unclear":
            return f"«{attempt.heard}»: не разобрала, где имя"
        if attempt.status == "known":
            how = "сразу" if self.judge(attempt.name) == "strong" else "перед командой"
            return f"«{attempt.name}»: уже знаю, зовёт {how}"
        if attempt.status == "rejected":
            return f"«{attempt.name}»: {attempt.why}"
        return f"«{attempt.name}»: новое написание"

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()
