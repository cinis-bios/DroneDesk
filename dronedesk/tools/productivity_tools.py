"""The local productivity tools: reminders, today's tasks, files, documents, memory, web reading, connectors, briefings.

Every tool here returns the plain fact in `Result.say` (times, names, paths exactly as they are) and the structured
result in `Result.data` for the next step of a plan. The character's manner is added later by reactions.py and never
changes what is said here.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..productivity import documents as docs
from ..productivity.connectors import ConnectorManager, State, connector_of
from ..productivity.context import Context
from ..productivity.files import FileManager, PathRefused, RunsCode, folder_of
from ..productivity.memory import ProjectMemory, Refused
from ..productivity.reminders import REPEAT_WORDS, ReminderBook
from ..productivity.summarize import SummaryError, bullets, summarize
from ..productivity.web import WebError, read_page
from .base import Access, Param, Registry, Result, Tool

log = logging.getLogger("dronedesk.tools.productivity")

FOLDER_NAMES = {"downloads": "Загрузки", "desktop": "Рабочий стол", "documents": "Документы", "pictures": "Изображения",
                "music": "Музыка", "videos": "Видео"}
TYPE_NAMES = {".pdf": "PDF", ".docx": "документ Word", ".xlsx": "таблица Excel", ".pptx": "презентация", ".txt": "текст",
              ".csv": "таблица CSV"}
MORNING_ITEMS = 3  # the morning brief names this many of the day's plans, then "and N more": four sentences at most
DAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")


@dataclass
class Services:
    reminders: ReminderBook
    files: FileManager
    memory: ProjectMemory
    connectors: ConnectorManager
    context: Context
    knowledge: Any = None  # knowledge.Knowledge: tasks and facts
    schedule: Any = None  # schedule.Schedule
    output_dir: Callable[[], Path] = field(default=lambda: docs_folder())  # where new documents are saved
    llm_url: str = "http://127.0.0.1:11434"
    llm_model: str = "granite4.1:3b"
    summarizer: Callable[..., tuple[str, bool]] = summarize
    translator: Callable[..., tuple[str, bool]] | None = None  # summarize.translate; tests give their own
    clipboard: Callable[[], str] | None = None  # the clipboard's text (tools/winapi.get_clipboard); tests give their own
    page_reader: Callable[[str], Any] = read_page
    opener: Callable[[str], object] = webbrowser.open
    calendar_day: Callable[[dt.date], list[tuple[float, str]]] | None = None  # Google events of a day, when connected
    clock: Callable[[], float] | None = None


PERIOD_WORDS = {"today": "за сегодня", "yesterday": "за вчера", "this_week": "за эту неделю", "last_week": "за прошлую неделю",
                "this_month": "за этот месяц", "last_month": "за прошлый месяц"}


def period_bounds(period: str, now: dt.datetime) -> tuple[float | None, float | None]:
    """The timestamps a period stands for ("last_week": Monday to Monday of the week before this one)."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    monday = day - dt.timedelta(days=day.weekday())
    first = day.replace(day=1)
    previous_first = (first - dt.timedelta(days=1)).replace(day=1)
    spans = {
        "today": (day, None), "yesterday": (day - dt.timedelta(days=1), day),
        "this_week": (monday, None), "last_week": (monday - dt.timedelta(days=7), monday),
        "this_month": (first, None), "last_month": (previous_first, first),
    }
    start, end = spans.get(period, (None, None))
    return (start.timestamp() if start else None, end.timestamp() if end else None)


def docs_folder() -> Path:
    from ..productivity.files import known_folder

    return known_folder("documents") / "DroneDesk"


