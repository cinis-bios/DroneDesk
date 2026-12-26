"""Two pages of the main window for the agent: Permissions (a rule for every action) and Activity (what was done).

Both act at once, like the Connections page: a rule is saved the moment it is chosen, and the log is read from the running
application. Nothing here decides anything: productivity/permissions.py does, this only shows and sets its rules.
"""

from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from .. import i18n
from ..i18n import T
from . import design
from .live import Dot, Hub, label, line
from .widgets import Segmented

QUIET = design.QUIET

# (tool id prefixes, Russian group name, English group name): the order of the page
GROUPS: list[tuple[tuple[str, ...], str, str]] = [
    (("apps.", "windows.", "keys.", "clipboard."), "Программы, окна и клавиши", "Apps, windows and keys"),
    (("files.", "docs.", "office.", "sheets.", "slides.", "pdf.", "projects."), "Файлы и документы", "Files and documents"),
    (("web.",), "Интернет", "The web"),
    (("media.", "music.", "player.", "volume.", "brightness."), "Музыка, видео и звук", "Music, video and sound"),
    (("reminder.", "timer.", "stopwatch.", "tasks.", "notes.", "briefing.", "calendar."), "Напоминания, заметки, задачи", "Reminders, notes and tasks"),
    (("memory.",), "Память", "Memory"),
    (("telegram.", "google.", "gmail.", "mail.", "drive.", "gdocs.", "gsheets."), "Сообщения и Google", "Messages and Google"),
    (("system.", "connectors."), "Система", "System"),
    (("code.",), "Песочница для кода", "Code sandbox"),
]


# Titles for actions whose description is written for the model and too long for a row
SHORT: dict[str, tuple[str, str]] = {
    "code.run": ("Выполнить код на Python в песочнице", "Run Python code in the sandbox"),
}


def group_of(tool_id: str) -> int:
    for index, (prefixes, _ru, _en) in enumerate(GROUPS):
        if tool_id.startswith(prefixes):
            return index
    return len(GROUPS)


def title_of(tool) -> str:
    """What the action is called on the page, in the user's language."""
    short = SHORT.get(tool.id)
    if short:
        return T(*short)
    if not i18n.en():
        return tool.description
    from .action_titles_en import EN_TITLES

    if tool.id in EN_TITLES:
        return EN_TITLES[tool.id]
    from ..i18n_en import translate_sentence

    english = translate_sentence(tool.description.rstrip(".") + ".")
    if english and not i18n.has_russian(english):
        return english.rstrip(".")
    group, _, action = tool.id.partition(".")
    return f"{group.capitalize()}: {action.replace('_', ' ')}"


def risk_words(tool) -> tuple[str, str]:
    """A word for what the action does to the user's things, and its colour."""
    access = tool.access.value
    return {
        "read": (T("читает", "reads"), QUIET),
        "local": (T("действует", "acts"), QUIET),
        "sensitive": (T("меняет", "changes"), design.WARN),
        "high": (T("необратимо", "can't undo"), design.DANGER),
    }[access]


