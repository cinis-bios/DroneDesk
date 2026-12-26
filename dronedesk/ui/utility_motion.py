"""Short, interruptible UI transitions. No polling or persistent idle clock."""
from weakref import WeakSet

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QEasingCurve, QObject, QVariantAnimation
from PySide6.QtWidgets import (QDialog, QGraphicsOpacityEffect, QLineEdit, QListWidget,
                               QPushButton, QTableWidget, QWidget)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from shiboken6 import isValid

from .design import BG, ENTER, EXIT, PRESS, TRANSITION, TEXT

SETTLE = QEasingCurve(QEasingCurve.OutQuint)  # a long soft stop: things that travel
SPRING = QEasingCurve(QEasingCurve.OutBack)  # a touch past the place and back: small things that are pressed or picked
SPRING.setOvershoot(1.3)
EASE = QEasingCurve(QEasingCurve.OutCubic)

_mode = "full"
_saver = False
_tracks = WeakSet()


def configure(mode=None, *, saver=None):
    global _mode, _saver
    if mode is not None:
        _mode = mode
    if saver is not None:
        _saver = bool(saver)
    for track in list(_tracks):
        if isValid(track) and track.running and not duration(TRANSITION, track.movement):
            track.snap(track.target)


def duration(ms, movement=False):
    if _mode == "off" or _saver:
        return 0
    if _mode == "reduced":
        return 0 if movement else min(90, ms)
    return int(ms if _mode == "full" or ms <= 100 else min(400, ms * 1.15))


class Track(QObject):
    """Animate one local value. Hidden widgets immediately settle at their target."""
    def __init__(self, widget, initial, apply):
        super().__init__(widget)
        self.widget = widget
        self.value = self.target = initial
        self.apply = apply
        self.movement = False
        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._set)
        widget.installEventFilter(self)
        _tracks.add(self)

    @property
    def running(self):
        return self.animation.state() == QVariantAnimation.Running

    def _set(self, value):
        self.value = value
        self.apply(value)

    def snap(self, target):
        self.animation.stop()
        self.target = target
        self._set(target)

    def to(self, target, ms=TRANSITION, movement=False, curve=EASE):
        self.movement = movement
        span = duration(ms, movement)
        if not self.widget.isVisible() or not span or self.value == target:
            self.snap(target)
            return
        if self.running and target == self.target:
            return
        current = self.value
        self.animation.stop()
        self.target = target
        self.animation.blockSignals(True)
        self.animation.setStartValue(current)
        self.animation.setEndValue(target)
        self.animation.setDuration(span)
        self.animation.setEasingCurve(curve)
        self.animation.setCurrentTime(0)
        self.animation.blockSignals(False)
        self.animation.start()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Hide and self.running:
            self.snap(self.target)
        return False


def reveal(widget):
    if not widget.isVisible() or not duration(TRANSITION):
        return
    track = getattr(widget, "_utility_reveal", None)
    if track is None:
        if widget.graphicsEffect() is not None:
            return
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        effect.setOpacity(1.0)
        track = widget._utility_reveal = Track(widget, 1.0, effect.setOpacity)
        track.animation.finished.connect(lambda: effect.setEnabled(False))
    widget.graphicsEffect().setEnabled(True)
    if not track.running:
        track.snap(0.58)
    track.to(1.0)


