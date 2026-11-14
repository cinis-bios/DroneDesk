"""Which animation the character is in, and which one wins when two want her at once.

No Qt and no drawing here: the widget (ui/avatar.py) asks this module what she is doing and paints it. Two layers:

* the pose - what she does for as long as it lasts: idle, listening, thinking, speaking, asleep, listening to music, music
  just paused. Exactly one at a time; a change is blended over a fraction of a second (`weight`), so the sway of the music
  fades out when she starts to listen instead of stopping dead.
* the clip - one short move for an event: called by her name, a command that worked or failed, a new track, a timer, a
  click. One at a time, each with a priority: a stronger clip interrupts a weaker one, a weaker one that arrives while a
  stronger plays is dropped. Nothing is queued, so a burst of events cannot pile up moves that play out later.

What the pictures allow decides what a clip may be (characters.Motion): the whole figure shifts, hops, tilts, and is
squashed or stretched a few percent from the desk up; the eyes change to one of her own sets and can look aside. There is
no separate head and no new expression, and nothing here pretends otherwise.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class Anim(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    HAPPY = "happy"
    ANNOYED = "annoyed"
    CONFUSED = "confused"
    SURPRISED = "surprised"
    MUSIC_LISTENING = "music_listening"
    MUSIC_PAUSED = "music_paused"
    TRACK_CHANGED = "track_changed"
    COMMAND_SUCCESS = "command_success"
    COMMAND_FAILED = "command_failed"
    SLEEP = "sleep"
    WAKE_UP = "wake_up"
    CHARACTER_SWITCHING = "character_switching"
    ALERT = "alert"  # a timer or an alarm rings
    TOUCH = "touch"  # a click, a drag, the charger: a hop that means nothing more
    IDLE_ACT = "idle_act"  # her own little number while nothing happens


POSES = frozenset({Anim.IDLE, Anim.LISTENING, Anim.THINKING, Anim.SPEAKING, Anim.SLEEP, Anim.MUSIC_LISTENING,
                   Anim.MUSIC_PAUSED})

BLEND_S = 0.35  # a change of pose takes this long
MUSIC_PAUSED_S = 5.0  # after the music stops she is "music paused" this long, then simply idle


@dataclass(frozen=True)
class Clip:
    kind: str  # the name the rest of the program uses: avatar.react(kind)
    anim: Anim
    length: float  # seconds
    priority: int
    eyes: str | None = None  # her eye set while it plays (angry | sad | wide), when the model has it


def _clips(*clips: Clip) -> dict[str, Clip]:
    return {clip.kind: clip for clip in clips}


# Priorities, strongest first: something the user must not miss (an alarm), a change of who she is, falling asleep and
# waking, the result of what was asked, her feelings about it, small courtesies, and last her own idle numbers.
CLIPS = _clips(
    Clip("alarm", Anim.ALERT, 2.2, 90, "wide"),
    Clip("swap", Anim.CHARACTER_SWITCHING, 0.4, 85),
    Clip("timer", Anim.ALERT, 1.8, 80),
    Clip("wake", Anim.WAKE_UP, 0.7, 70),
    Clip("settle", Anim.SLEEP, 0.9, 70),
    Clip("glitch", Anim.SURPRISED, 0.45, 60),
    Clip("fail", Anim.COMMAND_FAILED, 1.0, 55, "sad"),
    Clip("success", Anim.COMMAND_SUCCESS, 0.45, 50),
    Clip("annoyed", Anim.ANNOYED, 1.2, 50, "angry"),
    Clip("surprised", Anim.SURPRISED, 0.6, 45, "wide"),
    Clip("called", Anim.SURPRISED, 0.35, 40, "wide"),
    Clip("confused", Anim.CONFUSED, 1.3, 40, "sad"),
    Clip("happy", Anim.HAPPY, 0.8, 40),
    Clip("track", Anim.TRACK_CHANGED, 0.7, 30, "wide"),
    Clip("charge", Anim.TOUCH, 0.7, 30),
    Clip("click", Anim.TOUCH, 0.35, 30),
    Clip("land", Anim.TOUCH, 0.4, 30),
    Clip("wiggle", Anim.HAPPY, 0.9, 10),  # a quick shake of delight: the flourish every few bars of a song
    Clip("peek", Anim.IDLE_ACT, 2.4, 10, "wide"),  # sinks behind the desk and pops back up
    Clip("stretch", Anim.IDLE_ACT, 1.9, 10),  # grows tall for a moment, as after sitting long
    Clip("look", Anim.IDLE_ACT, 2.2, 10),  # looks to one side, then the other
    Clip("game", Anim.IDLE_ACT, 3.0, 10),  # takes out the controller and plays a little (a model with those arms)
    Clip("roll", Anim.IDLE_ACT, 1.4, 10, "angry"),
    Clip("smirk", Anim.IDLE_ACT, 1.4, 10, "angry"),
    Clip("bounce", Anim.IDLE_ACT, 1.2, 10),
    Clip("tie", Anim.IDLE_ACT, 1.2, 10),
    Clip("stare", Anim.IDLE_ACT, 2.0, 10, "wide"),
    Clip("yawn", Anim.IDLE_ACT, 1.8, 10, "sad"),
)
UNKNOWN = Clip("", Anim.TOUCH, 0.5, 20)  # a kind nobody described: a short neutral move, as before


def clip_of(kind: str) -> Clip:
    known = CLIPS.get(kind)
    return known if known is not None else Clip(kind, UNKNOWN.anim, UNKNOWN.length, UNKNOWN.priority)


COMMON_ACTS = ("peek", "stretch", "look")  # idle numbers any drone may do, besides her own (Motion.act)
PARTY = frozenset({"happy", "wiggle", "bounce"})  # the moves of delight: the animal ears and the wagging tail show


@dataclass(frozen=True)
class Dance:
    """How a drone moves to music, in her temperament (characters.Motion.dance names one)."""

    nod: float = 1.0  # the dip and squash on each beat
    hop: float = 0.0  # a small jump on each beat
    lean: float = 1.0  # the tilt from side to side
    every: int = 1  # beats between changes of side (2 = half-time, 4 = holds a side for a bar)


DANCES = {
    "nod": Dance(),  # Uzi: head down on the beat, side to side
    "bounce": Dance(nod=0.7, hop=1.0, lean=0.8),  # N: hops on every beat
    "cool": Dance(nod=0.6, lean=0.9, every=4),  # V: holds a lean for a bar, barely nods
    "tap": Dance(nod=0.8, lean=0.0),  # J: small exact nods, never a sway
    "sway": Dance(nod=0.2, lean=1.5, every=2),  # Cyn: slow and wide, half-time
}
GROOVE_PERIOD_S = 0.6  # 100 beats a minute: the steady beat she keeps when the music has none she can hear
BEAT_QUIET_S = 2.5  # this long without a heard beat and she keeps her own
FLOURISH_BEATS = 16  # a wiggle every so many beats


def dance_of(name: str) -> Dance:
    return DANCES.get(name, DANCES["nod"])


def smooth(x: float) -> float:
    """0..1 -> 0..1 with no speed at either end (smoothstep)."""
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def pose_for(ui_state: str, asleep: bool, music_on: bool, music_stopped_ago: float | None) -> Anim:
    """The one pose for what is going on. What she does for the user comes first: she never sways to the music while she
    listens, thinks or speaks. `ui_state`: idle | listening | processing | speaking | error."""
    if asleep:
        return Anim.SLEEP
    if ui_state == "listening":
        return Anim.LISTENING
    if ui_state == "processing":
        return Anim.THINKING
    if ui_state == "speaking":
        return Anim.SPEAKING
    if ui_state == "idle":
        if music_on:
            return Anim.MUSIC_LISTENING
        if music_stopped_ago is not None and music_stopped_ago < MUSIC_PAUSED_S:
            return Anim.MUSIC_PAUSED
    return Anim.IDLE


class Animator:
    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self.clock = clock
        self.pose = Anim.SLEEP
        self.previous = Anim.SLEEP
        self._pose_since = clock() - BLEND_S  # nothing to blend from at the start
        self._from_weight = 0.0  # how far the previous pose had come in when it was replaced
        self._clip: Clip | None = None
        self._clip_started = 0.0

    # ------------------------------------------------------------------ pose

    def set_pose(self, pose: Anim) -> bool:
        """Change the pose. Returns whether it changed. A pose that is replaced while still blending in leaves with the
        weight it had reached, so a quick listen-and-back never jumps."""
        if pose not in POSES:
            raise ValueError(f"{pose} is not a pose")
        if pose is self.pose:
            return False
        reached = self.weight(self.pose)
        self.previous, self.pose = self.pose, pose
        self._from_weight = reached
        self._pose_since = self.clock()
        return True

    def weight(self, pose: Anim) -> float:
        """0..1: how much of `pose` is in what she does right now (1 = fully in it, 0 = nothing of it left)."""
        t = smooth((self.clock() - self._pose_since) / BLEND_S)
        if pose is self.pose:
            return t
        if pose is self.previous:
            return self._from_weight * (1.0 - t)
        return 0.0

    @property
    def blending(self) -> bool:
        return self.clock() - self._pose_since < BLEND_S

    # ------------------------------------------------------------------ clips

    def clip(self) -> Clip | None:
        """The clip that is playing now, or None."""
        if self._clip is not None and self.clock() - self._clip_started >= self._clip.length:
            self._clip = None
        return self._clip

    def play(self, kind: str) -> Clip | None:
        """Start the clip, unless a stronger one is playing. Returns it, or None when it was dropped. An equal one
        replaces the one playing (a second click starts the hop again), so nothing ever waits in a queue."""
        wanted = clip_of(kind)
        playing = self.clip()
        if playing is not None and wanted.priority < playing.priority:
            return None
        self._clip, self._clip_started = wanted, self.clock()
        return wanted

    def stop_clip(self) -> None:
        self._clip = None

    def clip_age(self) -> float:
        return self.clock() - self._clip_started if self.clip() is not None else 0.0

    # ------------------------------------------------------------------ the whole

    @property
    def active(self) -> Anim:
        """What she is doing, as one word: the clip if one plays, else the pose."""
        playing = self.clip()
        return playing.anim if playing is not None else self.pose
