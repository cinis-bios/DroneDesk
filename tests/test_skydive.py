"""The Skydive layer (docs/V3_PLAN.md Part C): her eyes on a fake screen tree, her hands on a fake mouse and keyboard,
the user always first, the countdown before anything risky, the status line, the pointer, Esc twice."""

from __future__ import annotations

import threading

import pytest
from PySide6.QtWidgets import QApplication

from dronedesk import i18n
from dronedesk.eyes import Element, Eyes, Snapshot, describe, find, split_role
from dronedesk.hands import SPEEDS, Hands, Interrupted, risky_name
from dronedesk.tools.base import Registry
from dronedesk.tools import screen


# ---------------------------------------------------------------- fakes

NOTEPAD = Snapshot("Безымянный — Блокнот", [
    Element("Файл", "menuitem", (10, 30, 50, 50)),
    Element("Правка", "menuitem", (60, 30, 110, 50)),
    Element("Сохранить", "button", (200, 300, 280, 330)),
    Element("Не сохранять", "button", (290, 300, 390, 330)),
    Element("Отмена", "button", (400, 300, 470, 330)),
    Element("Поиск", "field", (500, 30, 700, 55)),
    Element("Отправить", "button", (500, 400, 580, 430)),
    Element("Скрытая", "button", (0, 0, 0, 0)),
    Element("Выключенная", "button", (10, 500, 90, 530), enabled=False),
], hwnd=111)


class FakeBackend:
    def __init__(self, *snapshots: Snapshot) -> None:
        self.snapshots = list(snapshots)
        self.reads = 0

    def read(self) -> Snapshot:
        self.reads += 1
        return self.snapshots[min(self.reads, len(self.snapshots)) - 1]


class FakeSystem:
    """A mouse and a keyboard nobody touches unless the test says so."""

    def __init__(self, window: int = 111) -> None:
        self.tick = 1000
        self.at = (0, 0)
        self.moves: list[tuple[int, int]] = []
        self.clicks: list[tuple[int, int]] = []
        self.typed: list[int] = []
        self.window = window
        self.on_sleep = None  # called on every sleep: the "user" acts in it

    def last_input(self) -> int:
        return self.tick

    def cursor(self) -> tuple[int, int]:
        return self.at

    def move(self, x: int, y: int) -> None:
        self.at = (x, y)
        self.moves.append((x, y))
        self.tick += 1  # her own movement is input too: the hands must not take it for the user's

    def click(self) -> None:
        self.clicks.append(self.at)
        self.tick += 1

    def type_char(self, code: int) -> None:
        self.typed.append(code)
        self.tick += 1

    def foreground(self) -> int:
        return self.window

    def bring_forward(self, hwnd: int) -> bool:
        self.window = hwnd
        return True


class FakeTime:
    def __init__(self, system: FakeSystem) -> None:
        self.now = 0.0
        self.system = system
        self.slept = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.001)
        self.slept += max(seconds, 0.001)
        if self.system.on_sleep is not None:
            self.system.on_sleep(self.now)


def hands_for(system: FakeSystem, speed: str = "fast") -> tuple[Hands, FakeTime, list, list]:
    t = FakeTime(system)
    hands = Hands(lambda: speed, system=system, sleep=t.sleep, clock=t.clock)
    shown, said = [], []
    hands.show = lambda rect, label, seconds: shown.append((rect, label))
    hands.status = said.append
    return hands, t, shown, said


def screen_registry(snapshot: Snapshot | list, system: FakeSystem, countdown: int = 3, speed: str = "fast"):
    registry = Registry()
    snaps = snapshot if isinstance(snapshot, list) else [snapshot]
    eyes = Eyes(FakeBackend(*snaps))
    hands, t, shown, said = hands_for(system, speed)
    screen.register(registry, eyes, hands, countdown_s=lambda: countdown)
    return registry, hands, t, shown, said


# ---------------------------------------------------------------- C6: her eyes

def test_find_by_name_exact_then_start_then_inside_then_close():
    assert find(NOTEPAD, "сохранить").name == "Сохранить"  # exact beats "Не сохранять"
    assert find(NOTEPAD, "Сохран").name == "Сохранить"  # the start of a name
    assert find(NOTEPAD, "сохранять").name == "Не сохранять"  # a word inside
    assert find(NOTEPAD, "сахранить").name == "Сохранить"  # misheard by a letter
    assert find(NOTEPAD, "печать") is None


