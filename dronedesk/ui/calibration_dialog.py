"""The name calibration window: say "<имя>, <фраза>" three times, see how it was written, keep what is new.

The assistant does the listening (assistant.start_name_calibration); this window only shows it and decides whether
to keep the result. While it is open nothing the user says is run or answered, and nothing is recorded or stored
but the few words that stood in front of the phrase.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..config import Settings
from ..i18n import T
from . import design, dialogs
from .utility_motion import UtilityDialog, Track, reveal
from .dialogs import style
from .live import Dot
from .widgets import filled

TIMEOUT_S = 180  # an open window that nobody speaks to must not keep the microphone for ever
GOOD, BAD, NEUTRAL = design.OK, design.DANGER, design.WARN


def verdict(status: str) -> tuple[str, str, str]:
    """(kind, its words, its colour) of one attempt. Three kinds: she knew the name, it is written in a new way, or it did
    not come through; the words say which, the colour only repeats it."""
    if status == "known":
        return "known", T("Имя распознано", "Recognized"), GOOD
    if status == "new":
        return "new", T("Новое написание", "New spelling"), dialogs.accent()
    if status == "rejected":
        return "unclear", T("Не подходит", "Can't be used"), BAD
    return "unclear", {"silent": T("Ничего не слышно", "Nothing heard"), "no_name": T("Имя не записалось", "Name missing")}.get(
        status, T("Неразборчиво", "Unclear")), NEUTRAL


class Steps(QWidget):
    """The attempts as dots: a tick for a recognised name, a plus for a new spelling, a question mark for an unclear one, a
    ring for the attempt now, a small dot for those to come."""

    R, GAP = 13, 56

    def __init__(self) -> None:
        super().__init__()
        self.kinds: list[str] = []
        self.total = 3
        self.progress = Track(self, 0.0, lambda _: self.update())
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def show_attempts(self, statuses: list[str], total: int) -> None:
        self.kinds, self.total = [verdict(s)[0] for s in statuses], max(total, len(statuses))
        target = float(len(statuses))
        if target != getattr(self, "_target", None):
            self._target = target
            self.progress.to(target, 180, movement=True)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(2 * self.R + 4 + (self.total - 1) * (2 * self.R + self.GAP), 2 * self.R + 6)

    minimumSizeHint = sizeHint  # noqa: N815

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y, step = self.height() / 2, 2 * self.R + self.GAP
        colour = {"known": dialogs.accent(), "new": dialogs.accent(), "unclear": NEUTRAL}
        for i in range(self.total):
            x = self.R + 2 + i * step
            if i:
                p.setPen(QPen(QColor(dialogs.EDGE if i > len(self.kinds) else dialogs.BUTTON_EDGE), 2))
                p.drawLine(QPointF(x - step + self.R + 4, y), QPointF(x - self.R - 4, y))
                fill = min(1.0, max(0.0, self.progress.value - i + 1))
                if fill:
                    start = x - step + self.R + 4
                    p.setPen(QPen(QColor(dialogs.accent()), 2))
                    p.drawLine(QPointF(start, y), QPointF(start + (self.GAP - 8) * fill, y))
            if i < len(self.kinds):
                kind = self.kinds[i]
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(colour[kind]))
                p.drawEllipse(QPointF(x, y), self.R, self.R)
                p.setPen(QPen(QColor(design.tinted(dialogs.BG)), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                if kind == "known":
                    p.drawPolyline([QPointF(x - 4.5, y + 0.5), QPointF(x - 1.2, y + 4), QPointF(x + 5, y - 3.6)])
                elif kind == "new":
                    p.drawLine(QPointF(x - 4.5, y), QPointF(x + 4.5, y))
                    p.drawLine(QPointF(x, y - 4.5), QPointF(x, y + 4.5))
                else:
                    font = p.font()
                    font.setPointSizeF(10)
                    font.setBold(True)
                    p.setFont(font)
                    p.drawText(round(x - self.R), round(y - self.R), 2 * self.R, 2 * self.R, Qt.AlignCenter, "?")
                p.setBrush(Qt.NoBrush)
            elif i == len(self.kinds):
                p.setPen(QPen(QColor(dialogs.accent()).lighter(140), 2))
                p.setBrush(QColor(dialogs.accent()))
                p.drawEllipse(QPointF(x, y), self.R - 1, self.R - 1)
            else:
                p.setPen(QPen(QColor(design.tinted(dialogs.EDGE)), 1.5))
                p.setBrush(QColor(design.tinted(dialogs.BUTTON)))
                p.drawEllipse(QPointF(x, y), self.R - 1, self.R - 1)


class NameCalibrationDialog(UtilityDialog):
    changed = Signal()  # the assistant may call from another thread; the window redraws on its own

    def __init__(self, assistant, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.assistant, self.settings = assistant, settings
        self.setWindowTitle(T("Подобрать имя по голосу", "Tune wake word"))
        fill, words = filled(dialogs.accent())
        ink = QColor(dialogs.accent()).lighter(130).name()
        self.setStyleSheet(style() + design.tint_sheet(f"""
            QLabel#title {{ font-size: 22pt; font-weight: 600; }}
            QLabel#progress {{ color: {dialogs.DIM}; font-size: 13pt; }}
            QLabel#toSay {{ font-size: 30pt; font-weight: 600; }}
            QLabel#status {{ color: {ink}; font-size: 14pt; }}
            QLabel#result, QLabel#heard {{ font-size: 12pt; }}
            QPushButton#cancel {{ border-color: {dialogs.accent()}; }}
            QPushButton {{ padding: 7px 16px; }}
            QFrame#box {{ background: {dialogs.SURFACE}; border: 1px solid {dialogs.EDGE}; border-radius: 8px; }}
            QFrame#split {{ background: {dialogs.EDGE}; border: none; }}
            QLabel#caption {{ color: {dialogs.DIM}; font-size: 12pt; }}
            QPushButton#primary {{ background: {fill}; color: {words}; border-color: {fill}; font-weight: 600; }}
            QPushButton#primary:focus {{ border: 2px solid {dialogs.TEXT}; padding: 6px 15px; }}
            QPushButton#primary:disabled {{ background: {dialogs.BUTTON}; color: {design.DIM}; border-color: {dialogs.EDGE_SOFT}; }}
        """))
        self.resize(780, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 20, 18)
        layout.setSpacing(8)
        self.head = QLabel(objectName="title", alignment=Qt.AlignCenter)
        self.progress = QLabel(objectName="progress", alignment=Qt.AlignCenter)
        self.progress.setWordWrap(True)
        self.steps = Steps()
        self.prompt = QLabel(objectName="toSay", alignment=Qt.AlignCenter)
        self.prompt.setWordWrap(True)
        self.status = QLabel(objectName="status", alignment=Qt.AlignCenter)
        layout.addWidget(self.head)
        layout.addWidget(self.progress)
        layout.addSpacing(4)
        layout.addWidget(self.steps, 0, Qt.AlignHCenter)
        layout.addStretch(2)
        layout.addWidget(self.prompt)

        self.live = QLabel(objectName="heard")
        self.live.setWordWrap(True)
        self.live.setTextFormat(Qt.PlainText)
        heard, self.live_caption = self._box(self.live)
        self.rows = QLabel(objectName="heard")
        self.rows.setWordWrap(True)
        self.rows.setTextFormat(Qt.PlainText)
        self.last, self.last_caption = self._box(self.rows)
        self.verdict_dot = Dot(size=10)
        self.last.layout().insertWidget(2, self.verdict_dot)
        self.live_caption.setText(T("Услышано", "Heard"))
        layout.addWidget(self.status)
        layout.addStretch(2)
        middle = QVBoxLayout()
        middle.setContentsMargins(64, 0, 66, 0)
        middle.setSpacing(12)
        middle.addWidget(heard)
        middle.addWidget(self.last)
        self.result = QLabel(objectName="result", alignment=Qt.AlignCenter)
        self.result.setWordWrap(True)
        middle.addWidget(self.result)
        layout.addLayout(middle)
        layout.addStretch(3)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.hint = QLabel(T("Звук не сохраняется.", "Audio isn't saved."))
        self.hint.setProperty("role", "note")
        self.forget = QPushButton(T("Сбросить", "Reset"))
        self.again = QPushButton(T("Ещё раз", "Retry"))
        self.cancel = QPushButton(T("Отмена", "Cancel"), objectName="cancel")
        self.save = QPushButton(T("Сохранить подбор", "Save tuning"), objectName="primary")
        buttons.addWidget(self.hint, 1)
        for b in (self.forget, self.again, self.cancel, self.save):
            b.setAutoDefault(False)
            b.setMinimumHeight(38)
            buttons.addWidget(b)
        for b in (self.forget, self.again):  # there when they can do something, and quieter than the two main ones
            b.setProperty("flat", True)
        layout.addLayout(buttons)
        self.cancel.clicked.connect(self.reject)
        self.save.clicked.connect(self._save)
        self.again.clicked.connect(self._start)
        self.forget.clicked.connect(self._forget)
        self.changed.connect(self._render)
        self.cal = None
        self._timeout = QTimer(self, singleShot=True, interval=TIMEOUT_S * 1000, timeout=self.reject)
        self._start()

    @staticmethod
    def _box(content: QLabel) -> tuple[QFrame, QLabel]:
        """A framed line: what it is on the left, what it says on the right."""
        frame = QFrame(objectName="box")
        row = QHBoxLayout(frame)
        row.setContentsMargins(18, 11, 18, 11)
        row.setSpacing(16)
        caption = QLabel(objectName="caption")
        split = QFrame(objectName="split")
        split.setFixedSize(1, 22)
        row.addWidget(caption)
        row.addWidget(split, 0, Qt.AlignVCenter)
        row.addWidget(content, 1)
        return frame, caption

    # ------------------------------------------------------------- flow

    def _start(self) -> None:
        if self.cal is not None:
            self.cal.on_change = None  # a late word for the round that is being thrown away
        self.cal = self.assistant.start_name_calibration()
        self.cal.on_change = self.changed.emit
        self._timeout.start()
        self._render()

    def _render(self) -> None:
        cal = self.cal
        done, attempts = cal.done, cal.attempts
        self.head.setText(T("Подбор имени", "Tune wake word"))
        self.progress.setText(cal.progress)
        self.steps.show_attempts([a.status for a in attempts], len(attempts) if done else cal.rounds if len(attempts) < cal.rounds else cal.max_attempts)
        self.prompt.setText(T(f"«{cal.prompt}»", f"“{cal.prompt}”") if cal.prompt else "")
        self.prompt.setVisible(bool(cal.prompt))
        self.status.setText("" if done else T("Слышу…", "Hearing…") if cal.live else T("Слушаю…", "Listening…"))
        self.status.setVisible(not done)
        last = attempts[-1] if attempts else None
        transcript = cal.live or (last.heard if last is not None else "") or "—"
        if self.live.text() != transcript:
            first_word = self.live.text() in ("", "—")
            self.live.setText(transcript)
            if first_word:
                reveal(self.live)
        self.last.setVisible(last is not None)
        if last is not None:
            _kind, words, colour = verdict(last.status)
            self.last_caption.setText(T(f"Попытка {len(attempts)}", f"Attempt {len(attempts)}"))
            self.rows.setText(f"{words}: " + T(f"«{last.name}»", f"“{last.name}”") if last.status == "new" else words)
            self.last.setToolTip(cal.describe(last))
            self.verdict_dot.set_colour(colour)
        self.result.setText(cal.summary() if done else "")
        self.result.setVisible(done)
        if done and not getattr(self, "_was_done", False):
            reveal(self.result)
        self._was_done = done
        self.save.setEnabled(done and bool(cal.learnable()))
        self.again.setEnabled(bool(attempts))
        self.again.setVisible(bool(attempts))
        known = self.settings.wake.learned.get(self.assistant.character.id, []) if isinstance(self.settings.wake.learned, dict) else []
        self.forget.setEnabled(bool(known))
        self.forget.setVisible(bool(known))
        self.forget.setToolTip(T("Забыть уже подобранное: ", "Forget what was tuned before: ") + ", ".join(f"«{k}»" for k in known) if known
                               else T("Пока ничего не подобрано", "Nothing tuned yet"))
        self.layout().activate()
        if self.height() < self.minimumSizeHint().height():
            self.resize(self.width(), self.minimumSizeHint().height())

    def _save(self) -> None:
        added = self.assistant.apply_name_calibration(self.cal)
        self.settings.save()
        self.assistant.ui.bubble(T("Запомнила: ", "Remembered: ") + ", ".join(f"«{a}»" for a in added) + "." if added else T("Это написание я уже знала.", "I already knew that spelling."), "success")
        self.accept()

    def _forget(self) -> None:
        self.assistant.forget_name_calibration()
        self.settings.save()
        self._render()

    # ------------------------------------------------------------ closing

    def done(self, result: int) -> None:  # accept, reject, or the window's close button: the microphone goes back
        self._timeout.stop()
        if self.cal is not None:
            self.cal.on_change = None
        self.assistant.end_name_calibration()
        super().done(result)
