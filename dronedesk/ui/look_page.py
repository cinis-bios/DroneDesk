"""The desktop in small, for the settings' Look page: where she stands now, where she would stand, and a way to move her.

The picture is what the avatar window draws at this moment; nothing is drawn for it. At the desktop's own scale she would be
a few millimetres tall, so she is shown ZOOM times larger, and her place is kept as a share of the free room: in a corner she
is in the corner, in the middle in the middle, on the taskbar her desk is on the taskbar.
The preview only proposes: the place is used when the page is applied (dialogs.py). She may be put anywhere on a monitor, also
over its taskbar and partly over its edge (placement.reach)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from ..i18n import T
from . import design, dialogs
from .utility_motion import SETTLE, Track
from .placement import Area, anchored, area_for, clamped, corner, corner_at, reach, standing


def _area(rect) -> Area:
    return rect.left(), rect.top(), rect.right(), rect.bottom()


def monitors() -> list[tuple[Area, Area]]:
    """(the whole monitor, its usable area without the taskbar) of every monitor, the main one first."""
    main = QGuiApplication.primaryScreen()
    screens = [main] + [s for s in QGuiApplication.screens() if s is not main]
    return [(_area(s.geometry()), _area(s.availableGeometry())) for s in screens]


@dataclass
class Place:
    """The avatar as it stands now. `picture` may be null (no avatar window, in the tests): her frame is shown then."""

    picture: QPixmap
    size: tuple[int, int]
    pos: tuple[int, int]
    screens: list[tuple[Area, Area]] = field(default_factory=monitors)
    scale: float = 1.0  # her size from the settings, 1 = the usual one
    below: int = 0  # the room for a tail under her desk: it may hang in front of the taskbar

    @classmethod
    def of(cls, avatar) -> Place:
        return cls(avatar.grab(), (avatar.width(), avatar.height()), (avatar.x(), avatar.y()), below=avatar.below, scale=avatar.scale)


def _corner_words() -> dict[str, str]:
    return {"top_left": T("Левый верхний угол", "Top left corner"), "top_right": T("Правый верхний угол", "Top right corner"),
            "bottom_left": T("Левый нижний угол", "Bottom left corner"), "bottom_right": T("Правый нижний угол", "Bottom right corner")}


class DesktopPreview(QWidget):
    """Drag her, press one of the four corners, or move her with the arrow keys (Shift: in small steps)."""

    moved = Signal()
    BOX, INSET, ZOOM = 24, 14, 2.1  # a corner's button, how far it is from the corner, and how much larger she is shown

    def __init__(self, place: Place, parent=None) -> None:
        super().__init__(parent)
        self._take(place)
        self.way = Track(self, QPointF(*self.pos_now), lambda _: self.update())  # she walks to the proposed place
        self._grip: QPointF | None = None  # where she is held, from her top left corner
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(200, 200)
        self.setAccessibleName(T("Место аватара на рабочем столе: перетащите мышью или двигайте стрелками",
                                 "The avatar's place on the desktop: drag it or move it with the arrow keys"))
        self.corners: dict[str, QPushButton] = {}
        for name, words in _corner_words().items():
            button = QPushButton(self)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setProperty("corner", True)
            button.setFixedSize(self.BOX, self.BOX)
            button.setToolTip(words)
            button.setAccessibleName(words)
            button.clicked.connect(lambda _on=False, n=name: self.to_corner(n))
            self.corners[name] = button
        self._mark()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(560, 420)

    # ---------------------------------------------------------------- the place

    def _take(self, place: Place) -> None:
        self.place = self._real = place
        self.fulls = [full for full, _usable in place.screens]
        self.usable = [standing(full, usable, place.below) for full, usable in place.screens]  # for the corners
        self.before = self.pos_now = self._allowed(place.pos)

    def _monitor(self, pos: tuple[float, float]) -> int:
        return area_for(pos, self.place.size, self.fulls)

    def _allowed(self, pos: tuple[int, int]) -> tuple[int, int]:
        return clamped(pos, self.place.size, reach(self.fulls[self._monitor(pos)], self.place.size))

    @property
    def screen_index(self) -> int:
        return self._monitor(self.pos_now)

    @property
    def corner_now(self) -> str:
        """The corner she is proposed to keep, "" for any other place."""
        return corner_at(self.pos_now, self.place.size, self.usable[self.screen_index], reach=0)

    @property
    def changed(self) -> bool:
        return self.pos_now != self.before

    def move_to(self, pos: tuple[int, int]) -> None:
        """The proposed place: `pos`, or the nearest one to it where at least half of her is on a monitor."""
        self.pos_now = self._allowed((round(pos[0]), round(pos[1])))
        self._mark()
        if self._grip is None:
            self.way.to(QPointF(*self.pos_now), 420, movement=True, curve=SETTLE)
        else:
            self.way.snap(QPointF(*self.pos_now))
        self.moved.emit()

    def to_corner(self, name: str) -> None:
        """A corner of the monitor she is on."""
        self.move_to(corner(name, self.place.size, self.usable[self.screen_index]))

    def set_place(self, place: Place) -> None:
        """Another drone, with a picture and a size of her own."""
        self._take(place)
        self.way.snap(QPointF(*self.pos_now))
        self._mark()
        self.update()

    def resize_her(self, scale: float) -> None:
        """She is proposed in another size: in her corner she stays in it, elsewhere her desk stays on its spot."""
        if scale == self.place.scale:
            return
        was, usable = self.place, self.usable
        k = scale / self._real.scale
        size = max(1, round(self._real.size[0] * k)), max(1, round(self._real.size[1] * k))
        self.place = replace(self._real, size=size, scale=scale, below=round(self._real.below * k))
        self.usable = [standing(full, free, self.place.below) for full, free in self.place.screens]

        def moved(pos: tuple[int, int]) -> tuple[int, int]:
            i = area_for(pos, was.size, self.fulls)
            name = corner_at(pos, was.size, usable[i], reach=0)
            if name:
                return corner(name, size, self.usable[i])
            desk = pos[0] + was.size[0] // 2, pos[1] + was.size[1] - 1 - was.below
            return anchored((desk[0], desk[1] + self.place.below), size, reach(self.fulls[i], size))

        self.before, self.pos_now = moved(self.before), moved(self.pos_now)
        self.way.snap(QPointF(*self.pos_now))
        self._mark()
        self.update()

    def to_standard(self) -> None:
        """Where she stands before anyone moves her: the bottom right corner of the main monitor."""
        self.move_to(corner("bottom_right", self.place.size, self.usable[0]))

    def keep(self) -> None:
        """The proposed place was applied: it is where she stands now."""
        self.before = self.pos_now
        self.update()

    def _mark(self) -> None:
        here = self.usable[self.screen_index]
        for name, button in self.corners.items():
            button.setChecked(self.pos_now == corner(name, self.place.size, here))
        self._set_corners()

    # ---------------------------------------------------------------- the scale

    def _scale(self) -> tuple[float, QPointF, QRectF]:
        """(preview pixels per desktop pixel, where the desktop's point 0,0 is, the whole desktop in the preview)."""
        fulls = [full for full, _usable in self.place.screens]
        left, top = min(f[0] for f in fulls), min(f[1] for f in fulls)
        wide, tall = max(f[2] for f in fulls) - left + 1, max(f[3] for f in fulls) - top + 1
        room_w, room_h = max(1, self.width() - 2), max(1, self.height() - 2)
        k = min(room_w / wide, room_h / tall)
        x, y = (self.width() - wide * k) / 2, (self.height() - tall * k) / 2
        return k, QPointF(x - left * k, y - top * k), QRectF(x, y, wide * k, tall * k)

    def _rect(self, area: Area) -> QRectF:
        k, zero, _all = self._scale()
        return QRectF(zero.x() + area[0] * k, zero.y() + area[1] * k, (area[2] - area[0] + 1) * k, (area[3] - area[1] + 1) * k)

    def _her_rect(self, pos: tuple[int, int]) -> QRectF:
        return self._her_on(self._monitor(pos), pos)

    def _shown(self, index: int) -> tuple[float, float]:
        """How large she is in the preview: in her usual size never more than half of the monitor, and as much larger or
        smaller as the settings say."""
        k, room = self._scale()[0], self._rect(self.place.screens[index][1])
        w, h = self.place.size[0] * k * self.ZOOM, self.place.size[1] * k * self.ZOOM
        usual = max(0.01, self.place.scale)
        less = min(1.0, room.width() * 0.5 / (w / usual), room.height() * 0.5 / (h / usual))
        less = min(less, room.width() * 0.95 / w, room.height() * 0.95 / h)
        return w * less, h * less

    def _steps(self, index: int) -> tuple[QPointF, float, float]:
        """(where she is drawn when she stands at the top left of the free room, and how far one pixel of the desktop moves her
        there, across and down). Down counts to her desk, not to the tail under it: so the desk stands on the taskbar here too."""
        (left, top, right, bottom), (w, h) = self.place.screens[index][1], self._shown(index)
        room = self._rect(self.place.screens[index][1])
        tall = self.place.size[1] - self.place.below
        return (room.topLeft(), (room.width() - w) / max(1, right - left + 1 - self.place.size[0]),
                (room.height() - h * tall / self.place.size[1]) / max(1, bottom - top + 1 - tall))

    def _her_on(self, index: int, pos: tuple[int, int]) -> QRectF:
        (left, top, *_), (zero, across, down), (w, h) = self.place.screens[index][1], self._steps(index), self._shown(index)
        return QRectF(zero.x() + (pos[0] - left) * across, zero.y() + (pos[1] - top) * down, w, h)

    def _from_preview(self, at: QPointF) -> tuple[float, float]:
        """The place on the desktop for her top left corner at this point of the preview, on the monitor her middle is over."""
        def distance(i: int) -> float:
            room, (w, h) = self._rect(self.fulls[i]), self._shown(i)
            middle = QPointF(at.x() + w / 2, at.y() + h / 2)
            dx = max(room.left() - middle.x(), 0, middle.x() - room.right())
            dy = max(room.top() - middle.y(), 0, middle.y() - room.bottom())
            return dx * dx + dy * dy

        i = min(range(len(self.fulls)), key=distance)
        (left, top, *_), (zero, across, down) = self.place.screens[i][1], self._steps(i)
        there = left + (at.x() - zero.x()) / max(1e-6, across), top + (at.y() - zero.y()) / max(1e-6, down)
        return clamped(there, self.place.size, reach(self.fulls[i], self.place.size))

    def _show_corners(self, on: bool) -> None:
        for button in self.corners.values():
            button.setVisible(on)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._set_corners()

    def _set_corners(self) -> None:
        """The four buttons stand in the corners of the monitor she is on."""
        desk = self._rect(self.place.screens[self.screen_index][1])
        for name, button in self.corners.items():
            x = desk.left() + self.INSET if name.endswith("left") else desk.right() - self.BOX - self.INSET
            y = desk.top() + self.INSET if name.startswith("top") else desk.bottom() - self.BOX - self.INSET
            button.move(round(x), round(y))

    # ---------------------------------------------------------------- the picture

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        here = self.screen_index
        accent = QColor(dialogs.accent())
        for i, (full, usable) in enumerate(self.place.screens):
            whole, free = self._rect(full), self._rect(usable)
            shape = QPainterPath()
            shape.addRoundedRect(whole, 9, 9)
            p.save()
            p.setClipPath(shape)
            p.fillRect(whole, QColor(design.tinted("#1d1a2b")))  # what is not usable: the taskbar
            p.setClipRect(free, Qt.IntersectClip)
            self._wallpaper(p, free)
            p.restore()
            if i == here and len(self.usable) > 1:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(accent, 2))
                p.drawPath(shape)
        screen = QPainterPath()
        for full in self.fulls:
            screen.addRoundedRect(self._rect(full), 9, 9)
        p.setClipPath(screen)  # what is over the edge of the desktop is not seen there either
        if self.changed:  # where she still stands
            p.setOpacity(0.28)
            self._draw_her(p, self.before)
            p.setOpacity(1.0)
        shown = (self.way.value.x(), self.way.value.y())
        self._draw_her(p, shown)
        if self.hasFocus() or self._grip is not None or self.place.picture.isNull():
            p.setPen(QPen(QColor(design.tinted("#ffffff")), 1.3, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self._her_rect(shown).adjusted(-2, -2, 2, 2), 4, 4)

    @staticmethod
    def _wallpaper(p: QPainter, r: QRectF) -> None:
        """A quiet desktop: three soft waves, so that the preview reads as a screen and not as an empty box."""
        p.fillRect(r, QColor(design.tinted("#3f3b55")))
        p.setPen(Qt.NoPen)

        def at(x: float, y: float) -> QPointF:
            return QPointF(r.left() + x * r.width(), r.top() + y * r.height())

        for top, bottom, light in (
                (((0, .46), (.2, .36, .42, .42, .64, 0)), ((0, 0),), "#4a4864"),
                (((0, .74), (.42, .86, .58, .18, 1, .24)), ((1, .70), (.72, .42, .4, .9, 0, .58)), "#504e6c"),
                (((0, .58), (.24, .56, .34, .92, 1, 1.02)), ((1, 1.1), (.4, 1.04, .2, .7, 0, .74)), "#59577a")):
            wave = QPainterPath(at(*top[0]))
            wave.cubicTo(at(*top[1][:2]), at(*top[1][2:4]), at(*top[1][4:]))
            wave.lineTo(at(*bottom[0]))
            if len(bottom) > 1:
                wave.cubicTo(at(*bottom[1][:2]), at(*bottom[1][2:4]), at(*bottom[1][4:]))
            wave.closeSubpath()
            fade = QLinearGradient(wave.boundingRect().topLeft(), wave.boundingRect().bottomRight())
            fade.setColorAt(0, QColor(light))
            fade.setColorAt(1, QColor(design.tinted("#3f3b55")))
            p.setBrush(fade)
            p.drawPath(wave)

    def _draw_her(self, p: QPainter, pos: tuple[int, int]) -> None:
        picture = self.place.picture
        if not picture.isNull():
            p.drawPixmap(self._her_rect(pos), picture, QRectF(picture.rect()))

    # ---------------------------------------------------------------- moving her

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        her, at = self._her_rect(self.pos_now), event.position()
        if her.adjusted(-6, -6, 6, 6).contains(at):
            self._grip = at - her.topLeft()
            self._show_corners(False)  # nothing lies over her while she is carried
            self.setCursor(Qt.ClosedHandCursor)
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        at = event.position()
        if self._grip is None:
            over = self._her_rect(self.pos_now).adjusted(-6, -6, 6, 6).contains(at)
            self.setCursor(Qt.OpenHandCursor if over else Qt.ArrowCursor)
            return
        self.move_to(self._from_preview(at - self._grip))

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        if self._grip is not None:
            self._grip = None
            self._show_corners(True)
            self.setCursor(Qt.OpenHandCursor)
            self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = 4 if event.modifiers() & Qt.ShiftModifier else 40
        dx, dy = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}.get(event.key(), (0, 0))
        if dx or dy:
            self.move_to((self.pos_now[0] + dx, self.pos_now[1] + dy))
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self.update()

