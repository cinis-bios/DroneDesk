"""The startup intro: initialisation, the DRONEDESK name, "SELECT YOUR DRONE", her step forward, the flight home.

A frameless, always-on-top, per-pixel transparent window covers the screen; Windows composites it over the
wallpaper and the open windows, so nothing behind it is faked with a screenshot. A dark veil and the band behind the
title make it readable on any wallpaper. The veil is never fully transparent, on purpose: on Windows a fully
transparent pixel lets the click through to the desktop, and during the intro a click should mean "choose", not
"click whatever was underneath".

One clock drives everything (`_t`, seconds since the start). Stages:
    1  0.0-0.9  initialisation: the screen dims, a thin line fills, a caption and a counter
    2  0.9-2.9  the name: the letters of DRONEDESK arrive one by one (red and violet copies converge), two short
                breaks of the picture at fixed moments (GLITCHES), a clean hold, the name lifts away
    3  2.9-     the choice: the cards come in one after another and stay; the one under the pointer or the keys
                rises smoothly and takes her colour (repainted 30 times a second once nothing moves)
    4           after a choice: the others fade, she moves to the middle of the screen in her own manner, a ring of
                her colour opens behind her, her name stands under her. `activating` is sent at the first moment, so
                the application loads her and says her greeting meanwhile
    5           the veil lifts and she flies to the very place where the desktop avatar draws her (`set_target`);
                the window closes and the real avatar is shown in the same pixels
The only randomness is inside the two glitch moments, seeded by the frame-time bucket (30 a second): no strobe.

The short intro (`short=True`, every later start): stages 1-2 at almost double speed, no choice, then the current
drone appears in the middle and flies home. About 2.7 seconds; any key or click ends it at once.

Keys: Space/Enter during the title skips to the selection; arrows choose, Enter confirms, Esc closes without a change;
after the choice any key or click cuts the flight short. Reduced motion goes straight to the selection and leaves out
the glitch, the ring and her own manner of arriving.
"""

from __future__ import annotations

import logging
import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QWidget

from ..avatar.rig import Rig
from ..i18n import T
from ..media.theme import accent_for

log = logging.getLogger("nori.intro")

TITLE = "DRONEDESK"
WHITE, RED, VIOLET = QColor("#f4f1ff"), QColor("#ff3b5c"), QColor("#a96bff")
INK = QColor(8, 6, 14)
INIT_END, REVEAL_END, HOLD_END, D_END = 0.9, 1.75, 2.6, 2.9
GLITCHES = ((1.98, 2.08, 7.0, 26.0), (2.24, 2.30, 4.0, 14.0))  # (from, to, colour split px, sideways shift px at 1920 wide)
CARD_STAGGER = 0.07
OTHERS_OUT, STEP_OUT, FLY_AT, F_LENGTH = 0.3, 0.85, 1.55, 2.25  # after the choice: seconds from the confirmation
SHORT_SPEED, SHORT_FLY_AT, SHORT_LENGTH = 1.8, 0.55, 1.15
FRAME_MS, IDLE_MS = 16, 33
HANDOVER_MS = 120  # how long the last frame stays after the avatar was asked to show itself
FONT_FAMILIES = ("Futura MdCn BT", "Bahnschrift", "Arial Narrow", "Arial")  # Latin: the title and the names
TEXT_FAMILIES = ("Bahnschrift", "Segoe UI", "Arial")  # Cyrillic: Futura MdCn BT has no Cyrillic letters
LATIN_NAMES = {"uzi": "UZI", "v": "V", "n": "N", "j": "J", "cyn": "CYN", "nori": "NORI"}


