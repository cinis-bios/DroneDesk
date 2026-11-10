"""The animation state machine (nori/ui/animation.py) and what the avatar does with it.

The machine has no Qt in it, so its rules are tested with a clock that is moved by hand. The avatar tests check the
wiring only: numbers, not looks. How it looks on the desktop is checked on the live window, not here.
"""

import pytest

from nori.assistant import State
from nori.ui import avatar as avatar_module
from nori.ui.animation import BLEND_S, CLIPS, MUSIC_PAUSED_S, POSES, Anim, Animator, clip_of, pose_for, smooth
from nori.ui.avatar import Avatar


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def machine():
    clock = Clock()
    return Animator(clock), clock


# ------------------------------------------------------------------ the machine

def test_every_state_asked_for_exists_and_every_clip_belongs_to_one():
    wanted = {"IDLE", "LISTENING", "THINKING", "SPEAKING", "HAPPY", "ANNOYED", "CONFUSED", "SURPRISED", "MUSIC_LISTENING",
              "MUSIC_PAUSED", "TRACK_CHANGED", "COMMAND_SUCCESS", "COMMAND_FAILED", "SLEEP", "WAKE_UP", "CHARACTER_SWITCHING"}
    assert wanted <= {a.name for a in Anim}
    one_shot = {"HAPPY", "ANNOYED", "CONFUSED", "SURPRISED", "TRACK_CHANGED", "COMMAND_SUCCESS", "COMMAND_FAILED", "WAKE_UP",
                "CHARACTER_SWITCHING"}
    assert one_shot <= {clip.anim.name for clip in CLIPS.values()}  # each of them can actually be played
    assert all(0.2 <= clip.length <= 3.0 for clip in CLIPS.values())


def test_what_she_does_for_the_user_beats_the_music():
    assert pose_for("idle", False, True, None) is Anim.MUSIC_LISTENING
    for busy, pose in (("listening", Anim.LISTENING), ("processing", Anim.THINKING), ("speaking", Anim.SPEAKING)):
        assert pose_for(busy, False, True, None) is pose
    assert pose_for("idle", True, True, None) is Anim.SLEEP
    assert pose_for("idle", False, False, 1.0) is Anim.MUSIC_PAUSED
    assert pose_for("idle", False, False, MUSIC_PAUSED_S + 1) is Anim.IDLE
    assert pose_for("error", False, True, None) is Anim.IDLE
    assert all(pose_for(s, a, m, None) in POSES for s in ("idle", "listening", "processing", "speaking", "error")
               for a in (False, True) for m in (False, True))


def test_a_change_of_pose_is_blended_not_cut(machine):
    anim, clock = machine
    anim.set_pose(Anim.MUSIC_LISTENING)
    assert anim.weight(Anim.MUSIC_LISTENING) == 0.0 and anim.blending
    clock.now += BLEND_S / 2
    assert 0.0 < anim.weight(Anim.MUSIC_LISTENING) < 1.0
    clock.now += BLEND_S
    assert anim.weight(Anim.MUSIC_LISTENING) == 1.0 and not anim.blending
    anim.set_pose(Anim.LISTENING)  # she is called while she sways: the sway fades, it does not stop dead
    assert anim.weight(Anim.MUSIC_LISTENING) == 1.0
    clock.now += BLEND_S / 2
    assert 0.0 < anim.weight(Anim.MUSIC_LISTENING) < 1.0
    clock.now += BLEND_S
    assert anim.weight(Anim.MUSIC_LISTENING) == 0.0 and anim.weight(Anim.LISTENING) == 1.0


def test_a_pose_left_halfway_leaves_from_where_it_was(machine):
    anim, clock = machine
    anim.set_pose(Anim.LISTENING)
    clock.now += BLEND_S / 2
    reached = anim.weight(Anim.LISTENING)
    anim.set_pose(Anim.IDLE)
    assert anim.weight(Anim.LISTENING) == pytest.approx(reached)  # no jump to full and back
    assert not anim.set_pose(Anim.IDLE)  # the same pose again changes nothing
    with pytest.raises(ValueError):
        anim.set_pose(Anim.HAPPY)  # a clip is not a pose


def test_a_stronger_clip_interrupts_and_a_weaker_one_is_dropped(machine):
    anim, clock = machine
    assert anim.play("click").kind == "click"
    assert anim.play("alarm").kind == "alarm"  # the alarm cuts the hop of a click short
    assert anim.play("click") is None and anim.play("roll") is None and anim.play("success") is None
    assert anim.clip().kind == "alarm" and anim.active is Anim.ALERT
    clock.now += CLIPS["alarm"].length + 0.01
    assert anim.clip() is None and anim.active is anim.pose
    assert anim.play("roll").kind == "roll"  # and nothing that was dropped comes back later


