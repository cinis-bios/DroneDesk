"""The pages of the main window that are not settings: the drones, the commands, the connections.

They hold no state of their own: live.Hub is the way to the running application. Everything here acts at once; there is
nothing to save."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidgetItem, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import i18n
from ..assistant import State
from ..i18n import T, state_label
from ..media.theme import accent_for
from . import design
from .chrome import glyph_icon, glyph_pixmap
from .live import Dot, DroneCard, Hub, LevelMeter, Picture, Portrait, figure, label, line
from .utility_motion import PageSwap, reveal, touchable
from .widgets import SectionList, Switch

QUIET = design.QUIET  # the dot of something that is simply not connected


def _polish(widget: QWidget) -> None:
    """A property the style sheet looks at has changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _scroll(contents: QWidget | None = None) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    if contents is not None:
        area.setWidget(contents)
    return area


# ------------------------------------------------------------------ the drones

class DronesPage(QWidget):
    """Pick a drone: look at her, hear her, take her. Looking at one changes nothing until "Use"."""

    used = Signal(str)

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        from ..characters import ROSTER

        self.hub = hub
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 20, 28, 12)
        outer.setSpacing(16)
        outer.addWidget(label(T("Выберите дрона", "Choose your drone"), "pageTitle"))
        body = QHBoxLayout()
        body.setSpacing(22)
        self.portrait = Portrait()
        body.addWidget(self.portrait, 9)

        side = QFrame()
        side.setObjectName("panel")
        column = QVBoxLayout(side)
        column.setContentsMargins(18, 18, 18, 18)
        column.setSpacing(15)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.bar = QFrame()
        self.bar.setFixedWidth(4)
        head.addWidget(self.bar)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.name = label(name="droneTitle")
        self.role = label(name="droneRole")
        words.addWidget(self.name)
        words.addWidget(self.role)
        head.addLayout(words, 1)
        column.addLayout(head)
        column.addWidget(line())

        row = QHBoxLayout()
        row.setSpacing(0)
        self.images: dict[str, QImage | None] = {}
        self.cards: dict[str, DroneCard] = {}
        for c in ROSTER:
            rig = hub.rig(c.id) if c.selectable else None
            self.images[c.id] = figure(rig, bust=True)
            card = DroneCard(self.images[c.id], c.display_name, accent_for(c.id))
            card.setEnabled(rig is not None)
            if rig is None:
                card.setToolTip(T("Аватар ещё не готов", "Her avatar isn't ready yet"))
            card.clicked.connect(lambda _on=False, i=c.id: self.look_at(i))
            self.cards[c.id] = card
            row.addWidget(card, 1)
        column.addLayout(row)

        buttons = QHBoxLayout()
        buttons.setSpacing(14)
        self.hear = QPushButton(T("Послушать голос", "Preview voice"))
        self.hear.setIcon(glyph_icon("play"))
        self.take = QPushButton()
        self.take.setProperty("primary", True)
        for button in (self.hear, self.take):
            button.setAutoDefault(False)
            button.setMinimumHeight(42)
            buttons.addWidget(button, 1)
        self.hear.clicked.connect(lambda: hub.preview_voice(self.chosen))
        self.take.clicked.connect(self._use)
        column.addLayout(buttons)
        column.addWidget(line())
        column.addStretch(1)

        pill = QFrame()
        pill.setObjectName("livePill")
        live = QHBoxLayout(pill)
        live.setContentsMargins(14, 8, 10, 8)
        live.setSpacing(14)
        self.small = Picture(54, 50)
        self.wave = LevelMeter(5, wave=True)
        self.state = label(name="liveState")
        self.listen = QPushButton()
        self.listen.setProperty("flat", True)
        self.listen.setAutoDefault(False)
        self.listen.setIcon(glyph_icon("mic", size=22))
        self.listen.setIconSize(QSize(22, 22))
        self.listen.setToolTip(T("Слушать сейчас", "Listen now"))
        self.listen.setAccessibleName(self.listen.toolTip())
        self.listen.clicked.connect(hub.listen)
        for w in (self.small, self.wave):
            live.addWidget(w)
        live.addWidget(self.state, 1)
        live.addWidget(self.listen)
        holder = QHBoxLayout()
        holder.addStretch(1)
        holder.addWidget(pill, 6)
        holder.addStretch(1)
        column.addLayout(holder)
        column.addStretch(1)
        body.addWidget(side, 11)
        outer.addLayout(body, 1)
        credit = label(T("Рисунки: MegBanned", "Art by MegBanned"), note=True)
        credit.setAlignment(Qt.AlignRight)
        outer.addWidget(credit)
        self.chosen = hub.current()
        self.look_at(self.chosen)

    def look_at(self, character_id: str) -> None:
        from ..characters import BY_ID

        c, now = BY_ID[character_id], self.hub.current()
        self.chosen = character_id
        for key, card in self.cards.items():
            card.setChecked(key == character_id)
        colour = accent_for(character_id)
        self.portrait.show_drone(self.images.get(character_id), colour, c.display_name)
        self.bar.setStyleSheet(design.tint_sheet(f"background: {colour}; border-radius: 2px;"))
        self.name.setText(c.display_name)
        mine = character_id == now
        self.role.setText(T("Сейчас с вами", "Current companion") if mine else T("Можно выбрать", "Available"))
        self.take.setText(T(f"Выбрать: {c.display_name}", f"Use {c.display_name}"))  # the active one just says hello again
        self.take.setIcon(glyph_icon("check", self._ink()))
        self.small.set_image(self.images.get(now))
        self.tick()

    @staticmethod
    def _ink() -> str:
        from . import dialogs
        from .widgets import filled

        return filled(dialogs.accent())[1]

    def _use(self) -> None:
        self.hub.use(self.chosen)
        self.look_at(self.hub.current())
        self.used.emit(self.chosen)

    def tick(self) -> None:
        state = self.hub.state()
        self.state.setText(state_label(state))
        self.wave.feed(self.hub.level() if state is not State.SLEEPING else 0.0)


