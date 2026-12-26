"""The welcome setup (DroneDesk V3): a new user says who they are and what they want, DroneDesk looks at the PC, and only
the models that fit are installed. Runs before the rest of the program on a new install, and from the tray ("Set up
again") later.

Pages: Hello -> You -> Use -> Your PC -> Your package -> Install -> Done. Uzi hosts it: a line of hers under every page
reacts to what was chosen (the text only; her voice is not installed yet). The language switch in the corner changes
every word at once. Nothing the user answers leaves this PC (profile in settings.json).

The logic lives in dronedesk/setup (planner, catalog, installer); this file only shows it.
"""

from __future__ import annotations

import logging
import threading
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import i18n, tiers
from ..i18n import T
from ..setup import catalog, installer, planner
from ..setup import pc as pc_look
from . import design, dialogs, widgets
from .design import ACCENT, BG, BUTTON_EDGE, DANGER, DIM, EDGE, EDGE_SOFT, OK, RAISED, SURFACE, TEXT, WARN

log = logging.getLogger("dronedesk.welcome")

STEPS = (("Привет", "Hello"), ("Вы", "You"), ("Зачем", "Use"), ("Компьютер", "Your PC"), ("Набор", "Package"),
         ("Установка", "Install"))
HELLO, YOU, USE, PC, PACKAGE, INSTALL, DONE = range(7)

EXTRA = f"""
QDialog#welcome {{ background: {BG}; }}
QWidget#rail {{ background: {SURFACE}; border-right: 1px solid {EDGE_SOFT}; }}
QLabel#brand {{ color: {TEXT}; font-size: 13pt; font-weight: 700; letter-spacing: 3px; }}
QLabel#step {{ color: {DIM}; font-size: 11pt; padding: 7px 10px; border-radius: 8px; }}
QLabel#step[now="true"] {{ color: {TEXT}; background: {RAISED}; font-weight: 600; }}
QLabel#step[past="true"] {{ color: {ACCENT}; }}
QLabel#hero {{ font-size: 34pt; font-weight: 700; letter-spacing: 6px; }}
QLabel#title {{ font-size: 22pt; font-weight: 600; }}
QLabel#lead {{ color: {DIM}; font-size: 12pt; }}
QLabel#ask {{ font-size: 13pt; font-weight: 600; padding-top: 8px; }}
QLabel#partTitle {{ font-size: 12pt; font-weight: 600; }}
QLabel#small {{ color: {DIM}; font-size: 10pt; }}
QLabel#tag {{ color: {DIM}; border: 1px solid {EDGE}; border-radius: 9px; padding: 1px 8px; font-size: 9pt; }}
QLabel#tag[tone="ok"] {{ color: {OK}; border-color: {OK}; }}
QLabel#tag[tone="warn"] {{ color: {WARN}; border-color: {WARN}; }}
QLabel#tag[tone="accent"] {{ color: {ACCENT}; border-color: {ACCENT}; }}
QLabel#groupHead {{ color: {ACCENT}; font-size: 10pt; font-weight: 700; letter-spacing: 2px; padding-top: 10px; }}
QLabel#hostName {{ color: {ACCENT}; font-weight: 700; letter-spacing: 2px; font-size: 10pt; }}
QLabel#hostLine {{ font-size: 12pt; }}
QFrame#host {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 12px; }}
QFrame#row {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 10px; }}
QFrame#row[on="true"] {{ border-color: {ACCENT}; }}
QFrame#row[dim="true"] {{ background: {BG}; }}
QPushButton#choice {{ text-align: left; padding: 12px 14px; border-radius: 10px; background: {SURFACE}; border: 1px solid {EDGE_SOFT};
    font-size: 11pt; }}
QPushButton#choice:hover {{ border-color: {BUTTON_EDGE}; }}
QPushButton#choice:checked {{ border: 1px solid {ACCENT}; background: {RAISED}; }}
QPushButton#tier {{ text-align: left; padding: 14px; border-radius: 12px; background: {SURFACE}; border: 1px solid {EDGE_SOFT}; }}
QPushButton#tier:checked {{ border: 2px solid {ACCENT}; background: {RAISED}; }}
QLineEdit#name {{ font-size: 15pt; padding: 10px 12px; border-radius: 10px; }}
QPushButton#big {{ padding: 10px 26px; font-size: 12pt; }}
QCheckBox::indicator:checked:disabled {{ background: {EDGE}; border-color: {EDGE}; image: url({dialogs._ASSETS}/check.png); }}
QDialog#welcome[compact="true"] QLabel#title {{ font-size: 16pt; }}
QDialog#welcome[compact="true"] QLabel#lead {{ font-size: 10pt; }}
QDialog#welcome[compact="true"] QLabel#hero {{ font-size: 24pt; }}
QDialog#welcome[compact="true"] QLabel#hostLine {{ font-size: 10.5pt; }}
QProgressBar {{ background: {EDGE_SOFT}; border: none; border-radius: 3px; height: 6px; max-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QProgressBar[tone="failed"]::chunk {{ background: {DANGER}; }}
QProgressBar[tone="done"]::chunk {{ background: {OK}; }}
"""


def _mb(mb: float) -> str:
    return T(f"{mb / 1024:.1f} ГБ", f"{mb / 1024:.1f} GB") if mb >= 1000 else T(f"{mb:.0f} МБ", f"{mb:.0f} MB")


def _ru_count(n: int, one: str, few: str, many: str) -> str:
    tail = n % 100
    word = many if 11 <= tail <= 14 else one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many
    return f"{n} {word}"


def _label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _tag(text: str, tone: str = "") -> QLabel:
    tag = QLabel(text)
    tag.setObjectName("tag")
    if tone:
        tag.setProperty("tone", tone)
    return tag


