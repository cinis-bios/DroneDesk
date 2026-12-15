"""The application icon, made from the character that is on screen.

One recognisable mark for the window, the taskbar and the tray: the character's head on a dark rounded square, cut
out of the same pictures the avatar draws (so changing the character changes the icon, and the two never disagree).
A whole figure shrunk to 16 px is a smudge; the head, filling the square, still reads. If there is no usable
character the old drawn mark is used, so a missing asset never leaves the program without an icon.
"""

from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter, QPainterPath, QPixmap, QRadialGradient

from ..avatar.rig import Rig

log = logging.getLogger("dronedesk.icons")

SIZES = (16, 24, 32, 48, 64, 128, 256)
BACKDROP = QColor("#1b1530")
RIM = QColor("#bd8dfb")


def fallback_icon() -> QIcon:
    """The mark used before characters existed: a dark orb with two eyes."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(32, 26, 34)
    g.setColorAt(0, QColor("#2a2242"))
    g.setColorAt(1, QColor("#07060c"))
    p.setBrush(g)
    p.setPen(RIM)
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor("#e9dcff"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(20, 22, 7, 13, 3, 3)
    p.drawRoundedRect(37, 22, 7, 13, 3, 3)
    p.end()
    return QIcon(pixmap)


def _compose(rig: Rig) -> QImage:
    image = QImage(rig.width, rig.height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for placed in rig.compose("idle", level=0.0, beat=0):
        piece = QImage(str(rig.folder / placed.piece.file))
        p.drawImage(placed.piece.x, placed.piece.y, piece)
    p.end()
    return image


def head_square(image: QImage, share: float = 0.55) -> tuple[int, int, int]:
    """(x, y, side) of the square that holds the head: the top of the opaque area, centred on its top rows.

    `share` is how much of the figure's height the head square covers: a chibi at a desk is mostly head and
    desk (about half), a portrait cut at the shoulders is mostly head (about 0.7)."""
    image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    h, w = image.height(), image.width()
    buffer = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.bytesPerLine() * h)
    alpha = buffer.reshape(h, image.bytesPerLine())[:, 3 : w * 4 : 4]
    rows = np.where((alpha > 8).any(axis=1))[0]
    if rows.size == 0:
        return 0, 0, max(1, min(w, h))
    top, bottom = int(rows[0]), int(rows[-1])
    head_rows = alpha[top : top + max(1, (bottom - top) // 3)]  # the head is the top third of a figure
    cols = np.where((head_rows > 8).any(axis=0))[0]
    centre = int((cols[0] + cols[-1]) // 2) if cols.size else w // 2
    side = int(min(w, h, max(cols[-1] - cols[0] if cols.size else w, (bottom - top) * share) * 1.04))
    x = max(0, min(w - side, centre - side // 2))
    y = max(0, min(h - side, top - side // 14))
    return x, y, side


def character_pixmap(rig: Rig, size: int) -> QPixmap:
    figure = _compose(rig)
    x, y, side = head_square(figure, 0.72 if rig.aspect > 0.95 else 0.5)
    face = figure.copy(x, y, side, side)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    radius = size * 0.22
    path.addRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), radius, radius)
    p.fillPath(path, BACKDROP)
    p.setClipPath(path)
    inset = size * 0.04
    p.drawImage(QRectF(inset, inset, size - 2 * inset, size - 2 * inset), face)
    p.setClipping(False)
    p.setPen(RIM)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.end()
    return pixmap


def app_icon(rig: Rig | None) -> QIcon:
    """The icon for the character `rig`, or the plain mark when there is none or it cannot be drawn."""
    if rig is None or QGuiApplication.instance() is None:
        return fallback_icon()
    try:
        icon = QIcon()
        for size in SIZES:
            icon.addPixmap(character_pixmap(rig, size))
        return icon
    except Exception:  # noqa: BLE001 - an icon must never stop the program
        log.exception("could not draw the character icon")
        return fallback_icon()
