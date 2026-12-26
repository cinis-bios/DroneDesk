"""The chat (docs/V3_PLAN.md, Part B): its history, the honest streaming of the model's answer, reply chips, suggestions
while typing, and the panel beside her."""

import json
import threading
import time

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from dronedesk import capabilities, i18n
from dronedesk.assistant import Assistant, State
from dronedesk.chat_log import CAP, ChatLog
from dronedesk.commands.engine import Engine
from dronedesk.commands.outcomes import Call
from dronedesk.config import Settings
from dronedesk.reactions import Reactions, sound_only
from dronedesk.tools.base import Access, Param, Registry, Result, Risk, Tool
from dronedesk.ui import placement

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


class Tick:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# ------------------------------------------------------------------ the history


def test_a_turn_is_two_messages_and_a_reply_during_a_stream_is_the_streams():
    log = ChatLog(None)
    log.me("расскажи про чёрные дыры")
    log.stream_start("uzi")
    log.stream_piece("Чёрная ")
    log.stream_piece("дыра — это")
    assert log.messages[-1]["text"] == "Чёрная дыра — это" and log.messages[-1]["streaming"]
    log.her("Чёрная дыра — это область.", "reply", "uzi")  # the bubble's sentence: not a second message
    assert len(log.messages) == 2
    log.stream_end("Чёрная дыра — это область.")
    assert [m["who"] for m in log.messages] == ["me", "her"]
    assert log.messages[-1]["text"] == "Чёрная дыра — это область." and not log.messages[-1]["streaming"]


def test_an_aborted_stream_leaves_nothing():
    log = ChatLog(None)
    log.me("открой что-нибудь")
    log.stream_start()
    log.stream_piece('{"tool": ')
    log.stream_abort()
    assert [m["who"] for m in log.messages] == ["me"] and not log.streaming


def test_a_hold_and_a_corrected_reading_replace_the_users_message():
    clock = Tick()
    log = ChatLog(None, clock=clock)
    log.me("открой …", "voice")
    log.me("открой ютуб")
    assert [m["text"] for m in log.messages] == ["открой ютуб"]
    log.fix_me("открой YouTube")
    assert [m["text"] for m in log.messages] == ["открой YouTube"]
    log.her("Открываю YouTube.", "success")
    log.fix_me("что-то другое")  # she already answered: a new message, the answered one stays
    assert [m["text"] for m in log.messages][:2] == ["открой YouTube", "Открываю YouTube."]


def test_chips_belong_to_the_newest_message_only():
    log = ChatLog(None)
    log.her("Удалить файл? Скажи «да» или «нет».", "question", chips=[{"label": "Да", "say": "да"}])
    assert log.last_chips() == [{"label": "Да", "say": "да"}]
    log.me("да")
    assert log.last_chips() == [] and log.messages[0]["chips"] == []  # an old "yes" never answers a new question


def test_kept_only_while_memory_is_on_and_read_back_after_a_restart(tmp_path):
    memory = {"on": True}
    path = tmp_path / "chat_log.json"
    log = ChatLog(path, keep=lambda: memory["on"])
    log.me("привет")
    log.her("Привет!", "reply", "uzi", chips=[{"label": "Да", "say": "да"}])
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [m["text"] for m in saved["messages"]] == ["привет", "Привет!"]
    assert all("chips" not in m for m in saved["messages"])  # chips are never saved
    again = ChatLog(path, keep=lambda: True)
    assert [m["text"] for m in again.messages] == ["привет", "Привет!"] and again.last_chips() == []
    memory["on"] = False
    log.me("секрет")
    assert "секрет" not in path.read_text(encoding="utf-8")  # memory off: nothing more is written
    assert ChatLog(path, keep=lambda: False).messages == []  # nor read


def test_clear_removes_the_file(tmp_path):
    path = tmp_path / "chat_log.json"
    log = ChatLog(path)
    log.me("привет")
    assert path.exists()
    log.clear()
    assert log.messages == [] and not path.exists()


