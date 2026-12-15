"""Who may run a tool without asking: deterministic, and the language model has no part in it.

- READ and LOCAL tools run at once.
- SENSITIVE tools (changing something that exists) ask first, unless the user granted that one tool in the settings
  (`productivity.grants`: a list of tool ids, e.g. "files.move" for someone who moves files all day).
- HIGH tools (send, delete, share) ask every time. A grant for one of them is ignored, and the log says so.
- A call proposed by the language model asks before any SENSITIVE tool, grant or not.
"""

from __future__ import annotations

import logging
from typing import Iterable

from ..tools.base import Access, Tool

log = logging.getLogger("dronedesk.permissions")


class Permissions:
    def __init__(self, grants: Iterable[str] = ()) -> None:
        self.grants = set(grants)

    def needs_confirmation(self, tool: Tool, from_model: bool = False) -> bool:
        if tool.access is Access.HIGH:
            if tool.id in self.grants:
                log.warning("a grant for the high-risk tool %s is ignored: it always asks", tool.id)
            return True
        if tool.access is Access.SENSITIVE:
            return from_model or tool.id not in self.grants
        return False

    def question(self, tool: Tool, params: dict) -> str:
        """What is asked, built from the validated parameters: the user sees exactly what will happen."""
        if tool.confirm_text is not None:
            return tool.confirm_text(params)
        return f"Подтвердите: {tool.description.lower()}?"
