"""Phrases of docs/V3_PLAN.md Part F (after Telegram's Dictator): the journal in words (F6), rules by voice (F3: refused
when they loosen, kept when they tighten), and watches and repeats (F4). Same style as workspace.py: each rule claims a
phrase or leaves it alone. English phrases come here through commands/english.py as their Russian forms.
"""

from __future__ import annotations

import re

from .. import rules_voice
from ..i18n import T
from .outcomes import Call, Outcome, Reply

_JOURNAL = re.compile(
    r"что\s+ты\s+(?:сегодня\s+|за\s+сегодня\s+|за\s+день\s+)?(?:сделала?|делала?|натворила?|успела?)(?:\s+(?:сегодня|за\s+сегодня|за\s+день))?"
    r"|(?:покажи|открой|прочитай)\s+(?:свой\s+|мой\s+)?журнал(?:\s+действий)?|журнал\s+действий"
    r"|что\s+ты\s+(?:сегодня\s+)?(?:запускала?|выполняла?)")


class PartFRules:
    def _part_f(self, t: str) -> Outcome | None:
        if _JOURNAL.fullmatch(t):
            return Call("assistant.journal", intent="assistant.journal")
        page = rules_voice.loosening_ru(t)
        if page:
            return Call("assistant.rules_locked", {"page": page}, intent="assistant.rules_locked")
        found = rules_voice.tightening_ru(t)
        if found:
            action, rule = found
            return Call("assistant.rules_tighten", {"action": action.key, "rule": rule}, intent="assistant.rules_tighten")
        return self._watch_phrases(t)

    # ---------------------------------------------------------------- F4: watches and repeats (dronedesk/watches.py)

    def _watch_phrases(self, t: str) -> Outcome | None:
        if _LIST.fullmatch(t):
            return Call("assistant.watches", intent="assistant.watches")
        m = _STOP.fullmatch(t)
        if m and not _PLAYER_REPEAT_OFF.fullmatch(t):  # "выключи повтор" / "repeat off" is the player's, not hers
            about = next((g for g in m.groups() if g), "")
            return Call("assistant.unwatch", {"about": about}, intent="assistant.unwatch")
        if _DOWNLOAD.fullmatch(t):
            return Call("assistant.watch", {"kind": "download", "where": "загрузки"}, intent="assistant.watch")
        m = _NEW_FILE.fullmatch(t)
        if m:
            return Call("assistant.watch", {"kind": "new_file", "where": m.group("where") or m.group("where2")},
                        intent="assistant.watch")
        m = _FOLDER.fullmatch(t)
        if m:
            where, named = m.group("where") or m.group("where2"), m.group("named") or m.group("named2")
            if self._watch_folder_words(where, named):
                return Call("assistant.watch", {"kind": "folder", "where": where}, intent="assistant.watch")
        m = _REPEAT.fullmatch(t)
        if m:
            return self._repeat_watch(m.group("every"), m.group("rest"))
        return None

    def _watch_folder_words(self, words: str, named: str | None) -> bool:
        """"следи за папкой X" always; "следи за загрузками" when the words are a folder she knows (not "следи за собой")."""
        from ..watches import KNOWN

        if named:
            return True
        words = (words or "").strip()
        if any(re.fullmatch(pattern, words) for _key, pattern, _ru, _en in KNOWN):
            return True
        resolver = getattr(self, "resolver", None)
        try:
            target = resolver.resolve(words) if resolver is not None else None
        except Exception:  # noqa: BLE001 - a broken catalog is no folder
            target = None
        return target is not None and target.kind == "folder"

    def _repeat_watch(self, every_words: str, rest: str) -> Outcome | None:
        from ..watches import interval_seconds

        every = interval_seconds(every_words)
        if every is None:
            return None
        m = _REMIND.fullmatch(rest)
        if m:
            return Call("assistant.watch", {"kind": "remind", "every": every, "what": m.group("what")}, intent="assistant.watch")
        guessing = getattr(self, "_guessing", True)
        try:
            outcome = self._single(rest, guess=False)
        finally:
            self._guessing = guessing
        if not isinstance(outcome, Call) or outcome.tool.startswith("assistant."):
            return Reply(T("Повторять я умею только одну обычную команду: например, «каждые 10 минут сделай скриншот».",
                           "I can only repeat one ordinary command, like “every 10 minutes take a screenshot”."), ok=False)
        return Call("assistant.watch", {"kind": "repeat", "every": every, "tool": outcome.tool, "params": dict(outcome.params)},
                    intent="assistant.watch")


_LIST = re.compile(r"что\s+ты\s+(?:сейчас\s+)?(?:отслеживаешь|повторяешь)|за\s+чем\s+ты\s+(?:сейчас\s+)?следишь"
                   r"|какие\s+(?:у\s+тебя\s+)?(?:слежки|повторы)|покажи\s+(?:слежки|повторы)")
_STOP = re.compile(r"(?:перестань|хватит|прекрати|больше\s+не\s+надо)\s+(?:следить|отслеживать)(?:\s+за\s+(?P<a>.+)|\s+(?P<b>.+))?"
                   r"|(?:останови|отмени|убери|выключи)\s+(?:все\s+)?(?:слежк\w*|повтор\w*)(?:\s+(?:за\s+)?(?P<c>.+))?"
                   r"|не\s+следи(?:\s+больше)?(?:\s+за\s+(?P<d>.+))?"
                   r"|(?:перестань|хватит|прекрати)\s+напоминать\s+(?:мне\s+)?(?:про\s+|о\s+|об\s+)?(?P<e>.+)")
# The player's "repeat off" (engine.py, its player rules: the same pattern). Her repeats are stopped with more words:
# "останови повторы", "выключи все повторы", "отмени повтор скриншота", "перестань следить".
_PLAYER_REPEAT_OFF = re.compile(r"(?:выключи|отключи|убери)\s+повтор\w*")
_DOWNLOAD = re.compile(r"(?:скажи|сообщи|предупреди)(?:\s+мне)?\s+когда\s+(?:закончится|завершится|докачается|скачается|загрузится)"
                       r"(?:\s+(?:загрузка|скачивание|закачка|файл|загрузки))?")
_NEW_FILE = re.compile(r"(?:скажи|сообщи|предупреди)(?:\s+мне)?\s+когда\s+(?:в|во)\s+(?P<where>.+?)\s+(?:появится|будет|окажется)\s+(?:новый\s+|какой-?нибудь\s+)?файл"
                       r"|(?:скажи|сообщи|предупреди)(?:\s+мне)?\s+когда\s+(?:появится|будет)\s+(?:новый\s+)?файл\s+(?:в|во)\s+(?P<where2>.+)")
_FOLDER = re.compile(r"(?:следи|наблюдай|присматривай|приглядывай)\s+за\s+(?P<named>папкой\s+)?(?P<where>.+)"
                     r"|(?:отслеживай|мониторь)\s+(?P<named2>папку\s+)?(?P<where2>.+)")
_REPEAT = re.compile(r"(?:каждые|каждый|каждую|раз\s+в)\s+(?P<every>(?:\S+\s+)?(?:минут\w*|час\w*|секунд\w*)|пол\s*часа)\s+(?P<rest>.+)")
_REMIND = re.compile(r"(?:напоминай|напомни|напоминать)(?:\s+мне)?\s+(?:о\s+том\s+что\s+|что\s+|чтобы\s+|про\s+|о\s+|об\s+)?(?P<what>.+)")
