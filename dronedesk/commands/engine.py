"""Text -> outcome, deterministically. No LLM is ever consulted here.

match() returns one of:
  Call(tool, params)   - a registered tool to run now, with validated-shape params
  Ask(question, resume)- something specific is missing; resume(answer) finishes it
  Reply(text)          - a complete answer that needs no tool ("Не нашла «X»")
  NoMatch()            - genuinely not a command; the caller may try the local LLM

Rules run in a fixed priority order and the first one that claims the phrase
wins. Ordering is the whole design: "выключи звук" must reach volume before
it reaches "выключи <app>", and "поставь на паузу" must reach pause before it
reaches seek.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from .. import i18n
from . import english
from .context import ActionContext
from .custom import MAX_PHRASE, MAX_STEPS
from .intent import simplify
from .normalize import normalize
from .outcomes import Ask, Call, Compound, NoMatch, Outcome, Plan, Reply  # noqa: F401 - the outcomes are imported from here everywhere
from .parsers import (clock_time, format_number, parse_duration, parse_keys, parse_level, parse_timestamp, seconds_until,
                      split_duration)
from .partf import PartFRules
from .productivity import ProductivityRules
from .workspace import WorkspaceRules

# ---------------------------------------------------------------- targets


@dataclass(frozen=True)
class Target:
    kind: str  # "url" | "app" | "folder" | "uri"
    value: str  # url, launch id, filesystem path, shell uri
    label: str  # what DroneDesk says out loud


class Resolver(Protocol):
    def resolve(self, name: str) -> Target | None: ...

    def has_alias(self, name: str) -> bool: ...


# ---------------------------------------------------------------- engine

_OPEN = r"(?:открой|откройте|открыть|запусти|запустить|зайди на|зайди в|перейди на|перейди в|покажи)"
_CLOSE = r"(?:закрой|закрыть|выруби|заверши|завершить)"
# What people call the thing that is playing; "включи видео" means "resume it", not "search for видео".
_MEDIA = r"(?:видео|ролик\w*|клип\w*|музык\w*|трек\w*|песн\w*|композици\w*|воспроизведени\w*|плеер\w*|фильм\w*|стрим\w*)"
_SEEK = r"(?:поставь|перемотай|промотай|перейди|начни|включи|запусти|воспроизведи|мотни|давай)"


class Engine(ProductivityRules, WorkspaceRules, PartFRules):
    def __init__(self, resolver: Resolver, clock: Callable[[], float] = time.time, music: str = "youtube") -> None:
        self.resolver = resolver
        self.clock = clock
        self.entities = None  # entities.EntityStore: known names, set by the application (see entities.py)
        self.music = music  # where "включи <песню>" goes: "yandex" (the app on this PC) or "youtube"
        self.context = ActionContext(clock)  # what she did a moment ago (commands/context.py): "теперь найди…", "включи первый"
        self.custom = None  # custom.CustomStore: the user's own phrases, set by the application (see commands/custom.py)
        self._following = False
        self._rules: list[tuple[str, Callable[[str], Outcome | None]]] = [
            ("assistant.stop", self._stop),
            ("assistant.sleep", self._sleep),
            ("help", self._help),
            ("time", self._time),
            ("assistant.character", self._switch_character),
            ("assistant.repeat", self._repeat),
            ("assistant.quiet", self._quiet),
            ("assistant.easter", self._easter),
            ("part_f", self._part_f),  # docs/V3_PLAN.md Part F: the journal, rules by voice, watches (commands/partf.py)
            ("context.follow_up", self._follow_up),
            ("productivity.reminders", self._p_reminders),
            ("focus", self._focus),
            ("timer", self._timer),
            ("system.battery", self._battery),
            ("calc", self._calc),
            ("system.power", self._power),
            ("workspace.voice", self._voice_volume),
            ("workspace.stopwatch", self._stopwatch),
            ("workspace.repeating", self._repeating),
            ("productivity.agenda", self._p_agenda),
            ("workspace.plans", self._plans),
            ("productivity.memory", self._p_memory),
            ("workspace.facts", self._facts),
            ("workspace.tasks", self._tasks),
            ("workspace.notes", self._notes),
            ("productivity.connectors", self._p_connectors),
            ("productivity.mail", self._p_mail),
            ("workspace.google", self._google),
            ("productivity.documents", self._p_documents),
            ("productivity.open_about", self._p_open_about),
            ("workspace.office", self._office),
            ("workspace.clipboard", self._clipboard),
            ("workspace.editing", self._editing),
            ("workspace.windows", self._window_moves),
            ("player.mood", self._mood_music),
            ("player.playlists", self._named_playlist),
            ("memory.save", self._remember),
            ("memory.forget", self._forget),
            ("volume.mute", self._mute),
            ("volume", self._volume),
            ("brightness", self._brightness),
            ("player", self._player),
            ("media.pause", self._pause),
            ("media.play", self._play),
            ("media.next", self._next),
            ("media.previous", self._previous),
            ("media.recent", self._recent_songs),
            ("media.now_playing", self._now_playing),
            ("media.seek_relative", self._seek_relative),
            ("media.seek", self._seek),
            ("screen", self._screen),
            ("keys.press", self._press),
            ("keys.type", self._type),
            ("system.screenshot", self._screenshot),
            ("system.lock", self._lock),
            ("system.load", self._load),
            ("windows", self._windows),
            ("browser.tabs", self._tabs),
            ("scroll", self._scroll),
            ("telegram.send", self._telegram),
            ("telegram.open_chat", self._telegram_chat),
            ("music", self._music),
            ("web.youtube", self._youtube),
            ("productivity.reveal", self._p_reveal),
            ("productivity.files", self._p_files),
            ("productivity.web", self._p_web),
            ("web.search", self._search),
            ("files.create_folder", self._create_folder),
            ("productivity.projects", self._p_projects),
            ("open", self._open),
            ("close", self._close),
        ]

    # ------------------------------------------------------------- entry

    def understand(self, raw: str) -> str:
        """What the rules actually see after address, politeness and request frames are peeled off."""
        if i18n.en():
            return english.to_russian(raw) or english.normalize_en(raw)
        return simplify(raw)

    # ------------------------------------------------------------- English (see commands/english.py)

    _EN_CONNECTOR = re.compile(r"\s+(?:and then|then|and also|and)\s+")

    def _english(self, raw: str) -> Outcome:
        """An English phrase: rewritten into the Russian command phrase, matched by the rules below. Two commands joined
        by "and" are rewritten one by one; a phrase no rule claims is no command (the language model answers it)."""
        ru = english.to_russian(raw)
        if ru is None:
            pieces = [p for p in self._EN_CONNECTOR.split(english.normalize_en(raw)) if p.strip()]
            parts = [english.to_russian(p) for p in pieces] if len(pieces) > 1 else []
            if not parts or any(p is None for p in parts):
                return NoMatch(raw)
            ru = " и ".join(parts)
        return self._answers_in_english(self._match_russian(ru), raw)

    def _answers_in_english(self, outcome: Outcome, raw: str) -> Outcome:
        """Her question waits for an answer the Russian rule can read: "five minutes" -> "5 минут", "yes" -> "да"."""
        if isinstance(outcome, NoMatch):
            return NoMatch(raw)
        if isinstance(outcome, Ask) and outcome.resume is not None:
            resume = outcome.resume
            return Ask(outcome.question, resume=lambda answer: self._answers_in_english(resume(english.answer_ru(answer)), answer))
        return outcome

    _CONNECTOR = re.compile(r"\s+(?:и потом|а потом|и затем|а затем|потом|затем|а также|и еще|и ещё|и)\s+")
    # tools that are never part of a compound: they need their own confirmation or are not a command in themselves
    _SOLO = frozenset({"telegram.send", "assistant.sleep", "assistant.stop", "assistant.character", "assistant.repeat",
                       "assistant.quiet", "assistant.easter",
                       "memory.save_alias", "memory.forget_alias", "system.shutdown", "system.restart",
                       "system.power_cancel", "memory.forget_all", "notes.clear"})

    def match(self, raw: str) -> Outcome:
        own = self._custom(raw)
        if own is not None:
            return own
        if i18n.en():
            return self._english(raw)
        return self._match_russian(raw)

    # ------------------------------------------------------------- the user's own commands (commands/custom.py)

    def _custom(self, raw: str) -> Outcome | None:
        """The user's own phrase, said exactly: its steps, each read by the ordinary rules. In either language."""
        if self.custom is None:
            return None
        command = self.custom.find(raw, simplify(raw), english.normalize_en(raw))
        if command is None:
            return None
        calls: list[Call] = []
        for step in command.steps:
            call = self._custom_step(step)
            if call is None:
                return Reply("Один из шагов этой команды я больше не понимаю. Поправь её в списке своих команд.", ok=False)
            calls.append(call)
        return calls[0] if len(calls) == 1 else Compound(calls)

    # Steps about herself that a routine may hold (docs/IDEAS_PLAN.md item 4: "study time" = notes, music, quiet mode on):
    # they change nothing outside her and ask nothing.
    ROUTINE_SELF = frozenset({"assistant.quiet"})

    def _custom_step(self, step: str) -> Call | None:
        """One step as a tool call, or None: only a plain command counts. Not a question, not a command to her
        herself ("спи", "стоп") except quiet mode, not one of those that always go alone with their own confirmation."""
        readings = [simplify(step)]
        ru = english.to_russian(step)
        if ru:
            readings.append(simplify(ru))
        for text in readings:
            if not text:
                continue
            outcome = self._single(text)
            if isinstance(outcome, Call) and outcome.tool in self.ROUTINE_SELF:
                return outcome
            if isinstance(outcome, Call) and outcome.tool not in self._SOLO and not outcome.tool.startswith("assistant."):
                return outcome
        return None

    def check_custom(self, phrase: str, steps: list[str], replaces: str = "") -> str:
        """Why this command cannot be saved (in Russian, for the editor), or "" when it can."""
        key = normalize(phrase)
        if len(key) < 3:
            return "Фраза слишком короткая."
        if len(phrase.strip()) > MAX_PHRASE:
            return f"Фраза длиннее {MAX_PHRASE} знаков."
        if self.custom is not None and normalize(replaces) != key and self.custom.find(phrase) is not None:
            return "Такая фраза уже есть."
        built_in = self._single(simplify(phrase), guess=False) if simplify(phrase) else None
        if isinstance(built_in, Call) and (built_in.tool in self._SOLO or built_in.tool.startswith("assistant.")):
            return "Эта фраза уже управляет самой помощницей. Выберите другую."
        steps = [s for s in steps if s.strip()]
        if not steps:
            return "Нужен хотя бы один шаг."
        if len(steps) > MAX_STEPS:
            return f"Не больше {MAX_STEPS} шагов."
        for step in steps:
            if self.custom is not None and self.custom.find(step, simplify(step)) is not None:
                return f"Шаг «{step.strip()}» — это другая своя команда. Шагом может быть только обычная команда."
            if self._custom_step(step) is None:
                return f"Шаг «{step.strip()}» я не понимаю как обычную команду."
        return ""

    def _match_russian(self, raw: str) -> Outcome:
        text = simplify(raw)
        if not text:
            return NoMatch(raw)
        flow = self.workflow(text)  # steps that pass results along: before "и" splits them into unrelated commands
        if flow is not None:
            return flow
        compound = self._compound(text)
        if compound is not None:
            return compound
        return self._single(text, raw)

    def _single(self, text: str, raw: str = "", guess: bool = True) -> Outcome:
        self._guessing = guess
        for _name, rule in self._rules:
            outcome = rule(text)
            if outcome is not None:
                return outcome
        return NoMatch(raw or text)

    def _compound(self, text: str) -> Compound | None:
        """Split at "и", "потом", "затем" - but only when every part is, on its own, a clean command. A rule's
        guess ("включи <неизвестное>" is a song) never counts, so "найди хлеб и масло" stays one search."""
        pieces = [p.strip() for p in self._CONNECTOR.split(text) if p.strip()]
        if len(pieces) < 2:
            return None
        calls: list[Call] = []
        for piece in pieces:
            outcome = self._single(piece, guess=False)
            if not isinstance(outcome, Call) or outcome.tool in self._SOLO or outcome.tool.startswith("assistant."):
                return None
            calls.append(outcome)
        return Compound(calls)

    # ------------------------------------------------------------ follow-ups (commands/context.py)

    _THEN = r"(?:теперь|тогда)"
    _THERE = r"(?:там|здесь|тут|на н[её]м|в н[её]м)"
    _FIND_OR_PLAY = r"(?P<verb>найди|поищи|ищи|покажи|включи|поставь|запусти)"
    _OWN_PLACE = re.compile(r"\b(?:ютуб\w*|youtube|гугл\w*|google|яндекс\w*|интернет\w*|сети|браузер\w*|файл\w*|папк\w*|"
                            r"телеграм\w*|почт\w*|письм\w*|диск\w*|документ\w*)\b")

    def _follow_up(self, t: str) -> Outcome | None:
        """A phrase that leans on the last command: "теперь найди Imagine Dragons" after YouTube was opened searches
        YouTube, "включи первый" plays the first result of that search. Only with a word that says so ("теперь", "там",
        "первый"): a plain "найди X" stays an ordinary search. A phrase that is a command of its own ("теперь включи
        музыку", "теперь найди файл отчёт") is that command; one that names its own place is left to the other rules."""
        if self._following:
            return None
        recent = self.context.recent()
        first = re.fullmatch(rf"(?:{self._THEN}\s+)?(?:включи|открой|запусти|поставь|покажи|давай)\s+(?:сам\w+\s+)?перв\w+"
                             r"(?:\s+(?:результат|ролик|видео|видос|клип|вариант))?", t)
        if first:
            if recent is not None and recent.place == "youtube" and recent.params.get("query"):
                return Call("web.youtube", {"query": recent.params["query"], "play": True}, intent="web.youtube.play")
            return Reply("Сначала найди видео, потом попроси включить первый результат.")
        m = (re.fullmatch(rf"{self._THEN}\s+{self._FIND_OR_PLAY}\s+(?:{self._THERE}\s+)?(?P<q>.+)", t)
             or re.fullmatch(rf"{self._FIND_OR_PLAY}\s+{self._THERE}\s+(?P<q>.+)", t)
             or re.fullmatch(rf"{self._FIND_OR_PLAY}\s+(?P<q>.+?)\s+{self._THERE}", t))
        if not m:
            return None
        verb, query = m.group("verb"), m.group("q").strip()
        plain = f"{verb} {query}"
        self._following = True
        try:
            sure = self._single(plain, guess=False)  # a command in its own right wins over the context
            own = isinstance(sure, Ask) or (isinstance(sure, Reply) and sure.ok) or (isinstance(sure, Call) and sure.tool != "web.search")
            if own:  # "not found" is no command of its own: the context may know what was meant
                return sure
            place = recent.place if recent is not None else ""
            if place in ("youtube", "music") and not self._OWN_PLACE.search(query) and self.resolver.resolve(query) is None:
                play = verb in ("включи", "поставь", "запусти")
                if place == "music":
                    return Call("music.play", {"query": query}, intent="music.play")
                return Call("web.youtube", {"query": query, **({"play": True} if play else {})},
                            intent="web.youtube.play" if play else "web.youtube")
            outcome = self._single(plain)  # no place to lean on: the phrase without "теперь" / "там"
            return None if isinstance(outcome, NoMatch) else outcome
        finally:
            self._following = False

    # ------------------------------------------------------------ assistant

    def _stop(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(стоп|хватит|замолчи|молчи|помолчи|тихо|достаточно|отмена|отбой)", t):
            return Call("assistant.stop", intent="assistant.stop")
        return None

    def _sleep(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(спи|иди спать|отдыхай|не слушай|перестань слушать|засыпай|пока)", t):
            return Call("assistant.sleep", intent="assistant.sleep")
        return None

    def _help(self, t: str) -> Outcome | None:
        if re.search(r"\b(что ты умеешь|что ты можешь|список команд|какие (есть )?команды)\b|^помощь$", t):
            return Call("assistant.help", intent="help")
        return None

    def _time(self, t: str) -> Outcome | None:
        if re.search(r"\b(сколько (сейчас )?времени(?! осталось)|который (сейчас )?час|сколько время|какое (сейчас )?время)\b", t):
            return Call("system.time", intent="time")
        if re.search(r"\b(какое (сегодня )?число|какая (сегодня )?дата|какой сегодня день)\b", t):
            return Call("system.date", intent="date")
        return None

    # ------------------------------------------------- timers, battery, sums, power

    _SET = r"(?:поставь|поставить|включи|запусти|заведи|засеки|установи|выставь|сделай|создай)"
    _TIMER_WORD = r"(?:таймер\w*|будильник\w*|напоминани\w*)"

    _EGG_PHRASES = (
        ("real", r"(?:ты )?(?:настоящ\w+|реальн\w+|живо[йе]|живая)(?: на самом деле)?"),
        ("best", r"кто (?:из вас )?(?:лучше|лучший|самый лучший)(?: дрон)?|кто (?:из вас )?круче"),
        ("secret", r"(?:расскажи|скажи) (?:мне )?(?:свой )?секрет|у тебя есть секрет"),
        ("sing", r"(?:ты )?(?:споешь|спой)(?: (?:мне )?(?:песню|что нибудь))?"),
    )

    def _easter(self, t: str) -> Outcome | None:
        """Secret phrases: what she answers depends on who she is (dronedesk/eggs.py), so only the key travels."""
        for key, pattern in self._EGG_PHRASES:
            if re.fullmatch(pattern, t):
                return Call("assistant.easter", {"key": key}, intent="assistant.easter")
        return None

    def _quiet(self, t: str) -> Outcome | None:
        """Quiet mode: answers only in the bubble ("тихий режим", "отвечай только текстом"), and back ("говори вслух")."""
        if re.fullmatch(r"(?:(?:включи|поставь|перейди в|давай|хочу) )?(?:тихий|беззвучный) режим|режим тишины|"
                        r"(?:включи|поставь|перейди в) режим тишины|(?:отвечай|пиши) (?:только )?(?:текстом|в пузыре|буквами)|"
                        r"не отвечай голосом|без голоса|не говори вслух|(?:говори|отвечай) без голоса", t):
            return Call("assistant.quiet", {"on": True}, intent="assistant.quiet")
        if re.fullmatch(r"(?:(?:выключи|отключи|убери|закончи) )(?:тихий|беззвучный) режим|(?:выключи|отключи|убери) режим тишины|"
                        r"(?:говори|отвечай) (?:голосом|вслух)|включи голос|(?:можешь )?говорить", t):  # "можешь" is peeled off first
            return Call("assistant.quiet", {"on": False}, intent="assistant.quiet")
        return None

    def _repeat(self, t: str) -> Outcome | None:
        if re.fullmatch(r"повтори(?:м)?(?: (?:еще раз|последнее|это|что (?:ты )?(?:сказал\w*|говорил\w*)))?"  # "повторим": a misreading
                        r"|что ты (?:сказал\w*|говорил\w*)(?: только что)?|как ты сказал\w*", t):
            return Call("assistant.repeat", intent="assistant.repeat")
        return None

    _FOCUS = r"(?:режим\s+)?(?:фокус\w*|фокусировк\w*)"

    def _focus(self, t: str) -> Outcome | None:
        """Focus mode (dronedesk/focus.py): "фокус на 50 минут", "выключи фокус", "сколько осталось фокуса"."""
        if re.fullmatch(rf"(?:выключи|останови|заверши|отмени|закончи|сними|хватит)\s+{self._FOCUS}|{self._FOCUS}\s+(?:выключи|стоп|всё|все)", t):
            return Call("focus.stop", intent="focus.stop")
        if re.fullmatch(rf"сколько\s+(?:еще\s+|ещё\s+)?(?:осталось\s+)?(?:до\s+конца\s+)?{self._FOCUS}(?:\s+осталось)?", t):
            return Call("focus.status", intent="focus.status")
        m = re.fullmatch(rf"(?:включи|начни|запусти|давай|поставь)?\s*{self._FOCUS}(?:\s+(?P<rest>на\s+.+))?", t)
        if not m:
            return None
        rest = m.group("rest") or ""
        if not rest:
            return Call("focus.start", {}, intent="focus.start")
        seconds = parse_duration(rest)
        if seconds is None:
            return Ask("На сколько минут фокус?", lambda a: (Call("focus.start", {"minutes": max(5, round(parse_duration(a) / 60))},
                                                                   intent="focus.start") if parse_duration(a) else
                                                              Reply("Не поняла, на сколько.", ok=False)))
        return Call("focus.start", {"minutes": max(5, min(240, round(seconds / 60)))}, intent="focus.start")

    def _timer(self, t: str) -> Outcome | None:
        """Timers ("таймер на 5 минут"), reminders ("напомни через час позвонить маме") and alarms ("будильник на 7:30")."""
        # "админи" is how the recogniser writes "отмени" (measured on synthetic speech)
        m = re.fullmatch(rf"(?:отмени|отмена|админи|удали|убери|сбрось|выключи|останови|сними)\s+(?P<all>все\s+)?(?P<kind>{self._TIMER_WORD})"
                         r"(?:\s+(?:про|о|на|с)\s+(?P<label>.+))?", t)
        if m:
            label = (m.group("label") or "").strip()
            if m.group("kind").startswith("будильник") and not label:
                label = "будильник"
            everything = bool(m.group("all")) or m.group("kind") in ("таймеры", "будильники", "напоминания")
            params: dict[str, Any] = {"everything": True} if everything else ({"label": label} if label else {})
            return Call("timer.cancel", params, intent="timer.cancel")
        if re.fullmatch(r"сколько (?:еще |ещё )?(?:осталось|времени осталось)(?: (?:на|до) " + self._TIMER_WORD + r")?"
                        r"|(?:какие|покажи|скажи|есть ли)(?: у меня)? " + self._TIMER_WORD + r"(?: есть| стоят| поставлены)?"
                        r"|что на таймере|сколько до (?:таймера|будильника)", t):
            return Call("timer.status", intent="timer.status")

        reminder = re.search(r"\bнапомн(?:и|ить|ю)\b", t)  # "напомню": what the recogniser writes for "напомни"
        alarm = re.match(rf"(?:{self._SET}\s+)?будильник\w*(?:\s+(?P<rest>.+))?$", t) or re.match(
            r"разбуди(?: меня)?\s+(?P<rest>.+)", t)
        timer = re.match(rf"(?:{self._SET}\s+)?таймер\w*(?:\s+(?P<rest>.+))?$", t) or re.match(
            r"засеки\s+(?P<rest>.+)", t)
        if alarm:
            rest = alarm.group("rest") or ""
            if re.search(r"\bчерез\b", rest):  # "разбуди меня через двадцать минут": a length, not a time of day
                seconds, _label = split_duration(rest)
                if seconds is not None:
                    return self._set_timer(seconds, "", "alarm")
            at = clock_time(t) or self._bare_hour(re.sub(r"^(?:на|в)\s+", "", rest))  # the whole phrase: "на семь вечера" needs its "на"
            if at is None:
                return Ask("На какое время поставить будильник?", lambda a: self._alarm_at(a) or Reply("Не поняла время.", ok=False))
            return self._set_timer(seconds_until(at[0], at[1], self.clock()), "", "alarm")
        if timer:
            rest = timer.group("rest") or ""
            seconds, label = split_duration(rest)  # "на 5 минут", "на час": the "на" is what makes a bare "час" a length
            if seconds is None:
                if re.search(r"\b(?:дн\w*|сутки|суток|недел\w*|месяц\w*|год\w*)\b", rest):
                    return Reply("Так надолго я не поставлю: самое большее двое суток.", ok=False)
                return Ask("На сколько поставить таймер?", lambda a: self._timer_for(a) or Reply("Не поняла срок.", ok=False))
            return self._set_timer(seconds, label, "timer")
        if reminder:
            rest = re.sub(r"\bнапомн(?:и|ить|ю)\b(?:\s+мне)?|\bмне\b", " ", t, count=1)
            rest = re.sub(r"\s+", " ", rest).strip()
            at = clock_time(rest)
            if at is not None:
                seconds, label = seconds_until(at[0], at[1], self.clock()), at[2]
            else:
                seconds, label = split_duration(rest)
            label = re.sub(r"^(?:о том,? )?что\s+", "", label.strip())
            if seconds is not None and label:
                return self._set_timer(seconds, label, "reminder")
            if seconds is not None:
                return Ask("О чём напомнить?", lambda a: self._set_timer(seconds, a.strip(), "reminder"))
            if label:
                return Ask(f"Через сколько напомнить: «{label}»?",
                           lambda a: self._remind_in(a, label) or Reply("Не поняла срок.", ok=False))
        return None

    @staticmethod
    def _bare_hour(text: str) -> tuple[int, int, str] | None:
        """"на семь" / "на семь тридцать" after the word "будильник": the word already says it is a time of day."""
        from .normalize import as_int, tokenize

        numbers = [as_int(x.number) for x in tokenize(text) if x.is_number]
        if len(numbers) == 1 and numbers[0] is not None and 0 <= numbers[0] <= 23:
            return numbers[0], 0, ""
        if len(numbers) == 2 and None not in numbers and 0 <= numbers[0] <= 23 and 0 <= numbers[1] <= 59:  # type: ignore[operator]
            return numbers[0], numbers[1], ""  # type: ignore[return-value]
        return None

    def _alarm_at(self, answer: str) -> Outcome | None:
        at = clock_time(answer) or self._bare_hour(answer)
        return self._set_timer(seconds_until(at[0], at[1], self.clock()), "", "alarm") if at else None

    def _timer_for(self, answer: str) -> Outcome | None:
        seconds, label = split_duration(answer)
        return self._set_timer(seconds, label, "timer") if seconds is not None else None

    def _remind_in(self, answer: str, label: str) -> Outcome | None:
        at = clock_time(answer)
        if at is not None:
            return self._set_timer(seconds_until(at[0], at[1], self.clock()), label, "reminder")
        seconds, _rest = split_duration(answer)
        return self._set_timer(seconds, label, "reminder") if seconds is not None else None

    @staticmethod
    def _set_timer(seconds: int, label: str, kind: str) -> Outcome:
        from ..timers import MAX_SECONDS

        if seconds < 1:
            return Reply("Срок получился нулевой, поставить нечего.", ok=False)
        if seconds > MAX_SECONDS:
            return Reply("Так надолго я не поставлю: самое большее двое суток.", ok=False)
        params: dict[str, Any] = {"seconds": seconds, "kind": kind}
        if label.strip():
            params["label"] = label.strip()
        return Call("timer.set", params, intent="timer.set")

    def _battery(self, t: str) -> Outcome | None:
        if re.fullmatch(
            r"(?:сколько|какой|какая)(?: сейчас)?(?: у меня)?(?: процентов)?(?: (?:заряд\w*|батаре\w*|аккумулятор\w*))+(?: осталось| сейчас)*"
            r"|(?:покажи|скажи|проверь|узнай)(?: мне)?(?: (?:уровень|процент\w*))? (?:заряд\w*|батаре\w*)(?: батареи| аккумулятора)?"
            r"|(?:как|что с|что там с)(?: там)?(?: моя| у меня)? (?:батаре\w*|заряд\w*)"
            r"|заряд(?: батареи)?|батарея|уровень заряда|сколько осталось (?:заряда|батареи)|сколько заряда|на сколько процентов заряжен\w*",
            t,
        ):
            return Call("system.battery", intent="system.battery")
        return None

    _OPERATORS = {"плюс": "+", "прибавить": "+", "минус": "-", "отнять": "-", "вычесть": "-",
                  "умножить": "*", "умножь": "*", "помножить": "*", "разделить": "/", "раздели": "/", "поделить": "/",
                  "подели": "/"}

    def _calc(self, t: str) -> Outcome | None:
        """"сколько будет два плюс два", "посчитай пятнадцать процентов от двух тысяч": spoken sums, words or digits."""
        from .normalize import tokenize

        # "только будет": how the recogniser writes "сколько будет" now and then (the sum itself must still be a sum)
        m = re.fullmatch(r"(?:скажи )?(?:(?:сколько|только|скока) будет|сколько получится|сколько станет|посчитай|вычисли|реши)"
                         r"\s+(?P<expr>.+)", t)
        if not m:
            return None
        expr = m.group("expr")
        percent = re.fullmatch(r"(?P<p>.+?)\s+процент\w*\s+от\s+(?P<n>.+)", expr)
        if percent:
            p, n = (self._single_number(percent.group(k)) for k in ("p", "n"))
            return None if p is None or n is None else Reply(f"{format_number(n * p / 100)}.")
        square = re.fullmatch(r"(?P<n>.+?)\s+в\s+(?P<power>квадрате|кубе)", expr)
        if square:
            n = self._single_number(square.group("n"))
            return None if n is None else Reply(f"{format_number(n ** (2 if square.group('power') == 'квадрате' else 3))}.")
        values: list[float | str] = []
        for token in tokenize(expr):
            if token.is_number:
                if values and not isinstance(values[-1], str):
                    return None  # two numbers in a row: not a sum we can read
                values.append(float(token.number))  # type: ignore[arg-type]
            elif token.text in self._OPERATORS:
                if not values or isinstance(values[-1], str):
                    return None
                values.append(self._OPERATORS[token.text])
            elif token.text == "на" and values and isinstance(values[-1], str) and values[-1] in "*/":
                continue  # "умножить на", "разделить на"
            else:
                return None
        if len(values) < 3 or isinstance(values[-1], str):
            return None
        # multiplication and division first, then addition and subtraction
        numbers: list[float] = [values[0]]  # type: ignore[list-item]
        adds: list[str] = []
        for op, number in zip(values[1::2], values[2::2]):
            if op in ("*", "/"):
                if op == "/" and number == 0:
                    return Reply("На ноль делить нельзя.", ok=False)
                left = numbers.pop()
                numbers.append(left * number if op == "*" else left / number)  # type: ignore[operator]
            else:
                adds.append(op)  # type: ignore[arg-type]
                numbers.append(number)  # type: ignore[arg-type]
        result = numbers[0]
        for op, number in zip(adds, numbers[1:]):
            result = result + number if op == "+" else result - number
        return Reply(f"{format_number(result)}.")

    @staticmethod
    def _single_number(text: str) -> float | None:
        from .normalize import tokenize

        tokens = tokenize(text)
        return tokens[0].number if len(tokens) == 1 and tokens[0].is_number else None

    _COMPUTER = r"(?:мой\s+)?(?:компьютер|комп|пк|ноутбук)"

    def _power(self, t: str) -> Outcome | None:
        if re.fullmatch(rf"(?:выключи|выруби|отключи)\s+{self._COMPUTER}|заверши работу(?:\s+{self._COMPUTER})?", t):
            return Call("system.shutdown", intent="system.shutdown")
        if re.fullmatch(rf"(?:перезагрузи|перезапусти)\s+{self._COMPUTER}", t):
            return Call("system.restart", intent="system.restart")
        if re.fullmatch(r"(?:отмени|отмена|отмените)\s+(?:выключение|перезагрузку|завершение работы)(?:\s+компьютера)?"
                        rf"|не выключ(?:ай|и)(?:\s+{self._COMPUTER})?", t):
            return Call("system.power_cancel", intent="system.power_cancel")
        return None

    # --------------------------------------------------------------- memory

    _THING =r"(?:персонажа|персонаж|дрона|дрон|аватара|аватар|аватарку|помощника|героя)"
    # verbs that can only mean "another drone" before a drone's name, and verbs that usually mean something else
    _SWITCH_VERBS = (r"(?:переключись|переключи|переключиться|смени|сменить|поменяй|поменять|позови|выбери|выбрать|"
                     r"стань|будь|теперь ты|ты теперь)")
    _MAYBE_SWITCH_VERBS = r"(?:включи|открой|запусти|поставь|покажи|давай|хочу|верни|режим)"

    def _switch_character(self, t: str) -> Outcome | None:
        """Another drone, by an explicit command only: "переключись на Ви", "смени персонажа на джей", "стань Узи",
        and the looser "открой Син" / "включи Узи" when nothing on this PC is called that (a program wins)."""
        from ..characters import find_character

        def call(character) -> Call:
            return Call("assistant.character", {"id": character.id}, intent="assistant.character")

        m = re.fullmatch(rf"{self._SWITCH_VERBS}(?:\s+(?P<thing>{self._THING}))?(?:\s+на)?(?:\s+(?P<who>.+))?", t)
        if m:
            who, thing = (m.group("who") or "").strip(), m.group("thing")
            character = find_character(who) if who else None
            if character is not None:
                return call(character)
            if thing or (who and re.match(r"(?:стань|будь|теперь ты|ты теперь)\b", t)):
                # "смени персонажа" / "выбери дрона": which one?
                def resume(answer: str) -> Outcome:
                    chosen = find_character(answer)
                    return call(chosen) if chosen else Reply("Не поняла, какого дрона. Есть Узи, V, N, J и Cyn.", ok=False)

                if not who:
                    return Ask("Какого дрона: Узи, V, N, J или Cyn?", resume)
                return Reply(f"Не знаю дрона «{who}». Есть Узи, V, N, J и Cyn.", ok=False)
            return None  # "переключись на следующее окно" is not ours
        m = re.fullmatch(rf"{self._MAYBE_SWITCH_VERBS}(?:\s+(?P<thing>{self._THING}))?(?:\s+на)?\s+(?P<who>\S+)", t)
        if m:
            who, thing = m.group("who"), m.group("thing")
            character = find_character(who, loose=bool(thing))
            if character is not None and (thing or self.resolver.resolve(who) is None):  # a real program of that name wins
                return call(character)
            if thing:  # "включи персонажа абв": they did say a character, so this is no program or song
                return Reply(f"Не знаю дрона «{who}». Есть Узи, V, N, J и Cyn.", ok=False)
        return None

    def _remember(self, t: str) -> Outcome | None:
        m = re.fullmatch(
            r"(?:запомни|сохрани|добавь)\s+(?P<target>.+?)\s+(?:как|под названием|под именем|под словом)\s+(?P<alias>.+)",
            t,
        )
        if not m:
            return None
        target_text, alias = m.group("target").strip(), m.group("alias").strip()
        if re.match(r"^(https?://|www\.)|^[\w-]+\.[a-z]{2,}(/|$)", target_text):
            url = target_text if target_text.startswith("http") else f"https://{target_text}"
            target = Target("url", url, target_text)
        else:
            target = self.resolver.resolve(target_text)
        if target is None:
            return Reply(f"Не нашла «{target_text}», поэтому не могу это запомнить.", ok=False)
        return Call(
            "memory.save_alias",
            {"alias": alias, "kind": target.kind, "value": target.value, "label": target.label},
            intent="memory.save",
        )

    def _forget(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:забудь|удали|убери)\s+(?:название\s+|ярлык\s+|из памяти\s+)?(?P<alias>.+)", t)
        if m and self.resolver.has_alias(m.group("alias")):
            return Call("memory.forget_alias", {"alias": m.group("alias")}, intent="memory.forget")
        return None

    # --------------------------------------------------------------- volume

    def _mute(self, t: str) -> Outcome | None:
        if re.search(r"\b(выключи|отключи|убери|вырубай|выруби)\s+(весь\s+)?звук\b|^без звука$|^мьют$", t):
            return Call("volume.mute", {"on": True}, intent="volume.mute")
        if re.search(r"\b(включи|верни)\s+звук\b|^со звуком$", t):
            return Call("volume.mute", {"on": False}, intent="volume.unmute")
        return None

    def _volume(self, t: str) -> Outcome | None:
        about_volume = bool(re.search(r"\b(громкост\w*|звук\w*)\b", t))
        down = re.search(r"\b(убав\w*|уменьш\w*|понизь|понизить|сбав\w*|потише|тише)\b", t)
        up = re.search(r"\b(прибав\w*|увелич\w*|повысь|повысить|погромче|громче)\b", t)
        level = parse_level(t)
        if down and (about_volume or re.search(r"\b(потише|тише)\b", t)):
            return Call("volume.change", {"delta": -(level or 10)}, intent="volume.down")
        if up and (about_volume or re.search(r"\b(погромче|громче)\b", t)):
            return Call("volume.change", {"delta": level or 10}, intent="volume.up")
        if re.search(r"\bгромкост\w*\b", t):
            if level is not None:
                return Call("volume.set", {"level": level}, intent="volume.set")
            if re.search(r"\b(какая|сколько)\b", t):
                return Call("volume.get", intent="volume.get")
            if re.search(r"\b(на максимум|максимальн\w*|на полную)\b", t):
                return Call("volume.set", {"level": 100}, intent="volume.set")
        return None

    def _brightness(self, t: str) -> Outcome | None:
        if not re.search(r"\bяркост\w*\b", t):
            return None
        level = parse_level(t)
        if re.search(r"\b(убав\w*|уменьш\w*|понизь|сбав\w*|темнее|потемнее)\b", t):
            return Call("brightness.change", {"delta": -(level or 10)}, intent="brightness.down")
        if re.search(r"\b(прибав\w*|увелич\w*|повысь|ярче|поярче)\b", t):
            return Call("brightness.change", {"delta": level or 10}, intent="brightness.up")
        if level is not None:
            return Call("brightness.set", {"level": level}, intent="brightness.set")
        if re.search(r"\b(на максимум|максимальн\w*|на полную)\b", t):
            return Call("brightness.set", {"level": 100}, intent="brightness.set")
        return None

    # ---------------------------------------------------------------- media

    # Words that can only mean a mood of music; the weak ones ("тихую", "быструю") only next to "музыку"/"что-нибудь", so
    # "давай быстрее" or "включи тихий режим" never start music.
    _CALM = r"спокойн\w*|расслабляющ\w*|лаунж|чилл\w*"
    _CALM_WEAK = r"медленн\w*|тих\w*|мягк\w*"
    _ENERGETIC = r"энергичн\w*|бодр\w*|заводн\w*|танцевальн\w*|ритмичн\w*|драйвов\w*|в[её]сел\w*"
    _ENERGETIC_WEAK = r"быстр\w*|громк\w*"
    _MUSIC = r"музык\w*|песн\w*|трек\w*|мелоди\w*"
    _FOR_CALM = r"для\s+(?:отдыха|сна|релакса|расслабления|учёбы|учебы|работы|чтения)"
    _FOR_ENERGY = r"для\s+(?:тренировки|спорта|бега|зарядки|танцев|уборки)"

    def _mood_music(self, t: str) -> Outcome | None:
        """"Включи что-нибудь спокойное" / "поставь бодрую музыку" / "музыку для тренировки": a list from the user's own
        songs (media/moods.py)."""
        verb = r"(?:включи|поставь|запусти|сыграй)\s+(?:мне\s+)?"
        some = r"что[\s-]?(?:нибудь|то)\s+"
        tail = rf"(?:\s+(?:{self._MUSIC}|из\s+мо(?:ей|их)\s+\w+))*"
        for mood, strong, weak, purpose in (("calm", self._CALM, self._CALM_WEAK, self._FOR_CALM),
                                             ("energetic", self._ENERGETIC, self._ENERGETIC_WEAK, self._FOR_ENERGY)):
            if (re.fullmatch(rf"{verb}(?:{some})?(?:{strong}){tail}", t)
                    or re.fullmatch(rf"{verb}(?:{some}(?:{weak})|(?:{weak})\s+(?:{self._MUSIC})){tail}", t)
                    or re.fullmatch(rf"{verb}(?:{some}|(?:{self._MUSIC})\s+)?{purpose}", t)):
                return Call("player.mood", {"mood": mood}, intent="player.mood")
        return None

    def _named_playlist(self, t: str) -> Outcome | None:
        """Saving a playlist must precede the general 'remember X as Y' rule."""
        verb = r"(?:включи|включить|поставь|запусти|запустить|давай|играй|сыграй)"
        # "поставь плейлист" with no name is the one that comes with the program: the whole soundtrack, in its order
        drones = r"(?:дронов[\s-]+убийц\w*|murder\s+drones)"
        whose = r"(?:весь\s+|наш\s+|мой\s+|свой\s+|этот\s+)?"
        if re.fullmatch(rf"{verb}\s+{whose}плейлист(?:\s+(?:{drones}|саундтрек\w*|ост|ost))?"
                        rf"|{verb}\s+{whose}(?:саундтрек\w*|ост|ost)(?:\s+{drones})?", t):
            return Call("player.soundtrack", intent="player.soundtrack")
        m = re.fullmatch(rf"{verb}\s+(?:мой\s+|свой\s+)?плейлист\s+(?P<name>.+)", t)
        if m:
            return Call("player.playlist", {"name": m.group("name")}, intent="player.playlist")
        m = re.fullmatch(r"(?:сохрани|сохранить)\s+(?:(?:текущую\s+)?очередь\s+как\s+)?плейлист\s+(?P<name>.+)", t)
        if m:
            return Call("player.playlist_save", {"name": m.group("name")}, intent="player.playlist_save")
        if re.fullmatch(r"(?:какие|что за)\s+(?:у меня\s+)?(?:есть\s+)?плейлисты(?:\s+(?:есть|у меня))*"
                        r"|(?:покажи|назови|перечисли)\s+(?:мои\s+|все\s+)?плейлисты|список\s+плейлистов", t):
            return Call("player.playlists", intent="player.playlists")
        return None

    def _player(self, t: str) -> Outcome | None:
        """The DroneDesk player: its window, the user's own albums, where the music comes from, shuffle and repeat."""
        verb = r"(?:включи|включить|поставь|запусти|запустить|давай|играй|сыграй)"
        player = r"(?:плеер\w*|проигрывател\w*|музыкальн\w+ плеер\w*)"
        if re.fullmatch(rf"(?:покажи|открой|верни|разверни)\s+{player}", t):
            return Call("player.view", {"mode": "show"}, intent="player.view")
        if re.fullmatch(rf"(?:скрой|спрячь|убери|закрой)\s+{player}", t):
            return Call("player.view", {"mode": "hidden"}, intent="player.view")
        if re.fullmatch(rf"(?:сверни|уменьши)\s+{player}", t):
            return Call("player.view", {"mode": "collapsed"}, intent="player.view")
        if re.fullmatch(r"(?:покажи|открой|разверни)\s+(?:плейлист\w*|список\s+(?:песен|треков)|треклист)", t):
            return Call("player.view", {"mode": "expanded"}, intent="player.view")
        if re.fullmatch(rf"{verb}\s+(?:альбом\s+)?(?:пилот\w*|pilot)(?:\s+альбом)?", t):  # the soundtrack's first album
            return Call("player.album", {"query": "pilot"}, intent="player.album")
        # "включи первый волюм", "поставь волюм 2", "включи третий том", "включи альбом volume one"
        from ..media.library import volume_number

        m = re.fullmatch(rf"{verb}\s+(?P<q>.+)", t)
        if m and volume_number(m.group("q")) is not None and not re.search(r"громк|звук", t):
            return Call("player.album", {"query": m.group("q")}, intent="player.album")
        m = re.fullmatch(rf"{verb}\s+(?:мой\s+|свой\s+)?альбом\s+(?P<q>.+)", t)
        if m:
            return Call("player.album", {"query": m.group("q")}, intent="player.album")
        if re.fullmatch(r"(?:какие|что за|сколько)\s+(?:у меня\s+)?(?:есть\s+)?альбом\w*(?:\s+(?:у меня|есть))*"
                        r"|(?:покажи|назови|перечисли)\s+(?:мои\s+|все\s+)?альбомы|список\s+альбомов", t):
            return Call("player.albums", intent="player.albums")
        m = (re.fullmatch(rf"{verb}\s+(?:мою|свою)\s+(?:песн\w+|трек)\s+(?P<q>.+)", t)
             or re.fullmatch(rf"{verb}\s+(?:(?:песн\w+|трек)\s+)?(?P<q>.+?)\s+(?:из|с)\s+(?:моих|своих|моей музыки|"
                             rf"моих файлов|компьютера|компа|плеера|моей папки)", t))
        if m and not re.fullmatch(r"музык\w*", m.group("q")):
            return Call("player.track", {"query": m.group("q")}, intent="player.track")
        if re.fullmatch(rf"{verb}\s+(?:мою|свою|локальн\w+|скачанн\w+)\s+музык\w*"
                        rf"|{verb}\s+музык\w*\s+(?:с|из)\s+(?:компьютера|компа|папки|плеера|ноутбука)"
                        rf"|{verb}\s+(?:мои|свои)\s+(?:песни|треки|файлы)", t):
            return Call("player.album", {"query": ""}, intent="player.album")
        sources = (("yandex", r"яндекс\w*(?:\s+музык\w*)?"), ("spotify", r"спотифа\w*|спотифай\w*|spotify"),
                   ("browser", r"браузер\w*|хром\w*|ютуб\w*|youtube"))
        for key, words in sources:
            if re.fullmatch(rf"(?:{verb}|переключи\w*)\s+(?:музык\w*\s+)?(?:из|с|в|на)\s+(?:{words})", t):
                return Call("player.source", {"source": key}, intent="player.source")
        if re.fullmatch(r"(?:перемешай|перемешать|включи\s+(?:перемешивание|шафл|случайн\w+ порядок))(?:\s+(?:песни|треки|музыку|плейлист))?", t):
            return Call("player.shuffle", {"on": True}, intent="player.shuffle")
        if re.fullmatch(r"(?:выключи\s+(?:перемешивание|шафл)|играй\s+по\s+порядку|по\s+порядку)", t):
            return Call("player.shuffle", {"on": False}, intent="player.shuffle")
        if re.fullmatch(rf"(?:повтори|повторяй|включи\s+повтор\w*|поставь\s+на\s+повтор)\s+(?:эт\w+\s+)?(?:песн\w*|трек\w*)|{verb}\s+(?:эт\w+\s+)?(?:песн\w*|трек\w*)\s+на\s+повтор", t):
            return Call("player.repeat", {"mode": "one"}, intent="player.repeat")
        if re.fullmatch(r"(?:включи\s+повтор\w*|повторяй\s+(?:альбом|вс[её]|плейлист))(?:\s+альбом\w*)?", t):
            return Call("player.repeat", {"mode": "all"}, intent="player.repeat")
        if re.fullmatch(r"(?:выключи|отключи|убери)\s+повтор\w*", t):
            return Call("player.repeat", {"mode": "off"}, intent="player.repeat")
        return None

    def _pause(self, t: str) -> Outcome | None:
        if re.fullmatch(
            # "пауза", "поставь на паузу", "поставь видео на паузу", "нажми на паузу", "паузу на видео"
            rf"(?:(?:поставь|поставить|включи|сделай|нажми|нажать|жми|жмякни)\s+)?(?:{_MEDIA}\s+)?(?:на\s+)?пауз\w*(?:\s+{_MEDIA})?"
            # "останови видео", "выключи музыку" (not "выключи звук": that is volume.mute, and звук is not media)
            rf"|(?:останови|остановить|приостанови|приостановить|стопни)(?:\s+{_MEDIA})?"
            rf"|(?:выключи|отключи|заглуши)\s+{_MEDIA}"
            rf"|стоп\s+{_MEDIA}",
            t,
        ):
            return Call("media.pause", intent="media.pause")
        return None

    def _play(self, t: str) -> Outcome | None:
        if re.fullmatch(
            # a bare verb, or a verb and a media word: "продолжи", "включи видео", "запусти музыку"
            rf"(?:продолжи|продолжай|продолжить|возобнови|возобновить|воспроизведи|воспроизвести|играй|играть|"
            rf"включи|включить|запусти|запустить|поставь|давай)(?:\s+{_MEDIA})+(?:\s+(?:дальше|снова|еще раз|обратно))?"
            r"|(?:продолжи|продолжай|возобнови|воспроизведи|играй|сними с паузы|сними паузу|снять с паузы)"
            r"(?:\s+(?:играть|дальше|снова))?"
            # "плей", "нажми плей", "жми на плей"
            r"|(?:(?:нажми|жми|нажать)\s+)?(?:на\s+)?(?:плей|плэй|плеи|play)"
            r"|включи\s+(?:видео|музыку|ролик)\s+обратно",
            t,
        ):
            words = t.split(None, 1)
            if words[0] in ("запусти", "запустить") and len(words) > 1 and self.resolver.has_alias(words[1]):
                return None  # the user saved "музыка" as a shortcut: "запусти музыку" opens it
            return Call("media.play", intent="media.play")
        return None

    def _next(self, t: str) -> Outcome | None:
        if re.fullmatch(
            rf"(?:следующ\w+|некст|дальше|давай дальше|скип)(?:\s+{_MEDIA})?"
            rf"|(?:переключи|включи|давай|поставь|запусти|перейди на)\s+следующ\w+(?:\s+{_MEDIA})?"
            rf"|(?:переключи|пропусти|скипни|скип)(?:\s+{_MEDIA})?",
            t,
        ):
            return Call("media.next", intent="media.next")
        return None

    def _previous(self, t: str) -> Outcome | None:
        if re.fullmatch(
            rf"(?:предыдущ\w+|прошл\w+)(?:\s+{_MEDIA})?"
            rf"|(?:верни|включи|поставь|давай|запусти|перейди на)\s+(?:предыдущ\w+|прошл\w+)(?:\s+{_MEDIA})?"
            rf"|(?:верни|вернись)\s+(?:назад|на предыдущ\w+)",
            t,
        ):
            return Call("media.previous", intent="media.previous")
        return None

    def _recent_songs(self, t: str) -> Outcome | None:
        """"Что это была за песня?" / "что играло до этого" and "последние песни" (media/history.py)."""
        if re.fullmatch(r"(?:а\s+)?(?:что|какая)\s+(?:это\s+)?(?:была|был|играла|играл)\s+(?:за\s+)?(?:песня|трек|музыка)"
                        r"(?:\s+(?:до\s+этого|перед\s+этой|только\s+что))?"
                        r"|(?:что\s+(?:за\s+)?|какая\s+|какой\s+)(?:песня|трек)\s+(?:была|играла|был|играл)(?:\s+(?:до\s+этого|перед\s+этой|только\s+что))?"
                        r"|что\s+(?:играло|было)\s+(?:до\s+этого|перед\s+этим|только\s+что)"
                        r"|как\s+называлась\s+(?:эта\s+|та\s+|прошлая\s+|предыдущая\s+)?(?:песня|трек)", t):
            return Call("media.recent", {}, intent="media.recent")
        if re.fullmatch(r"(?:что|какие\s+песни|какие\s+треки)\s+(?:играло|играли|звучало)\s+(?:сегодня|недавно)"
                        r"|(?:покажи\s+|назови\s+)?(?:последние|недавние)\s+(?:песни|треки)"
                        r"|что\s+я\s+слушал\w*\s+(?:сегодня|недавно)", t):
            return Call("media.recent", {"count": 5}, intent="media.recent")
        return None

    def _now_playing(self, t: str) -> Outcome | None:
        if re.search(r"\b(что (сейчас |это )?(играет|за (песня|трек|музыка))|какая (это )?песня|что за песня)\b", t):
            return Call("media.now_playing", intent="media.now_playing")
        return None

    def _seek_relative(self, t: str) -> Outcome | None:
        m = re.search(r"\b(перемотай|промотай|отмотай|мотни|прокрути|перемотать)\b(?P<rest>.*)", t)
        if not m:
            return None
        rest = m.group("rest")
        backward = m.group(1) == "отмотай" or bool(re.search(r"\b(назад|обратно)\b", rest))
        forward = bool(re.search(r"\b(вперед|дальше)\b", rest))
        if not (backward or forward):
            return None  # absolute: "перемотай на 3:14" - the seek rule handles it
        seconds = parse_duration(rest) if re.search(r"\d|\w", rest) else None
        if seconds is None:
            seconds = 10
        return Call("media.seek_relative", {"seconds": -seconds if backward else seconds}, intent="media.seek_relative")

    def _seek(self, t: str) -> Outcome | None:
        m = re.search(rf"\b{_SEEK}\b(?P<rest>.*\b(?:на|с|до|со)\b.*)", t)
        if not m:
            return None
        rest = m.group("rest")
        head = re.split(r"\b(?:на|с|до|со)\b", rest, maxsplit=1)[0].strip()
        if head and not re.fullmatch(rf"(?:{_MEDIA}|это|его|ее|мне|назад|вперед|\s)+", head) and re.match(
                r"(?:поставь|включи|запусти|воспроизведи|давай)\b", t):
            return None  # "поставь чайник на пять минут" is not about the player
        seconds = parse_timestamp(rest)
        if seconds is not None:
            return Call("media.seek", {"seconds": seconds}, intent="media.seek")
        mentions_time = re.search(r"\b(минут\w*|секунд\w*|час\w*|\d+:\d+)\b", rest)
        single = re.fullmatch(r".*\b(?:на|с|до)\s+(\d+|\w+)\s*", rest)
        if mentions_time:
            return Ask("Не поняла время. Скажи, например: «на три минуты четырнадцать секунд».")
        if single and parse_level(single.group(1)) is not None:
            amount = parse_level(single.group(1))

            def resume(answer: str, amount: int = amount or 0) -> Outcome:
                a = normalize(answer)
                if re.search(r"\bсекунд\w*\b", a):
                    return Call("media.seek", {"seconds": amount}, intent="media.seek")
                if re.search(r"\bминут\w*\b", a):
                    return Call("media.seek", {"seconds": amount * 60}, intent="media.seek")
                return Reply("Хорошо, не перематываю.", ok=False)

            return Ask(f"{amount} — это минуты или секунды?", resume)
        return None

    # --------------------------------------------------------------- the screen (docs/V3_PLAN.md Part C)

    _ROLE = r"(?P<role>кнопк[ауие]|пол[еяю]|пункт(?: меню)?|вкладк[ауие]|ссылк[ауие]|флажок|галочк[ауие])"

    def _screen(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:скажи |расскажи )?(?:что|чего) (?:сейчас |там )?(?:у меня )?(?:есть |открыто )?на экране|"
                        r"что ты (?:там |сейчас )?видишь(?: на экране)?|(?:прочитай|опиши|посмотри на|глянь на) (?:мой |этот )?экран|"
                        r"что (?:в|на) (?:этом )?окне", t):
            return Call("screen.read", intent="screen.read")
        m = re.fullmatch(rf"(?:покажи|покажи мне|где|найди на экране|покажи где)(?: находится| тут| здесь)? {self._ROLE}\s+(?P<name>.+)", t)
        if m:
            return Call("screen.point", {"name": f"{m['role']} {m['name']}"}, intent="screen.point")
        m = re.fullmatch(rf"(?:нажми|нажать|кликни|щелкни|щёлкни|ткни)(?: на| по)? {self._ROLE}\s+(?P<name>.+)", t)
        if m and parse_keys(m["name"]) is None:
            return Call("screen.click", {"name": f"{m['role']} {m['name']}"}, intent="screen.click")
        m = re.fullmatch(r"(?:кликни|щелкни|щёлкни|ткни)(?: по| на)?\s+(?P<name>.+)|нажми на\s+(?P<name2>.+)", t)
        if m:
            name = m["name"] or m["name2"]
            keys = parse_keys(name)
            if keys is not None:
                return Call("keys.press", {"keys": keys}, intent="keys.press")
            return Call("screen.click", {"name": name}, intent="screen.click")
        m = re.fullmatch(rf"(?:напечатай|введи|впиши|набери) (?P<text>.+?) (?:в|во) {self._ROLE}\s+(?P<name>.+)", t)
        if m:
            return Call("screen.type", {"text": m["text"], "name": f"{m['role']} {m['name']}"}, intent="screen.type")
        return None

    # ----------------------------------------------------------------- keys

    def _press(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:нажми|нажать|зажми|жми|нажимай)\s+(?P<keys>.+)", t)
        if not m:
            return None
        keys = parse_keys(m.group("keys"))
        if keys is None:
            return Ask("Не поняла, какие клавиши нажать. Скажи, например: «нажми контрол шифт эскейп».")
        return Call("keys.press", {"keys": keys}, intent="keys.press")

    def _type(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:напечатай|введи текст|набери текст|набери|впиши)\s+(?P<text>.+)", t)
        if m:
            return Call("keys.type", {"text": m.group("text")}, intent="keys.type")
        return None

    # --------------------------------------------------------------- system

    def _screenshot(self, t: str) -> Outcome | None:
        if re.search(r"\b(скриншот\w*|скрин|заскринь|снимок экрана|сфоткай экран|снимок с экрана)\b", t) and not re.match(
                r"(?:как|почему|зачем|что такое|где|найди|поищи|загугли|погугли)\b", t):
            return Call("system.screenshot", intent="system.screenshot")
        return None

    def _lock(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:заблокируй|заблокировать|блокировка)(?:\s+(?:мой\s+)?(?:компьютер|экран|комп|пк|ноутбук))?", t):
            return Call("system.lock", intent="system.lock")
        return None

    def _load(self, t: str) -> Outcome | None:
        if re.search(
            r"\b(что|кто)\s+(грузит|нагружает|тормозит|ест)\b|\bзагрузк\w*\s+(процессора|компьютера|цп)\b"
            r"|\bпочему (компьютер|комп) тормозит\b",
            t,
        ):
            return Call("system.load", intent="system.load")
        return None

    # -------------------------------------------------------------- windows

    def _windows(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:сверни все(?:\s+окна)?|покажи рабочий стол|на рабочий стол)", t):
            return Call("windows.show_desktop", intent="windows.show_desktop")
        if re.fullmatch(r"сверни(?:\s+(?:окно|это окно|это))?", t):
            return Call("windows.minimize", intent="windows.minimize")
        if re.fullmatch(r"(?:разверни|раскрой)(?:\s+(?:окно|это окно|на весь экран))?", t):
            return Call("windows.maximize", intent="windows.maximize")
        if re.fullmatch(r"закрой(?:\s+(?:окно|это окно|это))", t):
            return Call("windows.close", intent="windows.close")
        if re.fullmatch(
            r"(?:переключи(?:сь)?|смени|перейди)(?:\s+на)?\s+(?:следующее|другое)?\s*окно|следующее окно|другое окно", t
        ):
            return Call("windows.switch", intent="windows.switch")
        return None

    def _tabs(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:открой\s+)?нов\w+\s+вкладк\w*", t):
            return Call("keys.press", {"keys": ["ctrl", "t"]}, intent="tab.new")
        if re.fullmatch(r"закрой\s+(?:эту\s+)?вкладк\w*", t):
            return Call("keys.press", {"keys": ["ctrl", "w"]}, intent="tab.close")
        if re.fullmatch(r"(?:следующ\w+\s+вкладк\w*|переключи(?:сь)?\s+вкладк\w*)", t):
            return Call("keys.press", {"keys": ["ctrl", "tab"]}, intent="tab.next")
        if re.fullmatch(r"(?:предыдущ\w+\s+вкладк\w*)", t):
            return Call("keys.press", {"keys": ["ctrl", "shift", "tab"]}, intent="tab.previous")
        if re.fullmatch(r"(?:верни|восстанови)\s+(?:закрыт\w+\s+)?вкладк\w*(?:\s+обратно)?|открой\s+закрыт\w+\s+вкладк\w*", t):
            return Call("keys.press", {"keys": ["ctrl", "shift", "t"]}, intent="tab.reopen")
        if re.fullmatch(r"(?:обнови|перезагрузи)(?:\s+(?:страницу|вкладку))?", t):
            return Call("keys.press", {"keys": ["f5"]}, intent="tab.reload")
        return None

    def _scroll(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:прокрути|листай|пролистай|скролль)(?:\s+(?:страницу|вниз|вверх|наверх|ниже|выше|в самый низ|в самый верх|в начало|в конец))*", t)
        if not m:
            return None
        if re.search(r"\b(в самый верх|в начало)\b", t):
            return Call("keys.press", {"keys": ["home"]}, intent="scroll.top")
        if re.search(r"\b(в самый низ|в конец)\b", t):
            return Call("keys.press", {"keys": ["end"]}, intent="scroll.bottom")
        up = bool(re.search(r"\b(вверх|наверх|выше)\b", t))
        return Call("keys.scroll", {"direction": "up" if up else "down"}, intent="scroll")

    # ------------------------------------------------------------- telegram

    def _telegram(self, t: str) -> Outcome | None:
        m = re.fullmatch(
            r"(?:напиши|отправь|написать|отправить)\s+(?:в\s+)?(?:телеграм\w*|телеге|тг|телегу)\s+"
            r"(?:в\s+чат\s+|чат\s+|контакту\s+)?(?P<chat>\S+)\s+(?P<text>.+)",
            t,
        ) or re.fullmatch(
            r"(?:напиши|отправь)\s+(?P<chat>\S+)\s+в\s+(?:телеграм\w*|телеге|тг)\s+(?P<text>.+)", t
        )
        if m:
            return Call("telegram.send", {"chat": m.group("chat"), "text": m.group("text")}, intent="telegram.send")
        return None

    def _telegram_chat(self, t: str) -> Outcome | None:
        tg = r"(?:телеграм\w*|телеге|телегу|тг)"
        m = re.fullmatch(
            rf"(?:открой|покажи|перейди в|зайди в)\s+(?:чат|переписку|диалог)\s+(?:с\s+|со\s+)?(?P<chat>.+?)(?:\s+в\s+{tg})?", t
        ) or re.fullmatch(rf"(?:открой|зайди|перейди)\s+(?:в\s+)?{tg}\s+(?:в\s+)?(?:чат\s+|к\s+)?(?:с\s+)?(?P<chat>.+)", t)
        if m and m.group("chat").strip():
            return Call("telegram.open_chat", {"chat": m.group("chat").strip()}, intent="telegram.open_chat")
        return None

    # ---------------------------------------------------------------- music

    def _music(self, t: str) -> Outcome | None:
        ym = r"(?:яндекс\s*музык\w*|яндексе)"
        if re.fullmatch(rf"(?:включи|поставь|запусти|давай)\s+(?:мою\s+(?:волну|ванну)|волну|ванну)(?:\s+(?:в|на)\s+{ym})?", t):
            return Call("music.wave", intent="music.wave")
        m = re.fullmatch(rf"(?:включи|поставь|запусти|найди|играй|сыграй)\s+(?:в|на)\s+{ym}\s+(?P<q>.+)", t) or re.fullmatch(
            rf"(?:включи|поставь|запусти|найди|играй|сыграй)\s+(?P<q>.+?)\s+(?:в|на)\s+{ym}", t
        )
        if m:
            query = re.sub(rf"^{_MEDIA}\s+", "", m.group("q")) or m.group("q")
            return Call("music.play", {"query": query}, intent="music.play")
        # "поставь музыку имэджин драгонс", "поставь Imagine Dragons", "play Believer": any verb of playing
        if re.fullmatch(r"play\s+(?:some\s+|the\s+)?(?:music|song|track)", t):
            return Call("media.play", intent="media.play")
        m = re.fullmatch(
            r"(?:поставь|запусти|сыграй|играй|давай|play)\s+(?:мне\s+)?(?:(?P<noun>музык[уаи]|песн[юяи]|песенк[уаи]|треки?|композици[юяи]|music|song)\s+)?(?P<q>.+)", t)
        if not m:
            return None
        query, noun = m.group("q"), m.group("noun")
        if re.fullmatch(r"(?:по)?(?:громче|тише)|быстрее|медленнее|дальше|заново|снова|сначала|обратно|ещ[её] раз", query):
            return None
        if self.resolver.resolve(query) is not None:
            return None  # a program, a site or a shortcut of the user's: not a song
        if not noun and not (re.search("[a-zA-Z]", query) or (self.entities is not None and self.entities.knows(query))):
            return None  # "поставь" alone with a Russian word is not enough to call it a song
        on_youtube = re.fullmatch(r"(?P<q>.+?)\s+(?:на|в)\s+(?:ютуб\w*|youtube)", query)
        if on_youtube:  # "поставь музыку astra на youtube": said where, so there
            return Call("web.youtube", {"query": on_youtube.group("q"), "play": True}, intent="web.youtube.play")
        if self.music == "yandex":
            return Call("music.play", {"query": query}, intent="music.play")
        return Call("web.youtube", {"query": query, "play": True}, intent="web.youtube.play")

    # ------------------------------------------------------------------ web

    def _youtube(self, t: str) -> Outcome | None:
        m = re.fullmatch(
            r"(?:найди|поищи|включи|открой|поставь|покажи|запусти)\s+(?:на|в)\s+(?:ютуб\w*|youtube)\s+(?P<q>.+)", t
        ) or re.fullmatch(
            r"(?:найди|поищи|включи|открой|поставь|покажи|запусти)\s+(?P<q>.+?)\s+(?:на|в)\s+(?:ютуб\w*|youtube)", t
        )
        if m:
            return Call("web.youtube", {"query": m.group("q")}, intent="web.youtube")
        return None

    def _search(self, t: str) -> Outcome | None:
        t = re.sub(r"^(?:открой|запусти)\s+(?:браузер|интернет)\s+и\s+(?=(?:найди|поищи|загугли))", "", t)  # "открой браузер и найди X"
        m = re.fullmatch(
            r"(?:найди|поищи|погугли|загугли|ищи|найти)(?:\s+(?:в|по)\s+(?:интернете|гуглу|гугле|google|яндексе|сети))?"
            r"(?:\s+(?:информацию|инфу)\s+(?:про|о|об))?\s+(?P<q>.+)",
            t,
        ) or re.fullmatch(r"(?:что такое|кто такой|кто такая)\s+(?P<q>.+)\s+(?:в интернете|в гугле)", t)
        if not m or re.match(r"(?:файл|папк)", m.group("q")):
            return None
        # "... в гугле" says where, it is not part of what is searched for
        query = re.sub(r"\s+(?:в|на|через)\s+(?:гугле|гугл|google|интернете|яндексе|поисковике)$", "", m.group("q")).strip()
        return Call("web.search", {"query": query or m.group("q")}, intent="web.search")

    # ---------------------------------------------------------------- files

    def _create_folder(self, t: str) -> Outcome | None:
        m = re.fullmatch(
            r"(?:создай|сделай)\s+(?:новую\s+)?папку(?:\s+(?:с названием|под названием|названием)?\s*(?P<name>.+?))?"
            r"(?:\s+на\s+рабочем\s+столе)?",
            t,
        )
        if m:
            name = (m.group("name") or "Новая папка").strip()
            return Call("files.create_folder", {"name": name}, intent="files.create_folder")
        return None

    # --------------------------------------------------------- open / close

    def _open(self, t: str) -> Outcome | None:
        m = re.fullmatch(rf"{_OPEN}\s+(?:мне\s+)?(?:папку\s+|программу\s+|приложение\s+|сайт\s+)?(?P<name>.+)", t)
        play = re.fullmatch(r"включи\s+(?P<name>.+)", t)
        if not m and not play:
            return None
        name = (m or play).group("name").strip()  # type: ignore[union-attr]
        target = self.resolver.resolve(name)
        if target is None and len(name.split()) > 4 and not play:
            return None  # a sentence, not the name of a program: not ours to claim as "not found"
        if target is not None:
            tool = {"url": "web.open", "app": "apps.open", "folder": "files.open_folder", "uri": "apps.open_uri"}[
                target.kind
            ]
            return Call(tool, {"value": target.value, "label": target.label}, intent="open")
        if play and getattr(self, "_guessing", True):
            # "включи <что-то неизвестное>" is almost always a song or a video: a song goes to the
            # music app when there is one, a video ("включи видео про котов") to YouTube.
            video = re.match(r"(?:видео|ролик\w*|клип\w*|фильм\w*|стрим\w*)\s+", name)
            query = re.sub(rf"^{_MEDIA}\s+", "", name) or name
            if self.music == "yandex" and not video:
                return Call("music.play", {"query": query}, intent="music.play")
            return Call("web.youtube", {"query": query, "play": True}, intent="web.youtube.play")
        return Reply(f"Не нашла «{name}» среди программ, сайтов и папок.", ok=False)

    def _close(self, t: str) -> Outcome | None:
        m = re.fullmatch(rf"{_CLOSE}\s+(?:программу\s+|приложение\s+)?(?P<name>.+)", t) or re.fullmatch(
            r"выключи\s+(?P<name>.+)", t
        )
        if not m:
            return None
        name = m.group("name").strip()
        target = self.resolver.resolve(name)
        if target is not None and target.kind == "app":
            return Call("apps.close", {"value": target.value, "label": target.label}, intent="close")
        return Reply(f"Не нашла программу «{name}».", ok=False)
