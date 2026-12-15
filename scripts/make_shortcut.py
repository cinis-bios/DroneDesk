"""Puts DroneDesk on the desktop and in the Start menu: double-click, and she is there.

    .venv\\Scripts\\python.exe scripts\\make_shortcut.py

Makes an icon from the active drone (or the plain mark when no picture is imported yet) and two ordinary Windows
shortcuts to pythonw + start_dronedesk.pyw: no console window. A second double-click while she runs brings her back on
screen. Delete the shortcuts, and nothing else is left behind but the icon in the data folder.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def make_icon(target: Path) -> Path:
    from PIL import Image
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QGuiApplication

    from dronedesk.avatar.rig import Rig
    from dronedesk.characters import current
    from dronedesk.config import Settings, data_dir
    from dronedesk.ui.icons import app_icon

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - pictures need an application
    settings = Settings.load()
    character = current(settings.ui.character, settings.ui.avatar)
    rig = Rig.load(data_dir() / "avatar" / character.avatar) if character.avatar else None
    pixmap = app_icon(rig).pixmap(256, 256)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    pixmap.save(buffer, "PNG")
    import io

    image = Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")
    image.save(target, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return target


def powershell_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def create_shortcut(link: Path, target: Path, arguments: str, folder: Path, icon: Path) -> None:
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({powershell_quote(str(link))}); "
              f"$s.TargetPath = {powershell_quote(str(target))}; $s.Arguments = {powershell_quote(arguments)}; "
              f"$s.WorkingDirectory = {powershell_quote(str(folder))}; $s.IconLocation = {powershell_quote(str(icon))}; "
              "$s.Description = 'DroneDesk: голосовой помощник'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True, timeout=30)


def special_folder(name: str) -> Path:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                          f"[Environment]::GetFolderPath('{name}')"], check=True, capture_output=True, timeout=30)
    return Path(out.stdout.decode("utf-8").strip())


def main() -> int:
    from dronedesk.config import data_dir

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        print("Нет pythonw.exe рядом с Python: запустите через .venv\\Scripts\\python.exe")
        return 1
    icon = make_icon(data_dir() / "DroneDesk.ico")
    arguments = f'"{ROOT / "start_dronedesk.pyw"}"'
    made = []
    for folder_name in ("Desktop", "Programs"):
        link = special_folder(folder_name) / "DroneDesk.lnk"
        create_shortcut(link, pythonw, arguments, ROOT, icon)
        made.append(link)
        print(f"Ярлык: {link}")
    return 0 if all(p.exists() for p in made) else 1


if __name__ == "__main__":
    sys.exit(main())
