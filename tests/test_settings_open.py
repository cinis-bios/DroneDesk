"""Opening the settings window must be quick: nothing heavy is loaded on the interface thread while it is built."""

import subprocess
import sys

PROBE = """
import importlib.util, os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
app = QApplication([])
from dronedesk.agent import cloud
from dronedesk.config import Settings
from dronedesk.ui.dialogs import SettingsDialog
settings = Settings()
settings.agent.backend = "cloud"  # its rows ask whether the library is there
d = SettingsDialog(settings, [], "ok", lambda _m: "ready")
for i in range(d.sections.count()):
    d.sections.setCurrentRow(i)
print("anthropic" in sys.modules, cloud.available() == (importlib.util.find_spec("anthropic") is not None), "anthropic" in sys.modules)
"""


def test_the_settings_never_import_the_cloud_library():
    """The window froze 10-45 s on its first opening of a run: asking whether the cloud library is installed imported it
    (about 3,700 modules, each read by PySide's import hook) on the interface thread. It is only looked up now."""
    out = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=180)
    assert out.stdout.strip().splitlines()[-1:] == ["False True False"], out.stderr[-800:]
