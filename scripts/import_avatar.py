"""Import a PNGTuber Remix model (.pngRemix) as DroneDesk's avatar.

    .venv\\Scripts\\python.exe scripts\\import_avatar.py "UZI PNGTUBER V.1\\Uziiii.pngRemix"
    .venv\\Scripts\\python.exe scripts\\import_avatar.py model.pngRemix --out C:\\path\\to\\folder --preview sheet.png

The result goes to %APPDATA%\\NORI2\\avatar\\<profile> (DroneDesk picks it up on the next start, or
from the tray menu: Портрет -> Перечитать). Nothing is changed in the model file, and a previous
import of the same name is kept next to it as <name>.previous.

The artwork is somebody else's: it stays in your own data folder and is not part of this project.
"""

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

from dronedesk.avatar.importer import PROFILES, import_model  # noqa: E402
from dronedesk.avatar.remix import RemixError  # noqa: E402
from dronedesk.avatar.rig import Rig  # noqa: E402
from dronedesk.config import data_dir  # noqa: E402


def preview(rig: Rig, target: Path, cell_width: int = 260) -> None:
    looks = list(rig.looks)
    k = cell_width / rig.width
    cell_height = round(rig.height * k)
    sheet = QImage(cell_width * len(looks), cell_height, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(QColor("#2b2833"))
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    for index, name in enumerate(looks):
        for placed in rig.compose(name, level=0.6, beat=1):
            image = QImage(str(rig.folder / placed.piece.file))
            p = placed.piece
            painter.drawImage(QRectF(index * cell_width + p.x * k, p.y * k, p.w * k, p.h * k), image)
    painter.end()
    sheet.save(str(target))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model", type=Path, help="a .pngRemix file")
    parser.add_argument("--profile", default="uzi", choices=sorted(PROFILES), help="which layout the model has")
    parser.add_argument("--out", type=Path, help="destination folder (default: DroneDesk's data folder)")
    parser.add_argument("--preview", type=Path, help="also write a picture of every look")
    args = parser.parse_args()

    QGuiApplication([])
    out = args.out or data_dir() / "avatar" / args.profile
    try:
        manifest = import_model(args.model, PROFILES[args.profile], out)
    except (RemixError, OSError, ValueError) as error:
        print(f"Не получилось импортировать: {error}")
        return 1
    rig = Rig.load(out)
    if rig is None:
        print("Импорт записан, но образ не прошёл проверку. Смотрите журнал.")
        return 1
    print(f"Готово: {out}")
    print(f"  размер {manifest['width']}x{manifest['height']}, картинок: {len(rig.files())}, образы: {', '.join(rig.looks)}")
    if args.preview:
        preview(rig, args.preview)
        print(f"  превью: {args.preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
