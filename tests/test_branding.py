"""Product identity: the name on every user-facing surface, the icon made from the character, the mini characters.

Synthetic (no third-party artwork is in the repository): the picture tests draw their own figure.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402  (widgets: other tests in the run open windows)

from dronedesk import brand  # noqa: E402
from dronedesk.avatar.importer import pick_open_closed  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.ui.icons import app_icon, fallback_icon, head_square  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "dronedesk"


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------------ the name


@pytest.mark.parametrize("file", ["app.py", "ui/avatar.py", "ui/dialogs.py", "ui/bubble.py"])
def test_no_surface_still_shows_the_old_product_name(file):
    text = (ROOT / file).read_text(encoding="utf-8")
    assert "НОРИ" not in text and "Murder Desk" not in text and "DroneDesk" not in text.replace(brand.PRODUCT, "")


def test_the_product_is_dronedesk_and_the_wake_word_is_still_nori():
    assert brand.PRODUCT == "DroneDesk" and brand.WAKE_NAME == "Нори"
    assert "нори" in Settings().wake.strong  # renaming the product must not rename the voice trigger


def test_the_internal_names_that_hold_user_data_are_unchanged():
    assert brand.DATA_FOLDER == "NORI2" and data_dir().name == "NORI2" or os.environ.get("DRONEDESK_DATA_DIR")
    assert Settings().ui.avatar  # an existing settings file keeps pointing at its character


# -------------------------------------------------------- characters (mini pack)


@pytest.mark.parametrize("names,expected", [
    (["NORMAL_OPEN", "NORMAL_CLOSED"], ("NORMAL_OPEN", "NORMAL_CLOSED")),
    (["NORMAL_CLOSED", "NORMAL_OPEN"], ("NORMAL_OPEN", "NORMAL_CLOSED")),
    (["O_OPEN", "O_CLOSEED"], ("O_OPEN", "O_CLOSEED")),  # the pack misspells it once
    (["EYES_NORMAL", "DuplicateEYES_CLOSED"], ("EYES_NORMAL", "DuplicateEYES_CLOSED")),
    (["EYES_CLOSED", "EYES_SAD"], ("EYES_SAD", "EYES_CLOSED")),
    (["SOLVER_MOUTH_OPEN", "SOLVER_MOUTH"], ("SOLVER_MOUTH_OPEN", None)),
    (["MOUTH_ZZZ_O", "MOUTH_ZZZ_C"], ("MOUTH_ZZZ_O", "MOUTH_ZZZ_C")),
])
def test_open_and_closed_pictures_are_told_apart_by_name(names, expected):
    assert pick_open_closed(names) == expected


# --------------------------------------------------------------------- the icon


def figure(width=200, height=160) -> QImage:
    """A chibi at a desk: a round head at the top, a body, a wide thin desk at the bottom."""
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    p = QPainter(image)
    p.setBrush(QColor("#c084fc"))
    p.drawEllipse(60, 4, 80, 76)  # head
    p.setBrush(QColor("#ddd"))
    p.drawRect(75, 80, 50, 40)  # body
    p.setBrush(QColor("#334"))
    p.drawRect(0, 130, 200, 22)  # desk
    p.end()
    return image


def test_the_head_square_holds_the_head_and_leaves_the_desk_out():
    x, y, side = head_square(figure(), 0.5)
    assert 0 <= x and x + side <= 200 and 0 <= y and y + side <= 160
    assert x <= 60 and x + side >= 140 and y <= 4  # the whole head
    assert y + side < 130  # the desk is outside


def test_an_empty_picture_does_not_break_the_icon():
    blank = QImage(40, 40, QImage.Format_ARGB32_Premultiplied)
    blank.fill(0)
    assert head_square(blank)[2] >= 1


def test_without_a_character_the_plain_mark_is_used(qt):
    assert not app_icon(None).isNull() and not fallback_icon().isNull()


def test_the_icon_exists_at_every_size_the_taskbar_and_tray_ask_for(qt):
    icon = fallback_icon()
    assert {s.width() for s in icon.availableSizes()} >= {64}
