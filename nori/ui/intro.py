"""The startup intro: a glitching DRONEDESK title over the real desktop, then "SELECT YOUR DRONE".

A frameless, always-on-top, per-pixel transparent window covers the screen; Windows composites it over the
wallpaper and the open windows, so nothing behind it is faked with a screenshot. Only a thin dark veil and the
band behind the title are opaque enough to read on any wallpaper. The veil is never fully transparent, on purpose:
on Windows a fully transparent pixel lets the click through to the desktop, and during the intro a click should
mean "choose", not "click whatever was underneath".

One clock drives everything (`_t`, seconds since the start). Phases:
    A 0.0-0.7  signal wake-up: a few distortion bands, scanlines, flickering fragments of text
    B 0.7-1.8  the letters of DRONEDESK appear one by one, split into red and violet copies that converge
    C 1.8-2.6  the whole picture tears: displaced slices, ghost copies, the scanlines jump
    D 2.6-3.3  everything snaps clean, the title holds, then breaks into strips that slide apart
    E 3.3-     the selection fades in and stays (repainted only on hover, keys and the slow scanline drift)
    F          after a choice: the others dissolve, the chosen card glitches out, the window closes and the
               application loads that character into the real desktop avatar
Random effects are seeded by the frame-time bucket (30 a second), so they change at a steady, slow rate: no strobe.

Keys: Space/Enter during the title skips to the selection; arrows choose, Enter confirms, Esc closes without a change.
Reduced motion ("Анимация: упрощённая/выключена") goes straight to the selection.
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

log = logging.getLogger("nori.intro")

TITLE = "DRONEDESK"
WHITE, RED, VIOLET = QColor("#f4f1ff"), QColor("#ff3b5c"), QColor("#a96bff")
INK = QColor(8, 6, 14)
A_END, B_END, C_END, D_HOLD, D_END, E_FADE = 0.7, 1.8, 2.6, 3.0, 3.3, 0.45
F_LENGTH = 0.75
FONT_FAMILIES = ("Futura MdCn BT", "Bahnschrift", "Arial Narrow", "Arial")  # Latin: the title and the names
TEXT_FAMILIES = ("Bahnschrift", "Segoe UI", "Arial")  # Cyrillic: Futura MdCn BT has no Cyrillic letters
LATIN_NAMES = {"uzi": "UZI", "v": "V", "n": "N", "j": "J", "cyn": "CYN", "nori": "NORI"}


class Intro(QWidget):
    chosen = Signal(str)  # character id
    closed_without_choice = Signal()

    def __init__(self, characters, rigs: dict[str, Rig | None], current_id: str, reduced: bool = False,
                 credit: str = "", skip_title: bool = False) -> None:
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
        self.art = {c.id: self._figure(rigs.get(c.id)) for c in self.characters}
        ids = [c.id for c in self.characters]
        self.index = ids.index(current_id) if current_id in ids else 0
        self.hover = -1
        self._done = False
        self._confirm_at: float | None = None
        self._start = time.perf_counter() - (D_END if (reduced or skip_title) else 0.0)
        self._font_family = next((f for f in FONT_FAMILIES if QFont(f).exactMatch()), "Arial")
        self._text_family = next((f for f in TEXT_FAMILIES if QFont(f).exactMatch()), "Arial")
        self._title_images: dict[str, QImage] = {}
        self._letters: list[tuple[float, float]] = []
        self._scan = self._scanline_brush()
        self._timer = QTimer(self, interval=16, timeout=self.update)
        self._timer.start()

    # ------------------------------------------------------------------ assets

    @staticmethod
    def _figure(rig: Rig | None) -> QImage | None:
        """The whole character in its idle look, as one picture (None: no art, e.g. Nori)."""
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
        image = trimmed[0] if trimmed else image
        return Intro._above_desk(image)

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
        p.fillRect(0, 0, 4, 1, QColor(255, 255, 255, 14))
        p.end()
        return QBrush(tile)

    def _font(self, pixel_size: float, spacing: float = 0.0, cyrillic: bool = False) -> QFont:
        font = QFont(self._text_family if cyrillic else self._font_family)
        font.setPixelSize(max(8, int(pixel_size)))
        font.setLetterSpacing(QFont.PercentageSpacing, 100 + spacing)
        return font

    def _title(self) -> dict[str, QImage]:
        """The wordmark in white (with a dark outline) and in red and violet, sized to ~86% of the screen width."""
        if self._title_images and self._title_images["white"].width() and self._title_size == self.size():
            return self._title_images
        self._title_size = self.size()
        size = self.height() * 0.3
        for _ in range(3):  # fit the width
            width = QFontMetricsF(self._font(size, 6)).horizontalAdvance(TITLE)
            size *= min(1.0, self.width() * 0.86 / max(1.0, width))
        font = self._font(size, 6)
        metrics = QFontMetricsF(font)
        w, h = int(metrics.horizontalAdvance(TITLE) + size * 0.2), int(metrics.height() * 1.15)
        path = QPainterPath()
        path.addText(size * 0.1, metrics.ascent() + metrics.height() * 0.07, font, TITLE)
        self._letters = []
        x = size * 0.1
        for ch in TITLE:
            advance = metrics.horizontalAdvance(ch) * (1.06)
            self._letters.append((x, x + advance))
            x += advance
        images = {}
        for name, colour in (("white", WHITE), ("red", RED), ("violet", VIOLET)):
            image = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            p = QPainter(image)
            p.setRenderHint(QPainter.Antialiasing)
            if name == "white":
                p.strokePath(path, QPen(INK, size * 0.035, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.fillPath(path, colour)
            p.end()
            images[name] = image
        self._title_images = images
        return images

    # --------------------------------------------------------------------- input

    @property
    def _t(self) -> float:
        return time.perf_counter() - self._start

    def _in_selection(self) -> bool:
        return self._t >= D_END and self._confirm_at is None

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key_Escape:
            self._finish(None)
        elif not self._in_selection():
            if key in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                self._start = time.perf_counter() - D_END  # skip the title
        elif key in (Qt.Key_Left, Qt.Key_A):
            self.index = (self.index - 1) % len(self.characters)
        elif key in (Qt.Key_Right, Qt.Key_D, Qt.Key_Tab):
            self.index = (self.index + 1) % len(self.characters)
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._confirm()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.hover = self._card_at(event.position()) if self._in_selection() else -1

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._in_selection():
            self._start = time.perf_counter() - D_END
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

    def _finish(self, character_id: str | None) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        if character_id:
            self.chosen.emit(character_id)
        else:
            self.closed_without_choice.emit()
        self.close()

    # -------------------------------------------------------------------- layout

    def _cards(self) -> list[QRectF]:
        n = len(self.characters)
        width = min(self.width() * 0.135, 270.0)
        height = width * 1.45  # taller than before: room for the bigger figure, the name stays where it was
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

    # --------------------------------------------------------------------- paint

    def paintEvent(self, _event) -> None:  # noqa: N802
        try:
            self._paint()
        except Exception:  # noqa: BLE001 - a broken animation must never leave a screen-sized window behind
            log.exception("intro failed; closing it")
            QTimer.singleShot(0, lambda: self._finish(None))

    def _paint(self) -> None:
        t = self._t
        if self._confirm_at is not None and t - self._confirm_at >= F_LENGTH:
            QTimer.singleShot(0, lambda: self._finish(self.characters[self.index].id))
        if t >= D_END + E_FADE and self._confirm_at is None and self._timer.interval() != 33:
            self._timer.setInterval(33)  # the selection only drifts slowly: 30 frames a second is plenty
        rng = random.Random(int(t * 30))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()

        # the veil: thin over the desktop, darker in a band where the title and the cards are
        veil = min(1.0, t / A_END) if not self.reduced else 1.0
        p.fillRect(self.rect(), QColor(4, 3, 10, int(70 * veil) + 1))
        band = QLinearGradient(0, h * 0.18, 0, h * 0.86)
        for stop, alpha in ((0.0, 0), (0.3, 120), (0.7, 120), (1.0, 0)):
            band.setColorAt(stop, QColor(4, 3, 10, int(alpha * veil)))
        p.fillRect(self.rect(), band)

        # scanlines (they jump during the big glitch, and drift slowly afterwards)
        jump = rng.randint(-40, 40) if A_END <= t < C_END and t >= B_END else 0
        p.setBrushOrigin(0, int(t * 12) % 4 + jump)
        if not (B_END + 0.25 < t < B_END + 0.35):  # one short interruption of the lines in the glitch
            p.fillRect(self.rect(), self._scan)

        if t < A_END:
            self._signal_wake(p, rng, t)
        elif t < D_END:
            self._title_phase(p, rng, t)
        else:
            self._selection(p, rng, t)
        p.end()

    def _signal_wake(self, p: QPainter, rng: random.Random, t: float) -> None:
        w, h = self.width(), self.height()
        for _ in range(rng.randint(2, 5)):
            y, bh = rng.uniform(0, h), rng.uniform(2, 14)
            p.fillRect(QRectF(rng.uniform(-w * 0.2, w * 0.2), y, w, bh),
                       QColor(255, 255, 255, rng.randint(14, 40)) if rng.random() < 0.6 else QColor(169, 107, 255, 40))
        p.setFont(self._font(h * 0.022, 20, cyrillic=True))
        for _ in range(rng.randint(1, 4)):
            p.setPen(QColor(244, 241, 255, rng.randint(60, 150)))
            junk = "".join(rng.choice("DRONE01#/\\_ДРОН▓░") for _ in range(rng.randint(4, 11)))
            p.drawText(QPointF(rng.uniform(0, w * 0.9), rng.uniform(h * 0.1, h * 0.9)), junk)

    def _draw_title(self, p: QPainter, x: float, y: float, split: float, slices: int, shift: float, rng: random.Random,
                    reveal: int = len(TITLE), alpha: float = 1.0) -> None:
        images = self._title()
        white = images["white"]
        tw, th = white.width(), white.height()
        hidden = {i for i in range(reveal, len(TITLE))} | ({rng.randrange(reveal)} if reveal and rng.random() < 0.15 and split > 6 else set())
        p.save()
        if hidden:  # letters not there yet (or flickering): clip them out
            clip = QPainterPath()
            for i, (a, b) in enumerate(self._letters):
                if i not in hidden:
                    clip.addRect(QRectF(x + a - 4, y - 50, b - a + 8, th + 100))
            p.setClipPath(clip)
        p.setOpacity(alpha)
        cut = sorted({0, th, *(rng.randint(1, th - 1) for _ in range(slices))})
        for top, bottom in zip(cut, cut[1:]):
            dx = rng.uniform(-shift, shift) if slices else 0.0
            source = QRectF(0, top, tw, bottom - top)
            if split > 0.5:
                p.setOpacity(alpha * 0.85)
                p.drawImage(QRectF(x + dx - split, y + top, tw, bottom - top), images["red"], source)
                p.drawImage(QRectF(x + dx + split, y + top, tw, bottom - top), images["violet"], source)
                p.setOpacity(alpha)
            p.drawImage(QRectF(x + dx, y + top, tw, bottom - top), white, source)
        p.restore()

    def _title_phase(self, p: QPainter, rng: random.Random, t: float) -> None:
        w, h = self.width(), self.height()
        white = self._title()["white"]
        x, y = (w - white.width()) / 2, h * 0.42 - white.height() / 2
        if t < B_END:  # B: letters arrive, the colour copies converge
            k = (t - A_END) / (B_END - A_END)
            reveal = min(len(TITLE), int(k * len(TITLE) * 1.25) + 1)
            self._draw_title(p, x, y, split=18 * (1 - k) + 2, slices=3 if rng.random() < 0.5 else 0, shift=24 * (1 - k),
                             rng=rng, reveal=reveal)
        elif t < C_END:  # C: the whole picture tears
            for _ in range(rng.randint(2, 4)):
                band_y, band_h = rng.uniform(0, h), rng.uniform(10, h * 0.08)
                p.fillRect(QRectF(rng.uniform(-60, 60), band_y, w, band_h), QColor(4, 3, 10, 110))
            if rng.random() < 0.5:
                self._draw_title(p, x + rng.uniform(-90, 90), y + rng.uniform(-h * 0.08, h * 0.08), split=10, slices=4,
                                 shift=40, rng=rng, alpha=0.3)
            self._draw_title(p, x, y, split=rng.uniform(6, 22), slices=rng.randint(3, 7), shift=rng.uniform(20, 70), rng=rng)
        elif t < D_HOLD:  # D: clean
            self._draw_title(p, x, y, split=0, slices=0, shift=0, rng=rng)
        else:  # D: breaks into strips that slide apart and fade
            k = (t - D_HOLD) / (D_END - D_HOLD)
            images = self._title()
            p.save()
            p.setOpacity(1 - k)
            strips = 9
            sw = white.width() / strips
            for i in range(strips):
                direction = -1 if i % 2 else 1
                p.drawImage(QRectF(x + i * sw + direction * k * sw * 0.6, y + direction * k * h * 0.06, sw, white.height()),
                            images["white"], QRectF(i * sw, 0, sw, white.height()))
            p.restore()

    def _selection(self, p: QPainter, rng: random.Random, t: float) -> None:
        w, h = self.width(), self.height()
        fade = min(1.0, (t - D_END) / E_FADE)
        leaving = 0.0 if self._confirm_at is None else min(1.0, (t - self._confirm_at) / F_LENGTH)
        p.setOpacity(fade)
        cards = self._cards()

        heading = self._font(h * 0.05, 18)
        p.setFont(heading)
        top = cards[0].top() - h * 0.12
        for colour, dx in ((QColor(169, 107, 255, 110), 3), (QColor(255, 59, 92, 80), -3), (WHITE, 0)):
            p.setPen(colour)
            p.drawText(QRectF(dx, top, w, h * 0.08), Qt.AlignCenter, "SELECT YOUR DRONE")

        for i, (character, rect) in enumerate(zip(self.characters, cards)):
            chosen = i == self.index
            alpha = 1.0 - (leaving if not chosen else 0.0)
            if alpha <= 0.01:
                continue
            p.save()
            p.setOpacity(fade * alpha)
            lift = -rect.height() * 0.03 if (i == self.hover or chosen) and self._confirm_at is None else 0.0
            r = rect.translated(0, lift)
            cut = r.width() * 0.12
            shape = QPolygonF([QPointF(r.left() + cut, r.top()), QPointF(r.right(), r.top()), QPointF(r.right(), r.bottom() - cut),
                               QPointF(r.right() - cut, r.bottom()), QPointF(r.left(), r.bottom()), QPointF(r.left(), r.top() + cut)])
            path = QPainterPath()
            path.addPolygon(shape)
            path.closeSubpath()
            p.fillPath(path, QColor(14, 10, 28, 200))
            rim = RED if chosen else (VIOLET if i == self.hover else QColor(80, 66, 120))
            p.setPen(QPen(rim, 3 if chosen else 1.6))
            p.drawPath(path)
            if chosen and self._confirm_at is None:  # a slow glow pulse on the selected card
                glow = QColor(RED)
                glow.setAlpha(int(50 + 40 * math.sin(t * 3)))
                p.setPen(QPen(glow, 8))
                p.drawPath(path)

            art = self.art.get(character.id)
            box = QRectF(r.left() + r.width() * 0.03, r.top() + r.height() * 0.04, r.width() * 0.94, r.height() * 0.70)
            if art is not None:
                scale = min(box.width() / art.width(), box.height() / art.height())
                aw, ah = art.width() * scale, art.height() * scale
                target = QRectF(box.center().x() - aw / 2, box.bottom() - ah, aw, ah)
                if chosen and leaving:  # F: the chosen one glitches out
                    for _ in range(4):
                        sy = rng.uniform(0, art.height())
                        sh = art.height() * 0.12
                        p.drawImage(QRectF(target.left() + rng.uniform(-14, 14) * leaving, target.top() + sy * scale, aw, sh * scale),
                                    art, QRectF(0, sy, art.width(), sh))
                    p.setOpacity(fade * (1 - leaving))
                p.drawImage(target, art)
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

        if self._confirm_at is None:
            button = self._button_rect()
            ready = self.characters[self.index].selectable
            p.setPen(QPen(RED if ready else QColor(90, 80, 120), 2))
            p.setBrush(QColor(14, 10, 28, 210))
            p.drawRect(button)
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
