"""Watches and repeats (docs/V3_PLAN.md F4), after Telegram's Dictator: "скажи, когда в Загрузках появится файл", "скажи,
когда закончится загрузка", "следи за папкой X", "каждые 10 минут <команда>", "каждые полчаса напоминай попить воды".

- A watch only READS names and sizes in one folder, every 10 s, on a thread of its own; it never opens, moves or deletes a
  file. A file counts once its size held still for two looks (a file still being copied or downloaded is not announced
  half-written); a browser's partial download (.crdownload, .part, ...) never counts.
- A repeat is an ordinary action (a tool and its parameters, as the command engine read the phrase) run through the
  usual path by the assistant, or a reminder of the user's own words. An action that needs a "yes" is never repeated.
- At most MAX_WATCHES. Kept in `watches.json` in the data folder. A repeat missed while the PC slept runs once when it
  wakes (never several times to catch up). The files a folder held when the watch began are its baseline; after a
  restart the baseline is taken again (what came while DroneDesk was off is not announced).

The class is plain Python with injected folders, clock and wording, so the tests need no real folder or thread.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .i18n import T
from .journal import plural

log = logging.getLogger(__name__)

MAX_WATCHES = 10
LOOK_EVERY_S = 10.0
SHORTEST_REPEAT_S = 60
LONGEST_REPEAT_S = 24 * 3600
ONE_SHOT_LIFE_S = 12 * 3600  # "tell me when ..." that never happened is dropped after this long
PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp", ".!ut", ".aria2")
IGNORED = re.compile(r"^(?:~\$.*|desktop\.ini|thumbs\.db|\..*)$", re.IGNORECASE)

# The user's folders by the words they use for them (Russian stems; English words come through commands/english.py)
KNOWN = (
    ("downloads", r"загруз\w*|скачанн\w*|закач\w*|downloads?", "Загрузки", "Downloads"),
    ("documents", r"(?:мои\s+)?документ\w*|documents?", "Документы", "Documents"),
    ("desktop", r"рабоч\w+\s+стол\w*|desktop", "Рабочий стол", "Desktop"),
    ("pictures", r"изображени\w*|картин\w*|фото\w*|pictures?", "Изображения", "Pictures"),
    ("videos", r"видео|videos?", "Видео", "Videos"),
    ("music", r"музык\w*|music", "Музыка", "Music"),
)


@dataclass
class Watch:
    id: int
    kind: str  # "folder" (every new file) | "new_file" (the first new file) | "download" (a finished download) | "repeat" | "remind"
    folder: str = ""  # folder watches: the path
    label_ru: str = ""  # how she names the folder ("Загрузки")
    label_en: str = ""
    every_s: int = 0  # repeats
    tool: str = ""  # "repeat": the action...
    params: dict = field(default_factory=dict)  # ... and its parameters
    what: str = ""  # "remind": the user's own words ("попить воды")
    next_at: float = 0.0
    created: float = 0.0

    @property
    def label(self) -> str:
        return T(self.label_ru, self.label_en or self.label_ru)

    @property
    def repeats(self) -> bool:
        return self.kind in ("repeat", "remind")


def every_words(seconds: int) -> str:
    """"каждые 10 минут", "каждый час", "every 2 hours"."""
    if seconds % 3600 == 0:
        n = seconds // 3600
        return T("каждый час", "every hour") if n == 1 else T(f"каждые {n} {plural(n, 'час', 'часа', 'часов')}", f"every {n} hours")
    n = max(1, seconds // 60)
    if n == 30:
        return T("каждые полчаса", "every half hour")
    return T("каждую минуту", "every minute") if n == 1 else T(f"каждые {n} {plural(n, 'минуту', 'минуты', 'минут')}", f"every {n} minutes")


def interval_seconds(words: str) -> int | None:
    """"10 минут" -> 600, "час" -> 3600, "полчаса" -> 1800, "минуту" -> 60; None when it is no length of time."""
    from .commands.parsers import parse_duration

    words = " ".join((words or "").lower().split())
    if re.fullmatch(r"пол\s*часа|half(?: an)? hour", words):
        return 1800
    if re.fullmatch(r"час|hour|an hour", words):
        return 3600
    if re.fullmatch(r"минуту|minute|a minute", words):
        return 60
    return parse_duration(words)


def _default_scan(folder: str) -> dict[str, int]:
    """name -> size of the files directly in a folder (no subfolders, no hidden or system files)."""
    found: dict[str, int] = {}
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False) or IGNORED.match(entry.name):
                    continue
                found[entry.name] = entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return found


def _known_path(key: str) -> str | None:
    from .catalog import _known_folder

    return _known_folder(key)


def _partial(name: str) -> bool:
    return name.lower().endswith(PARTIAL)


class Watches:
    """The user's watches and repeats. `resolve(words)`: (path, label) of a folder the user named, or None (the app passes
    the command catalog's aliases). `what(tool_id)`: the action in her words, for her sentences about a repeat."""

    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time, *,
                 scan: Callable[[str], dict[str, int]] = _default_scan, known: Callable[[str], str | None] = _known_path,
                 resolve: Callable[[str], tuple[str, str] | None] | None = None, what: Callable[[str], str] | None = None,
                 exists: Callable[[str], bool] = os.path.isdir) -> None:
        self.path = path
        self.clock = clock
        self.scan = scan
        self.known = known
        self.resolve = resolve
        self.what = what or (lambda tool_id: "")
        self.exists = exists
        self.items: list[Watch] = []
        self._seen: dict[int, dict[str, int]] = {}  # watch id -> the folder as last looked at (name -> size)
        self._base: dict[int, set[str]] = {}  # watch id -> the names that were there when it began
        self._told: dict[int, set[str]] = {}  # watch id -> names already announced
        self._events: list[str] = []  # her sentences waiting for the assistant (pop_seen)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    # ---------------------------------------------------------------- the file

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            names = set(Watch.__dataclass_fields__)
            self.items = [Watch(**{k: v for k, v in item.items() if k in names}) for item in raw.get("watches", [])][:MAX_WATCHES]
        except (OSError, ValueError, TypeError) as error:
            log.warning("watches.json could not be read (%s): starting with none", error)
            self.items = []
        for watch in self.items:
            if not watch.repeats:
                self._baseline(watch)

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            data = {"version": 1, "watches": [asdict(w) for w in self.items]}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("watches.json could not be saved")

    # ---------------------------------------------------------------- adding, listing, stopping

    def folder_of(self, words: str) -> tuple[str, str, str] | None:
        """(path, Russian label, English label) for the folder the user named."""
        words = " ".join((words or "").lower().replace("ё", "е").split())
        words = re.sub(r"^(?:в\s+|во\s+|папк\w*\s+|the\s+|my\s+|folder\s+)+", "", words)
        words = re.sub(r"\s+(?:папк\w*|folder)$", "", words)
        for key, pattern, ru, en in KNOWN:
            if re.fullmatch(pattern, words):
                path = self.known(key)
                return (path, ru, en) if path else None
        if self.resolve is not None:
            found = self.resolve(words)
            if found:
                path, label = found
                return path, label, label
        return None

    def add(self, params: dict) -> tuple[bool, str]:
        """One watch or repeat from the command's parameters; (done, her sentence)."""
        kind = str(params.get("kind", ""))
        now = self.clock()
        with self._lock:
            if len(self.items) >= MAX_WATCHES:
                return False, T("Больше десяти слежек и повторов я не держу. Скажи «перестань следить», чтобы освободить место.",
                                "I keep at most ten watches and repeats. Say “stop watching” to make room.")
            if kind in ("repeat", "remind"):
                every = int(params.get("every") or 0)
                if every < SHORTEST_REPEAT_S:
                    return False, T("Чаще раза в минуту не повторяю.", "I don't repeat anything more than once a minute.")
                every = min(every, LONGEST_REPEAT_S)
                watch = Watch(self._next_id(), kind, every_s=every, tool=str(params.get("tool", "")),
                              params=dict(params.get("params") or {}), what=str(params.get("what", "")).strip(),
                              next_at=now + every, created=now)
                if kind == "remind" and not watch.what:
                    return False, T("О чём напоминать?", "What should I remind you about?")
                if any(w.kind == kind and w.every_s == watch.every_s and w.tool == watch.tool and w.params == watch.params
                       and w.what == watch.what for w in self.items):
                    return False, T("Это я уже повторяю.", "I'm already repeating that.")
                self.items.append(watch)
                self._save()
                if kind == "remind":
                    return True, T(f"Хорошо, {every_words(every)} буду напоминать: {watch.what}.",
                                   f"Okay, {every_words(every)} I'll remind you: {watch.what}.")
                name = self.what(watch.tool) or watch.tool
                return True, T(f"Хорошо, {every_words(every)} буду делать это: {name}.",
                               f"Okay, {every_words(every)} I'll do this: {name}.")
            if kind not in ("folder", "new_file", "download"):
                return False, T("Не поняла, за чем следить.", "I didn't get what to watch.")
            words = str(params.get("where", "") or ("загрузки" if kind == "download" else ""))
            found = self.folder_of(words)
            if found is None:
                return False, T(f"Не знаю папку «{words}».", f"I don't know the folder “{words}”.")
            path, ru, en = found
            if not self.exists(path):
                return False, T(f"Папки «{ru}» нет на этом компьютере.", f"There's no “{en}” folder on this computer.")
            if any(w.kind == kind and os.path.normcase(w.folder) == os.path.normcase(path) for w in self.items):
                return False, T("За этим я уже слежу.", "I'm already watching that.")
            watch = Watch(self._next_id(), kind, folder=path, label_ru=ru, label_en=en, created=now)
            if not self._baseline(watch):
                return False, T(f"Не могу заглянуть в папку «{ru}».", f"I can't look into the “{en}” folder.")
            self.items.append(watch)
            self._save()
        if kind == "download":
            return True, T("Хорошо, скажу, когда закончится загрузка.", "Okay, I'll tell you when the download finishes.")
        if kind == "new_file":
            return True, T(f"Хорошо, скажу, когда в папке «{ru}» появится новый файл.",
                           f"Okay, I'll tell you when a new file appears in “{en}”.")
        return True, T(f"Хорошо, слежу за папкой «{ru}»: скажу о каждом новом файле.",
                       f"Okay, I'm watching “{en}”: I'll tell you about every new file.")

    def _next_id(self) -> int:
        return max((w.id for w in self.items), default=0) + 1

    def _baseline(self, watch: Watch) -> bool:
        try:
            now = self.scan(watch.folder)
        except OSError as error:
            log.warning("cannot look into %s: %s", watch.folder, error)
            return False
        self._base[watch.id] = set(now)
        self._seen[watch.id] = dict(now)
        self._told[watch.id] = set()
        return True

    def _part(self, watch: Watch) -> str:
        if watch.kind == "folder":
            return T(f"слежу за папкой «{watch.label_ru}»", f"watching the “{watch.label_en}” folder")
        if watch.kind == "new_file":
            return T(f"жду новый файл в папке «{watch.label_ru}»", f"waiting for a new file in “{watch.label_en}”")
        if watch.kind == "download":
            return T("жду, когда закончится загрузка", "waiting for a download to finish")
        if watch.kind == "remind":
            return T(f"{every_words(watch.every_s)} напоминаю: {watch.what}", f"reminding you {every_words(watch.every_s)}: {watch.what}")
        name = self.what(watch.tool) or watch.tool
        return T(f"{every_words(watch.every_s)} делаю это: {name}", f"doing this {every_words(watch.every_s)}: {name}")

    def describe(self) -> str:
        """"что ты отслеживаешь": one sentence."""
        with self._lock:
            items = list(self.items)
        if not items:
            return T("Сейчас я ни за чем не слежу и ничего не повторяю.", "I'm not watching or repeating anything right now.")
        parts = [self._part(w) for w in items[:3]]
        more = len(items) - 3
        if more > 0:
            parts.append(T(f"ещё {more} {plural(more, 'дело', 'дела', 'дел')}", f"{more} more"))
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + T(" и ", " and ") + parts[-1]
        tail = T(" Остановить: «перестань следить».", " To stop: “stop watching”.")
        return T(f"Сейчас я {joined}.", f"Right now I'm {joined}.") + tail

    def stop(self, about: str = "") -> tuple[bool, str]:
        """"перестань следить [за X]": all of them, or those whose folder, action or words match."""
        about = " ".join((about or "").lower().replace("ё", "е").split())
        about = re.sub(r"^(?:за\s+|папк\w*\s+|the\s+|my\s+|folder\s+)+", "", about)
        with self._lock:
            if not self.items:
                return False, T("Я и так ни за чем не слежу.", "I'm not watching anything.")
            if not about or re.fullmatch(r"вс[её]м?|все|всем|всего|everything|all|it all", about):
                gone, self.items = self.items, []
            else:
                folder = self.folder_of(about)
                hits = [w for w in self.items if self._matches(w, about, folder)]
                if not hits:
                    return False, T(f"За «{about}» я не слежу.", f"I'm not watching “{about}”.")
                gone = hits
                self.items = [w for w in self.items if w not in hits]
            for watch in gone:
                for book in (self._seen, self._base, self._told):
                    book.pop(watch.id, None)
            self._save()
        if len(gone) == 1:
            return True, self._stopped(gone[0])
        return True, T("Готово, все слежки и повторы остановлены.", "Done, every watch and repeat is stopped.")

    def _stopped(self, watch: Watch) -> str:
        if watch.kind == "remind":
            return T(f"Готово, больше не напоминаю: {watch.what}.", f"Done, I've stopped reminding you: {watch.what}.")
        if watch.kind == "repeat":
            name = self.what(watch.tool) or watch.tool
            return T(f"Готово, больше не повторяю: {name}.", f"Done, I've stopped repeating: {name}.")
        return T(f"Готово, больше не {self._part(watch)}.", f"Done, I'm no longer {self._part(watch)}.")

    def _matches(self, watch: Watch, about: str, folder) -> bool:
        if folder is not None and watch.folder and os.path.normcase(watch.folder) == os.path.normcase(folder[0]):
            return True
        if watch.kind == "download" and re.search(r"загрузк|скачив|download", about):
            return True
        words = " ".join((watch.label_ru, watch.label_en, watch.what, self.what(watch.tool) if watch.tool else "")).lower()
        return about in words.replace("ё", "е")

    def remove(self, watch_id: int) -> None:
        with self._lock:
            self.items = [w for w in self.items if w.id != watch_id]
            for book in (self._seen, self._base, self._told):
                book.pop(watch_id, None)
            self._save()

    # ---------------------------------------------------------------- looking

    def look(self) -> None:
        """One look into every watched folder (the thread does this every LOOK_EVERY_S; tests call it)."""
        now = self.clock()
        with self._lock:
            folders = [w for w in self.items if not w.repeats]
        finished: list[int] = []
        for watch in folders:
            if watch.kind != "folder" and now - watch.created > ONE_SHOT_LIFE_S:
                log.info("watch %s waited %d h for nothing: dropped", watch.id, ONE_SHOT_LIFE_S // 3600)
                finished.append(watch.id)
                continue
            try:
                current = self.scan(watch.folder)
            except OSError:
                continue  # a folder on a drive that is gone for a moment: looked at again next time
            with self._lock:
                before = self._seen.get(watch.id, {})
                base = self._base.setdefault(watch.id, set())
                told = self._told.setdefault(watch.id, set())
                ready = [name for name, size in current.items()
                         if name not in base and name not in told and not _partial(name) and before.get(name) == size]
                self._seen[watch.id] = dict(current)
                if not ready:
                    continue
                ready.sort()
                told.update(ready)
                self._events.append(self._words(watch, ready))
                if watch.kind != "folder":
                    finished.append(watch.id)
        for watch_id in finished:
            self.remove(watch_id)

    def _words(self, watch: Watch, names: list[str]) -> str:
        first = names[0]
        if watch.kind == "download":
            return T(f"Загрузка закончилась: «{first}».", f"The download is done: “{first}”.")
        if len(names) == 1:
            return T(f"Новый файл в папке «{watch.label_ru}»: «{first}».", f"A new file in “{watch.label_en}”: “{first}”.")
        n = len(names)
        return T(f"В папке «{watch.label_ru}» {n} {plural(n, 'новый файл', 'новых файла', 'новых файлов')}, первый — «{first}».",
                 f"{n} new files in “{watch.label_en}”, the first is “{first}”.")

    def pop_seen(self) -> list[str]:
        with self._lock:
            events, self._events = self._events, []
        return events

    def due(self, now: float | None = None) -> list[Watch]:
        """The repeats whose time has come; each is moved on by its interval from now (a missed one runs once)."""
        now = self.clock() if now is None else now
        with self._lock:
            ready = [w for w in self.items if w.repeats and now >= w.next_at]
            for watch in ready:
                watch.next_at = now + watch.every_s
            if ready:
                self._save()
        return ready

    def later(self, watch: Watch, seconds: float) -> None:
        """She was busy: the repeat waits a little and comes again."""
        with self._lock:
            watch.next_at = self.clock() + seconds

    # ---------------------------------------------------------------- the thread

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="watches", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(LOOK_EVERY_S):
            try:
                if any(not w.repeats for w in self.items):
                    self.look()
            except Exception:  # noqa: BLE001 - a watch failing must never stop the others or the app
                log.exception("a look into the watched folders failed")

    def close(self) -> None:
        self._stop.set()
