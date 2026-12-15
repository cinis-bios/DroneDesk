"""What every window shares around its contents: the title bar in the window's own colour, and the line icons.

The title bar is the real one of Windows (it can be dragged, snapped, minimised and read by a screen reader), only its
colours are set. The icons are the system's own icon font; nothing is drawn for them."""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import design

log = logging.getLogger("dronedesk.chrome")

ICON_FONT = "Segoe Fluent Icons"
GLYPH = {name: chr(code) for name, code in {
    "home": 0xE80F, "mic": 0xE720, "palette": 0xE790, "grid": 0xE80A, "link": 0xE71B, "chat": 0xE8BD, "settings": 0xE713,
    "volume": 0xE767, "smile": 0xE76E, "music": 0xE8D6, "calendar": 0xE787, "battery": 0xE945, "folder": 0xE8B7, "video": 0xE714,
    "timer": 0xE916, "note": 0xE70B, "memory": 0xE82D, "document": 0xE8A5, "cloud": 0xE753, "edit": 0xE70F, "computer": 0xE7F4,
    "sums": 0xE8EF, "person": 0xE77B, "copy": 0xE8C8, "play": 0xE768, "stop": 0xE71A, "check": 0xE73E, "search": 0xE721, "down": 0xE70D,
    "up": 0xE70E, "right": 0xE76C,
}.items()}


def glyph_font(pixels: int) -> QFont:
    font = QFont(ICON_FONT)
    font.setPixelSize(pixels)
    return font


def glyph_pixmap(name: str, colour: str, size: int = 20) -> QPixmap:
    app = QGuiApplication.instance()
    ratio = app.devicePixelRatio() if app is not None else 1.0
    picture = QPixmap(round(size * ratio), round(size * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.transparent)
    p = QPainter(picture)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.setFont(glyph_font(round(size * 0.9)))
    p.setPen(QColor(colour))
    p.drawText(QRect(0, 0, size, size), Qt.AlignCenter, GLYPH[name])
    p.end()
    return picture


def glyph_icon(name: str, colour: str = design.TEXT, size: int = 20) -> QIcon:
    icon = QIcon(glyph_pixmap(name, colour, size))
    for mode in (QIcon.Selected, QIcon.Active):  # the system would tint a chosen line's icon
        icon.addPixmap(glyph_pixmap(name, colour, size), mode)
    icon.addPixmap(glyph_pixmap(name, design.BUTTON_EDGE, size), QIcon.Disabled)
    return icon


def dress(window: QWidget, background: str = design.BG, words: str = design.TEXT, edge: str = design.EDGE) -> None:
    """The title bar and the frame in these colours (Windows 11; older systems just keep theirs)."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return

    def number(colour: str) -> int:
        c = QColor(colour)
        return c.red() | c.green() << 8 | c.blue() << 16

    try:
        handle = ctypes.c_void_p(int(window.winId()))
        dark = QColor(background).lightness() < 128
        for attribute, value in ((20, int(dark)), (35, number(background)), (36, number(words)), (34, number(edge))):
            data = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(data), ctypes.sizeof(data))
    except (OSError, AttributeError) as error:
        log.debug("title bar colour: %s", error)
