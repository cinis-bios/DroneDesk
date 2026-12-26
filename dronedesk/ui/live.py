"""The way from the main window to the running application, and the small live parts its pages share: the drone's picture,
the level of the microphone, the dot of a state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..assistant import State
from ..i18n import T, state_label
from . import design, dialogs
from .chrome import glyph_pixmap
from .utility_motion import SETTLE, SPRING, Track, duration
from .widgets import filled


@dataclass
class Hub:
    """What the pages ask of the running application, and what they tell it to do (dronedesk/app.py)."""

    current: Callable[[], str]
    state: Callable[[], State]
    level: Callable[[], float]
    rig: Callable[[str], Any]
    use: Callable[[str], None]
    preview_voice: Callable[[str], None]
    run: Callable[[str], None]
    type: Callable[[str], None]
    listen: Callable[[], None]
    test_mic: Callable[[bool], str]  # on/off -> why it cannot be tested ("" when it can)
    tune: Callable[[], None]
    place: Callable[[], Any]  # the avatar on the desktop now (look_page.Place)
    connectors: Any = None
    auth: Any = None
    settings: Any = None
    save: Callable[[], None] = lambda: None
    google: Callable[[bool], None] = lambda _on: None
    zone: str = ""
    registry: Any = None  # tools.base.Registry: the actions the Permissions page lists
    permissions: Any = None  # productivity.permissions.Permissions: their rules
    activity: Any = None  # agent.activity.ActivityLog
    stop_agent: Callable[[], bool] = lambda: False
    agent_running: Callable[[], bool] = lambda: False
    custom: Callable[[], list] = lambda: []  # the user's own commands' phrases: the first group of the Commands page
    phone: Any = None  # phone.Phone: answering her questions from Telegram (docs/V3_PLAN.md F7)


def line(strong: bool = False) -> QFrame:
    """A thin divider."""
    rule = QFrame()
    rule.setObjectName("ruleStrong" if strong else "rule")
    rule.setFixedHeight(1)
    return rule


def label(text: str = "", name: str = "", note: bool = False, wrap: bool = False) -> QLabel:
    words = QLabel(text)
    if name:
        words.setObjectName(name)
    if note:
        words.setProperty("role", "note")
    words.setWordWrap(wrap)
    return words


def state_words(state: State) -> tuple[str, str]:
    from .tray_popup import state_colour

    words = T("Готова", "Ready") if state is State.WAITING else state_label(state).rstrip(".")
    return words, state_colour(state)


# ------------------------------------------------------------------ her picture

def figure(rig, bust: bool = False) -> QImage | None:
    """The character as the artist drew her, put together from the installed layers. `bust`: without the desk."""
    if rig is None:
        return None
    image = QImage(rig.width, rig.height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    desk_top = rig.height
    for placed in rig.compose("idle"):
        if placed.role == "desk":
            desk_top = min(desk_top, placed.piece.y)
            if bust:
                continue
        p.drawImage(placed.piece.x, placed.piece.y, QImage(str(rig.folder / placed.piece.file)))
    p.end()
    if bust:  # what would hang behind the desk is not part of a bust
        image = image.copy(0, 0, image.width(), min(image.height(), desk_top + 4))
        from ..avatar.importer import _trim

        trimmed = _trim(image)
        return trimmed[0] if trimmed else image
    from .intro import Intro

    return Intro._figure(rig)


def fit(image: QImage, box: QRectF) -> QRectF:
    """Where the picture goes to stand whole in the box, on its lower edge."""
    k = min(box.width() / image.width(), box.height() / image.height())
    w, h = image.width() * k, image.height() * k
    return QRectF(box.center().x() - w / 2, box.bottom() - h, w, h)


def _octagon(r: QRectF, cut: float) -> QPolygonF:
    return QPolygonF([QPointF(r.left() + cut, r.top()), QPointF(r.right() - cut, r.top()), QPointF(r.right(), r.top() + cut),
                      QPointF(r.right(), r.bottom() - cut), QPointF(r.right() - cut, r.bottom()), QPointF(r.left() + cut, r.bottom()),
                      QPointF(r.left(), r.bottom() - cut), QPointF(r.left(), r.top() + cut)])


class Picture(QWidget):
    """A small picture of the drone, whole, at any size."""

    def __init__(self, width: int, height: int) -> None:
        super().__init__()
        self.image: QImage | None = None
        self.setFixedSize(width, height)

    def set_image(self, image: QImage | None) -> None:
        self.image = image
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.image is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(fit(self.image, QRectF(self.rect())), self.image)


class Portrait(QWidget):
    """The drone in a big frame: two cut corners with three slashes each, and her colour glowing behind her."""

    CUT = 40.0

    def __init__(self) -> None:
        super().__init__()
        self.image: QImage | None = None
        self.colour = QColor(dialogs.accent())
        self.old: QImage | None = None
        self.old_colour = self.colour
        self.fade = Track(self, 1.0, lambda _v: self.update())
        self.setMinimumSize(220, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(400, 440)

    def show_drone(self, image: QImage | None, colour: str, name: str) -> None:
        if image is not self.image:
            self.old, self.old_colour = self.image, self.colour
            self.fade.snap(0.0 if self.isVisible() and duration(380) else 1.0)
            self.fade.to(1.0, 380, curve=SETTLE)
        self.image, self.colour = image, QColor(colour)
        self.setAccessibleName(name)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r, cut = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), self.CUT
        frame = QPainterPath()
        frame.addPolygon(QPolygonF([QPointF(r.left() + cut, r.top()), r.topRight(), QPointF(r.right(), r.bottom() - cut),
                                    QPointF(r.right() - cut, r.bottom()), r.bottomLeft(), QPointF(r.left(), r.top() + cut)]))
        frame.closeSubpath()
        k = self.fade.value
        colour = QColor.fromRgbF(*(a + (b - a) * k for a, b in zip(self.old_colour.getRgbF(), self.colour.getRgbF())))
        step = r.width() * 0.16 if duration(380, True) else 0.0  # the one who was here leaves to the left, the new one comes from the right
        back = QRadialGradient(r.center(), max(r.width(), r.height()) * 0.62)
        back.setColorAt(0, QColor(colour).darker(230))
        back.setColorAt(1, QColor(design.tinted(design.BG)))
        p.fillPath(frame, back)
        p.save()
        p.setClipPath(frame)
        if k < 1 and self.old is not None:
            p.setOpacity(max(0.0, 1 - k * 1.6))
            p.drawImage(self._place(self.old, r).translated(-step * k, 0), self.old)
        p.setOpacity(min(1.0, k * 1.3))
        if self.image is not None:
            p.drawImage(self._place(self.image, r).translated(step * (1 - k), 0), self.image)
        else:
            p.setPen(QColor(design.tinted(design.DIM)))
            p.drawText(r, Qt.AlignCenter, T("Аватара пока нет", "No avatar yet"))
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(colour, 1.6))
        p.drawPath(frame)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(filled(colour.name())[0]))
        x, y = r.left(), r.top()
        for turned in (False, True):  # the slashes: top left, and turned round at the bottom right
            p.save()
            if turned:
                p.translate(r.left() + r.right(), r.top() + r.bottom())
                p.rotate(180)
            p.drawPolygon(QPolygonF([QPointF(x, y + cut), QPointF(x + cut, y), QPointF(x + cut + 13, y), QPointF(x, y + cut + 13)]))
            for i in range(3):
                left = x + cut + 22 + i * 15
                p.drawPolygon(QPolygonF([QPointF(left, y + 5), QPointF(left + 9, y + 5), QPointF(left - 5, y + 19), QPointF(left - 14, y + 19)]))
            p.restore()


    @staticmethod
    def _place(image: QImage, r: QRectF) -> QRectF:
        """She fills the frame: the ends of wide hair may go under its edge."""
        place = fit(image, r.adjusted(-r.width() * 0.07, 14, r.width() * 0.07, 0))
        grow = max(1.0, r.height() * 0.68 / place.height())  # the widest of them would stand small at the bottom
        return QRectF(place.center().x() - place.width() * grow / 2, place.bottom() - place.height() * grow, place.width() * grow, place.height() * grow)


class DroneCard(QPushButton):
    """One drone to pick: her picture and her name in a frame with cut corners."""

    def __init__(self, image: QImage | None, name: str, colour: str) -> None:
        super().__init__()
        self.image, self.name, self.colour = image, name, QColor(colour)
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(60, 112)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.glow = Track(self, 0.0, lambda _v: self.update())
        self.toggled.connect(lambda on: self.glow.to(float(on), 260, curve=SETTLE))
        self.lift = Track(self, 0.0, lambda _v: self.update())  # under the mouse she comes a little nearer, pressed she steps back
        self.pressed.connect(lambda: self.lift.to(-0.8, 90, movement=True))
        self.released.connect(lambda: self.lift.to(float(self.underMouse()), 260, movement=True, curve=SPRING))

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        if self.isEnabled():
            self.lift.to(1.0, 220, movement=True, curve=SPRING)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.lift.to(0.0, 180, movement=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(84, 116)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        k = self.glow.value
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(design.RAISED if self.underMouse() and self.isEnabled() else design.BG))
        p.drawPolygon(_octagon(r, 9))
        p.setBrush(Qt.NoBrush)
        for width, alpha in ((7, 45), (4, 80)):
            soft = QColor(self.colour)
            soft.setAlpha(round(alpha * k))
            p.setPen(QPen(soft, width))
            p.drawPolygon(_octagon(r, 9))
        edge = self.colour if k > 0.5 else QColor(design.TEXT if self.hasFocus() else design.EDGE)
        p.setPen(QPen(edge, 2 if k > 0.5 or self.hasFocus() else 1.2))
        p.drawPolygon(_octagon(r, 9))
        picture = QRectF(r.left() + 4, r.top() + 8, r.width() - 8, r.height() - 38)
        if self.image is not None:
            grow = picture.width() * 0.045 * self.lift.value
            p.drawImage(fit(self.image, picture.adjusted(-grow, -grow * 2, grow, 0)), self.image)
        else:
            p.setPen(QPen(QColor(design.tinted(design.BUTTON_EDGE)), 1.4, Qt.DashLine))
            side = min(picture.width(), picture.height()) * 0.72
            p.drawEllipse(picture.center(), side / 2, side / 2)
            font = self.font()
            font.setPointSize(16)
            p.setFont(font)
            p.setPen(QColor(design.tinted(design.DIM)))
            p.drawText(picture, Qt.AlignCenter, "?")
        p.setFont(self.font())
        p.setPen(QColor(design.TEXT if self.isEnabled() else design.DIM))
        p.drawText(QRectF(r.left(), r.bottom() - 27, r.width(), 22), Qt.AlignCenter, self.name)
        if k > 0.5 and self.hasFocus():
            p.setPen(QPen(QColor(design.tinted(design.TEXT)), 1))
            p.drawPolygon(_octagon(r.adjusted(3, 3, -3, -3), 8))


# ------------------------------------------------------------------ live parts

class LevelMeter(QWidget):
    """How loud the microphone hears, as a row of bars. `wave`: five bars of a voice instead of a scale."""

    def __init__(self, bars: int = 21, wave: bool = False) -> None:
        super().__init__()
        self.bars, self.wave, self.level = bars, wave, 0.0
        self.setFixedHeight(26 if wave else 22)
        if wave:
            self.setFixedWidth(bars * 8)
        self.setAccessibleName(T("Уровень микрофона", "Microphone level"))

    def feed(self, level: float) -> None:
        level = max(level, self.level * 0.72)  # it rises at once and falls slowly, as meters do
        if abs(level - self.level) > 0.004:
            self.level = level if level > 0.01 else 0.0
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        on, off = QColor(dialogs.shown_accent()), QColor(design.tinted(design.EDGE))
        step = self.width() / self.bars
        for i in range(self.bars):
            if self.wave:
                shape = (0.45, 0.75, 1.0, 0.8, 0.55)[i % 5]
                h = max(5.0, self.height() * min(1.0, 0.35 * shape + self.level * shape * 1.4))
                p.setBrush(on)
                p.drawRoundedRect(QRectF(i * step + 1.5, (self.height() - h) / 2, 4, h), 2, 2)
            else:
                p.setBrush(on if i < round(self.level * self.bars) else off)
                p.drawRoundedRect(QRectF(i * step + step / 2 - 3, 2, 6, self.height() - 4), 3, 3)


class Dot(QWidget):
    def __init__(self, colour: str = design.DIM, size: int = 9) -> None:
        super().__init__()
        self.colour = colour
        self.setFixedSize(size, size)

    def set_colour(self, colour: str) -> None:
        if colour != self.colour:
            self.colour = colour
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colour))
        p.drawEllipse(self.rect())


class DroneStatus(QFrame):
    """The active drone beside the voice settings: her picture, her name, what she is doing, and how to speak to her."""

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        self.hub = hub
        self.setObjectName("card")
        self.setFixedWidth(264)
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 16, 16, 18)
        column.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(14)
        self.picture = Picture(84, 84)
        top.addWidget(self.picture)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addStretch(1)
        self.name = label(name="cardTitle")
        names.addWidget(self.name)
        state = QHBoxLayout()
        state.setSpacing(8)
        self.dot = Dot()
        self.state = label(note=True)
        state.addWidget(self.dot)
        state.addWidget(self.state, 1)
        names.addLayout(state)
        names.addStretch(1)
        top.addLayout(names, 1)
        column.addLayout(top)
        column.addWidget(line())
        bubble = QFrame()
        bubble.setObjectName("speech")
        say = QHBoxLayout(bubble)
        say.setContentsMargins(12, 11, 12, 11)
        say.setSpacing(10)
        mic = QLabel()
        mic.setPixmap(glyph_pixmap("mic", design.TEXT, 17))
        say.addWidget(mic)
        self.example = label(name="example", wrap=True)
        say.addWidget(self.example, 1)
        column.addWidget(bubble)
        self.refresh()

    def refresh(self) -> None:
        from ..characters import BY_ID

        c = BY_ID[self.hub.current()]
        self.name.setText(c.display_name)
        self.picture.set_image(figure(self.hub.rig(c.id), bust=True))
        self.example.setText(T(f"{c.display_name}, открой загрузки.", f"{c.display_name}, open downloads."))
        self.tick()

    def tick(self) -> None:
        words, colour = state_words(self.hub.state())
        self.state.setText(words)
        self.dot.set_colour(colour)


class DroneHeader(QPushButton):
    """The top of the settings sidebar: who is with you now. A round crop of the top of her own picture (no new art), her
    name, and what she is doing with its dot. A click opens her page. Narrow: the picture alone."""

    FACE = 42

    def __init__(self, hub: Hub) -> None:
        super().__init__()
        self.hub = hub
        self.image: QImage | None = None
        self.name, self.words, self.colour = "", "", design.DIM
        self.compact = False
        self._by_key = False
        self.setObjectName("droneHeader")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(self.FACE + 16)
        self.setFocusPolicy(Qt.TabFocus)
        self.refresh()

    def refresh(self) -> None:
        from ..characters import BY_ID

        c = BY_ID[self.hub.current()]
        self.name = c.display_name
        self.image = figure(self.hub.rig(c.id), bust=True)
        self.tick()

    def tick(self) -> None:
        words, colour = state_words(self.hub.state())
        where = T("локально", "local")
        if (words, colour) != (self.words, self.colour):
            self.words, self.colour = f"{words} · {where}", colour
            self.setAccessibleName(f"{self.name}, {self.words}")
            self.setToolTip(f"{self.name} · {self.words}" if self.compact else "")
            self.update()

    def focusInEvent(self, event) -> None:  # noqa: N802
        self._by_key = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(event)

    def set_compact(self, on: bool) -> None:
        self.compact = on
        self.setToolTip(f"{self.name} · {self.words}" if on else "")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        keyboard = self.hasFocus() and self._by_key  # a ring for Tab, not for the focus a window gives its first control
        if self.underMouse() or keyboard:
            p.setPen(QPen(QColor(dialogs.shown_accent()), 1.4) if keyboard else Qt.NoPen)
            p.setBrush(QColor(design.tinted(dialogs.BUTTON)))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        f = float(self.FACE)
        face = QRectF(r.center().x() - f / 2 if self.compact else r.left() + 8, r.center().y() - f / 2, f, f)
        ring = QColor(dialogs.shown_accent())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ring.red(), ring.green(), ring.blue(), 60))
        p.drawEllipse(face.adjusted(-3, -3, 3, 3))
        path = QPainterPath()
        path.addEllipse(face)
        p.setBrush(QColor(design.tinted(design.BG)))
        p.drawPath(path)
        if self.image is not None:
            p.save()
            p.setClipPath(path)
            art = self.image
            side = min(art.width(), art.height()) * 0.7
            p.drawImage(face, art, QRectF((art.width() - side) / 2, 0, side, side))
            p.restore()
        p.setPen(QPen(ring, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(face)
        dot = QRectF(face.right() - 10, face.bottom() - 10, 11, 11)  # her state on the picture, as on a chat avatar
        p.setPen(QPen(QColor(design.tinted(dialogs.SURFACE)), 2.2))
        p.setBrush(QColor(self.colour))
        p.drawEllipse(dot)
        if self.compact:
            return
        x = face.right() + 12
        font = self.font()
        font.setPointSizeF(12.2)
        font.setWeight(font.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(design.tinted(design.TEXT)))
        width = int(r.right() - x - 8)
        p.drawText(QRectF(x, r.top() + 8, width, f / 2 + 2), Qt.AlignLeft | Qt.AlignBottom, p.fontMetrics().elidedText(self.name, Qt.ElideRight, width))
        font.setPointSizeF(9.4)
        font.setWeight(font.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(design.tinted(design.DIM)))
        p.drawText(QRectF(x, r.center().y() + 2, width, f / 2), Qt.AlignLeft | Qt.AlignTop, p.fontMetrics().elidedText(self.words, Qt.ElideRight, width))
