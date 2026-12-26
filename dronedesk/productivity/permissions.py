"""Who may run a tool, and whether it asks first: deterministic, and the language model has no part in it.

Every action has one rule, chosen by the user on the Permissions page: Allow, Ask or Never.

- The standard rule comes from the tool's access class: READ and LOCAL tools are allowed, SENSITIVE (changing something
  that exists) and HIGH (send, delete, share) ask.
- The old `productivity.grants` list still counts: a SENSITIVE tool named there is allowed (someone who moves files all
  day). A rule set on the Permissions page wins over it.
- Never: the action does not run at all, whoever asks for it (a voice command, a plan, the model, the agent).
- Floors that no rule lowers:
  * a HIGH tool always asks (an Allow for it is refused, and the log says so);
  * an action proposed by the language model (the conversation or the agent) asks before any SENSITIVE or HIGH tool;
  * once the agent has read something from outside (a page, a mail, a file, the clipboard) everything it does after
    that, except reading, asks: text it read could be an injected instruction, so it never acts on such text unseen.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Callable, Iterable

from ..tools.base import Access, Tool

log = logging.getLogger("dronedesk.permissions")


class Rule(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    NEVER = "never"


def standard(tool: Tool) -> Rule:
    """The rule a tool has until the user chooses another."""
    return Rule.ALLOW if tool.access in (Access.READ, Access.LOCAL) else Rule.ASK


def choices(tool: Tool) -> tuple[Rule, ...]:
    """The rules the user may choose for this tool: a HIGH one cannot be allowed to run without asking."""
    return (Rule.ASK, Rule.NEVER) if tool.access is Access.HIGH else (Rule.ALLOW, Rule.ASK, Rule.NEVER)


def _rule_of(value) -> Rule | None:
    try:
        return Rule(str(value))
    except ValueError:
        return None


class Permissions:
    def __init__(self, grants: Iterable[str] = (), rules: dict | None = None,
                 on_change: Callable[[dict[str, str]], None] | None = None) -> None:
        self.grants = set(grants)
        self.rules: dict[str, Rule] = {}
        for tool_id, value in (rules or {}).items():
            rule = _rule_of(value)
            if rule is None:
                log.warning("unknown rule %r for %s ignored", value, tool_id)
                continue
            self.rules[str(tool_id)] = rule
        self.on_change = on_change  # (the rules as the settings keep them) -> save the settings

    # ------------------------------------------------------------------ the rule of one tool

    def rule(self, tool: Tool) -> Rule:
        chosen = self.rules.get(tool.id)
        if chosen is None:
            chosen = Rule.ALLOW if tool.access is Access.SENSITIVE and tool.id in self.grants else standard(tool)
        if chosen is Rule.ALLOW and tool.access is Access.HIGH:
            if tool.id in self.grants or tool.id in self.rules:
                log.warning("an Allow for the high-risk tool %s is ignored: it always asks", tool.id)
            return Rule.ASK
        return chosen

    def set_rule(self, tool: Tool, rule: Rule) -> Rule:
        """The user's choice; returns the rule that holds now (a refused Allow for a HIGH tool stays Ask)."""
        rule = Rule(rule)
        if rule not in choices(tool):
            rule = Rule.ASK
        if rule is standard(tool) and not (tool.access is Access.SENSITIVE and tool.id in self.grants):
            self.rules.pop(tool.id, None)  # the standard is not written down: a later change of the standard reaches it
        else:
            self.rules[tool.id] = rule
        self._changed()
        return self.rule(tool)

    def reset(self) -> None:
        """Every tool back to its standard rule (the grants list is left as it is)."""
        self.rules.clear()
        self._changed()

    def snapshot(self) -> dict[str, str]:
        return {tool_id: rule.value for tool_id, rule in sorted(self.rules.items())}

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change(self.snapshot())
            except Exception:  # noqa: BLE001 - saving must never break a command
                log.exception("the rules could not be saved")

    # ------------------------------------------------------------------ the decisions

    def blocked(self, tool: Tool) -> str:
        """"" when the tool may run (perhaps after asking), else what to tell the user."""
        if self.rule(tool) is Rule.NEVER:
            from ..i18n import T

            return T("Это действие запрещено в разделе «Разрешения».", "That action is set to Never on the Permissions page.")
        return ""

    def needs_confirmation(self, tool: Tool, from_model: bool = False, tainted: bool = False) -> bool:
        rule = self.rule(tool)
        if rule is Rule.NEVER:
            return True  # callers check `blocked` first; asking is the safe answer for one that did not
        if tool.access is Access.HIGH:
            if tool.id in self.grants:
                log.warning("a grant for the high-risk tool %s is ignored: it always asks", tool.id)
            return True
        if from_model and tool.access is Access.SENSITIVE:
            return True
        if tainted and tool.access is not Access.READ:
            return True
        return rule is Rule.ASK

    def question(self, tool: Tool, params: dict) -> str:
        """What is asked, built from the validated parameters: the user sees exactly what will happen."""
        if tool.confirm_text is not None:
            return tool.confirm_text(params)
        return f"Подтвердите: {tool.description.lower()}?"