class PageSwap(QWidget):
    """What a page was slides out as a picture while the new one slides in: `remember()` before the change, `play()` after.
    The pages themselves are changed at once and are never moved, so nothing has to wait for the movement."""

    SPAN, SHIFT = 260, 46

    def __init__(self, view, back=BG):
        super().__init__(view.parentWidget() or view)
        self.view, self.back = view, QColor(back)
        self.ground = None  # () -> the picture that stands behind the view, when it is not one colour
        self.old, self.new, self.way = QPixmap(), QPixmap(), QPointF()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()
        self.track = Track(self, 1.0, self._step)
        self.track.animation.finished.connect(self.stop)
        view.installEventFilter(self)

    @classmethod
    def of(cls, view, back=BG):
        if getattr(view, "_page_swap", None) is None:
            view._page_swap = cls(view, back)
        return view._page_swap

    def remember(self, back=None):
        self.old = self._picture(back) if self.view.isVisible() and duration(self.SPAN, True) else QPixmap()

    def _picture(self, back=None):
        """What is in the view, on the colour it really stands on (grab() would put the palette's grey under it)."""
        ratio = self.view.devicePixelRatioF()
        picture = QPixmap(self.view.size() * ratio)
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.transparent if self.ground is not None else QColor(back) if back is not None else self.back)
        self.view.render(picture, QPoint(), renderFlags=QWidget.DrawChildren)
        return picture

    def play(self, dx=0, dy=0, back=None):
        """dx, dy: where the new page comes from (1 = from the right, from below)."""
        if self.old.isNull() or not self.view.isVisible():
            return
        if back is not None:
            self.back = QColor(back)
        self.new, self.way = self._picture(), QPointF(dx, dy) * self.SHIFT
        self.setGeometry(self.view.geometry())
        self.show()
        self.raise_()
        self.track.snap(0.0)
        self.track.to(1.0, self.SPAN, movement=True, curve=SETTLE)

    def stop(self):
        self.hide()
        self.old = self.new = QPixmap()

    def eventFilter(self, obj, event):
        if self.isVisible():
            if event.type() in (QEvent.Resize, QEvent.Move):
                self.setGeometry(self.view.geometry())
            elif event.type() == QEvent.Hide:
                self.track.snap(1.0)
        return False

    def _step(self, value):
        if value >= 1.0:
            self.stop()
        else:
            self.update()

    def paintEvent(self, event):
        k = self.track.value
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), self.back)
        if self.ground is not None:
            p.drawPixmap(0, 0, self.ground())
        for picture, opacity, at in ((self.old, max(0.0, 1 - k * 1.8), self.way * (-0.5 * k)), (self.new, min(1.0, k * 1.25), self.way * (1 - k))):
            if opacity > 0 and not picture.isNull():
                p.setOpacity(opacity)
                right = self.width() - picture.width() / picture.devicePixelRatio()  # the right edge stays when the sidebar changes
                p.drawPixmap(QPointF(right, 0) + at, picture)


class Touch(QWidget):
    """The answer of a button to the mouse: a soft light while the pointer is over it, and a wave from where it was pressed."""

    def __init__(self, button, radius=7):
        super().__init__(button)
        self.button, self.radius, self.at = button, radius, QPointF()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.over = Track(self, 0.0, lambda _: self.update())
        self.wave = Track(self, 1.0, lambda _: self.update())
        self.setGeometry(button.rect())
        self.show()
        self.raise_()

    def press(self, at):
        if duration(420, True):
            self.at = QPointF(at)
            self.wave.snap(0.0)
            self.wave.to(1.0, 420, movement=True)

    def paintEvent(self, event):
        over, wave = self.over.value, self.wave.value
        if (over <= 0 and wave >= 1) or not self.button.isEnabled():
            return
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(r, self.radius, self.radius)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        ink = QColor(self.button.palette().buttonText().color())
        if over > 0:
            ink.setAlphaF(0.07 * over)
            p.fillPath(shape, ink)
        if wave < 1:
            p.setClipPath(shape)
            ink.setAlphaF(0.24 * (1 - wave))
            p.setBrush(ink)
            reach = max((self.at - c).manhattanLength() for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()))
            p.drawEllipse(self.at, reach * (0.12 + 0.88 * wave), reach * (0.12 + 0.88 * wave))


class _Touches(QObject):
    """One listener for all the buttons of a window; a button gets its Touch when the mouse first comes to it."""

    def add(self, button):
        button.installEventFilter(self)

    def eventFilter(self, button, event):
        kind = event.type()
        if kind in (QEvent.Enter, QEvent.Leave, QEvent.MouseButtonPress, QEvent.Resize) and isinstance(button, QPushButton):
            touch = getattr(button, "_touch", None)
            if touch is None and kind in (QEvent.Enter, QEvent.MouseButtonPress) and duration(PRESS):
                touch = button._touch = Touch(button)
            if touch is not None:
                if kind == QEvent.Resize:
                    touch.setGeometry(button.rect())
                elif kind == QEvent.MouseButtonPress:
                    touch.press(event.position())
                else:
                    touch.over.to(float(kind == QEvent.Enter), 160)
        return False