def test_an_equal_clip_starts_again_and_nothing_queues(machine):
    anim, clock = machine
    anim.play("click")
    clock.now += 0.2
    anim.play("click")
    assert anim.clip_age() == 0.0
    for _ in range(50):  # a burst of events
        anim.play("success")
    clock.now += CLIPS["success"].length + 0.01
    assert anim.clip() is None  # one played; forty-nine did not wait behind it


def test_an_unknown_kind_is_a_short_neutral_move():
    clip = clip_of("no-such-move")
    assert clip.kind == "no-such-move" and clip.length == 0.5 and clip.eyes is None


def test_smooth_has_no_speed_at_the_ends():
    assert smooth(-1) == 0.0 and smooth(2) == 1.0 and smooth(0.5) == 0.5
    assert smooth(0.01) < 0.01 and smooth(0.99) > 0.99


# ------------------------------------------------------------------ the avatar

@pytest.fixture
def avatar(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(avatar_module, "_now", clock)
    monkeypatch.setattr(avatar_module, "_hour", lambda: 14)
    a = Avatar(150, "full")
    a.clock = clock
    a.set_state(State.WAITING)
    clock.now += 5  # the wake-up move is over
    a._tick()
    return a


def offset(a):
    return a._body_offset(0.0, True, False, False)


def test_being_called_is_a_start_and_then_the_lean(avatar):
    avatar.set_state(State.LISTENING)
    assert avatar._react[0] == "called" and avatar.anim.pose is Anim.LISTENING
    assert avatar._timer.interval() <= 34  # drawn smoothly while it lasts
    avatar.clock.now += 2
    avatar._tick()
    assert offset(avatar)[1] < 0  # still leaning in


def test_she_comes_down_from_listening_over_a_moment(avatar):
    avatar.set_state(State.LISTENING)
    avatar.clock.now += 2
    up = offset(avatar)[1]
    avatar.set_state(State.THINKING)
    assert offset(avatar)[1] == pytest.approx(up, abs=0.01)  # the first frame after: where she was
    avatar.clock.now += BLEND_S / 2
    assert up < offset(avatar)[1] < 0
    avatar.clock.now += BLEND_S
    assert offset(avatar)[1] == pytest.approx(0.0, abs=0.01)


def test_a_result_shows_in_her_and_an_alarm_is_not_cut_short(avatar):
    avatar.flash(True)
    assert avatar._react[0] == "success"
    avatar.clock.now += 0.2
    assert offset(avatar)[1] > 0  # the nod
    avatar.react("alarm")
    avatar.react("click")
    avatar.flash(False)
    assert avatar._react[0] == "alarm"


def test_the_music_fades_in_and_out_and_a_new_track_gets_a_look(avatar):
    avatar.set_music(True, 0.0)
    assert avatar.anim.pose is Anim.MUSIC_LISTENING
    avatar.set_track("Thunder")
    assert avatar._react[0] == "track"
    avatar.clock.now += 2
    avatar.set_track("Thunder")  # the same title again is not news
    assert avatar._react[0] == "track" and avatar.anim.clip() is None
    avatar.set_track("Believer")
    assert avatar.anim.clip().kind == "track"
    avatar.clock.now += 2
    moving = [avatar._body_offset(t / 10, True, False, False) for t in range(40)]
    assert any(abs(dx) > 0.2 for dx, _dy, _tilt in moving)  # she sways
    avatar.set_music(False, 0.0)
    assert avatar.anim.pose is Anim.MUSIC_PAUSED
    avatar.clock.now += BLEND_S + 0.01
    assert all(dx == 0.0 and tilt == 0.0 for dx, _dy, tilt in (avatar._body_offset(t / 10, True, False, False) for t in range(40)))
    avatar.clock.now += MUSIC_PAUSED_S
    avatar._tick()
    assert avatar.anim.pose is Anim.IDLE


def test_she_does_not_sway_to_the_music_while_she_listens_to_the_user(avatar):
    avatar.set_music(True, 0.0)
    avatar.clock.now += 1
    avatar.set_state(State.LISTENING)
    assert avatar.anim.pose is Anim.LISTENING
    avatar.set_track("Believer")
    assert avatar._react[0] == "called"  # a new track is not a reason to nod while the user talks
    avatar.clock.now += BLEND_S + 0.01
    assert all(tilt == 0.0 for _dx, _dy, tilt in (avatar._body_offset(t / 10, True, False, False) for t in range(40)))


def test_animation_off_plays_no_new_moves(avatar):
    avatar.set_animation("off")
    avatar.flash(True)
    avatar.set_state(State.LISTENING)
    assert avatar._react[0] not in ("success", "called")
    assert offset(avatar) == (0.0, 0.0, 0.0)


def test_asleep_stays_cheap(avatar):
    avatar.set_state(State.SLEEPING)
    assert avatar._react[0] == "settle" and avatar._timer.interval() >= 250
    avatar.flash(True)
    assert avatar._react[0] == "settle"  # a result bubble while she sleeps does not make her nod
