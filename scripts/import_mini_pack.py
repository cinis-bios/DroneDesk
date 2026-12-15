r"""Import the "MD Mini PNGtubers" pack (five .pngRemix characters) as selectable DroneDesk characters.

    .venv\Scripts\python.exe scripts\import_mini_pack.py "<folder with the .pngRemix files>" [--only MINIUZI MINIV]

Each character is written to <data folder>\avatar\mini_<name> (the tray menu "Персонаж" lists them). The artwork
is somebody else's and stays in your own data folder, not in this project; see THIRD_PARTY_NOTICES.md.
"""

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QGuiApplication  # noqa: E402

from dronedesk.avatar.importer import import_model, mini_profile  # noqa: E402
from dronedesk.avatar.remix import Model, RemixError  # noqa: E402
from dronedesk.avatar.rig import Rig  # noqa: E402
from dronedesk.config import data_dir  # noqa: E402

# The artist allowed the use of these avatars on the condition that she is credited (Instagram, 2026-10-28).
CREDIT = "Art: MegBanned (instagram.com/megbanned)"

CHARACTERS = {"MINIUZI": ("mini_uzi", "Узи"), "MINIV": ("mini_v", "V"), "MININ": ("mini_n", "N"), "MINIJ": ("mini_j", "J"),
              "MINICYN": ("mini_cyn", "Cyn")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--only", nargs="*", default=["MINIUZI", "MINIV", "MININ", "MINIJ", "MINICYN"], help="which characters")
    args = parser.parse_args()
    QGuiApplication([])
    failed = 0
    for file_name in args.only:
        name, title = CHARACTERS[file_name]
        source = args.folder / f"{file_name}.pngRemix"
        try:
            profile = mini_profile(Model.load(source), name, f"{title} (мини)", credit=CREDIT)
            out = data_dir() / "avatar" / name
            manifest = import_model(source, profile, out)
            rig = Rig.load(out)
            print(f"{name}: {manifest['width']}x{manifest['height']}, картинок {len(rig.files()) if rig else '?'}, образы {', '.join(profile.looks)}")
        except (RemixError, OSError, ValueError, KeyError) as error:
            failed += 1
            print(f"{name}: не получилось: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
