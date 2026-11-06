"""One Qt application for the whole test run, created before any test module makes its own.

Some tests only need pictures (a QGuiApplication would do), the intro tests open a widget (QApplication needed). Qt
allows one application per process: whichever module came first used to decide, and a widget test that ran after a
picture-only one crashed the whole run.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch):
    """No test may open a page in the user's real browser. Tests that run the real tool registry (the state fuzz, the
    timers) used to open YouTube tabs on the developer's machine. A test that wants to look at what would be opened
    patches `desktop._browse` itself (test_tab_spam): that patch is applied later and wins over this one."""
    import webbrowser

    from nori.tools import desktop

    monkeypatch.setattr(desktop, "_browse", lambda url: None)
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: True)
    monkeypatch.setattr(desktop, "_first_youtube_video", lambda query: None)  # and no live YouTube lookup either