def touchable(window):
    """Every plain button that `window` has now answers to the mouse. Those that draw themselves, and links, do it their own way."""
    if getattr(window, "_touches", None) is None:
        window._touches = _Touches(window)
    for button in window.findChildren(QPushButton):
        if not getattr(button, "_touchable", False) and type(button) is QPushButton and not button.property("link"):
            button._touchable = True
            window._touches.add(button)


class _Pulse(QWidget):
    """Small input-transparent overlay, clipped to the affected control or row."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.track = Track(self, 0., self._paint_level)

    def flash(self, rect, ms):
        if not duration(ms) or rect.isEmpty() or not self.parentWidget().isVisible():
            return
        self.setGeometry(rect)
        self.show()
        self.raise_()
        self.track.snap(0.13)
        self.track.to(0., ms)

    def _paint_level(self, value):
        if value <= 0:
            self.hide()
        else:
            self.update()

    def paintEvent(self, event):
        color = QColor(TEXT)
        color.setAlphaF(self.track.value)
        painter = QPainter(self)
        painter.fillRect(self.rect(), color)
        painter.end()


class _RowFeedback(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.pulse = _Pulse(view.viewport())
        model = view.model()
        model.rowsInserted.connect(self._change)
        model.rowsRemoved.connect(self._change)
        model.rowsMoved.connect(self._move)

    def _move(self, parent, first, last, dest, row):
        self._change(dest, row - 1 if row > first else row, last)

    def _change(self, parent, first, last):
        if not self.view.isVisible():
            return
        model = self.view.model()
        row = min(first, model.rowCount() - 1)
        if row < 0:
            return
        rect = self.view.visualRect(model.index(row, 0))
        rect.setWidth(self.view.viewport().width())
        self.pulse.flash(rect, TRANSITION)


class UtilityDialog(QDialog):
    """Keep native dialog completion synchronous, including Escape and accept."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def showEvent(self, event):
        super().showEvent(event)
        from .chrome import dress
        dress(self)
        if not hasattr(self, "_entry"):
            self._entry = Track(self, 1., self.setWindowOpacity)
            for child in self.findChildren(QWidget):
                if isinstance(child, (QListWidget, QTableWidget)):
                    child._row_feedback = _RowFeedback(child)
                elif isinstance(child, QLineEdit):
                    child.installEventFilter(self)
                    if not child.accessibleName():
                        child.setAccessibleName(child.placeholderText())
            touchable(self)
        if duration(ENTER):
            self._entry.snap(.74)
            self._entry.to(1., ENTER)

    def closeEvent(self, event):
        """The title-bar cross fades the window out (EXIT ms) before it goes. Esc and a close() from the program stay
        instant: a keyboard action is never animated, and code sees the window gone at once."""
        if event.spontaneous() and self._fade_out(self.close):
            event.ignore()
            return
        super().closeEvent(event)

    def _fade_out(self, then) -> bool:
        """Start the fade that ends in `then`; False when there is nothing to animate (it is then done at once)."""
        if getattr(self, "_leaving", None) is not None:
            return True  # already on its way out: a second press changes nothing
        length = duration(EXIT)
        if not length or not self.isVisible():
            return False
        entry = getattr(self, "_entry", None)
        if entry is not None:
            entry.animation.stop()
        fade = self._leaving = QVariantAnimation(self)
        fade.setStartValue(float(self.windowOpacity()))
        fade.setEndValue(0.0)
        fade.setDuration(length)
        fade.setEasingCurve(QEasingCurve.OutCubic)  # fast at first: the click is answered at once
        fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))

        def finish():
            then()
            self._leaving = None
            self.setWindowOpacity(1.0)  # a window opened again starts from its own entrance, not from nothing

        fade.finished.connect(finish)
        fade.start()
        return True

    def eventFilter(self, obj, event):
        if event.type() == QEvent.FocusIn and isinstance(obj, QLineEdit):
            if duration(PRESS) and obj.isVisible():
                if not hasattr(obj, "_press_pulse"):
                    obj._press_pulse = _Pulse(obj)
                obj._press_pulse.flash(obj.rect().adjusted(2, 2, -2, -2), PRESS)
        return super().eventFilter(obj, event)
