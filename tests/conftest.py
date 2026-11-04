"""One Qt application for the whole test run, created before any test module makes its own.

Some tests only need pictures (a QGuiApplication would do), the intro tests open a widget (QApplication needed). Qt
allows one application per process: whichever module came first used to decide, and a widget test that ran after a
picture-only one crashed the whole run.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])
