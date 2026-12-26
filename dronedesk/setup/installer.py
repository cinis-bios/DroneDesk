"""Installs the parts the user ticked, one after another, and says how far it got.

* files: HTTP downloads into a ".part" file that a later run continues (Range), checked against the size in the catalog
  before it is renamed into place. Nothing half-downloaded ever sits where DroneDesk looks for a model.
* ollama: the local Ollama server's /api/pull (progress per layer). Ollama itself is the user's to install.
* venv: a Python environment of its own (RVC, XTTS) made with the Python DroneDesk runs on, then pip. A marker file says
  it is unfinished until pip is done, so an interrupted install is never taken for a working one.
* import: the drone voice pack, copied from a folder the user points to (it is not downloadable).

Every step checks `cancel`; a cancelled or failed part leaves what it needs for a later retry, and the parts that need it
are skipped (never installed half-working). Events go to `on_event` from the worker thread.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import catalog

log = logging.getLogger("dronedesk.setup")
CHUNK = 1 << 20
OLLAMA = "http://127.0.0.1:11434"
UNFINISHED = ".dronedesk-installing"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Cancelled(Exception):
    pass


class InstallError(Exception):
    def __init__(self, text: tuple[str, str], code: str = "") -> None:
        super().__init__(text[1])
        self.text, self.code = text, code


@dataclass
class Event:
    part: str
    state: str  # "working" | "done" | "there" | "failed" | "skipped" | "cancelled"
    done: int = 0  # bytes (or steps) so far
    total: int = 0  # 0: not known yet
    text: tuple[str, str] = ("", "")  # (Russian, English): what it is doing, or what went wrong
    code: str = ""  # "no_ollama" | "no_python" | "net" | ... for the window to offer the right button


def unfinished(root: Path, venv: str) -> bool:
    return (root / venv / UNFINISHED).exists()


class Installer:
    def __init__(self, parts: list[str], on_event: Callable[[Event], None], root: Path = catalog.ROOT,
                 cancel: threading.Event | None = None, opener=urllib.request.urlopen, popen=subprocess.Popen,
                 python: str | None = None, installed=catalog.installed, ollama_exe: str | None = None) -> None:
        self.parts, self.on_event, self.root = catalog.needs(parts), on_event, root
        self.cancel = cancel or threading.Event()
        self.opener, self.popen = opener, popen
        self.python = python or getattr(sys, "_base_executable", "") or sys.executable
        self.installed = installed
        self.ollama_exe = ollama_exe if ollama_exe is not None else (
            shutil.which("ollama") or str(Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"))
        self.results: dict[str, str] = {}

    # ------------------------------------------------------------------ the run

    def run(self) -> dict[str, str]:
        for part_id in self.parts:
            part = catalog.BY_ID[part_id]
            missing = [r for r in part.requires if self.results.get(r) not in ("done", "there")]
            if missing:
                self._finish(part_id, "skipped", ("Не установлено то, что ему нужно.", "What it needs isn't installed."))
                continue
            if self.installed(part, self.root):
                self._finish(part_id, "there")
                continue
            if self.cancel.is_set():
                self._finish(part_id, "cancelled")
                continue
            try:
                self._install(part)
                self._finish(part_id, "done")
            except Cancelled:
                self._finish(part_id, "cancelled")
            except InstallError as error:
                log.warning("setup: %s failed: %s", part_id, error)
                self._finish(part_id, "failed", error.text, error.code)
            except Exception as error:  # noqa: BLE001 - one part failing never stops the others
                log.exception("setup: %s failed", part_id)
                self._finish(part_id, "failed", (f"Ошибка: {type(error).__name__}: {error}", f"Error: {type(error).__name__}: {error}"))
        return self.results

    def _finish(self, part_id: str, state: str, text=("", ""), code: str = "") -> None:
        self.results[part_id] = state
        self.on_event(Event(part_id, state, text=text, code=code))

    def _install(self, part: catalog.Part) -> None:
        if part.kind == "import":
            raise InstallError(("Укажите папку с набором голосов.", "Point to your voice pack folder."), "need_pack")
        if part.kind == "external":
            raise InstallError(part.note, "external")
        if part.kind == "ollama":
            self._pull(part)
            return
        total = sum(f.size for f in part.files)
        done = 0
        for file in part.files:
            done = self._download(part.id, file, done, total)
        if part.kind == "venv":
            self._venv(part)

    # ------------------------------------------------------------- downloads

    def _download(self, part_id: str, file: catalog.File, before: int, total: int) -> int:
        target = self.root / file.target
        if file.there(self.root):
            return before + file.size
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        have = partial.stat().st_size if partial.exists() else 0
        if have > file.size:
            partial.unlink()
            have = 0
        request = urllib.request.Request(file.url, headers={"User-Agent": "DroneDesk-setup", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            answer = self.opener(request, timeout=60)
        except urllib.error.HTTPError as error:
            if error.code == 416 and have == file.size:  # the whole file was already there
                partial.replace(target)
                return before + file.size
            raise InstallError((f"Сервер ответил {error.code} на {file.url}", f"The server answered {error.code} for {file.url}"), "net") from error
        except (urllib.error.URLError, OSError) as error:
            raise InstallError(("Нет связи с сервером. Проверьте интернет и нажмите «Повторить».",
                                "Can't reach the server. Check the internet and press Retry."), "net") from error
        with answer:
            mode = "ab" if have and getattr(answer, "status", 200) == 206 else "wb"
            got = have if mode == "ab" else 0
            last = 0.0
            with open(partial, mode) as out:
                while True:
                    if self.cancel.is_set():
                        raise Cancelled
                    try:
                        block = answer.read(CHUNK)
                    except OSError as error:
                        raise InstallError(("Загрузка прервалась. «Повторить» продолжит с того же места.",
                                            "The download broke off. Retry continues where it stopped."), "net") from error
                    if not block:
                        break
                    out.write(block)
                    got += len(block)
                    now = time.monotonic()
                    if now - last > 0.15:
                        last = now
                        self.on_event(Event(part_id, "working", before + got, total, (target.name, target.name)))
        if got != file.size:
            raise InstallError((f"{target.name}: получено {got} байт из {file.size}. «Повторить» продолжит.",
                                f"{target.name}: got {got} of {file.size} bytes. Retry continues."), "net")
        partial.replace(target)
        return before + file.size

    # ---------------------------------------------------------------- Ollama

    def _ollama_up(self) -> bool:
        try:
            with self.opener(f"{OLLAMA}/api/version", timeout=2):
                return True
        except (OSError, ValueError):
            return False

    def _pull(self, part: catalog.Part) -> None:
        if not self._ollama_up():
            exe = self.ollama_exe
            if exe and Path(exe).is_file():
                self.popen([exe, "serve"], creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(20):
                    if self.cancel.wait(0.5):
                        raise Cancelled
                    if self._ollama_up():
                        break
            if not self._ollama_up():
                raise InstallError(("Ollama не установлена. Установите её с ollama.com и нажмите «Повторить».",
                                    "Ollama isn't installed. Install it from ollama.com and press Retry."), "no_ollama")
        body = json.dumps({"model": part.model, "stream": True}).encode()
        request = urllib.request.Request(f"{OLLAMA}/api/pull", data=body, headers={"Content-Type": "application/json"})
        layers: dict[str, tuple[int, int]] = {}
        try:
            with self.opener(request, timeout=120) as answer:
                for raw in answer:
                    if self.cancel.is_set():
                        raise Cancelled
                    try:
                        step = json.loads(raw)
                    except ValueError:
                        continue
                    if step.get("error"):
                        raise InstallError((f"Ollama: {step['error']}", f"Ollama: {step['error']}"), "ollama")
                    if step.get("digest") and step.get("total"):
                        layers[step["digest"]] = (int(step.get("completed") or 0), int(step["total"]))
                    status = str(step.get("status", ""))
                    self.on_event(Event(part.id, "working", sum(c for c, _ in layers.values()),
                                        sum(t for _, t in layers.values()), (status, status)))
        except (urllib.error.URLError, OSError) as error:
            raise InstallError(("Ollama перестала отвечать. Нажмите «Повторить».", "Ollama stopped answering. Press Retry."), "ollama") from error

    # ---------------------------------------------------- Python environments

    def _venv(self, part: catalog.Part) -> None:
        folder = self.root / part.venv
        python = folder / "Scripts" / "python.exe"
        marker = folder / UNFINISHED
        if not python.is_file():
            if not Path(self.python).is_file():
                raise InstallError(("Не найден Python 3.12.", "Python 3.12 wasn't found."), "no_python")
            self._command(part.id, [self.python, "-m", "venv", str(folder)], ("Создаю окружение Python", "Creating the Python environment"))
        marker.write_text("pip install not finished", encoding="utf-8")
        self._command(part.id, [str(python), "-m", "pip", "install", "--upgrade", "pip"], ("Обновляю pip", "Updating pip"))
        self._command(part.id, [str(python), "-m", "pip", "install", "-r", str(self.root / part.requirements),
                                "--extra-index-url", "https://download.pytorch.org/whl/cpu"],
                      ("Ставлю библиотеки (несколько минут)", "Installing libraries (a few minutes)"), part.extra_mb)
        marker.unlink(missing_ok=True)

    def _command(self, part_id: str, command: list[str], what: tuple[str, str], estimate_mb: float = 0) -> None:
        self.on_event(Event(part_id, "working", 0, 0, what))
        process = self.popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             creationflags=NO_WINDOW, cwd=str(self.root))
        tail: list[str] = []
        steps = 0
        got_mb = 0.0
        for line in process.stdout:
            if self.cancel.is_set():
                process.kill()
                raise Cancelled
            line = line.strip()
            if not line:
                continue
            tail = (tail + [line])[-8:]
            if line.startswith(("Collecting", "Downloading", "Installing", "Successfully")):
                steps += 1
                got_mb += downloaded_mb(line)
                # pip announces each download's size: measured against the part's expected size, the bar can move
                # (never past 95 %, the estimate is not exact); without an estimate it stays a busy bar
                total = estimate_mb * 2**20 if estimate_mb else 0
                done = min(got_mb, estimate_mb * 0.95) * 2**20 if estimate_mb else steps
                self.on_event(Event(part_id, "working", int(done), int(total), (f"{what[0]}: {line[:90]}", f"{what[1]}: {line[:90]}")))
        if process.wait() != 0:
            log.warning("setup command failed: %s\n%s", command, "\n".join(tail))
            raise InstallError((f"{what[0]}: не получилось. {tail[-1] if tail else ''}", f"{what[1]}: failed. {tail[-1] if tail else ''}"), "pip")


_SIZE = re.compile(r"\(([\d.]+)\s*(kB|KB|MB|GB)\)")


def downloaded_mb(line: str) -> float:
    """The size pip announces on a "Downloading x.whl (204.4 MB)" line, in MB; 0 for any other line."""
    if not line.startswith("Downloading"):
        return 0.0
    found = _SIZE.search(line)
    if not found:
        return 0.0
    value, unit = float(found.group(1)), found.group(2).upper()
    return value / 1024 if unit == "KB" else value * 1024 if unit == "GB" else value


# ------------------------------------------------------------------ removing

def removable(part: catalog.Part) -> bool:
    """What DroneDesk downloaded itself can be removed again. The voice pack (the user's own files) and Chatterbox
    (a separate install) are never touched."""
    return part.kind in ("files", "ollama", "venv")


def remove(part: catalog.Part, root: Path = catalog.ROOT, ollama_delete=None) -> float:
    """Delete one part to free the disk. Returns the MB freed (as measured on disk; the Ollama model as estimated).
    Only the part's own files: a downloaded file, its venv folder, or its Ollama model."""
    if not removable(part):
        raise ValueError(f"{part.id} is not removable")
    freed = 0
    for file in part.files:
        path = root / file.target
        if path.is_file():
            freed += path.stat().st_size
            path.unlink()
        for leftover in (path.with_name(path.name + ".part"),):
            leftover.unlink(missing_ok=True)
    if part.kind == "venv":
        folder = root / part.venv
        if folder.is_dir():
            freed += sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
            shutil.rmtree(folder)
    mb = freed / 2**20
    if part.kind == "ollama":
        (ollama_delete or _ollama_delete)(part.model)
        mb += part.extra_mb
    log.info("removed %s, %.0f MB freed", part.id, mb)
    return mb


def _ollama_delete(model: str) -> None:
    request = urllib.request.Request("http://127.0.0.1:11434/api/delete", data=json.dumps({"model": model}).encode(),
                                     method="DELETE", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30):
        pass


# --------------------------------------------------------------- voice pack

def import_pack(source: Path, root: Path = catalog.ROOT) -> list[str]:
    """Copy a drone voice pack (the layout of models/rvc: <id>/ and en/<id>/ with .pth and .index files, optionally
    rmvpe.pt and hubert_base/) into place. Returns the drones found; [] when the folder holds no voice of theirs.
    A folder named after one drone (uzi/ with Uzi's .pth inside) is taken as that drone's Russian voice."""
    source = Path(source)
    target = root / "models" / "rvc"
    found: list[str] = []

    def take(folder: Path, into: Path, drone: str) -> None:
        files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".pth", ".index")]
        if any(f.suffix.lower() == ".pth" for f in files):
            into.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy2(f, into / f.name)
            if drone not in found:
                found.append(drone)

    if source.name.lower() in catalog.DRONES:
        take(source, target / source.name.lower(), source.name.lower())
        return found
    for drone in catalog.DRONES:
        if (source / drone).is_dir():
            take(source / drone, target / drone, drone)
        if (source / "en" / drone).is_dir():
            take(source / "en" / drone, target / "en" / drone, drone)
    if found:
        if (source / "rmvpe.pt").is_file() and not (target / "rmvpe.pt").is_file():
            shutil.copy2(source / "rmvpe.pt", target / "rmvpe.pt")
        if (source / "hubert_base").is_dir() and not (target / "hubert_base").is_dir():
            shutil.copytree(source / "hubert_base", target / "hubert_base")
    return found
