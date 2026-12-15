"""Low battery: she stops transcribing the room and listens only after a click or the hotkey.

The policy and the Windows status parsing are tested on plain values; the assistant with the usual fakes (no
microphone, no battery is read here).
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import State  # noqa: E402
from dronedesk.power import Power, PowerSaver, parse, read_power  # noqa: E402

from test_assistant import world  # noqa: E402,F401  (fixture)

# ------------------------------------------------------------ Windows' status -> Power


@pytest.mark.parametrize("fields,expected", [
    ((1, 8, 55), Power(55, False)),  # plugged in and charging
    ((1, 1, 100), Power(100, False)),  # plugged in, full
    ((0, 1, 80), Power(80, True)),  # on the battery
    ((0, 4, 5), Power(5, True)),  # critical
    ((1, 9, 40), Power(40, False)),  # charging
    ((0, 8, 30), Power(30, False)),  # a charging flag wins over a line that reads "offline"
    ((1, 128, 255), Power(None, False)),  # a desktop: no battery
    ((255, 255, 255), Power(None, False)),  # nothing is known
    ((0, 255, 50), Power(50, True)),  # the flag is unknown, the percentage is not
    ((0, 1, 255), Power(None, True)),  # on the battery, the level unknown
])
def test_the_status_windows_reports(fields, expected):
    assert parse(*fields) == expected


def test_windows_own_battery_saver_counts_only_off_the_charger():
    assert parse(0, 1, 70, system_flag=1).os_saver and not parse(1, 9, 70, system_flag=1).os_saver
    assert parse(0, 1, 70, system_flag=1).low_reason == "заряд 70%"
    assert parse(0, 1, 255, system_flag=1).low_reason == "включена экономия заряда Windows"


def test_the_real_battery_can_be_read_here():
    power = read_power()
    assert isinstance(power, Power) and (power.percent is None or 0 <= power.percent <= 100)


# --------------------------------------------------------------------- the policy


def test_it_comes_on_at_the_threshold_and_only_on_the_battery():
    saver = PowerSaver()
    assert saver.update(Power(40, True), below=20) is None
    assert saver.update(Power(21, True), below=20) is None
    assert saver.update(Power(20, True), below=20) is True  # at the threshold
    assert saver.update(Power(19, True), below=20) is None  # already on: no news
    assert saver.update(Power(15, False), below=20) is False  # the charger is in
    assert saver.update(Power(15, False), below=20) is None


def test_a_low_charge_on_the_charger_is_not_low():
    assert PowerSaver().update(Power(5, False), below=20) is None


def test_a_desktop_or_an_unknown_level_never_saves():
    saver = PowerSaver()
    assert saver.update(Power(None, False)) is None and saver.update(Power(None, True)) is None and not saver.on


def test_windows_own_saver_switches_it_on_whatever_the_level():
    saver = PowerSaver()
    assert saver.update(Power(80, True, os_saver=True), below=20) is True
    assert saver.update(Power(80, True, os_saver=False), below=20) is False  # and off when Windows' saver is off and the charge is fine


def test_it_can_be_switched_off_in_the_settings():
    saver = PowerSaver()
    saver.update(Power(10, True), below=20)
    assert saver.update(Power(10, True), enabled=False, below=20) is False
    assert saver.update(Power(10, True), enabled=False, below=20) is None


def test_a_threshold_changed_in_the_settings_applies_at_once():
    saver = PowerSaver()
    assert saver.update(Power(35, True), below=30) is None
    assert saver.update(Power(35, True), below=40) is True  # raised: 35 is now low
    assert saver.update(Power(35, True), below=40) is None
    assert saver.update(Power(35, True), below=20) is False  # lowered: 35 is 15 points above it, the saving lets go


def test_it_does_not_flicker_around_the_threshold():
    saver = PowerSaver()
    saver.update(Power(20, True), below=20)
    assert saver.update(Power(22, True), below=20) is None  # a reading that wobbles up by a couple of points
    assert saver.update(Power(24, True), below=20) is None
    assert saver.update(Power(25, True), below=20) is False  # a real recovery (5 points) lets go


# --------------------------------------------------------------- the assistant


def test_a_low_battery_closes_the_microphone_and_tells_why(world):
    assistant, _ran, _speaker, listener, ui, *_ = world
    assert assistant.state is State.WAITING and listener.open
    assistant.set_power_saver(True, "заряд 18%")
    assert assistant.state is State.SLEEPING and not listener.open
    kind, text = ui.bubbles[-1]
    assert kind == "status" and "заряд 18%" in text and "по клику" in text and "CTRL+ALT+N" in text


def test_a_click_still_listens_and_then_goes_back_to_not_listening(world):
    assistant, _ran, _speaker, listener, _ui, _ai, clock = world
    assistant.set_power_saver(True, "заряд 18%")
    assistant.activate()
    assert assistant.state is State.LISTENING and listener.open
    clock.now += assistant.settings.wake.click_window_s + 1
    assistant.tick()
    assert assistant.state is State.SLEEPING and not listener.open  # not WAITING: that would be the name again


def test_a_command_after_a_click_runs_and_she_settles_to_click_only(world):
    assistant, ran, _speaker, listener, *_ = world
    assistant.set_power_saver(True, "заряд 18%")
    assistant.activate()
    assistant.on_final("открой телеграм")
    assert ran == [("open", "tg")]
    assistant.speech_finished()
    assistant.tick()
    assert assistant.state in (State.LISTENING, State.SLEEPING)  # never WAITING for the name on a low battery


def test_the_name_does_nothing_while_she_is_saving(world):
    assistant, ran, *_ = world
    assistant.set_power_saver(True, "заряд 18%")
    assistant.on_final("нори открой телеграм")  # she would not even be hearing it
    assert ran == []


def test_the_charger_brings_the_name_back(world):
    assistant, _ran, _speaker, listener, ui, *_ = world
    assistant.set_power_saver(True, "заряд 18%")
    assistant.set_power_saver(False)
    assert assistant.state is State.WAITING and listener.open
    assert "по имени" in ui.bubbles[-1][1]


def test_the_charger_does_not_wake_one_the_user_sent_to_sleep(world):
    assistant, _ran, _speaker, listener, *_ = world
    assistant.set_power_saver(True, "заряд 18%")
    assistant.sleep()  # the user said so
    assistant.set_power_saver(False)
    assert assistant.state is State.SLEEPING and not listener.open


def test_nor_one_that_is_asleep_because_nobody_is_there(world):
    assistant, *_ = world
    assistant.sleep(automatic=True)
    assistant.set_power_saver(True, "заряд 18%")
    assistant.set_power_saver(False)
    assert assistant.state is State.SLEEPING  # the presence watch wakes her when the user is back


def test_with_voice_wake_already_off_nothing_changes(world):
    assistant, _ran, _speaker, _listener, ui, *_ = world
    assistant.settings.wake.enabled = False
    assistant.start()
    before = len(ui.bubbles)
    assistant.set_power_saver(True, "заряд 18%")
    assert assistant.state is State.SLEEPING and len(ui.bubbles) == before  # no "low battery" noise: she was click-only


def test_the_same_news_twice_is_one_message(world):
    assistant, _ran, _speaker, _listener, ui, *_ = world
    assistant.set_power_saver(True, "заряд 18%")
    count = len(ui.bubbles)
    assistant.set_power_saver(True, "заряд 17%")
    assert len(ui.bubbles) == count


# ------------------------------------------------------------------- the avatar


def test_the_idle_avatar_is_redrawn_less_often_while_saving():
    from PySide6.QtWidgets import QApplication

    from dronedesk.ui.avatar import Avatar

    QApplication.instance() or QApplication([])
    a = Avatar(size=150, animation="enhanced")
    a.set_state(State.WAITING)
    busy = a._timer.interval()
    a.set_power_saver(True)
    assert a._timer.interval() >= 250 > busy
    a.set_power_saver(False)
    assert a._timer.interval() == busy


# ------------------------------------------------------ the glue in the application


def test_the_application_reads_the_battery_and_tells_the_assistant_the_avatar_and_the_tray(world, monkeypatch):
    """DroneDeskApp._check_power on stand-ins: the same function the 30-second timer calls."""
    import types

    from PySide6.QtWidgets import QApplication

    import dronedesk.app as app_module
    from dronedesk.ui.avatar import Avatar

    QApplication.instance() or QApplication([])
    assistant, _ran, _speaker, listener, *_ = world
    tips = []
    me = types.SimpleNamespace(power_policy=PowerSaver(), settings=assistant.settings, assistant=assistant,
                               avatar=Avatar(size=150), tray=types.SimpleNamespace(setToolTip=tips.append))
    reading = [Power(18, True)]
    monkeypatch.setattr(app_module, "read_power", lambda: reading[0])
    app_module.DroneDeskApp._check_power(me)
    assert assistant.power_saver and assistant.state is State.SLEEPING and not listener.open
    assert me.avatar.saving_power and tips[-1].endswith("экономия батареи")
    app_module.DroneDeskApp._check_power(me)  # the same reading again: nothing new
    assert len(tips) == 1
    reading[0] = Power(18, False)  # the charger
    app_module.DroneDeskApp._check_power(me)
    assert not assistant.power_saver and assistant.state is State.WAITING and listener.open
    assert not me.avatar.saving_power and tips[-1] == app_module.PRODUCT


def test_switching_the_saver_off_in_the_settings_lets_go_at_once(world, monkeypatch):
    import types

    import dronedesk.app as app_module
    from PySide6.QtWidgets import QApplication
    from dronedesk.ui.avatar import Avatar

    QApplication.instance() or QApplication([])
    assistant, *_ = world
    me = types.SimpleNamespace(power_policy=PowerSaver(), settings=assistant.settings, assistant=assistant,
                               avatar=Avatar(size=150), tray=types.SimpleNamespace(setToolTip=lambda _t: None))
    monkeypatch.setattr(app_module, "read_power", lambda: Power(10, True))
    app_module.DroneDeskApp._check_power(me)
    assert assistant.power_saver
    assistant.settings.power.saver = False
    app_module.DroneDeskApp._check_power(me)
    assert not assistant.power_saver and assistant.state is State.WAITING