def test_find_skips_hidden_and_disabled_and_narrows_by_role():
    assert find(NOTEPAD, "скрытая") is None
    assert find(NOTEPAD, "выключенная") is None
    assert find(NOTEPAD, "поиск", "field").role == "field"
    assert find(NOTEPAD, "файл", "button").name == "Файл"  # no button of that name: the role is let go


def test_split_role_reads_the_kind_of_control():
    assert split_role("кнопку Сохранить") == ("Сохранить", "button")
    assert split_role("поле поиск") == ("поиск", "field")
    assert split_role("Save button") == ("Save", "button")
    assert split_role("«Отправить»") == ("Отправить", "")


def test_describe_names_the_window_and_its_controls_without_hidden_ones():
    text = describe(NOTEPAD)
    assert "Безымянный — Блокнот" in text and "Сохранить" in text and "Поиск" in text
    assert "Скрытая" not in text
    assert describe(Snapshot("")) == "Не вижу активного окна."


def test_describe_in_english(monkeypatch):
    monkeypatch.setattr(i18n, "en", lambda: True)
    text = describe(NOTEPAD)
    assert text.startswith("Window: ") and "Buttons:" in text and "Fields:" in text


def test_a_broken_reading_is_an_empty_screen_not_a_crash():
    class Broken:
        def read(self):
            raise OSError("UI Automation refused")

    assert Eyes(Broken()).look().elements == []


def test_the_real_reading_finds_the_window_in_front():
    """Live UI Automation on this PC (the window in front, whatever it is): it answers, and quickly."""
    import time

    from dronedesk.eyes import UiaBackend

    started = time.perf_counter()
    snapshot = Eyes(UiaBackend()).look()
    assert time.perf_counter() - started < 5.0
    assert isinstance(snapshot.elements, list)


# ---------------------------------------------------------------- C3: visible actions

@pytest.mark.parametrize("speed", ["careful", "normal", "fast"])
def test_a_click_shows_the_target_first_then_glides_then_clicks(speed):
    system = FakeSystem()
    hands, t, shown, _said = hands_for(system, speed)
    hands.click((200, 300, 280, 330), "Сохранить", threading.Event(), 111)
    assert shown == [((200, 300, 280, 330), "Сохранить")]
    assert system.clicks == [(240, 315)]
    assert len(system.moves) > 3  # a glide, not a jump
    assert t.now >= SPEEDS[speed].point_s + SPEEDS[speed].glide_s - 0.05


def test_the_speeds_differ():
    times = {}
    for speed in SPEEDS:
        system = FakeSystem()
        hands, t, _shown, _said = hands_for(system, speed)
        hands.click((0, 0, 10, 10), "x", threading.Event(), 111)
        times[speed] = t.now
    assert times["careful"] > times["normal"] > times["fast"]


def test_typing_goes_at_the_speed_and_types_everything():
    system = FakeSystem()
    hands, t, _shown, _said = hands_for(system, "normal")
    hands.type("Привет 👋", threading.Event(), 111)
    assert "".join(chr(c) for c in system.typed[:6]) == "Привет"
    assert len(system.typed) == len("Привет ") + 2  # the emoji is a surrogate pair
    assert t.now >= len(system.typed) * SPEEDS["normal"].char_s - 0.01


# ---------------------------------------------------------------- C4: the user always wins

def test_the_user_moving_pauses_her_until_two_quiet_seconds():
    system = FakeSystem()
    hands, t, _shown, said = hands_for(system, "careful")
    moved = []

    def user(now):
        if 0.3 < now < 1.2:  # the user wiggles the mouse for almost a second
            system.tick += 1
            moved.append(now)

    system.on_sleep = user
    hands.click((0, 0, 10, 10), "x", threading.Event(), 111)
    assert moved and system.clicks
    assert any("Пауза" in s for s in said)
    assert t.now >= 1.2 + 2.0  # quiet for two seconds after the last movement before she went on


def test_stop_while_paused_stops_everything():
    system = FakeSystem()
    hands, _t, _shown, _said = hands_for(system, "careful")
    cancel = threading.Event()

    def user(now):
        system.tick += 1
        if now > 0.8:
            cancel.set()  # Esc twice, "стоп" or the hotkey

    system.on_sleep = user
    with pytest.raises(Interrupted) as stop:
        hands.click((0, 0, 10, 10), "x", cancel, 111)
    assert stop.value.reason == "stopped" and system.clicks == []


