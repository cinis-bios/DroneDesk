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


# ------------------------------------------------------------------ 14.11.2026: dance, squash and stretch, particles

def test_every_drone_has_a_dance_and_the_common_idle_numbers_are_clips():
    from nori.characters import ROSTER
    from nori.ui.animation import COMMON_ACTS, DANCES

    assert all(c.motion.dance in DANCES for c in ROSTER)
    assert len({c.motion.dance for c in ROSTER if c.selectable}) >= 4  # they do not all move alike
    assert all(kind in CLIPS for kind in (*COMMON_ACTS, "wiggle"))


def test_she_keeps_her_own_beat_when_none_is_heard_and_takes_a_heard_one_at_once(avatar):
    from nori.ui.animation import BEAT_QUIET_S, GROOVE_PERIOD_S

    avatar.set_music(True, 0.0)  # an external player: its sound is never captured
    assert avatar._beats == 0
    for _ in range(40):
        avatar.clock.now += 0.1
        avatar.set_music(True, 0.0)
        avatar._tick()
    assert 5 <= avatar._beats <= 8  # 4 s at one beat every 0.6 s
    before = avatar._beats
    avatar.set_music(True, 1.0)  # the local file's own beat
    assert avatar._beats == before + 1 and avatar._beat()[1] == 1.0
    avatar.set_music(True, 1.0)  # the same pulse still high: not a second beat
    assert avatar._beats == before + 1
    avatar.clock.now += GROOVE_PERIOD_S + 0.05
    avatar._tick()
    assert avatar._beats == before + 1  # a beat was heard a moment ago: she waits for the next real one
    avatar.clock.now += BEAT_QUIET_S
    avatar._tick()
    assert avatar._beats == before + 2


def test_the_dance_changes_side_on_the_beat_and_nothing_of_it_is_left_when_the_music_stops(avatar):
    avatar.music_intensity = 1.0
    avatar.set_music(True, 0.0)
    avatar.clock.now += 1.0
    sides = []
    for _ in range(4):
        avatar.set_music(True, 1.0)
        avatar.clock.now += 0.4
        avatar.set_music(True, 0.0)
        sides.append(avatar._dance(0.0, avatar.motion, 1.0)[2] > 0)  # now = 0: the slow sway is out of it
    assert sides in ([True, False, True, False], [False, True, False, True])
    assert avatar._squash(0.0, 0.0, True, False, False) == pytest.approx(1.0, abs=0.01)  # 0.4 s after the beat
    avatar.set_music(True, 1.0)
    assert avatar._squash(0.0, 0.0, True, False, False) < 0.99  # on the beat she dips
    avatar.set_music(False, 0.0)
    avatar.clock.now += BLEND_S + 0.01
    assert avatar._body_offset(0.0, True, False, False)[2] == 0.0


def test_one_bar_in_four_she_listens_with_her_eyes_closed_and_every_few_bars_she_wiggles(avatar):
    from nori.ui.animation import FLOURISH_BEATS

    avatar.set_music(True, 0.0)
    avatar.clock.now += 1.0
    closed = []
    for beat in range(1, FLOURISH_BEATS + 1):
        avatar.set_music(True, 1.0)
        avatar.set_music(True, 0.0)
        if beat < FLOURISH_BEATS:
            closed.append(avatar._vibing())
        avatar.clock.now += 0.5
    assert closed[7:11] == [True] * 4 and not any(closed[:7]) and not any(closed[11:])
    assert avatar._react[0] == "wiggle"


def test_notes_rise_while_music_plays_and_a_z_while_she_sleeps_and_never_many(avatar):
    from nori.ui.avatar import MAX_PARTICLES

    avatar.set_music(True, 0.0)
    avatar.clock.now += 1.0
    for _ in range(30):
        avatar.set_music(True, 1.0)
        avatar.set_music(True, 0.0)
        avatar.clock.now += 0.05
    assert 1 <= len(avatar._particles) <= MAX_PARTICLES and all(p[0] in "♪♫" for p in avatar._particles)
    avatar.set_music(False, 0.0)
    assert avatar._particles == []
    avatar.set_state(State.SLEEPING)
    for _ in range(12):
        avatar.clock.now += 1.0
        avatar._tick()
    assert avatar._particles and all(p[0] == "z" for p in avatar._particles)
    avatar.set_animation("reduced")
    avatar._particles.clear()
    avatar.set_state(State.WAITING)
    avatar.clock.now += 5
    avatar.set_music(True, 0.0)
    avatar.clock.now += 1.0
    for _ in range(8):
        avatar.set_music(True, 1.0)
        avatar.set_music(True, 0.0)
        avatar.clock.now += 0.3
    assert avatar._particles == []  # the calm mode: no notes


def test_a_hop_stretches_up_and_squashes_on_landing_and_the_calm_mode_keeps_her_shape(avatar):
    avatar.react("click")
    length = CLIPS["click"].length
    avatar.clock.now += length * 0.25
    assert avatar._squash(0.0, 0.0, True, False, False) > 1.02
    avatar.clock.now += length * 0.5
    assert avatar._squash(0.0, 0.0, True, False, False) < 0.98
    assert avatar._squash(0.0, 0.0, True, True, False) == 1.0
    assert avatar._squash(0.0, 0.0, False, False, False) == 1.0
    avatar.clock.now += length
    assert avatar._squash(0.0, 0.0, True, False, False) == pytest.approx(1.0, abs=0.01)


def test_peek_goes_down_and_comes_back_and_look_turns_her_eyes_both_ways(avatar):
    avatar.react("peek")
    length = CLIPS["peek"].length
    avatar.clock.now += length * 0.4
    assert offset(avatar)[1] > 15  # down behind the desk
    avatar.clock.now += length * 0.7
    assert offset(avatar)[1] == pytest.approx(0.0, abs=0.01)
    avatar.react("look")
    avatar.clock.now += CLIPS["look"].length * 0.25
    one = avatar._react_glance()
    avatar.clock.now += CLIPS["look"].length * 0.5
    other = avatar._react_glance()
    assert one > 0.9 and other < -0.9


def test_carried_by_the_mouse_she_swings_and_the_swing_dies_away(avatar):
    avatar._drag_lean = 3.0
    assert offset(avatar)[2] == pytest.approx(3.0)
    for _ in range(40):
        avatar._tick()
    assert avatar._drag_lean == 0.0 and offset(avatar)[2] == 0.0