def _restyle(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


# ------------------------------------------------------------------------------------------------ Uzi's lines

def host_line(key: str, **values) -> str:
    """What Uzi says under a page. Her manner; the user is never gendered (the voicelines' rule)."""
    lines = {
        "hello": ("Так. Новый человек. Давай всё настроим, пока мне не надоело.",
                  "Okay. New human. Let's set you up before I get bored."),
        "you": ("Пара вопросов. Ничего отсюда никуда не уходит, честно.", "A couple of questions. None of this leaves your PC. Promise."),
        "named": ("{name}. Ладно, запомню. Наверное.", "{name}. Fine, I'll remember that. Probably."),
        "fan": ("Фанат. Наконец-то кто-то со вкусом.", "A fan. Finally, someone with taste."),
        "some": ("Что-то видели? Сойдёт. Остальное — домашка.", "Seen some? Good enough. The rest is homework."),
        "new": ("Не смотрели? Мы роботы-убийцы. Дружелюбные. В основном.", "Never seen it? We're killer robots. The friendly kind. Mostly."),
        "friend": ("Друг посоветовал? Передайте привет. Или не надо.", "A friend? Tell them I said hi. Or don't."),
        "youtube": ("YouTube. Ну конечно.", "YouTube. Of course."),
        "tiktok": ("TikTok. Короткое внимание, да? Понимаю.", "TikTok. Short attention span, huh? Same."),
        "github": ("GitHub? Смотрите-ка, код читаем.", "GitHub? Look at you, reading code."),
        "site": ("Прямо с сайта. Деловой подход.", "Straight from the site. Efficient."),
        "other": ("Загадочное происхождение. Как у меня.", "Mysterious origins. Like mine."),
        "use": ("Выбирайте, чем реально будете пользоваться. Я не качаю ради веселья.",
                "Pick what you'll actually use. I'm not downloading stuff for fun."),
        "typing": ("Только писать? Ладно. Меньше крика.", "Typing only? Fine. Less yelling."),
        "scan": ("Смотрю на ваш компьютер. Не осуждаю. Почти.", "Scanning your machine. I'm not judging. Much."),
        "light": ("{ram} ГБ и без большой видеокарты. Берём «Лёгкий»: быстро и без лагов.",
                  "{ram} GB and no big graphics card. Light it is: fast, no lag."),
        "medium": ("Неплохая машина. «Средний»: живые голоса потянет.", "Decent machine. Medium: it can carry the expressive voices."),
        "high": ("Ого, серьёзная видеокарта. «Высокий», без вопросов.", "Whoa, a real graphics card. High, no question."),
        "bold": ("Смело. Если будет лагать — это на вашей совести.", "Bold. If it lags, that's on you."),
        "ok": ("Влезает. Отлично.", "It fits. Nice."),
        "tight": ("Впритык. Закройте пару вкладок браузера. Или десять.", "Tight fit. Close a browser tab or ten."),
        "over": ("Не влезет. Снимите что-нибудь.", "That won't fit. Untick something."),
        "install": ("Качаю. А вы пока проверьте микрофон — скажите что-нибудь.",
                    "Downloading. Meanwhile, test your mic: say something."),
        "failed": ("Что-то сломалось. Не я. Жмите «Повторить».", "Something broke. Not me. Hit Retry."),
        "nothing": ("Всё уже на месте. Скучно, но приятно.", "Everything's already here. Boring, but nice."),
        "done": ("Готово. Теперь выбирайте, с кем застряли.", "Done. Now pick who you're stuck with."),
        "partly": ("Не всё встало, но жить можно. Выбирайте дрона.", "Not everything made it, but I'll live. Pick your drone."),
    }
    ru, en = lines[key]
    return (en if i18n.en() else ru).format(**values)


class _Bus(QObject):
    event = Signal(object)
    finished = Signal(object)
    scanned = Signal(object, object)
    removed = Signal(str, float, str)


class Meter(QWidget):
    """A bar of what the plan needs against what the PC has: filled to `used`, a tick at the comfortable limit."""

    def __init__(self) -> None:
        super().__init__()
        self.used, self.limit, self.tone = 0.0, 0.8, "ok"
        self.setFixedHeight(12)

    def set(self, used: float, limit: float, tone: str) -> None:
        self.used, self.limit, self.tone = max(0.0, min(1.0, used)), limit, tone
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 2, 0, -2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(design.tinted(EDGE_SOFT)))
        p.drawRoundedRect(r, 4, 4)
        colour = QColor({"ok": OK, "tight": WARN, "over": DANGER}.get(self.tone, dialogs.accent()))
        fill = QRectF(r.x(), r.y(), r.width() * self.used, r.height())
        gradient = QLinearGradient(fill.topLeft(), fill.topRight())
        gradient.setColorAt(0, colour.darker(140))
        gradient.setColorAt(1, colour)
        p.setBrush(gradient)
        p.drawRoundedRect(fill, 4, 4)
        p.setPen(QPen(QColor(design.tinted(TEXT)), 1.5))
        x = r.x() + r.width() * self.limit
        p.drawLine(int(x), 0, int(x), self.height())


class Glow(QWidget):
    """The window's backdrop: a slow light in the accent colour drifting behind the pages. Still when motion is off."""

    def __init__(self, parent: QWidget, still: bool) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.phase = 0.0
        if not still:
            self._timer = QTimer(self, interval=50, timeout=self._tick)
            self._timer.start()

    def _tick(self) -> None:
        self.phase = (self.phase + 0.004) % 1.0
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx = w * (0.62 + 0.18 * math.sin(self.phase * 2 * math.pi))
        cy = h * (0.28 + 0.1 * math.cos(self.phase * 2 * math.pi))
        from PySide6.QtGui import QRadialGradient

        g = QRadialGradient(cx, cy, max(w, h) * 0.55)
        colour = QColor(dialogs.accent())
        colour.setAlpha(46)
        g.setColorAt(0, colour)
        colour.setAlpha(0)
        g.setColorAt(1, colour)
        p.fillRect(self.rect(), g)


# --------------------------------------------------------------------------------------------------- the window