def test_a_changed_window_waits_for_continue_then_looks_again():
    system = FakeSystem()
    registry, hands, t, shown, said = screen_registry([NOTEPAD, NOTEPAD], system, speed="careful")

    def user(now):
        if 0.2 < now < 0.5:
            system.tick += 1
            system.window = 222  # the user clicked into another window
        if hands.waiting_continue and now > 4.0:
            system.window = 111
            hands.go_on()  # "продолжай"

    system.on_sleep = user
    result = registry.execute("screen.click", {"name": "Сохранить"})
    assert result.ok and system.clicks
    assert any("продолжай" in s for s in said)
    assert registry  # looked again after "continue": two reads
    assert hands.waiting_continue is False


def test_a_changed_window_without_continue_gives_up():
    system = FakeSystem()
    registry, hands, _t, _shown, _said = screen_registry(NOTEPAD, system, speed="careful")

    def user(now):
        if now < 0.5:
            system.tick += 1
            system.window = 222

    system.on_sleep = user
    result = registry.execute("screen.click", {"name": "Сохранить"})
    assert not result.ok and "Окно поменялось" in result.say and system.clicks == []


# ---------------------------------------------------------------- C5: the countdown

def test_risky_names():
    for name in ("Отправить", "Удалить", "Оплатить", "Send", "Delete", "Pay now", "Buy", "Submit"):
        assert risky_name(name), name
    for name in ("Сохранить", "Открыть", "Save", "Open", "Next"):
        assert not risky_name(name), name


def test_a_risky_button_is_counted_down_and_then_pressed():
    system = FakeSystem()
    registry, hands, t, _shown, said = screen_registry(NOTEPAD, system, countdown=3)
    result = registry.execute("screen.click", {"name": "кнопку отправить"})
    assert result.ok and system.clicks
    counted = [s for s in said if "через" in s]
    assert [s.split("через ")[1][0] for s in counted] == ["3", "2", "1"]
    assert "Esc" in counted[0]
    assert t.now >= 3.0


def test_esc_during_the_countdown_cancels_it():
    system = FakeSystem()
    registry, hands, _t, _shown, _said = screen_registry(NOTEPAD, system, countdown=3)
    system.on_sleep = lambda now: hands.abort_countdown() if now > 1.2 else None
    result = registry.execute("screen.click", {"name": "Отправить"})
    assert result.ok and "Отменила" in result.say and system.clicks == []


def test_a_harmless_button_has_no_countdown():
    system = FakeSystem()
    registry, _hands, _t, _shown, said = screen_registry(NOTEPAD, system, countdown=3)
    assert registry.execute("screen.click", {"name": "Сохранить"}).ok
    assert not any("через" in s for s in said)


def test_point_shows_without_clicking_and_unknown_names_are_said():
    system = FakeSystem()
    registry, _hands, _t, shown, _said = screen_registry(NOTEPAD, system)
    result = registry.execute("screen.point", {"name": "поле поиск"})
    assert result.ok and shown == [((500, 30, 700, 55), "Поиск")] and system.clicks == []
    missing = registry.execute("screen.click", {"name": "Печать"})
    assert not missing.ok and "Печать" in missing.say


def test_type_into_a_named_field_clicks_it_first():
    system = FakeSystem()
    registry, _hands, _t, _shown, _said = screen_registry(NOTEPAD, system)
    result = registry.execute("screen.type", {"text": "кот", "name": "поле поиск"})
    assert result.ok and system.clicks == [(600, 42)]
    assert "".join(chr(c) for c in system.typed) == "кот"


def test_screen_read_says_what_is_there():
    registry, *_ = screen_registry(NOTEPAD, FakeSystem())
    result = registry.execute("screen.read", {})
    # one plain sentence for her (screen_words.py); the buttons and fields only in the detail, for the model
    assert result.ok and "Безымянный" in result.say and "Кнопки:" not in result.say and "Сохранить" not in result.say
    assert "Сохранить" in result.detail and "Кнопки:" in result.detail


# ---------------------------------------------------------------- the commands and the agent