class Intro(QWidget):
    activating = Signal(str)  # character id: the choice is made, she is stepping out (not sent by the short intro)
    chosen = Signal(str)  # character id: the intro is over
    closed_without_choice = Signal()

    def __init__(self, characters, rigs: dict[str, Rig | None], current_id: str, reduced: bool = False,
                 credit: str = "", skip_title: bool = False, short: bool = False) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        screen = QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry() if screen else QRectF(0, 0, 1280, 720).toRect())
        self.characters = list(characters)
        self.credit = credit
        self.reduced = reduced
        self.short = short
        self.art: dict[str, QImage | None] = {}
        self._offsets: dict[str, tuple[int, int]] = {}  # where the trimmed figure sits on her rig's canvas
        for c in self.characters:
            figure = self._figure_on_canvas(rigs.get(c.id))
            self.art[c.id] = figure[0] if figure else None
            if figure:
                self._offsets[c.id] = (figure[1], figure[2])
        ids = [c.id for c in self.characters]
        self.index = ids.index(current_id) if current_id in ids else 0
        self.hover = -1
        self._lift = [0.0] * len(self.characters)  # how far each card has risen, 0..1 (eased every frame)
        self._done = False
        self._confirm_at: float | None = None
        self._target: tuple[QPointF, float] | None = None
        self._leave_len = SHORT_LENGTH if short else F_LENGTH
        self._fly_at = SHORT_FLY_AT if short else FLY_AT
        self._start = time.perf_counter() - (D_END if ((reduced or skip_title) and not short) else 0.0)
        self._last_paint = 0.0
        self._frames, self._frame_sum, self._frame_worst = 0, 0.0, 0.0
        self._font_family = next((f for f in FONT_FAMILIES if QFont(f).exactMatch()), "Arial")
        self._text_family = next((f for f in TEXT_FAMILIES if QFont(f).exactMatch()), "Arial")
        self._title_images: dict[str, QImage] = {}
        self._letters: list[tuple[float, float]] = []
        self._scan = self._scanline_brush()
        self._timer = QTimer(self, interval=FRAME_MS, timeout=self.update)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.start()

    # ------------------------------------------------------------------ assets

    @staticmethod
    def _figure_on_canvas(rig: Rig | None) -> tuple[QImage, int, int] | None:
        """The whole character in its idle look as one picture, and where its corner is on the rig's canvas."""
        if rig is None:
            return None
        image = QImage(rig.width, rig.height, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for placed in rig.compose("idle"):
            p.drawImage(placed.piece.x, placed.piece.y, QImage(str(rig.folder / placed.piece.file)))
        p.end()
        from ..avatar.importer import _trim  # the empty margin around the figure would only make it smaller on the card

        trimmed = _trim(image)
        image, x, y = trimmed if trimmed else (image, 0, 0)
        return Intro._above_desk(image), x, y

    @staticmethod
    def _figure(rig: Rig | None) -> QImage | None:
        """The whole character in its idle look, as one picture (None: no art, e.g. Nori)."""
        figure = Intro._figure_on_canvas(rig)
        return figure[0] if figure else None

    @staticmethod
    def _above_desk(image: QImage) -> QImage:
        """Drop what hangs below the desk (the thin tail cable): it is a few pixels wide but as tall as the head,
        and fitting it into the card made every drone a third smaller."""
        import numpy as np

        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        h, w = image.height(), image.width()
        alpha = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.bytesPerLine() * h)
        alpha = alpha.reshape(h, image.bytesPerLine())[:, 3 : w * 4 : 4]
        wide = np.nonzero((alpha > 40).sum(axis=1) > w * 0.4)[0]  # rows of the desk (the widest solid thing)
        if not len(wide):
            return image
        bottom = int(wide[-1]) + 1
        return image.copy(0, 0, w, bottom) if bottom < h - 4 else image

    @staticmethod
    def _scanline_brush() -> QBrush:
        tile = QPixmap(4, 4)
        tile.fill(Qt.transparent)
        p = QPainter(tile)
        p.fillRect(0, 0, 4, 1, QColor(255, 255, 255, 10))
        p.end()
        return QBrush(tile)

    def _font(self, pixel_size: float, spacing: float = 0.0, cyrillic: bool = False) -> QFont:
        font = QFont(self._text_family if cyrillic else self._font_family)
        font.setPixelSize(max(8, int(pixel_size)))
        font.setLetterSpacing(QFont.PercentageSpacing, 100 + spacing)
        return font

    def _title(self) -> dict[str, QImage]:
        """The wordmark in white (with a dark outline) and in red and violet, ~62% of the screen wide, drawn at the
        screen's real pixel density (on a 200% display a picture made at 100% would be soft)."""
        dpr = self.devicePixelRatioF()
        if self._title_images and self._title_key == (self.size(), dpr):
            return self._title_images
        self._title_key = (self.size(), dpr)
        size = self.height() * 0.24
        for _ in range(3):  # fit the width
            width = QFontMetricsF(self._font(size, 6)).horizontalAdvance(TITLE)
            size *= min(1.0, self.width() * 0.62 / max(1.0, width))
        font = self._font(size, 6)
        metrics = QFontMetricsF(font)
        w, h = int(metrics.horizontalAdvance(TITLE) + size * 0.2), int(metrics.height() * 1.15)
        path = QPainterPath()
        path.addText(size * 0.1, metrics.ascent() + metrics.height() * 0.07, font, TITLE)
        self._letters = []
        x = size * 0.1
        for i, ch in enumerate(TITLE):
            advance = metrics.horizontalAdvance(TITLE[:i + 1]) - metrics.horizontalAdvance(TITLE[:i])
            self._letters.append((x - (size * 0.1 if i == 0 else 0), x + advance + (size * 0.1 if i == len(TITLE) - 1 else 0)))
            x += advance
        images = {}
        for name, colour in (("white", WHITE), ("red", RED), ("violet", VIOLET)):
            image = QImage(max(1, round(w * dpr)), max(1, round(h * dpr)), QImage.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            image.fill(Qt.transparent)
            p = QPainter(image)
            p.setRenderHint(QPainter.Antialiasing)
            if name == "white":
                p.strokePath(path, QPen(INK, size * 0.03, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.fillPath(path, colour)
            p.end()
            images[name] = image
        self._title_images = images
        return images

    # --------------------------------------------------------------------- input

    @property
    def _t(self) -> float:
        """Seconds on the intro's own timeline. The short intro runs the opening faster, then at the usual pace."""
        raw = time.perf_counter() - self._start
        if not self.short:
            return raw
        fast = raw * SHORT_SPEED
        return fast if fast < D_END else D_END + (raw - D_END / SHORT_SPEED)

    def _in_selection(self) -> bool:
        return self._t >= D_END and self._confirm_at is None

    def _skip_title(self) -> None:
        self._start = time.perf_counter() - D_END / (SHORT_SPEED if self.short else 1.0)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key_Escape:
            self._finish(None)
        elif self.short:
            self._finish(None)  # any key ends the short intro: the desktop avatar is simply shown
        elif self._confirm_at is not None:
            self._finish(self.characters[self.index].id)  # the choice is made: a key only cuts the flight short
        elif not self._in_selection():
            if key in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                self._skip_title()
        elif key in (Qt.Key_Left, Qt.Key_A):
            self.index = (self.index - 1) % len(self.characters)
        elif key in (Qt.Key_Right, Qt.Key_D, Qt.Key_Tab):
            self.index = (self.index + 1) % len(self.characters)
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._confirm()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.hover = self._card_at(event.position()) if self._in_selection() else -1

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.short:
            self._finish(None)
            return
        if self._confirm_at is not None:
            self._finish(self.characters[self.index].id)
            return
        if not self._in_selection():
            self._skip_title()
            return
        if self._button_rect().contains(event.position()):
            self._confirm()
            return
        card = self._card_at(event.position())
        if card >= 0:
            if card == self.index and event.button() == Qt.LeftButton and self._clicks_on(card):
                self._confirm()
            self.index = card

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        card = self._card_at(event.position()) if self._in_selection() else -1
        if card >= 0:
            self.index = card
            self._confirm()

    _last_click = (-1, 0.0)

    def _clicks_on(self, card: int) -> bool:
        """A second click on the already selected card confirms it (a slow double click)."""
        previous, at = self._last_click
        self._last_click = (card, time.perf_counter())
        return previous == card and time.perf_counter() - at < 1.2

    def _confirm(self) -> None:
        character = self.characters[self.index]
        if not character.selectable:
            return  # Nori: no picture yet, nothing to confirm
        self._confirm_at = self._t
        self._timer.setInterval(FRAME_MS)
        if not self.short:
            self.activating.emit(character.id)  # the application loads her and says her greeting while she steps out

    def _finish(self, character_id: str | None) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        if self._frames:
            log.info("intro: %d frames, %.1f ms on average, %.1f ms the slowest", self._frames, self._frame_sum * 1000 / self._frames,
                     self._frame_worst * 1000)
        if character_id:
            self.chosen.emit(character_id)
        else:
            self.closed_without_choice.emit()
        # The application shows the desktop avatar on these signals. A window shown for the first time takes a moment
        # to reach the screen: the last frame (she, in the avatar's place) stays until then, so there is no empty gap.
        QTimer.singleShot(HANDOVER_MS, self.close)

    def set_target(self, canvas_origin: QPointF | None, factor: float = 1.0) -> None:
        """Where the desktop avatar draws her: the screen point of her canvas' corner and its scale. The figure flies
        exactly there at the end. None: no place is known, she fades out in the middle instead."""
        self._target = None if canvas_origin is None else (QPointF(self.mapFromGlobal(canvas_origin.toPoint())), factor)

    # -------------------------------------------------------------------- layout

    def _cards(self) -> list[QRectF]:
        n = len(self.characters)
        width = min(self.width() * 0.135, 270.0)
        height = width * 1.45
        gap = width * 0.14
        total = n * width + (n - 1) * gap
        x0, y0 = (self.width() - total) / 2, self.height() * 0.5 - height * 0.42
        return [QRectF(x0 + i * (width + gap), y0, width, height) for i in range(n)]

    def _card_at(self, point: QPointF) -> int:
        return next((i for i, r in enumerate(self._cards()) if r.contains(point)), -1)

    def _button_rect(self) -> QRectF:
        cards = self._cards()
        w, h = cards[0].width() * 1.6, cards[0].width() * 0.3
        return QRectF(self.width() / 2 - w / 2, cards[0].bottom() + h * 0.9, w, h)

    @staticmethod
    def _fit(art: QImage, box: QRectF) -> QRectF:
        """The figure inside a box: whole, centred, standing on the box's bottom edge."""
        scale = min(box.width() / art.width(), box.height() / art.height())
        aw, ah = art.width() * scale, art.height() * scale
        return QRectF(box.center().x() - aw / 2, box.bottom() - ah, aw, ah)

    def _stage_rect(self, art: QImage) -> QRectF:
        """Where the chosen drone stands when she is alone in the middle of the screen."""
        w, h = self.width(), self.height()
        side = min(h * 0.44, w * 0.4)
        return self._fit(art, QRectF(w / 2 - side / 2, h * 0.47 - side / 2, side, side))

    def _landing_rect(self, character_id: str, art: QImage) -> QRectF | None:
        if self._target is None:
            return None
        origin, factor = self._target
        ox, oy = self._offsets.get(character_id, (0, 0))
        return QRectF(origin.x() + ox * factor, origin.y() + oy * factor, art.width() * factor, art.height() * factor)

    # --------------------------------------------------------------------- paint

    def paintEvent(self, _event) -> None:  # noqa: N802
        try:
            self._paint()
        except Exception:  # noqa: BLE001 - a broken animation must never leave a screen-sized window behind
            log.exception("intro failed; closing it")
            QTimer.singleShot(0, lambda: self._finish(None))

    def _paint(self) -> None:
        t = self._t
        now = time.perf_counter()
        dt = min(0.1, now - self._last_paint) if self._last_paint else 0.0
        if self._last_paint:
            self._frames += 1
            self._frame_sum += now - self._last_paint
            self._frame_worst = max(self._frame_worst, now - self._last_paint)
        self._last_paint = now
        leaving = None if self._confirm_at is None else t - self._confirm_at
        if leaving is not None and leaving >= self._leave_len:
            QTimer.singleShot(0, lambda: self._finish(self.characters[self.index].id))
        if self.short and leaving is None and t >= D_END:
            self._confirm()  # the short intro has no selection: the current drone steps out at once
            leaving = 0.0
        idle = leaving is None and t >= D_END + 1.4
        if idle and self._timer.interval() != IDLE_MS and all(abs(a - b) < 0.002 for a, b in zip(self._lift, self._lift_goal())):
            self._timer.setInterval(IDLE_MS)  # the selection only breathes: 30 frames a second is plenty
        elif idle and self._timer.interval() != FRAME_MS and any(abs(a - b) >= 0.002 for a, b in zip(self._lift, self._lift_goal())):
            self._timer.setInterval(FRAME_MS)  # a card is moving: back to the full rate

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()

        # the veil: the desktop dims, more in the band where things happen; it lifts as she flies to her place
        veil = 1.0 if self.reduced else _ease_out(min(1.0, t / 0.5))
        if leaving is not None:
            veil *= 1.0 - _ease_in_out(_span(leaving, self._fly_at, self._leave_len))
        p.fillRect(self.rect(), QColor(4, 3, 10, int(105 * veil) + 1))
        band_rect = QRectF(0, h * 0.14, w, h * 0.74)
        band = QLinearGradient(0, band_rect.top(), 0, band_rect.bottom())
        for stop, alpha in ((0.0, 0), (0.28, 135), (0.72, 135), (1.0, 0)):
            band.setColorAt(stop, QColor(4, 3, 10, int(alpha * veil)))
        p.fillRect(band_rect, band)
        if veil > 0.05:  # faint scanlines, in the band only, drifting slowly: texture, not an effect
            p.setOpacity(veil)
            p.setBrushOrigin(0, int(t * 10) % 4)
            p.fillRect(QRectF(0, h * 0.24, w, h * 0.54), self._scan)
            p.setOpacity(1.0)

        if t < INIT_END:
            self._initialising(p, t)
        elif t < D_END:
            self._identity(p, t)
        elif leaving is None:
            self._selection(p, t, dt)
        else:
            if not self.short and leaving < OTHERS_OUT:
                self._selection(p, t, dt, out=leaving / OTHERS_OUT)
            self._activation(p, leaving)
        p.end()

    # ------------------------------------------------------------------ stage 1: initialisation

    def _loader_line(self, p: QPainter, y: float, half: float, alpha: float, fill: float = 1.0) -> None:
        cx = self.width() / 2
        p.setPen(Qt.NoPen)
        p.fillRect(QRectF(cx - half, y, half * 2, 1.5), QColor(244, 241, 255, int(46 * alpha)))
        p.fillRect(QRectF(cx - half, y, half * 2 * fill, 1.5), QColor(244, 241, 255, int(230 * alpha)))

    def _initialising(self, p: QPainter, t: float) -> None:
        """A dark screen, a thin line that fills, a caption and a counter. Nothing random."""
        w, h = self.width(), self.height()
        k = t / INIT_END
        appear = _ease_out(min(1.0, t / 0.3))
        half = w * 0.11
        y = h * 0.42
        self._loader_line(p, y, half, appear, _ease_in_out(k))
        p.setFont(self._font(h * 0.0165, 60))
        p.setPen(QColor(244, 241, 255, int(190 * appear)))
        p.drawText(QRectF(w / 2 - half, y + h * 0.014, half * 2, h * 0.03), Qt.AlignLeft | Qt.AlignVCenter, "INITIALIZING")
        p.drawText(QRectF(w / 2 - half, y + h * 0.014, half * 2, h * 0.03), Qt.AlignRight | Qt.AlignVCenter, f"{int(_ease_in_out(k) * 100):02d}")

    # ------------------------------------------------------------------ stage 2: the name

    def _draw_title(self, p: QPainter, x: float, y: float, alpha: float = 1.0, split: float = 0.0, slices: int = 0,
                    shift: float = 0.0, rng: random.Random | None = None, letters: list[float] | None = None) -> None:
        """The wordmark. `split`: how far the red and violet copies stand apart; `slices`/`shift`: horizontal strips
        displaced sideways (the glitch); `letters`: how visible each letter is (the reveal)."""
        images = self._title()
        white = images["white"]
        dpr = white.devicePixelRatio()
        tw, th = white.width() / dpr, white.height() / dpr

        def strip(image: QImage, dx: float, top: float, bottom: float) -> None:
            p.drawImage(QRectF(x + dx, y + top, tw, bottom - top), image, QRectF(0, top * dpr, tw * dpr, (bottom - top) * dpr))

        def whole(opacity: float) -> None:
            cut = [0.0, th] if not slices or rng is None else sorted({0.0, th, *(rng.uniform(th * 0.08, th * 0.92) for _ in range(slices))})
            for top, bottom in zip(cut, cut[1:]):
                dx = rng.uniform(-shift, shift) if slices and rng is not None else 0.0
                if split > 0.4:
                    p.setOpacity(opacity * 0.8)
                    strip(images["red"], dx - split, top, bottom)
                    strip(images["violet"], dx + split, top, bottom)
                p.setOpacity(opacity)
                strip(white, dx, top, bottom)

        p.save()
        if letters is None:
            whole(alpha)
        else:
            for (a, b), visible in zip(self._letters, letters):
                if visible <= 0.01:
                    continue
                p.save()
                p.setClipRect(QRectF(x + a, y - th, b - a, th * 3))
                p.translate(0, (1 - visible) * th * 0.06)
                whole(alpha * visible)
                p.restore()
        p.restore()

    def _identity(self, p: QPainter, t: float) -> None:
        """DRONEDESK: the letters arrive one after another, two short breaks of the picture, a clean hold, then it lifts
        away. The glitch is two fixed moments (GLITCHES), not a state the title lives in."""
        w, h = self.width(), self.height()
        white = self._title()["white"]
        dpr = white.devicePixelRatio()
        tw, th = white.width() / dpr, white.height() / dpr
        x, y = (w - tw) / 2, h * 0.42 - th / 2
        alpha, rise = 1.0, 0.0
        if t >= HOLD_END:
            k = _ease_in_out((t - HOLD_END) / (D_END - HOLD_END))
            alpha, rise = 1.0 - k, -h * 0.02 * k
        line_alpha = alpha * (1.0 - _span(t, REVEAL_END, REVEAL_END + 0.4))
        if line_alpha > 0.01:  # the loader's line stays under the name for a moment, then goes
            self._loader_line(p, y + th + h * 0.012, w * 0.11 + (tw * 0.5 - w * 0.11) * _ease_out(_span(t, INIT_END, REVEAL_END)), line_alpha)
        if t < REVEAL_END:
            k = (t - INIT_END) / (REVEAL_END - INIT_END)
            n = len(TITLE)
            letters = [_ease_out(_span(k, i / (n + 2.0), i / (n + 2.0) + 0.3)) for i in range(n)]
            self._draw_title(p, x, y, split=9 * (1 - _ease_out(k)), letters=letters)
            return
        glitch = next((g for g in GLITCHES if g[0] <= t < g[1]), None)
        if glitch is not None and not self.reduced:
            rng = random.Random(int(t * 30))
            self._draw_title(p, x, y, split=glitch[2], slices=4, shift=glitch[3] * w / 1920, rng=rng)
            return
        self._draw_title(p, x, y + rise, alpha=alpha)

    # ------------------------------------------------------------------ stage 3: the choice

    def _lift_goal(self) -> list[float]:
        return [1.0 if (i == self.hover or i == self.index) and self._confirm_at is None else 0.0 for i in range(len(self.characters))]

    def _accent(self, character_id: str) -> QColor:
        return QColor(accent_for(character_id))

    def _selection(self, p: QPainter, t: float, dt: float, out: float = 0.0) -> None:
        """The cards come in one after another; the one under the pointer or chosen with the keys rises smoothly and
        takes her own colour. `out` 0..1: the choice is made, everything but her figure fades."""
        w, h = self.width(), self.height()
        ts = t - D_END
        gone = 1.0 - _ease_out(min(1.0, out))
        cards = self._cards()
        rate = min(1.0, dt * 14.0) if dt else 1.0
        self._lift = [a + (b - a) * rate for a, b in zip(self._lift, self._lift_goal())]

        head = _ease_out(_span(ts, 0.0, 0.35)) * gone
        p.setOpacity(head)
        p.setFont(self._font(h * 0.046, 22))
        p.setPen(WHITE)
        top = cards[0].top() - h * 0.125
        p.drawText(QRectF(0, top - (1 - head) * h * 0.008, w, h * 0.08), Qt.AlignCenter, "SELECT YOUR DRONE")

        for i, (character, rect) in enumerate(zip(self.characters, cards)):
            chosen = i == self.index
            arrive = 1.0 if self.reduced else _ease_out(_span(ts, 0.12 + i * CARD_STAGGER, 0.12 + i * CARD_STAGGER + 0.38))
            alpha = arrive * gone
            if alpha <= 0.01:
                continue
            lift = self._lift[i]
            accent = self._accent(character.id)
            r = rect.translated(0, (1 - arrive) * rect.height() * 0.07 - lift * rect.height() * 0.03)
            cut = r.width() * 0.12
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(r.left() + cut, r.top()), QPointF(r.right(), r.top()), QPointF(r.right(), r.bottom() - cut),
                                       QPointF(r.right() - cut, r.bottom()), QPointF(r.left(), r.bottom()), QPointF(r.left(), r.top() + cut)]))
            path.closeSubpath()
            p.save()
            p.setOpacity(alpha)
            p.fillPath(path, QColor(14, 10, 28, 205))
            if chosen:
                glow = QColor(accent)
                glow.setAlpha(int(46 + 22 * math.sin(t * 2.2)))  # a slow breath on the chosen card
                p.setPen(QPen(glow, 9))
                p.drawPath(path)
                p.setPen(QPen(accent, 2.6))
            else:
                rim = QColor(80, 66, 120)
                rim = QColor(int(rim.red() + (accent.red() - rim.red()) * lift * 0.75), int(rim.green() + (accent.green() - rim.green()) * lift * 0.75),
                             int(rim.blue() + (accent.blue() - rim.blue()) * lift * 0.75))
                p.setPen(QPen(rim, 1.6))
            p.drawPath(path)

            art = self.art.get(character.id)
            box = QRectF(r.left() + r.width() * 0.03, r.top() + r.height() * 0.04, r.width() * 0.94, r.height() * 0.70)
            if art is not None:
                if not (chosen and out > 0.0 and character.selectable):  # once chosen, her figure is drawn by _activation
                    p.drawImage(self._fit(art, box), art)
            else:  # no picture yet (Nori): an honest placeholder, not a fake avatar
                p.setPen(QPen(QColor(120, 104, 170), 2, Qt.DashLine))
                p.drawEllipse(box.center(), box.width() * 0.26, box.width() * 0.26)
                p.setFont(self._font(box.width() * 0.3))
                p.setPen(QColor(150, 130, 200))
                p.drawText(box, Qt.AlignCenter, "?")

            p.setFont(self._font(r.width() * 0.17, 8))
            p.setPen(WHITE if character.selectable else QColor(150, 140, 175))
            p.drawText(QRectF(r.left(), r.top() + r.height() * 0.755, r.width(), r.height() * 0.13), Qt.AlignCenter,
                       LATIN_NAMES.get(character.id, character.name.upper()))
            if not character.selectable:
                p.setFont(self._font(r.width() * 0.075, 2, cyrillic=True))
                p.drawText(QRectF(r.left(), r.top() + r.height() * 0.88, r.width(), r.height() * 0.09), Qt.AlignCenter,
                           T("АВАТАР В РАЗРАБОТКЕ", "AVATAR IN THE WORKS"))
            p.restore()

        foot = (1.0 if self.reduced else _ease_out(_span(ts, 0.65, 1.0))) * gone
        if foot > 0.01:
            p.setOpacity(foot)
            button = self._button_rect()
            current = self.characters[self.index]
            ready = current.selectable
            p.setPen(QPen(self._accent(current.id) if ready else QColor(90, 80, 120), 2))
            p.setBrush(QColor(14, 10, 28, 210))
            p.drawRect(button)
            p.setBrush(Qt.NoBrush)
            p.setFont(self._font(button.height() * 0.42, 8, cyrillic=True))
            p.setPen(WHITE if ready else QColor(130, 120, 160))
            p.drawText(button, Qt.AlignCenter, T("ПОДТВЕРДИТЬ", "CONFIRM") if ready else T("НЕДОСТУПНО", "UNAVAILABLE"))
            p.setFont(self._font(h * 0.017, 2, cyrillic=True))
            p.setPen(QColor(220, 214, 240, 170))
            p.drawText(QRectF(0, button.bottom() + h * 0.03, w, h * 0.03), Qt.AlignCenter,
                       T("← →  выбрать      Enter  подтвердить      Esc  оставить как есть", "← →  choose      Enter  confirm      Esc  keep as is"))
            if self.credit:
                p.setFont(self._font(h * 0.016, 2, cyrillic=True))
                p.setPen(QColor(220, 214, 240, 150))
                p.drawText(QRectF(0, h * 0.94, w - h * 0.02, h * 0.04), Qt.AlignRight | Qt.AlignVCenter, self.credit)
        p.setOpacity(1.0)

    # ------------------------------------------------------------------ stages 4 and 5: she steps out, then goes home

    @staticmethod
    def _entrance(character_id: str, k: float) -> tuple[float, float, float]:
        """Her own way of arriving in the middle, as (sideways, up, tilt in degrees) in units of her height; k 0..1.
        The whole figure moves; nothing in her picture is bent. All of them end at rest."""
        rest = (1.0 - k) ** 2
        if character_id == "uzi":  # a quick impatient shake
            return 0.022 * math.sin(k * 34.0) * rest, 0.0, 0.0
        if character_id == "n":  # two happy hops
            return 0.0, 0.06 * abs(math.sin(k * math.pi * 2.0)) * (1.0 - k), 0.0
        if character_id == "v":  # leans in, straightens
            return 0.0, 0.0, 2.0 * rest * math.cos(k * math.pi)
        if character_id == "cyn":  # a slow sway from side to side
            return 0.0, 0.0, 1.6 * math.sin(k * math.pi * 2.0) * (1.0 - k)
        return 0.0, 0.012 * rest, 0.0  # J (and anyone new): straight to her place, exactly

    def _activation(self, p: QPainter, leaving: float) -> None:
        character = self.characters[self.index]
        art = self.art.get(character.id)
        w, h = self.width(), self.height()
        accent = self._accent(character.id)
        fly = _ease_in_out(_span(leaving, self._fly_at, self._leave_len))
        if art is None:
            return
        stage = self._stage_rect(art)
        if self.short:
            start, arrive, appear = stage, 1.0, _ease_out(_span(leaving, 0.0, 0.3))
        else:
            card = self._cards()[self.index]
            card = card.translated(0, -card.height() * 0.03)
            start = self._fit(art, QRectF(card.left() + card.width() * 0.03, card.top() + card.height() * 0.04, card.width() * 0.94, card.height() * 0.70))
            arrive, appear = _ease_in_out(_span(leaving, 0.05, STEP_OUT)), 1.0
        rect = _mix(start, stage, arrive)
        landing = self._landing_rect(character.id, art)
        fade = 1.0
        if landing is not None:
            rect = _mix(rect, landing, fly)
        else:
            fade = 1.0 - fly  # no place known on the desktop: she fades where she stands

        # her colour: one ring that opens behind her and is gone before she leaves
        ring = _span(leaving, (0.05 if self.short else STEP_OUT * 0.92), self._fly_at)
        if 0.0 < ring < 1.0 and not self.reduced:
            colour = QColor(accent)
            colour.setAlpha(int(210 * (1.0 - ring) ** 1.5))
            radius = stage.height() * (0.40 + 0.18 * _ease_out(ring))
            p.setPen(QPen(colour, max(1.5, h * 0.0022)))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(stage.center().x(), stage.center().y()), radius, radius)

        dx = dy = tilt = 0.0
        if not self.reduced:
            dx, dy, tilt = self._entrance(character.id, _span(leaving, (0.0 if self.short else STEP_OUT * 0.7), self._fly_at))
        p.save()
        p.setOpacity(appear * fade)
        p.translate(rect.center().x() + dx * rect.height(), rect.bottom() - dy * rect.height())
        p.rotate(tilt)
        p.drawImage(QRectF(-rect.width() / 2, -rect.height(), rect.width(), rect.height()), art)
        p.restore()

        name = _ease_out(_span(leaving, (0.1 if self.short else STEP_OUT * 0.6), (0.4 if self.short else STEP_OUT))) * (1.0 - _span(leaving, self._fly_at - 0.15, self._fly_at + 0.1))
        if name > 0.01:
            p.setOpacity(name)
            p.setFont(self._font(h * 0.05, 26))
            p.setPen(accent)
            p.drawText(QRectF(0, stage.bottom() + h * 0.06, w, h * 0.08), Qt.AlignCenter, LATIN_NAMES.get(character.id, character.name.upper()))
            p.setOpacity(1.0)


def _span(value: float, start: float, end: float) -> float:
    """0 before `start`, 1 after `end`, straight in between."""
    if end <= start:
        return 1.0 if value >= end else 0.0
    return max(0.0, min(1.0, (value - start) / (end - start)))


def _ease_out(k: float) -> float:
    return 1.0 - (1.0 - k) ** 3


def _ease_in_out(k: float) -> float:
    return 4 * k ** 3 if k < 0.5 else 1 - (-2 * k + 2) ** 3 / 2


def _mix(a: QRectF, b: QRectF, k: float) -> QRectF:
    return QRectF(a.x() + (b.x() - a.x()) * k, a.y() + (b.y() - a.y()) * k, a.width() + (b.width() - a.width()) * k,
                  a.height() + (b.height() - a.height()) * k)
