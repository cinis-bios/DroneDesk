"""What the media player is drawn with: its buttons, covers, sliders, moving titles, the tabs' line, the words of the song,
and the picture it turns into while it changes its shape. They move only while they can be seen and only as much as the
animation setting allows (utility_motion.py)."""

from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QRegion
from PySide6.QtWidgets import QAbstractButton, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSlider, QToolButton, QToolTip, QVBoxLayout, QWidget

from . import design
from ..i18n import T
from ..media.lyrics import Lyrics
from .utility_motion import SETTLE, SPRING, Track, duration, reveal

ICON_FONT = "Segoe Fluent Icons"
NOTE = chr(0xE8D6)


def clock(seconds: float) -> str:
    seconds = int(max(0, seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def mix(a: QColor, b: QColor, k: float) -> QColor:
    k = min(1.0, max(0.0, k))
    return QColor.fromRgbF(*(x + (y - x) * k for x, y in zip(a.getRgbF(), b.getRgbF())))


LINEAR = QEasingCurve(QEasingCurve.Linear)


# The player's greys take the hue of what colours it (the drone, or the cover that plays), so the glow, the rim, the
# lines and the panel are one family. A gold light on a violet grey cancels to mud: complements mix to grey.
_NEUTRALS = ("BG", "SURFACE", "RAISED", "DEEP", "EDGE", "EDGE_SOFT", "BUTTON", "BUTTON_EDGE", "TEXT", "DIM", "QUIET")
GREYS: dict[str, str] = {name: getattr(design, name) for name in _NEUTRALS}
# The show's own albums turn the player into night: the dark panel it wore before the grey redesign, so their light and
# their falling specks glow the way they used to. Everything else keeps the grey windows of the rest of the program.
NIGHT: dict[str, str] = {
    "BG": "#14101f", "SURFACE": "#1c1729", "RAISED": "#2a2340", "DEEP": "#0d0a15", "EDGE": "#4c4465",
    "EDGE_SOFT": "#342d49", "BUTTON": "#2a2439", "BUTTON_EDGE": "#62587d", "TEXT": "#f4f1fb", "DIM": "#aca4c3",
    "QUIET": "#8c85a3",
}


def tint_greys(colour: QColor, night: bool = False) -> None:
    """Move every grey of the player to the hue of `colour`, keeping its lightness (so every contrast stays).
    `night`: start from the show's dark panel instead of the grey one."""
    hue, pull = colour.hslHueF(), colour.hslSaturationF()
    for name in _NEUTRALS:
        base = QColor(NIGHT[name] if night else getattr(design, name))
        if hue < 0:  # a colour without hue: the plain greys
            GREYS[name] = base.name()
            continue
        saturation = min(0.2, base.hslSaturationF() + 0.06 * pull)
        GREYS[name] = QColor.fromHslF(hue, saturation, base.lightnessF()).name()


def grey(name: str) -> QColor:
    return QColor(GREYS[name])


def _luminance(c: QColor) -> float:
    def channel(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(c.redF()) + 0.7152 * channel(c.greenF()) + 0.0722 * channel(c.blueF())


def contrast(a: QColor, b: QColor) -> float:
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def ground() -> QColor:
    """The lightest the player's panel gets behind words: its raised grey with a cover's light on it. Words are measured
    against this, so they read on every part of it."""
    return mix(grey("RAISED"), QColor("#ffffff"), 0.25)


def readable(colour: QColor, under: QColor | None = None, ratio: float = 4.5) -> QColor:
    """`colour` moved just far enough towards black (on a light ground) or white (on a dark one) to reach `ratio`: the hue
    stays, the words can always be read. The lyrics were mixed with white for the old dark player and vanished on the grey."""
    under = under or ground()
    towards = QColor("#000000") if _luminance(under) > 0.18 else QColor("#ffffff")
    shade = QColor(colour)
    for step in range(1, 21):
        if contrast(shade, under) >= ratio:
            break
        shade = mix(QColor(colour), towards, step * 0.05)
    return shade


def shade(colour: QColor, saturation: float, lightness: float, turn: float = 0.0) -> QColor:
    """The same hue (turned a little round the wheel, if asked) at a chosen strength and lightness."""
    hue = colour.hslHueF()
    if hue < 0:
        return QColor.fromHslF(0, 0, lightness)
    return QColor.fromHslF((hue + turn) % 1.0, min(saturation, max(colour.hslSaturationF(), 0.25)), lightness)


class Glitch:
    """A short broken picture when a song of the show begins: strips jump aside and leave two coloured ghosts.
    It changes in steps, as a bad signal does, and is gone in under half a second. `widget` is redrawn while it lasts."""

    SPAN, STEP = 440, 45

    def __init__(self, widget: QWidget) -> None:
        self.colours = (grey("TEXT"), grey("TEXT"))
        self.track = Track(widget, 1.0, lambda _: widget.update())

    def play(self, first: QColor, second: QColor) -> None:
        self.colours = (QColor(first), QColor(second))
        self.track.snap(0.0)
        self.track.to(1.0, self.SPAN, movement=True, curve=LINEAR)

    @property
    def on(self) -> bool:
        return self.track.value < 1.0

    def strips(self, height: float, reach: float) -> list[tuple[float, float, float]]:
        """(top, height, shift) of the strips at this moment; the jumps die down towards the end."""
        step = int(self.track.value * self.SPAN / self.STEP)
        rng, left, y, out = random.Random(step * 7919 + 17), 1.0 - self.track.value, 0.0, []
        while y < height:
            tall = min(height - y, height * rng.uniform(0.06, 0.24))
            out.append((y, tall, rng.uniform(-reach, reach) * left if rng.random() < 0.6 else 0.0))
            y += tall
        return out


class IconButton(QToolButton):
    """A round or plain button with one glyph. `kick`: how the glyph answers a click ("left", "right", "spin", "")."""

    def __init__(self, glyph: str, tip: str, size: int = 30, big: bool = False, kick: str = "") -> None:
        super().__init__()
        self.glyph, self.big, self.active, self.kick = glyph, big, False, kick
        self.before = ""
        self.ring = -1.0  # how much of the song has played, drawn round the button; -1 = no ring
        self.pulse = 0.0  # the beat of the music
        self.accent = grey("TEXT")
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setFocusPolicy(Qt.StrongFocus)
        self.press_motion, self.over = Track(self, 0.0, self._draw), Track(self, 0.0, self._draw)
        self.turn = Track(self, 1.0, self._draw)  # the old glyph gives way to the new one
        self.jump = Track(self, 1.0, self._draw)
        self.pressed.connect(lambda: self.press_motion.to(1.0, 80, movement=True))
        self.released.connect(lambda: self.press_motion.to(0.0, 280, movement=True, curve=SPRING))
        self.clicked.connect(self._kicked)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoRaise(True)

    def _draw(self, _value) -> None:
        self.update()

    def _kicked(self) -> None:
        if self.kick and duration(300, True):
            self.jump.snap(0.0)
            self.jump.to(1.0, 420 if self.kick == "spin" else 300, movement=True, curve=SETTLE)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.over.to(1.0, 150)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.over.to(0.0, 200)

    def set_glyph(self, glyph: str) -> None:
        if self.glyph != glyph:
            self.before, self.glyph = self.glyph, glyph
            self.turn.snap(0.0 if self.isVisible() and duration(220) else 1.0)
            self.turn.to(1.0, 220)
        self.update()

    def set_ring(self, part: float) -> None:
        if abs(part - self.ring) > 0.002 or (part < 0) != (self.ring < 0):
            self.ring = part
            self.update()

    def set_pulse(self, pulse: float) -> None:
        if abs(pulse - self.pulse) > 0.03 or (not pulse and self.pulse):
            self.pulse = pulse
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        inset = self.press_motion.value * 2
        r.adjust(inset, inset, -inset, -inset)
        over = self.over.value
        if self.big:
            glow = QColor(self.accent)
            glow.setAlpha(min(150, round(45 + 30 * over + 70 * self.pulse)))
            p.setBrush(glow)
            edge = grey("TEXT") if self.hasFocus() else QColor(self.accent)
            if self.ring >= 0 and not self.hasFocus():
                edge.setAlpha(80)
            p.setPen(QPen(edge, 2))
            p.drawEllipse(r)
            if self.ring > 0:
                p.setPen(QPen(self.accent, 3, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawArc(r, 90 * 16, -round(360 * 16 * min(1.0, self.ring)))
        elif over > 0 or self.hasFocus():
            p.setBrush(QColor(255, 255, 255, round(24 * over)))
            p.setPen(QPen(grey("TEXT"), 1) if self.hasFocus() else Qt.NoPen)
            p.drawRoundedRect(r, design.RADIUS_MD, design.RADIUS_MD)
        font = QFont(ICON_FONT)
        font.setPixelSize(int(self.height() * (0.42 if self.big else 0.5)))
        p.setFont(font)
        color = QColor(self.accent) if self.active else grey("TEXT")
        if not self.isEnabled():
            color.setAlpha(90)
        p.setPen(color)
        k, away = self.turn.value, 1.0 - self.jump.value
        p.translate(QRectF(self.rect()).center())
        p.save()
        if self.kick in ("left", "right"):  # it starts ahead and comes back to its place
            p.translate((5 if self.kick == "right" else -5) * away, 0)
        elif self.kick == "spin":
            p.rotate(-180 * away)
        for glyph, opacity, size in ((self.before, 1 - k, 1 - 0.4 * k), (self.glyph, k, 0.6 + 0.4 * k)):
            if opacity > 0 and glyph:
                p.save()
                p.setOpacity(opacity)
                p.scale(size, size)
                p.drawText(QRectF(-self.width() / 2, -self.height() / 2, self.width(), self.height()), Qt.AlignCenter, glyph)
                p.restore()
        p.restore()


class Cover(QLabel):
    """The album's picture. A new one pushes the old one out to the side the song changed to; it breathes with the beat."""

    def __init__(self, size: int) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.image: QImage | None = None
        self._cache, self._old = QPixmap(), QPixmap()
        self.way = 0  # 1: the next song, -1: the one before, 0: no side
        self.pulse = 0.0
        self.accent = grey("TEXT")
        self.fade = Track(self, 1.0, lambda _: self.update())
        self.glitch = Glitch(self)
        self.shine = Track(self, 1.0, lambda _: self.update())

    def shine_once(self) -> None:
        """A strip of light passes over the picture: another song began."""
        self.shine.snap(0.0)
        self.shine.to(1.0, 800, movement=True, curve=LINEAR)

    def set_image(self, image: QImage | None, way: int = 0) -> None:
        if image is None or image.isNull():
            image = None
        if image is self.image or (image is not None and self.image is not None and (image.cacheKey() == self.image.cacheKey() or image == self.image)):
            return
        active = self.isVisible() and duration(340)
        self._old = self._picture() if active else QPixmap()
        self.way = way if duration(340, True) else 0
        self.image, self._cache = image, QPixmap()
        self.fade.snap(0.0 if active else 1.0)
        self.fade.to(1.0, 340, curve=SETTLE)
        self.update()

    def set_pulse(self, pulse: float) -> None:
        if abs(pulse - self.pulse) > 0.03 or (not pulse and self.pulse):
            self.pulse = pulse
            self.update()

    def _picture(self) -> QPixmap:
        size = self.size() * self.devicePixelRatioF()
        if self._cache.size() != size:
            if self.image is not None:
                scaled = self.image.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                x, y = (scaled.width() - size.width()) // 2, (scaled.height() - size.height()) // 2
                self._cache = QPixmap.fromImage(scaled.copy(x, y, size.width(), size.height()))
            else:
                self._cache = QPixmap(size)
                p = QPainter(self._cache)
                card = QLinearGradient(0, 0, size.width(), size.height())  # a card of the same light as the panel
                card.setColorAt(0.0, shade(self.accent, 0.55, 0.66, -0.03))
                card.setColorAt(1.0, shade(self.accent, 0.45, 0.40))
                p.fillRect(self._cache.rect(), card)
                font = QFont(ICON_FONT)
                font.setPixelSize(size.height() // 3)
                p.setFont(font)
                p.setPen(shade(self.accent, 0.3, 0.96))
                p.drawText(self._cache.rect(), Qt.AlignCenter, NOTE)
                p.end()
        return self._cache

    def recolour(self, accent: QColor) -> None:
        self.accent = QColor(accent)
        if self.image is None:
            self._cache = QPixmap()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        whole, k = QRectF(self.rect()), self.fade.value
        path = QPainterPath()
        path.addRoundedRect(whole, 10, 10)
        p.setClipPath(path)
        grow = whole.width() * 0.022 * self.pulse
        box = whole.adjusted(-grow, -grow, grow, grow)
        side = self.way * whole.width()
        if k < 1 and not self._old.isNull():
            p.setOpacity(1.0 if self.way else 1 - k)
            p.drawPixmap(box.translated(-side * k, 0), self._old, QRectF(self._old.rect()))
        p.setOpacity(1.0 if self.way else k)
        picture = self._picture()
        p.drawPixmap(box.translated(side * (1 - k), 0), picture, QRectF(picture.rect()))
        p.setOpacity(1.0)
        if 0.0 < self.shine.value < 1.0:
            at = -0.6 + 2.2 * self.shine.value
            light = QLinearGradient(whole.width() * (at - 0.3), 0, whole.width() * (at + 0.1), whole.height() * 0.45)
            for stop, alpha in ((0.0, 0), (0.5, 120), (1.0, 0)):
                light.setColorAt(stop, QColor(255, 255, 255, alpha))
            p.fillRect(whole, light)
        if not self.glitch.on:
            return
        scale, left = picture.height() / whole.height(), 1.0 - self.glitch.track.value
        for top, tall, shift in self.glitch.strips(whole.height(), whole.width() * 0.16):
            if not shift:
                continue
            strip = QRectF(0, top, whole.width(), tall)
            for colour, apart in zip(self.glitch.colours, (-4.0, 4.0)):
                tint = QColor(colour)
                tint.setAlphaF(0.5 * left)
                p.fillRect(strip.translated(shift + apart, 0), tint)
            p.drawPixmap(strip.translated(shift, 0), picture, QRectF(0, top * scale, picture.width(), tall * scale))


class Words(QLabel):
    """One line of text. A new one comes in from the side; one that does not fit passes by once, and again under the mouse."""

    GAP, SPEED, WAIT = 44, 46, 900  # between its end and its beginning again; pixels in a second; ms before it starts

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.full, self.way, self.offset = text, 0, 0.0
        self.come = Track(self, 1.0, lambda _: self.update())
        self.glitch = Glitch(self)
        self.roll = QVariantAnimation(self)
        self.roll.valueChanged.connect(self._rolled)
        self.roll.finished.connect(self._rolled_by)
        self._soon = QTimer(self, singleShot=True, interval=250, timeout=self.pass_by)  # when the line has its real width

    def say(self, text: str, way: int = 0) -> None:
        new = text != self.full
        self.full = text
        self.setText(self.fontMetrics().elidedText(text, Qt.ElideRight, max(60, self.width() - 4)))
        if new:
            self.setToolTip(text)
            self.roll.stop()
            self.offset, self.way = 0.0, way if duration(300, True) else 0
            self.come.snap(0.0 if self.isVisible() and duration(300) else 1.0)
            self.come.to(1.0, 300, curve=SETTLE)
            self._soon.start()

    @property
    def too_long(self) -> bool:
        return self.fontMetrics().horizontalAdvance(self.full) > self.width() - 2

    def pass_by(self) -> None:
        if self.roll.state() == QVariantAnimation.Running or not (self.isVisible() and self.too_long and duration(300, True)):
            return
        way = float(self.fontMetrics().horizontalAdvance(self.full) + self.GAP)
        span = self.WAIT + round(way / self.SPEED * 1000)
        self.roll.setDuration(span)
        self.roll.setKeyValues([(0.0, 0.0), (self.WAIT / span, 0.0), (1.0, way)])
        self.roll.start()

    def _rolled(self, value) -> None:
        self.offset = float(value or 0)
        if self.offset and not duration(300, True):  # the battery is saved now, or the animation was switched off
            self.roll.stop()
            self.offset = 0.0
        self.update()

    def _rolled_by(self) -> None:
        self.offset = 0.0
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.pass_by()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._soon.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.roll.stop()
        self.offset = 0.0
        self._soon.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._soon.stop()
        self.roll.stop()
        self.offset = 0.0

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setFont(self.font())
        ink = QColor(self.palette().windowText().color())
        k, r = self.come.value, QRectF(self.rect())
        p.setOpacity(k)
        r.translate(self.way * 22 * (1 - k), 0)
        if self.glitch.on:
            flat = Qt.AlignLeft | Qt.AlignVCenter
            for top, tall, shift in self.glitch.strips(self.height(), 9.0):
                p.save()
                p.setClipRect(QRectF(0, top, self.width(), tall))
                if shift:
                    for colour, apart in zip(self.glitch.colours, (-2.5, 2.5)):
                        p.setPen(colour)
                        p.drawText(QRectF(self.rect()).translated(shift + apart, 0), flat, self.text())
                p.setPen(ink)
                p.drawText(QRectF(self.rect()).translated(shift, 0), flat, self.text())
                p.restore()
            return
        if self.offset <= 0:
            p.setPen(ink)
            p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, self.text())
            return
        faded = QLinearGradient(0, 0, self.width(), 0)  # it comes out of and goes into nothing at the edges
        for at, alpha in ((0.0, 0.0), (0.05, 1.0), (0.92, 1.0), (1.0, 0.0)):
            stop = QColor(ink)
            stop.setAlphaF(ink.alphaF() * alpha)
            faded.setColorAt(at, stop)
        p.setPen(QPen(faded, 1))
        wide = self.fontMetrics().horizontalAdvance(self.full)
        for start in (-self.offset, -self.offset + wide + self.GAP):
            p.drawText(QRectF(start, 0, wide + 4, self.height()), Qt.AlignLeft | Qt.AlignVCenter, self.full)


class Glide(QSlider):
    """A slider that thickens under the mouse, goes where it is pressed, and can say what is under the pointer (`tell`)."""

    EDGE, scale = 7, 1.0  # the knob's own half: its middle never goes nearer to the ends; the size of the whole player

    def __init__(self, tell=None) -> None:
        super().__init__(Qt.Horizontal)
        self.tell, self.accent = tell, grey("TEXT")
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(20)
        self.over = Track(self, 0.0, lambda _: self.update())
        self.phase, self.swell = 0.0, Track(self, 0.0, lambda _: self.update())  # the part that has played moves like water

    def flow(self, on: bool) -> None:
        if self.swell.target != float(on):
            self.swell.to(float(on), 420, movement=True)

    def drift(self, phase: float) -> None:
        self.phase = phase
        if self.swell.value > 0:
            self.update()

    def _value_at(self, x: float) -> int:
        part = min(1.0, max(0.0, (x - self.EDGE) / max(1, self.width() - 2 * self.EDGE)))
        return round(self.minimum() + part * (self.maximum() - self.minimum()))

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.over.to(1.0, 160, movement=True)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        if not self.isSliderDown():
            self.over.to(0.0, 220, movement=True)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        at = self._value_at(event.position().x())
        if self.isSliderDown():
            self.setValue(at)
        words = self.tell(at) if self.tell is not None and self.isEnabled() else ""
        if words:
            QToolTip.showText(self.mapToGlobal(QPointF(event.position().x() - 14, -38).toPoint()), words, self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self.setSliderDown(False)
            if not self.underMouse():
                self.over.to(0.0, 220, movement=True)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        k, y = self.over.value if self.isEnabled() else 0.0, self.height() / 2
        thick, width = (4 + 2 * k) * self.scale, self.width() - 2 * self.EDGE
        x = self.EDGE + width * (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
        p.setBrush(QColor(255, 255, 255, 40))
        begin = x if self.swell.value * (1 - k) > 0.02 else 0.0  # the wave has nothing straight behind it
        p.drawRoundedRect(QRectF(begin, y - thick / 2, self.width() - begin, thick), thick / 2, thick / 2)
        accent = QColor(self.accent)
        if not self.isEnabled():
            accent.setAlpha(110)
        high = 2.6 * self.swell.value * (1 - k)  # under the mouse it lies still, to be aimed at
        if high > 0.05 and x > 8:
            line, at = QPainterPath(), 2.0
            line.moveTo(at, y)
            while at < x:
                at = min(x, at + 3)
                near = min(1.0, at / 24, (x - at) / 18)  # calm at its beginning and at the knob
                line.lineTo(at, y + math.sin(at / 5.2 - self.phase) * high * max(0.0, near))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(accent, thick - 0.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(line)
            p.setPen(Qt.NoPen)
            p.setBrush(accent)
        else:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(0, y - thick / 2, x, thick), thick / 2, thick / 2)
        if k > 0 or self.hasFocus():
            halo = QColor(accent)
            halo.setAlpha(round(70 * max(k, float(self.hasFocus()))))
            p.setBrush(halo)
            p.drawEllipse(QPointF(x, y), 9 * self.scale, 9 * self.scale)
            p.setBrush(accent)
        knob = (6.0 + 1.5 * k * self.isSliderDown()) * self.scale
        p.drawEllipse(QPointF(x, y), knob, knob)


class TabLine(QWidget):
    """The thin line under the tabs with the accent's piece under the open one; it stretches over to the next."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(3)
        self.accent, self.button = grey("TEXT"), None
        self.left, self.right = (Track(self, 0.0, lambda _: self.update()) for _ in range(2))

    def go(self, button: QAbstractButton, animate: bool = True) -> None:
        self.button = button
        left, right = float(button.x()), float(button.x() + button.width())
        if not animate or self.right.value <= self.left.value:
            self.left.snap(left)
            self.right.snap(right)
            return
        ahead = left > self.left.value
        self.left.to(left, 340 if ahead else 200, movement=True, curve=SETTLE)
        self.right.to(right, 200 if ahead else 340, movement=True, curve=SETTLE)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.button is not None:
            self.go(self.button, animate=False)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(QRectF(0, 2, self.width(), 1), grey("EDGE"))
        p.setPen(Qt.NoPen)
        p.setBrush(self.accent)
        p.drawRoundedRect(QRectF(self.left.value, 0, max(0.0, self.right.value - self.left.value), 3), 1.5, 1.5)


class LyricsView(QWidget):
    """The words of the song. The line that is sung stands a third from the top, bright and a little larger, and the text moves
    up under it; a click on a line takes the music there. Without times the text is only there to read and to scroll."""

    seek = Signal(float)
    find = Signal()
    larger = Signal()  # the button in the corner: the words on the whole screen

    SIDE, SPACE, SCALE = 20, 13, 1.07
    FREE_S = 4.0  # after the user's own scrolling it stays where they left it this long
    FLOW, MOVE, LATER = 900, 570, 55  # ms: the whole climb, the climb of one line, how much later the next one starts

    def __init__(self, size: int = 19, corner: bool = True) -> None:
        """`size`: the height of the timed lines in pixels, everything else follows it. `corner`: with the button there."""
        super().__init__()
        self.size_, self.accent = size, grey("TEXT")
        self.SIDE, self.SPACE = round(20 * size / 19), round(13 * size / 19)
        self.said = ("", "", "")  # what stands there instead of the words
        self.words: Lyrics | None = None
        self.line = self.before = self.hover = -1
        self.second, self._free = 0.0, 0.0
        self._boxes: list[QRectF] = []
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(T("Текст песни", "Lyrics"))
        self.way = Track(self, 0.0, lambda _: self.update())  # how far the text has moved up
        self.turn = Track(self, 1.0, lambda _: self.update())  # the brightness goes from the old line to the new one
        self.climb, self._from = Track(self, 1.0, lambda _: self.update()), 0.0  # the lines go up one after another
        self.levels: list[float] | None = None  # the sound itself, shown where a song has no words
        self.second_accent = grey("TEXT")
        box = QVBoxLayout(self)
        box.setContentsMargins(40, 16, 40, 16)
        box.setSpacing(10)
        box.addStretch(1)
        self.title, self.note, self.button = QLabel(), QLabel(), QPushButton()
        self.title.setObjectName("lyricsTitle")
        self.note.setObjectName("sub")
        self.corner = None
        if corner:
            self.corner = IconButton(chr(0xE740), T("Текст на весь экран", "Full-screen lyrics"), 30)
            self.corner.setParent(self)
            self.corner.clicked.connect(self.larger)
        self.button.setProperty("fill", True)
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.clicked.connect(self.find)
        for label in (self.title, self.note):
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            box.addWidget(label)
        box.addWidget(self.button, 0, Qt.AlignCenter)
        box.addStretch(1)
        self.tell("", "")

    def set_size(self, size: int) -> None:
        self.size_ = size
        self.SIDE, self.SPACE = round(20 * size / 19), round(13 * size / 19)
        self._measure()
        self.update()

    # ---------------------------------------------------------------- what it shows

    def tell(self, title: str, note: str, button: str = "") -> None:
        """No words of a song: why, and what can be done."""
        changed = title != self.title.text()
        self.words, self._boxes, self.said = None, [], (title, note, button)
        self.title.setText(title)
        self.note.setText(note)
        self.button.setText(button)
        for part, shown in ((self.title, title), (self.note, note), (self.button, button)):
            part.setVisible(bool(shown))
        if changed and title:
            reveal(self.title)
        self.update()

    def show_words(self, words: Lyrics) -> None:
        self.tell("", "")
        self.words, self.line, self.before, self._free = words, -1, -1, 0.0
        self._measure()
        self.way.snap(0.0)
        self.update()

    def set_second(self, second: float) -> None:
        """Where the music is."""
        if self.words is None or not self.words.timed:
            return
        self.second = second
        line = self.words.at(second)
        if line != self.line:
            self.before, self.line = self.line, line
            self.turn.snap(0.0)
            self.turn.to(1.0, 420)
            if line >= 0:
                self.setAccessibleDescription(self.words.lines[line][1])
            self._follow()
        elif self._free and time.monotonic() > self._free:
            self._follow()
        elif line >= 0 and not self.words.lines[line][1]:
            self.update()  # the dots of a pause fill up

    def _follow(self) -> None:
        if time.monotonic() < self._free:
            return
        self._free = 0.0
        if self._boxes:
            to = self._held(self._boxes[max(0, self.line)].center().y() - self.height() * 0.36)
            if abs(to - self.way.target) < 0.5:
                return
            self._from = self._at(self.line)
            self.way.snap(to)
            self.climb.snap(0.0)
            self.climb.to(1.0, self.FLOW, movement=True, curve=LINEAR)

    def _at(self, i: int) -> float:
        """How far this line has moved up: those further down follow a little later, like beads on a string."""
        t = self.climb.value
        if t >= 1.0:
            return self.way.value
        part = min(1.0, max(0.0, (t * self.FLOW - self.LATER * min(6, max(0, i - self.line))) / self.MOVE))
        return self._from + (self.way.value - self._from) * SETTLE.valueForProgress(part)

    def set_levels(self, levels: list[float] | None) -> None:
        if levels is not None or self.levels is not None:
            self.levels = levels
            if self.words is None:
                self.update(0, round(self.height() * 0.6), self.width(), round(self.height() * 0.4) + 1)

    def _held(self, way: float) -> float:
        timed = self.words is not None and self.words.timed
        end = self._boxes[-1].bottom() - self.height() * (0.5 if timed else 0.9) if self._boxes else 0.0
        return max(0.0, min(way, max(0.0, end)))

    def _face(self) -> QFont:
        timed = self.words is not None and self.words.timed
        font = QFont("Segoe UI Variable Display" if timed else "Segoe UI")
        font.setPixelSize(self.size_ if timed else round(self.size_ * 0.79))
        font.setWeight(QFont.DemiBold if timed else QFont.Normal)
        return font

    def _measure(self) -> None:
        self._boxes = []
        if self.words is None:
            return
        timed, metrics, y, part = self.words.timed, QFontMetrics(self._face()), self.size_ * 0.95, self.size_ / 19
        wide = round((self.width() - 2 * self.SIDE - (26 if self.corner is not None else 0)) / self.SCALE)
        for _t, text in self.words.lines:
            height = metrics.boundingRect(QRect(0, 0, wide, 10000), Qt.TextWordWrap, text).height() if text else (14 if timed else 6) * part
            self._boxes.append(QRectF(self.SIDE, y, wide, height))
            y += height + (self.SPACE if timed else 5 * part)

    # ---------------------------------------------------------------- mouse and keys

    def _line_at(self, y: float) -> int:
        y += self.way.value
        return next((i for i, box in enumerate(self._boxes) if box.top() - 6 <= y <= box.bottom() + 6), -1)

    def _roll(self, by: float) -> None:
        if self._boxes:
            self._free = time.monotonic() + self.FREE_S
            self.climb.snap(1.0)
            self.way.to(self._held(self.way.target + by), 200, movement=True)

    def wheelEvent(self, event) -> None:  # noqa: N802
        self._roll(-event.angleDelta().y() * 0.7)
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = {Qt.Key_Down: 60, Qt.Key_Up: -60, Qt.Key_PageDown: 200, Qt.Key_PageUp: -200}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self._roll(step)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        at = self._line_at(event.position().y()) if self.words is not None and self.words.timed else -1
        if at != self.hover:
            self.hover = at
            self.setCursor(Qt.PointingHandCursor if at >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.hover = -1
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()  # not a drag of the player
        if event.button() == Qt.LeftButton and self.words is not None and self.words.timed:
            at = self._line_at(event.position().y())
            if at >= 0:
                self._free = 0.0
                self.seek.emit(self.words.lines[at][0])

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._measure()
        if self._boxes and self.words.timed and not self._free:
            self.way.snap(self._held(self._boxes[max(0, self.line)].center().y() - self.height() * 0.36))
        if self.corner is not None:
            self.corner.move(self.width() - self.corner.width() - 6, 4)

    # ---------------------------------------------------------------- the picture

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.words is None:
            if self.levels:
                p = QPainter(self)
                p.setRenderHint(QPainter.Antialiasing)
                high = self.height() * 0.3
                sound_bars(p, QRectF(self.SIDE * 2, self.height() - high - 8, self.width() - self.SIDE * 4, high), self.levels, self.accent, self.second_accent)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self._face())
        timed, k = self.words.timed, self.turn.value
        text_ink, quiet = grey("TEXT"), readable(grey("DIM"), ratio=4.5)
        # the line sung now in her colour, the ones gone by fainter but still readable (3:1), never pale on the grey
        bright, past = readable(self.accent, ratio=4.5), readable(mix(grey("BG"), quiet, 0.55), ratio=3.0)
        larger = (self.SCALE - 1) if duration(260, True) else 0.0
        reach = 34 * self.size_ / 19  # the text comes out of nothing and goes into nothing at the edges
        part = self.size_ / 19
        for i, ((start, text), box) in enumerate(zip(self.words.lines, self._boxes)):
            y = box.top() - self._at(i)
            if y > self.height() or y + box.height() < 0:
                continue
            heat = (k if i == self.line else 1 - k if i == self.before else 0.0) if timed else 0.0
            ink = mix(text_ink if not timed else past if i < self.line else quiet, bright, heat)
            if i == self.hover:
                ink = mix(ink, text_ink, 0.6)
            row = min(box.height(), self.size_ * 1.4) / 2  # of a line of several rows, the one that is nearer to the edge
            p.save()
            p.setOpacity(min(1.0, max(0.0, min(y + box.height() - row, self.height() - y - row) / reach)))
            p.translate(box.left(), y + box.height() / 2)
            p.scale(1 + larger * heat, 1 + larger * heat)
            if text:
                p.setPen(ink)
                if larger and i == self.line and 0.0 < k < 1.0:  # the light runs along the words
                    long = min(box.width(), p.fontMetrics().horizontalAdvance(text))
                    run, edge = QLinearGradient(0, 0, long, 0), k * 1.4
                    run.setColorAt(0.0, bright)
                    run.setColorAt(min(1.0, max(0.0, edge - 0.4)), bright)
                    run.setColorAt(min(1.0, edge), quiet)
                    run.setColorAt(1.0, quiet if edge < 1 else mix(bright, quiet, (1.4 - edge) / 0.4))
                    p.setPen(QPen(run, 1))
                p.drawText(QRectF(0, -box.height() / 2, box.width(), box.height() + 4), int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), text)
            elif timed:  # a pause in the singing: three dots, filled as it goes by
                after = self.words.lines[i + 1][0] if i + 1 < len(self.words.lines) else start + 6
                gone = (self.second - start) / max(0.1, after - start) if i == self.line else 0.0
                p.setPen(Qt.NoPen)
                for n in range(3):
                    p.setBrush(mix(past, bright, gone * 3 - n))
                    p.drawEllipse(QPointF((5 + n * 15) * part, 0), 3.5 * part, 3.5 * part)
            p.restore()
        if self.hasFocus() and self.corner is not None:  # on the whole screen there is nothing to tell it from
            p.setOpacity(1.0)
            p.setPen(QPen(self.accent, 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)


def sound_bars(p: QPainter, box: QRectF, levels: list[float], first: QColor, second: QColor, alpha: int = 170) -> None:
    """The sound as bars from its low notes in the middle to its high ones at both sides."""
    both = [*reversed(levels), *levels]
    step = box.width() / len(both)
    wide = step * 0.5
    ink = QLinearGradient(box.topLeft(), box.bottomLeft())
    for at, colour in ((0.0, second), (1.0, first)):
        tone = QColor(colour)
        tone.setAlpha(alpha)
        ink.setColorAt(at, tone)
    p.setPen(Qt.NoPen)
    p.setBrush(ink)
    for i, level in enumerate(both):
        high = max(wide, box.height() * min(1.0, level))
        p.drawRoundedRect(QRectF(box.left() + i * step + (step - wide) / 2, box.bottom() - high, wide, high), wide / 2, wide / 2)


class SungLine(QWidget):
    """The line that is sung now, alone under the buttons of the small player. A click opens all the words."""

    scale = 1.0  # the size of the whole player

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(T("Открыть текст", "Open the lyrics"))
        self.setAccessibleName(T("Строка песни", "The line that is sung"))
        self.accent, self.text, self.before, self.over = grey("TEXT"), "", "", False
        self.turn = Track(self, 1.0, lambda _: self.update())

    def say(self, text: str) -> None:
        if text != self.text:
            self.before, self.text = self.text, text
            self.setAccessibleDescription(text)
            self.turn.snap(0.0)
            self.turn.to(1.0, 240, curve=SETTLE)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.over = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.over = False
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if event.button() == Qt.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bright = grey("TEXT") if self.over else readable(self.accent, ratio=4.5)
        halo = ground()
        halo.setAlpha(150)
        k, moves = self.turn.value, bool(duration(240, True))
        for text, seen, way in ((self.before, 1 - k, -k), (self.text, k, 1 - k)):
            if seen <= 0:
                continue
            p.setOpacity(seen)
            p.save()
            p.translate(0, way * 12 * moves)
            if text:
                font = QFont("Segoe UI Variable Text")
                font.setWeight(QFont.DemiBold)
                for size in (15, 14, 13, 12):  # a long line is written smaller before it is cut
                    font.setPixelSize(round(size * self.scale))
                    if QFontMetrics(font).horizontalAdvance(text) <= self.width():
                        break
                p.setFont(font)
                shown = QFontMetrics(font).elidedText(text, Qt.ElideRight, self.width())
                p.setPen(halo)  # a soft light rim: the words stay clear over any cover's light or gradient
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    p.drawText(QRectF(self.rect()).translated(dx, dy), Qt.AlignCenter, shown)
                p.setPen(bright)
                p.drawText(QRectF(self.rect()), Qt.AlignCenter, shown)
            else:  # nobody sings
                p.setPen(Qt.NoPen)
                p.setBrush(mix(grey("BG"), bright, 0.5))
                for n in (-1, 0, 1):
                    p.drawEllipse(QPointF(self.width() / 2 + n * 13, self.height() / 2), 2.6, 2.6)
            p.restore()


class Snow:
    """What the covers of the show's soundtrack are made of: the album's light from one side, and slowly falling specks."""

    def __init__(self) -> None:
        self._key, self._picture = None, QPixmap()
        self._flakes_key, self._flakes = None, []

    def light(self, p: QPainter, size, ratio: float, first: QColor, second: QColor, strength: float) -> None:
        if strength <= 0:
            return
        key = (size.width(), size.height(), ratio, first.rgba(), second.rgba())
        if key != self._key:
            self._key = key
            self._picture = QPixmap(round(size.width() * ratio), round(size.height() * ratio))
            self._picture.setDevicePixelRatio(ratio)
            self._picture.fill(Qt.transparent)
            q = QPainter(self._picture)
            wide, high = size.width(), size.height()
            for colour, x, y, round_, alpha in ((first, 1.0, 0.06, 1.0, 105), (second, 0.0, 1.05, 0.75, 46)):
                light = QRadialGradient(wide * x, high * y, max(wide, high * 0.9) * round_)
                for at, part in ((0.0, 1.0), (0.4, 0.46), (0.75, 0.14), (1.0, 0.0)):
                    tone = QColor(colour)
                    tone.setAlpha(round(alpha * part))
                    light.setColorAt(at, tone)
                q.fillRect(QRectF(0, 0, wide, high), light)
            q.end()
        was = p.opacity()
        p.setOpacity(was * strength)
        p.drawPixmap(0, 0, self._picture)
        p.setOpacity(was)

    def spots(self, wide: float, high: float, first: QColor, moment: float, specks: float = 1.0) -> list[tuple[float, float, float, QColor]]:
        """(x, y, radius, colour) of the specks at this moment; they fall slowly and sway a little."""
        key = (wide, high, first.rgba(), specks)
        if key != self._flakes_key:
            self._flakes_key, rng = key, random.Random(81)
            self._flakes = []
            for _ in range(min(70, round(wide * high / 4200 * specks))):
                colour = mix(first, QColor("#ffffff"), rng.uniform(0.4, 0.9))
                dot = rng.choice((0.7, 0.9, 1.1, 1.4, 1.9)) * max(1.0, wide / 1100)
                colour.setAlpha(rng.randint(30, 115))
                self._flakes.append((rng.uniform(0, wide), rng.uniform(0, high), dot, colour, rng.uniform(4, 11) * dot, rng.uniform(0, 6.3)))
        return [(x + math.sin(moment * 0.5 + sway) * 5, (y + speed * moment) % (high + 8) - 4, dot, colour)
                for x, y, dot, colour, speed, sway in self._flakes]

    @staticmethod
    def fall(p: QPainter, spots, strength: float = 1.0) -> None:
        was = p.opacity()
        p.setOpacity(was * strength)
        p.setPen(Qt.NoPen)
        for x, y, dot, colour in spots:
            p.setBrush(colour)
            p.drawEllipse(QPointF(x, y), dot, dot)
        p.setOpacity(was)

    @staticmethod
    def region(*many) -> QRegion:
        """Only these small squares are painted again."""
        out = QRegion()
        for spots in many:
            for x, y, dot, _colour in spots:
                reach = math.ceil(dot) + 1
                out += QRect(int(x) - reach, int(y) - reach, 2 * reach + 2, 2 * reach + 2)
        return out


class Flight(QWidget):
    """The cover on its way from the small player to its place on the whole screen."""

    def __init__(self, cover: Cover, start: QRectF) -> None:
        super().__init__(cover.window())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.cover, self.start = cover, start
        self.picture = QPixmap(cover.grab())
        self.setGeometry(cover.window().rect())
        self.track = Track(self, 0.0, self._step)
        self.show()
        self.raise_()
        cover.setGraphicsEffect(gone := QGraphicsOpacityEffect(cover))
        gone.setOpacity(0.0)
        self.track.to(1.0, 520, movement=True, curve=SETTLE)

    def _step(self, value: float) -> None:
        if value >= 1.0:
            self.cover.setGraphicsEffect(None)
            self.hide()
            self.deleteLater()
        else:
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        end = QRectF(QRect(self.cover.mapTo(self.window(), QPointF(0, 0).toPoint()), self.cover.size()))
        k = self.track.value
        p.drawPixmap(QRectF(*(x + (y - x) * k for x, y in zip(self.start.getRect(), end.getRect()))), self.picture, QRectF(self.picture.rect()))


class Karaoke(QWidget):
    """The player on the whole screen: the song's light, its name above, its words (or its sound) in the middle, the buttons
    below. It only shows; the player fills it and does what its buttons say. After a moment without the mouse only the song
    is left. Escape, F11 or the cross closes it: `closed` comes at once, the picture fades after it."""

    closed = Signal()
    CALM_MS, STRIP = 2800, 150

    def __init__(self, glyphs: dict[str, str]) -> None:
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(T("DroneDesk — текст песни", "DroneDesk — lyrics"))
        self.accent, self.second = grey("TEXT"), grey("TEXT")
        self.light = 0.0  # how much of the song's light there is
        self.snowing = self.playing = self._left = False
        self.image: QImage | None = None
        self.levels: list[float] | None = None
        self.spots: list = []
        self._back, self._snow = QPixmap(), Snow()
        self.fade = Track(self, 1.0, self.setWindowOpacity)
        self.fade.animation.finished.connect(lambda: self.close() if self._left else None)
        root = QVBoxLayout(self)
        root.setContentsMargins(64, 44, 64, 34)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(22)
        self.cover = Cover(112)
        names = QVBoxLayout()
        names.setSpacing(2)
        self.title, self.sub = Words(), Words()
        self.title.setObjectName("karaokeTitle")
        self.sub.setObjectName("karaokeSub")
        names.addStretch(1)
        names.addWidget(self.title)
        names.addWidget(self.sub)
        names.addStretch(1)
        self.cross = IconButton(chr(0xE711), T("Закрыть (Esc)", "Close (Esc)"), 44)
        self.cross.clicked.connect(self.leave)
        top.addWidget(self.cover)
        top.addLayout(names, 1)
        top.addWidget(self.cross, 0, Qt.AlignTop)
        root.addLayout(top)
        self.lyrics = LyricsView(size=44, corner=False)
        root.addWidget(self.lyrics, 1)

        self.deck = QWidget()  # everything that is pressed
        stay = self.deck.sizePolicy()
        stay.setRetainSizeWhenHidden(True)
        self.deck.setSizePolicy(stay)
        deck = QVBoxLayout(self.deck)
        deck.setContentsMargins(0, 0, 0, 0)
        deck.setSpacing(6)
        line = QHBoxLayout()
        line.setSpacing(14)
        self.t_pos, self.t_end, self.progress = QLabel("0:00"), QLabel("0:00"), Glide()
        self.progress.setRange(0, 1000)
        self.progress.setAccessibleName(T("Позиция в треке", "Track position"))
        for part in (self.t_pos, self.t_end):
            part.setObjectName("time")
        line.addStretch(2)
        line.addWidget(self.t_pos)
        line.addWidget(self.progress, 6)
        line.addWidget(self.t_end)
        line.addStretch(2)
        deck.addLayout(line)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.shuffle = IconButton(glyphs["shuffle"], T("Перемешать", "Shuffle"), 38, kick="right")
        self.prev = IconButton(glyphs["prev"], T("Предыдущий", "Previous"), 42, kick="left")
        self.play = IconButton(glyphs["play"], T("Пауза / играть", "Play or pause"), 64, big=True)
        self.next = IconButton(glyphs["next"], T("Следующий", "Next"), 42, kick="right")
        self.repeat = IconButton(glyphs["repeat"], T("Повтор", "Repeat"), 38, kick="spin")
        row.addStretch(1)
        for button in (self.shuffle, self.prev, self.play, self.next, self.repeat):
            row.addWidget(button, 0, Qt.AlignVCenter)
        row.addStretch(1)
        deck.addLayout(row)
        root.addWidget(self.deck)
        self._thin = QGraphicsOpacityEffect(self.deck)
        self.deck.setGraphicsEffect(self._thin)
        self._thin.setEnabled(False)
        self.calm = Track(self, 0.0, self._calmed)
        self._quiet = QTimer(self, singleShot=True, interval=self.CALM_MS, timeout=self._rest)
        for part in (self, *self.findChildren(QWidget)):
            part.setMouseTracking(True)
            if part is not self:
                part.installEventFilter(self)

    # ---------------------------------------------------------------- what it wears and shows

    def dress(self, accent: QColor, second: QColor, light: float, snowing: bool, sheet: str) -> None:
        self.accent, self.second, self.light, self.snowing = QColor(accent), QColor(second), light, snowing
        self.setStyleSheet(sheet + f"""
            QLabel#karaokeTitle {{ font-size: 32px; font-weight: 600; }}
            QLabel#karaokeSub {{ color: {design.DIM}; font-size: 18px; }}
            QLabel#lyricsTitle {{ font-size: 30px; }}
            QLabel#sub {{ font-size: 18px; }}
            QLabel#time {{ font-size: 15px; }}""")
        for part in (self.lyrics, self.cross, self.shuffle, self.prev, self.play, self.next, self.repeat, self.progress):
            part.accent = QColor(accent)
            part.update()
        self.lyrics.second_accent = QColor(second)
        self.cover.recolour(accent)
        self._back = QPixmap()
        self.update()

    def set_image(self, image: QImage | None, way: int = 0) -> None:
        self.cover.set_image(image, way)
        if image is not self.image:
            self.image, self._back = image, QPixmap()
            self.update()

    def show_on(self, screen, start: QRect | None = None) -> None:
        """`start`: where the cover is now on the screen; it flies from there."""
        area = screen.geometry()
        self.setGeometry(area)
        size = max(26, min(64, round(area.height() / 19)))
        self.lyrics.set_size(size)
        if duration(260):
            self.setWindowOpacity(0.0)
        self.showFullScreen()
        self.activateWindow()
        self.lyrics.setFocus()
        self.fade.value = self.fade.target = 0.0
        self.fade.to(1.0, 260)
        if start is not None and duration(520, True):
            self.layout().activate()
            Flight(self.cover, QRectF(start.translated(-self.geometry().topLeft())))
        self._quiet.start()

    def step(self, moment: float, pulse: float, levels: list[float] | None) -> None:
        """One frame of the music: the specks, the beat, the sound along the lower edge."""
        self.play.set_pulse(pulse)
        self.cover.set_pulse(pulse)
        self.progress.drift(moment * 5)
        if self.snowing:
            before, self.spots = self.spots, self._snow.spots(self.width(), self.height(), self.accent, moment, 0.16)
            self.update(Snow.region(before, self.spots))
        if levels is not None or self.levels is not None:
            self.levels = levels
            self.update(0, self.height() - self.STRIP, self.width(), self.STRIP)

    # ---------------------------------------------------------------- calm and closing

    def set_playing(self, on: bool) -> None:
        self.playing = on
        self.progress.flow(on)
        self._wake()

    def _wake(self) -> None:
        if self.calm.target:
            self.unsetCursor()
            self.deck.show()
            self.calm.to(0.0, 180)
        self._quiet.start()

    def _rest(self) -> None:
        if self.playing and not self.deck.underMouse() and not self.cross.underMouse() and not self.progress.isSliderDown():
            self.setCursor(Qt.BlankCursor)
            self.calm.to(1.0, 700)

    def _calmed(self, value: float) -> None:
        self._thin.setEnabled(0.0 < value < 1.0)
        self._thin.setOpacity(1.0 - value)
        self.deck.setVisible(value < 1.0)
        self.cross.setVisible(value < 1.0)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.MouseMove, QEvent.Wheel, QEvent.MouseButtonPress):
            self._wake()
        return super().eventFilter(obj, event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._wake()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Escape, Qt.Key_F11):
            self.leave()
            return
        self._wake()
        if event.key() == Qt.Key_Space:
            self.play.click()
        elif event.key() in (Qt.Key_Left, Qt.Key_Right):
            (self.prev if event.key() == Qt.Key_Left else self.next).click()
        else:
            super().keyPressEvent(event)

    def leave(self) -> None:
        if self._left:
            return
        self._left = True
        self._quiet.stop()
        self.closed.emit()
        if self.isVisible() and duration(240):
            self.fade.to(0.0, 240)
        else:
            self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        super().closeEvent(event)
        if not self._left:  # Alt+F4
            self._left = True
            self._quiet.stop()
            self.closed.emit()

    # ---------------------------------------------------------------- the picture

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._back = QPixmap()

    def _background(self) -> QPixmap:
        if self._back.isNull():
            ratio = self.devicePixelRatioF()
            self._back = QPixmap(self.size() * ratio)
            self._back.setDevicePixelRatio(ratio)
            self._back.fill(grey("BG"))
            p = QPainter(self._back)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            if self.image is not None and not self.snowing:
                far = self.image.scaled(9, 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)  # so small that only its colours are left
                far = far.scaled(160, 90, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                p.setOpacity(0.22)
                p.drawImage(QRectF(self.rect()), far)
                p.setOpacity(1.0)
            Snow().light(p, self.size(), ratio, self.accent, self.second, 0.85 * self.light)
            p.end()
        return self._back

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.drawPixmap(0, 0, self._background())
        p.setRenderHint(QPainter.Antialiasing)
        if self.snowing:
            if not self.spots:
                self.spots = self._snow.spots(self.width(), self.height(), self.accent, 0.0, 0.16)
            Snow.fall(p, self.spots)
        if self.levels:
            strip = QRectF(0, self.height() - self.STRIP, self.width(), self.STRIP)
            sound_bars(p, strip.adjusted(10, 30, -10, 4), self.levels, self.accent, self.second, 60)


class Morph(QWidget):
    """While the player turns from one shape into another this picture stands in its place: the player itself is at once what it
    has to become, so nothing waits for the movement and a command in the middle of it is simply the next one."""

    SPAN = 340

    def __init__(self, player: QWidget) -> None:
        super().__init__(player, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.player, self.accent = player, grey("TEXT")
        self.old = self.new = (QPixmap(), QRectF(), 18.0)
        self.track = Track(self, 1.0, self._step)

    def play(self, old: tuple[QPixmap, QRect, float], new: tuple[QPixmap, QRect, float], accent: QColor) -> None:
        """(the picture, the window's place on the screen, how round its corners are) before and after. An empty picture fades."""
        area = old[1].united(new[1])
        self.old, self.new = ((picture, QRectF(place.translated(-area.topLeft())), corner) for picture, place, corner in (old, new))
        self.accent = QColor(accent)
        self.track.animation.stop()
        self.track.value = self.track.target = 0.0
        self.setGeometry(area)
        self.show()
        self.repaint()
        self.player.setWindowOpacity(0.0)
        self.track.to(1.0, self.SPAN, movement=True, curve=SETTLE)

    def stop(self) -> None:
        self.track.snap(1.0)

    def _step(self, value: float) -> None:
        if value >= 1.0:
            self.player.setWindowOpacity(1.0)
            self.hide()
            self.old = self.new = (QPixmap(), QRectF(), 18.0)
        else:
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        (before, a, ra), (after, b, rb), k = self.old, self.new, self.track.value
        if b.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        whole = 1 - k if after.isNull() else min(1.0, k * 2) if before.isNull() else 1.0
        p.setOpacity(whole)
        box = QRectF(*(x + (y - x) * k for x, y in zip(a.getRect(), b.getRect()))).adjusted(4, 4, -4, -4)
        corner = min(ra + (rb - ra) * k, box.height() / 2)
        shape, inside = QPainterPath(), QPainterPath()
        shape.addRoundedRect(box, corner, corner)
        inside.addRoundedRect(box.adjusted(1.5, 1.5, -1.5, -1.5), corner, corner)
        p.fillPath(shape, grey("BG"))
        p.save()
        p.setClipPath(inside)
        for picture, part in ((before, 1.0 if after.isNull() else 1 - k * 1.7), (after, 1.0 if before.isNull() else (k - 0.15) / 0.6)):
            if part > 0 and not picture.isNull():
                p.setOpacity(whole * min(1.0, part))
                p.drawPixmap(box.topLeft() - QPointF(4, 4), picture)
        p.restore()
        p.setOpacity(whole)
        p.setPen(QPen(self.accent, 2))
        p.drawPath(shape)