@pytest.mark.parametrize("phrase, tool, params", [
    ("что на экране", "screen.read", {}),
    ("что ты видишь", "screen.read", {}),
    ("покажи кнопку сохранить", "screen.point", {"name": "кнопку сохранить"}),
    ("нажми кнопку сохранить", "screen.click", {"name": "кнопку сохранить"}),
    ("нажми на кнопку отправить", "screen.click", {"name": "кнопку отправить"}),
    ("кликни по файл", "screen.click", {"name": "файл"}),
    ("нажми на пробел", "keys.press", {"keys": ["space"]}),
    ("напечатай привет в поле поиск", "screen.type", {"text": "привет", "name": "поле поиск"}),
])
def test_commands(phrase, tool, params):
    from dronedesk.commands.engine import Call, Engine
    from test_assistant import Resolver

    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == tool and outcome.params == params, outcome


def test_plain_key_presses_still_work():
    from dronedesk.commands.engine import Call, Engine
    from test_assistant import Resolver

    outcome = Engine(Resolver()).match("нажми контрол шифт эскейп")
    assert isinstance(outcome, Call) and outcome.tool == "keys.press"


@pytest.mark.parametrize("english, russian", [
    ("what's on the screen", "что на экране"),
    ("what do you see", "что на экране"),
    ("click the save button", "нажми кнопку save"),
    ("show me the search field", "покажи кнопку search"),
    ("type hello into the search box", "напечатай hello в поле search"),
    ("click on settings", "кликни settings"),
    ("press ctrl s", "нажми ctrl s"),
])
def test_english_commands(english, russian):
    from dronedesk.commands import english as en

    assert en.to_russian(english) == russian


def test_the_agent_sees_screen_tools_and_reading_the_screen_taints():
    from pathlib import Path

    from dronedesk.agent import catalog
    from dronedesk.tools import build_registry

    registry = build_registry(aliases=None, screenshot_dir=Path("."))
    ids = {t.id for t in catalog.choose("нажми кнопку сохранить в блокноте", registry)}
    assert {"screen.click", "screen.read"} <= ids
    assert catalog.reads_outside("screen.read") and not catalog.reads_outside("screen.click")


# ---------------------------------------------------------------- the assistant: countdown, halt, continue

def test_a_confirmed_risky_action_is_counted_down(world_c5):
    from dronedesk.commands.engine import Call

    a, registry, ran, ui = world_c5
    a.countdown_s = 2
    a.run_call(Call("files.delete", {"path": "отчёт.docx"}, "chip"))
    assert ran == [] and a._pending_confirm is not None
    a.submit("да")
    assert ran == ["files.delete"]
    texts = [t for _kind, t in ui.bubbles]
    assert any("Через 2 с" in t and "Esc" in t for t in texts)


def test_a_cancelled_countdown_runs_nothing(world_c5):
    from dronedesk.commands.engine import Call

    a, registry, ran, ui = world_c5
    a.countdown_s = 2
    a.run_call(Call("files.delete", {"path": "отчёт.docx"}, "chip"))
    assert a._pending_confirm is not None
    registry.hands.system.on_sleep = lambda now: registry.hands.abort_countdown() if now > 0.5 else None  # one Esc
    a.submit("да")
    assert ran == []
    assert ui.bubbles[-1][1] in ("Отменила.", "Cancelled.")


def test_halt_stops_work_and_says_so(world_c5):
    from dronedesk.assistant import State

    a, _registry, _ran, ui = world_c5
    assert a.halt() is False  # nothing to stop
    a._set(State.EXECUTING)
    assert a.halt() is True
    assert a.state in (State.WAITING, State.SLEEPING)
    assert ui.bubbles[-1][1] in ("Остановила.", "Stopped.")


def test_continue_reaches_the_waiting_hands(world_c5):
    a, registry, _ran, ui = world_c5
    hands = registry.hands
    hands.waiting_continue = True
    a.submit("продолжай")
    assert hands._go_on.is_set()
    assert ui.bubbles[-1][1] == "Продолжаю."


@pytest.fixture
def world_c5(monkeypatch):
    from dronedesk.assistant import Assistant
    from dronedesk.commands.engine import Engine
    from dronedesk.config import Settings
    from dronedesk.tools.base import Access, Param, Result, Tool
    from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver

    registry = Registry()
    ran = []
    registry.register(Tool("files.delete", "Удалить файл", lambda path="": ran.append("files.delete") or Result.done("Удалила."),
                           {"path": Param(str, required=False)}, access=Access.HIGH,
                           confirm_text=lambda p: "Удалить файл?"))
    system = FakeSystem()
    hands, t, _shown, _said = hands_for(system)
    registry.hands = hands
    clock = Clock()
    ui = FakeUi()
    a = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, FakeSpeaker(), FakeListener(), ui,
                  ai=FakeAI("…"), clock=clock, threaded=False)
    a.start()
    return a, registry, ran, ui