class Welcome(QDialog):
    """`settings` is changed in place and saved when the user finishes. `again`: opened from the tray (answers filled in,
    the program restarts afterwards to load what changed)."""

    def __init__(self, settings, again: bool = False, look=pc_look.look, make_installer=installer.Installer,
                 installed=catalog.installed, knowledge_path: Path | None = None, remove=installer.remove,
                 confirm=None) -> None:
        super().__init__()
        self.settings, self.again = settings, again
        self._look, self._make_installer, self._installed_of = look, make_installer, installed
        self.knowledge_path = knowledge_path
        self._remove, self._confirm = remove, confirm or self._ask
        profile = settings.profile
        self.answers = planner.Answers(language=settings.ui.language if again else ("ru" if _russian_windows() else "en"),
                                       name=profile.name, fandom=profile.fandom or "some", source=profile.source,
                                       uses=set(profile.uses) or {"commands", "chat"})
        if self.answers.language == "ru":
            self.answers.languages = {"ru"}
        i18n.set_language(self.answers.language, settings.ui.clock_format)
        self.pc: pc_look.Pc | None = None
        self.installed: set[str] = set()
        self.chosen: list[str] = []
        self.agreed: set[str] = set()
        self.results: dict[str, str] = {}
        self.finished_ok = False
        self._page = HELLO
        self._cancel = threading.Event()
        self._running = False
        self._mic = None
        self._mic_level = 0.0
        self.bus = _Bus()
        self.bus.event.connect(self._on_event)
        self.bus.finished.connect(self._on_finished)
        self.bus.scanned.connect(self._on_scanned)
        self.bus.removed.connect(self._on_removed)

        self.setObjectName("welcome")
        self.setWindowTitle("DroneDesk")
        self.setMinimumSize(760, 500)  # a 1366x768 laptop at 125 % has about 1090x580 to give
        self.setStyleSheet(dialogs.style() + design.tint_sheet(EXTRA))
        self._glow = Glow(self, still=settings.ui.animation in ("reduced", "off"))
        self._build()
        self._scan()

    # ----------------------------------------------------------------- frame

    def _build(self) -> None:
        old = self.layout()
        if old is not None:
            QWidget().setLayout(old)  # the old widgets go with a throwaway parent
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        rail = QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(210)
        side = QVBoxLayout(rail)
        side.setContentsMargins(18, 24, 18, 18)
        side.setSpacing(4)
        side.addWidget(_label("DRONEDESK", "brand"))
        side.addWidget(_label("V3 · " + T("первый запуск", "first start"), "small"))
        side.addSpacing(22)
        self._step_labels = []
        for number, words in enumerate(STEPS, 1):
            step = _label(f"{number:02d}   {T(*words)}", "step", wrap=False)
            self._step_labels.append(step)
            side.addWidget(step)
        side.addStretch(1)
        side.addWidget(_label(T("Всё остаётся на этом компьютере.", "Everything stays on this PC."), "small"))
        root.addWidget(rail)

        body = QVBoxLayout()
        body.setContentsMargins(36, 18, 36, 22)
        body.setSpacing(14)
        top = QHBoxLayout()
        top.addStretch(1)
        self.lang = widgets.Segmented(columns=2, joined=True)
        self.lang.addItem("RU", "ru")
        self.lang.addItem("EN", "en")
        self.lang.setCurrentIndex(0 if self.answers.language == "ru" else 1)
        self.lang.setFixedWidth(120)
        self.lang.setAccessibleName("Language")
        self.lang.currentIndexChanged.connect(self._switch_language)
        top.addWidget(self.lang)
        body.addLayout(top)

        self.stack = QStackedWidget()
        for make in (self._hello, self._you, self._use, self._pc_page, self._package, self._install, self._done):
            page = make()
            # pages with their own scrolling list stay as they are; the others scroll as a whole on a small screen
            self.stack.addWidget(page if make in (self._package, self._install) else self._scroll(page))
        body.addWidget(self.stack, 1)

        host = QFrame()
        host.setObjectName("host")
        self._host = host
        line = QHBoxLayout(host)
        line.setContentsMargins(*((14, 6, 14, 6) if self.property("compact") else (16, 12, 16, 12)))
        line.setSpacing(14)
        picture = self._uzi_picture()
        if picture is not None:
            line.addWidget(picture)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(_label("UZI", "hostName"))
        self.host_text = _label("", "hostLine")
        words.addWidget(self.host_text)
        line.addLayout(words, 1)
        body.addWidget(host)

        buttons = QHBoxLayout()
        self.back = QPushButton(T("Назад", "Back"))
        self.back.setProperty("flat", True)
        self.back.clicked.connect(lambda: self._go(self._page - 1))
        self.skip = QPushButton(T("Пропустить настройку", "Skip setup"))
        self.skip.setProperty("link", True)
        self.skip.clicked.connect(self._skip)
        self.next = QPushButton()
        self.next.setObjectName("big")
        self.next.setProperty("primary", True)
        self.next.setDefault(True)
        self.next.clicked.connect(self._forward)
        buttons.addWidget(self.back)
        buttons.addWidget(self.skip)
        buttons.addStretch(1)
        buttons.addWidget(self.next)
        body.addLayout(buttons)
        root.addLayout(body, 1)
        self._glow.lower()
        self._go(self._page, quiet=True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._glow.setGeometry(self.rect())
        compact = self.height() < 640  # a small laptop screen: smaller headings, tighter host box
        if self.property("compact") != compact:
            self.setProperty("compact", compact)
            self.setStyleSheet(self.styleSheet())
            if hasattr(self, "_host"):
                self._host.layout().setContentsMargins(*((14, 6, 14, 6) if compact else (16, 12, 16, 12)))
        super().resizeEvent(event)

    def _uzi_picture(self) -> QLabel | None:
        """Her real picture when the artwork is installed (never a drawn stand-in: no made-up avatars)."""
        try:
            from ..avatar.rig import Rig
            from ..config import data_dir
            from . import live

            folder = data_dir() / "avatar" / "mini_uzi"  # the model she wears (the first big one is gone)
            if not folder.is_dir():
                return None
            image = live.figure(Rig.load(folder), bust=True)
            if image is None:
                return None
            from PySide6.QtGui import QPixmap

            label = QLabel()
            label.setPixmap(QPixmap.fromImage(image).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            label.setFixedSize(64, 64)
            return label
        except Exception:  # noqa: BLE001 - a picture is a nicety
            log.debug("no picture of Uzi for the welcome", exc_info=True)
            return None

    def _switch_language(self, _index: int) -> None:
        self.answers.language = self.lang.currentData()
        i18n.set_language(self.answers.language, self.settings.ui.clock_format)
        self._build()

    # ------------------------------------------------------------------ flow

    def _go(self, page: int, quiet: bool = False) -> None:
        page = max(HELLO, min(DONE, page))
        if page == PACKAGE:
            self._refresh_package(plan_again=self._page != PACKAGE)
        self._page = page
        self.stack.setCurrentIndex(page)
        for number, step in enumerate(self._step_labels):
            step.setProperty("now", number == page)
            step.setProperty("past", number < page)
            mark = " ✓" if number < page else f"{number + 1:02d}"  # a finished step shows its tick, not its number
            step.setText(f"{mark}   {T(*STEPS[number])}")
            _restyle(step)
        self.back.setVisible(HELLO < page < INSTALL)
        self.skip.setVisible(page == HELLO and not self.again)
        self.next.setText({HELLO: T("Начать", "Let's go"), PACKAGE: T("Установить", "Install"),
                           INSTALL: T("Дальше", "Continue"), DONE: T("Познакомиться с дронами", "Meet the drones") if not self.again
                           else T("Перезапустить DroneDesk", "Restart DroneDesk")}.get(page, T("Дальше", "Next")))
        self.next.setEnabled(page != INSTALL or not self._running)
        self.lang.setEnabled(page < INSTALL)  # the install page's rows are not rebuilt while it works
        if page == PC:
            self._say_pc()
        else:
            self._say({HELLO: "hello", YOU: "you", USE: "use", PACKAGE: self._fit_line(), INSTALL: "install", DONE: self._done_line()}[page])
        if page == INSTALL and not quiet:
            self._start_install()
        self._mic_on(page == INSTALL)

    def _done_line(self) -> str:
        return "partly" if any(r in ("failed", "cancelled", "skipped") for r in self.results.values()) else "done"

    def _forward(self) -> None:
        if self._page == YOU:
            self.answers.name = self.name_edit.text().strip()
        if self._page == DONE:
            self.finished_ok = True
            self.accept()
            return
        if self._page == PACKAGE and not self._agreed_all():
            return
        self._go(self._page + 1)

    def _skip(self) -> None:
        """For people who set everything up by hand: DroneDesk starts with what is there, and never asks again."""
        self.settings.profile.welcome_done = True
        self.settings.save()
        self.reject()

    def _say(self, key: str, **values) -> None:
        text = host_line(key, **values)
        if getattr(self, "_typing", None):
            self._typing.stop()
        if self.settings.ui.animation in ("reduced", "off"):
            self.host_text.setText(text)
            return
        shown = [0]

        def step() -> None:
            shown[0] = min(len(text), shown[0] + 2)
            self.host_text.setText(text[:shown[0]])
            if shown[0] >= len(text):
                self._typing.stop()

        self._typing = QTimer(self, interval=18, timeout=step)
        self._typing.start()

    # ----------------------------------------------------------------- pages

    def _page_frame(self, title: str, lead: str = "") -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(_label(title, "title"))
        if lead:
            column.addWidget(_label(lead, "lead"))
        column.addSpacing(6)
        return page, column

    def _scroll(self, inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(inner)
        return area

    def _hello(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.addStretch(2)
        column.addWidget(_label("DRONEDESK", "hero"))
        column.addWidget(_label(T("Пять дронов на вашем рабочем столе. Слушают, отвечают, открывают, напоминают — и всё "
                                  "это на вашем компьютере, без облака.",
                                  "Five drones on your desktop. They listen, answer, open things and remind you, all on "
                                  "your own PC, no cloud."), "lead"))
        column.addSpacing(16)
        facts = QHBoxLayout()
        facts.setSpacing(10)
        for big, small in ((T("2 минуты", "2 minutes"), T("на настройку", "to set up")),
                           (T("Только нужное", "Only what you need"), T("ничего лишнего не скачается", "nothing extra is downloaded")),
                           (T("Локально", "Local"), T("ни слова в интернет", "not a word goes online"))):
            card = QFrame()
            card.setObjectName("row")
            inside = QVBoxLayout(card)
            inside.setContentsMargins(14, 12, 14, 12)
            inside.addWidget(_label(big, "ask"))
            inside.addWidget(_label(small, "small"))
            facts.addWidget(card)
        column.addLayout(facts)
        column.addStretch(3)
        return page

    def _you(self) -> QWidget:
        page, column = self._page_frame(T("Расскажите о себе", "Tell us about you"),
                                        T("Чтобы дроны вели себя с вами правильно. Ответы хранятся только на этом компьютере.",
                                          "So the drones treat you right. Your answers stay on this PC only."))
        column.addWidget(_label(T("Как вас называть?", "What should the drones call you?"), "ask"))
        self.name_edit = QLineEdit(self.answers.name)
        self.name_edit.setObjectName("name")
        self.name_edit.setMaxLength(40)
        self.name_edit.setPlaceholderText(T("Имя или ник (можно пусто)", "A name or a nickname (can be empty)"))
        self.name_edit.editingFinished.connect(self._named)
        column.addWidget(self.name_edit)

        column.addWidget(_label(T("Вы знаете «Murder Drones»?", "Do you know Murder Drones?"), "ask"))
        fandom = [("fan", T("Да, я фанат", "Yes, I'm a fan"), T("Все пасхалки включены", "Every easter egg on")),
                  ("some", T("Видел(а) немного", "Seen a bit"), T("Пасхалки включены", "Easter eggs on")),
                  ("new", T("Нет, впервые слышу", "No, new to me"), T("Меньше отсылок, всё понятно и так", "Fewer references; everything still makes sense"))]
        column.addLayout(self._choices(fandom, lambda: self.answers.fandom, self._set_fandom, columns=3))

        column.addWidget(_label(T("Откуда вы узнали о DroneDesk?", "Where did you hear about DroneDesk?"), "ask"))
        sources = [("friend", T("Друг", "A friend"), ""), ("youtube", "YouTube", ""), ("tiktok", "TikTok", ""),
                   ("github", "GitHub", ""), ("site", "dronedesk.one", ""), ("other", T("Другое", "Elsewhere"), "")]
        column.addLayout(self._choices(sources, lambda: self.answers.source, self._set_source, columns=6, compact=True))
        column.addWidget(_label(T("Это просто для разговора: DroneDesk никуда это не отправляет.",
                                  "Just for the chat: DroneDesk never sends this anywhere."), "small"))
        column.addStretch(1)
        return page

    def _use(self) -> QWidget:
        page, column = self._page_frame(T("Для чего она вам?", "What will you use her for?"),
                                        T("Отметьте всё, что подходит. От этого зависит, что скачается.",
                                          "Tick all that fit. This decides what gets downloaded."))
        uses = [("commands", T("Голосовые команды", "Voice commands"), T("Открыть, найти, громкость, таймер", "Open, search, volume, timers")),
                ("chat", T("Разговор", "Conversation"), T("Своими словами · модель ИИ", "Her own words · AI model")),
                ("music", T("Музыка и видео", "Music and video"), T("Плеер, тексты песен", "The player, lyrics")),
                ("productivity", T("Напоминания и заметки", "Reminders and notes"), T("Дела, файлы, документы", "Tasks, files, documents")),
                ("agent", T("Сложные задачи", "Bigger tasks"), T("Агент делает шаги сам · ИИ", "Steps done for you · AI model")),
                ("company", T("Просто компания", "Just company"), T("Дрон на столе, реплики, пасхалки", "A drone on the desk, remarks, eggs"))]
        grid = QGridLayout()
        grid.setSpacing(10)
        self._use_buttons = {}
        for index, (key, title, sub) in enumerate(uses):
            button = self._choice_button(title, sub)
            button.setChecked(key in self.answers.uses)
            button.toggled.connect(lambda on, key=key: self._toggle_use(key, on))
            self._use_buttons[key] = button
            grid.addWidget(button, index // 3, index % 3)
        column.addLayout(grid)

        column.addWidget(_label(T("Как вы будете с ней общаться?", "How will you talk to her?"), "ask"))
        talk = [("voice", T("Голосом и текстом", "By voice and typing"), T("Нужен микрофон", "Needs a microphone")),
                ("typing", T("Только текстом", "Typing only"), T("Модель слуха не нужна", "No hearing model needed"))]
        column.addLayout(self._choices(talk, lambda: "voice" if self.answers.voice_input else "typing", self._set_talk, columns=2))

        column.addWidget(_label(T("На каких языках?", "In which languages?"), "ask"))
        langs = QHBoxLayout()
        self._lang_boxes = {}
        for key, words in (("ru", T("Русский", "Russian")), ("en", T("Английский", "English"))):
            box = QCheckBox(words)
            box.setChecked(key in self.answers.spoken)
            box.setEnabled(key != self.answers.language)  # the interface language is always in
            box.toggled.connect(lambda on, key=key: self._toggle_language(key, on))
            self._lang_boxes[key] = box
            langs.addWidget(box)
        langs.addStretch(1)
        column.addLayout(langs)
        column.addStretch(1)
        return page

    def _pc_page(self) -> QWidget:
        page, column = self._page_frame(T("Ваш компьютер", "Your PC"),
                                        T("DroneDesk подбирает модели под то, что компьютер реально потянет.",
                                          "DroneDesk picks models for what this PC can really carry."))
        self.spec = QFrame()
        self.spec.setObjectName("row")
        self.spec_grid = QGridLayout(self.spec)
        self.spec_grid.setContentsMargins(18, 14, 18, 14)
        self.spec_grid.setHorizontalSpacing(24)
        self.spec_grid.setVerticalSpacing(6)
        column.addWidget(self.spec)
        column.addWidget(_label(T("Уровень производительности", "Performance level"), "ask"))
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self._tier_buttons = {}
        for name in tiers.NAMES:
            button = QPushButton()
            button.setObjectName("tier")
            button.setCheckable(True)
            button.setMinimumHeight(150)
            button.clicked.connect(lambda _on, name=name: self._set_tier(name))
            inside = QVBoxLayout(button)
            inside.setContentsMargins(16, 14, 16, 14)
            inside.setSpacing(6)
            head = QHBoxLayout()
            head.addWidget(_label(T(*tiers.label(name)), "ask", wrap=False))
            head.addStretch(1)
            badge = _tag(T("Рекомендуем", "Recommended"), "accent")
            badge.setVisible(False)
            head.addWidget(badge)
            inside.addLayout(head)
            text = _label("", "small")
            text.setAttribute(Qt.WA_TransparentForMouseEvents)
            badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            inside.addWidget(text)
            inside.addStretch(1)
            memory = _label("", "small")
            memory.setAttribute(Qt.WA_TransparentForMouseEvents)
            inside.addWidget(memory)
            self._tier_buttons[name] = (button, badge, text, memory)
            cards.addWidget(button)
        column.addLayout(cards)
        column.addStretch(1)
        self._fill_pc()
        return page

    def _package(self) -> QWidget:
        page, column = self._page_frame(T("Ваш набор", "Your package"),
                                        T("Только то, что подходит вам и этому компьютеру. Можно поменять: снимите или добавьте галочку.",
                                          "Only what suits you and this PC. Change anything: tick or untick."))
        inner = QWidget()
        self.package_rows = QVBoxLayout(inner)
        self.package_rows.setContentsMargins(0, 0, 8, 0)
        self.package_rows.setSpacing(8)
        column.addWidget(self._scroll(inner), 1)
        meters = QGridLayout()
        meters.setHorizontalSpacing(14)
        meters.setVerticalSpacing(4)
        self.ram_meter, self.disk_meter = Meter(), Meter()
        self.ram_text, self.disk_text = _label("", "small", wrap=False), _label("", "small", wrap=False)
        meters.addWidget(_label(T("Память", "Memory"), "small", wrap=False), 0, 0)
        meters.addWidget(self.ram_meter, 0, 1)
        meters.addWidget(self.ram_text, 0, 2)
        meters.addWidget(_label(T("Диск", "Disk"), "small", wrap=False), 1, 0)
        meters.addWidget(self.disk_meter, 1, 1)
        meters.addWidget(self.disk_text, 1, 2)
        meters.setColumnStretch(1, 1)
        column.addLayout(meters)
        return page

    def _install(self) -> QWidget:
        page, column = self._page_frame(T("Установка", "Installing"),
                                        T("Можно не ждать у экрана. Прерванная загрузка продолжится с того же места.",
                                          "No need to watch. A broken download continues where it stopped."))
        inner = QWidget()
        self.install_rows = QVBoxLayout(inner)
        self.install_rows.setContentsMargins(0, 0, 8, 0)
        self.install_rows.setSpacing(8)
        column.addWidget(self._scroll(inner), 1)
        self.overall = QProgressBar()
        self.overall.setTextVisible(False)
        self.overall_text = _label("", "small", wrap=False)
        column.addWidget(self.overall_text)
        column.addWidget(self.overall)
        mic = QFrame()
        mic.setObjectName("row")
        line = QHBoxLayout(mic)
        line.setContentsMargins(16, 10, 16, 10)
        line.addWidget(_label(T("Микрофон", "Microphone"), "ask", wrap=False))
        from .live import LevelMeter

        self.mic_meter = LevelMeter(bars=28)
        line.addWidget(self.mic_meter, 1)
        self.mic_text = _label(T("скажите что-нибудь", "say something"), "small", wrap=False)
        line.addWidget(self.mic_text)
        column.addWidget(mic)
        actions = QHBoxLayout()
        self.retry = QPushButton(T("Повторить", "Retry"))
        self.retry.clicked.connect(self._retry)
        self.cancel_button = QPushButton(T("Остановить", "Stop"))
        self.cancel_button.setProperty("flat", True)
        self.cancel_button.clicked.connect(self._cancel.set)
        self.get_ollama = QPushButton(T("Скачать Ollama", "Get Ollama"))
        self.get_ollama.clicked.connect(lambda: webbrowser.open("https://ollama.com/download"))
        for button in (self.retry, self.get_ollama):
            button.setVisible(False)
        actions.addWidget(self.cancel_button)
        actions.addStretch(1)
        actions.addWidget(self.get_ollama)
        actions.addWidget(self.retry)
        column.addLayout(actions)
        self._install_widgets: dict[str, tuple] = {}
        return page

    def _done(self) -> QWidget:
        page, column = self._page_frame(T("Готово", "All set"))
        self.done_title = page.findChild(QLabel, "title")
        self.done_text = _label("", "lead")
        column.addWidget(self.done_text)
        self.done_list = QVBoxLayout()
        self.done_list.setSpacing(6)
        column.addLayout(self.done_list)
        column.addWidget(_label(T("Поменять набор можно в любой момент: меню в трее → «Дополнительно» → «Настроить заново…».",
                                  "Change the package any time: tray menu → Advanced → \"Set up again…\"."), "small"))
        column.addStretch(1)
        return page

    # -------------------------------------------------------- small controls

    def _choice_button(self, title: str, sub: str) -> QPushButton:
        button = QPushButton(f"{title}\n{sub}" if sub else title)
        button.setObjectName("choice")
        button.setCheckable(True)
        button.setMinimumHeight(64 if sub else 42)
        return button

    def _choices(self, options, current, pick, columns: int, compact: bool = False) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(8)
        buttons = []
        for index, (key, title, sub) in enumerate(options):
            button = self._choice_button(title, "" if compact else sub)
            button.setChecked(current() == key)
            buttons.append(button)

            def chosen(_on, key=key, button=button) -> None:
                for other in buttons:
                    other.setChecked(other is button)
                pick(key)

            button.clicked.connect(chosen)
            grid.addWidget(button, index // columns, index % columns)
        return grid

    def _named(self) -> None:
        self.answers.name = self.name_edit.text().strip()
        if self.answers.name:
            self._say("named", name=self.answers.name)

    def _set_fandom(self, key: str) -> None:
        self.answers.fandom = key
        self._say(key)

    def _set_source(self, key: str) -> None:
        self.answers.source = key
        self._say(key)

    def _toggle_use(self, key: str, on: bool) -> None:
        (self.answers.uses.add if on else self.answers.uses.discard)(key)

    def _set_talk(self, key: str) -> None:
        self.answers.voice_input = key == "voice"
        self._say("typing" if key == "typing" else "use")

    def _toggle_language(self, key: str, on: bool) -> None:
        (self.answers.languages.add if on else self.answers.languages.discard)(key)

    # ------------------------------------------------------------- your PC

    def _scan(self) -> None:
        def work() -> None:
            try:
                found = self._look()
            except Exception:  # noqa: BLE001
                log.exception("PC check failed")
                found = pc_look.Pc(ram_gb=round(tiers.ram_gb(), 1))
            have = set()
            for part in catalog.PARTS:
                try:
                    if self._installed_of(part):
                        have.add(part.id)
                except Exception:  # noqa: BLE001
                    log.debug("installed check failed for %s", part.id, exc_info=True)
            self.bus.scanned.emit(found, have)

        threading.Thread(target=work, name="dronedesk-welcome-scan", daemon=True).start()

    def _on_scanned(self, found, have) -> None:
        self.pc, self.installed = found, have
        self.answers.tier = found.tier if not self.again else tiers.resolve(self.settings, lambda: found.tier)
        self._fill_pc()
        if self._page == PC:
            self._say_pc()

    def _pc_line(self) -> str:
        if self.pc is None:
            return "scan"
        if tiers.NAMES.index(self.answers.tier) > tiers.NAMES.index(self.pc.tier):
            return "bold"
        return self.pc.tier

    def _say_pc(self) -> None:
        key = self._pc_line()
        self._say(key, ram=f"{self.pc.ram_gb:.0f}" if self.pc else "?")

    def _fill_pc(self) -> None:
        if not hasattr(self, "spec_grid"):
            return
        while self.spec_grid.count():
            self.spec_grid.takeAt(0).widget().deleteLater()
        pc = self.pc
        rows = ([(T("Процессор", "Processor"), T("смотрю…", "looking…"))] if pc is None else [
            (T("Процессор", "Processor"), f"{pc.cpu or '—'}" + (T(f" · {_ru_count(pc.cores, 'ядро', 'ядра', 'ядер')}, {_ru_count(pc.threads, 'поток', 'потока', 'потоков')}", f" · {pc.cores} cores, {pc.threads} threads") if pc.cores else "")),
            (T("Память", "Memory"), T(f"{pc.ram_gb:.0f} ГБ", f"{pc.ram_gb:.0f} GB")),
            (T("Графика", "Graphics"), ", ".join(pc.graphics) or "—"),
            (T("Видеокарта NVIDIA", "NVIDIA card"), f"{pc.nvidia.name}, {pc.nvidia.vram_mb / 1024:.0f} GB" if pc.nvidia else T("нет", "none")),
            (T("Свободно на диске", "Free disk"), T(f"{pc.disk_free_gb:.0f} ГБ", f"{pc.disk_free_gb:.0f} GB"))])
        for row, (name, value) in enumerate(rows):
            self.spec_grid.addWidget(_label(name, "small", wrap=False), row, 0)
            self.spec_grid.addWidget(_label(value), row, 1)
        self.spec_grid.setColumnStretch(1, 1)
        for name, (button, badge, text, memory) in self._tier_buttons.items():
            button.setChecked(name == self.answers.tier)
            badge.setVisible(pc is not None and name == pc.tier)
            text.setText({"light": T("Быстрые голоса: Piper + голос дрона\nСлух GigaAM · модель 3b",
                                     "Fast voices: Piper + the drone's voice\nGigaAM hearing · 3b model"),
                          "medium": T("Живые голоса с эмоциями\nСлух Qwen3-ASR · модель 3b",
                                      "Expressive voices with emotion\nQwen3-ASR hearing · 3b model"),
                          "high": T("Живые голоса на видеокарте\nСлух Qwen3-ASR · модель 8b",
                                    "Expressive voices on the graphics card\nQwen3-ASR hearing · 8b model")}[name])
            trial = planner.Answers(**{**self.answers.__dict__, "tier": name})
            need = planner.totals(planner.recommend(trial, self.installed).parts, self.installed, self._vram())["ram_mb"]
            memory.setText(T(f"≈ {_mb(need)} памяти", f"≈ {_mb(need)} of memory"))

    def _set_tier(self, name: str) -> None:
        self.answers.tier = name
        self._fill_pc()
        if self.pc is not None:
            self._say_pc()

    # --------------------------------------------------------- your package

    def _refresh_package(self, plan_again: bool) -> None:
        if plan_again:
            self.plan = planner.recommend(self.answers, self.installed)
            self.chosen = list(self.plan.parts)
        layout = self.package_rows
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        en = i18n.en()
        shown = self._shown_parts()
        for group, words in catalog.GROUPS:
            parts = [p for p in catalog.PARTS if p.group == group and p.id in shown]
            if not parts:
                continue
            layout.addWidget(_label(T(*words).upper(), "groupHead"))
            for part in parts:
                layout.addWidget(self._part_row(part, en))
        layout.addStretch(1)
        self._update_meters()

    def _shown_parts(self) -> set[str]:
        """Every part that matters to these answers: the chosen ones, their alternatives, and what is installed."""
        shown = set(self.chosen) | set(self.plan.off) | self.installed
        if not self.answers.voice_input:
            shown -= {"stt_gigaam", "stt_qwen"} - self.installed
        return shown

    def _part_row(self, part: catalog.Part, en: bool) -> QFrame:
        on = part.id in self.chosen
        there = part.id in self.installed
        row = QFrame()
        row.setObjectName("row")
        row.setProperty("on", on)
        line = QHBoxLayout(row)
        line.setContentsMargins(14, 10, 14, 10)
        line.setSpacing(12)
        box = QCheckBox()
        box.setChecked(on)
        box.setAccessibleName(part.title[en])
        locked = part.kind in ("import", "external") or (part.id.startswith("piper_") and on)
        box.setEnabled(not locked)
        box.toggled.connect(lambda checked, pid=part.id: self._toggle_part(pid, checked))
        line.addWidget(box, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        title, purpose = part.text(en)
        words.addWidget(_label(title, "partTitle"))
        why = self.plan.reasons.get(part.id) if on else self.plan.off.get(part.id)
        words.addWidget(_label(purpose + (f"  {why[en]}" if why else ""), "small"))
        if part.note[en] and part.kind != "external":
            words.addWidget(_label(part.note[en], "small"))
        if part.agreement[en] and on and not there:
            agree = QCheckBox(part.agreement[en])
            agree.setChecked(part.id in self.agreed)
            agree.toggled.connect(lambda checked, pid=part.id: (self.agreed.add if checked else self.agreed.discard)(pid))
            words.addWidget(agree)
            link = QPushButton(part.license_url)
            link.setProperty("link", True)
            link.clicked.connect(lambda _c, url=part.license_url: webbrowser.open(url))
            words.addWidget(link)
        line.addLayout(words, 1)
        tags = QVBoxLayout()
        tags.setSpacing(4)
        if there:
            tags.addWidget(_tag(T("Установлено", "Installed"), "ok"), 0, Qt.AlignRight)
            if not on and installer.removable(part) and not any(part.id in catalog.BY_ID[c].requires for c in self.chosen):
                drop = QPushButton(T("Удалить", "Remove"))
                drop.setProperty("link", True)
                drop.setAccessibleName(T("Удалить ", "Remove ") + part.title[en])
                drop.clicked.connect(lambda _c, pid=part.id: self._remove_part(pid))
                tags.addWidget(drop, 0, Qt.AlignRight)
        elif part.kind == "import":
            pick = QPushButton(T("Указать папку…", "Choose folder…"))
            pick.clicked.connect(self._import_pack)
            tags.addWidget(pick, 0, Qt.AlignRight)
        elif part.kind == "external":
            tags.addWidget(_tag(T("Ставится отдельно", "Separate install"), "warn"), 0, Qt.AlignRight)
        else:
            tags.addWidget(_tag(T("Скачать ", "Download ") + _mb(part.download_mb)), 0, Qt.AlignRight)
        if part.ram_mb:
            tags.addWidget(_tag(T("Память ", "Memory ") + _mb(part.ram_mb)), 0, Qt.AlignRight)
        tags.addStretch(1)
        line.addLayout(tags)
        return row

    def _toggle_part(self, part_id: str, on: bool) -> None:
        alternatives = ({"stt_gigaam", "stt_qwen"}, {"llm_small", "llm_big"})
        if on:
            for pair in alternatives:  # one recogniser and one chat model: never the small and the big at once
                if part_id in pair:
                    self.chosen = [p for p in self.chosen if p not in pair or p in self.installed]
            self.chosen = catalog.needs(self.chosen + [part_id])
        else:
            self.chosen = [p for p in self.chosen if p != part_id and part_id not in catalog.BY_ID[p].requires]
        self._refresh_package(plan_again=False)

    def _update_meters(self) -> None:
        if not hasattr(self, "ram_meter"):
            return
        sums = planner.totals(self.chosen, self.installed, self._vram())
        ram_gb = self.pc.ram_gb if self.pc else tiers.ram_gb()
        fit = planner.fits(sums["ram_mb"], ram_gb)
        total_mb = max(1.0, ram_gb * 1024)
        self.ram_meter.set(sums["ram_mb"] / total_mb, (total_mb - catalog.SYSTEM_RAM_MB) * 0.8 / total_mb, fit)
        card = T(f" + {_mb(sums['card_mb'])} на видеокарте", f" + {_mb(sums['card_mb'])} on the card") if sums["card_mb"] else ""
        self.ram_text.setText(T(f"{_mb(sums['ram_mb'])} из {ram_gb:.0f} ГБ", f"{_mb(sums['ram_mb'])} of {ram_gb:.0f} GB") + card)
        free_mb = (self.pc.disk_free_gb if self.pc else 0) * 1024
        disk_fit = "ok" if sums["download_mb"] < free_mb * 0.8 else "tight" if sums["download_mb"] < free_mb else "over"
        self.disk_meter.set(sums["download_mb"] / max(1.0, free_mb), 0.8, disk_fit)
        self.disk_text.setText(T(f"скачать {_mb(sums['download_mb'])}, свободно {_mb(free_mb)}",
                                 f"download {_mb(sums['download_mb'])}, free {_mb(free_mb)}"))
        if self._page == PACKAGE:
            self._say("nothing" if not sums["download_mb"] and fit == "ok" else fit)
        self.next.setEnabled(disk_fit != "over")

    def _vram(self) -> int:
        return self.pc.nvidia.vram_mb if self.pc is not None and self.pc.nvidia is not None else 0

    def _fit_line(self) -> str:
        sums = planner.totals(self.chosen, self.installed, self._vram())
        return planner.fits(sums["ram_mb"], self.pc.ram_gb if self.pc else tiers.ram_gb())

    def _agreed_all(self) -> bool:
        missing = [p for p in self.chosen if catalog.BY_ID[p].agreement[0] and p not in self.agreed and p not in self.installed]
        if missing:  # a license is the user's to accept: without it that part is left out, never accepted for them
            self.chosen = [p for p in self.chosen if p not in missing and not set(catalog.BY_ID[p].requires) & set(missing)]
            self._refresh_package(plan_again=False)
        return True

    def _ask(self, title: str, text: str) -> bool:
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.Cancel, self)
        box.button(QMessageBox.Yes).setText(T("Удалить", "Remove"))
        box.button(QMessageBox.Cancel).setText(T("Отмена", "Cancel"))
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Yes

    def _remove_part(self, part_id: str) -> None:
        """Free the disk of a model this person no longer uses (for example the big hearing model after moving to Light).
        Asked first: it is deleted, and would have to be downloaded again."""
        part = catalog.BY_ID[part_id]
        en = i18n.en()
        if not self._confirm(T("Удалить модель?", "Remove this model?"),
                             T(f"«{part.title[0]}» будет удалена с диска (≈ {_mb(part.download_mb)}). Вернуть её можно "
                               "только новой загрузкой.",
                               f"\"{part.title[1]}\" will be deleted from the disk (≈ {_mb(part.download_mb)}). Getting it "
                               "back means downloading it again.")):
            return

        def work() -> None:
            try:
                self.bus.removed.emit(part_id, self._remove(part), "")
            except Exception as error:  # noqa: BLE001 - shown, never fatal
                log.exception("removing %s failed", part_id)
                self.bus.removed.emit(part_id, 0.0, str(error) or type(error).__name__)

        self.host_text.setText(T("Удаляю…", "Removing…"))
        threading.Thread(target=work, name="dronedesk-welcome-remove", daemon=True).start()

    def _on_removed(self, part_id: str, mb: float, error: str) -> None:
        if error:
            self.host_text.setText(T(f"Не получилось удалить: {error}", f"Couldn't remove it: {error}"))
            return
        self.installed.discard(part_id)
        if self.pc is not None:
            self.pc.disk_free_gb += mb / 1024
        self.host_text.setText(T(f"Минус {_mb(mb)}. Диску полегчало.", f"{_mb(mb)} gone. Your disk says thanks."))
        self._refresh_package(plan_again=False)

    def _import_pack(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, T("Папка с набором голосов дронов", "Folder with the drone voice pack"))
        if not folder:
            return
        found = installer.import_pack(Path(folder))
        if found:
            self.installed.add("rvc_voices")
            self.plan = planner.recommend(self.answers, self.installed)
            self.chosen = list(self.plan.parts)
            self.host_text.setText(T(f"Нашла голоса: {', '.join(found)}. Ну всё, теперь звучу как надо.",
                                     f"Found voices for: {', '.join(found)}. Now I sound like myself."))
        else:
            self.host_text.setText(T("Там нет моделей голосов (.pth). Нужны папки uzi, v, n, j, cyn.",
                                     "No voice models (.pth) there. It needs folders named uzi, v, n, j, cyn."))
        self._refresh_package(plan_again=False)

    # --------------------------------------------------------------- install

    def _start_install(self) -> None:
        todo = [p for p in self.chosen if p not in self.installed]
        rows = self.install_rows
        while rows.count():
            item = rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._install_widgets = {}
        en = i18n.en()
        for part_id in catalog.needs(self.chosen):
            part = catalog.BY_ID[part_id]
            row = QFrame()
            row.setObjectName("row")
            grid = QGridLayout(row)
            grid.setContentsMargins(14, 10, 14, 10)
            grid.addWidget(_label(part.title[en], "", wrap=False), 0, 0)
            state = _tag(T("Установлено", "Installed"), "ok") if part_id in self.installed else _tag(T("В очереди", "Waiting"))
            grid.addWidget(state, 0, 1, Qt.AlignRight)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            bar.setValue(1000 if part_id in self.installed else 0)
            if part_id in self.installed:
                bar.setProperty("tone", "done")
            grid.addWidget(bar, 1, 0, 1, 2)
            detail = _label("", "small", wrap=False)
            detail.setVisible(False)
            grid.addWidget(detail, 2, 0, 1, 2)
            rows.addWidget(row)
            self._install_widgets[part_id] = (state, bar, detail)
        rows.addStretch(1)
        if not todo:
            self.results = {p: "there" for p in self.chosen}
            self._on_finished(self.results)
            return
        self._cancel.clear()
        self._running = True
        self.next.setEnabled(False)
        self.cancel_button.setVisible(True)
        self.retry.setVisible(False)
        self.get_ollama.setVisible(False)
        self._total_mb = max(1, planner.totals(self.chosen, self.installed)["download_mb"])
        self._done_mb: dict[str, float] = {}
        run = self._make_installer(self.chosen, self.bus.event.emit, cancel=self._cancel)
        threading.Thread(target=lambda: self.bus.finished.emit(run.run()), name="dronedesk-welcome-install", daemon=True).start()

    def _on_event(self, event: installer.Event) -> None:
        widgets_of = self._install_widgets.get(event.part)
        if widgets_of is None:
            return
        state, bar, detail = widgets_of
        en = i18n.en()
        words = {"working": T("Идёт", "Working"), "done": T("Готово", "Done"), "there": T("Установлено", "Installed"),
                 "failed": T("Ошибка", "Failed"), "skipped": T("Пропущено", "Skipped"), "cancelled": T("Остановлено", "Stopped")}
        state.setText(words.get(event.state, event.state))
        state.setProperty("tone", {"done": "ok", "there": "ok", "failed": "warn", "skipped": "warn"}.get(event.state, "accent"))
        _restyle(state)
        if event.state == "working":
            if event.total:
                bar.setRange(0, 1000)
                bar.setValue(int(1000 * event.done / event.total))
                detail.setText(f"{_mb(event.done / 2**20)} / {_mb(event.total / 2**20)}  ·  {event.text[en]}")
                detail.setVisible(True)
                self._done_mb[event.part] = event.done / 2**20
            else:
                bar.setRange(0, 0)  # busy, no measure (pip)
                detail.setText(event.text[en])
                detail.setVisible(True)
        else:
            bar.setRange(0, 1000)
            bar.setValue(1000 if event.state in ("done", "there") else bar.value())
            bar.setProperty("tone", "done" if event.state in ("done", "there") else "failed" if event.state == "failed" else "")
            _restyle(bar)
            detail.setText(event.text[en])
            detail.setVisible(bool(event.text[en]))
            if event.state in ("done", "there"):
                self._done_mb[event.part] = catalog.BY_ID[event.part].download_mb
            if event.code == "no_ollama":
                self.get_ollama.setVisible(True)
        got = sum(self._done_mb.values())
        self.overall.setRange(0, 1000)
        self.overall.setValue(int(1000 * min(1.0, got / self._total_mb)))
        self.overall_text.setText(T(f"Скачано {_mb(got)} из {_mb(self._total_mb)}", f"Downloaded {_mb(got)} of {_mb(self._total_mb)}"))

    def _on_finished(self, results: dict) -> None:
        self._running = False
        self.results = dict(results)
        failed = [p for p, r in results.items() if r in ("failed", "cancelled", "skipped")]
        self.cancel_button.setVisible(False)
        self.retry.setVisible(bool(failed))
        self.next.setEnabled(True)
        self._say("failed" if failed else "done")
        if not failed:
            self.overall.setValue(1000)
        self._finish_settings()

    def _retry(self) -> None:
        self.installed = {p.id for p in catalog.PARTS if self._safe_installed(p)}
        self._start_install()

    def _safe_installed(self, part) -> bool:
        try:
            return bool(self._installed_of(part))
        except Exception:  # noqa: BLE001
            return False

    def _finish_settings(self) -> None:
        ready = [p for p in self.chosen if self.results.get(p) in ("done", "there") or p in self.installed]
        planner.settings_for(self.settings, self.answers, ready, self.pc.tier if self.pc else "light")
        self.settings.save()
        if self.answers.name and self.knowledge_path is not None:
            try:
                from ..knowledge import Knowledge

                Knowledge(self.knowledge_path).remember(T(f"Пользователя зовут {self.answers.name}.", f"The user's name is {self.answers.name}."))
            except Exception:  # noqa: BLE001 - the name is in the settings anyway
                log.exception("could not keep the user's name")
        self._fill_done(ready)

    def _fill_done(self, ready: list[str]) -> None:
        while self.done_list.count():
            item = self.done_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        en = i18n.en()
        missing = [p for p in self.chosen if p not in ready]
        name = f", {self.answers.name}" if self.answers.name else ""
        self.done_title.setText(T("Готово", "All set") if not missing else T("Почти готово", "Almost there"))
        self.done_text.setText(T(f"Всё готово{name}. Дальше — выбор дрона.", f"You're all set{name}. Next: choose your drone.")
                               if not missing else
                               T("DroneDesk запустится с тем, что есть. Остальное можно доставить позже.",
                                 "DroneDesk starts with what's there. The rest can be added later."))
        for part_id in ready + missing:
            line = QHBoxLayout()
            line.addWidget(_tag(T("Есть", "Ready") if part_id in ready else T("Нет", "Missing"), "ok" if part_id in ready else "warn"))
            line.addWidget(_label(catalog.BY_ID[part_id].title[en], wrap=False), 1)
            holder = QWidget()
            holder.setLayout(line)
            self.done_list.addWidget(holder)

    # ------------------------------------------------------------ microphone

    def _mic_on(self, on: bool) -> None:
        if on and self._mic is None:
            try:
                import numpy as np
                import sounddevice as sd

                def heard(data, _frames, _time, _status) -> None:
                    self._mic_level = float(min(1.0, np.sqrt(np.mean(np.square(data))) * 12))

                self._mic = sd.InputStream(channels=1, samplerate=16000, callback=heard)
                self._mic.start()
                self._mic_timer = QTimer(self, interval=40, timeout=self._feed_mic)
                self._mic_timer.start()
            except Exception:  # noqa: BLE001 - no microphone is no reason to stop the setup
                log.info("no microphone for the welcome check", exc_info=True)
                self._mic = None
                if hasattr(self, "mic_text"):
                    self.mic_text.setText(T("микрофон не найден", "no microphone found"))
        elif not on and self._mic is not None:
            try:
                self._mic.stop()
                self._mic.close()
            except Exception:  # noqa: BLE001
                pass
            self._mic = None

    def _feed_mic(self) -> None:
        self.mic_meter.feed(self._mic_level)
        if self._mic_level > 0.25:
            self.mic_text.setText(T("слышу вас", "I hear you"))

    def done(self, result: int) -> None:  # noqa: A003 - QDialog.done
        self._cancel.set()
        self._mic_on(False)
        super().done(result)


def _russian_windows() -> bool:
    try:
        import ctypes

        return (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x19  # LANG_RUSSIAN
    except (AttributeError, OSError):
        return False


def run(app: QApplication, settings, again: bool = False) -> bool:
    """Show the welcome setup and wait for it. True when the user went through to the end."""
    from ..config import data_dir

    window = Welcome(settings, again=again, knowledge_path=data_dir() / "knowledge.json")
    screen = app.primaryScreen().availableGeometry() if app.primaryScreen() else None
    if screen is not None:  # as big as it was designed for, never bigger than the screen
        window.resize(min(1080, int(screen.width() * 0.94)), min(720, int(screen.height() * 0.92)))
    else:
        window.resize(1080, 720)
    window.exec()
    return window.finished_ok
