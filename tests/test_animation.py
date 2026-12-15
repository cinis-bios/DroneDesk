"""The animation state machine (dronedesk/ui/animation.py) and what the avatar does with it.

The machine has no Qt in it, so its rules are tested with a clock that is moved by hand. The avatar tests check the
wiring only: numbers, not looks. How it looks on the desktop is checked on the live window, not here.
"""

import pytest

from dronedesk.assistant import State
from dronedesk.ui import avatar as avatar_module
from dronedesk.ui.animation import BLEND_S, CLIPS, MUSIC_PAUSED_S, POSES, Anim, Animator, clip_of, pose_for, smooth
from dronedesk.ui.avatar import Avatar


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
    from dronedesk.characters import ROSTER
    from dronedesk.ui.animation import COMMON_ACTS, DANCES

    assert all(c.motion.dance in DANCES for c in ROSTER)
    assert len({c.motion.dance for c in ROSTER if c.selectable}) >= 4  # they do not all move alike
    assert all(kind in CLIPS for kind in (*COMMON_ACTS, "wiggle"))


def test_she_keeps_her_own_beat_when_none_is_heard_and_takes_a_heard_one_at_once(avatar):
    from dronedesk.ui.animation import BEAT_QUIET_S, GROOVE_PERIOD_S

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
    from dronedesk.ui.animation import FLOURISH_BEATS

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
    from dronedesk.ui.avatar import MAX_PARTICLES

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


# ------------------------------------------------------------------ 14.11.2026: the parts (head, arms, tail, ears)