# ------------------------------------------------------------------ the commands

# Each group of the catalog (ui/help_dialog.py), by its name in either language: its icon, and whether its examples can
# simply be run. By name, not by place: a group added in the middle must not move the others' icons and rules.
_GROUPS = {
    ("Программы и сайты", "Programs and sites"): ("folder", True),
    ("Музыка и видео", "Music and video"): ("video", True),
    ("Звук и экран", "Sound and screen"): ("volume", True),
    ("Таймеры", "Timers"): ("timer", True),
    ("Фокус", "Focus"): ("timer", True),
    ("Расписание", "Schedule"): ("calendar", False),
    ("Файлы", "Files"): ("search", False),
    ("Заметки и задачи", "Notes and tasks"): ("note", False),
    ("Память", "Memory"): ("memory", False),
    ("Word и Excel", "Word and Excel"): ("document", False),
    ("Google",): ("cloud", False),
    ("Правка и окна", "Editing and windows"): ("edit", False),
    ("Экран", "Screen"): ("computer", False),  # "нажми кнопку сохранить" acts on whatever window is in front
    ("Компьютер", "Computer"): ("settings", True),
    ("Счёт", "Sums"): ("sums", True),
    ("Сама она", "Herself"): ("person", True),
    ("Разговор", "Conversation"): ("chat", False),
    ("Мои команды", "My commands"): ("list", True),  # the user's own: made to be run
}
_LOOK = {name: look for names, look in _GROUPS.items() for name in names}
MINE = -1  # the category of the user's own commands on the Commands page


def group_look(name: str) -> tuple[str, bool]:
    """(icon, its examples run at once) of a group of the catalog; an unknown group gets a plain icon and is not run."""
    return _LOOK.get(name, ("list", False))


