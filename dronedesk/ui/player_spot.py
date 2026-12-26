"""The desktop in small, for the settings' Player page: where the player stands, beside the avatar or anywhere on her
monitor, and a way to move it. It works as the Look page's preview does (look_page.py): the pictures are what the windows
draw (player.MediaPlayer.portrait, look_page.Place), nothing is drawn for them; drag the player, press a corner or use the
arrow keys; it only proposes, and the place is used when the page is applied (dialogs.py).

Unlike there, everything is shown at the desktop's own scale: the player stands beside her, and only one scale for both
keeps "beside her" beside her in the picture. Only her monitor is shown: the player never leaves it (player.follow_avatar
keeps it on the screen she is on)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QSizePolicy, QWidget
from shiboken6 import isValid

from ..config import PLAYER_SIZES, percent
from ..i18n import T
from . import design
from .look_page import DesktopPreview, Place, _corner_words
from .placement import Area, area_for, beside_her, clamped, corner
from .utility_motion import SETTLE, Track


@dataclass
class Spot:
    """The player as it is now. `picture` may be null (no player window: the tests, a player never started): its frame is
    shown then. `size`: open (small or large) at `scale`, the size from the settings as the player took it; `cap` is the most
    it may be on its screen (it is never made taller than the screen)."""

    picture: QPixmap
    size: tuple[int, int] = (460, 176)
    scale: float = 1.0
    cap: float = 9.0

    @classmethod
    def of(cls, player) -> Spot | None:
        """The running player (ui/player.MediaPlayer) as it is now; None without one."""
        from .player import WIDTHS

        if player is None:
            return None
        picture, size = player.portrait()
        screen = QApplication.screenAt(player.avatar.frameGeometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        cap = min(area.height() / player.TALL, area.width() * 0.9 / WIDTHS["expanded"])
        return cls(picture, size, getattr(player, "_scale", 1.0), cap)

    @classmethod
    def frame(cls, value: int) -> Spot:
        """No player to draw: the frame of the small one at `value` percent stands in for it."""
        k = percent(value, *PLAYER_SIZES) / 100
        return cls(QPixmap(), (round(460 * k), round(176 * k)), k)

    def size_for(self, value: int) -> tuple[int, int]:
        """Its size at `value` percent of the settings, as the player would take it."""
        k = min(percent(value, *PLAYER_SIZES) / 100, self.cap) / max(0.01, self.scale)
        return max(1, round(self.size[0] * k)), max(1, round(self.size[1] * k))


class PlayerPreview(QWidget):
    """Drag the player, press one of the four corners, or move it with the arrow keys (Shift: in small steps). While it
    follows her it stands beside her desk wherever she is; moving it by hand ends that, and `followed` says so."""

    moved = Signal()  # the proposed place changed
    followed = Signal(bool)  # the preview itself turned "follow the avatar" on or off
    BOX, INSET = 24, 14  # a corner's button, and how far it is from the corner

    def __init__(self, place: Place, spot: Spot, follow: bool = True, pos: tuple[int, int] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.place, self.spot = place, spot
        self.size_now = self.size_before = spot.size
        self.follow = self.follow_before = follow or pos is None
        self.shown = True  # "show the player": off, it is drawn faint
        self.before = self.pos_now = self._where(self.follow, pos)
        # it travels to the proposed place (a window closed on its way is let go: its last step finds nothing to paint)
        self.way = Track(self, QPointF(*self.pos_now), lambda _: self.update() if isValid(self) else None)
        self._grip: QPointF | None = None  # where it is held, from its top left corner
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(200, 160)
        self.setAccessibleName(T("Место плеера на рабочем столе: перетащите мышью или двигайте стрелками",
                                 "The player's place on the desktop: drag it or move it with the arrow keys"))
        self.corners: dict[str, QPushButton] = {}
        for name, words in _corner_words().items():
            button = QPushButton(self)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setProperty("corner", True)
            button.setFixedSize(self.BOX, self.BOX)
            button.setToolTip(words)
            button.setAccessibleName(T("Плеер: ", "Player: ") + words.lower())
            button.clicked.connect(lambda _on=False, n=name: self.to_corner(n))
            self.corners[name] = button
        self._mark()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(560, 420)

    # ---------------------------------------------------------------- where things are

    @property
    def screen_index(self) -> int:
        """Her monitor: the player is always on it."""
        return area_for(self.place.pos, self.place.size, [full for full, _usable in self.place.screens])

    @property
    def area(self) -> Area:
        """Where the player may stand: her monitor without its taskbar, as player.follow_avatar keeps it."""
        return self.place.screens[self.screen_index][1]

    @property
    def her_pos(self) -> tuple[int, int]:
        """Where she stands: on her monitor (a place saved for a monitor that is gone is not shown)."""
        return clamped(self.place.pos, self.place.size, self.place.screens[self.screen_index][0])

    @property
    def her(self) -> Area:
        (x, y), (w, h) = self.her_pos, self.place.size
        return x, y, x + w - 1, y + h - 1

    def beside(self, size: tuple[int, int] | None = None) -> tuple[int, int]:
        """Where it stands while it follows her: the player's own rule (placement.beside_her)."""
        return beside_her(self.her, self.place.below, size or self.size_now, self.area)

    def _where(self, follow: bool, pos: tuple[int, int] | None, size: tuple[int, int] | None = None) -> tuple[int, int]:
        size = size or self.size_now
        return self.beside(size) if follow or pos is None else clamped(pos, size, self.area)

    @property
    def changed(self) -> bool:
        """Was it moved here, or did "follow" change? (A new size alone moves nothing that is saved.)"""
        return self.follow != self.follow_before or (not self.follow and self.pos_now != self.before)

    @property
    def corner_now(self) -> str:
        """The corner it is proposed to stand in, "" for any other place (and while it follows her)."""
        if self.follow:
            return ""
        return next((name for name in self.corners if self.pos_now == corner(name, self.size_now, self.area)), "")

    def _covers_her(self, pos: tuple[int, int]) -> bool:
        (x, y), (w, h), (left, top, right, bottom) = pos, self.size_now, self.her
        return not (x + w - 1 < left or x > right or y + h - 1 < top or y > bottom)

    # ---------------------------------------------------------------- what changes it

    def move_to(self, pos: tuple[float, float]) -> None:
        """A place of its own: `pos`, or the nearest one to it where the whole player is on her monitor."""
        if self.follow:
            self.follow = False
            self.followed.emit(False)
        self.pos_now = clamped((round(pos[0]), round(pos[1])), self.size_now, self.area)
        self._go()

    def to_corner(self, name: str) -> None:
        self.move_to(corner(name, self.size_now, self.area))

    def set_follow(self, on: bool) -> None:
        """"Follow the avatar" from the page: on, it goes beside her; off, it stays where it is, now a place of its own."""
        if on == self.follow:
            return
        self.follow = on
        if on:
            self.pos_now = self.beside()
        self._go()

    def set_shown(self, on: bool) -> None:
        self.shown = on
        self.update()

    def resize_player(self, value: int) -> None:
        """Another size from the page's slider (percent): beside her it stays beside her; elsewhere its top left corner
        stays, as the player keeps it, and it is kept whole on the monitor."""
        size = self.spot.size_for(value)
        if size == self.size_now:
            return
        self.size_now = size
        self.pos_now = self.beside() if self.follow else clamped(self.pos_now, size, self.area)
        self.way.snap(QPointF(*self.pos_now))
        self._mark()
        self.update()
        self.moved.emit()

    def set_her(self, place: Place) -> None:
        """She stands elsewhere or has another size (the Look page proposes it): following her, it goes with her."""
        self.place = place
        self.before = self._where(self.follow_before, self.before, self.size_before)  # where it still stands: beside her, or on her monitor
        self.pos_now = self._where(self.follow, self.pos_now)
        self.way.snap(QPointF(*self.pos_now))
        self._mark()
        self.update()

    def set_spot(self, spot: Spot) -> None:
        """A fresh picture of the player, as it is now (the page opened again: it may have been resized, opened or closed)."""
        self.spot = spot
        self.size_now = self.size_before = spot.size
        self.before = self._where(self.follow_before, self.before)
        self.pos_now = self._where(self.follow, self.pos_now)
        self.way.snap(QPointF(*self.pos_now))
        self._mark()
        self.update()

    def keep(self) -> None:
        """What was proposed was applied: it is how the player stands now."""
        self.before, self.follow_before, self.size_before = self.pos_now, self.follow, self.size_now
        self._mark()
        self.update()

    def _go(self) -> None:
        self._mark()
        if self._grip is None:
            self.way.to(QPointF(*self.pos_now), 420, movement=True, curve=SETTLE)
        else:
            self.way.snap(QPointF(*self.pos_now))
        self.moved.emit()

    def _mark(self) -> None:
        """The corner it stands in is ticked; a corner where it would cover her is not offered (no box on her desk), and
        none while it is carried."""
        chosen = self.corner_now
        for name, button in self.corners.items():
            button.setChecked(name == chosen)
            button.setVisible(self._grip is None and not self._covers_her(corner(name, self.size_now, self.area)))
        self._set_corners()

    # ---------------------------------------------------------------- the scale: one for everything

    def _view(self) -> tuple[float, QPointF]:
        """(preview pixels per desktop pixel, where the desktop's point 0,0 is drawn): her monitor, whole and centred."""
        left, top, right, bottom = self.place.screens[self.screen_index][0]
        wide, tall = right - left + 1, bottom - top + 1
        k = min(max(1, self.width() - 2) / wide, max(1, self.height() - 2) / tall)
        x, y = (self.width() - wide * k) / 2, (self.height() - tall * k) / 2
        return k, QPointF(x - left * k, y - top * k)

    def _rect(self, area: Area) -> QRectF:
        k, zero = self._view()
        return QRectF(zero.x() + area[0] * k, zero.y() + area[1] * k, (area[2] - area[0] + 1) * k, (area[3] - area[1] + 1) * k)

    def _box(self, pos: tuple[float, float], size: tuple[int, int]) -> QRectF:
        k, zero = self._view()
        return QRectF(zero.x() + pos[0] * k, zero.y() + pos[1] * k, size[0] * k, size[1] * k)

    def player_rect(self) -> QRectF:
        """Where the player is drawn now (it may still be on its way)."""
        return self._box((self.way.value.x(), self.way.value.y()), self.size_now)

    def _from_preview(self, at: QPointF) -> tuple[float, float]:
        """The place on the desktop for its top left corner at this point of the preview."""
        k, zero = self._view()
        return (at.x() - zero.x()) / k, (at.y() - zero.y()) / k

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._set_corners()

    def _set_corners(self) -> None:
        """The four buttons stand in the corners of her monitor, inside its taskbar."""
        free = self._rect(self.area)
        for name, button in self.corners.items():
            x = free.left() + self.INSET if name.endswith("left") else free.right() - self.BOX - self.INSET
            y = free.top() + self.INSET if name.startswith("top") else free.bottom() - self.BOX - self.INSET
            button.move(round(x), round(y))

    # ---------------------------------------------------------------- the picture

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        whole, free = self._rect(self.place.screens[self.screen_index][0]), self._rect(self.area)
        screen = QPainterPath()
        screen.addRoundedRect(whole, 9, 9)
        p.setClipPath(screen)
        p.fillRect(whole, QColor(design.tinted("#1d1a2b")))  # what is not usable: the taskbar
        p.save()
        p.setClipRect(free, Qt.IntersectClip)
        DesktopPreview._wallpaper(p, free)
        p.restore()
        her = self._box(self.her_pos, self.place.size)
        if not self.place.picture.isNull():
            p.drawPixmap(her, self.place.picture, QRectF(self.place.picture.rect()))
        else:
            self._frame(p, her, 0.7)
        if self.changed:  # where it still stands
            p.setOpacity(0.28)
            self._draw_player(p, self._box(self.before, self.size_before))
            p.setOpacity(1.0)
        drawn = self.player_rect()
        p.setOpacity(1.0 if self.shown else 0.38)
        self._draw_player(p, drawn)
        p.setOpacity(1.0)
        if self.hasFocus() or self._grip is not None or self.spot.picture.isNull():
            self._frame(p, drawn.adjusted(-2, -2, 2, 2), 1.0)

    def _draw_player(self, p: QPainter, r: QRectF) -> None:
        picture = self.spot.picture
        if picture.isNull():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(design.tinted("#2b2830")))
            p.drawRoundedRect(r, 6, 6)
        else:
            p.drawPixmap(r, picture, QRectF(picture.rect()))

    @staticmethod
    def _frame(p: QPainter, r: QRectF, strength: float) -> None:
        pen = QPen(QColor(design.tinted("#ffffff")), 1.3, Qt.DashLine)
        p.setOpacity(strength)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 4, 4)
        p.setOpacity(1.0)

    # ---------------------------------------------------------------- moving it

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        rect, at = self.player_rect(), event.position()
        if rect.adjusted(-6, -6, 6, 6).contains(at):
            self._grip = at - rect.topLeft()
            for button in self.corners.values():
                button.setVisible(False)  # nothing lies over it while it is carried
            self.setCursor(Qt.ClosedHandCursor)
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        at = event.position()
        if self._grip is None:
            over = self.player_rect().adjusted(-6, -6, 6, 6).contains(at)
            self.setCursor(Qt.OpenHandCursor if over else Qt.ArrowCursor)
            return
        self.move_to(self._from_preview(at - self._grip))

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        if self._grip is not None:
            self._grip = None
            self._mark()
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
