"""The chat's history (docs/V3_PLAN.md, Part B): what the user typed or said and what she answered, as messages.

Kept on the GUI thread (the assistant's events reach it through the bridge), saved to `chat_log.json` in her data folder
only while memory is on (`settings.memory_enabled`), never sent anywhere, and capped so that it never grows without end.
Reply chips belong to the newest message only and are never saved: an old "Yes" must not answer a new question.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.chat")

CAP = 500  # messages kept; the oldest go first (a pinned one stays while there is room)
VERSION = 1


class ChatLog:
    def __init__(self, path: Path | None, keep: Callable[[], bool] = lambda: True, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.keep = keep  # memory on: the history is written down and read back after a restart
        self.clock = clock
        self.messages: list[dict] = self._load() if keep() else []
        self._next = max((m.get("id", 0) for m in self.messages), default=0) + 1
        self._stream: dict | None = None
        self.on_change: Callable[[str, dict | None], None] | None = None  # ("add"|"update"|"remove"|"clear", message)

    # ------------------------------------------------------------ reading and writing

    def _load(self) -> list[dict]:
        if self.path is None or not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("messages", []) if isinstance(raw, dict) else []
        except (OSError, ValueError):
            log.warning("the chat history could not be read; starting a new one")
            return []
        kept = []
        for item in items[-CAP:]:
            if isinstance(item, dict) and item.get("who") in ("me", "her") and isinstance(item.get("text"), str):
                item = {**item, "chips": [], "streaming": False}
                kept.append(item)
        return kept

    def save(self) -> None:
        """Written only while memory is on; atomically, so a crash never leaves half a file."""
        if self.path is None or not self.keep():
            return
        self._trim()
        stored = [{k: v for k, v in m.items() if k not in ("chips", "streaming")} for m in self.messages if not m.get("streaming")]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            spare = self.path.with_suffix(".tmp")
            spare.write_text(json.dumps({"version": VERSION, "messages": stored}, ensure_ascii=False), encoding="utf-8")
            os.replace(spare, self.path)
        except OSError:
            log.exception("the chat history could not be saved")

    def _trim(self) -> None:
        extra = len(self.messages) - CAP
        if extra <= 0:
            return
        drop: set[int] = set()
        for m in self.messages:  # the oldest unpinned ones first
            if len(drop) >= extra:
                break
            if not m.get("pinned"):
                drop.add(m["id"])
        for m in self.messages:  # only pinned ones left to drop: the oldest of those
            if len(drop) >= extra:
                break
            drop.add(m["id"])
        self.messages = [m for m in self.messages if m["id"] not in drop]

    # ------------------------------------------------------------ messages

    def _emit(self, what: str, message: dict | None) -> None:
        if self.on_change is not None:
            self.on_change(what, message)

    def _drop_chips(self) -> None:
        for m in reversed(self.messages):
            if m.get("chips"):
                m["chips"] = []
                self._emit("update", m)
            break  # only the newest ever has any

    def _add(self, who: str, text: str, **extra) -> dict:
        self._drop_chips()
        message = {"id": self._next, "who": who, "text": text, "t": self.clock(), "chips": [], "streaming": False,
                   "pinned": False, **extra}
        self._next += 1
        self.messages.append(message)
        self._emit("add", message)
        if len(self.messages) > CAP:
            gone = {m["id"] for m in self.messages}
            self._trim()
            for old in gone - {m["id"] for m in self.messages}:
                self._emit("remove", {"id": old})
        return message

    def me(self, text: str, via: str = "") -> dict | None:
        """What the user typed or said. The same words again right after (a hold "открой …" becoming the whole phrase,
        or a repaired reading) replace the last one instead of adding another."""
        text = text.strip()
        if not text:
            return None
        last = self.messages[-1] if self.messages else None
        if last is not None and last["who"] == "me" and self.clock() - last["t"] < 30:
            stem = last["text"].rstrip(" …").strip()
            if text == last["text"] or (stem and text.startswith(stem) and last["text"].endswith("…")):
                last["text"], last["t"] = text, self.clock()
                self._emit("update", last)
                self.save()
                return last
        message = self._add("me", text, via=via)
        self.save()
        return message

    def fix_me(self, text: str) -> dict | None:
        """A corrected reading of what was just said ("ютуб" heard, "YouTube" meant): the last message of the user,
        if she has not answered it yet."""
        text = text.strip()
        last = self.messages[-1] if self.messages else None
        if not text or last is None or last["who"] != "me":
            return self.me(text) if text else None
        last["text"] = text
        self._emit("update", last)
        self.save()
        return last

    def her(self, text: str, kind: str = "reply", drone: str = "", chips: list | None = None, mood: str = "") -> dict | None:
        """Her answer, a result, a question. While an answer is being streamed, a whole reply of the same turn is the
        stream's to show (the bubble gets it sentence by sentence; the chat already has it token by token)."""
        text = text.strip()
        if not text:
            return None
        if self._stream is not None and kind == "reply":
            return self._stream
        message = self._add("her", text, kind=kind, drone=drone, mood=mood)
        if chips:
            message["chips"] = [dict(c) for c in chips]
            self._emit("update", message)
        self.save()
        return message

    # ------------------------------------------------------------ an answer that is being written

    def stream_start(self, drone: str = "", mood: str = "") -> dict:
        if self._stream is not None:
            self.stream_abort()
        self._stream = self._add("her", "", kind="reply", drone=drone, mood=mood, streaming=True)
        return self._stream

    def stream_piece(self, piece: str) -> dict | None:
        if self._stream is None:
            self.stream_start()
        message = self._stream
        message["text"] = (message["text"] + piece) if message["text"] else piece.lstrip()
        self._emit("update", message)
        return message

    def stream_end(self, text: str = "") -> dict | None:
        """The answer is complete: `text` is what she really said (a model's words past her last sentence are dropped)."""
        message, self._stream = self._stream, None
        if message is None:
            return None
        if text.strip():
            message["text"] = text.strip()
        message["streaming"] = False
        if not message["text"].strip():
            self._remove(message)
            return None
        self._emit("update", message)
        self.save()
        return message

    def stream_abort(self) -> None:
        """Cancelled, or it turned out to be an action or a slip of the model: the half-written answer goes away."""
        message, self._stream = self._stream, None
        if message is not None:
            self._remove(message)

    @property
    def streaming(self) -> bool:
        return self._stream is not None

    def _remove(self, message: dict) -> None:
        self.messages = [m for m in self.messages if m["id"] != message["id"]]
        self._emit("remove", message)

    # ------------------------------------------------------------ the user's buttons

    def clear(self) -> None:
        """"Clear chat": everything, the file too."""
        self.messages, self._stream = [], None
        self._emit("clear", None)
        if self.path is not None:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                log.exception("the chat history file could not be removed")

    def set_pinned(self, message_id: int, on: bool) -> dict | None:
        for m in self.messages:
            if m["id"] == message_id:
                m["pinned"] = on
                self._emit("update", m)
                self.save()
                return m
        return None

    def pinned(self) -> list[dict]:
        return [m for m in self.messages if m.get("pinned")]

    def find(self, message_id: int) -> dict | None:
        return next((m for m in self.messages if m["id"] == message_id), None)

    def last_chips(self) -> list:
        return list(self.messages[-1].get("chips") or []) if self.messages else []
