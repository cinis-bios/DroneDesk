"""code.run: the agent's Python, run in the sandbox (dronedesk/sandbox): no network, its own folder, a few limits.

It asks before every run when the agent proposes it (agent/catalog.py ALWAYS_ASK). Input files come only from the folders
approved for file tools, and are copied in: the code never sees the originals. What it prints is text from a program the
model wrote, perhaps about outside text, so after it the run counts as having read outside text (catalog._READS_OUTSIDE).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from ..i18n import T
from .base import Access, Param, Result, Tool

log = logging.getLogger("dronedesk.tools.code")

MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_INPUTS = 5
SHOWN = 1500  # characters of output handed back to the model


def register(registry, sandbox: Callable[[], object], check_path: Callable[[str], Path] | None = None,
             available: Callable[[], str] | None = None) -> None:
    """`sandbox`: () -> Sandbox, made on first use (the one-time folder setup happens then, not at start).
    `check_path`: the file tools' guard (productivity/files.py check): an approved path, or it raises."""
    lock = threading.Lock()  # one run at a time: the processor is shared with her hearing

    def run(code: str, inputs: list | None = None, cancel=None) -> Result:
        files: dict[str, bytes] = {}
        for raw in (inputs or [])[:MAX_INPUTS]:
            if check_path is None:
                return Result.fail(T("Файлы в песочницу сейчас не передать.", "Files can't be passed to the sandbox now."))
            try:
                path = Path(check_path(str(raw)))
            except Exception:  # noqa: BLE001 - PathRefused and friends: the reason is the same for the user
                return Result.fail(T(f"Файл «{Path(str(raw)).name}» не в разрешённых папках.",
                                     f"The file “{Path(str(raw)).name}” isn't in an approved folder."))
            if not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
                return Result.fail(T(f"Файл «{path.name}» не найден или больше 10 МБ.",
                                     f"The file “{path.name}” is missing or larger than 10 MB."))
            files[path.name] = path.read_bytes()
        with lock:
            try:
                outcome = sandbox().run(code, files, cancel=cancel)
            except Exception as error:  # noqa: BLE001 - SandboxError, OSError: never an exception out of a tool
                log.warning("sandbox failed: %s", error)
                return Result.fail(T("Песочница не запустилась.", "The sandbox didn't start."), detail=str(error))
        shown = outcome.stdout.strip()
        if len(shown) > SHOWN:
            shown = shown[:SHOWN] + "…"
        data = {"stdout": shown, "files": outcome.files[:20], "folder": str(outcome.folder)}
        if outcome.ok:
            say = T("Скрипт выполнен.", "The script ran.")
            if outcome.files:
                say = T(f"Скрипт выполнен, файлов: {len(outcome.files)}.", f"The script ran and made {len(outcome.files)} file(s).")
            return Result.done(say, detail=shown, data=data)
        error_tail = outcome.stderr.strip().splitlines()[-1:] if outcome.stderr.strip() else []
        data["error"] = (error_tail[0] if error_tail else "")[:300]
        why = {"timeout": T("Скрипт работал слишком долго и остановлен.", "The script ran too long and was stopped."),
               "memory": T("Скрипту не хватило памяти.", "The script ran out of memory."),
               "cancelled": T("Скрипт остановлен.", "The script was stopped.")}.get(outcome.reason,
                                                                                  T("Скрипт завершился с ошибкой.",
                                                                                    "The script failed."))
        return Result.fail(why, detail=data["error"], data=data)

    def question(params: dict) -> str:
        lines = len(str(params.get("code", "")).splitlines())
        extra = len(params.get("inputs") or [])
        files = T(f", файлов: {extra}", f", {extra} file(s)") if extra else ""
        return T(f"Запустить скрипт в песочнице (строк: {lines}{files}, без интернета)?",
                 f"Run a script in the sandbox ({lines} lines{files}, no internet)?")

    registry.register(Tool(
        "code.run",
        "Выполнить код на Python в песочнице: без интернета, только своя папка; вернёт то, что код напечатал (print) "
        "и какие файлы создал. Только стандартная библиотека Python. Для расчётов и обработки текста или файлов.",
        run,
        {"code": Param(str, max_length=20_000, description="Python source; print() the answer"),
         "inputs": Param(list, required=False, max_length=MAX_INPUTS,
                         description="paths of files to copy next to the script (approved folders only)")},
        access=Access.LOCAL, confirm_text=question, category="code", timeout_s=None, available=available,
        returns="stdout, files, folder"))