def _group_name(category) -> str:
    if isinstance(category, str):
        return category
    if category == MINE:
        return T("Мои команды", "My commands")
    from ..capabilities import catalog

    groups = catalog()
    return groups[category][0] if 0 <= category < len(groups) else ""
_ASKS = re.compile(r"^(?:что|какие|когда|сколько|прочитай|открой|read|what|when|open|how)\b", re.I)
_OWN_WORDS = re.compile(r"…|^(?:напомни|remind|создай|create|запомни|remember)\b", re.I)  # an example of the user's own words


def runs_at_once(category, phrase: str) -> bool:
    """Can the example be run as it stands? A sample note or meeting must not end up in the user's lists: those go to the
    command field, to be changed first. `category`: the group's place in the catalog or its name; the user's own
    commands (MINE) always run."""
    if category == MINE:
        return True
    return not _OWN_WORDS.search(phrase) and (group_look(_group_name(category))[1] or bool(_ASKS.search(phrase)))


class _Phrase(QFrame):
    """One thing to say: its icon, its words, copy, and Run (or Edit) on the line the mouse or the focus is on."""

    def __init__(self, page: "CommandsPage", category: int, phrase: str) -> None:
        super().__init__()
        self._page = page
        self.phrase = phrase.split(" (")[0]
        self.at_once = runs_at_once(category, self.phrase)
        self.setObjectName("phrase")
        self.setFixedHeight(44)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 0, 8, 0)
        row.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(glyph_pixmap(group_look(_group_name(category))[0], design.TEXT, 19))
        row.addWidget(icon)
        words = label(T(f"«{phrase}»", f"“{phrase}”"), "spoken")
        words.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        words.setToolTip(phrase)
        row.addWidget(words, 1)
        self.copy = QPushButton()
        self.copy.setProperty("flat", True)
        self.copy.setIcon(glyph_icon("copy", size=17))
        self.copy.setToolTip(T("Копировать фразу", "Copy phrase"))
        self.copy.setAccessibleName(f"{self.copy.toolTip()}: {self.phrase}")
        self.copy.clicked.connect(lambda: page.copy_phrase(self))
        row.addWidget(self.copy)
        self.go = QPushButton(T("Выполнить", "Run") if self.at_once else T("Изменить…", "Edit…"))
        self.go.setProperty("primary", True)
        self.go.setIcon(glyph_icon("play" if self.at_once else "edit", DronesPage._ink(), 13))
        self.go.setAccessibleName(f"{self.go.text()}: {self.phrase}")
        self.go.clicked.connect(lambda: page.start(self))
        row.addWidget(self.go)
        for button in (self.copy, self.go):
            button.setAutoDefault(False)
            button.installEventFilter(self)
        self.go.hide()

    def choose(self, on: bool) -> None:
        self.go.setVisible(on)
        self.setProperty("chosen", on)
        _polish(self)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._page.choose(self)

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.FocusIn:  # Tab goes from line to line, and each shows its button as it is reached
            self._page.choose(self)
            self._page.scroll.ensureWidgetVisible(self)
        return False


