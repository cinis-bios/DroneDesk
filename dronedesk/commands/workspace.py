"""Phrases for everyday work: notes, tasks, what she remembers, the schedule, Word and Excel, Google in the browser, the
clipboard, moving windows, the stopwatch, the loudness of her own voice.

Rules in the same style as engine.py: each one claims a phrase or leaves it alone, and the order in Engine decides.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable

from .normalize import tokenize
from .outcomes import Ask, Call, Outcome, Reply
from .when import parse_when

_GOOGLE = r"(?:гугл|google)\s*"
_GOOGLE_KINDS = (
    ("doc", _GOOGLE + r"(?:документ\w*|док\w*|docs?)"),
    ("sheet", _GOOGLE + r"(?:таблиц\w*|шит\w*|sheets?)"),
    ("slides", _GOOGLE + r"(?:презентаци\w*|слайд\w*|slides?)"),
    ("form", _GOOGLE + r"(?:форм\w*|forms?)"),
    ("meet", _GOOGLE + r"(?:мит\w*|meet)"),
)
_GOOGLE_HOMES = (*_GOOGLE_KINDS, ("drive", _GOOGLE + r"(?:диск\w*|drive)"), ("calendar", _GOOGLE + r"(?:календар\w*|calendar)"),
                 ("mail", r"(?:" + _GOOGLE + r"почт\w*|gmail|джимейл\w*|гмейл\w*)"))
_NEW = r"(?:создай|сделай|новый|новую|новая|новое|открой новый|открой новую|начни)"
_NOUNS = {"встреч": "встреча", "созвон": "созвон", "звон": "звонок", "совещани": "совещание", "планерк": "планёрка",
          "урок": "урок", "заняти": "занятие", "тренировк": "тренировка", "собеседовани": "собеседование", "приём": "приём",
          "прием": "приём"}
_EVENT = r"(?:встреч\w*|созвон\w*|звон\w*|совещани\w*|планерк\w*|урок\w*|заняти\w*|тренировк\w*|собеседовани\w*|при[её]м\w*)"
_ANY_EVENT = rf"(?:{_EVENT}|событи\w*|мероприяти\w*|дело)"
_WEEK_FORMS = {"понедельник": 0, "вторник": 1, "среду": 2, "четверг": 3, "пятницу": 4, "субботу": 5, "воскресенье": 6,
               "понедельникам": 0, "вторникам": 1, "средам": 2, "четвергам": 3, "пятницам": 4, "субботам": 5, "воскресеньям": 6}


def _noun(word: str) -> str:
    for stem, nominative in _NOUNS.items():
        if word.startswith(stem):
            return nominative
    return ""


class WorkspaceRules:
    clock: Callable[[], float]

    # ------------------------------------------------------------ her voice

    def _voice_volume(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:говори|разговаривай|отвечай)\s+(?:по)?тише|ты\s+(?:говоришь\s+)?(?:слишком\s+)?громко", t):
            return Call("assistant.voice_volume", {"delta": -0.2}, intent="assistant.voice_volume")
        if re.fullmatch(r"(?:говори|разговаривай|отвечай)\s+(?:по)?громче|ты\s+(?:говоришь\s+)?(?:слишком\s+)?тихо", t):
            return Call("assistant.voice_volume", {"delta": 0.2}, intent="assistant.voice_volume")
        return None

    # ---------------------------------------------------------- what she knows

    def _facts(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:запомни|запиши себе|учти)\s+(?:что\s+|то что\s+)(?P<fact>.+)", t)
        if m:
            return Call("memory.remember", {"fact": m.group("fact")}, intent="memory.remember")
        m = re.fullmatch(r"меня зовут\s+(?P<name>.+)", t)
        if m:
            return Call("memory.remember", {"fact": f"пользователя зовут {m.group('name')}"}, intent="memory.remember")
        if re.fullmatch(r"как меня зовут|ты знаешь,? как меня зовут|ты помнишь,? как меня зовут", t):
            return Call("memory.recall", {"what": "name"}, intent="memory.recall")
        if re.fullmatch(r"что ты (?:обо (?:мне )?|про (?:меня )?|о мне )?(?:знаешь|помнишь)(?: обо(?: мне)?| про(?: меня)?)?|что ты запомнила", t):
            return Call("memory.recall", intent="memory.recall")
        if re.fullmatch(r"забудь\s+(?:вс[её]|все)(?:\s+(?:обо(?: мне)?|про(?: меня)?|что знаешь|что помнишь))?", t):
            return Call("memory.forget_all", intent="memory.forget_all")
        if re.fullmatch(r"забудь\s+(?:наш\s+|этот\s+)?разговор|очисти\s+(?:историю|разговор|чат)|начн[её]м\s+(?:сначала|заново)|новый разговор", t):
            return Call("assistant.forget_chat", intent="assistant.forget_chat")
        if re.fullmatch(r"забудь\s+(?:это|об этом|про это)|не запоминай(?:\s+это)?|сотри это", t):
            return Call("memory.forget_day", intent="memory.forget_day")
        m = re.fullmatch(r"забудь\s+(?:что\s+|про\s+|о том что\s+)(?P<about>.+)", t)
        if m:
            return Call("memory.forget", {"about": m.group("about")}, intent="memory.forget")
        return None

    def _tasks(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:добавь|запиши|поставь|создай|новая)\s+(?:новую\s+)?задач[уа]\s+(?P<text>.+)|моя задача\s+(?P<text2>.+)", t)
        if m:
            return Call("tasks.add", {"text": m.group("text") or m.group("text2")}, intent="tasks.add")
        if re.fullmatch(r"(?:какие|покажи|прочитай|скажи|назови)(?: у меня| мои| все)* задачи(?: есть)?|список задач|мои задачи|"
                        r"что (?:мне )?(?:нужно|надо) сдела(?:ть|й)", t):
            return Call("tasks.list", intent="tasks.list")
        if re.fullmatch(r"какая(?: у меня| моя| сейчас| текущая)* задача|текущая задача|над чем (?:я )?работаю", t):
            return Call("tasks.current", intent="tasks.current")
        m = re.fullmatch(r"задача\s+(?P<about>.+?)\s+(?:выполнена|готова|сделана|закрыта)", t) or re.fullmatch(
            r"(?:выполнил\w*|сделал\w*|закончил\w*|заверши|закрой|отметь)\s+задачу(?:\s+(?P<about>.+?))?(?:\s+выполненной)?", t)
        if m:
            about = (m.group("about") or "").strip()
            return Call("tasks.finish", {"about": about} if about else {}, intent="tasks.finish")
        return None

    def _notes(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:запиши|добавь|сделай|создай|новая)\s+(?:новую\s+)?заметк[уа]\s+(?P<text>.+)|заметка\s+(?P<text2>.+)|"
                         r"запиши\s+(?:в заметки|что)\s+(?P<text3>.+)", t)
        if m:
            return Call("notes.add", {"text": m.group("text") or m.group("text2") or m.group("text3")}, intent="notes.add")
        m = re.fullmatch(r"(?:прочитай|покажи|какие|открой|зачитай)(?: у меня| мои| все)* заметк[иу](?:\s+(?:про|о|об)\s+(?P<about>.+))?|"
                         r"мои заметки|что (?:я )?записал\w*", t)
        if m:
            about = m.groupdict().get("about")
            return Call("notes.read", {"about": about} if about else {}, intent="notes.read")
        if re.fullmatch(r"(?:удали|очисти|сотри)(?: все| мои)* заметки", t):
            return Call("notes.clear", intent="notes.clear")
        return None

    # ---------------------------------------------------------------- schedule

    def _repeating(self, t: str) -> Outcome | None:
        """"каждый день в 9:00 напоминай пить таблетки", "по будням в десять напомни про зарядку"."""
        if not re.search(r"\bнапомин\w*|\bнапомни\b", t):
            return None
        m = re.search(r"\b(?:(?P<daily>каждый день|ежедневно|каждое утро|каждый вечер)|(?P<work>по будням|в будни)|"
                      r"кажд\w+\s+(?P<week>понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|"
                      r"по\s+(?P<weeks>понедельникам|вторникам|средам|четвергам|пятницам|субботам|воскресеньям))\b", t)
        if not m:
            return None
        rest = (t[:m.start()] + " " + t[m.end():])
        rest = re.sub(r"\bнапомина\w*\b|\bнапомни\b|\bмне\b", " ", rest)
        repeat = "daily" if m.group("daily") else "weekdays" if m.group("work") else "weekly"
        weekday = _WEEK_FORMS.get(m.group("week") or m.group("weeks") or "")
        when = parse_when(rest, self.clock())
        if when is None or when.moment is None:
            title = re.sub(r"\s+", " ", rest).strip()
            return Ask("Во сколько напоминать?", lambda a: self._repeating_at(a, title, repeat, weekday) or Reply("Не поняла время.", ok=False))
        title = when.rest
        if not title:
            return Ask("О чём напоминать?", lambda a, w=when: self._repeat_call(w.moment, a.strip(), repeat, weekday))
        return self._repeat_call(when.moment, title, repeat, weekday)

    def _repeating_at(self, answer: str, title: str, repeat: str, weekday: int | None) -> Outcome | None:
        when = parse_when(answer, self.clock())
        if when is None or when.moment is None or not title:
            return None
        return self._repeat_call(when.moment, title, repeat, weekday)

    @staticmethod
    def _repeat_call(moment: float, title: str, repeat: str, weekday: int | None) -> Call:
        first = dt.datetime.fromtimestamp(moment)
        if weekday is not None:
            first += dt.timedelta(days=(weekday - first.weekday()) % 7)
        return Call("schedule.add", {"start": int(first.timestamp()), "title": title, "repeat": repeat}, intent="schedule.add")

    def _plans(self, t: str) -> Outcome | None:
        m = re.fullmatch(rf"(?:добавь|создай|запланируй|назначь|поставь|запиши|сделай)(?:\s+мне)?\s+(?P<noun>{_ANY_EVENT})\b(?P<rest>.*)", t) or re.fullmatch(
            rf"(?P<noun>{_EVENT})\s+(?P<rest>(?:сегодня|завтра|послезавтра|в|во|через|\d).*)", t)
        plan = re.fullmatch(r"запланируй\s+(?P<rest>.+)", t)
        if m or plan:
            noun, rest = (m.group("noun"), m.group("rest")) if m else ("", plan.group("rest"))
            if re.search(rf"{_GOOGLE}(?:мит\w*|meet)", rest):
                return None  # "создай встречу в гугл мит" is a call right now, the Google rule's
            return self._plan_event(_noun(noun), rest)
        m = re.fullmatch(r"что у меня(?: запланировано| по плану| в планах)?(?:\s+(?:на\s+)?(?P<day>.+))?|"
                         r"(?:какие|покажи|какое|прочитай|что за)(?: у меня| мои)*\s+(?:встречи|планы|дела|события|расписание)(?:\s+(?:на\s+)?(?P<day2>.+))?|"
                         r"(?:мо[её]\s+)?расписание(?:\s+на\s+(?P<day3>.+))?|планы на\s+(?P<day4>.+)", t)
        if m:
            said = next((g for g in m.groups() if g), "")
            params: dict[str, Any] = {}
            if said:
                when = parse_when(said if re.match(r"(?:в|во)\s", said) or re.search(r"\d", said) or said in ("сегодня", "завтра", "послезавтра")
                                   else f"в {said}", self.clock())
                if when is None or when.day is None:
                    return None
                params["date"] = when.day.isoformat()
            return Call("schedule.day", params, intent="schedule.day")
        if re.fullmatch(r"(?:когда\s+)?(?:следующ\w+|ближайш\w+)\s+(?:встреч\w*|событи\w*|созвон\w*)", t):
            return Call("schedule.next", intent="schedule.next")
        m = re.fullmatch(rf"(?:отмени|удали|убери|админи)\s+{_ANY_EVENT}(?:\s+(?P<about>.+))?", t)
        if m:
            about = (m.group("about") or "").strip()
            return Call("schedule.cancel", {"about": about} if about else {}, intent="schedule.cancel")
        return None

    def _plan_event(self, noun: str, rest: str) -> Outcome:
        rest = rest.strip()
        google = re.search(r"\s*\b(?:в|на)\s+(?:гугл\s*|google\s*)календар\w*|\s*\b(?:в|на)\s+календар\w*\s+(?:гугл|google)", rest)
        rest = (rest[:google.start()] + " " + rest[google.end():]).strip() if google else rest
        tool = "google.event" if google else "schedule.add"
        when = parse_when(rest, self.clock())

        def build(moment: float, words: str) -> Outcome:
            words = re.sub(r"^(?:на тему|с названием)\s+", "", words.strip())
            title = f"{noun} {words}".strip() if noun else words
            return Call(tool, {"start": int(moment), "title": title or "встреча"}, intent=tool)

        if when is None:
            words = rest

            def ask_time(answer: str) -> Outcome:
                said = parse_when(answer, self.clock())
                if said is None or said.moment is None:
                    return Reply("Не поняла время.", ok=False)
                return build(said.moment, words)

            return Ask("Когда?", ask_time)
        if when.moment is None:
            day, words = when.day, when.rest

            def ask_hour(answer: str) -> Outcome:
                said = parse_when(answer if re.match(r"(?:в|на|к)\s", answer.lower()) else f"в {answer}", self.clock())
                if said is None or said.moment is None:
                    return Reply("Не поняла время.", ok=False)
                clock = dt.datetime.fromtimestamp(said.moment).time()
                return build(dt.datetime.combine(day, clock).timestamp(), words)

            return Ask("Во сколько?", ask_hour)
        return build(when.moment, when.rest)

    # ------------------------------------------------------------------ google

    def _google(self, t: str) -> Outcome | None:
        for what, words in _GOOGLE_KINDS:
            if re.fullmatch(rf"{_NEW}\s+(?:новый\s+|новую\s+|новое\s+)?{words}", t) or (
                    what == "meet" and re.fullmatch(rf"{_NEW}\s+встречу\s+в\s+{words}", t)):
                return Call("google.new", {"what": what}, intent="google.new")
        for what, words in _GOOGLE_HOMES:
            if re.fullmatch(rf"(?:открой|покажи|запусти|зайди в|зайди на|перейди в|перейди на)\s+(?:мой\s+|мои\s+)?{words}", t):
                return Call("google.home", {"what": what}, intent="google.home")
        m = re.fullmatch(rf"(?:найди|поищи|ищи)\s+(?:на|в)\s+{_GOOGLE}(?:диск\w*|drive)\s+(?P<q>.+)", t) or re.fullmatch(
            rf"(?:найди|поищи|ищи)\s+(?P<q>.+?)\s+(?:на|в)\s+{_GOOGLE}(?:диск\w*|drive)", t)
        if m:
            return Call("google.search_drive", {"query": m.group("q")}, intent="google.search_drive")
        mail = rf"(?:{_GOOGLE}почт\w*|почт\w*|gmail)"
        m = re.fullmatch(rf"(?:найди|поищи|ищи)\s+(?:на|в)\s+{mail}\s+(?P<q>.+)", t) or re.fullmatch(
            rf"(?:найди|поищи|ищи)\s+(?P<q>.+?)\s+(?:на|в)\s+{mail}", t)
        if m:
            return Call("google.search_mail", {"query": m.group("q")}, intent="google.search_mail")
        m = re.fullmatch(r"(?:напиши|создай|новое|составь)\s+(?:новое\s+)?письмо(?:\s+(?:на тему|с темой)\s+(?P<su>.+?))?(?:\s+(?:с текстом|текст)\s+(?P<body>.+))?", t)
        if m:
            params = {k: v for k, v in (("subject", m.group("su")), ("body", m.group("body"))) if v}
            return Call("google.compose", params, intent="google.compose")
        return None

    # ------------------------------------------------------------------ office

    def _office(self, t: str) -> Outcome | None:
        named = r"(?:\s+(?:с названием|под названием|названием|назови))?(?:\s+(?P<name>.+?))?"
        word = r"(?:документ(?:\s+(?:word|ворд\w*))?|ворд\w*\s+документ|word)"
        sheet = r"(?:таблиц[уа](?:\s+(?:excel|эксель))?|эксель\w*|excel)"
        m = re.fullmatch(rf"{_NEW}\s+(?:новый\s+)?{word}{named}(?:\s+с текстом\s+(?P<text>.+))?", t)
        if m:
            params = {k: v for k, v in (("name", m.group("name")), ("text", m.group("text"))) if v}
            return Call("office.new_doc", params, intent="office.new_doc")
        m = re.fullmatch(rf"{_NEW}\s+(?:новую\s+)?{sheet}{named}", t)
        if m:
            return Call("office.new_sheet", {"name": m.group("name")} if m.group("name") else {}, intent="office.new_sheet")
        m = re.fullmatch(r"(?:допиши|добавь|запиши|напиши)\s+в\s+(?:документ|ворд)(?:\s+(?P<name>.+?))?\s+(?:текст|строку|абзац)\s+(?P<text>.+)", t)
        if m:
            params = {"text": m.group("text"), **({"name": m.group("name")} if m.group("name") else {})}
            return Call("office.add_to_doc", params, intent="office.add_to_doc")
        m = re.fullmatch(r"допиши\s+в\s+(?:документ|ворд)\s+(?P<text>.+)", t)
        if m:
            return Call("office.add_to_doc", {"text": m.group("text")}, intent="office.add_to_doc")
        m = re.fullmatch(r"(?:добавь|запиши|допиши)\s+в\s+(?:таблицу|эксель|excel)(?:\s+(?P<name>.+?))?\s+(?:строку|запись|данные)\s+(?P<cells>.+)", t)
        if m:
            cells = [c.strip() for c in re.split(r"\s+запятая\s+|\s+и\s+|;\s*", m.group("cells")) if c.strip()]
            if len(cells) == 1:
                cells = [token.text for token in tokenize(cells[0])]
            params = {"cells": cells, **({"name": m.group("name")} if m.group("name") else {})}
            return Call("office.add_row", params, intent="office.add_row")
        m = re.fullmatch(r"(?:прочитай|зачитай)\s+(?:документ|ворд)(?:\s+(?P<name>.+))?", t)
        if m:
            return Call("office.read_doc", {"name": m.group("name")} if m.group("name") else {}, intent="office.read_doc")
        m = re.fullmatch(r"(?:прочитай|зачитай)\s+(?:таблицу|эксель|excel)(?:\s+(?P<name>.+))?", t)
        if m:
            return Call("office.read_sheet", {"name": m.group("name")} if m.group("name") else {}, intent="office.read_sheet")
        m = re.fullmatch(r"открой\s+(?:документ|файл|таблицу)\s+(?P<name>.+)", t)
        if m:
            return Call("office.open_file", {"name": m.group("name")}, intent="office.open_file")
        return None

    # ---------------------------------------------------- editing in any program

    def _editing(self, t: str) -> Outcome | None:
        keys = (
            (r"сохрани(?:\s+(?:документ|файл|это))?", ["ctrl", "s"], "edit.save"),
            (r"скопируй(?:\s+(?:это|выделенное|текст))?", ["ctrl", "c"], "edit.copy"),
            (r"вырежи(?:\s+(?:это|выделенное|текст))?", ["ctrl", "x"], "edit.cut"),
            (r"вставь(?:\s+(?:это|текст|скопированное|из буфера))?", ["ctrl", "v"], "edit.paste"),
            (r"выдели\s+вс[её]|выдели\s+все", ["ctrl", "a"], "edit.select_all"),
            (r"отмени\s+(?:действие|последнее|это)|отмени\s+последнее\s+действие", ["ctrl", "z"], "edit.undo"),
            (r"верни\s+(?:действие|как было)", ["ctrl", "y"], "edit.redo"),
        )
        for pattern, combination, intent in keys:
            if re.fullmatch(pattern, t):
                return Call("keys.press", {"keys": combination}, intent=intent)
        return None

    _COPIED = r"(?:то\s+)?(?:что\s+(?:я\s+)?скопировал\w*|скопированн\w+(?:\s+текст)?|буфер\w*(?:\s+обмена)?|текст\s+из\s+буфера(?:\s+обмена)?)"

    def _clipboard(self, t: str) -> Outcome | None:
        if re.fullmatch(rf"(?:перескажи|кратко перескажи|сократи|о\s+ч[её]м)\s+{self._COPIED}", t):
            return Call("clipboard.summarize", intent="clipboard.summarize")
        m = re.fullmatch(rf"переведи\s+{self._COPIED}(?:\s+на\s+(?P<to>английск\w*|русск\w*))?", t)
        if m:
            to = m.group("to") or ""
            return Call("clipboard.translate", {"to": "en" if to.startswith("англ") else "ru"} if to else {},
                        intent="clipboard.translate")
        if re.fullmatch(r"(?:прочитай|что)\s+(?:в\s+)?(?:буфер\w*(?:\s+обмена)?|скопированное|что скопировано)|что\s+(?:я\s+)?скопировал\w*", t):
            return Call("clipboard.read", intent="clipboard.read")
        m = re.fullmatch(r"скопируй\s+(?:в\s+буфер\s+)?(?:текст|слова|фразу)\s+(?P<text>.+)", t)
        if m and m.group("text") not in ("это", "выделенное"):
            return Call("clipboard.write", {"text": m.group("text")}, intent="clipboard.write")
        return None

    # ------------------------------------------------------------------ windows

    def _window_moves(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:перенеси|перемести|отправь|кинь)(?:\s+(?:это|окно|это окно))*\s+на\s+(?:другой|второй|следующий)\s+(?:экран|монитор|дисплей)", t):
            return Call("windows.other_screen", intent="windows.other_screen")
        m = re.fullmatch(r"(?:прижми|двинь|подвинь|сдвинь|перенеси|перемести|поставь)?\s*(?:это\s+)?окно\s+(?P<side>влево|вправо|налево|направо)", t)
        if m:
            return Call("windows.snap", {"direction": "left" if m.group("side") in ("влево", "налево") else "right"}, intent="windows.snap")
        if re.fullmatch(r"закрепи(?:\s+(?:это\s+)?окно)?(?:\s+поверх(?:\s+всех)?(?:\s+окон)?)?", t):
            return Call("windows.on_top", {"on": True}, intent="windows.on_top")
        if re.fullmatch(r"открепи(?:\s+(?:это\s+)?окно)?", t):
            return Call("windows.on_top", {"on": False}, intent="windows.on_top")
        return None

    # ---------------------------------------------------------------- stopwatch

    def _stopwatch(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:запусти|включи|поставь|засеки|начни)\s+секундомер|секундомер", t):
            return Call("stopwatch.start", intent="stopwatch.start")
        if re.fullmatch(r"(?:сколько|что)\s+на\s+секундомере", t):
            return Call("stopwatch.status", intent="stopwatch.status")
        if re.fullmatch(r"(?:останови|выключи|стоп|сбрось)\s+секундомер", t):
            return Call("stopwatch.stop", intent="stopwatch.stop")
        return None
