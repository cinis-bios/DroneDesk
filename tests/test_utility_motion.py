"""Real Qt lifecycle checks for utility motion."""
import pytest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt
from dronedesk.ui.utility_motion import Track, configure, duration


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    configure("full", saver=False)
    widget = QWidget()
    widget.setAttribute(Qt.WA_DontShowOnScreen)
    widget.show()
    yield widget
    widget.close()
    configure("full", saver=False)
    app.processEvents()


@pytest.mark.parametrize("mode", ["off", "reduced", "full", "enhanced"])
def test_motion_policy(panel, mode):
    configure(mode)
    progress = Track(panel, 0., lambda _: None)
    progress.to(1., 180, movement=True)
    assert progress.running == (mode in ("full", "enhanced"))
    if mode == "reduced":
        assert 0 < duration(180) <= 100
    configure(saver=True)
    assert not progress.running and progress.value == 1.
    assert not duration(180)


def test_reverse_then_close(panel):
    seen = []
    progress = Track(panel, 0., seen.append)
    progress.to(1., 160)
    progress.animation.setCurrentTime(50)
    halfway = seen[-1]
    assert 0 < halfway < 1
    progress.to(0., 160)
    assert seen[-1] == halfway
    progress.animation.setCurrentTime(45)
    assert 0 < seen[-1] < halfway
    panel.close()
    assert not progress.running and seen[-1] == 0.


def test_finished_track_is_idle(panel):
    progress = Track(panel, 0., lambda _: None)
    progress.to(1.)
    progress.animation.setCurrentTime(progress.animation.duration())
    assert progress.value == 1. and not progress.running