class CommandsPage(QWidget):
    open_connections = Signal()

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        from .help_dialog import COMMANDS, COMMANDS_EN

        self.hub = hub
        self.catalog = COMMANDS_EN if i18n.en() else COMMANDS
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.categories = SectionList(solid=True)
        self.categories.setFixedWidth(196)
        self.categories.setSpacing(1)
        self.categories.setIconSize(QSize(18, 18))
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.categories.setAccessibleName(T("Категории", "Categories"))
        for name, icon in ((T("Все команды", "All commands"), "grid"), *((n, group_look(n)[0]) for n, _e in self.catalog)):
            item = QListWidgetItem(glyph_icon(icon, size=18), name)
            item.setSizeHint(QSize(0, 37))
            item.setToolTip(name)
            self.categories.addItem(item)
        left = QVBoxLayout()
        left.setContentsMargins(10, 18, 8, 14)
        left.addWidget(self.categories)
        outer.addLayout(left)
        outer.addWidget(self._upright())

        middle = QVBoxLayout()
        middle.setContentsMargins(22, 20, 12, 0)
        middle.setSpacing(14)
        middle.addWidget(label(T("Команды", "Commands"), "pageTitle"))
        self.search = QLineEdit()
        self.search.setObjectName("bigSearch")
        self.search.setPlaceholderText(T("Найти команду…", "Search commands…"))
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setMinimumHeight(40)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(glyph_icon("search", design.DIM, 18), QLineEdit.LeadingPosition)
        keys = label("Ctrl+K", "keyHint")
        inside = QHBoxLayout(self.search)
        inside.setContentsMargins(0, 0, 10, 0)
        inside.addStretch(1)
        inside.addWidget(keys, 0, Qt.AlignVCenter)
        self.search.textChanged.connect(lambda words: keys.setVisible(not words))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        field = QHBoxLayout()
        field.setContentsMargins(0, 0, 10, 0)
        field.addWidget(self.search)
        middle.addLayout(field)
        self.scroll = _scroll()
        middle.addWidget(self.scroll, 1)
        outer.addLayout(middle, 1)

        self.rail_line = self._upright()
        self.rail = self._connections()
        outer.addWidget(self.rail_line)
        outer.addWidget(self.rail)
        self.rows: list[_Phrase] = []
        self._category = 0
        self.categories.currentRowChanged.connect(self._open_category)
        self.search.textChanged.connect(lambda _words: self._fill())
        self.categories.setCurrentRow(0)

    @staticmethod
    def _upright() -> QFrame:
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedWidth(1)
        return rule

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        roomy = self.width() >= 900
        self.rail.setVisible(roomy)
        self.rail_line.setVisible(roomy)

    # -------------------------------------------------------------- the list

    def groups(self) -> list[tuple[str, list[tuple[int, str]]]]:
        """(heading, its phrases) for the open category and the words in the search."""
        words = self.search.text().casefold().split()
        picked = self.categories.currentRow() - 1
        found = []
        if picked < 0:
            mine = [(MINE, phrase) for phrase in self._mine() if all(w in phrase.casefold() for w in words)]
            if mine:  # the user's own commands first: what they made is what they say most
                found.append((T("Мои команды", "My commands"), mine))
        if picked < 0 and not words:
            place = {name: i for i, (name, _e) in enumerate(self.catalog)}
            quick = (("Programs and sites", "open the downloads folder"), ("Timers", "set a timer for 5 minutes"),
                     ("Notes and tasks", "read my notes")) if i18n.en() else (
                ("Программы и сайты", "открой папку загрузок"), ("Таймеры", "поставь таймер на 5 минут"),
                ("Заметки и задачи", "прочитай заметки"))
            found.append((T("Частые действия", "Quick actions"), [(place[g], p) for g, p in quick if g in place]))
        for i, (name, examples) in enumerate(self.catalog):
            if picked >= 0 and i != picked and not words:  # a search looks everywhere
                continue
            hits = [(i, phrase) for phrase in examples.split(" · ") if all(w in f"{name} {phrase}".casefold() for w in words)]
            if hits:
                found.append((name, hits))
        return found

    def _mine(self) -> list[str]:
        try:
            return [str(p) for p in self.hub.custom() if str(p).strip()]
        except Exception:  # noqa: BLE001 - the page shows the catalog without them rather than nothing
            return []

    def _open_category(self, row: int) -> None:
        swap, down = PageSwap.of(self.scroll), row > self._category
        self._category = row
        swap.remember()
        self._fill()
        swap.play(dy=1 if down else -1)

    def _fill(self) -> None:
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 2, 10, 18)
        column.setSpacing(8)
        self.rows = []
        for n, (name, phrases) in enumerate(self.groups()):
            if n:
                column.addSpacing(10)
            column.addWidget(label(name, "groupTitle"))
            column.addWidget(line(strong=True))
            for category, phrase in phrases:
                if " — " in phrase:  # "Esc два раза — стоп": a key to press, not a phrase to run
                    column.addWidget(label(phrase, note=True))
                    continue
                row = _Phrase(self, category, phrase)
                self.rows.append(row)
                column.addWidget(row)
        if not self.rows:
            column.addWidget(label(T("Такой команды нет. Попробуйте другое слово.", "No such command. Try another word."), note=True))
        column.addStretch(1)
        self.scroll.setWidget(content)
        touchable(self)
        if self.rows:
            self.choose(self.rows[0])

    def recolour(self) -> None:
        self._fill()
        self.connect_google.setIcon(glyph_icon("link", DronesPage._ink(), 18))

    def choose(self, row: _Phrase) -> None:
        for other in self.rows:
            if other is not row and other.property("chosen"):
                other.choose(False)
        if not row.property("chosen"):
            row.choose(True)

    def copy_phrase(self, row: _Phrase) -> None:
        QApplication.clipboard().setText(row.phrase)
        row.copy.setIcon(glyph_icon("check", design.OK, 17))
        QTimer.singleShot(1200, row.copy, lambda: row.copy.setIcon(glyph_icon("copy", size=17)))

    def start(self, row: _Phrase) -> None:
        (self.hub.run if row.at_once else self.hub.type)(row.phrase)

    # -------------------------------------------------------------- the connections beside it

    def _connections(self) -> QWidget:
        box = QWidget()
        box.setFixedWidth(256)
        column = QVBoxLayout(box)
        column.setContentsMargins(18, 20, 18, 18)
        column.setSpacing(9)
        column.addWidget(label(T("Подключения", "Connections"), "pageTitleSmall"))
        column.addWidget(line(strong=True))
        self.states: list[tuple[str, Dot, QLabel]] = []
        for title, names in ((T("На этом устройстве", "On this device"), ("llm", "files")),
                             ("Google", ("google.gmail", "google.calendar", "google.drive"))):
            column.addSpacing(6)
            column.addWidget(label(title, "groupTitle"))
            for name in names:
                connector = self.hub.connectors.get(name)
                if connector is None:
                    continue
                frame = QFrame()
                frame.setObjectName("phrase")
                frame.setFixedHeight(50)
                row = QHBoxLayout(frame)
                row.setContentsMargins(12, 0, 10, 0)
                row.setSpacing(10)
                dot, state = Dot(), label(note=True)
                title_ = label(connector_title(connector).removeprefix("Google "))
                title_.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                words = QVBoxLayout()  # the name over its state: in Russian both on one line no longer fit 256 px
                words.setContentsMargins(0, 0, 0, 0)
                words.setSpacing(0)
                words.addWidget(title_)
                words.addWidget(state)
                row.addWidget(dot)
                row.addLayout(words, 1)
                self.states.append((name, dot, state))
                column.addWidget(frame)
        column.addSpacing(8)
        self.connect_google = QPushButton(T("Подключить Google", "Connect Google"))
        self.connect_google.setProperty("primary", True)
        self.connect_google.setIcon(glyph_icon("link", DronesPage._ink(), 18))
        self.connect_google.setMinimumHeight(42)
        self.connect_google.setAutoDefault(False)
        self.connect_google.clicked.connect(self._google)
        column.addWidget(self.connect_google)
        column.addStretch(1)
        self.refresh_connections()
        return box

    def phrase_count(self) -> int:
        """How many example phrases the page lists: the number beside Commands in the sidebar."""
        listed = sum(len([x for x in phrases.split(" · ") if x.strip() and " — " not in x]) for _title, phrases in self.catalog)
        return listed + len(self._mine())

    def refresh_connections(self) -> None:
        for name, dot, state in self.states:
            words, colour = connector_state(self.hub.connectors.get(name))
            dot.set_colour(colour)
            state.setText(words)
        self.connect_google.setVisible(not (self.hub.auth is not None and self.hub.auth.account()))

    def _google(self) -> None:
        if self.hub.settings.productivity.google_client_file:
            self.hub.google(True)
        else:
            self.open_connections.emit()  # the client file comes first: that page has both steps


