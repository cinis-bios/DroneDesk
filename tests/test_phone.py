"""docs/V3_PLAN.md F7: her questions answered on the phone. A fake Telegram (no network, no thread), a memory vault, the
acceptance world of test_productivity_acceptance.py for the assistant's side."""

from __future__ import annotations

import os
import re
import urllib.error

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk import i18n  # noqa: E402
from dronedesk.config import PhoneConfig  # noqa: E402
from dronedesk.phone import QUESTION_LIFE_S, VAULT_NAME, Phone, PhoneError, TelegramApi  # noqa: E402
from dronedesk.productivity.credentials import MemoryVault  # noqa: E402

from test_productivity_acceptance import answer, world  # noqa: E402,F401
from test_productivity_acceptance import say as say_now  # noqa: E402

TOKEN = "123456:ABC-secret"
ME = 777


class FakeTelegram:
    """api.telegram.org as the phone sees it: getMe, sendMessage, getUpdates with what the test puts in `updates`."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.updates: list[dict] = []
        self.next_id = 1
        self.fail: set[str] = set()
        self.tokens: list[str] = []

    def factory(self, token):
        self.tokens.append(token)
        fake = self

        class Api:
            def call(self, method, params=None, wait=15.0):
                fake.calls.append((method, dict(params or {})))
                if method in fake.fail:
                    raise PhoneError("down")
                if method == "getMe":
                    return {"username": "my_drone_bot"}
                if method == "sendMessage":
                    fake.next_id += 1
                    return {"message_id": fake.next_id}
                if method == "getUpdates":
                    out, fake.updates = fake.updates, []
                    return out
                return True

        return Api()

    def sent(self, method="sendMessage"):
        return [p for m, p in self.calls if m == method]

    def start(self, chat=ME, kind="private", text="/start"):
        self.updates.append({"update_id": len(self.calls) + 100, "message": {
            "chat": {"id": chat, "type": kind}, "from": {"id": chat, "first_name": "Sam", "username": "sam"}, "text": text}})

    def tap(self, data, sender=ME, chat=ME):
        self.updates.append({"update_id": len(self.calls) + 200, "callback_query": {
            "id": "cb", "data": data, "from": {"id": sender}, "message": {"chat": {"id": chat}, "message_id": 5}}})


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def tg():
    return FakeTelegram()


def make(tg, paired=True, clock=None):
    settings, vault, saved = PhoneConfig(), MemoryVault(), []
    if paired:
        settings.enabled, settings.chat_id = True, ME
        vault.put(VAULT_NAME, {"token": TOKEN})
    phone = Phone(settings, vault, lambda: saved.append(1), clock=clock or Clock(), api_factory=tg.factory, threads=False)
    phone.saved = saved
    return phone


# ---------------------------------------------------------------------- pairing

def test_off_until_paired(tg):
    phone = make(tg, paired=False)
    assert not phone.ready() and phone.ask("Удалить?") is None and not phone.tell("x")
    assert phone.status() == ("off", "Не подключено.")
    assert phone.step() is False and tg.calls == []  # nothing waits: no network at all


def test_a_wrong_looking_token_is_refused_without_asking_telegram(tg):
    phone = make(tg, paired=False)
    phone.pair("hello there")
    assert phone.status()[0] == "error" and tg.calls == []


def test_pairing_asks_at_the_computer_and_keeps_the_token_in_the_vault(tg):
    phone = make(tg, paired=False)
    phone.pair(f"  {TOKEN} ")
    assert phone.status() == ("checking", "Проверяю токен…")
    phone.step()
    state, words = phone.status()
    assert state == "waiting_start" and "@my_drone_bot" in words
    tg.start(chat=-100, kind="group")  # a group is never paired
    phone.step()
    assert phone.candidate() is None
    tg.start()
    phone.step()
    assert phone.status()[0] == "found" and phone.candidate()["name"] == "Sam"
    assert phone.vault.get(VAULT_NAME) is None and phone.settings.chat_id == 0  # nothing kept before the user agrees
    assert phone.confirm_pairing()
    assert phone.vault.get(VAULT_NAME) == {"token": TOKEN}
    assert (phone.settings.chat_id, phone.settings.enabled, phone.saved) == (ME, True, [1])
    assert phone.ready() and phone.status()[0] == "paired"
    phone.step()
    assert tg.sent()[-1]["chat_id"] == ME and "подключён" in tg.sent()[-1]["text"]


def test_a_token_telegram_rejects(tg):
    tg.fail.add("getMe")
    phone = make(tg, paired=False)
    phone.pair(TOKEN)
    phone.step()
    assert phone.status()[0] == "error" and phone.vault.get(VAULT_NAME) is None


def test_no_start_in_time_ends_the_pairing(tg):
    clock = Clock()
    phone = make(tg, paired=False, clock=clock)
    phone.pair(TOKEN)
    phone.step()
    clock.now += 301
    phone.step()
    assert phone.status()[0] == "error" and not phone.confirm_pairing()


def test_unpair_forgets_everything(tg):
    phone = make(tg)
    phone.unpair()
    assert phone.vault.get(VAULT_NAME) is None and phone.settings.chat_id == 0 and not phone.settings.enabled
    assert not phone.ready() and phone.saved == [1]


# ---------------------------------------------------------------------- questions

def test_a_question_goes_with_two_buttons_and_yes_comes_back(tg):
    phone = make(tg)
    qid = phone.ask("Удалить воспоминание «кофе»?")
    phone.step()
    message = tg.sent()[-1]
    assert message["chat_id"] == ME and message["text"] == "Удалить воспоминание «кофе»?"
    buttons = message["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == [f"y:{qid}", f"n:{qid}"]
    tg.tap(f"y:{qid}")
    phone.step()
    assert phone.pop_answers() == [(qid, "yes")] and phone.pop_answers() == []
    assert tg.sent("editMessageText")[-1]["text"].endswith("✅ Да — выполняю.")
    assert phone.step() is False  # nothing waits any more: the connection stops


def test_only_the_paired_account_can_answer(tg):
    phone = make(tg)
    qid = phone.ask("Переместить файл?")
    phone.step()
    tg.tap(f"y:{qid}", sender=999, chat=999)
    tg.tap("y:00000000")  # an old button of a question long gone
    phone.step()
    assert phone.pop_answers() == []
    assert [p["text"] for p in tg.sent("answerCallbackQuery")] == ["Этот вопрос уже не действует."] * 2
    tg.tap(f"n:{qid}")
    phone.step()
    assert phone.pop_answers() == [(qid, "no")]


def test_an_unanswered_question_is_withdrawn(tg):
    clock = Clock()
    phone = make(tg, clock=clock)
    qid = phone.ask("Переименовать файл?")
    phone.step()
    clock.now += QUESTION_LIFE_S + 1
    phone.step()
    assert phone.pop_answers() == [(qid, "expired")]
    assert "Время вышло" in tg.sent("editMessageText")[-1]["text"]


def test_a_question_that_cannot_be_sent_is_never_a_yes(tg):
    tg.fail.add("sendMessage")
    phone = make(tg)
    qid = phone.ask("Переместить файл?")
    phone.step()
    assert phone.pop_answers() == [(qid, "failed")]


def test_at_most_five_questions_wait(tg):
    phone = make(tg)
    assert all(phone.ask(f"q{n}") for n in range(5)) and phone.ask("q6") is None


def test_the_token_never_appears_in_an_error():
    def broken(request, timeout):
        raise urllib.error.URLError(f"cannot reach {request.full_url}")

    with pytest.raises(PhoneError) as error:
        TelegramApi(TOKEN, urlopen=broken).call("getMe")
    assert TOKEN not in str(error.value) and "secret" not in str(error.value)


def test_english_words(tg):
    i18n.set_language("en", "auto")
    phone = make(tg)
    qid = phone.ask("Move the file?")
    phone.step()
    assert [b["text"] for b in tg.sent()[-1]["reply_markup"]["inline_keyboard"][0]] == ["✅ Yes", "✖ No"]
    tg.tap(f"n:{qid}")
    phone.step()
    assert tg.sent("editMessageText")[-1]["text"].endswith("✖ No — not doing it.")


# ---------------------------------------------------------------------- with the assistant

@pytest.fixture
def w(world, tg):  # noqa: F811
    world.tg = tg
    world.phone = make(tg, clock=world.clock)
    world.assistant.phone = world.phone
    world.assistant.countdown_s = 0
    return world


def say(w, drone, phrase):
    w.clock.now += 30
    return say_now(w, drone, phrase)


def wait_out(w, seconds):
    w.clock.now += seconds
    w.assistant.tick()


def test_an_unanswered_question_goes_to_the_phone_and_yes_runs_it(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "удали сохранённое воспоминание")
    assert w.assistant._pending_confirm is not None
    wait_out(w, 21)
    assert w.assistant._pending_confirm is not None  # with the phone on, the computer waits its 30 s first
    wait_out(w, 10)
    assert w.assistant._pending_confirm is None
    assert any("Спросила на телефоне." in text for _k, text in w.ui.bubbles)
    w.phone.step()
    question = w.tg.sent()[-1]
    assert question["text"].startswith("Удалить") and "«да»" not in question["text"]  # the question as asked, no hint
    qid = question["reply_markup"]["inline_keyboard"][0][0]["callback_data"][2:]
    w.tg.tap(f"y:{qid}")
    w.phone.step()
    wait_out(w, 1)  # her "asked on the phone" is still being said: not yet
    wait_out(w, 1)
    assert w.bundle.memory.all() == []
    notes = [e.note for e in w.assistant.activity.recent(10)]
    assert "ответ «да» с телефона" in notes and "вопрос ушёл на телефон" in notes


def test_no_on_the_phone_does_nothing(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "удали сохранённое воспоминание")
    wait_out(w, 31)
    w.phone.step()
    qid = w.tg.sent()[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"][2:]
    w.tg.tap(f"n:{qid}")
    w.phone.step()
    wait_out(w, 1)
    assert len(w.bundle.memory.all()) == 1
    assert ("status", "С телефона ответили «нет», не делаю.") in w.ui.bubbles


def test_what_cannot_be_undone_is_answered_at_the_computer_only(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "забудь всё")
    assert w.assistant._pending_confirm is not None and w.assistant._pending_confirm.tool == "memory.forget_all"
    wait_out(w, 21)  # no phone wait for it: the usual 20 s
    assert w.assistant._pending_confirm is None
    assert ("status", "Не услышала подтверждения, отменила.") in w.ui.bubbles
    w.phone.step()
    note = w.tg.sent()[-1]
    assert "reply_markup" not in note and "только за компьютером" in note["text"]
    assert len(w.bundle.memory.all()) == 1


def test_without_the_phone_nothing_changes(w):
    w.phone.unpair()
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "удали сохранённое воспоминание")
    wait_out(w, 21)
    assert w.assistant._pending_confirm is None and ("status", "Не услышала подтверждения, отменила.") in w.ui.bubbles
    assert w.tg.calls == []


def test_n_asks_in_his_own_grammar(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "n", "удали сохранённое воспоминание")
    wait_out(w, 31)
    assert any("Спросил на телефоне." in text for _k, text in w.ui.bubbles)


def test_a_phone_yes_waits_while_she_is_busy(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "удали сохранённое воспоминание")
    wait_out(w, 31)
    w.phone.step()
    qid = w.tg.sent()[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"][2:]
    w.tg.tap(f"y:{qid}")
    w.phone.step()
    w.assistant.at_rest = lambda: False
    wait_out(w, 1)
    assert len(w.bundle.memory.all()) == 1 and len(w.assistant._phone_ready) == 1
    del w.assistant.at_rest
    wait_out(w, 1)
    assert w.bundle.memory.all() == []


def test_in_english_the_question_and_its_notes_are_english(w):
    """The question she sends, what she says about it and the journal's notes: all in the language she speaks."""
    i18n.set_language("en", "auto")
    w.bundle.memory.save("preference", "editor", "VS Code")
    say(w, "uzi", "delete the last memory")
    assert w.assistant._pending_confirm is not None
    wait_out(w, 31)
    assert any("I've asked on your phone." in text for _k, text in w.ui.bubbles)
    w.phone.step()
    question = w.tg.sent()[-1]
    assert question["text"].startswith("Delete") and not re.search("[а-яё]", question["text"], re.I)
    qid = question["reply_markup"]["inline_keyboard"][0][0]["callback_data"][2:]
    w.tg.tap(f"y:{qid}")
    w.phone.step()
    wait_out(w, 1)
    wait_out(w, 1)
    assert w.bundle.memory.all() == []
    notes = [e.note for e in w.assistant.activity.recent(10)]
    assert "“yes” on the phone" in notes and "the question went to the phone" in notes
    assert all("can't say that in English" not in note for note in notes)
