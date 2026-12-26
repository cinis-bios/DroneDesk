"""Rules for the productivity layer: reminders, today's agenda, files, documents, memory, mail, connectors, workflows.

A mixin of the Engine, like WorkspaceRules. Deterministic: no model is consulted. Where something needed is missing
(what to remind about, at what time) the rule asks; it never guesses a time.

`workflow` runs before the compound splitter: "найди документ, перескажи его и создай файл" is one plan whose steps pass
results along, not three unrelated commands.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable

from ..productivity.connectors import connector_of
from ..productivity.files import DOCUMENT_TYPES, folder_of, types_of
from ..productivity.plan import Step
from .outcomes import Ask, Call, NoMatch, Outcome, Plan, Reply
from .parsers import split_duration
from .when import parse_when

_REMIND = r"(?:напомни|напомнить|напомню|напоминай|напоминать)"
_REPEAT = re.compile(r"\b(?:(?P<daily>каждый день|ежедневно|каждое утро|каждый вечер)|(?P<work>по будням|в будни)|"
                     r"кажд\w+\s+(?P<week>понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|"
                     r"по\s+(?P<weeks>понедельникам|вторникам|средам|четвергам|пятницам|субботам|воскресеньям)|"
                     r"(?P<weekly>каждую неделю|еженедельно)|(?P<monthly>каждый месяц|ежемесячно))\b")
_WEEK = {"понедельник": 0, "понедельникам": 0, "вторник": 1, "вторникам": 1, "среду": 2, "средам": 2, "четверг": 3,
         "четвергам": 3, "пятницу": 4, "пятницам": 4, "субботу": 5, "субботам": 5, "воскресенье": 6, "воскресеньям": 6}
_ORDINAL_DAY = {"первого": 1, "второго": 2, "третьего": 3, "четвертого": 4, "пятого": 5, "шестого": 6, "седьмого": 7,
                "восьмого": 8, "девятого": 9, "десятого": 10, "пятнадцатого": 15, "двадцатого": 20, "двадцать пятого": 25,
                "тридцатого": 30, "последнего": 28}
_FIND = r"(?:найди|найти|поищи|отыщи|покажи|где)"
_LAST = r"(?:последн\w+|свеж\w+|нов\w+|недавн\w+)"
_GENERIC_QUERY = {"информацию", "информация", "что нибудь", "что-нибудь", "что то", "кое что", "это", "инфу"}


class ProductivityRules:
    clock: Callable[[], float]
    projects = None  # productivity.memory.ProjectMemory, set by the application
    connected: Callable[[str], bool] = staticmethod(lambda name: False)  # () -> is this connector usable now

    # ================================================================ reminders

    def _p_reminders(self, t: str) -> Outcome | None:
        # what is already set
        if re.fullmatch(r"(?:какие|покажи|скажи|прочитай|перечисли)(?: у меня| мои| все)*\s+напоминани\w*(?:\s+(?:на\s+)?(?P<day>сегодня|завтра))?"
                        r"|что мне (?:надо|нужно) (?:сделать|не забыть)(?:\s+(?P<day2>сегодня|завтра))?", t):
            day = re.search(r"\b(сегодня|завтра)\b", t)
            return Call("reminder.list", {"scope": "today" if day and day.group(1) == "сегодня" else "tomorrow"} if day else {},
                        intent="reminder.list")
        if re.fullmatch(r"(?:какие|есть ли)(?: у меня)? просроченн\w+(?: напоминани\w*| задач\w*)?", t):
            return Call("reminder.list", {"scope": "overdue"}, intent="reminder.list")
        m = re.fullmatch(r"(?:отмени|удали|убери|админи|сними)\s+(?P<which>последн\w+|ближайш\w+|следующ\w+)?\s*напоминани\w*"
                         r"(?:\s+(?:на\s+(?P<day>сегодня|завтра|послезавтра)|(?:про|о|об)\s+(?P<about>.+)))?", t)
        if m:
            params: dict[str, Any] = {}
            if m.group("about"):
                params["about"] = m.group("about")
            elif m.group("day"):
                when = parse_when(m.group("day"), self.clock())
                params["date"] = when.day.isoformat() if when and when.day else ""
            elif m.group("which") and m.group("which").startswith(("ближайш", "следующ")):
                params["which"] = "next"
            else:
                params["which"] = "last"
            return Call("reminder.cancel", {k: v for k, v in params.items() if v}, intent="reminder.cancel")
        m = re.fullmatch(r"(?:отложи|перенеси на потом|напомни позже)(?:\s+напоминани\w*)?(?:\s+(?:на\s+)?(?P<rest>.+))?", t)
        if m:
            seconds, _ = split_duration(m.group("rest") or "") if m.group("rest") else (600, "")
            minutes = max(1, min(1440, (seconds or 600) // 60))
            return Call("reminder.snooze", {"minutes": minutes}, intent="reminder.snooze")
        if re.fullmatch(r"(?:готово|сделано|выполнено|я сделал\w*|я выполнил\w*|отметь (?:как )?(?:выполненн\w+|сделанн\w+))"
                        r"(?:\s+напоминани\w*)?", t):
            return Call("reminder.complete", {}, intent="reminder.complete")

        if not re.search(rf"\b{_REMIND}\b", t):
            return None
        return self._reminder(t)

    _DAY_WORD = re.compile(r"\b(?:сегодня|завтра|послезавтра|понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье|"
                           r"января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b")

    def _reminder(self, t: str) -> Outcome:
        rest = re.sub(rf"\b{_REMIND}\b(?:\s+мне)?|\bмне\b", " ", t, count=1)
        rest = re.sub(r"\s+", " ", rest).strip()
        if not _REPEAT.search(rest) and not self._DAY_WORD.search(rest) and not re.search(
                r"\bчерез\s+(?:\S+\s+)?(?:дн\w*|день|недел\w*|месяц\w*)", rest):
            # within the day: "через 10 минут", "в 18:30", "в шесть вечера" (the old timer phrases, same reading)
            from .parsers import clock_time, seconds_until

            at = clock_time(rest)
            if at is not None:
                seconds, label = seconds_until(at[0], at[1], self.clock()), at[2]
            else:
                seconds, label = split_duration(rest)
            label = _label(label)
            if seconds is not None:
                if seconds < 1:
                    return Reply("Срок получился нулевой, напоминать нечего.", ok=False)
                return self._reminder_call(self.clock() + seconds, label, "", None, None)
            if label:
                return Ask(f"Через сколько напомнить: «{label}»?", lambda a: self._answer_time(a, label, "", None, None))
            return Ask("Когда напомнить?", lambda a: self._answer_time(a, "", "", None, None))
        repeat_m = _REPEAT.search(rest)
        repeat, weekday, anchor = "", None, None
        if repeat_m:
            g = repeat_m.groupdict()
            repeat = ("daily" if g["daily"] else "weekdays" if g["work"] else "monthly" if g["monthly"]
                      else "weekly")
            weekday = _WEEK.get(g["week"] or g["weeks"] or "")
            rest = rest[:repeat_m.start()] + " " + rest[repeat_m.end():]
            if repeat == "monthly":
                day_m = re.search(r"\b(?P<n>\d{1,2}|" + "|".join(_ORDINAL_DAY) + r")(?:-?го)?\s+числ\w*", rest)
                if day_m:
                    anchor = int(day_m.group("n")) if day_m.group("n").isdigit() else _ORDINAL_DAY[day_m.group("n")]
                    rest = rest[:day_m.start()] + " " + rest[day_m.end():]
        rest = re.sub(r"\s+", " ", rest).strip()
        days_m = re.search(r"\bчерез\s+(?:(?P<n>\d+|два|две|три|четыре|пять|шесть|семь|десять)\s+)?(?P<unit>дн\w*|день|недел\w*|месяц\w*)", rest)
        moment: float | None = None
        if days_m:
            words = {"два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "десять": 10}
            n = int(days_m.group("n")) if (days_m.group("n") or "").isdigit() else words.get(days_m.group("n") or "", 1)
            unit = days_m.group("unit")
            days = n * (7 if unit.startswith("недел") else 30 if unit.startswith("месяц") else 1)
            rest_after = (rest[:days_m.start()] + " " + rest[days_m.end():]).strip()
            when = parse_when(rest_after, self.clock())
            label = when.rest if when else rest_after
            if when is None or when.moment is None:
                day = dt.datetime.fromtimestamp(self.clock()).date() + dt.timedelta(days=days)
                return self._ask_hour(day, _label(label), repeat, None, anchor)
            moment = when.moment + days * 86400
            return self._reminder_call(moment, _label(label), repeat, weekday, anchor)
        when = parse_when(rest, self.clock())
        if when is None:
            label = _label(rest)
            if repeat:
                return Ask("Во сколько напоминать?", lambda a: self._answer_time(a, label, repeat, weekday, anchor))
            if not label:
                return Ask("Когда напомнить?", lambda a: self._answer_time(a, "", repeat, weekday, anchor))
            return Ask(f"Когда напомнить: «{label}»?", lambda a: self._answer_time(a, label, repeat, weekday, anchor))
        label = _label(when.rest)
        if when.moment is None:  # a day without a time: "послезавтра проверить почту"
            return self._ask_hour(when.day, label, repeat, weekday, anchor)
        return self._reminder_call(when.moment, label, repeat, weekday, anchor)

    def _ask_hour(self, day: dt.date | None, label: str, repeat: str, weekday: int | None, anchor: int | None) -> Ask:
        def answer(a: str) -> Outcome:
            said = parse_when(a if re.match(r"(?:в|на|к)\s", a.lower()) else f"в {a}", self.clock())
            if said is None or said.moment is None or day is None:
                return Reply("Не поняла время.", ok=False)
            clock = dt.datetime.fromtimestamp(said.moment).time()
            return self._reminder_call(dt.datetime.combine(day, clock).timestamp(), label, repeat, weekday, anchor)

        return Ask("Во сколько напомнить?", answer)

    def _answer_time(self, answer: str, label: str, repeat: str, weekday: int | None, anchor: int | None) -> Outcome:
        said = parse_when(answer, self.clock())
        if said is None:
            seconds, _ = split_duration(answer)
            if seconds is None:
                return Reply("Не поняла время.", ok=False)
            return self._reminder_call(self.clock() + seconds, label, repeat, weekday, anchor)
        if said.moment is None:
            return self._ask_hour(said.day, label or _label(said.rest), repeat, weekday, anchor)
        return self._reminder_call(said.moment, label or _label(said.rest), repeat, weekday, anchor)

    def _reminder_call(self, moment: float, label: str, repeat: str, weekday: int | None, anchor: int | None) -> Outcome:
        if weekday is None and anchor is None and (not repeat or moment > self.clock()):
            return self._reminder_params(int(moment), label, repeat)
        first = dt.datetime.fromtimestamp(moment)
        if weekday is not None:
            first += dt.timedelta(days=(weekday - first.weekday()) % 7)
        if anchor is not None:
            import calendar

            day = min(anchor, calendar.monthrange(first.year, first.month)[1])
            first = first.replace(day=day)
            if first.timestamp() <= self.clock():
                year, month = (first.year + 1, 1) if first.month == 12 else (first.year, first.month + 1)
                first = first.replace(year=year, month=month, day=min(anchor, calendar.monthrange(year, month)[1]))
        if repeat and first.timestamp() <= self.clock():
            first += dt.timedelta(days=1 if repeat in ("daily", "weekdays") else 7 if repeat == "weekly" else 0)
        return self._reminder_params(int(first.timestamp()), label, repeat)

    def _reminder_params(self, due: int, label: str, repeat: str) -> Outcome:
        if not label:
            return Ask("О чём напомнить?", lambda a: self._reminder_call(due, a.strip(), repeat, None, None)
                       if a.strip() else Reply("Не поняла, о чём.", ok=False))
        params: dict[str, Any] = {"due": due, "text": label}
        if repeat:
            params["repeat"] = repeat
        return Call("reminder.add", params, intent="reminder.add")

    # ================================================================ agenda

    def _p_agenda(self, t: str) -> Outcome | None:
        # The morning brief (briefing.morning): "доброе утро" is the whole phrase, so a greeting with a question after it
        # ("доброе утро, как дела") is still answered as a greeting.
        if re.fullmatch(r"(?:ну )?(?:доброе утро|доброго утра|с добрым утром)(?: (?:тебе|всем))?|"
                        r"утренн\w+ (?:сводк\w+|брифинг\w*|отч[её]т\w*)|(?:сделай|дай|расскажи)(?: мне)? утренн\w+ (?:сводк\w+|брифинг\w*)|"
                        r"что у меня (?:с утра|на утро)", t):
            return Call("briefing.morning", {}, intent="briefing.morning")
        m = re.fullmatch(r"(?:какие|что)(?: у меня)?(?: за)? (?:задачи|дела)(?: на| в)? (?P<day>сегодня|завтра)|"
                         r"расскажи(?: мне)?(?: что)?(?: у меня)? (?:сегодня|на сегодня)|расскажи (?:про|о) (?:сегодня|моем дне|моём дне)|"
                         r"(?:какой|какие)(?: у меня)? план\w* на (?P<day2>сегодня|завтра)|(?:сделай|дай)(?: мне)? (?:сводку|брифинг)(?: на сегодня)?|"
                         r"что (?:сегодня|завтра) по (?:плану|делам)", t)
        if m:
            day = m.groupdict().get("day") or m.groupdict().get("day2") or ""
            if day == "завтра" or (not day and "завтра" in t):
                tomorrow = dt.datetime.fromtimestamp(self.clock()).date() + dt.timedelta(days=1)
                return Call("briefing.today", {"date": tomorrow.isoformat()}, intent="briefing.today")
            return Call("briefing.today", {}, intent="briefing.today")
        if re.fullmatch(r"(?:подведи|подвести|давай подведем)(?: мне)? итоги(?: дня| за день)?|итоги дня|что я сегодня сделал\w*", t):
            return Call("briefing.evening", {}, intent="briefing.evening")
        if re.fullmatch(r"(?:проверь|посмотри|открой|покажи)(?: мой| мое| моё)? (?:календар\w*|расписание)(?: на (?P<day>сегодня|завтра))?", t) \
                and "гугл" not in t and "google" not in t:
            when = parse_when(re.search(r"(?:сегодня|завтра)", t).group(0), self.clock()) if re.search(r"(?:сегодня|завтра)", t) else None
            return Call("schedule.day", {"date": when.day.isoformat()} if when and when.day else {}, intent="schedule.day")
        if re.fullmatch(r"(?:есть|найди|когда)(?: у меня)? свободн\w+ (?:время|окно|окошко)(?: (?P<when>после обеда|утром|вечером|сегодня|завтра))?", t):
            params: dict[str, Any] = {}
            if m2 := re.search(r"после обеда", t):
                params["after"] = 13
            if "завтра" in t:
                params["date"] = (dt.datetime.fromtimestamp(self.clock()).date() + dt.timedelta(days=1)).isoformat()
            return Call("gcal.free", params, intent="gcal.free")
        return None

    # ================================================================ connectors

    def _p_connectors(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:покажи|какие|перечисли|скажи)(?: мне)?(?: все)?(?: у меня)? (?:подключенн\w+ |мои )?(?:сервис\w*|подключени\w*|интеграци\w*|аккаунт\w*)(?: подключены| есть)?", t):
            return Call("connectors.status", intent="connectors.status")
        m = re.fullmatch(r"(?P<verb>отключи|выключи|включи|подключи)\s+(?P<what>.+)", t)
        if m:
            name = connector_of(m.group("what"))
            if name is None or not re.search(r"гугл|google|gmail|почт|календар|диск|drive|документ|таблиц|sheets|docs", m.group("what")):
                return None
            on = m.group("verb") in ("включи", "подключи")
            return Call("connectors.enable", {"name": name, "on": on}, intent="connectors.enable")
        return None

    # ================================================================ mail

    def _p_mail(self, t: str) -> Outcome | None:
        if re.fullmatch(r"(?:есть|пришли|пришло)(?: ли)?(?: у меня)?(?: (?:какие[- ]?нибудь|какие то))? (?:нов\w+ |непрочитанн\w+ )?(?:письм\w*|почт\w*)"
                        r"|(?:проверь|посмотри)(?: мою)? почту|(?:что|кто)(?: мне)? (?:новое )?(?:пишут|написал\w*)", t):
            return Call("gmail.unread", intent="gmail.unread")
        m = re.fullmatch(rf"{_FIND}(?: мне)?(?: {_LAST})? (?:письм\w+|сообщени\w+ в почте) от (?P<who>.+)", t)
        if m:
            return self._mail_search("gmail.latest_from", {"sender": m.group("who").strip()}, f"from:{m.group('who').strip()}")
        m = re.fullmatch(rf"{_FIND}(?: мне)?(?: {_LAST})? письм\w+ (?:с|со) (?:прикрепленн\w+ |вложенн\w+ )?(?P<kind>pdf|пдф|вложени\w*|файл\w*|таблиц\w*|документ\w*)", t)
        if m:
            kind = m.group("kind")
            query = ("has:attachment filename:pdf" if kind in ("pdf", "пдф") else "has:attachment filename:xlsx" if kind.startswith("таблиц")
                     else "has:attachment filename:docx" if kind.startswith("документ") else "has:attachment")
            return self._mail_search("gmail.search", {"query": query, "limit": 1}, query)
        if re.fullmatch(r"(?:подготовь|напиши|составь|сделай)(?: мне)? (?:черновик )?ответ\w*(?: на)?(?: (?:это|последнее|последн\w+|его))? ?(?:письм\w*)?|ответь на (?:это |последнее )?письм\w+", t):
            return Call("gmail.draft_reply", {}, intent="gmail.draft_reply")
        if re.fullmatch(r"(?:отправь|отошли)(?: этот| мой)? (?:черновик|письмо|ответ)", t):
            return Call("gmail.send", {}, intent="gmail.send")
        if re.fullmatch(r"(?:прочитай|открой|покажи)(?: это| последнее| последн\w+)? письм\w+", t):
            return Call("gmail.read", {}, intent="gmail.read")
        if re.fullmatch(r"(?:кратко )?(?:перескажи|о чем)(?: это| последнее)? письм\w+", t):
            return Call("gmail.summarize", {}, intent="gmail.summarize")
        return None

    def _mail_search(self, tool: str, params: dict, browser_query: str) -> Outcome:
        if self.connected("google.gmail"):
            return Call(tool, params, intent=tool)
        return Call("google.search_mail", {"query": browser_query}, intent="google.search_mail")  # no API: Gmail in the browser

    # ================================================================ memory

    def _p_memory(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"запомни(?: что)?\s+(?P<name>[\w\- ]{2,40}?)\s+(?:это\s+|-\s+)?мой\s+проект(?P<about>\s+.+)?", t) or re.fullmatch(
            r"запомни(?: что)?\s+(?:мой\s+)?проект\s+(?P<name>[\w\-]{2,40}(?: [\w\-]+)?)(?:\s+(?:это|-)\s+(?P<about>.+))?", t)
        if m and m.group("name").strip() not in ("название", "название моего"):
            about = (m.group("about") or "").strip()
            params: dict[str, Any] = {"name": m.group("name").strip()}
            if about:
                params["description"] = re.sub(r"^(?:по|про|для)\s+", "", about) if about else ""
                params["description"] = f"проект {about}" if not about.startswith("проект") else about
                from .. import i18n

                if i18n.en():  # the English user's own words, without a Russian word in front of them
                    params["description"] = re.sub(r"^(?:about|for)\s+", "", about)
            return Call("memory.project", params, intent="memory.project")
        if re.fullmatch(r"запомни (?:название|имя) (?:моего |мой )?проекта", t):
            return Ask("Как называется проект?", lambda a: Call("memory.project", {"name": a.strip()}, intent="memory.project")
                       if a.strip() else Reply("Не расслышала название.", ok=False))
        m = re.fullmatch(r"(?:папка|папку) проекта (?P<name>\S+) (?:это|лежит в|находится в) (?P<where>.+)", t)
        if m:
            return None  # paths are set in the memory panel: a spoken path is too easy to mishear
        if re.fullmatch(r"(?:удали|сотри|забудь)(?: последнее)? (?:сохраненн\w+ )?(?:воспоминани\w*|запомненн\w+)", t):
            return Call("memory.delete", {"which": "last"}, intent="memory.delete")
        m = re.fullmatch(r"(?:удали|сотри) (?:воспоминани\w*|из памяти) (?:про |о |об )?(?P<about>.+)", t)
        if m:
            return Call("memory.delete", {"about": m.group("about")}, intent="memory.delete")
        if re.fullmatch(r"(?:что ты (?:обо мне )?помнишь|покажи (?:мою |свою )?память|что (?:у тебя )?(?:в памяти|сохранено))", t):
            return Call("memory.list", intent="memory.list")
        return None

    def _p_projects(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:открой|покажи|запусти)(?: мой| мою| папку| проект)*\s+(?:папку\s+|проект\s+)?(?P<name>.+?)(?:\s+проект)?", t)
        if not m or self.projects is None:
            return None
        name = re.sub(r"^(?:мой|мою|моего)\s+", "", m.group("name").strip())
        project = self.projects.project(name)
        if project is None:
            return None
        return Call("projects.open", {"name": project.name}, intent="projects.open")

    # ================================================================ files and documents

    def _p_files(self, t: str) -> Outcome | None:
        m = re.fullmatch(rf"(?:{_FIND}|открой)(?: мне)?(?: мой| мою| мое| моё| мои)?(?: самый| самую| самое)?(?: (?P<last>{_LAST}))?"
                         r" (?P<what>.+)", t)
        if not m:
            return None
        verb = t.split()[0]
        what = m.group("what")
        if re.search(r"\b(?:в интернете|в гугле|в google|в яндексе|в сети|на ютубе|на youtube|письм\w*|почт\w*)\b", what):
            return None
        period, what = period_of(what)
        where = folder_of(what)
        types = types_of(what)
        file_word = re.search(r"\b(?:файл\w*|документ\w*|pdf|пдф|word|ворд|excel|эксель|таблиц\w*|презентаци\w*|отчет\w*|отчёт\w*)\b", what)
        if not (file_word or (where and (m.group("last") or types))):
            return None
        if types is None and re.search(r"\bотчет\w*|\bотчёт\w*", what):
            types = set(DOCUMENT_TYPES)
        words = _file_words(what)
        if re.search(r"\bтаблиц\w*\b", what) and not types:
            types = {".xlsx", ".xls", ".csv"}
        params: dict[str, Any] = {}
        if words:
            params["words"] = words
        if types:
            params["types"] = sorted(types)
        if where:
            params["where"] = where
        if period:
            params["period"] = period
            if words:
                params["newest"] = True  # a time was said: the newest of that time, no question
        if m.group("last") and words:
            params["newest"] = True  # "последний": the newest one, no question
        if verb == "открой":
            if not (m.group("last") or words):
                return None
            if m.group("last"):
                params["limit"] = 1
            return Plan([Step("files.find", params), Step("files.open", uses={"path": (0, "path")})],
                        intent="files.open_latest")
        if self.connected("google.drive") and words and not where:
            return Plan([Step("files.find", params, optional=True), Step("gdrive.search", {"query": words}, optional=True)],
                        intent="files.find_everywhere")
        return Call("files.find", params, intent="files.find")

    def _p_reveal(self, t: str) -> Outcome | None:
        """"Покажи его в папке": the file just found or opened, in Explorer, selected."""
        if re.fullmatch(r"(?:покажи|открой)(?: мне)?(?: (?:его|ее|её|этот файл|файл|документ))? в (?:его |ее |её |своей )?папке|"
                        r"открой папку(?: где| в которой)? (?:с ним|с ней|с этим файлом|с файлом|он лежит|она лежит|лежит)|"
                        r"где (?:он|она|этот файл) лежит", t):
            return Call("files.reveal", {}, intent="files.reveal")
        return None

    def _p_open_about(self, t: str) -> Outcome | None:
        """"открой документ про маркетинг": a subject, not a file name (that stays office.open_file's "открой документ
        отчёт"), so it is searched in every approved folder and, when several fit, she asks which."""
        if re.fullmatch(r"открой(?: мне)?(?: мой| мою)? (?:документ\w*|файл\w*|таблиц\w*|презентаци\w*|pdf|пдф)"
                        r" (?:про|по|о|об|связанн\w+ с|на тему) .+", t):
            return self._p_files(t)
        return None

    def _p_documents(self, t: str) -> Outcome | None:
        m = re.fullmatch(r"(?:создай|сделай|составь|подготовь)(?: мне)?(?: новый)? (?:word |ворд )?(?:документ|файл)(?: word| ворд)?"
                         r" (?:с|со) (?P<what>планом на неделю|план\w* на неделю|(?:моими |мои )?задач\w*(?: на неделю)?)", t)
        if m:
            what = m.group("what")
            if what.startswith("план"):
                return Call("docs.new_word", {"title": "План на неделю", "template": "week"}, intent="docs.new_word")
            return Call("docs.new_word", {"title": "Мои задачи", "template": "tasks"}, intent="docs.new_word")
        if re.fullmatch(r"(?:кратко )?(?:перескажи|сделай краткое содержание|о чем)(?: этот| этого)? (?:документ\w*|файл\w*)|(?:кратко )?перескажи его", t):
            return Call("docs.summarize", {}, intent="docs.summarize")
        return None  # "прочитай документ" stays office.read_doc (Documents folder, by name)

    # ================================================================ web

    def _p_web(self, t: str) -> Outcome | None:
        """Only "найди информацию в интернете" with nothing to find: ask what. Real queries are the web.search rule's."""
        m = re.fullmatch(r"(?:найди|поищи|загугли|погугли)(?: мне)?(?: (?P<q>.+?))?(?: в интернете| в сети| в гугле| в google)?", t)
        if m and ((m.group("q") or "").strip() in _GENERIC_QUERY or not (m.group("q") or "").strip()) and t.split()[0] in (
                "найди", "поищи", "загугли", "погугли"):
            return Ask("Что найти?", lambda a: Call("web.search", {"query": a.strip()}, intent="web.search")
                       if a.strip() else Reply("Не расслышала.", ok=False))
        return None

    # ================================================================ workflows

    def workflow(self, t: str) -> Outcome | None:
        """Several steps in one phrase whose results feed each other. Runs before the compound splitter."""
        m = re.fullmatch(rf"{_FIND}(?: мне)?(?: мой| мою)?(?: (?P<last>{_LAST}))? (?P<what>(?:документ|отчет|файл|pdf|пдф|word|ворд)\w*(?: [\w\-]+){{0,4}}?)"
                         r" (?:и )?(?:сделай (?:из него |по нему )?краткое содержание|(?:кратко )?перескажи(?: его)?|сократи его)"
                         r"(?: и)? (?:создай|сделай|сохрани)(?: из этого)?(?: отдельный| новый)?(?: word| ворд)? (?:файл|документ)\w*(?: с выводами)?", t)
        if m:
            find = self._find_params(m.group("what"), bool(m.group("last")))
            find = {**find, "limit": 1} if m.group("last") or "words" not in find else find
            return Plan([Step("files.find", find),
                         Step("docs.summarize", uses={"path": (0, "path")}),
                         Step("docs.save_summary", uses={"summary": (1, "summary"), "source": (1, "path")})],
                        intent="workflow.summary_document")
        m = re.fullmatch(rf"{_FIND}(?: мне)?(?: мой| мою)?(?: (?P<last>{_LAST}))? (?P<what>(?:документ|отчет|файл|презентаци|таблиц)\w*(?: [\w\-]+){{0,4}}?)"
                         rf" (?:и )?открой (?:его|ее|её)(?: и)? {_REMIND}(?: мне)? (?P<rest>.+)", t)
        if m:
            find = self._find_params(m.group("what"), bool(m.group("last")))
            find = {**find, "limit": 1} if m.group("last") or "words" not in find else find
            rest = m.group("rest")
            when = parse_when(rest, self.clock())
            task = _label(when.rest if when else rest) or "закончить"

            def plan(moment: float) -> Plan:
                return Plan([Step("files.find", find),
                             Step("files.open", uses={"path": (0, "path")}),
                             Step("reminder.add", {"due": int(moment), "text": task}, uses={"related": (0, "path")})],
                            intent="workflow.find_open_remind")

            if when is not None and when.moment is not None:
                return plan(when.moment)

            day = when.day if when is not None and when.day is not None else None

            def at(answer: str) -> Outcome:
                said = parse_when(answer if re.match(r"(?:в|на|к)\s", answer.lower()) else f"в {answer}", self.clock())
                if said is None or said.moment is None:
                    return Reply("Не поняла время.", ok=False)
                if day is None:
                    return plan(said.moment)
                return plan(dt.datetime.combine(day, dt.datetime.fromtimestamp(said.moment).time()).timestamp())

            return Ask("Во сколько напомнить?", at)
        return None

    def _find_params(self, what: str, newest: bool = False) -> dict[str, Any]:
        types = types_of(what) or (set(DOCUMENT_TYPES) if re.search(r"документ|отчет|файл", what) else None)
        params: dict[str, Any] = {}
        words = _file_words(what)
        if words:
            params["words"] = words
        if types:
            params["types"] = sorted(types)
        where = folder_of(what)
        if where:
            params["where"] = where
        if newest and words:
            params["newest"] = True
        return params


def _label(text: str) -> str:
    """What to remind about, as said: "про встречу" stays "про встречу" (the old reminders read it that way)."""
    text = re.sub(r"^(?:о том,? )?(?:что|чтобы)\s+", "", (text or "").strip())
    text = re.sub(r"^мне\s+", "", text)
    return re.sub(r"\s+", " ", text).strip()


_FILE_NOISE = re.compile(r"\b(?:файл\w*|документ\w*|word|ворд|excel|эксель|pdf|пдф|таблиц\w*|презентаци\w*|отчет\w*|"
                         r"(?:в|во|на|из|с)\s+(?:\w+\s+)?(?:загрузк\w*|скачанн\w*|рабоч\w+ стол\w*|документах|картинк\w*|изображени\w*|фото\w*|музык\w*|видео)|"
                         r"по|про|о|об|связанн\w+ с|связанн\w+|с|мой|мою|мое|моё|мои|последн\w*|свеж\w*|нов\w*|недавн\w*|самый|самую|"
                         r"самое|этот|эту|все|всё|какой нибудь|какой-нибудь)\b")


_PERIODS = (
    (r"(?:за |с )?(?:сегодня|сегодняшн\w*)|(?:from )?today", "today"),
    (r"(?:за |с )?(?:вчера|вчерашн\w*)|(?:from )?yesterday", "yesterday"),
    (r"(?:с|на|за|от) прошл\w+ недел\w*|прошлонедельн\w*|(?:from |of )?last week", "last_week"),
    (r"(?:с|на|за|от) эт\w+ недел\w*|(?:from |of )?this week", "this_week"),
    (r"(?:с|в|за|от) прошл\w+ месяц\w*|(?:from |of )?last month", "last_month"),
    (r"(?:с|в|за|от) эт\w+ месяц\w*|(?:from |of )?this month", "this_month"),
)
_EN_NOISE = re.compile(r"\b(?:about|from|the|my|called|named|of|on|with|a|an|for)\b")


def period_of(what: str) -> tuple[str, str]:
    """("last_week", the words without it) for "презентацию с прошлой недели про дроны"; ("", what) when no time is said."""
    for pattern, period in _PERIODS:
        m = re.search(rf"\b(?:{pattern})\b", what)
        if m:
            return period, re.sub(r"\s+", " ", what[:m.start()] + " " + what[m.end():]).strip()
    return "", what


def _file_words(what: str) -> str:
    """The name part of "документ про aerocash" -> "aerocash"; "таблицу расходов" -> "расходов"."""
    if re.search(r"\bотчет\w*|\bотчёт\w*", what) and not re.sub(r"\bотч[её]т\w*", "", _FILE_NOISE.sub(" ", what)).strip():
        return "отчет"
    return re.sub(r"\s+", " ", _EN_NOISE.sub(" ", _FILE_NOISE.sub(" ", what))).strip()


__all__ = ["ProductivityRules", "NoMatch"]
