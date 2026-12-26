"""DroneDesk's side of the voice-conversion worker (see scripts/rvc_worker.py).

The worker lives in its own Python environment (.venv-rvc: torch, faiss, ...) so DroneDesk's
environment stays small. This client starts it hidden, keeps it loaded, and turns
"speech in, same speech in Uzi's voice out" into a plain function call. Converted
phrases are cached on disk, so anything she says twice costs nothing the second time.

There is no fallback here: if the worker cannot start or a conversion fails, the caller
gets RvcError and DroneDesk says nothing rather than speaking in a different voice.
"""

from __future__ import annotations

import hashlib
import logging
import os
import struct
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("dronedesk.rvc")
OUT_RATE = 24000
CACHE_FILES = 400
PITCH_BIAS = 100  # the pitch travels as an unsigned number (see scripts/rvc_worker.py)


_NORMAL, _BELOW_NORMAL = 0x20, 0x4000


def set_priority(proc: subprocess.Popen | None, normal: bool) -> None:
    """Windows only: the worker idles at below-normal so it never slows the recogniser, and runs at normal while she
    speaks. At below-normal a launching browser took the processor away: 13.9 s to convert 0.7 s of speech on
    2026-12-20 (nori.log), against ~2 s for 1.5 s measured alone. Failure changes nothing but the speed."""
    if os.name != "nt" or proc is None or proc.poll() is not None:
        return
    try:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass(ctypes.c_void_p(int(proc._handle)), _NORMAL if normal else _BELOW_NORMAL)
    except Exception:  # noqa: BLE001
        log.debug("could not change the voice worker's priority", exc_info=True)


class RvcError(Exception):
    """Carries a Russian, user-facing message."""