def _short(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.lower().startswith(home.lower()) else text


def _kind_name(path: Path) -> str:
    return TYPE_NAMES.get(path.suffix.lower(), "файл")


def register(registry: Registry, s: Services) -> None:
    now = s.clock or s.reminders.clock
    _reminders(registry, s, now)
    _files(registry, s)
    _documents(registry, s)
    _memory(registry, s)
    _web(registry, s)
    _connectors(registry, s)
    _briefings(registry, s, now)


# ====================================================================== reminders

def _reminders(registry: Registry, s: Services, now: Callable[[], float]) -> None:
    book = s.reminders

    def add(due: int, text: str, repeat: str = "", related: str = "") -> Result:
        if related and Path(related).stem.lower() not in text.lower():
            text = f"{text}: {Path(related).stem}"  # "закончить" alone would be a riddle tomorrow
        try:
            reminder = book.add(due, text, repeat, related)
        except ValueError as error:
            reason = {"past": "Это время уже прошло.", "full": "Напоминаний слишком много: отмените ненужные.",
                      "text": "Не поняла, о чём напомнить."}.get(str(error), "Такое напоминание я не поставлю.")
            return Result.fail(reason)
        wall = book.local(reminder.due)
        ahead = reminder.due - now()
        if repeat:
            say = f"Буду напоминать {REPEAT_WORDS[repeat]} в {wall.hour}:{wall.minute:02d}: {reminder.text}."
        elif ahead < 6 * 3600:  # within a few hours a length is easier to take in than a clock time
            from ..timers import spell_seconds

            say = f"Хорошо, напомню через {spell_seconds(round(ahead))}: {reminder.text}."
        else:
            say = f"Хорошо, напомню {book.spell(reminder.due)}: {reminder.text}."
        s.context.put("reminder", reminder.id)
        return Result.done(say, data={"id": reminder.id, "due": reminder.due})

    def listing(scope: str = "pending") -> Result:
        today = book.local(now()).date()
        if scope == "today":
            items = book.on_day(today)
            return Result.done(book.describe(items, "На сегодня напоминаний нет."), data={"count": len(items)})
        if scope == "tomorrow":
            items = book.on_day(today + dt.timedelta(days=1))
            return Result.done(book.describe(items, "На завтра напоминаний нет."), data={"count": len(items)})
        if scope == "overdue":
            items = book.overdue()
            return Result.done(book.describe(items, "Просроченных напоминаний нет."), data={"count": len(items)})
        items = book.pending()
        return Result.done(book.describe(items), data={"count": len(items)})

    def _pick(which: str, about: str, date: str, statuses=("pending",)) -> tuple[list, str]:
        if about:
            found = book.find(about, statuses)
            return found, f"Не нашла напоминания «{about}»."
        if date:
            try:
                return book.on_day(dt.date.fromisoformat(date)), "На этот день напоминаний нет."
            except ValueError:
                return [], "Не поняла дату."
        if which == "next":
            nearest = book.nearest()
            return ([nearest] if nearest else []), "Напоминаний нет."
        if which == "fired":
            fired = book.fired()
            return fired[-1:], "Сработавших напоминаний нет."
        last = book.last_created()
        return ([last] if last else []), "Напоминаний нет."

    def cancel(which: str = "last", about: str = "", date: str = "") -> Result:
        found, missing = _pick(which, about, date)
        if not found:
            return Result.fail(missing)
        if len(found) > 1:
            names = "; ".join(f"{book.spell(r.due)} — {r.text}" for r in found[:4])
            return Result.fail(f"Подходит несколько: {names}. Скажите, какое: «отмени напоминание про …».")
        target = book.get(found[0].id) or found[0]
        book.cancel(target)
        return Result.done(f"Отменила напоминание: {target.text}, {book.spell(target.due)}.", data={"id": target.id})

    def complete(about: str = "") -> Result:
        found = book.find(about, ("fired", "pending")) if about else (book.fired()[-1:] or [])
        if not found:
            return Result.fail("Не нашла, что отметить." if about else "Сейчас нет сработавшего напоминания.")
        target = book.get(found[0].id) or found[0]
        book.complete(target)
        return Result.done(f"Отмечено как выполненное: {target.text}.", data={"id": target.id})

    def snooze(minutes: int = 10, about: str = "") -> Result:
        found = book.find(about, ("fired", "pending")) if about else (book.fired()[-1:] or [])
        if not found:
            return Result.fail("Нечего откладывать.")
        try:
            again = book.snooze(book.get(found[0].id) or found[0], minutes)
        except ValueError:
            return Result.fail("Отложить можно на срок от минуты до суток.")
        return Result.done(f"Отложила: {again.text}, напомню {book.spell(again.due)}.", data={"id": again.id})

    def edit(due: int, about: str = "") -> Result:
        found = book.find(about) if about else ([book.last_created()] if book.last_created() else [])
        if not found:
            return Result.fail("Не нашла, какое напоминание перенести.")
        if due < now() - 60:
            return Result.fail("Это время уже прошло.")
        changed = book.edit(found[0], due=due)
        return Result.done(f"Перенесла: {changed.text}, теперь {book.spell(changed.due)}.", data={"id": changed.id})

    def history(days: int = 1) -> Result:
        since = now() - days * 86400
        done = [h for h in book.history(since, ("done",))]
        fired = [h for h in book.history(since, ("fired", "missed"))]
        if not done and not fired:
            return Result.done("За это время напоминания не срабатывали.")
        return Result.done(f"Сработало напоминаний: {len(fired)}, выполнено: {len(done)}.",
                           data={"done": [h["text"] for h in done], "fired": [h["text"] for h in fired]})

    cat = "reminders"
    registry.register(Tool("reminder.add", "Поставить напоминание на дату и время", add,
                           {"due": Param(int, minimum=0, description="время, epoch-секунды"),
                            "text": Param(str, max_length=300, description="о чём напомнить"),
                            "repeat": Param(str, required=False, choices=tuple(REPEAT_WORDS)),
                            "related": Param(str, required=False, max_length=400)},
                           access=Access.LOCAL, category=cat, returns="id, due"))
    registry.register(Tool("reminder.list", "Сказать напоминания", listing,
                           {"scope": Param(str, required=False, choices=("pending", "today", "tomorrow", "overdue"))},
                           access=Access.READ, category=cat))
    registry.register(Tool("reminder.cancel", "Отменить напоминание", cancel,
                           {"which": Param(str, required=False, choices=("last", "next", "fired")),
                            "about": Param(str, required=False, max_length=200), "date": Param(str, required=False)},
                           access=Access.LOCAL, category=cat, returns="id"))
    registry.register(Tool("reminder.complete", "Отметить напоминание выполненным", complete,
                           {"about": Param(str, required=False, max_length=200)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("reminder.snooze", "Отложить напоминание", snooze,
                           {"minutes": Param(int, required=False, minimum=1, maximum=1440),
                            "about": Param(str, required=False, max_length=200)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("reminder.edit", "Перенести напоминание на другое время", edit,
                           {"due": Param(int, minimum=0), "about": Param(str, required=False, max_length=200)},
                           access=Access.LOCAL, category=cat))
    registry.register(Tool("reminder.history", "Сказать, что напоминалось и что выполнено", history,
                           {"days": Param(int, required=False, minimum=1, maximum=60)}, access=Access.READ, category=cat))


# ====================================================================== files

def _files(registry: Registry, s: Services) -> None:
    fm = s.files

    def find(words: str = "", types: list | None = None, where: str = "", folders: bool = False, limit: int = 5,
             newest: bool = False, period: str = "") -> Result:
        kinds = {t if t.startswith(".") else f".{t}" for t in (types or [])} or None
        after, before = period_bounds(period, dt.datetime.now())
        hits = fm.search(words, kinds, where or None, limit=max(1, min(limit, 10)), folders=folders, after=after, before=before)
        place = f" в папке «{FOLDER_NAMES[where]}»" if where in FOLDER_NAMES else ""
        if not hits:
            what = "папок" if folders else "файлов"
            when = PERIOD_WORDS.get(period, "")
            return Result.fail(f"Не нашла подходящих {what}{place}{' ' + when if when else ''}.")
        first = hits[0]
        s.context.put("file", str(first.path))
        s.context.put("files", [str(h.path) for h in hits])
        data: dict = {"path": str(first.path), "name": first.path.name, "count": len(hits)}
        if words and len(hits) > 1 and not newest:
            # a name was asked for, several fit and "последний" was not said: the user chooses (a plan pauses here)
            data["choices"] = [{"path": str(h.path), "label": h.path.name} for h in hits[:4]]
            names = "; ".join(f"{i + 1}) {h.path.name}" for i, h in enumerate(hits[:4]))
            return Result.done(f"Нашла несколько: {names}. Какой?", data=data)
        when = dt.datetime.fromtimestamp(first.modified)
        return Result.done(f"Нашла{place}: {first.path.name} (изменён {when.day}.{when.month:02d} в {when.hour}:{when.minute:02d}).",
                           detail=str(first.path), data=data)

    def reveal(path: str = "") -> Result:
        """"Покажи в папке": Explorer opens the file's folder with the file selected (read-only)."""
        target = path or s.context.get("file") or ""
        if not target:
            return Result.fail("Не знаю, какой файл показать: сначала найдите его.")
        try:
            shown = fm.reveal(target)
        except PathRefused:
            return Result.fail("Этот файл вне разрешённых папок: показывать его я не буду.")
        except OSError:
            return Result.fail("Не получилось открыть папку.")
        return Result.done(f"Показываю {shown.name} в папке.", detail=str(shown), data={"folder": str(shown.parent)})

    def open_path(path: str = "") -> Result:
        target = path or s.context.get("file") or ""
        if not target:
            return Result.fail("Не знаю, какой файл открыть: сначала найдите его.")
        try:
            opened = fm.open(target)
        except RunsCode:
            return Result.fail("Программы и скрипты я не запускаю: откройте этот файл сами.")
        except PathRefused:
            return Result.fail("Этот файл вне разрешённых папок: открывать его я не буду.")
        except OSError:
            return Result.fail("Не получилось открыть файл: возможно, для него нет программы.")
        s.context.put("file", str(opened))
        return Result.done(f"Открываю {opened.name}.", detail=str(opened), data={"path": str(opened)})

    def open_folder(where: str = "", path: str = "") -> Result:
        roots = fm.roots()
        target = roots.get(where) if where else (Path(path) if path else None)
        if target is None:
            return Result.fail("Не знаю такой папки.")
        try:
            fm.open(target)
        except PathRefused:
            return Result.fail("Эта папка вне разрешённых.")
        return Result.done(f"Открываю папку «{FOLDER_NAMES.get(where, Path(target).name)}».", data={"path": str(target)})

    def create_folder(name: str, where: str = "documents") -> Result:
        parent = fm.roots().get(where)
        if parent is None:
            return Result.fail("Не знаю, где создать папку.")
        try:
            made = fm.create_folder(parent, name)
        except FileExistsError:
            return Result.fail(f"Папка «{name}» там уже есть.")
        except PathRefused:
            return Result.fail("Такое имя папки не подходит.")
        return Result.done(f"Создала папку «{made.name}» в папке «{FOLDER_NAMES.get(where, parent.name)}».", data={"path": str(made)})

    def rename(path: str, name: str) -> Result:
        try:
            new = fm.rename(path, name)
        except FileExistsError:
            return Result.fail("Файл с таким именем уже есть.")
        except (PathRefused, FileNotFoundError):
            return Result.fail("Этот файл переименовать нельзя.")
        return Result.done(f"Переименовала в «{new.name}».", data={"path": str(new)})

    def copy(path: str, where: str) -> Result:
        folder = fm.roots().get(where) or where
        try:
            new = fm.copy(path, folder)
        except (PathRefused, FileNotFoundError):
            return Result.fail("Скопировать туда нельзя.")
        return Result.done(f"Скопировала: {new.name}.", detail=str(new), data={"path": str(new)})

    def move(path: str, where: str) -> Result:
        folder = fm.roots().get(where) or where
        try:
            new = fm.move(path, folder)
        except FileExistsError:
            return Result.fail("Там уже есть файл с таким именем: ничего не трогаю.")
        except (PathRefused, FileNotFoundError):
            return Result.fail("Переместить туда нельзя.")
        return Result.done(f"Переместила {new.name}.", detail=str(new), data={"path": str(new)})

    def delete(path: str) -> Result:
        try:
            gone = fm.delete(path)
        except (PathRefused, FileNotFoundError):
            return Result.fail("Этот файл удалять нельзя.")
        except OSError:
            return Result.fail("Корзина не приняла файл: ничего не удалено.")
        return Result.done(f"Переместила в корзину: {gone.name}.", data={"path": str(gone)})

    def search_content(phrase: str, where: str = "") -> Result:
        hits = fm.search_content(phrase, where=where or None)
        if not hits:
            return Result.fail(f"Не нашла документов, где есть «{phrase}».")
        s.context.put("file", str(hits[0][0].path))
        names = "; ".join(f.path.name for f, _ in hits[:3])
        return Result.done(f"Нашла в документах: {names}.", detail="\n".join(f"{f.path}: …{snip}…" for f, snip in hits),
                           data={"path": str(hits[0][0].path), "name": hits[0][0].path.name})

    def confirm_path(verb: str) -> Callable[[dict], str]:
        return lambda p: f"{verb} «{Path(p.get('path', '')).name}»" + (f" в «{p['where']}»" if p.get("where") else "") + "?"

    cat = "files"
    registry.register(Tool("files.find", "Найти файл или папку по имени, типу и месту (самые новые первыми)", find,
                           {"words": Param(str, required=False, max_length=200), "types": Param(list, required=False, max_length=12),
                            "where": Param(str, required=False, choices=tuple(FOLDER_NAMES)), "folders": Param(bool, required=False),
                            "limit": Param(int, required=False, minimum=1, maximum=10),
                            "newest": Param(bool, required=False, description="взять самый новый, не спрашивать"),
                            "period": Param(str, required=False, choices=tuple(PERIOD_WORDS),
                                            description="когда изменён: today, yesterday, this_week, last_week, this_month, last_month")},
                           access=Access.READ, category=cat, returns="path, name, count, choices?"))
    registry.register(Tool("files.reveal", "Показать файл в его папке (Проводник, файл выделен)", reveal,
                           {"path": Param(str, required=False, max_length=1000)}, access=Access.READ, category=cat))
    registry.register(Tool("files.open", "Открыть файл программой Windows", open_path,
                           {"path": Param(str, required=False, max_length=1000)}, access=Access.LOCAL, category=cat, returns="path"))
    registry.register(Tool("files.open_known", "Открыть папку Загрузки, Документы, Рабочий стол…", open_folder,
                           {"where": Param(str, required=False, choices=tuple(FOLDER_NAMES)),
                            "path": Param(str, required=False, max_length=1000)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("files.new_folder", "Создать папку", create_folder,
                           {"name": Param(str, max_length=150), "where": Param(str, required=False, choices=tuple(FOLDER_NAMES))},
                           access=Access.LOCAL, category=cat, returns="path"))
    registry.register(Tool("files.rename", "Переименовать файл", rename, {"path": Param(str, max_length=1000), "name": Param(str, max_length=150)},
                           access=Access.SENSITIVE, category=cat, confirm_text=lambda p: f"Переименовать «{Path(p['path']).name}» в «{p['name']}»?"))
    registry.register(Tool("files.copy", "Скопировать файл в папку", copy,
                           {"path": Param(str, max_length=1000), "where": Param(str, max_length=1000)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("files.move", "Переместить файл в папку", move,
                           {"path": Param(str, max_length=1000), "where": Param(str, max_length=1000)},
                           access=Access.SENSITIVE, category=cat, confirm_text=confirm_path("Переместить")))
    registry.register(Tool("files.delete", "Удалить файл в корзину", delete, {"path": Param(str, max_length=1000)},
                           access=Access.HIGH, category=cat, confirm_text=confirm_path("Удалить в корзину")))
    registry.register(Tool("files.search_text", "Найти документы, в тексте которых есть слова", search_content,
                           {"phrase": Param(str, max_length=200), "where": Param(str, required=False, choices=tuple(FOLDER_NAMES))},
                           access=Access.READ, category=cat, returns="path, name"))


# ====================================================================== documents

def _documents(registry: Registry, s: Services) -> None:
    fm = s.files

    def _source(path: str) -> Path | Result:
        target = path or s.context.get("file") or ""
        if not target:
            return Result.fail("Не знаю, какой документ: сначала найдите его.")
        try:
            return fm.check(target)
        except PathRefused:
            return Result.fail("Этот файл вне разрешённых папок.")

    def _new_path(stem: str, suffix: str) -> Path:
        folder = s.output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", stem).strip(" .")[:80] or "Документ"
        target, n = folder / f"{clean}{suffix}", 2
        while target.exists():
            target, n = folder / f"{clean} ({n}){suffix}", n + 1
        return target

    def read(path: str = "") -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            text = docs.extract_text(source)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        first = " ".join(text.split())[:300]
        return Result.done(f"{source.name}: {first}" if first else f"{source.name} пустой.", detail=text[:20000],
                           data={"path": str(source), "text": text})

    def summarize_doc(path: str = "") -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            text = docs.extract_text(source)
            summary, cut = s.summarizer(text, url=s.llm_url, model=s.llm_model)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        except SummaryError as error:
            return Result.fail(str(error))
        points, conclusion = bullets(summary)
        spoken = conclusion or (points[0] if points else summary.splitlines()[0])
        note = " Пересказала только начало: документ длинный." if cut else ""
        return Result.done(f"Кратко: {spoken}{note}", detail=summary,
                           data={"path": str(source), "summary": summary, "source": source.name})

    def copied() -> str:
        from . import winapi

        return ((s.clipboard or winapi.get_clipboard)() or "").strip()

    def summarize_clipboard() -> Result:
        """"Перескажи, что я скопировал": the local model on the clipboard's text (its first 3500 characters)."""
        text = copied()
        if not text:
            return Result.fail("В буфере нет текста.")
        try:
            summary, cut = s.summarizer(text, url=s.llm_url, model=s.llm_model)
        except SummaryError as error:
            return Result.fail(str(error))
        points, conclusion = bullets(summary)
        spoken = conclusion or (points[0] if points else summary.splitlines()[0])
        note = " Пересказала только начало: текст длинный." if cut else ""
        return Result.done(f"Кратко: {spoken}{note}", detail=summary, data={"summary": summary})

    def translate_clipboard(to: str = "") -> Result:
        """"Переведи, что я скопировал": into English if it is Russian, else into Russian (or as asked)."""
        from ..productivity.summarize import translate

        text = copied()
        if not text:
            return Result.fail("В буфере нет текста.")
        try:
            english, cut = (s.translator or translate)(text, to=to, url=s.llm_url, model=s.llm_model)
        except SummaryError as error:
            return Result.fail(str(error))
        note = " Перевела только начало: текст длинный." if cut else ""
        spoken = english if len(english) <= 220 else english[:200].rsplit(" ", 1)[0] + "…"
        return Result.done(f"Перевод: {spoken}{note}", detail=english, data={"text": english})

    def save_summary(summary: str, source: str = "") -> Result:
        name = Path(source).stem if source else "документ"
        target = _new_path(f"Выводы — {name}", ".docx")
        points, conclusion = bullets(summary)
        sections = [("Краткое содержание", [f"- {p}" for p in points] or [summary])]
        if conclusion:
            sections.append(("Вывод", [conclusion]))
        if source:
            sections.append(("Источник", [Path(source).name]))
        docs.new_docx(target, f"Выводы: {name}", sections)
        s.context.put("file", str(target))
        return Result.done(f"Сохранила выводы в «{target.name}», папка {_short(target.parent)}.", detail=str(target),
                           data={"path": str(target)})

    def new_word(title: str, template: str = "") -> Result:
        sections: list[tuple[str, list[str]]] = []
        if template == "week":
            start = dt.date.today()
            monday = start - dt.timedelta(days=start.weekday()) + dt.timedelta(days=7 if start.weekday() >= 5 else 0)
            sections = [(f"{DAYS[i]}, {(monday + dt.timedelta(days=i)).strftime('%d.%m')}", ["- "]) for i in range(7)]
        elif template == "tasks" and s.knowledge is not None:
            open_tasks = [t["text"] for t in getattr(s.knowledge, "tasks", []) if not t.get("done")]
            sections = [("Задачи", [f"- {t}" for t in open_tasks] or ["Открытых задач нет."])]
        target = _new_path(title, ".docx")
        docs.new_docx(target, title, sections)
        s.context.put("file", str(target))
        try:
            fm.opener(str(target))
        except OSError:
            pass
        return Result.done(f"Создала документ «{target.name}» в папке {_short(target.parent)}.", detail=str(target),
                           data={"path": str(target)})

    def replace(old: str, new: str, path: str = "", in_place: bool = False) -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            edited = docs.docx_replace(source, old, new, in_place=in_place)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        if not edited.changes:
            return Result.fail(f"«{old}» в документе не нашлось.")
        where = "в самом документе" if in_place else f"в копии «{edited.path.name}»"
        return Result.done(f"Заменила {edited.changes} раз {where}.", data={"path": str(edited.path)})

    def append(text: str, path: str = "", heading: str = "", in_place: bool = False) -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        if source.suffix.lower() != ".docx":
            return Result.fail("Дописывать умею только в документы Word (.docx).")
        try:
            edited = docs.docx_append(source, [text], heading, in_place=in_place)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        return Result.done(f"Дописала в «{edited.path.name}».", data={"path": str(edited.path)})

    def sheet_count(column: str, value: str, path: str = "") -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            hits, total = docs.xlsx_count(source, column, value)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        return Result.done(f"«{value}» в столбце «{column}»: {hits} из {total}.", data={"count": hits, "total": total})

    def sheet_append(cells: list, path: str = "", in_place: bool = False) -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            edited = docs.xlsx_append(source, [cells], in_place=in_place)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        return Result.done(f"Добавила строку в «{edited.path.name}».", data={"path": str(edited.path)})

    def pdf_extract(pages: list, path: str = "") -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        numbers = [int(p) for p in pages if isinstance(p, (int, float)) or str(p).isdigit()]
        if not numbers:
            return Result.fail("Не поняла, какие страницы.")
        target = _new_path(f"{source.stem} — стр {numbers[0]}-{numbers[-1]}", ".pdf")
        try:
            docs.pdf_pages(source, numbers, target)
        except docs.Unsupported as error:
            return Result.fail(str(error))
        return Result.done(f"Сохранила страницы в «{target.name}».", data={"path": str(target)})

    def to_pdf(path: str = "") -> Result:
        source = _source(path)
        if isinstance(source, Result):
            return source
        try:
            made = docs.to_pdf(source, _new_path(source.stem, ".pdf"))
        except docs.Unsupported as error:
            return Result.fail(str(error))
        return Result.done(f"Сделала PDF: «{made.name}».", data={"path": str(made)})

    def new_deck(title: str, slides: list | None = None) -> Result:
        target = _new_path(title, ".pptx")
        body = [(title, [])] + [(str(x), []) for x in (slides or [])]
        docs.new_pptx(target, body)
        return Result.done(f"Создала презентацию «{target.name}».", data={"path": str(target)})

    cat = "documents"
    in_place = Param(bool, required=False, description="изменить сам файл, а не копию")
    registry.register(Tool("docs.read", "Прочитать документ (Word, Excel, PowerPoint, PDF, текст)", read,
                           {"path": Param(str, required=False, max_length=1000)}, access=Access.READ, category=cat, returns="path, text"))
    registry.register(Tool("docs.summarize", "Кратко пересказать документ", summarize_doc,
                           {"path": Param(str, required=False, max_length=1000)}, access=Access.READ, category=cat,
                           timeout_s=180, returns="path, summary, source"))
    registry.register(Tool("clipboard.summarize", "Кратко пересказать текст из буфера обмена", summarize_clipboard,
                           access=Access.READ, category="clipboard", timeout_s=180, returns="summary"))
    registry.register(Tool("clipboard.translate", "Перевести текст из буфера обмена", translate_clipboard,
                           {"to": Param(str, required=False, choices=("en", "ru"))},
                           access=Access.READ, category="clipboard", timeout_s=180, returns="text"))
    registry.register(Tool("docs.save_summary", "Сохранить выводы в новый документ Word", save_summary,
                           {"summary": Param(str, max_length=20000), "source": Param(str, required=False, max_length=1000)},
                           access=Access.LOCAL, category=cat, returns="path"))
    registry.register(Tool("docs.new_word", "Создать документ Word с заголовком (шаблон: план на неделю, задачи)", new_word,
                           {"title": Param(str, max_length=120), "template": Param(str, required=False, choices=("week", "tasks"))},
                           access=Access.LOCAL, category=cat, returns="path"))
    registry.register(Tool("docs.replace", "Заменить текст в документе Word", replace,
                           {"old": Param(str, max_length=500), "new": Param(str, max_length=500),
                            "path": Param(str, required=False, max_length=1000), "in_place": in_place},
                           access=Access.SENSITIVE, category=cat,
                           confirm_text=lambda p: f"Заменить «{p['old']}» на «{p['new']}»" + (" прямо в документе?" if p.get("in_place") else " (в копии документа)?")))
    registry.register(Tool("docs.append", "Дописать абзац в документ Word", append,
                           {"text": Param(str, max_length=5000), "path": Param(str, required=False, max_length=1000),
                            "heading": Param(str, required=False, max_length=200), "in_place": in_place},
                           access=Access.SENSITIVE, category=cat,
                           confirm_text=lambda p: "Дописать текст " + ("прямо в документ?" if p.get("in_place") else "в копию документа?")))
    registry.register(Tool("sheets.count", "Посчитать строки таблицы Excel со значением в столбце", sheet_count,
                           {"column": Param(str, max_length=100), "value": Param(str, max_length=100),
                            "path": Param(str, required=False, max_length=1000)}, access=Access.READ, category=cat))
    registry.register(Tool("sheets.append", "Добавить строку в таблицу Excel", sheet_append,
                           {"cells": Param(list, max_length=50), "path": Param(str, required=False, max_length=1000), "in_place": in_place},
                           access=Access.SENSITIVE, category=cat,
                           confirm_text=lambda p: f"Добавить строку ({', '.join(map(str, p['cells']))})" + (" в саму таблицу?" if p.get("in_place") else " в копию таблицы?")))
    registry.register(Tool("pdf.extract", "Сохранить выбранные страницы PDF в новый файл", pdf_extract,
                           {"pages": Param(list, max_length=500), "path": Param(str, required=False, max_length=1000)},
                           access=Access.LOCAL, category=cat))
    registry.register(Tool("docs.to_pdf", "Сохранить документ Word или презентацию как PDF", to_pdf,
                           {"path": Param(str, required=False, max_length=1000)}, access=Access.LOCAL, category=cat, timeout_s=120))
    registry.register(Tool("slides.new", "Создать презентацию PowerPoint", new_deck,
                           {"title": Param(str, max_length=120), "slides": Param(list, required=False, max_length=30)},
                           access=Access.LOCAL, category=cat))


# ====================================================================== memory

def _memory(registry: Registry, s: Services) -> None:
    mem = s.memory

    def save_project(name: str, description: str = "", path: str = "") -> Result:
        if not path:
            found = s.files.search(name, folders=True, limit=3)
            if len(found) == 1:
                path = str(found[0].path)
                if found[0].path.name.lower() == name.lower():
                    name = found[0].path.name  # the recogniser writes lower case; the folder has the real spelling
        try:
            project = mem.save_project(name, description, path)
        except Refused as error:
            return Result.fail(str(error))
        s.files.forget_cache()
        where = f" Папка: {_short(Path(project.path))}." if project.path else " Папку пока не знаю: скажите «папка проекта … — это …» или добавьте в меню «Память»."
        about = f" — {project.description}" if project.description else ""
        return Result.done(f"Запомнила проект {project.name}{about}.{where}", data={"name": project.name, "path": project.path})

    def open_project(name: str) -> Result:
        project = mem.project(name)
        if project is None:
            return Result.fail(f"Проекта «{name}» я не знаю. Скажите: «запомни, что {name} — мой проект …».")
        if not project.path or not Path(project.path).is_dir():
            return Result.fail(f"Не знаю, где папка проекта {project.name}.")
        try:
            s.files.open(project.path)
        except (PathRefused, OSError):
            return Result.fail("Эта папка вне разрешённых.")
        return Result.done(f"Открываю проект {project.name}.", data={"path": project.path})

    def listing() -> Result:
        """One sentence (docs/V3_PLAN.md F5): how many, the newest, and the Memory window opens with all of them; the
        names go to the model as data, never read out as a list."""
        from ..journal import memory_review

        projects, items = mem.projects(), mem.all()
        facts = list(getattr(s.knowledge, "facts", []) or [])
        total = len(projects) + len(items) + len(facts)
        if not total:
            return Result.done(memory_review([]), data={"count": 0})
        parts = [f"проект {p.name}" for p in projects[:5]] + [m.title for m in items[:5]] + facts[-3:]
        return Result.done(memory_review(facts, items, projects), data={"count": total, "saved": parts, "open": "memory"})

    def forget(about: str = "", which: str = "") -> Result:
        if which == "last" or not about:
            target = mem.last()
            if target is None:
                return Result.fail("Сохранённых воспоминаний нет.")
            mem.delete(target.id)
            return Result.done(f"Удалила: {target.title}.")
        project = mem.project(about)
        if project is not None:
            mem.delete_project(project.name)
            return Result.done(f"Забыла проект {project.name}.")
        hits = mem.find(about)
        if not hits:
            return Result.fail(f"Не нашла воспоминания про «{about}».")
        for hit in hits:
            mem.delete(hit.id)
        return Result.done(f"Удалила: {', '.join(h.title for h in hits[:3])}.")

    def confirm_forget(p: dict) -> str:
        if p.get("which") == "last" or not p.get("about"):
            last = mem.last()
            return f"Удалить последнее воспоминание «{last.title}»?" if last else "Удалить последнее воспоминание?"
        return f"Удалить из памяти «{p['about']}»?"

    def remember(kind: str, title: str, value: str) -> Result:
        try:
            saved = mem.save(kind, title, value)
        except Refused as error:
            return Result.fail(str(error))
        return Result.done(f"Запомнила: {saved.title} — {saved.value}.")

    def export() -> Result:
        target = s.output_dir()
        target.mkdir(parents=True, exist_ok=True)
        path = mem.export(target / f"память-{dt.date.today().isoformat()}.json", getattr(s.knowledge, "facts", []))
        return Result.done(f"Сохранила память в файл {path.name}.", detail=str(path), data={"path": str(path)})

    cat = "memory"
    registry.register(Tool("memory.project", "Запомнить проект: название, описание, папка", save_project,
                           {"name": Param(str, max_length=80), "description": Param(str, required=False, max_length=300),
                            "path": Param(str, required=False, max_length=1000)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("projects.open", "Открыть папку сохранённого проекта", open_project, {"name": Param(str, max_length=80)},
                           access=Access.LOCAL, category=cat, returns="path"))
    registry.register(Tool("memory.list", "Сказать, что сохранено в памяти", listing, access=Access.READ, category=cat))
    registry.register(Tool("memory.delete", "Удалить сохранённое воспоминание", forget,
                           {"about": Param(str, required=False, max_length=200), "which": Param(str, required=False, choices=("last",))},
                           access=Access.SENSITIVE, category=cat, confirm_text=confirm_forget))
    registry.register(Tool("memory.save", "Запомнить предпочтение, программу, папку или привычку", remember,
                           {"kind": Param(str, choices=("preference", "app", "directory", "routine", "note")),
                            "title": Param(str, max_length=120), "value": Param(str, max_length=500)}, access=Access.LOCAL, category=cat))
    registry.register(Tool("memory.export", "Сохранить память в файл", export, access=Access.LOCAL, category=cat))


# ====================================================================== web

def _web(registry: Registry, s: Services) -> None:
    def read_url(url: str) -> Result:
        try:
            page = s.page_reader(url)
        except WebError as error:
            return Result.fail(str(error))
        head = page.title or url
        about = page.description or " ".join(page.text.split())[:200]
        return Result.done(f"{head}. {about}".strip(), detail=page.text[:20000], data={"url": page.url, "text": page.text,
                                                                                   "title": page.title})

    def summarize_url(url: str) -> Result:
        try:
            page = s.page_reader(url)
            summary, cut = s.summarizer(page.text, url=s.llm_url, model=s.llm_model)
        except WebError as error:
            return Result.fail(str(error))
        except SummaryError as error:
            return Result.fail(str(error))
        points, conclusion = bullets(summary)
        return Result.done(f"Кратко: {conclusion or (points[0] if points else summary)}", detail=summary,
                           data={"summary": summary, "source": page.title or url})

    registry.register(Tool("web.read", "Прочитать заголовок и текст страницы", read_url, {"url": Param(str, max_length=2000)},
                           access=Access.READ, category="web", timeout_s=30, returns="url, title, text"))
    registry.register(Tool("web.summarize", "Кратко пересказать страницу", summarize_url, {"url": Param(str, max_length=2000)},
                           access=Access.READ, category="web", timeout_s=180, returns="summary, source"))


# ====================================================================== connectors

def _connectors(registry: Registry, s: Services) -> None:
    def status() -> Result:
        return Result.done(s.connectors.describe())

    def switch(name: str, on: bool) -> Result:
        changed = s.connectors.enable(name, on)
        if not changed:
            return Result.fail("Не знаю такого сервиса.")
        titles = ", ".join(c.title for c in changed)
        return Result.done(f"{'Включила' if on else 'Отключила'}: {titles}.")

    registry.register(Tool("connectors.status", "Показать подключённые сервисы", status, access=Access.READ, category="connectors"))
    registry.register(Tool("connectors.enable", "Включить или отключить сервис", switch,
                           {"name": Param(str, max_length=40), "on": Param(bool)}, access=Access.LOCAL, category="connectors"))


# ====================================================================== briefings

def _briefings(registry: Registry, s: Services, now: Callable[[], float]) -> None:
    book = s.reminders

    def _calendar(day: dt.date) -> tuple[list[str], str]:
        lines: list[str] = []
        note = ""
        if s.schedule is not None:
            for moment, event in s.schedule.on_day(day):
                lines.append(event.title if event.all_day else f"в {book.local(moment).hour}:{book.local(moment).minute:02d} {event.title}")
        if s.calendar_day is not None:
            try:
                for moment, title in s.calendar_day(day):
                    lines.append(f"в {book.local(moment).hour}:{book.local(moment).minute:02d} {title}")
            except Exception as error:  # noqa: BLE001 - Google failing does not spoil the local part
                note = f" Google Календарь сейчас недоступен ({type(error).__name__})."
        return lines, note

    def today(date: str = "") -> Result:
        day = dt.date.fromisoformat(date) if date else book.local(now()).date()
        events, note = _calendar(day)
        reminders = [f"в {book.local(r.due).hour}:{book.local(r.due).minute:02d} {r.text}" for r in book.on_day(day)]
        tasks = [t["text"] for t in getattr(s.knowledge, "tasks", []) if not t.get("done")] if s.knowledge else []
        overdue = book.overdue() if day == book.local(now()).date() else []
        parts = []
        if events:
            parts.append("встречи: " + ", ".join(events[:5]))
        if reminders:
            parts.append("напоминания: " + ", ".join(reminders[:5]))
        if tasks:
            parts.append(f"открытые задачи ({len(tasks)}): " + ", ".join(tasks[:4]))
        if overdue:
            parts.append(f"просрочено: {len(overdue)}")
        label = "Сегодня" if day == book.local(now()).date() else ("Завтра" if day == book.local(now()).date() + dt.timedelta(days=1) else day.strftime("%d.%m"))
        if not parts:
            return Result.done(f"{label} ничего не запланировано, открытых задач нет.{note}")
        return Result.done(f"{label} — " + "; ".join(parts) + "." + note,
                           data={"events": events, "reminders": reminders, "tasks": tasks})

    def evening() -> Result:
        start = dt.datetime.combine(book.local(now()).date(), dt.time())
        since = book.epoch(start)
        done = [h["text"] for h in book.history(since, ("done",))]
        if s.knowledge is not None:
            done += [t["text"] for t in getattr(s.knowledge, "tasks", []) if t.get("done") and t.get("finished", 0) >= since]
        pending = [t["text"] for t in getattr(s.knowledge, "tasks", []) if not t.get("done")] if s.knowledge else []
        tomorrow = book.local(now()).date() + dt.timedelta(days=1)
        events, note = _calendar(tomorrow)
        coming = [f"в {book.local(r.due).hour}:{book.local(r.due).minute:02d} {r.text}" for r in book.on_day(tomorrow)]
        parts = [f"выполнено: {len(done)}" + (f" ({', '.join(done[:3])})" if done else ""),
                 f"осталось задач: {len(pending)}" + (f" ({', '.join(pending[:3])})" if pending else "")]
        if events or coming:
            parts.append("завтра: " + ", ".join((events + coming)[:5]))
        return Result.done("Итоги дня: " + "; ".join(parts) + "." + note, data={"done": done, "pending": pending})

    def morning() -> Result:
        """The morning brief, said aloud: at most four short sentences, only what is stored here (her calendar, the
        subscribed and Google calendars, reminders, tasks). No weather: there is no local source of it, so she says nothing
        about it rather than guess."""
        moment_now = now()
        local_now = book.local(moment_now)
        day = local_now.date()
        greeting = "Доброе утро." if 4 <= local_now.hour < 12 else "Привет!"
        plan: list[tuple[float, str]] = []
        if s.schedule is not None:
            plan += [(m, e.title if e.all_day else f"в {book.local(m).hour}:{book.local(m).minute:02d} {e.title}")
                     for m, e in s.schedule.on_day(day) if e.all_day or m >= moment_now]
        if s.calendar_day is not None:
            try:
                plan += [(m, f"в {book.local(m).hour}:{book.local(m).minute:02d} {t}") for m, t in s.calendar_day(day) if m >= moment_now]
            except Exception:  # noqa: BLE001 - Google offline: the brief is the local part, said without fuss
                log.info("morning brief: Google Calendar unavailable")
        plan += [(r.due, f"в {book.local(r.due).hour}:{book.local(r.due).minute:02d} {r.text}") for r in book.on_day(day)
                 if r.due >= moment_now]
        plan.sort(key=lambda pair: pair[0])
        tasks = [t["text"] for t in getattr(s.knowledge, "tasks", []) if not t.get("done")] if s.knowledge else []
        overdue = book.overdue()
        sentences = [greeting]
        if plan:
            shown = ", ".join(text for _m, text in plan[:MORNING_ITEMS])
            more = f" и ещё {len(plan) - MORNING_ITEMS}" if len(plan) > MORNING_ITEMS else ""
            sentences.append(f"Сегодня в планах: {shown}{more}.")
        if tasks:
            sentences.append(f"Открытых задач: {len(tasks)}, первая — {tasks[0]}." if len(tasks) > 1
                             else f"Одна открытая задача: {tasks[0]}.")
        if overdue:
            sentences.append(f"Просрочено напоминаний: {len(overdue)}.")
        if len(sentences) == 1:
            sentences.append("Сегодня ничего не запланировано, открытых задач нет.")
        return Result.done(" ".join(sentences), data={"plan": [text for _m, text in plan], "tasks": tasks,
                                                      "overdue": len(overdue)})

    registry.register(Tool("briefing.morning", "Утренняя сводка: план на сегодня, задачи, просроченное", morning,
                           access=Access.READ, category="briefing"))
    registry.register(Tool("briefing.today", "Рассказать, что сегодня: встречи, напоминания, задачи", today,
                           {"date": Param(str, required=False)}, access=Access.READ, category="briefing"))
    registry.register(Tool("briefing.evening", "Подвести итоги дня", evening, access=Access.READ, category="briefing"))


__all__ = ["Services", "register", "docs_folder", "connector_of", "folder_of", "State", "os"]
