"""Approvals on the phone (docs/V3_PLAN.md F7, after Telegram's Dictator). Off until the user pairs a bot of their own.

The user makes a bot with @BotFather and pastes its token on the Permissions page; the token goes to Windows Credential
Manager ("DroneDesk/phone-bot"), never into settings.json. They send /start to their bot, and the page asks, at this
computer, whether to pair with that Telegram account. Only that one chat is listened to from then on.

When she asks permission and nobody answers at the computer, the same question goes to the phone with two buttons. Only
actions below HIGH can be answered there (the assistant decides: assistant.py _to_phone); a HIGH one gets a note that it
is answered only at the computer. A question is good for QUESTION_LIFE_S; an answer after that changes nothing.

The only network address is api.telegram.org, and nothing is sent but the question as she asked it and the short notes
here. The connection is made only while something is waiting (a question or the pairing): no traffic the rest of the time.
Network work runs on its own threads; the assistant and the settings page only read what they found (no waiting on the UI
thread). Tests give a fake `api_factory`.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .i18n import T

log = logging.getLogger("dronedesk.phone")

API = "https://api.telegram.org"
VAULT_NAME = "phone-bot"
QUESTION_LIFE_S = 600  # a question on the phone is good for ten minutes
PAIRING_LIFE_S = 300  # after the token is pasted, /start is waited for this long
POLL_S = 20  # Telegram's long poll: one request a while something is waiting
MAX_QUESTIONS = 5


class PhoneError(Exception):
    pass


class TelegramApi:
    """The only network code: HTTPS POSTs to api.telegram.org. The token is in the address, so neither an address nor a
    request ever goes into a log or an error message."""

    def __init__(self, token: str, urlopen=None) -> None:
        self._token = token
        self._urlopen = urlopen or urllib.request.urlopen

    def call(self, method: str, params: dict | None = None, wait: float = 15.0):
        request = urllib.request.Request(f"{API}/bot{self._token}/{method}", data=json.dumps(params or {}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        try:
            with self._urlopen(request, timeout=wait) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read().decode("utf-8"))
            except (OSError, ValueError):
                raise PhoneError(f"HTTP {error.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise PhoneError(type(error).__name__) from None
        if not isinstance(body, dict) or not body.get("ok"):
            raise PhoneError(str((body or {}).get("description", "error"))[:120])
        return body.get("result")


@dataclass
class Question:
    qid: str
    text: str
    asked_at: float
    message_id: int = 0


class Phone:
    def __init__(self, settings, vault, save=None, *, clock=time.time, api_factory=TelegramApi, threads: bool = True) -> None:
        self.settings = settings  # the live PhoneConfig: enabled, chat_id, wait_s
        self.vault = vault
        self.save = save or (lambda: None)
        self.clock = clock
        self._api_factory = api_factory
        self._threads = threads
        self._lock = threading.Lock()
        self._token: str | None = None
        self._token_read = False
        self._questions: dict[str, Question] = {}
        self._answers: list[tuple[str, str]] = []  # (question id, "yes" | "no" | "expired" | "failed")
        self._outbox: list[tuple] = []
        self._offset = 0
        self._pairing_until = 0.0
        self._pending_token: str | None = None
        self._candidate: dict | None = None
        self._bot = ""
        self._state = "off"  # off | checking | waiting_start | found | paired | error
        self._words = ""
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------ what the assistant uses

    def ready(self) -> bool:
        """Paired and switched on: a question can go to the phone."""
        return bool(self.settings.enabled and self.settings.chat_id and self._stored_token())

    def ask(self, text: str) -> str | None:
        """The question as she asked it, with ✅ / ✖ under it. Returns its id, or None when it cannot go."""
        if not self.ready():
            return None
        with self._lock:
            self._expire()
            if len(self._questions) >= MAX_QUESTIONS:
                return None
            qid = secrets.token_hex(4)  # a new id for each question: an old button can never answer a new one
            self._questions[qid] = Question(qid, text, self.clock())
            self._outbox.append(("question", qid))
        self._run()
        return qid

    def tell(self, text: str) -> bool:
        """A note without buttons ("answered only at the computer")."""
        if not self.ready():
            return False
        with self._lock:
            self._outbox.append(("note", text))
        self._run()
        return True

    def pop_answers(self) -> list[tuple[str, str]]:
        """What became of the questions: "yes", "no", "expired" (nobody answered in time) or "failed" (never reached the
        phone). Each question comes back exactly once."""
        with self._lock:
            answers, self._answers = self._answers, []
        return answers

    def paired(self) -> bool:
        """A Telegram account is paired (on or off)."""
        return bool(self.settings.chat_id and self._stored_token())

    def waiting(self) -> int:
        with self._lock:
            return len(self._questions)

    # ------------------------------------------------------------------ what the settings page uses

    def status(self) -> tuple[str, str]:
        """(state, words) for the Permissions page."""
        with self._lock:
            if self._state in ("checking", "waiting_start", "found", "error"):
                return self._state, self._words
        if self.ready():
            return "paired", T("Подключено. Вопросы без ответа через {s} с придут в Telegram.",
                               "Paired. Questions not answered within {s} s go to Telegram.").format(s=self.settings.wait_s)
        if self.settings.chat_id and self._stored_token():
            return "off", T("Подключено, но выключено.", "Paired, but switched off.")
        return "off", T("Не подключено.", "Not paired.")

    def candidate(self) -> dict | None:
        with self._lock:
            return dict(self._candidate) if self._candidate else None

    def pair(self, token: str) -> None:
        """Checks the pasted token (getMe) on its own thread, then waits for /start from the user's Telegram account."""
        token = token.strip()
        if not token or ":" not in token or len(token) > 100 or any(c.isspace() for c in token):
            with self._lock:
                self._state, self._words = "error", T("Это не похоже на токен бота: он выглядит как «123456:ABC…».",
                                                     "That doesn't look like a bot token: it looks like “123456:ABC…”.")
            return
        with self._lock:
            self._pending_token = token
            self._candidate = None
            self._pairing_until = self.clock() + PAIRING_LIFE_S
            self._state, self._words = "checking", T("Проверяю токен…", "Checking the token…")
        self._run()

    def confirm_pairing(self) -> bool:
        """The user agreed at this computer: this Telegram account answers her questions from now on."""
        with self._lock:
            found, token = self._candidate, self._pending_token
            if not found or not token:
                return False
            self.vault.put(VAULT_NAME, {"token": token}, user=self._bot or "bot")
            self._token, self._token_read = token, True
            self.settings.chat_id = int(found["chat_id"])
            self.settings.enabled = True
            self._candidate = self._pending_token = None
            self._pairing_until = 0.0
            self._state, self._words = "paired", ""
            self._outbox.append(("note", T("Готово: этот чат подключён к DroneDesk. Вопросы, на которые за компьютером "
                                           "не ответили, будут приходить сюда.",
                                           "Done: this chat is paired with DroneDesk. Questions nobody answers at the "
                                           "computer will come here.")))
        self.save()
        self._run()
        return True

    def cancel_pairing(self) -> None:
        with self._lock:
            self._candidate = self._pending_token = None
            self._pairing_until = 0.0
            self._state, self._words = "off", ""

    def unpair(self) -> None:
        with self._lock:
            self._questions.clear()
            self._answers.clear()
            self._outbox.clear()
            self._candidate = self._pending_token = None
            self._pairing_until = 0.0
            self._token, self._token_read = None, True
            self._state, self._words = "off", ""
        try:
            self.vault.delete(VAULT_NAME)
        except Exception:  # noqa: BLE001 - an entry already gone is what was wanted
            log.warning("could not delete the phone bot token")
        self.settings.chat_id = 0
        self.settings.enabled = False
        self.save()

    def close(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ the network side

    def _stored_token(self) -> str | None:
        if not self._token_read:
            try:
                found = self.vault.get(VAULT_NAME)
            except Exception:  # noqa: BLE001 - no vault on this machine: no phone
                found = None
            self._token = str(found.get("token", "")) or None if found else None
            self._token_read = True
        return self._token

    def _run(self) -> None:
        """One network thread while something waits; it ends by itself when nothing does."""
        if not self._threads:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="phone", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self.step():
                return

    def step(self, poll_s: float = POLL_S) -> bool:
        """One round: check a pasted token, send what waits, read the answers. False: nothing waits any more.
        Public so the tests can drive it without a thread."""
        with self._lock:
            pending_token = self._pending_token if self._state == "checking" else None
        if pending_token:
            self._check_token(pending_token)
            return True
        token = self._current_token()
        if not token:
            return False
        api = self._api_factory(token)
        with self._lock:
            self._expire()  # first: a withdrawn question's message is changed in this same round
        self._send_outbox(api)
        with self._lock:
            pairing = self._pending_token is not None and self.clock() < self._pairing_until and self._candidate is None
            if self._pending_token is not None and self.clock() >= self._pairing_until and self._state != "found":
                self._pending_token, self._state = None, "error"
                self._words = T("Сообщение /start так и не пришло. Попробуйте ещё раз.", "No /start came. Try again.")
            busy = bool(self._questions) or pairing or bool(self._outbox)
        if not busy:
            return False
        try:
            updates = api.call("getUpdates", {"offset": self._offset, "timeout": int(poll_s),
                                              "allowed_updates": ["message", "callback_query"]}, wait=poll_s + 10)
        except PhoneError as error:
            log.warning("phone: getUpdates failed (%s)", error)
            self._stop.wait(5)
            return True
        for update in updates or []:
            self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
            try:
                self._take(api, update)
            except PhoneError as error:
                log.warning("phone: an answer could not be acknowledged (%s)", error)
        return True

    def _current_token(self) -> str | None:
        with self._lock:
            if self._pending_token is not None:
                return self._pending_token
        return self._stored_token() if self.settings.chat_id else None

    def _check_token(self, token: str) -> None:
        try:
            me = self._api_factory(token).call("getMe")
        except PhoneError:
            with self._lock:
                self._pending_token, self._state = None, "error"
                self._words = T("Telegram не принял этот токен (или нет связи).",
                                "Telegram did not accept that token (or there is no connection).")
            return
        with self._lock:
            self._bot = str((me or {}).get("username", ""))
            self._state = "waiting_start"
            self._words = T(f"Теперь откройте своего бота @{self._bot} в Telegram и отправьте ему /start.",
                            f"Now open your bot @{self._bot} in Telegram and send it /start.")

    def _send_outbox(self, api) -> None:
        while True:
            with self._lock:
                if not self._outbox:
                    return
                item = self._outbox.pop(0)
                chat = self.settings.chat_id
                question = self._questions.get(item[1]) if item[0] == "question" else None
            if not chat:
                return
            try:
                if item[0] == "question":
                    if question is None:
                        continue  # answered or gone before it went out
                    sent = api.call("sendMessage", {"chat_id": chat, "text": question.text, "reply_markup": {
                        "inline_keyboard": [[{"text": T("✅ Да", "✅ Yes"), "callback_data": f"y:{question.qid}"},
                                             {"text": T("✖ Нет", "✖ No"), "callback_data": f"n:{question.qid}"}]]}})
                    with self._lock:
                        question.message_id = int((sent or {}).get("message_id", 0))
                elif item[0] == "withdraw":
                    api.call("editMessageText", {"chat_id": chat, "message_id": item[2], "text": f"{item[3]}\n" + T(
                        "⌛ Время вышло: вопрос снят.", "⌛ Time's up: the question is withdrawn.")})
                else:
                    api.call("sendMessage", {"chat_id": chat, "text": item[1]})
            except PhoneError as error:
                log.warning("phone: a message could not be sent (%s)", error)
                with self._lock:
                    if item[0] == "question":
                        self._questions.pop(item[1], None)
                        self._answers.append((item[1], "failed"))  # it never reached the phone: nobody can say yes to it
                return

    def _take(self, api, update: dict) -> None:
        query = update.get("callback_query")
        if query:
            self._answer(api, query)
            return
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        text = str(message.get("text", ""))
        with self._lock:
            pairing = self._pending_token is not None and self._state == "waiting_start"
            if pairing and chat.get("type") == "private" and text.split(" ", 1)[0].split("@", 1)[0] == "/start":
                person = message.get("from") or {}
                name = " ".join(str(person.get(k, "")) for k in ("first_name", "last_name")).strip()
                self._candidate = {"chat_id": int(chat.get("id", 0)), "name": name or str(person.get("username", "")),
                                   "username": str(person.get("username", ""))}
                self._state = "found"
                self._words = T(f"Пришло /start от «{self._candidate['name']}». Подключить этот аккаунт?",
                                f"/start came from “{self._candidate['name']}”. Pair this account?")

    def _answer(self, api, query: dict) -> None:
        data = str(query.get("data", ""))
        sender = int((query.get("from") or {}).get("id", 0))
        chat = int(((query.get("message") or {}).get("chat") or {}).get("id", 0))
        kind, _, qid = data.partition(":")
        with self._lock:
            mine = bool(self.settings.chat_id) and sender == self.settings.chat_id and chat == self.settings.chat_id
            question = self._questions.pop(qid, None) if mine and kind in ("y", "n") else None
            if question is not None:
                self._answers.append((qid, "yes" if kind == "y" else "no"))
        if question is None:
            api.call("answerCallbackQuery", {"callback_query_id": query.get("id"),
                                             "text": T("Этот вопрос уже не действует.", "That question is no longer open.")})
            return
        verdict = T("✅ Да — выполняю.", "✅ Yes — doing it.") if kind == "y" else T("✖ Нет — не делаю.", "✖ No — not doing it.")
        api.call("answerCallbackQuery", {"callback_query_id": query.get("id"), "text": verdict})
        if question.message_id:
            api.call("editMessageText", {"chat_id": chat, "message_id": question.message_id,
                                         "text": f"{question.text}\n{verdict}"})

    def _expire(self) -> None:
        """Questions older than QUESTION_LIFE_S: withdrawn (called with the lock held)."""
        now = self.clock()
        for qid, question in list(self._questions.items()):
            if now - question.asked_at > QUESTION_LIFE_S:
                del self._questions[qid]
                self._answers.append((qid, "expired"))
                if question.message_id:
                    self._outbox.append(("withdraw", qid, question.message_id, question.text))
