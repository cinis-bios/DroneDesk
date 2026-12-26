"""One Qt application for the whole test run, created before any test module makes its own.

Some tests only need pictures (a QGuiApplication would do), the intro tests open a widget (QApplication needed). Qt
allows one application per process: whichever module came first used to decide, and a widget test that ran after a
picture-only one crashed the whole run.
"""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Windows' own fonts, as the real app has them: without this the offscreen platform measures text with a fallback,
# her bubble comes out shorter, and the layout tests (tests/test_type_box.py) see a different screen. Every earlier
# full run was started with it set by hand (found 2026-12-25).
if Path("C:/Windows/Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

# The user's real data folder, for the few tests that look at the drones imported in it. They only read it, by explicit
# path; everything else in a test sees an empty folder of its own (_no_real_data_folder below).
REAL_DATA = Path(os.environ.get("APPDATA", str(Path.home()))) / "NORI2"


@pytest.fixture(autouse=True)
def _no_real_data_folder(monkeypatch, tmp_path_factory):
    """No test may write to the user's real %APPDATA%\\NORI2. A settings-page test that pressed Apply once saved default
    settings over the user's own settings.json (2026-12-21). Every test gets a fresh, empty data folder of its own."""
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path_factory.mktemp("nori2-data")))


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch):
    """No test may open a page in the user's real browser. Tests that run the real tool registry (the state fuzz, the
    timers) used to open YouTube tabs on the developer's machine. A test that wants to look at what would be opened
    patches `desktop._browse` itself (test_tab_spam): that patch is applied later and wins over this one."""
    import webbrowser

    from dronedesk.tools import desktop

    monkeypatch.setattr(desktop, "_browse", lambda url: None)
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: True)
    monkeypatch.setattr(desktop, "_first_youtube_video", lambda query: None)  # and no live YouTube lookup either


@pytest.fixture(autouse=True)
def _no_countdown(monkeypatch):
    """The countdown before a risky action (docs/V3_PLAN.md C5) waits real seconds; the tests of it (test_skydive.py) set
    it themselves, with a fake clock."""
    from dronedesk.assistant import Assistant

    monkeypatch.setattr(Assistant, "countdown_s", 0)


@pytest.fixture(autouse=True)
def _a_quiet_afternoon(monkeypatch):
    """The hidden events (dronedesk/hidden.py) depend on the local hour and on chance. Every test runs on an ordinary weekday
    afternoon with the rare lines off, so a run at 3 a.m. or an unlucky roll changes nothing; the tests of those very
    things (test_hidden_events.py) set the hour and the chance themselves."""
    import datetime as dt

    from dronedesk import hidden

    monkeypatch.setattr(hidden, "system_now", lambda: dt.datetime(2026, 11, 4, 14, 0))
    monkeypatch.setattr(hidden, "RARE_CHANCE", 0.0)
    monkeypatch.setattr(hidden, "STARTUP_RARE_CHANCE", 0.0)


@pytest.fixture(autouse=True)
def _russian_unless_told(monkeypatch):
    """The language is one module-wide state (dronedesk/i18n.py). Every test starts in Russian with the usual clock, and an
    English test cannot leave English behind for the next one."""
    from dronedesk import i18n

    i18n.set_language("ru", "auto")
    yield
    i18n.set_language("ru", "auto")


@pytest.fixture(autouse=True)
def _default_window_colour():
    """The windows' accent is one module-wide state (dronedesk/ui/dialogs.py) that the application sets to the active drone's
    colour. A test that builds the application must not leave Uzi's purple behind for the next one."""
    from dronedesk.ui import dialogs

    dialogs.set_accent(dialogs.ACCENT)
    yield
    dialogs.set_accent(dialogs.ACCENT)


@pytest.fixture(autouse=True)
def _plugged_in_and_moving(monkeypatch):
    """A laptop on a low battery switches the program's animations off (one setting for the whole process), and the tests of
    what moves would fail after the first one that starts the application: the machine is plugged in for every test, and
    the animations are on. The tests of the battery saver (test_power_saver.py) give their own readings."""
    import sys

    from dronedesk.power import Power

    if "dronedesk.app" in sys.modules:
        monkeypatch.setattr(sys.modules["dronedesk.app"], "read_power", lambda: Power(100, False))

    motion = sys.modules.get("dronedesk.ui.utility_motion")
    if motion is not None:
        motion.configure("full", saver=False)
    from dronedesk.media import sessions

    monkeypatch.setattr(sessions, "app_volume", lambda app_id, value=None: None)  # never the real volume mixer
    yield


@pytest.fixture(autouse=True, scope="session")
def _no_cleaning_in_the_middle():
    """Windows left over from earlier tests are cleared away between the test files, on this thread. Python's own
    cleaning comes at any moment, also on a worker thread or while Qt handles an event, and then Qt crashes."""
    import gc

    gc.disable()
    yield
    gc.enable()


@pytest.fixture(autouse=True, scope="module")
def _cleaned_between_files():
    yield
    import gc

    gc.collect()