class RvcClient:
    def __init__(self, python: str, folder: str, root: str, pitch: int, threads: int, cache_dir: Path | None,
                 log_path: Path | None = None, startup_timeout: float = 180.0,
                 worker_script: str | None = None, device: str = "auto") -> None:
        self.device = device
        self.python, self.folder, self.root = python, folder, root
        self.pitch, self.threads = pitch, threads
        self.cache_dir = cache_dir
        self.log_path = log_path
        self.startup_timeout = startup_timeout
        self.worker_script = worker_script or str(Path(root) / "scripts" / "rvc_worker.py")
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._log_file = None
        self._signature = ""
        self.last_used = time.monotonic()  # the last phrase it converted, or its start
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        """Start the worker and wait until the model is loaded (the first time ~20 s)."""
        with self._lock:
            self._start_locked()

    def _start_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._log_file = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL
        command = [self.python, "-X", "utf8", self.worker_script, "--folder", self.folder, "--root", self.root,
                   "--pitch", str(self.pitch), "--threads", str(self.threads),
                   *(["--device", self.device] if self.device != "auto" else [])]
        # faiss brings its own OpenBLAS, which on import reserves a buffer for every processor thread: measured
        # +1141 MB of committed memory on this laptop, +18 MB with one thread. The index here has a few thousand
        # vectors, and torch (the real work) has its own thread pool, which this does not touch.
        environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1"}
        try:
            self._proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log_file,
                                          env=environment,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                          | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        except OSError as error:
            raise RvcError("Не удалось запустить преобразователь голоса.") from error
        try:
            ready = self._read_exactly(4, self.startup_timeout)
        except ValueError:
            ready = b""
        if ready != b"RDY1":
            self._kill()
            raise RvcError("Преобразователь голоса не загрузился. Подробности — в журнале rvc.log.")
        self._signature = self._model_signature()
        self.last_used = time.monotonic()
        log.info("voice worker ready (pid %s)", self._proc.pid)

    def close(self) -> None:
        with self._lock:
            self._kill()

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                proc.kill()

    def rest(self, idle_s: float) -> bool:
        """Close the worker when it has converted nothing for `idle_s` seconds: ~1.8 GB back to the computer. Phrases
        stored on disk still play (no worker is needed for them) and the next new one starts it again. Never waits: if
        the worker is starting or converting, it is not idle. True when it was closed."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if not self.alive or time.monotonic() - self.last_used < idle_s:
                return False
            self._kill()
        finally:
            self._lock.release()
        log.info("voice converter unloaded after %.0f min without a new phrase", idle_s / 60)
        return True

    def start_in_background(self) -> None:
        """She was called: a resting worker starts loading now, so the answer does not wait for all of it."""
        if self.alive:
            return

        def go() -> None:
            try:
                started = time.perf_counter()
                self.start()
                log.info("voice converter back in %.1f s", time.perf_counter() - started)
            except RvcError as error:
                log.error("voice converter failed to come back: %s", error)  # the phrase that needs it says so

        threading.Thread(target=go, name="dronedesk-rvc-warm", daemon=True).start()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def load_model(self, folder: str, pitch: int) -> None:
        """Re-voice with another character's model. A running worker loads it in place (a few seconds: torch and the
        pitch/feature networks stay loaded); with no worker running, the next start uses it. A failure leaves the
        client without a worker, never with the previous voice standing in."""
        with self._lock:
            self.folder, self.pitch = folder, pitch
            if not self.alive:
                self._start_locked()
                return
            path = folder.encode("utf-8")
            try:
                self._proc.stdin.write(b"MDL1" + struct.pack("<II", pitch + PITCH_BIAS, len(path)) + path)
                self._proc.stdin.flush()
                status = self._read_exactly(4, self.startup_timeout)
                if status == b"ERR1":
                    size = struct.unpack("<I", self._read_exactly(4, 10))[0]
                    detail = self._read_exactly(size, 10).decode("utf-8", "replace")
                    self._kill()
                    raise RvcError("Не удалось загрузить голос: " + detail)
                if status != b"RDY1":
                    self._kill()
                    raise RvcError("Преобразователь голоса ответил непонятно.")
            except (OSError, struct.error, ValueError) as error:
                self._kill()
                raise RvcError("Преобразователь голоса перестал отвечать.") from error
            self._signature = self._model_signature()
            log.info("voice model changed: %s (pitch %+d)", Path(folder).name, pitch)

    # ----------------------------------------------------------- converting

    def convert(self, audio: np.ndarray, rate: int) -> np.ndarray:
        """float32 mono speech -> float32 mono speech in the target voice at 24 kHz."""
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        key = self._key(audio, rate)
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        with self._lock:
            if not self.alive:
                log.warning("voice worker is not running; restarting it")
                self._start_locked()
            proc = self._proc
            set_priority(proc, True)
            try:
                proc.stdin.write(b"RVC1" + struct.pack("<II", rate, len(audio)) + audio.tobytes())
                proc.stdin.flush()
                status = self._read_exactly(4, 120)
                size = struct.unpack("<I", self._read_exactly(4, 10))[0]
                if status == b"OK01":
                    out = np.frombuffer(self._read_exactly(size * 4, 30), np.float32).copy()
                elif status == b"ERR1":
                    raise RvcError("Голос не сработал: " + self._read_exactly(size, 10).decode("utf-8", "replace"))
                else:
                    raise RvcError("Преобразователь голоса ответил непонятно.")
            except (OSError, struct.error, ValueError) as error:
                self._kill()  # a half-read answer would corrupt the next one: start fresh next time
                raise RvcError("Преобразователь голоса перестал отвечать.") from error
            finally:
                set_priority(proc, False)
                self.last_used = time.monotonic()
        self._cache_put(key, out)
        return out

    def _read_exactly(self, count: int, timeout: float) -> bytes:
        """Read `count` bytes from the worker or raise; a watchdog kills a worker that hangs."""
        proc = self._proc
        if proc is None:
            raise ValueError("no worker")
        timer = threading.Timer(timeout, lambda: proc.kill())
        timer.start()
        try:
            data = proc.stdout.read(count)
        finally:
            timer.cancel()
        if data is None or len(data) < count:
            raise ValueError("worker closed")
        return data

    # ---------------------------------------------------------------- cache

    def _model_signature(self) -> str:
        parts = []
        for path in sorted(Path(self.folder).glob("*")):
            if path.suffix in (".pth", ".index"):
                stat = path.stat()
                parts.append(f"{path.name}:{stat.st_size}:{int(stat.st_mtime)}")
        return "|".join(parts) + f"|pitch={self.pitch}|engine=2"  # engine=2: short padding (rvc_engine.PAD_SECONDS)

    def _key(self, audio: np.ndarray, rate: int) -> str:
        digest = hashlib.sha1()
        digest.update((self._signature or self._model_signature()).encode())
        digest.update(struct.pack("<I", rate))
        digest.update((audio * 32767).astype(np.int16).tobytes())
        return digest.hexdigest()

    def _cache_get(self, key: str) -> np.ndarray | None:
        if self.cache_dir is None:
            return None
        path = self.cache_dir / f"{key}.npy"
        try:
            if path.is_file():
                path.touch()
                return np.load(path, allow_pickle=False).astype(np.float32)
        except (OSError, ValueError):
            pass
        return None

    def _cache_put(self, key: str, audio: np.ndarray) -> None:
        if self.cache_dir is None:
            return
        try:
            np.save(self.cache_dir / f"{key}.npy", audio.astype(np.float16), allow_pickle=False)
            files = sorted(self.cache_dir.glob("*.npy"), key=lambda p: p.stat().st_mtime)
            for old in files[:-CACHE_FILES]:
                old.unlink(missing_ok=True)
        except OSError:
            pass