def test_the_history_is_capped_and_a_pinned_message_stays(tmp_path):
    log = ChatLog(tmp_path / "chat_log.json")
    first = log.her("Важное.", "reply")
    log.set_pinned(first["id"], True)
    for i in range(CAP + 20):
        log.me(f"сообщение {i}")
    assert len(log.messages) == CAP
    assert log.messages[0]["text"] == "Важное."  # pinned: it outlives the unpinned old ones
    assert log.messages[-1]["text"] == f"сообщение {CAP + 19}"
    assert len(json.loads((tmp_path / "chat_log.json").read_text(encoding="utf-8"))["messages"]) == CAP


def test_a_broken_file_starts_a_new_history(tmp_path):
    path = tmp_path / "chat_log.json"
    path.write_text("{not json", encoding="utf-8")
    assert ChatLog(path).messages == []


# ------------------------------------------------------------------ suggestions


def test_suggestions_come_from_the_command_list_in_both_languages():
    russian = [p.text for p in capabilities.suggest("постав", english=False)]
    assert russian and all(t.startswith("постав") for t in russian)
    english = [p.text for p in capabilities.suggest("set a", english=True)]
    assert "set a timer for 5 minutes" in english


def test_suggestions_need_two_letters_and_stop_at_a_whole_phrase():
    assert capabilities.suggest("п", english=False) == []
    assert capabilities.suggest("поставь на паузу", english=False) == []


def test_a_template_stops_where_the_users_words_go():
    stems = [p.stem for p in capabilities.suggest("допиши", english=False)]
    assert stems == ["допиши в документ "]


def test_the_users_own_commands_come_first():
    found = capabilities.suggest("учёба", english=False, custom=["учёба начинается"])
    assert found[0].text == "учёба начинается"


def test_the_list_is_one_phrase_per_example():
    texts = [p.text for p in capabilities.phrases(english=True)]
    assert "tell me a secret" in texts and "sing a song" in texts
    assert "tell me what a black hole is" in texts  # the note before the colon is not a phrase
    assert not any("Ollama" in t for t in texts)


# ------------------------------------------------------------------ the model's answer, as it is written


