"""What must never be written down: passwords, codes, card numbers, keys.

One test for every place that keeps the user's words between runs: the saved memory (productivity/memory.py) and the chat
history (ai.py, chat.json). It is a filter of obvious cases, not a guarantee: a password said without the word "пароль"
and made of ordinary words passes. That is why both stores can also be read, cleared and switched off by the user.
"""

from __future__ import annotations

import re

_SECRET = re.compile(r"\b(?:парол\w*|password|passcode|pin|пин[- ]?код\w*|cvv|cvc|токен\w*|token|api[- _]?key|ключ\w* api|"
                     r"секретн\w+ (?:слов|код|вопрос|ключ)\w*|secret key|код\w* (?:из смс|подтвержден\w*)|"
                     r"verification code|номер\w* карт\w*|card number|сид[- ]?фраз\w*|seed phrase|recovery phrase)\b",
                     re.IGNORECASE)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
# Keys as services print them, and any long unbroken run of letters with digits (a key pasted into the text field).
_KNOWN_KEY = re.compile(r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|"
                        r"AKIA[0-9A-Z]{16}|eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,})")
_RUN = re.compile(r"[A-Za-z0-9_\-+/=]{24,}")


def _key_like(text: str) -> bool:
    for run in _RUN.findall(text):
        if re.search(r"[A-Za-z]", run) and len(re.findall(r"\d", run)) >= 3 and "/" not in run.strip("/"):
            return True
    return False


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text) or _CARD.search(text) or _KNOWN_KEY.search(text) or _key_like(text))


HIDDEN = "[скрыто]"
# A login or confirmation code as services send it: the word for it, then a short run of digits or letters with digits
# ("Код: 48213", "Your verification code is 731-904", "Login code 55102", "G-482913 is your Google verification code").
_CODE = re.compile(r"(?:\b(?:код\w*|code|passcode|otp|pin)\b[^\n\d]{0,40}?)(\b[A-Z]?-?\d[\d\- ]{2,10}\d\b)", re.IGNORECASE)
_CODE_AFTER = re.compile(r"\b([A-Z]-?\d{4,8}|\d{4,8})\b(?=[^\n]{0,30}\b(?:код\w*|code)\b)", re.IGNORECASE)
_SECRET_LINE = re.compile(r"\b(?:парол\w*|password|passcode|cvv|cvc|api[- _]?key|token|токен\w*|seed phrase|сид[- ]?фраз\w*|"
                          r"recovery phrase)\b\s*[:=]?\s*\S+", re.IGNORECASE)


def redact(text: str) -> str:
    """The same text with what must never reach the language model or the activity log replaced by "[скрыто]": login and
    confirmation codes, card numbers, keys, and the value after "password:"/"токен:". Everything else stays as it is, so
    a mail or a page can still be read and summed up."""
    if not text:
        return text
    out = _CODE.sub(lambda m: m.group(0)[: m.start(1) - m.start(0)] + HIDDEN, text)
    out = _CODE_AFTER.sub(HIDDEN, out)
    out = _SECRET_LINE.sub(lambda m: m.group(0).split()[0].rstrip(":=") + " " + HIDDEN, out)
    out = _CARD.sub(HIDDEN, out)
    out = _KNOWN_KEY.sub(HIDDEN, out)
    for run in set(_RUN.findall(out)):
        if re.search(r"[A-Za-z]", run) and len(re.findall(r"\d", run)) >= 3 and "/" not in run.strip("/"):
            out = out.replace(run, HIDDEN)
    return out


def without_secrets(history: list[dict]) -> list[dict]:
    """A chat history (user and assistant messages in turn) without the exchanges that hold a secret: the question goes
    together with its answer, and the answer together with its question."""
    drop: set[int] = set()
    for i, message in enumerate(history):
        if not looks_secret(str(message.get("content", ""))):
            continue
        drop.add(i)
        if message.get("role") == "user" and i + 1 < len(history) and history[i + 1].get("role") == "assistant":
            drop.add(i + 1)
        if message.get("role") == "assistant" and i > 0 and history[i - 1].get("role") == "user":
            drop.add(i - 1)
    return [m for i, m in enumerate(history) if i not in drop]