@pytest.fixture
def parts_avatar(avatar, tmp_path):
    """The avatar with a small model that has every part: a head of its own, arms, both tails, ears."""
    import json

    from PySide6.QtGui import QColor, QImage

    folder = tmp_path / "mini_parts"
    folder.mkdir()
    for name, size in (("body", (30, 40)), ("head", (40, 40)), ("eye", (10, 5)), ("mouth", (8, 3)), ("desk", (80, 20)),
                       ("arms", (30, 12)), ("tail", (6, 50)), ("ears", (30, 10))):
        image = QImage(*size, QImage.Format_ARGB32)
        image.fill(QColor("#8844cc"))
        image.save(str(folder / f"{name}.png"))

    def piece(file, x, y, w, h):
        return {"file": f"{file}.png", "x": x, "y": y, "w": w, "h": h}

    manifest = {
        "format": 1, "name": "Parts", "width": 100, "height": 100,
        "outfits": {"default": {"body": [piece("body", 35, 40, 30, 40)], "bottom": [piece("head", 30, 5, 40, 40)],
                                "desk": [piece("desk", 10, 60, 80, 20)]}},
        "eyes": {"normal": {"open": [piece("eye", 45, 20, 10, 5)], "closed": [piece("eye", 45, 20, 10, 5)]}},
        "mouths": {"normal": {"closed": [piece("mouth", 46, 32, 8, 3)]}},
        "looks": {"idle": {"eyes": "normal"}},
        "extras": {"head_pivot": [50, 44], "arms": {"game": [piece("arms", 35, 52, 30, 12)], "tablet": [piece("arms", 35, 52, 30, 12)]},
                   "tails": {"pet": {"pieces": [piece("tail", 47, 70, 6, 50)], "pivot": [50, 72]},
                             "cable": {"pieces": [piece("tail", 47, 70, 6, 40)], "pivot": [50, 72]}},
                   "ears": [piece("ears", 35, 0, 30, 10)], "accessories": {"glasses": [piece("eye", 44, 19, 12, 7)]}},
    }
    (folder / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    plain_height = None
    assert avatar.load_avatar(folder) == "Parts"
    return avatar


def test_a_model_with_a_tail_gets_room_under_the_desk_and_the_desk_stays_where_it_was(parts_avatar):
    from dronedesk.ui.avatar import BELOW_DESK, TAIL_SWING

    a = parts_avatar
    assert a.rig.below == 20  # the longer tail ends 20 canvas pixels under the picture
    assert a._below == pytest.approx((20 + TAIL_SWING) * a._factor, abs=1.0)
    assert a._floor() == a.height() - BELOW_DESK - a._below  # what she leans about is still the desk, not the window's edge
    assert a._line_y == 3.0 + a._below


def test_the_tablet_is_out_while_she_thinks_and_the_controller_while_she_plays(parts_avatar):
    a = parts_avatar
    assert a._arms_now(True, False) is None
    a.set_state(State.THINKING)
    assert a._arms_now(True, False) == "tablet"
    assert a._arms_now(False, False) is None  # animation off: as the picture is
    a.set_state(State.WAITING)
    a.clock.now += 5
    a.react("game")
    assert a._arms_now(True, False) == "game"
    a._arms = ("game", a.clock.now)
    assert a._arms_move(0.0, "game")[1] > 15  # just taken out: still coming up from behind the desk
    a.clock.now += 1.0
    assert a._arms_move(0.0, "game")[1] < 3
    a.clock.now += CLIPS["game"].length
    assert a._arms_now(True, False) is None
    assert a._arms_now(True, True) is None  # asleep: the outfit's own "AFK" arms, not these


def test_her_cable_hangs_by_default_and_the_animal_tail_and_ears_come_out_for_music_and_delight(parts_avatar):
    a = parts_avatar
    assert a._tail_now(0.0, True, False)[0] == "cable" and not a._ears_now(True, False)
    a.react("happy")
    name, _angle = a._tail_now(0.0, True, False)
    assert name == "pet" and a._ears_now(True, False)
    a.clock.now += 0.05
    assert a._tail_now(0.0, True, False)[1] != 0.0  # it wags
    a.clock.now += 5
    assert a._tail_now(0.0, True, False)[0] == "cable" and not a._ears_now(True, False)
    a.set_music(True, 0.0)
    a.clock.now += BLEND_S + 0.01
    assert a._tail_now(0.0, True, False)[0] == "pet" and not a._ears_now(True, False)  # the tail for a song, the ears only for delight
    assert a._tail_now(0.0, True, True)[0] == "cable"  # the calm mode keeps her as she is
    roles = [p.role for p in a.rig.compose("idle", tail="pet", ears=True, arms="game")]
    assert roles[0] == "tail" and "ears" in roles and roles[-2:] == ["arms", "desk"]


def test_the_head_nods_to_the_beat_tilts_to_listen_and_a_plain_model_has_no_head_of_its_own(avatar, parts_avatar):
    a = parts_avatar
    a.music_intensity = 1.0
    a.set_music(True, 0.0)
    a.clock.now += 1.0
    a.set_music(True, 1.0)
    on_beat = a._head_move(0.0, 0.0, True, False, False)
    a.set_music(True, 0.0)
    a.clock.now += 0.4
    after = a._head_move(0.0, 0.0, True, False, False)
    assert on_beat[1] > after[1] + 2.0  # the nod: down on the beat, back up after it
    a.set_music(False, 0.0)
    a.clock.now += 10
    a._tick()
    a.set_state(State.LISTENING)
    a.clock.now += 2
    assert a._head_move(0.0, 0.0, True, False, False)[0] > 1.5  # an ear to the speaker
    assert a._head_move(0.0, 0.0, False, False, False) == (0.0, 0.0)
    assert abs(a._fit_head(40.0, 0.0, 0.0, 0.0, 1.0)) < 20.0  # whatever is asked, held to the room at her sides
    a.rig.head_pivot = None
    assert a._head_move(0.0, 0.0, True, False, False) == (0.0, 0.0)


def test_only_the_watchful_one_follows_the_mouse_during_a_song(parts_avatar):
    from dronedesk.characters import ROSTER

    a = parts_avatar
    assert a._watches_cursor("idle") and a._watches_cursor("listening") and not a._watches_cursor("speaking")
    a.set_music(True, 0.0)
    assert not a._watches_cursor("idle")  # in the song: her eyes are her own
    watchful = [c.id for c in ROSTER if c.motion.watchful]
    assert watchful == ["cyn"]
    a.set_motion(next(c for c in ROSTER if c.id == "cyn").motion)
    assert a._watches_cursor("idle")  # Cyn watches everything, song or not
    a.set_music(False, 0.0)
    a.clock.now += 10
    a._tick()
    a.set_motion(next(c for c in ROSTER if c.id == "uzi").motion)
    assert a._watches_cursor("idle")


def test_with_the_tablet_out_her_eyes_are_on_it_not_wandering(parts_avatar):
    from dronedesk.ui.avatar import ARMS_RISE_S, EYES_DOWN

    a = parts_avatar
    assert a._eyes_on_work(0.0, None) == (0.0, 0.0)
    a._arms = ("tablet", a.clock.now)
    assert a._eyes_on_work(0.0, "tablet")[1] == 0.0  # the tablet is only coming up: the eyes go down with it
    a.clock.now += ARMS_RISE_S
    reading = [a._eyes_on_work(t / 10, "tablet") for t in range(30)]
    assert all(dy == EYES_DOWN for _dx, dy in reading)  # down, and they stay down
    assert max(abs(dx) for dx, _dy in reading) <= 2.0  # the steps of reading a line, not a look across the room


def test_she_wears_only_what_her_model_has_and_the_desk_is_where_she_stands(parts_avatar):
    a = parts_avatar
    a.set_worn(["glasses", "a hat", "glasses"])
    assert a.worn == ("glasses",)
    a.set_worn(None)
    assert a.worn == ()
    assert a.below == a._below > 0
