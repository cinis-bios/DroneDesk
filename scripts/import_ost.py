"""Put your own copy of the soundtrack into DroneDesk: python scripts/import_ost.py <folder>

<folder> holds one folder per album (Pilot, Volume 1, Volume 2, Volume 3), each with the songs and, if you like, a cover
picture. The order and the titles come from dronedesk/media/ost/ost.json; a song is found by its title whatever the file
system did to the punctuation ("Uzi Doesn t Read The Assignment.m4a"). Files are copied, never moved or changed:
dronedesk/media/ost/<album>/01.m4a, 02.m4a, ... and cover.<ext>.

Nothing is downloaded. The music is not part of the public repository (THIRD_PARTY_NOTICES.md)."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

AUDIO = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
OST = Path(__file__).resolve().parent.parent / "dronedesk" / "media" / "ost"


def key(text: str) -> str:
    """Letters and digits only: what survives a file name."""
    return "".join(re.findall(r"\w", text.lower().replace("_", " ")))


def main(source: Path) -> int:
    manifest = json.loads((OST / "ost.json").read_text(encoding="utf-8"))
    plan: list[tuple[Path, Path]] = []
    problems: list[str] = []
    for album in manifest["albums"]:
        folder = next((d for d in source.iterdir() if d.is_dir() and key(d.name) == key(album["name"])), None)
        if folder is None:
            problems.append(f"no folder for the album {album['name']!r}")
            continue
        songs = {key(f.stem): f for f in folder.iterdir() if f.suffix.lower() in AUDIO}
        target = OST / album["folder"]
        for number, title in enumerate(album["tracks"], 1):
            found = songs.pop(key(title), None)
            if found is None:
                problems.append(f"{album['name']}: no file for {title!r}")
            else:
                plan.append((found, target / f"{number:02d}{found.suffix.lower()}"))
        problems += [f"{album['name']}: a file that is in no list: {f.name}" for f in songs.values()]
        covers = sorted((f for f in folder.iterdir() if f.suffix.lower() in IMAGES), key=lambda f: "cover" not in f.stem.lower())
        if covers:
            plan.append((covers[0], target / f"cover{covers[0].suffix.lower()}"))
    for line in problems:
        print("!", line)
    if any("no file" in p or "no folder" in p for p in problems):
        print("Nothing was copied.")
        return 1
    for album in manifest["albums"]:  # a second import replaces the first: no "07.m4a" next to "07.mp3"
        target = OST / album["folder"]
        if target.is_dir():
            for old in target.iterdir():
                if old.suffix.lower() in AUDIO | IMAGES:
                    old.unlink()
    for found, to in plan:
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(found, to)
    print(f"Copied {len(plan)} files to {OST}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        print(__doc__)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))
