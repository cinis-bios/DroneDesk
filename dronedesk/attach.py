"""A file attached to the chat (docs/V3_PLAN.md, Part D): she sums it up with the local model only.

It goes the way of "перескажи документ" (the `docs.summarize` tool: Word, PDF, text; the model reads at most its first
3500 characters and says so when the file was longer), through the assistant, so the permissions and her manner apply.
Nothing is copied or kept; the file is read where it is. Pictures are refused honestly: the local model reads text only.
"""

from __future__ import annotations

from pathlib import Path

from .commands.outcomes import Call
from .i18n import T

SIZE_CAP = 20 * 1024 * 1024  # bigger than this is not read at all (a 3500-character summary would not be worth the wait)
PICTURES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic"}


def check(path: str) -> str:
    """Why this file cannot be attached ("" = it can)."""
    file = Path(path)
    if not file.is_file():
        return T("Не нашла этот файл.", "I can't find that file.")
    if file.suffix.lower() in PICTURES:
        return T("Картинки я пока не читаю: локальная модель понимает только текст.",
                 "I can't read pictures yet: the local model only understands text.")
    try:
        size = file.stat().st_size
    except OSError:
        return T("Не получилось открыть файл.", "I couldn't open the file.")
    if size > SIZE_CAP:
        return T("Файл больше 20 МБ: такой я не перескажу.", "The file is over 20 MB: too big for me to sum up.")
    if size == 0:
        return T("Файл пустой.", "The file is empty.")
    return ""


def run(app, path: str) -> None:
    """The chat's paper clip: show the file as the user's message, then her summary (or why not)."""
    file = Path(path)
    shown = T(f"Файл: {file.name} — перескажи", f"File: {file.name} — sum it up")
    problem = check(path)
    if problem:
        app.chat_log.me(shown, "file")
        app.chat_log.her(problem, "error", app.assistant.character.id)
        return
    app.assistant.run_call(Call("docs.summarize", {"path": str(file)}, "chip"), shown=shown)