def _scroll(contents: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(contents)
    return area


# ------------------------------------------------------------------ Permissions

class PermissionsPage(QWidget):
    """Every action DroneDesk has, grouped, each with Allow / Ask / Never. The rows are built the first time the page is shown:
    130 of them would only slow the window down for someone who never opens it."""

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        self.hub = hub
        self.rows: dict[str, tuple[QWidget, Segmented, str]] = {}
        self.marks: dict[str, QLabel] = {}  # "you answered “always”" under a rule that came from her question (F2)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 20, 26, 20)
        outer.setSpacing(14)
        outer.addWidget(label(T("Разрешения", "Permissions"), "pageTitle"))
        outer.addWidget(label(T("Что она может делать сама, а что только после вашего «да».",
                                "What she may do by herself, and what only after your yes."), note=True, wrap=True))
        legend = QHBoxLayout()
        legend.setSpacing(18)
        for head, body in ((T("Можно", "Allow"), T("сразу", "at once")),
                           (T("Спросить", "Ask"), T("ждёт вашего «да»", "waits for your yes")),
                           (T("Никогда", "Never"), T("не выполняется", "never runs"))):
            item = label(f"<b>{head}</b>&nbsp;&nbsp;<span style='color:{QUIET}'>{body}</span>", wrap=False)
            item.setTextFormat(Qt.RichText)
            legend.addWidget(item)
        legend.addStretch(1)
        outer.addLayout(legend)
        always = label(T(
            "Всегда спрашивает, что бы здесь ни стояло: необратимое (отправить, удалить, выключить), то, что предложила модель "
            "и что меняет ваши вещи, и всё, кроме чтения, после того как агент прочитал страницу, письмо, файл или буфер. "
            "Коды, пароли и ключи модель не видит.",
            "Always asks, whatever is set here: anything that can't be undone (send, delete, shut down), anything the model "
            "proposes that changes your things, and everything but reading once the agent has read a page, a mail, a file or "
            "the clipboard. The model never sees codes, passwords or keys."), note=True, wrap=True)
        always.setObjectName("permNote")
        always.setStyleSheet(design.tint_sheet(f"QLabel#permNote {{ background: {design.SURFACE}; border: 1px solid {design.EDGE_SOFT}; "
                             f"border-radius: 8px; padding: 8px 12px; }}"))
        outer.addWidget(always)
        self.phone_card = None
        if getattr(hub, "phone", None) is not None:  # docs/V3_PLAN.md F7: her questions answered from the phone
            from .phone_card import PhoneCard

            self.phone_card = PhoneCard(hub.phone)
            outer.addWidget(self.phone_card)
        tools_row = QHBoxLayout()
        tools_row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Найти действие…", "Find an action…"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(34)
        self.search.textChanged.connect(self._filter)
        self.reset = QPushButton(T("Всё как было", "Reset all"))
        self.reset.setAutoDefault(False)
        self.reset.setMinimumHeight(34)
        self.reset.clicked.connect(self._reset)
        tools_row.addWidget(self.search, 1)
        tools_row.addWidget(self.reset)
        outer.addLayout(tools_row)
        self.card = QFrame()
        self.card.setObjectName("card")
        self.column = QVBoxLayout(self.card)
        self.column.setContentsMargins(20, 8, 16, 10)
        self.column.setSpacing(0)
        self.headings: list[tuple[QLabel, list[str]]] = []
        self._dividers: dict[str, QWidget] = {}
        outer.addWidget(_scroll(self.card), 1)
        self._built = False

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._built:
            self.build()
        else:
            self.refresh()  # an "always" or "never ..." said to her while the window was closed

    def tools(self) -> list:
        from ..agent.catalog import NOT_LISTED

        registry = self.hub.registry
        if registry is None:
            return []
        return [t for t in registry.all() if t.id not in NOT_LISTED and not t.id.startswith("assistant.")]

    def build(self) -> None:
        from ..productivity.permissions import Rule, choices

        self._built = True
        permissions = self.hub.permissions
        tools = sorted(self.tools(), key=lambda t: (group_of(t.id), title_of(t).lower()))
        current = -1
        members: list[str] = []
        for tool in tools:
            index = group_of(tool.id)
            if index != current:
                current = index
                name = (GROUPS[index][2] if i18n.en() else GROUPS[index][1]) if index < len(GROUPS) else T("Другое", "Other")
                heading = label(name, "subhead")
                heading.setContentsMargins(4, 12, 0, 6)
                self.column.addWidget(heading)
                members = []
                self.headings.append((heading, members))
            row = QWidget()
            cells = QHBoxLayout(row)
            cells.setContentsMargins(6, 5, 2, 5)
            cells.setSpacing(12)
            title = label(title_of(tool), wrap=True)
            title.setToolTip(tool.id)
            title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            words_column = QVBoxLayout()
            words_column.setContentsMargins(0, 0, 0, 0)
            words_column.setSpacing(2)
            words_column.addWidget(title)
            mark = label(f"{T('Ваше «всегда»', 'Your “always”')}&nbsp;&nbsp;·&nbsp;&nbsp;"
                         f"<a href='forget' style='color:{design.ACCENT}; text-decoration:none'>{T('Забыть', 'Forget')}</a>",
                         note=True)
            mark.setTextFormat(Qt.RichText)
            mark.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
            mark.setToolTip(T("Это правило появилось, когда вы ответили «всегда» на её вопрос. «Забыть» вернёт вопрос.",
                              "This rule came from your “always” to her question. Forget brings the question back."))
            mark.linkActivated.connect(lambda _href, t=tool: self._forget_always(t))
            mark.setVisible(self._is_always(tool))
            words_column.addWidget(mark)
            self.marks[tool.id] = mark
            words, colour = risk_words(tool)
            risk = label(words if tool.access.value in ("sensitive", "high") else "", note=True)  # the usual ones need no tag
            risk.setStyleSheet(design.tint_sheet(f"color: {colour};"))
            risk.setFixedWidth(96)
            risk.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            picker = Segmented(columns=3, joined=True)
            for rule, words_ru, words_en in ((Rule.ALLOW, "Можно", "Allow"), (Rule.ASK, "Спросить", "Ask"), (Rule.NEVER, "Никогда", "Never")):
                picker.addItem(words_en if i18n.en() else words_ru, rule.value)
            allowed = choices(tool)
            picker.buttons[0].setEnabled(Rule.ALLOW in allowed)
            if Rule.ALLOW not in allowed:
                picker.buttons[0].setToolTip(T("Необратимое действие всегда спрашивает.", "An action that can't be undone always asks."))
            picker.setFixedWidth(270)
            picker.setAccessibleName(title_of(tool))
            picker.setCurrentIndex(max(0, picker.findData(permissions.rule(tool).value)) if permissions is not None else 0)
            picker.currentIndexChanged.connect(lambda _i, t=tool, p=picker: self._chosen(t, p))
            cells.addLayout(words_column, 1)
            cells.addWidget(risk)
            cells.addWidget(picker)
            self.column.addWidget(row)
            divider = line()
            self.column.addWidget(divider)
            self.rows[tool.id] = (row, picker, f"{title_of(tool)} {tool.id}".lower().replace("ё", "е"))
            members.append(tool.id)
            self._dividers[tool.id] = divider
        self.column.addStretch(1)

    def _chosen(self, tool, picker: Segmented) -> None:
        from ..productivity.permissions import Rule

        if self.hub.permissions is None:
            return
        held = self.hub.permissions.set_rule(tool, Rule(picker.currentData()))
        if held.value != picker.currentData():  # refused (an Allow for an action that can't be undone): show what holds
            picker.blockSignals(True)
            picker.setCurrentIndex(picker.findData(held.value))
            picker.blockSignals(False)
        self._drop_always(tool.id)  # chosen here: no longer the answer "always"

    # ---------------------------------------------------------------- rules from her question (docs/V3_PLAN.md F2)

    def _always_ids(self) -> list:
        productivity = getattr(getattr(self.hub, "settings", None), "productivity", None)
        return list(getattr(productivity, "always", None) or []) if productivity is not None else []

    def _is_always(self, tool) -> bool:
        from ..productivity.permissions import Rule

        permissions = self.hub.permissions
        return permissions is not None and tool.id in self._always_ids() and permissions.rule(tool) is Rule.ALLOW

    def _drop_always(self, tool_id: str) -> None:
        kept = self._always_ids()
        if tool_id in kept:
            kept.remove(tool_id)
            self.hub.settings.productivity.always = kept
            self.hub.save()
        mark = self.marks.get(tool_id)
        if mark is not None:
            mark.setVisible(False)

    def _forget_always(self, tool) -> None:
        """Forget: the rule goes back to its standard (Ask for anything that changes your things); she asks again."""
        from ..productivity.permissions import standard

        if self.hub.permissions is None:
            return
        self.hub.permissions.set_rule(tool, standard(tool))
        self._drop_always(tool.id)
        self.refresh()

    def _filter(self, text: str) -> None:
        words = text.strip().lower().replace("ё", "е")
        for tool_id, (row, _picker, haystack) in self.rows.items():
            shown = not words or all(w in haystack for w in words.split())
            row.setVisible(shown)
            self._dividers[tool_id].setVisible(shown)
        for heading, members in self.headings:
            heading.setVisible(any(self.rows[m][0].isVisibleTo(self.card) for m in members))

    def _reset(self) -> None:
        if self.hub.permissions is None:
            return
        if QMessageBox.question(self, T("Разрешения", "Permissions"),
                                T("Вернуть всем действиям стандартные правила?", "Put every action back to its standard rule?")) != QMessageBox.Yes:
            return
        self.hub.permissions.reset()
        for tool_id in self._always_ids():
            self._drop_always(tool_id)
        self.refresh()

    def refresh(self) -> None:
        if not self._built or self.hub.permissions is None:
            return
        registry = self.hub.registry
        for tool_id, (_row, picker, _words) in self.rows.items():
            tool = registry.get(tool_id)
            if tool is None:
                continue
            picker.blockSignals(True)
            picker.setCurrentIndex(max(0, picker.findData(self.hub.permissions.rule(tool).value)))
            picker.blockSignals(False)
            mark = self.marks.get(tool_id)
            if mark is not None:
                mark.setVisible(self._is_always(tool))


# ------------------------------------------------------------------ Activity

SOURCE_WORDS = {"command": ("Команда", "Command"), "model": ("Модель", "Model"), "agent": ("Агент", "Agent"), "plan": ("Цепочка", "Chain")}
DECISION_WORDS = {
    "ran": ("Выполнено", "Done", design.OK),
    "failed": ("Не вышло", "Failed", design.WARN),
    "asked": ("Спросила", "Asked", "#8fb4ff"),
    "confirmed": ("Подтверждено", "Confirmed", design.OK),
    "declined": ("Отказ", "Declined", QUIET),
    "blocked": ("Запрещено", "Blocked", design.DANGER),
    "stopped": ("Остановлено", "Stopped", QUIET),
}


# Rows of the log that are not one action of the registry
NOT_TOOLS = {
    "agent": ("Задача агента", "Agent task"),
    "assistant.rules": ("Ослабить правила голосом", "Loosen a rule by voice"),  # refused: only the Settings window can
    "assistant.watch": ("Слежка за папкой", "Folder watch"),
    "assistant.repeat_run": ("Повтор команды", "Repeated command"),
}


def when_words(at: float, now: float) -> str:
    moment, today = dt.datetime.fromtimestamp(at), dt.datetime.fromtimestamp(now).date()
    clock = i18n.clock(moment.hour, moment.minute)
    if moment.date() == today:
        return clock
    return f"{moment.day:02d}.{moment.month:02d} {clock}"


class ActivityPage(QWidget):
    """The latest actions, newest first: when, who asked (a command, the model, the agent, a chain), which action, what was
    decided, and what she said about it. A filter, a button that stops a running agent task, and one that clears the log."""

    LIMIT = 150

    def __init__(self, hub: Hub, clock=None) -> None:
        super().__init__()
        import time

        self.hub = hub
        self.clock = clock or time.time
        self._shown_version = -1
        self._shown_filter = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 20, 26, 20)
        outer.setSpacing(14)
        outer.addWidget(label(T("Журнал", "Activity"), "pageTitle"))
        outer.addWidget(label(T("Что DroneDesk сделала, о чём спросила и что не стала делать. Только на этом компьютере; "
                                "коды, пароли и ключи скрыты.",
                                "What DroneDesk did, what she asked about, and what she refused. On this computer only; codes, "
                                "passwords and keys are hidden."), note=True, wrap=True))
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.filter = Segmented(columns=3, joined=True)
        self.filter.addItem(T("Всё", "All"), "")
        self.filter.addItem(T("Агент", "Agent"), "agent")
        self.filter.addItem(T("Модель", "Model"), "model")
        self.filter.setFixedWidth(300)
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh(force=True))
        self.state_dot, self.state = Dot(size=10), label(note=True)
        self.stop = QPushButton(T("Остановить задачу", "Stop the task"))
        self.clear = QPushButton(T("Очистить", "Clear"))
        for button in (self.stop, self.clear):
            button.setAutoDefault(False)
            button.setMinimumHeight(34)
        self.stop.clicked.connect(self._stop)
        self.clear.clicked.connect(self._clear)
        bar.addWidget(self.filter)
        bar.addSpacing(8)
        bar.addWidget(self.state_dot)
        bar.addWidget(self.state, 1)
        bar.addWidget(self.stop)
        bar.addWidget(self.clear)
        outer.addLayout(bar)
        card = QFrame()
        card.setObjectName("card")
        self.list = QVBoxLayout(card)
        self.list.setContentsMargins(20, 8, 16, 10)
        self.list.setSpacing(0)
        self.empty = label(T("Пока пусто. Скажите команду или «агент, …», и здесь появится, что было сделано.",
                             "Nothing yet. Say a command or “agent, …”, and what was done will show here."), note=True, wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.list.addWidget(self.empty, 12)  # an empty log: the line stands in the middle of the card, not at its top
        self.list.addStretch(1)
        outer.addWidget(_scroll(card), 1)
        self.rows: list[QWidget] = []
        if hub.activity is not None:
            hub.activity.listen(self._changed)

    def _changed(self) -> None:
        pass  # the window's own timer looks at `version` every few seconds: no widget is touched from another thread

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh(force=True)

    def refresh(self, force: bool = False) -> None:
        running = bool(self.hub.agent_running())
        self.stop.setEnabled(running)
        self.state.setText(T("Агент выполняет задачу", "The agent is working on a task") if running else
                           (T("Журнал выключен в разделе «Разговор (ИИ)»", "The log is off under Local conversation")
                            if self.hub.activity is not None and not self.hub.activity.enabled else ""))
        self.state_dot.set_colour(design.OK if running else QUIET)
        self.state_dot.setVisible(running)
        log = self.hub.activity
        if log is None:
            return
        source = self.filter.currentData() or ""
        if not force and log.version == self._shown_version and source == self._shown_filter:
            return
        self._shown_version, self._shown_filter = log.version, source
        for row in self.rows:
            row.deleteLater()
        self.rows.clear()
        entries = log.recent(self.LIMIT, source)
        self.empty.setVisible(not entries)
        self.clear.setEnabled(bool(entries) or bool(source))
        registry = self.hub.registry
        now = self.clock()
        for entry in entries:
            row = QWidget()
            cells = QHBoxLayout(row)
            cells.setContentsMargins(4, 6, 2, 6)
            cells.setSpacing(12)
            when = label(when_words(entry.at, now), note=True)
            who = label(T(*SOURCE_WORDS.get(entry.source, (entry.source, entry.source))), note=True)
            meta = QWidget()  # the time over who asked: one narrow column, so the action and the note get the room
            meta.setFixedWidth(96)
            stacked = QVBoxLayout(meta)
            stacked.setContentsMargins(0, 0, 0, 0)
            stacked.setSpacing(1)
            stacked.addWidget(when)
            stacked.addWidget(who)
            tool = registry.get(entry.tool) if registry is not None else None
            what = label(title_of(tool) if tool is not None else T(*NOT_TOOLS[entry.tool]) if entry.tool in NOT_TOOLS else entry.tool,
                         wrap=True)
            what.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            ru, en, colour = DECISION_WORDS.get(entry.decision, (entry.decision, entry.decision, QUIET))
            dot = Dot(size=9)
            dot.set_colour(colour)
            decision = label(en if i18n.en() else ru)
            decision.setFixedWidth(118)
            note = label(entry.note, note=True, wrap=True)  # in the language she spoke when it happened
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            cells.addWidget(meta)
            cells.addWidget(what, 3)
            cells.addWidget(dot)
            cells.addWidget(decision)
            cells.addWidget(note, 4)
            self.list.insertWidget(self.list.count() - 1, row)
            divider = line()
            self.list.insertWidget(self.list.count() - 1, divider)
            self.rows += [row, divider]

    def _stop(self) -> None:
        self.hub.stop_agent()
        self.refresh(force=True)

    def _clear(self) -> None:
        if self.hub.activity is None:
            return
        if QMessageBox.question(self, T("Журнал", "Activity"), T("Удалить весь журнал действий?", "Delete the whole activity log?")) != QMessageBox.Yes:
            return
        self.hub.activity.clear()
        self.refresh(force=True)