# ------------------------------------------------------------------ the connections

def connector_title(connector) -> str:
    short = {"llm": T("Локальная модель", "Local model"), "files": T("Файлы", "Files"), "documents": T("Документы", "Documents"), "web": T("Интернет", "Internet")}
    return short.get(connector.name) or replace(connector, enabled=True).line().partition(": ")[0]


def connector_state(connector) -> tuple[str, str]:
    """(its state in a word or two, the colour of its dot)."""
    from ..productivity.connectors import State as Link

    if not connector.enabled:
        return T("Выключено", "Off"), design.BUTTON_EDGE
    if connector.state is Link.CONNECTED:
        return (T("Подключено", "Connected") if connector.needs_auth else T("Готово", "Ready")), design.OK
    words = connector.line().partition(": ")[2].partition(" (")[0]
    return words[:1].upper() + words[1:], design.WARN if connector.error else QUIET


class ConnectionsPage(QWidget):
    """Every service in one table, with its state and a switch; beside it the Google account and the two steps to it."""

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        self.hub = hub
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 20, 26, 20)
        outer.setSpacing(18)
        outer.addWidget(label(T("Подключения", "Connections"), "pageTitle"))
        body = QHBoxLayout()
        body.setSpacing(20)
        outer.addLayout(body, 1)

        table = QFrame()
        table.setObjectName("card")
        rows = QVBoxLayout(table)
        rows.setContentsMargins(1, 1, 1, 10)
        rows.setSpacing(0)
        head = QFrame()
        head.setObjectName("tableHead")
        enabled = label(T("Включён", "Enabled"), "columnHead")
        enabled.setAlignment(Qt.AlignRight)
        self._cells(head, label(T("Сервис", "Service"), "columnHead"), label(T("Состояние", "Status"), "columnHead"), enabled, (32, 12, 26, 12))
        rows.addWidget(head)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(20, 6, 16, 4)
        column.setSpacing(0)
        self.rows: dict[str, tuple[Dot, QLabel, Switch]] = {}
        services = list(hub.connectors.items.values())
        for title, google in ((T("На этом устройстве", "On this device"), False), (T("Сервисы Google", "Google services"), True)):
            group = [c for c in services if c.name.startswith("google.") is google]
            if not group:
                continue
            heading = label(title, "subhead")
            heading.setContentsMargins(6, 10, 0, 6)
            column.addWidget(heading)
            for c in group:
                row = QWidget()
                dot, state, switch = Dot(size=10), label(), Switch()
                switch.setAccessibleName(connector_title(c))
                switch.clicked.connect(lambda on, n=c.name: (hub.connectors.enable(n, on), self.refresh()))
                status = QWidget()
                inside = QHBoxLayout(status)
                inside.setContentsMargins(0, 0, 0, 0)
                inside.setSpacing(11)
                inside.addWidget(dot)
                inside.addWidget(state, 1)
                self._cells(row, label(connector_title(c).removeprefix("Google ") if google else connector_title(c)), status, switch, (12, 3, 4, 3))
                self.rows[c.name] = (dot, state, switch)
                column.addWidget(row)
                column.addWidget(line())
        column.addStretch(1)
        rows.addWidget(_scroll(inner), 1)
        body.addWidget(table, 5)

        account = QFrame()
        account.setObjectName("card")
        panel = QVBoxLayout(account)
        panel.setContentsMargins(20, 16, 20, 18)
        panel.setSpacing(13)
        panel.addWidget(label(T("Аккаунт Google", "Google account"), "cardTitle"))
        who = QHBoxLayout()
        who.setSpacing(11)
        self.account_dot, self.account = Dot(size=11), label(wrap=True)
        who.addWidget(self.account_dot)
        who.addWidget(self.account, 1)
        panel.addLayout(who)
        panel.addWidget(line())
        self.steps = label(T("1.  Выберите файл OAuth-клиента.\n\n2.  Подключите Google.", "1.  Choose OAuth client file.\n\n2.  Connect Google."), wrap=True)
        panel.addWidget(self.steps)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.pick = QPushButton(T("Файл…", "Choose file…"))
        self.connect_button = QPushButton(T("Подключить", "Connect Google"))
        self.disconnect_button = QPushButton(T("Отключить", "Disconnect"))
        for button, act in ((self.pick, self._pick_client), (self.connect_button, lambda: hub.google(True)), (self.disconnect_button, self._disconnect)):
            button.setAutoDefault(False)
            button.setMinimumHeight(38)
            button.clicked.connect(act)
            buttons.addWidget(button, 1)
        panel.addLayout(buttons)
        panel.addStretch(1)
        panel.addWidget(label(
            T("Вход открывается на странице Google в браузере: пароль DroneDesk не видит. Как создать файл: docs/GOOGLE_SETUP.md.",
              "You sign in on Google's page in the browser: DroneDesk never sees the password. How to make the file: docs/GOOGLE_SETUP.md.")
            + (T(f" Часовой пояс: {hub.zone}.", f" Time zone: {hub.zone}.") if hub.zone else ""), note=True, wrap=True))
        body.addWidget(account, 3)
        self.refresh()

    @staticmethod
    def _cells(owner: QWidget, name: QWidget, status: QWidget, switch: QWidget, margins: tuple[int, int, int, int]) -> None:
        row = QHBoxLayout(owner)
        row.setContentsMargins(*margins)
        row.setSpacing(8)
        for cell, stretch in ((name, 6), (status, 6)):
            cell.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row.addWidget(cell, stretch)
        switch.setFixedWidth(84)
        row.addWidget(switch)

    def refresh(self) -> None:
        for name, (dot, state, switch) in self.rows.items():
            connector = self.hub.connectors.get(name)
            words, colour = connector_state(connector)
            if state.text() and state.text() != words:
                reveal(state)
            state.setText(words)
            state.setToolTip(connector.line())
            dot.set_colour(colour)
            switch.setChecked(connector.enabled)
        account = self.hub.auth.account() if self.hub.auth is not None else None
        client = self.hub.settings.productivity.google_client_file
        self.account.setText((account.get("email") or T("Подключён", "Connected")) if account else T("Не подключён", "Not connected"))
        self.account_dot.set_colour(design.OK if account else QUIET)
        self.steps.setVisible(not account)
        self.pick.setVisible(not account)
        self.pick.setToolTip(client)
        self.connect_button.setVisible(not account)
        self.connect_button.setEnabled(bool(client))
        self.disconnect_button.setVisible(bool(account))
        for button, due in ((self.pick, not client), (self.connect_button, bool(client))):  # the next step is the marked one
            button.setProperty("next", due)
            _polish(button)

    def _pick_client(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T("Файл OAuth-клиента Google (Desktop app)", "Google OAuth client file (Desktop app)"),
                                              str(Path.home() / "Downloads"), "JSON (*.json)")
        if path:
            self.hub.settings.productivity.google_client_file = path
            self.hub.save()
            self.refresh()

    def _disconnect(self) -> None:
        if QMessageBox.question(self, T("Отключить Google", "Disconnect Google"),
                                T("Отозвать доступ DroneDesk к аккаунту Google?", "Revoke DroneDesk's access to the Google account?")) == QMessageBox.Yes:
            self.hub.google(False)