class Response:
    def __init__(self, pieces):
        self.lines = [json.dumps({"message": {"content": p}, "done": False}).encode() + b"\n" for p in pieces]
        self.lines.append(json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n")

    def __iter__(self):
        return iter(self.lines)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def test_the_model_streams_pieces_of_a_spoken_answer_only(monkeypatch, tmp_path):
    from dronedesk.ai import LocalAI, Proposal
    from dronedesk.config import AiConfig

    answers = [["Чёрная ", "дыра — ", "это область. ", "Свет не выходит."]]
    monkeypatch.setattr("dronedesk.ai._open", lambda request, timeout=None, cancel=None: Response(answers.pop(0)))
    ai = LocalAI(AiConfig(enabled=True), tmp_path / "chat.json")
    pieces, sentences = [], []
    answer = ai.ask("что такое чёрная дыра", sentences.append, threading.Event(), on_piece=pieces.append)
    assert "".join(pieces) == "Чёрная дыра — это область. Свет не выходит."
    assert sentences == ["Чёрная дыра — это область.", "Свет не выходит."] and isinstance(answer, str)
    answers.append(['{"tool": "timer.set", ', '"params": {"seconds": 60}}'])
    pieces.clear()
    proposal = ai.ask("поставь таймер на минуту", sentences.append, threading.Event(), on_piece=pieces.append)
    assert pieces == [] and isinstance(proposal, Proposal)  # an action is never shown as it is written


class ChatUi(FakeUi):
    def __init__(self):
        super().__init__()
        self.events = []

    def chat(self, event):
        self.events.append(event)


class StreamingAI(FakeAI):
    def __init__(self, pieces):
        super().__init__("".join(pieces))
        self.pieces = pieces

    def ask(self, text, on_sentence, cancel, on_piece=None):
        self.calls.append(text)
        for piece in self.pieces:
            if on_piece is not None:
                on_piece(piece)
        on_sentence(self.answer)
        return self.answer


def make(ai=None, registry=None, settings=None):
    ui = ChatUi()
    speaker = FakeSpeaker()
    a = Assistant(settings or Settings(), Engine(Resolver()), registry or Registry(), speaker, FakeListener(), ui,
                  ai=ai or FakeAI(), clock=Clock(), threaded=False)
    a.start()
    return a, ui, speaker


def test_a_typed_question_streams_into_the_chat_and_ends_as_what_she_said():
    a, ui, _speaker = make(StreamingAI(["Чёрная ", "дыра — это ", "область."]))
    a.submit("что такое чёрная дыра")
    kinds = [(e["type"], e.get("phase")) for e in ui.events]
    assert kinds == [("me", None), ("stream", "start"), ("stream", "piece"), ("stream", "piece"), ("stream", "piece"),
                     ("stream", "end")]
    assert ui.events[-1]["text"] == "Чёрная дыра — это область."


def test_a_model_that_cannot_stream_still_reaches_the_chat():
    a, ui, _speaker = make(FakeAI("Привет, это ответ."))
    a.submit("как дела у вселенной")
    assert ui.events[-1] == {"type": "her", "text": "Привет, это ответ.", "kind": "reply"}


def test_a_command_result_is_her_message_and_a_confirmation_offers_yes_and_no():
    ran = []
    registry = Registry()
    registry.register(Tool("telegram.send", "tg", lambda chat, text: (ran.append(text), Result.done("Отправила."))[1],
                           {"chat": Param(str), "text": Param(str)}, risk=Risk.HIGH,
                           confirm_text=lambda p: f"Отправить «{p['text']}» в чат {p['chat']}?"))
    a, ui, _speaker = make(registry=registry)
    a._run(Call("telegram.send", {"chat": "мама", "text": "привет"}))
    question = ui.events[-1]
    assert question["type"] == "her" and question["kind"] == "question"
    assert [c["say"] for c in question["chips"]] == ["да", "нет"]
    a.submit("да")  # what the chip sends: the same path as a spoken yes
    assert ran == ["привет"]
    assert ui.events[-1]["type"] == "her" and ui.events[-1]["kind"] == "success"


def test_a_result_with_a_file_offers_to_open_it_through_the_permissions():
    opened = []
    registry = Registry()
    registry.register(Tool("system.screenshot", "shot", lambda: Result.done("Скриншот сохранён.", data={"path": "C:/shot.png"})))
    registry.register(Tool("files.open", "open", lambda path="": (opened.append(path), Result.done("Открываю."))[1],
                           {"path": Param(str, required=False)}, access=Access.LOCAL))
    a, ui, _speaker = make(registry=registry)
    a._run(Call("system.screenshot", {}))
    chip = ui.events[-1]["chips"][0]
    assert chip["call"] == {"tool": "files.open", "params": {"path": "C:/shot.png"}}
    a.run_call(Call(chip["call"]["tool"], chip["call"]["params"], "chip"), shown=chip["label"])
    assert opened == ["C:/shot.png"]
    assert ("me", "Открыть") in [(e["type"], e.get("text")) for e in ui.events]


def test_a_chip_call_still_asks_when_the_action_needs_a_yes():
    ran = []
    registry = Registry()
    registry.register(Tool("files.delete", "delete", lambda path: (ran.append(path), Result.done("Удалила."))[1],
                           {"path": Param(str)}, risk=Risk.HIGH, confirm_text=lambda p: "Удалить файл?"))
    a, ui, _speaker = make(registry=registry)
    a.run_call(Call("files.delete", {"path": "C:/x.txt"}, "chip"), shown="Удалить")
    assert ran == [] and ui.events[-1]["kind"] == "question"


def test_say_again_speaks_only_with_a_voice():
    a, _ui, speaker = make()
    assert a.say_again("Привет.") and speaker.said[-1] == "Привет."
    a.settings.io.output = "text"
    count = len(speaker.said)
    assert not a.say_again("Привет.") and len(speaker.said) == count


def test_forget_our_conversation_clears_the_chat_too():
    a, ui, _speaker = make()
    a._assistant_tool("assistant.forget_chat")
    assert {"type": "forget"} in ui.events


def test_a_ui_without_a_chat_works_as_before():
    ui, speaker = FakeUi(), FakeSpeaker()
    a = Assistant(Settings(), Engine(Resolver()), Registry(), speaker, FakeListener(), ui, ai=StreamingAI(["Да."]),
                  clock=Clock(), threaded=False)
    a.start()
    a.submit("ну как ты")
    assert ("reply", "Да.") in ui.bubbles


# ------------------------------------------------------------------ her lines in text


def test_a_line_that_is_only_a_sound_is_left_out_when_read():
    for line in ("Хм?", "Mm-hm.", "Ha-ha!", "Угу.", "Pfft."):
        assert sound_only(line)
    for line in ("Ugh. Didn't work.", "Oh! Yes!", "Thinking. Hmm.", "..."):
        assert not sound_only(line)
    r = Reactions(Clock())
    r.lines = {"done": ("Хм?", "Готово, держи.")}
    r.text_only = lambda: True
    assert {r.pick("done") for _ in range(10)} == {"Готово, держи."}
    r.lines = {"done": ("Хм?",)}
    assert r.pick("done") == "Хм?"  # nothing else: kept as written, never rewritten


# ------------------------------------------------------------------ where it opens


def test_the_chat_opens_beside_her_never_over_her_or_the_player():
    area = (0, 0, 1919, 1039)
    her = (1700, 800, 1899, 1039)  # bottom right: no room on her right
    player = (1300, 840, 1690, 1039)  # the player on her left
    x, y = placement.chat_spot(her, (384, 540), area, avoid=player)
    box = (x, y, x + 383, y + 539)
    for other in (her, player):
        assert box[2] < other[0] or box[0] > other[2] or box[3] < other[1] or box[1] > other[3]
    assert 0 <= x and x + 383 <= 1919 and 0 <= y and y + 539 <= 1039


def test_without_a_player_the_chat_stands_on_her_left():
    x, y = placement.chat_spot((1000, 500, 1199, 799), (384, 540), (0, 0, 1919, 1039))
    assert x + 384 <= 1000 and y + 540 - 1 == 799


# ------------------------------------------------------------------ the panel


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def panel_for(log, **kw):
    from dronedesk.ui.chat import ChatPanel

    panel = ChatPanel(log, **kw)
    log.on_change = panel.on_change
    return panel


def test_enter_sends_and_esc_closes(qapp):
    log = ChatLog(None)
    panel = panel_for(log)
    sent = []
    panel.send.connect(sent.append)
    panel.open_beside(QRect(800, 400, 200, 300))
    panel.input.setText("  поставь таймер на минуту ")
    panel._enter()
    assert sent == ["поставь таймер на минуту"] and panel.input.text() == ""
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    panel.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert not panel.isVisible()


def test_tab_takes_the_suggestion(qapp):
    log = ChatLog(None)
    panel = panel_for(log, suggest=lambda typed: capabilities.suggest(typed, english=False))
    panel.input.setText("допиши")
    assert panel.suggestions.isVisible() if panel.isVisible() else panel.suggestions.count() == 1
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    panel.show()
    panel._typed("допиши")
    assert panel.eventFilter(panel.input, QKeyEvent(QEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier))
    assert panel.input.text() == "допиши в документ "
    panel.hide()


def test_messages_chips_and_streaming_show_in_the_panel(qapp):
    log = ChatLog(None)
    panel = panel_for(log, name_of=lambda drone: "Uzi")
    chips = []
    panel.chip.connect(chips.append)
    log.me("удали файл")
    log.her("Удалить? Скажи «да» или «нет».", "question", "uzi", [{"label": "Да", "say": "да"}, {"label": "Нет", "say": "нет"}])
    buttons = [panel.chips_row.itemAt(i).widget() for i in range(panel.chips_row.count()) if panel.chips_row.itemAt(i).widget()]
    assert [b.text() for b in buttons] == ["Да", "Нет"]
    buttons[0].click()
    assert chips == [{"label": "Да", "say": "да"}]
    log.stream_start("uzi")
    log.stream_piece("Пишу")
    bubble = panel._bubbles[log.messages[-1]["id"]]
    assert "Пишу" in bubble.label.text() and "\u258d" in bubble.label.text()  # the caret while it is written
    log.stream_end("Пишу ответ.")
    assert "\u258d" not in bubble.label.text() and "Пишу ответ." in bubble.label.text()
    assert len(panel._bubbles) == 3


def test_her_recorded_line_is_revealed_in_under_half_a_second(qapp):
    from dronedesk.ui import chat

    log = ChatLog(None)
    panel = panel_for(log)
    panel.show()
    talked = []
    panel.talking.connect(talked.append)
    message = log.her("Это моя записанная реплика, довольно длинная, чтобы её показывать постепенно.", "reply", "uzi")
    bubble = panel._bubbles[message["id"]]
    started = time.monotonic()
    while bubble._shown != -1 and time.monotonic() - started < 2:
        qapp.processEvents()
        time.sleep(0.005)
    assert time.monotonic() - started < chat.REVEAL_MAX_S + 0.25
    assert sum(talked) == len(message["text"])  # her mouth moved with every character
    panel.hide()


def test_a_command_result_is_shown_at_once(qapp):
    log = ChatLog(None)
    panel = panel_for(log)
    panel.show()
    message = log.her("Таймер на 5 минут.", "success", "uzi")
    assert panel._bubbles[message["id"]]._shown == -1
    panel.hide()


def test_clear_asks_once_more_before_wiping(qapp):
    log = ChatLog(None)
    panel = panel_for(log)
    cleared = []
    panel.cleared.connect(lambda: cleared.append(1))
    panel.clear_button.click()
    assert cleared == [] and panel.clear_button.property("armed") == "true"
    panel.clear_button.click()
    assert cleared == [1]


def test_copy_puts_her_words_on_the_clipboard(qapp):
    log = ChatLog(None)
    panel = panel_for(log)
    message = log.her("Скопируй меня.", "reply", "uzi")
    panel._bubbles[message["id"]].copy.click()
    assert QApplication.clipboard().text() == "Скопируй меня."


def test_every_drone_restyles_without_trouble(qapp):
    from dronedesk.media.theme import accent_for

    log = ChatLog(None)
    log.me("привет")
    log.her("Привет!", "reply", "uzi")
    panel = panel_for(log)
    for drone in ("uzi", "v", "n", "j", "cyn", "nori"):
        panel.set_drone(drone.upper(), accent_for(drone, "#6fd0ff"), "в ударе")
        assert panel.look.accent == accent_for(drone, "#6fd0ff")
        assert panel.grab().width() > 0


# ------------------------------------------------------------------ in the application


from test_app_wiring import dronedesk  # noqa: E402,F401


def test_the_whole_chat_still_opens_and_its_words_go_to_her(dronedesk, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(dronedesk.assistant, "submit", lambda text, doubtful=None, via="voice": sent.append(text))
    dronedesk._open_chat()  # the tray menu's "Chat history…": the typing box took the keys and "Type a command"
    panel = dronedesk.chat_panel
    assert panel is not None and panel.isVisible()
    panel.input.setText("который час")
    panel._send()
    assert sent == ["который час"]
    panel.close_chat()


def test_the_chat_hotkey_toggles_the_typing_box_and_never_takes_her_keys(dronedesk):  # noqa: F811
    assert dronedesk.chat_hotkey is not None and dronedesk._chat_keys == "ctrl+alt+c"
    dronedesk._toggle_box()
    assert dronedesk.type_box.isVisible() and dronedesk.chat_panel is None  # a field by her, not the chat window
    dronedesk._toggle_box()
    assert not dronedesk.type_box.isVisible()
    dronedesk.settings.chat.hotkey = dronedesk.settings.wake.hotkey
    dronedesk._start_chat_hotkey()
    assert dronedesk.chat_hotkey is None


def test_her_messages_reach_the_history_in_her_language(dronedesk):  # noqa: F811
    dronedesk._on_chat({"type": "me", "text": "открой ютуб"})
    dronedesk._on_chat({"type": "her", "text": "Открываю YouTube.", "kind": "success", "chips": []})
    assert [m["text"] for m in dronedesk.chat_log.messages[-2:]] == ["открой ютуб", "Открываю YouTube."]
    dronedesk._on_chat({"type": "forget"})
    assert dronedesk.chat_log.messages == []


def test_with_text_answers_her_mouth_moves_with_the_words(dronedesk):  # noqa: F811
    dronedesk.settings.io.output = "text"
    dronedesk._on_chat({"type": "her", "text": "Это ответ текстом.", "kind": "reply"})
    assert dronedesk.avatar.state is State.SPEAKING
    dronedesk._mouth_until = 0.0
    dronedesk._mouth_step()
    assert dronedesk.avatar.state is dronedesk.assistant.state and dronedesk.avatar.voice_level == 0.0


def test_with_a_voice_the_sound_moves_her_mouth_not_the_text(dronedesk):  # noqa: F811
    dronedesk.settings.io.output = "voice"
    before = dronedesk.avatar.state
    dronedesk._mouth(40)
    assert dronedesk.avatar.state is before


def test_a_chip_call_goes_to_the_assistant(dronedesk, monkeypatch):  # noqa: F811
    ran = []
    monkeypatch.setattr(dronedesk.assistant, "run_call", lambda call, shown="": ran.append((call.tool, call.params, shown)))
    dronedesk._on_chip({"label": "Отложить на 10 мин", "call": {"tool": "reminder.snooze", "params": {"minutes": 10}}})
    assert ran == [("reminder.snooze", {"minutes": 10}, "Отложить на 10 мин")]


def test_a_click_on_the_bubble_opens_the_typing_box_to_answer_her(dronedesk):  # noqa: F811
    dronedesk.bubble.opacity = 1.0
    dronedesk.bubble.on_click()
    assert dronedesk.type_box is not None and dronedesk.type_box.isVisible() and dronedesk.chat_panel is None
    dronedesk.type_box.close_box()


def test_a_drone_switch_dresses_the_open_chat(dronedesk):  # noqa: F811
    dronedesk._open_chat()
    dronedesk._apply_drone("v", load_avatar=False)
    from dronedesk.media.theme import accent_for

    assert dronedesk.chat_panel.look.accent == accent_for("v", dronedesk.settings.media.nori_accent)
    dronedesk.chat_panel.close_chat()


def test_the_chat_hotkey_is_on_the_settings_page_and_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    QApplication.instance() or QApplication([])
    from dronedesk.ui.dialogs import SettingsDialog

    settings = Settings()
    window = SettingsDialog(settings, ["Микрофон"], "Голос загружен", lambda _m: "ready")
    window.chat_hotkey.setText("ctrl+alt+j")
    window.apply()
    assert settings.chat.hotkey == "ctrl+alt+j"
    window.chat_hotkey.setText(settings.wake.hotkey)  # her own keys: refused, the old ones stay
    window.apply()
    assert settings.chat.hotkey == "ctrl+alt+j"