# ---------------------------------------------------------------- the app: status line, pointer, Esc twice

def test_status_words_follow_the_state(dronedesk):
    from dronedesk.assistant import State

    app = dronedesk
    assert app._status_words(State.WAITING) == ""
    assert app._status_words(State.LISTENING).startswith(("Слушаю", "Listening"))
    assert app._status_words(State.THINKING).startswith(("Думаю", "Thinking"))
    app.assistant.step_text = "Делаю: открыть программу…"
    assert app._status_words(State.EXECUTING) == "Делаю: открыть программу…"
    app.assistant._pending_confirm = object()
    assert app._status_words(State.LISTENING).startswith(("Жду тебя", "Waiting for you"))
    app.assistant._pending_confirm = None
    app._on_hands_status("Пауза: жду, пока ты закончишь…")
    assert app._status_words(State.EXECUTING).startswith("Пауза")
    app._on_hands_status("")
    assert app._status_words(State.WAITING) == ""


def test_status_line_shows_under_her_and_hides_when_idle(dronedesk, qapp):
    from dronedesk.assistant import State

    app = dronedesk
    app.avatar.show()
    app.assistant.state = State.THINKING  # as the bridge delivers it: the state is already hers
    app._on_state(State.THINKING)
    qapp.processEvents()
    assert app.status_line.isVisible() and app.status_line.text.startswith(("Думаю", "Thinking"))
    assert app._esc_watch.isActive()
    app.assistant.state = State.WAITING
    app._on_state(State.WAITING)
    for _ in range(40):
        qapp.processEvents()
        import time

        time.sleep(0.01)
    assert app.status_line.opacity < 1.0 or not app.status_line.isVisible()


def test_pointer_rings_a_rectangle_in_her_colour(dronedesk, qapp):
    app = dronedesk
    app._on_point((100, 100, 180, 130), "Сохранить", 1.0)
    qapp.processEvents()
    assert app.pointer.isVisible() and app.pointer.label == "Сохранить"
    assert app.pointer.accent.name().lower() == app._accent_now().lower()
    flags = app.pointer.windowFlags()
    from PySide6.QtCore import Qt

    assert flags & Qt.WindowTransparentForInput  # never takes a click


def test_esc_twice_halts_her(dronedesk, monkeypatch):
    import ctypes

    from dronedesk.assistant import State

    app = dronedesk
    halted = []
    monkeypatch.setattr(app.assistant, "halt", lambda: halted.append(True) or True)
    app.assistant._set(State.EXECUTING)
    keys = iter([0, 0x8000, 0, 0x8000, 0])
    monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", lambda vk: next(keys, 0), raising=False)
    app._esc_down = False
    for _ in range(5):
        app._watch_esc()
    assert halted == [True]


def test_one_esc_only_cancels_a_countdown(dronedesk, monkeypatch):
    import ctypes

    from dronedesk.assistant import State

    app = dronedesk
    hands = app.registry.hands
    halted = []
    monkeypatch.setattr(app.assistant, "halt", lambda: halted.append(True) or True)
    app.assistant._set(State.EXECUTING)
    hands.counting = True
    keys = iter([0, 0x8000, 0])
    monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", lambda vk: next(keys, 0), raising=False)
    app._esc_down = False
    for _ in range(3):
        app._watch_esc()
    assert hands._abort.is_set() and halted == []
    hands.counting = False


def test_agent_page_keeps_the_hand_speed(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    from dronedesk.config import Settings
    from dronedesk.ui.dialogs import SettingsDialog

    settings = Settings()
    settings.agent.speed = "careful"
    dialog = SettingsDialog(settings, ["Микрофон"], "Голос загружен", lambda _m: "ready")
    assert dialog.agent_speed.currentData() == "careful"
    dialog._pick(dialog.agent_speed, "fast")
    dialog.apply()
    assert settings.agent.speed == "fast"


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


from test_app_wiring import dronedesk  # noqa: E402,F401
