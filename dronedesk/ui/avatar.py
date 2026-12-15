"""DroneDesk's body: a full 2D portrait of the character, not a face in a circle.

Three sources, one widget, tried in this order:
  * a layered character (avatar/<name>/avatar.json, made by scripts/import_avatar.py from a
    PNGTuber model): eyes and mouth are separate pictures, so she blinks, looks around, and her
    mouth follows her voice. Which pictures show for which state is decided in dronedesk/avatar/rig.py.
  * a user-supplied image  - %APPDATA%\\NORI2\\portrait.png (transparent PNG, any
    size; the whole picture is shown, aspect preserved, never masked to a
    circle). Optional per-state variants portrait_idle/listening/processing/
    speaking/error.png are used when present.
  * a built-in placeholder - an original, procedurally drawn bust (dark horned
    helmet, violet light), so nothing is licensed and the UI works before any
    artwork exists.

State is shown by the portrait's own light (eyes, halo, aura) plus a thin
level line under it, so the interface stays a character, not a panel.

One QTimer drives motion and its rate follows the state: 30 fps while
something is happening, 10 fps idle (15 with "enhanced" for the slow sway), 4 fps asleep, no timer at all with
animation switched off. How a character moves (blink rhythm, breathing, glances, the hop when a command runs,
idle changes of expression) comes from her Motion profile in dronedesk/characters.py.
"""

from __future__ import annotations

import logging
import math
import random
import datetime as dt
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QCursor, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

from ..assistant import State
from ..avatar.rig import HEAD_ROLES, Rig
from ..i18n import T
from ..characters import Motion
from .animation import (BEAT_QUIET_S, COMMON_ACTS, FLOURISH_BEATS, GROOVE_PERIOD_S, PARTY, Anim, Animator, clip_of, dance_of, pose_for,
                        smooth)
from .uistate import UiState, asleep, to_ui

log = logging.getLogger("dronedesk.avatar")


def _now() -> float:
    """The animation clock (a function so that a test can run a whole minute of animation in a moment)."""
    return time.perf_counter()

def _hour() -> int:
    """The hour of the day (a function so that a test can make it night)."""
    return dt.datetime.now().hour


def _cursor() -> QPoint:
    """Where the mouse is on the screen (a function so that a test can put it somewhere)."""
    return QCursor.pos()


NIGHT = (23, 5)  # from, to (hours): she blinks slowly and breathes slowly
ASPECT = 1.3  # window height / width
MOOD_EYES_S = 4.0  # how long her mood shows in her eyes after a reply
# Room kept around a character that has a desk (in pixels of her picture / of the window): what she does must not be
# cut off by the edge of the window.
MOVE_UP = 24  # canvas pixels above her: the hop, the lean, the bounce with the voice
MOVE_SIDE = 16  # canvas pixels at each side: the sway of the head, the shake of an error
MAX_PARTICLES = 5  # notes over her while music plays, "z" while she sleeps
NOTE_LIFE_S, Z_LIFE_S, Z_EVERY_S = 1.7, 3.2, 2.6
TAIL_SWING = 8  # canvas pixels kept under the longest tail, for its swing
ARMS_RISE_S = 0.25  # the arms come up from behind the desk in this time
EYES_DOWN = 5.0  # canvas pixels the eyes drop to look at the tablet or the controller in her hands
ARMS_RISE = 22.0  # ...from this many canvas pixels lower (still behind the desk's top, never under it)
BELOW_DESK = 6  # window pixels under the desk, for the level line

COLORS = {
    UiState.IDLE: QColor("#a98af0"),
    UiState.LISTENING: QColor("#f2eaff"),
    UiState.PROCESSING: QColor("#8f6bff"),
    UiState.SPEAKING: QColor("#d58cff"),
    UiState.ERROR: QColor("#ff4d6d"),
}
STATE_FILES = {s: f"portrait_{s.name.lower()}.png" for s in UiState}


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
    )


def _mirror(path: QPainterPath) -> QPainterPath:
    return QTransform(-1, 0, 0, 1, 100, 0).map(path)  # flip left-right inside the 100-wide box


def _build_shapes() -> dict[str, QPainterPath]:
    """Portrait geometry in a 100 x 130 box; built once."""
    head = QPainterPath(QPointF(50, 22))
    head.cubicTo(72, 22, 80, 40, 78, 60)
    head.cubicTo(77, 78, 65, 92, 50, 94)
    head.cubicTo(35, 92, 23, 78, 22, 60)
    head.cubicTo(20, 40, 28, 22, 50, 22)

    shoulders = QPainterPath(QPointF(3, 130))
    shoulders.cubicTo(5, 114, 24, 106, 40, 102)
    shoulders.lineTo(60, 102)
    shoulders.cubicTo(76, 106, 95, 114, 97, 130)
    shoulders.closeSubpath()

    neck = QPainterPath()
    neck.addRoundedRect(QRectF(42, 88, 16, 18), 3, 3)

    horn_left = QPainterPath(QPointF(33, 31))
    horn_left.cubicTo(27, 19, 17, 11, 7, 5)
    horn_left.cubicTo(17, 17, 22, 27, 27, 41)
    horn_left.closeSubpath()
    horn_right = _mirror(horn_left)

    eye_left = QPainterPath(QPointF(29, 55))
    eye_left.lineTo(47, 61)
    eye_left.lineTo(45, 68)
    eye_left.lineTo(31, 64)
    eye_left.closeSubpath()
    eye_right = _mirror(eye_left)

    crest = QPainterPath(QPointF(50, 30))
    crest.lineTo(54, 37)
    crest.lineTo(50, 44)
    crest.lineTo(46, 37)
    crest.closeSubpath()

    return {"head": head, "shoulders": shoulders, "neck": neck, "horn_l": horn_left, "horn_r": horn_right,
            "eye_l": eye_left, "eye_r": eye_right, "crest": crest}


SHAPES = _build_shapes()


class Avatar(QWidget):
    clicked = Signal()
    moved = Signal(QPoint)
    menu_requested = Signal(QPoint)
    annoyed = Signal()  # ten clicks in a row: an easter egg (the application lets the drone answer)

    def __init__(self, size: int = 150, animation: str = "full", portrait_dir: Path | None = None,
                 avatar_name: str = "uzi", size_for=lambda folder: 100) -> None:
        """`size_for(folder)` -> how large that drone is drawn, in percent of `size`."""
        super().__init__(None)
        self.size_for, self.scale = size_for, 1.0
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._base_width = size
        self.rig: Rig | None = None
        self._pix: dict[str, QPixmap] = {}
        self._pix_key: tuple[int, float] = (0, 0.0)
        self._factor = 1.0  # window pixels per picture pixel of the rig
        self._origin = QPointF(0.0, 0.0)  # where the rig's canvas starts inside the window (room for her motion)
        self._max_rise = math.inf  # canvas pixels she may move up before the gap above the desk would show
        self._line_y = 3.0  # the level line's distance from the bottom edge of the window
        self.motion = Motion()
        self._next_blink = _now() + 2.5
        self._blink_until = 0.0
        self._second_blink = 0.0
        self._next_glance = self._next_quirk = _now() + 8.0
        self._glance_until = self._quirk_until = 0.0
        self._glance_dir = 1.0
        self._quirk_eyes = ""
        self._mood_eyes: tuple[str, float] = ("", 0.0)  # (eye set, until): her mood after a reply (reactions.py)
        self._state_entered = _now()  # any change of assistant state (EXECUTING is not a UI state)
        self.setFixedSize(size, int(size * ASPECT))
        self.setToolTip(T("DroneDesk: клик переключает «слушаю команду» и «жду имя», правая кнопка: меню",
                          "DroneDesk: a click switches between “listening for a command” and “waiting for my name”; right-click: menu"))
        self.state = State.SLEEPING
        self.ui_state = UiState.IDLE
        self.color = QColor(COLORS[UiState.IDLE])
        self.mic_level = 0.0
        self.voice_level = 0.0
        self._level_smooth = 0.0
        self._pulse_until = 0.0
        self._pulse_ok = True
        self._t0 = _now()
        self._entered = self._t0
        self._press: QPoint | None = None
        self._dragged = False
        self.animation = animation
        self.saving_power = False
        self._react: tuple[str, float, float] = ("", 0.0, 0.0)  # (kind, started, length): a short move for an event
        # Which pose she is in and which short move may play (ui/animation.py): priorities and blending live there.
        self.anim = Animator(lambda: _now())
        self._music_off_at: float | None = None  # when the music stopped: "music paused" for a few seconds after
        self._track = ""  # the title that plays, to notice a new one
        self._boosted = False  # the timer runs faster than the state asks, for a short move
        self.personality = 1.0  # 0..1 (ui.personality): how often she does her own idle numbers and quirks; 0 = never
        self._clicks: list[float] = []
        self._last_idle_act = ""
        self._next_act = _now() + 30.0
        self.music_on = False  # the media player plays (dronedesk/ui/player.py): she listens along
        self.music_intensity = 0.5
        self._music_pulse = 0.0
        self._beats = 0  # beats counted since the music began: which side she leans to, when a flourish is due
        self._beat_at = -1e9  # when the last beat was (heard, or her own steady one)
        self._heard_beat_at = -1e9  # when the player last reported a real beat
        self._music_since = 0.0
        self._particles: list[tuple[str, float, float, float, float]] = []  # (glyph, born, x 0..1, drift, life)
        self._next_z = 0.0
        self._drag_lean = 0.0  # degrees: she swings against the direction she is dragged in
        self._below = 0  # window pixels under the desk, for a tail
        self._arms: tuple[str | None, float] = (None, 0.0)  # (which arms are out, since when)
        self.worn: tuple[str, ...] = ()  # the accessories the user put on her (the model's own: V's glasses)
        self.accent: QColor | None = None  # the drone's colour, for the notes (None: the state's colour)
        self.timer_text = ""  # the nearest timer's countdown ("4:12"), shown on a small chip in the corner
        self._portraits: dict[UiState | None, QPixmap] = {}
        self.load_portraits(portrait_dir)
        if portrait_dir is not None:
            self.load_avatar(portrait_dir / "avatar" / avatar_name)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._apply_rate()

    # ------------------------------------------------------------ portraits

    def load_portraits(self, folder: Path | None) -> list[str]:
        """Pick up portrait.png and the optional per-state files. Returns what was found."""
        self._portraits = {}
        found: list[str] = []
        if folder is None:
            return found
        main = QPixmap(str(folder / "portrait.png"))
        if not main.isNull():
            self._portraits[None] = main
            found.append("portrait.png")
        for state, filename in STATE_FILES.items():
            pixmap = QPixmap(str(folder / filename))
            if not pixmap.isNull():
                self._portraits[state] = pixmap
                found.append(filename)
        self.update()
        return found

    @property
    def uses_custom_portrait(self) -> bool:
        return bool(self._portraits)

    def load_avatar(self, folder: Path) -> str:
        """Load a layered character from `folder`. Returns its name, or "" if there is none usable."""
        self.rig = Rig.load(folder)
        self.scale = self.size_for(folder.name) / 100
        self._pix.clear()
        self._origin, self._max_rise = QPointF(0.0, 0.0), math.inf
        self._below, self._line_y, self._arms = 0, 3.0, (None, 0.0)
        rig = self.rig
        if rig is None:
            width = round(self._base_width * self.scale)
            height = round(width * ASPECT)
        elif rig.desk is not None:
            # A character with a desk: every drone is drawn at the same scale (the window follows her canvas, which is
            # cut to her own size), with room around her for what she does: the hop, the lean, the sway.
            self._factor = max(self._base_width, 230) / 496 * self.scale
            side, top = math.ceil(MOVE_SIDE * self._factor), math.ceil(MOVE_UP * self._factor)
            self._origin = QPointF(side, top)
            width = round(rig.width * self._factor) + 2 * side
            if rig.below:  # a tail hangs under the desk: the window is that much taller, the desk stays where it was
                self._below = math.ceil((rig.below + TAIL_SWING) * self._factor)
                self._line_y = 3.0 + self._below
            height = round(rig.height * self._factor) + top + BELOW_DESK + self._below
            self._max_rise = self._measure_rise(rig)
        else:
            if rig.folder.name.startswith("mini_"):  # an older import of a mini character: no separate desk
                width = round(max(self._base_width, 230) * self.scale * rig.width / 496)
            else:  # a head-and-shoulders model (the big Uzi) fills its canvas
                width = round(max(self._base_width, 170) * self.scale)
            self._factor = width / rig.width
            height = round(width * rig.aspect)
        self.setFixedSize(width, height)
        self.update()
        if self.rig:
            log.info("avatar loaded: %s (%d pictures)", self.rig.name, len(self.rig.files()))
        return self.rig.name if self.rig else ""

    @staticmethod
    def _measure_rise(rig: Rig) -> float:
        """How far (canvas pixels) the figure may move up before a gap shows between her and the desk: the part of her
        torso that is hidden behind the desk. Measured on the picture, not typed in per model."""
        desk = rig.desk
        image = QImage(rig.width, rig.height, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        for item in rig.compose("idle"):
            if item.role not in ("desk", "eyes", "mouth"):
                painter.drawImage(item.piece.x, item.piece.y, QImage(str(rig.folder / item.piece.file)))
        painter.end()
        x0, x1 = desk.x + desk.w * 0.35, desk.x + desk.w * 0.65  # the torso is in the middle of the desk
        for y in range(rig.height - 1, desk.y, -1):
            if any(image.pixelColor(x, y).alpha() > 20 for x in range(int(x0), int(x1), 3)):
                return max(0.0, y - desk.y - 4.0)  # the lowest part of her inside the desk's height, minus a margin
        return 0.0

    # ------------------------------------------------------------- inputs

    def react(self, kind: str) -> None:
        """A short movement for an event: timer (hops), alarm (shakes), charge / click / land (one hop), annoyed (shakes).
        "eyes:<set>" is no movement: her mood shows in her eyes (angry | sad | wide) for a few seconds. The eye sets are
        the PNGtuber's own; a model without that set keeps its usual eyes (rig.compose falls back)."""
        if kind.startswith("eyes:"):
            self._mood_eyes = (kind[5:], _now() + MOOD_EYES_S)
            self.update()
            return
        clip = self.anim.play(kind)
        if clip is None:
            return  # something more important is playing (an alarm is not cut short by a click): this one is dropped
        self._react = (kind, _now(), clip.length)
        self._apply_rate()  # a short move is drawn smoothly even when the state itself ticks slowly
        self.update()

    def _react_move(self, m: Motion, damp: float) -> tuple[float, float]:
        """(dx, dy) in canvas pixels that the current reaction adds to the figure."""
        kind, started, length = self._react
        age = _now() - started
        if not kind or age >= length:
            return 0.0, 0.0
        dx = dy = 0.0
        if kind == "timer":  # lively hops while it rings
            dy -= abs(math.sin(age * 9)) * 14.0 * m.hop
        elif kind in ("alarm", "annoyed"):
            dx += math.sin(age * (50 if kind == "alarm" else 40)) * 6.0
        elif kind == "glitch":  # a jerk of the picture, different every 25 ms
            dx += ((int(age * 40) * 7919) % 13 - 6) * 1.2
        elif kind == "roll":  # a slow sway, with an irritated look
            dx += math.sin(age / length * 2 * math.pi) * 5.0
        elif kind == "smirk":
            dx += math.sin(age / length * math.pi) * 4.0
        elif kind == "bounce":  # two happy hops
            dy -= abs(math.sin(age / length * 2 * math.pi)) * 10.0 * m.hop
        elif kind == "tie":  # a small, tidy dip
            dy += math.sin(age / length * math.pi) * 5.0
        elif kind in ("yawn", "settle"):  # sinks a little and comes back
            dy += math.sin(age / length * math.pi) * 5.0
        elif kind in ("charge", "click", "land", "wake"):  # one hop
            dy -= math.sin(math.pi * min(1.0, age / length)) * (12.0 if kind == "wake" else 9.0) * m.hop
        elif kind in ("success", "track"):  # a nod: done / a new song
            dy += math.sin(math.pi * age / length) * 6.0
        elif kind == "fail":  # sinks a little after the shake of the error
            dy += math.sin(math.pi * age / length) * 5.0
        elif kind in ("called", "surprised"):  # a start: quick up, slower down
            dy -= math.sin(math.pi * (age / length) ** 0.6) * (8.0 if kind == "called" else 12.0) * m.hop
        elif kind == "happy":  # two small hops
            dy -= abs(math.sin(age / length * 2 * math.pi)) * 9.0 * m.hop
        elif kind == "confused":  # leans to one side and comes back (the tilt is in _react_tilt)
            dx += math.sin(math.pi * age / length) * 6.0
        elif kind == "peek":  # down behind the desk, a pause, up with a small overshoot
            u = age / length
            deep = min(40.0, 0.16 * (self.rig.height if self.rig is not None else 200.0))
            if u < 0.3:
                dy += deep * smooth(u / 0.3)
            elif u < 0.55:
                dy += deep
            elif u < 0.75:
                dy += deep * (1.0 - smooth((u - 0.55) / 0.2)) - math.sin(math.pi * (u - 0.55) / 0.2) * 7.0 * m.hop
            else:
                dy -= math.sin(math.pi * (u - 0.75) / 0.25) * 3.0 * m.hop
        elif kind == "stretch":  # rises as she grows tall (the growing itself is in _react_squash)
            dy -= math.sin(math.pi * age / length) * 4.0
        elif kind == "wiggle":
            dx += math.sin(age / length * 4 * math.pi) * 3.0 * (1.0 - age / length)
        return dx * damp, dy * damp

    def _react_squash(self, damp: float) -> float:
        """How tall the current reaction makes her, 1 = as drawn (above: stretched up from the desk, below: squashed).
        A hop stretches on the way up and squashes as it lands; a nod and a slump press her down a little."""
        kind, started, length = self._react
        age = _now() - started
        if not kind or age >= length or damp < 1.0:
            return 1.0
        u = age / length
        if kind in ("charge", "click", "wake", "called", "surprised"):
            return 1.0 + 0.04 * math.sin(2 * math.pi * u)
        if kind in ("happy", "bounce"):  # two hops
            return 1.0 + 0.035 * math.sin(4 * math.pi * u)
        if kind == "timer":
            return 1.0 + 0.03 * math.sin(age * 18)
        if kind == "land":  # put down after a drag: lands heavy, springs back
            return 1.0 - 0.07 * math.sin(math.pi * u) * (1.0 - u) * 2.0
        if kind in ("success", "track", "tie"):
            return 1.0 - 0.03 * math.sin(math.pi * u)
        if kind in ("fail", "settle"):
            return 1.0 - 0.04 * math.sin(math.pi * u)
        if kind == "yawn":
            return 1.0 + 0.035 * math.sin(math.pi * u)
        if kind == "stretch":
            return 1.0 + 0.06 * math.sin(math.pi * u) ** 2
        if kind == "wiggle":
            return 1.0 + 0.02 * math.sin(8 * math.pi * u)
        if kind == "peek" and 0.55 <= u < 0.75:
            return 1.0 + 0.04 * math.sin(math.pi * (u - 0.55) / 0.2)
        return 1.0

    def _react_glance(self) -> float:
        """-1..1: where the current reaction turns her eyes ("look": one side, then the other)."""
        kind, started, length = self._react
        age = _now() - started
        if kind != "look" or age >= length:
            return 0.0
        u = age / length
        return math.sin(math.pi * min(1.0, u / 0.5)) if u < 0.5 else -math.sin(math.pi * (u - 0.5) / 0.5)

    def _react_tilt(self, damp: float) -> float:
        """Degrees the current reaction leans the whole figure: the only "head" movement one picture allows."""
        kind, started, length = self._react
        age = _now() - started
        if not kind or age >= length:
            return 0.0
        if kind == "confused":
            return math.sin(math.pi * age / length) * 2.0 * damp
        if kind == "track":
            return math.sin(2 * math.pi * age / length) * 1.0 * damp
        if kind == "wiggle":
            return math.sin(4 * math.pi * age / length) * 2.6 * (1.0 - age / length) * damp
        if kind == "look":
            return self._react_glance() * 0.8 * damp
        if kind == "stretch":
            return math.sin(2 * math.pi * age / length) * 0.7 * damp
        return 0.0

    def _sync_pose(self) -> None:
        """Tell the animator what she is doing now (the assistant's state and the music decide; see animation.pose_for)."""
        ago = None if self._music_off_at is None else _now() - self._music_off_at
        self.anim.set_pose(pose_for(self.ui_state.name.lower(), asleep(self.state), self.music_on, ago))

    def _opacity(self) -> float:
        """A character that is swapped in fades up; a glitch flickers."""
        kind, started, length = self._react
        age = _now() - started
        if kind == "swap" and age < length:
            return 0.2 + 0.8 * age / length
        if kind == "glitch" and age < length:
            return 0.45 if int(age * 20) % 2 == 0 else 1.0
        return 1.0

    @staticmethod
    def night() -> bool:
        hour = _hour()
        return hour >= NIGHT[0] or hour < NIGHT[1]

    def _cursor_follow(self) -> float:
        """-1..1: where the mouse is, to the left or right of her (the eyes follow it a little)."""
        if self.animation not in ("full", "enhanced") or not self.isVisible():
            return 0.0
        x = self.mapFromGlobal(_cursor()).x()
        return max(-1.0, min(1.0, (x - self.width() / 2) / max(1.0, self.width() * 1.5)))

    def set_motion(self, motion: Motion) -> None:
        """Another character: her rhythm from now on; nothing of the previous one's timing carries over."""
        self.motion = motion
        t = _now()
        self._next_blink, self._blink_until, self._second_blink = t + random.uniform(*motion.blink), 0.0, 0.0
        self._next_glance = self._next_quirk = t + random.uniform(*motion.quirk_every)
        self._glance_until = self._quirk_until = 0.0
        self._next_act = t + random.uniform(*motion.act_every)
        self.update()

    def set_state(self, state: State) -> None:
        new = to_ui(state)
        if new is not self.ui_state:
            self._entered = _now()
        if state is not self.state:
            if self.animation != "off" and asleep(self.state) != asleep(state):
                self.react("settle" if asleep(state) else "wake")  # falling asleep and waking up are moves, not cuts
            elif self.animation != "off" and self.state is State.WAITING and state is State.LISTENING:
                self.react("called")  # she was called by her name (or clicked): a start before she leans in
            self._state_entered = _now()
            self._quirk_until = self._glance_until = 0.0  # a quirk never outlives idle
        self.state, self.ui_state = state, new
        self._sync_pose()
        self._apply_rate()
        self.update()

    def set_power_saver(self, on: bool) -> None:
        """Low battery: the idle picture is redrawn 4 times a second instead of 10 or 15 (what she does when she is busy
        keeps its rate)."""
        self.saving_power = on
        self._apply_rate()
        self.update()  # the battery on the chip

    def set_timer(self, text: str) -> None:
        """The countdown of the nearest timer ("" = none): drawn on the chip, repainted only when it changes."""
        if text != self.timer_text:
            self.timer_text = text
            self.update()

    def set_animation(self, mode: str) -> None:
        self.animation = mode
        self._apply_rate()
        self.update()

    def flash(self, ok: bool) -> None:
        """A short pulse of the aura when a command finishes (ERROR itself is a state, not a flash)."""
        self._pulse_until, self._pulse_ok = _now() + 0.7, ok
        if self.animation != "off" and not asleep(self.state):
            self.react("success" if ok else "fail")  # a nod, or sinking a little: the result shows in her, not only the line
        self.update()

    def _apply_rate(self) -> None:
        if self.animation == "off" or (self.animation == "reduced" and self.ui_state is UiState.IDLE):
            self._timer.stop()
            return
        self._boosted = False
        if asleep(self.state):
            fps = 4
        elif self._press is not None and not self.saving_power:  # held by the mouse: she swings as she is carried
            fps = 15 if self.animation == "reduced" else 30
        elif self.anim.clip() is not None and not self.saving_power:  # a short move: smooth for its second or so, then back (see _tick); not on a low battery
            fps = 15 if self.animation == "reduced" else 30
            self._boosted = True
        elif self.ui_state is UiState.IDLE:
            fps = 4 if self.saving_power else {"enhanced": 15, "full": 8}.get(self.animation, 5)
            if getattr(self, "music_on", False) and not self.saving_power and self.animation != "reduced":
                fps = 24  # a nod on the beat needs more than 10 frames a second
        else:
            fps = 15 if self.animation == "reduced" else 30
        self._frame_ms = int(1000 / fps)
        self._timer.setInterval(self._frame_ms)
        if self.isVisible():
            self._schedule_frame()

    def _schedule_frame(self):
        # Between gestures a settled desktop companion only needs the next blink,
        # glance or expression. Use the same timer for that wake-up.
        now = _now()
        resting = (self.animation == "full" and self.ui_state is UiState.IDLE
                   and not asleep(self.state) and not self.music_on and self._press is None
                   and not self.anim.blending and self.anim.clip() is None
                   and not self._particles and not self._drag_lean
                   and now >= max(self._glance_until, self._blink_until, self._mood_eyes[1]))
        if resting:
            deadlines = [self._next_blink, self._next_glance, self._next_act, self._second_blink]
            wake = min((t for t in deadlines if t > now), default=now + 3)
            self._timer.setSingleShot(True)
            self._timer.start(max(100, min(3000, round((wake - now) * 1000))))
        else:
            self._timer.setSingleShot(False)
            self._timer.start(self._frame_ms)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_rate()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._sync_pose()  # "music paused" becomes plain idle by the clock alone
        if self._boosted and self.anim.clip() is None:
            self._apply_rate()  # the short move is over: back to the state's own rate
        self._idle_act()
        # the swing of being carried dies away: quickly once she is put down, slowly while she is held still
        self._drag_lean *= (0.7 if self._press is None else 0.9) if abs(self._drag_lean) > 0.05 else 0.0
        self._music_step()
        self._particles_step()
        self.color = _mix(self.color, COLORS[self.ui_state], 0.22)
        level = self.voice_level if self.ui_state is UiState.SPEAKING else self.mic_level
        if self.ui_state not in (UiState.SPEAKING, UiState.LISTENING):
            level = 0.0
        self._level_smooth += (level - self._level_smooth) * 0.35
        self.update()
        if self.isVisible() and self.animation == "full" and self.ui_state is UiState.IDLE:
            # The eyes choose their next deadline during painting.
            if self._timer.isSingleShot():
                self._timer.setSingleShot(False)
                self._timer.start(self._frame_ms)
            else:
                self._schedule_frame()

    # -------------------------------------------------------------- mouse

    def _idle_act(self) -> None:
        """Now and then, while she idles, her own little number (Uzi rolls her eyes, V smirks, N bounces, J straightens
        up, Cyn stares); at night, a yawn some of the time. Not in the calm modes."""
        t = _now()
        if self.animation not in ("full", "enhanced") or self.ui_state is not UiState.IDLE or asleep(self.state):
            return
        if self.saving_power or t < self._next_act or self.personality <= 0.0:
            return
        self._next_act = t + random.uniform(*self.motion.act_every) / max(0.3, self.personality)
        act = "yawn" if self.night() and random.random() < 0.5 else self.motion.act
        if act != "yawn" and random.random() < 0.35:
            act = random.choice((*COMMON_ACTS, "game") if self.rig is not None and "game" in self.rig.arms else COMMON_ACTS)
        if act and self._react[1] + self._react[2] < t:  # not on top of another reaction
            if act == self._last_idle_act:
                act = random.choice([candidate for candidate in COMMON_ACTS if candidate != act])
            self._last_idle_act = act
            self.react(act)

    def _count_click(self) -> None:
        """A hop for a click; many in a row make her lose patience, and ten are an easter egg."""
        t = _now()
        self._clicks = [c for c in self._clicks if t - c < 4.0] + [t]
        if len(self._clicks) >= 10:
            self._clicks.clear()
            self.react("annoyed")
            self.annoyed.emit()
        elif len(self._clicks) >= 4:
            self.react("annoyed")
        else:
            self.react("click")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragged = False
            self._apply_rate()
        elif event.button() == Qt.RightButton:
            self.menu_requested.emit(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is not None and event.buttons() & Qt.LeftButton:
            target = event.globalPosition().toPoint() - self._press
            if (target - self.pos()).manhattanLength() > 3:
                self._dragged = True
            if self.animation in ("full", "enhanced"):  # carried to the right, she swings to the left, and back
                wanted = max(-4.0, min(4.0, -(target.x() - self.pos().x()) * 0.3))
                self._drag_lean += (wanted - self._drag_lean) * 0.4
            self.move(target)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._press is not None:
            if self._dragged:
                self.moved.emit(self.pos())
                self.react("land")
            else:
                self.clicked.emit()
                self._count_click()
        self._press = None
        self._apply_rate()

    # ------------------------------------------------------------- render

    def paintEvent(self, _event) -> None:  # noqa: N802
        now = _now() - self._t0
        moving = self.animation in ("full", "enhanced")
        reduced = self.animation == "reduced"
        sleeping = asleep(self.state)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(self._opacity())
        scale = self.width() / 100.0
        p.scale(scale, scale)
        level = min(1.0, self._level_smooth) if moving else 0.0
        breathe = (math.sin(now * 1.5) + 1) / 2 if moving and not reduced and not sleeping else 0.5
        bob = (breathe - 0.5) * 1.6 if moving and not reduced and not sleeping else 0.0
        color = self.color

        if self.rig is not None:
            # A character is drawn as it is: no glow behind it (a radial gradient wider than the window showed up as
            # a pale rectangle on the desktop). The state is read from her eyes, mouth and posture, from the level
            # line under the desk, and from a short line there when a command finishes.
            p.resetTransform()  # the rig is drawn in widget pixels, not in the 100-unit box of the drawn placeholder
            self._draw_rig(p, now, level, moving, reduced, sleeping)
            p.resetTransform()
            self._draw_chip(p)
            p.scale(self.width() / 100.0, self.height() / 130.0)  # the lines are laid out in 100 x 130 units
            line_y = 130.0 * (self.height() - self._line_y) / self.height()  # a few pixels under the desk
            self._draw_level_line(p, color, level, sleeping, line_y)
            self._draw_result_line(p, line_y)
            p.end()
            return
        self._draw_aura(p, color, level, breathe, sleeping)
        p.save()
        p.translate(0, bob)
        custom = self._portraits.get(self.ui_state) or self._portraits.get(None)
        if custom is not None:
            self._draw_image(p, custom)
        else:
            self._draw_bust(p, color, now, level, moving, sleeping)
        p.restore()
        self._draw_halo(p, color, now, moving, reduced, sleeping)
        self._draw_level_line(p, color, level, sleeping)
        p.resetTransform()
        self._draw_chip(p)
        p.end()

    def _draw_chip(self, p: QPainter) -> None:
        """A small pill in the top left corner, in window pixels: a battery when she is saving power (she then listens
        only after a click), and the countdown of the nearest timer. Nothing when neither applies."""
        if not (self.timer_text or self.saving_power):
            return
        font = QFont(p.font())
        font.setPixelSize(10)
        font.setBold(True)
        height, gap, pad = 15.0, 4.0, 6.0
        battery = 11.0 if self.saving_power else 0.0
        clock = 9.0 if self.timer_text else 0.0
        text_w = QFontMetricsF(font).horizontalAdvance(self.timer_text) if self.timer_text else 0.0
        width = pad * 2 + battery + clock + text_w + gap * ((battery > 0) + (clock > 0) + (text_w > 0) - 1)
        left, top = 3.0, 2.0
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.8))
        p.setBrush(QColor(22, 15, 38, 225))
        p.drawRoundedRect(QRectF(left, top, width, height), height / 2, height / 2)
        x, mid = left + pad, top + height / 2
        if battery:  # an amber battery, a third full: "low"
            amber = QColor("#ffcf6e")
            p.setPen(QPen(amber, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(x, mid - 3.0, 9.0, 6.0), 1.2, 1.2)
            p.setPen(Qt.NoPen)
            p.setBrush(amber)
            p.drawRect(QRectF(x + 9.0, mid - 1.5, 1.5, 3.0))
            p.drawRect(QRectF(x + 1.5, mid - 1.5, 3.0, 3.0))
            x += battery + gap
        if clock:  # a clock face: circle and two hands
            p.setPen(QPen(QColor("#d9c8ff"), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x + 4.0, mid), 3.8, 3.8)
            p.drawLine(QPointF(x + 4.0, mid), QPointF(x + 4.0, mid - 2.4))
            p.drawLine(QPointF(x + 4.0, mid), QPointF(x + 5.8, mid + 0.8))
            x += clock + gap
        if self.timer_text:
            p.setFont(font)
            p.setPen(QColor("#f2eaff"))
            p.drawText(QPointF(x, mid + 3.6), self.timer_text)

    # ---- layers

    def _blinking(self, enabled: bool) -> bool:
        if not enabled:
            return False
        t = _now()
        if self._second_blink and t >= self._second_blink:
            self._blink_until, self._second_blink = t + 0.12, 0.0
        if t >= self._next_blink:
            self._blink_until = t + 0.16
            self._next_blink = t + random.uniform(*self.motion.blink) * (1.5 if self.night() else 1.0)
            if random.random() < self.motion.double_blink:
                self._second_blink = t + 0.3
        return t < self._blink_until

    def _idle_eyes(self, t: float, enhanced: bool) -> tuple[str | None, float]:
        """While idle: now and then a glance aside, and (Enhanced) a short change of expression of her own."""
        m = self.motion
        if m.glance > 0 and t >= self._next_glance:
            self._glance_until, self._glance_dir = t + 0.9, random.choice((-1.0, 1.0))
            self._next_glance = t + random.uniform(4.0, 10.0) / m.glance
        if enhanced and m.quirks and t >= self._next_quirk and self.personality > 0.0:
            self._quirk_eyes, seconds = random.choice(m.quirks)
            self._quirk_until = t + seconds
            self._next_quirk = t + random.uniform(*m.quirk_every) / max(0.3, self.personality)
        glance = 0.0
        if t < self._glance_until:  # out and back over 0.9 s
            glance = math.sin(math.pi * (1 - (self._glance_until - t) / 0.9)) * self._glance_dir
        return (self._quirk_eyes if t < self._quirk_until else None), glance

    def _body_offset(self, now: float, moving: bool, reduced: bool, sleeping: bool) -> tuple[float, float, float]:
        """(dx, dy, degrees) for the whole figure, in pixels of her own picture (so a bigger window does not make her
        hop higher): breathing, the lean when she starts listening, the hop when a command runs, a short shake on an
        error, the slow sway (Enhanced). Every transition is a function of the time since the state changed, so none
        needs a timer of its own."""
        if not moving:
            return 0.0, 0.0, 0.0
        m = self.motion
        damp = 0.5 if reduced else 1.0
        calm = 0.7 if self.night() else 1.0  # at night she breathes slower
        if sleeping:  # asleep she only breathes, slowly (the timer is already ticking at 4 a second)
            rdx, rdy = self._react_move(m, damp)
            return rdx, math.sin(now * 1.1) * 3.0 * m.breath * damp * calm + rdy, 0.0
        since = _now() - self._state_entered
        dx = 0.0
        dy = math.sin(now * 1.4) * 4.0 * m.breath * damp * calm if self.ui_state is UiState.IDLE else 0.0
        if self.ui_state is UiState.LISTENING:  # rises a little and stays up while she listens
            dy -= 6.0 * m.react * damp * min(1.0, since / (0.25 / max(0.5, m.react)))
        else:  # ...and comes down over a moment when she stops, instead of dropping
            dy -= 6.0 * m.react * damp * self.anim.weight(Anim.LISTENING)
        if not reduced:  # while she works something out: a slow shift from side to side
            dx += math.sin(now * 1.3) * 1.2 * m.tilt * damp * self.anim.weight(Anim.THINKING)
        if self.state is State.EXECUTING and since < 0.4:
            dy -= math.sin(math.pi * since / 0.4) * 16.0 * m.hop * damp
        if self.ui_state is UiState.ERROR and since < 0.45:
            dx = math.sin(since * 45) * 5.0 * (1 - since / 0.45) * damp
        rdx, rdy = self._react_move(m, damp)
        dx, dy = dx + rdx, dy + rdy
        tilt = math.sin(now * 0.55) * m.tilt if self.animation == "enhanced" and self.ui_state is UiState.IDLE else 0.0
        tilt += self._react_tilt(damp)
        music = self.anim.weight(Anim.MUSIC_LISTENING)  # fades in and out: she does not start or stop swaying in one frame
        if music > 0.0:
            mdx, mdy, mtilt = self._dance(now, m, self.music_intensity * damp * music)
            dx, dy, tilt = dx + mdx, dy + mdy, tilt + mtilt
        if self.animation == "enhanced":  # working something out: the figure leans slowly from side to side
            tilt += math.sin(now * 0.9) * 0.9 * m.tilt * damp * self.anim.weight(Anim.THINKING)
        tilt += self._drag_lean * damp
        return dx, dy, tilt

    # ------------------------------------------------------------- music

    def _beat(self) -> tuple[float, float]:
        """(seconds since the last beat, its pulse 1..0). The beat is the one the player hears in a local file; for a
        source whose sound is never captured (Yandex Music, Spotify, a browser), or a quiet stretch, her own steady one."""
        age = max(0.0, _now() - self._beat_at)
        return age, max(0.0, 1.0 - age / 0.2)

    def _music_step(self) -> None:
        """Once a tick while she listens along: keep her own beat when none is heard, and the flourish every few bars."""
        if not self.music_on or self.animation == "off":
            return
        t = _now()
        if t - self._heard_beat_at > BEAT_QUIET_S and t - self._beat_at >= GROOVE_PERIOD_S:
            late = (t - self._beat_at) % GROOVE_PERIOD_S if t - self._beat_at < 4 * GROOVE_PERIOD_S else 0.0
            self._on_beat(t - late)

    def _on_beat(self, at: float) -> None:
        self._beats += 1
        self._beat_at = at
        if self.anim.pose is not Anim.MUSIC_LISTENING or self.animation not in ("full", "enhanced") or self.saving_power:
            return
        if self._beats % 2 == 0:
            self._emit("\u266a" if self._beats % 4 else "\u266b", NOTE_LIFE_S)
        if self._beats % FLOURISH_BEATS == 0 and self.anim.clip() is None and self.personality > 0.0:
            self.react("wiggle")

    def _dance(self, now: float, m: Motion, k: float) -> tuple[float, float, float]:
        """(dx, dy, degrees) of listening along, scaled by k (the intensity setting, the calm mode, the fade in and out).
        On each beat she dips (the squash is in _squash) and comes back up; she leans to one side and changes side every
        beat, every second one or once a bar, as her temperament has it; under it all, a slow sway."""
        style = dance_of(m.dance)
        age, pulse = self._beat()
        accent = 1.3 if self._beats % 4 == 0 else 1.0
        side = 1.0 if (self._beats // style.every) % 2 == 0 else -1.0
        turned = self._beats % style.every == 0  # this beat changed the side: ease across, do not jump
        lean = side * (2.0 * smooth(age / 0.24) - 1.0) if turned else side
        sway = math.sin(now * 2.1)
        dy = pulse * 2.5 * style.nod * accent * k  # the dip
        dy -= math.sin(math.pi * min(1.0, age / 0.32)) * (1.5 + 5.5 * style.hop) * m.hop * k  # and the way back up
        dx = (lean * 1.4 * style.lean + sway * 1.0) * m.tilt * k
        tilt = (lean * 2.0 * style.lean + sway * 0.8) * max(0.4, m.tilt) * k
        if self.rig is not None and self.rig.head_pivot is not None:
            tilt *= 0.45  # the head does the leaning (see _head_move): the body only follows
        return dx, dy, tilt

    # ------------------------------------------------------------- the parts: head, arms, tail, ears

    def _react_head(self) -> tuple[float, float]:
        """(degrees, dy) the current reaction gives the head alone."""
        kind, started, length = self._react
        age = _now() - started
        if not kind or age >= length:
            return 0.0, 0.0
        u = age / length
        arc = math.sin(math.pi * u)
        if kind == "confused":
            return 5.0 * arc, 0.0
        if kind == "look":
            return self._react_glance() * 3.0, 0.0
        if kind in ("success", "track", "tie"):  # the nod is the head's now
            return 0.0, 3.5 * arc
        if kind == "fail":
            return -3.0 * arc, 2.5 * arc
        if kind == "wiggle":
            return math.sin(4 * math.pi * u) * 4.0 * (1.0 - u), 0.0
        if kind in ("called", "surprised", "stretch"):
            return 0.0, -2.0 * arc
        if kind in ("annoyed", "alarm"):
            return math.sin(age * 38) * 1.6, 0.0
        if kind == "yawn":
            return -2.5 * arc, -1.5 * arc
        if kind == "game":  # bent over the controller, with the small jerks of someone playing
            settle = smooth(min(1.0, age / 0.3)) * smooth(min(1.0, (length - age) / 0.3))
            return math.sin(age * 5.1) * 1.3 * settle, 2.5 * settle
        if kind == "roll":
            return math.sin(2 * math.pi * u) * 3.0, 0.0
        if kind == "smirk":
            return 3.0 * arc, 0.0
        return 0.0, 0.0

    def _head_move(self, now: float, level: float, moving: bool, reduced: bool, sleeping: bool) -> tuple[float, float]:
        """(degrees about the neck, dy in canvas pixels) of the head alone, on top of what the whole figure does. Only a
        model whose head is its own part has it (the mini PNGtubers): she nods to the beat with her head, tilts it when
        she listens, bends over the tablet when she thinks, and it bobs a little as she talks."""
        if not moving or self.rig is None or self.rig.head_pivot is None:
            return 0.0, 0.0
        m = self.motion
        damp = 0.5 if reduced else 1.0
        if sleeping:
            return math.sin(now * 0.5) * 0.8 * damp, 1.5
        tilt, dy = self._react_head()
        if self.ui_state is UiState.IDLE and not reduced:
            tilt += math.sin(now * 0.7 + 1.0) * 0.9 * m.tilt  # never quite still
            dy += math.sin(now * 1.4 - 0.8) * 0.7 * m.breath  # the head follows the breath a moment late
        tilt += 2.4 * min(1.5, m.react) * self.anim.weight(Anim.LISTENING)  # an ear turned to the speaker
        thinking = self.anim.weight(Anim.THINKING)
        tilt += math.sin(now * 1.1) * 1.6 * thinking
        dy += 2.0 * thinking  # bent over the tablet
        if self.ui_state is UiState.SPEAKING:
            tilt += math.sin(now * 5.3) * 1.3 * level
            dy -= 1.5 * level
        music = self.anim.weight(Anim.MUSIC_LISTENING)
        if music > 0.0:
            style = dance_of(m.dance)
            age, pulse = self._beat()
            side = 1.0 if (self._beats // style.every) % 2 == 0 else -1.0
            lean = side * (2.0 * smooth(age / 0.24) - 1.0) if self._beats % style.every == 0 else side
            k = self.music_intensity * music
            tilt += lean * 3.2 * style.lean * max(0.4, m.tilt) * k
            dy += pulse * 3.5 * style.nod * (1.3 if self._beats % 4 == 0 else 1.0) * k  # the nod itself
        tilt += self._drag_lean * 0.8
        return tilt * damp, max(-2.5, dy * damp)  # never so far up that the neck would show

    def _fit_head(self, head_tilt: float, dx: float, tilt: float, lift: float, tall: float) -> float:
        """The turn of the head held to the room the window leaves at her sides and above her, after everything else."""
        rig = self.rig
        if rig is None or rig.head_pivot is None or rig.desk is None or not head_tilt:
            return head_tilt
        above = max(1.0, rig.head_pivot[1])  # how much of her is above the neck
        side = MOVE_SIDE - 3.0 - abs(dx) - rig.height * math.sin(math.radians(abs(tilt)))
        up = MOVE_UP - 3.0 - max(0.0, -lift) - rig.height * max(0.0, tall - 1.0)
        most = min(math.degrees(math.asin(max(0.0, min(1.0, side / above)))),
                   math.degrees(math.asin(max(0.0, min(1.0, up / (rig.width / 2))))))
        return max(-most, min(most, head_tilt))

    def _arms_now(self, moving: bool, sleeping: bool) -> str | None:
        """Which arms are out: the tablet while she works something out, the controller while she plays a little.
        (Asleep, the "AFK" sign is part of that outfit itself.)"""
        if not moving or sleeping or self.rig is None or not self.rig.arms:
            return None
        kind, started, length = self._react
        if kind == "game" and _now() - started < length and "game" in self.rig.arms:
            return "game"
        if self.ui_state is UiState.PROCESSING and "tablet" in self.rig.arms:
            return "tablet"
        return None

    def _arms_move(self, now: float, arms: str | None) -> tuple[float, float]:
        """(dx, dy) of the arms: they come up from behind the desk, then the thumbs work or the pen writes."""
        if arms is None:
            return 0.0, 0.0
        age = _now() - self._arms[1]
        rise = (1.0 - smooth(age / ARMS_RISE_S)) * ARMS_RISE
        if arms == "game":
            left = self._react[1] + self._react[2] - _now()
            rise = max(rise, (1.0 - smooth(left / ARMS_RISE_S)) * ARMS_RISE)  # and go back down before the number ends
            return math.sin(now * 13.0) * 0.6, rise + abs(math.sin(now * 17.0)) * 1.2
        return math.sin(now * 6.0) * 1.2, rise + math.sin(now * 12.0) * 0.4

    def _tail_now(self, now: float, moving: bool, reduced: bool) -> tuple[str | None, float]:
        """(which tail, its angle in degrees). The drone's own cable hangs and sways under the desk; while music plays or
        she is delighted, the animal tail of her model is out instead and wags."""
        rig = self.rig
        if rig is None or not rig.tails:
            return None, 0.0
        kind, started, length = self._react
        delighted = bool(kind) and kind in PARTY and _now() - started < length
        music = self.anim.weight(Anim.MUSIC_LISTENING)
        if moving and not reduced and "pet" in rig.tails and (delighted or music > 0.5):
            if delighted:
                return "pet", math.sin(_now() * 17.0) * 13.0
            age, pulse = self._beat()
            side = 1.0 if self._beats % 2 == 0 else -1.0
            return "pet", (side * (2.0 * smooth(age / 0.3) - 1.0) * 10.0 + pulse * 3.0) * self.music_intensity * music
        if "cable" not in rig.tails:
            return None, 0.0
        if not moving:
            return "cable", 0.0
        return "cable", math.sin(now * 1.1) * (1.5 if reduced else 3.0) - self._drag_lean * 3.0

    def _ears_now(self, moving: bool, reduced: bool) -> bool:
        kind, started, length = self._react
        return bool(moving and not reduced and self.rig is not None and self.rig.ears and kind in PARTY and _now() - started < length)

    def _watches_cursor(self, look_name: str) -> bool:
        """Her eyes follow the mouse while she idles or listens to the user. In a song they do not: she is in the music.
        Except the watchful one (Cyn), who keeps an eye on everything."""
        if look_name not in ("idle", "listening"):
            return False
        return self.motion.watchful or self.anim.pose is not Anim.MUSIC_LISTENING

    def set_worn(self, names) -> None:
        """What the user put on her, by the names her model has; an unknown name is dropped, not kept for later."""
        have = self.rig.accessories if self.rig is not None else {}
        self.worn = tuple(name for name in dict.fromkeys(names or ()) if name in have)
        self.update()

    @property
    def held(self) -> bool:
        """The mouse has her."""
        return self._press is not None

    @property
    def below(self) -> int:
        """Window pixels under the desk (room for a tail). The desk, not the window's lower edge, is where she stands:
        whatever places her or something next to her goes by `frameGeometry().bottom() - below`."""
        return self._below

    def _eyes_on_work(self, now: float, arms: str | None) -> tuple[float, float]:
        """(dx, dy) in canvas pixels for the eyes while her hands are busy: down at the tablet or the controller, with
        the small steps of reading a line. Eased in with the arms coming up."""
        if arms is None:
            return 0.0, 0.0
        there = smooth((_now() - self._arms[1]) / ARMS_RISE_S)
        return math.sin(now * 2.6) * (2.0 if arms == "tablet" else 0.8) * there, EYES_DOWN * there

    def _floor(self) -> float:
        """The row of the desk's lower edge in the window: what she leans, stretches and squashes about."""
        return self.height() - BELOW_DESK - self._below

    def _vibing(self) -> bool:
        """One bar in four she listens with her eyes closed."""
        return (self.animation in ("full", "enhanced") and self.anim.weight(Anim.MUSIC_LISTENING) > 0.9
                and (self._beats // 4) % 4 == 2 and self.anim.clip() is None)

    # ------------------------------------------------------------- squash and stretch

    def _squash(self, now: float, level: float, moving: bool, reduced: bool, sleeping: bool) -> float:
        """How tall she is drawn, 1 = as the picture is. She is scaled from the desk up, and made that much narrower or
        wider, so a stretch reads as reaching up and a squash as weight. A few percent: more would look like rubber."""
        if not moving or reduced or self.animation == "reduced":
            return 1.0
        m = self.motion
        if sleeping:
            return 1.0 + 0.012 * math.sin(now * 1.1) * m.breath
        tall = self._react_squash(1.0)
        if self.ui_state is UiState.IDLE:
            tall += 0.007 * math.sin(now * 1.4) * m.breath
        elif self.ui_state in (UiState.SPEAKING, UiState.LISTENING):
            tall += (0.02 if self.ui_state is UiState.SPEAKING else 0.012) * level
        if self.state is State.EXECUTING:
            since = _now() - self._state_entered
            if since < 0.4:
                tall += 0.045 * math.sin(2 * math.pi * since / 0.4)
        music = self.anim.weight(Anim.MUSIC_LISTENING)
        if music > 0.0:
            _age, pulse = self._beat()
            style = dance_of(m.dance)
            tall -= pulse * 0.035 * max(style.nod, style.hop) * (1.3 if self._beats % 4 == 0 else 1.0) * self.music_intensity * music
        return max(0.9, min(1.08, tall))

    def _fit_scale(self, tall: float, dx: float, tilt: float, lift: float) -> tuple[float, float]:
        """(wide, tall) held to the room the window leaves: a stretch never reaches the top edge, a squash never widens
        her past the sides, whatever else moves at the same moment."""
        rig = self.rig
        if rig is None or rig.desk is None or tall == 1.0:
            return 1.0, 1.0
        if tall > 1.0:
            room_up = MOVE_UP - 3.0 - max(0.0, -lift)
            tall = min(tall, 1.0 + max(0.0, room_up) / rig.height)
        wide = 1.0 + (1.0 - tall) * 0.6  # what she loses in height she gains in width, and the other way round
        if wide > 1.0:
            room_side = MOVE_SIDE - 3.0 - abs(dx) - rig.height * math.sin(math.radians(abs(tilt)))
            wide = min(wide, 1.0 + 2.0 * max(0.0, room_side) / rig.width)
        return wide, tall

    # ------------------------------------------------------------- particles

    def set_accent(self, color: str) -> None:
        tone = QColor(color)
        self.accent = tone if tone.isValid() else None

    def _emit(self, glyph: str, life: float) -> None:
        if len(self._particles) < MAX_PARTICLES:
            side = random.choice((-1.0, 1.0))
            self._particles.append((glyph, _now(), 0.5 + side * random.uniform(0.2, 0.3), side * random.uniform(0.02, 0.07), life))

    def _particles_step(self) -> None:
        t = _now()
        if self._particles:
            self._particles = [p for p in self._particles if t - p[1] < p[4]]
        if asleep(self.state) and self.animation in ("full", "enhanced") and not self.saving_power and t >= self._next_z:
            self._next_z = t + Z_EVERY_S
            if self.anim.clip() is None:
                self._emit("z", Z_LIFE_S)

    def _draw_particles(self, p: QPainter) -> None:
        """Notes rising beside her while she listens to music, a "z" now and then while she sleeps. Drawn inside the
        window, well away from its edges, fading in and out."""
        if not self._particles:
            return
        t = _now()
        w, h = self.width(), self.height()
        base = max(11.0, 17.0 * self._factor / 0.46) if self.rig is not None else 14.0
        font = QFont("Segoe UI Symbol")
        tone = QColor(self.accent if self.accent is not None else self.color).lighter(112)
        for glyph, born, x, drift, life in self._particles:
            u = (t - born) / life
            if not 0.0 <= u < 1.0:
                continue
            size = base * (0.8 + 0.5 * u if glyph == "z" else 1.0)
            font.setPixelSize(max(6, round(size)))
            font.setBold(glyph == "z")
            px = max(size, min(w - 2.0 * size, w * (x + drift * u) + math.sin(u * 5.0 + x * 9.0) * 3.0))
            py = max(size + 5.0, h * (0.42 - 0.3 * u))
            c = QColor(tone)
            c.setAlphaF(max(0.0, min(1.0, math.sin(math.pi * u) * 1.4)) * 0.9)
            p.setFont(font)
            p.setPen(c)
            p.drawText(QPointF(px, py), glyph)

    def set_music(self, on: bool, pulse: float) -> None:
        """The player says music plays (and the beat pulse of a local file, 0..1). Called ~12 times a second."""
        changed = on != self.music_on
        if on and pulse > 0.5 and self._music_pulse <= 0.5:  # the player heard a beat in its own file
            self._heard_beat_at = _now()
            self._on_beat(_now())
        self.music_on = on
        self._music_pulse = pulse if on else 0.0
        if changed:
            if on:
                self._beats, self._beat_at, self._heard_beat_at, self._music_since = 0, -1e9, -1e9, _now()
            else:
                self._particles = [p for p in self._particles if p[0] == "z"]
            self._music_off_at = None if on else _now()
            if not on:
                self._track = ""
            self._sync_pose()
            self._apply_rate()

    def set_track(self, title: str) -> None:
        """The player says which title plays. A new one while she listens along gets a short look and a nod; the first
        one after silence does too. Not while she listens to the user, thinks or speaks."""
        if not title or title == self._track:
            return
        self._track = title
        if self.animation != "off" and self.anim.pose is Anim.MUSIC_LISTENING:
            self.react("track")

    @staticmethod
    def _keep_inside(dx: float, tilt: float, height: float) -> tuple[float, float]:
        """The shift and the lean of the figure, held to the room the window leaves at her sides (MOVE_SIDE canvas pixels).
        Several moves can add up (the sway of the music, an alarm's shake, a lean): whatever the sum, the top of her head
        stays inside the window. The lean is limited first, and the shift gets what room is left."""
        room = MOVE_SIDE - 2.0
        most = math.degrees(math.asin(min(1.0, room / max(1.0, height))))
        tilt = max(-most, min(most, tilt))
        left = max(0.0, room - height * math.sin(math.radians(abs(tilt))))
        return max(-left, min(left, dx)), tilt

    def _scaled(self, file: str, factor: float) -> QPixmap:
        """A layer picture scaled once to its on-screen size (crisp, no per-frame resampling)."""
        dpr = self.devicePixelRatioF()
        if self._pix_key != (self.width(), dpr):
            self._pix.clear()
            self._pix_key = (self.width(), dpr)
        cached = self._pix.get(file)
        if cached is None:
            raw = QPixmap(str(self.rig.folder / file))  # type: ignore[union-attr]
            cached = raw.scaled(max(1, round(raw.width() * factor * dpr)), max(1, round(raw.height() * factor * dpr)),
                                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            cached.setDevicePixelRatio(dpr)
            self._pix[file] = cached
        return cached

    def canvas_on_screen(self) -> tuple[QPointF, float] | None:
        """Where her canvas starts on the screen and its scale, for the intro's flight to this very place (ui/intro.py).
        None: no layered character is loaded (the drawn placeholder or the user's own picture)."""
        if self.rig is None or self.uses_custom_portrait:
            return None
        return QPointF(self.frameGeometry().topLeft()) + self._origin, self._factor

    def _draw_rig(self, p: QPainter, now: float, level: float, moving: bool, reduced: bool, sleeping: bool) -> None:
        rig = self.rig
        assert rig is not None
        factor, origin = self._factor, self._origin
        look_name = rig.look_name(self.ui_state, sleeping, _now() - self._entered)
        look = rig.looks.get(look_name) or rig.looks["idle"]
        blink = moving and self._blinking(bool(look.get("blink", True)) and not sleeping)
        if moving and not reduced and look_name == "idle" and self._vibing():
            blink = True  # eyes closed for a bar: she is in the song
        beat = int(now * 9) if moving else 0
        eyes, glance = None, 0.0
        if moving and not reduced and look_name == "idle":
            eyes, glance = self._idle_eyes(_now(), self.animation == "enhanced")
        if self.state is State.EXECUTING and moving:
            eyes = "wide"  # the command is running: wide eyes while it runs (when the model has them)
        kind, started, length = self._react
        if moving and kind and _now() - started < length:
            eyes = clip_of(kind).eyes or eyes  # the eye set that goes with the move (ui/animation.py)
        elif moving and not reduced and look_name == "idle" and self.saving_power and eyes is None:
            eyes = "sad"  # a low battery: tired eyes
        if moving and eyes is None and not sleeping and self._mood_eyes[0] and _now() < self._mood_eyes[1]:
            eyes = self._mood_eyes[0]  # her mood about what just happened (annoyed, worried, surprised)
        arms = self._arms_now(moving, sleeping)
        if arms != self._arms[0]:
            self._arms = (arms, _now())
        tail, tail_angle = self._tail_now(now, moving, reduced)
        placed = rig.compose(look_name, blink=blink, level=level, beat=beat, eyes=eyes, arms=arms, tail=tail,
                             ears=self._ears_now(moving, reduced), wear=self.worn)

        # Eyes wander while she works; the whole figure bounces a little with the loudness, like a PNGtuber.
        # The scanning eyes mean "working it out" for a model with nothing in her hands. With the tablet out she reads
        # it: looking from side to side over it was looking at nothing.
        work_dx, eye_dy = self._eyes_on_work(now, arms) if moving else (0.0, 0.0)
        scan = 0.0 if arms is not None else float(look.get("scan", 0.0))
        eye_dx = math.sin(now * 2.4) * 16 * scan * factor if moving and not reduced else 0.0
        eye_dx += work_dx * factor
        eye_dx += (glance + (self._react_glance() if moving else 0.0)) * 9 * factor
        if moving and not reduced and self._watches_cursor(look_name):
            eye_dx += self._cursor_follow() * 9 * factor  # the eyes follow the mouse
        bounce = -min(1.0, level) * 20.0 * float(look.get("bounce", 0.0)) * (0.5 if reduced else 1.0) if moving else 0.0
        dx, dy, tilt = self._body_offset(now, moving, reduced, sleeping)
        if rig.desk is not None:
            dx, tilt = self._keep_inside(dx, tilt, rig.height)
        lift = max(dy + bounce, -self._max_rise)  # never so high that the gap above the desk shows
        wide, tall = self._fit_scale(self._squash(now, level, moving, reduced, sleeping), dx, tilt, lift)
        if tail is not None:  # behind everything, hanging from under the desk, swinging about its own pivot
            pivot = rig.tails[tail][1]
            px, py = origin.x() + pivot[0] * factor, origin.y() + pivot[1] * factor
            p.translate(px, py)
            p.rotate(tail_angle)
            p.translate(-px, -py)
            for item in placed:
                if item.role == "tail":
                    p.drawPixmap(QPointF(origin.x() + item.piece.x * factor, origin.y() + item.piece.y * factor),
                                 self._scaled(item.piece.file, factor))
            p.resetTransform()
        if rig.desk is not None:  # what sinks behind the desk ("peek", a squash) must not come out under it
            p.setClipRect(QRectF(0.0, 0.0, self.width(), origin.y() + (rig.desk.y + rig.desk.h) * factor - 1.0))
        body = QTransform()
        if tilt or tall != 1.0:  # lean, stretch and squash around the bottom centre, where the desk is
            body.translate(self.width() / 2, self._floor())
            body.rotate(tilt)
            body.scale(wide, tall)
            body.translate(-self.width() / 2, -self._floor())
        head, head_dy = body, 0.0
        if rig.head_pivot is not None:  # the head turns about the neck, on top of what the figure does
            head_tilt, head_dy = self._head_move(now, level, moving, reduced, sleeping)
            head_tilt = self._fit_head(head_tilt, dx, tilt, lift, tall)
            if head_dy < 0.0 and rig.desk is not None:  # the head rises only into what room is left above her
                head_dy = -min(-head_dy, max(0.0, MOVE_UP - 4.0 - max(0.0, -lift) - rig.height * max(0.0, tall - 1.0)))
            if head_tilt:
                nx, ny = origin.x() + (rig.head_pivot[0] + dx) * factor, origin.y() + (rig.head_pivot[1] + lift) * factor
                turn = QTransform()
                turn.translate(nx, ny)
                turn.rotate(head_tilt)
                turn.translate(-nx, -ny)
                head = turn * body
        arms_dx, arms_dy = self._arms_move(now, arms)
        current = None
        for item in placed:
            piece, role = item.piece, item.role
            if role in ("desk", "tail"):
                continue  # the desk is drawn last, where it stands; the tail is drawn already
            wanted = head if role in HEAD_ROLES else body
            if wanted is not current:
                p.setTransform(wanted)
                current = wanted
            pixmap = self._scaled(piece.file, factor)
            ex = eye_dx if role == "eyes" else arms_dx * factor if role == "arms" else 0.0
            ey = head_dy if role in HEAD_ROLES and rig.head_pivot is not None else arms_dy if role == "arms" else 0.0
            if role == "eyes":
                ey += eye_dy
            p.drawPixmap(QPointF(origin.x() + piece.x * factor + ex + dx * factor, origin.y() + (piece.y + lift + ey) * factor), pixmap)
        p.resetTransform()
        p.setClipping(False)
        for item in placed:
            if item.role == "desk":  # she moves behind the desk, the desk stays
                p.drawPixmap(QPointF(origin.x() + item.piece.x * factor, origin.y() + item.piece.y * factor),
                             self._scaled(item.piece.file, factor))

        if self.ui_state is UiState.PROCESSING and look_name != "processing_long" and moving:
            self._draw_thinking_dots(p, now)
        if moving and not reduced:
            self._draw_particles(p)

    def _draw_thinking_dots(self, p: QPainter, now: float) -> None:
        """Three small dots in the top right corner while a command is being worked out."""
        p.setPen(Qt.NoPen)
        top = 7.5 if self.rig is not None and self.rig.desk is not None else 18.0
        for i in range(3):
            phase = (math.sin(now * 6 - i * 0.9) + 1) / 2
            c = QColor(COLORS[UiState.PROCESSING])
            c.setAlpha(int(90 + 160 * phase))
            p.setBrush(c)
            p.drawEllipse(QPointF(self.width() - 32 + i * 10, top - 1.5 * phase), 2.6, 2.6)

    def _draw_aura(self, p: QPainter, color: QColor, level: float, breathe: float, sleeping: bool) -> None:
        pulse = 0.0
        t = _now()
        if t < self._pulse_until:
            pulse = (self._pulse_until - t) / 0.7
        glow_color = color if (pulse == 0 or not self._pulse_ok) else _mix(color, QColor("#ffffff"), 0.6 * pulse)
        # A drawn placeholder can glow wide; a character fills its window, so the glow has to fade out
        # before the window edge or it shows up as a pale rectangle.
        radius = (44 if self.rig is not None else 60) + 6 * breathe + 12 * level
        glow = QRadialGradient(QPointF(50, 62), radius)
        base = 14 if sleeping else {UiState.IDLE: 34, UiState.PROCESSING: 58, UiState.ERROR: 70}.get(
            self.ui_state, 62 + 70 * level)
        c0 = QColor(glow_color)
        c0.setAlpha(int(min(190, base + 40 * pulse)))
        c1 = QColor(glow_color)
        c1.setAlpha(0)
        glow.setColorAt(0.25, c0)
        glow.setColorAt(1.0, c1)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(50, 62), radius, radius)

    def _draw_image(self, p: QPainter, pixmap: QPixmap) -> None:
        box = QRectF(2, 2, 96, 126)
        ratio = pixmap.width() / max(1, pixmap.height())
        w = min(box.width(), box.height() * ratio)
        h = w / ratio
        target = QRectF(box.center().x() - w / 2, box.bottom() - h, w, h)  # stands on the bottom edge
        p.setOpacity(0.55 if asleep(self.state) else 1.0)
        p.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        p.setOpacity(1.0)

    def _draw_bust(self, p: QPainter, color: QColor, now: float, level: float, moving: bool, sleeping: bool) -> None:
        rim = QColor(color)
        rim.setAlpha(90 if sleeping else 200)
        dark_top, dark_bottom = QColor("#1b1330"), QColor("#06050a")

        body = QLinearGradient(0, 100, 0, 130)
        body.setColorAt(0, QColor("#15102a"))
        body.setColorAt(1, dark_bottom)
        p.setPen(QPen(rim, 0.9))
        p.setBrush(body)
        p.drawPath(SHAPES["shoulders"])
        p.setBrush(QColor("#0b0814"))
        p.drawPath(SHAPES["neck"])

        for key in ("horn_l", "horn_r"):
            p.setPen(QPen(rim, 0.7))
            p.setBrush(QColor("#0a0713"))
            p.drawPath(SHAPES[key])

        head = QRadialGradient(QPointF(42, 44), 62)
        head.setColorAt(0.0, dark_top)
        head.setColorAt(0.6, QColor("#0d0919"))
        head.setColorAt(1.0, dark_bottom)
        p.setPen(QPen(rim, 1.1))
        p.setBrush(QBrush(head))
        p.drawPath(SHAPES["head"])

        # Face plate: a darker band the eyes sit in.
        plate = QPainterPath()
        plate.addRoundedRect(QRectF(27, 51, 46, 24), 9, 9)
        p.setPen(QPen(QColor(rim.red(), rim.green(), rim.blue(), 60 if sleeping else 110), 0.6))
        p.setBrush(QColor(4, 3, 9, 230))
        p.drawPath(plate)

        # Crest on the brow: a small diamond that holds the state colour.
        crest = QColor(color)
        crest.setAlpha(70 if sleeping else 230)
        p.setPen(Qt.NoPen)
        p.setBrush(crest)
        p.drawPath(SHAPES["crest"])

        self._draw_eyes(p, color, now, level, moving, sleeping)
        self._draw_vents(p, color, now, level, moving, sleeping)

    def _draw_eyes(self, p: QPainter, color: QColor, now: float, level: float, moving: bool, sleeping: bool) -> None:
        state = self.ui_state
        eye = _mix(QColor("#ffffff"), color, 0.35 if state is UiState.LISTENING else 0.55)
        openness = {UiState.IDLE: 0.55, UiState.LISTENING: 1.0 + 0.15 * level, UiState.PROCESSING: 0.7,
                    UiState.SPEAKING: 0.9, UiState.ERROR: 0.85}[state]
        look = 0.0
        if state is UiState.PROCESSING and moving:
            look = math.sin(now * 3.0) * 2.2  # the eyes scan while it works
        if sleeping:
            openness = 0.08
        for key, side in (("eye_l", -1), ("eye_r", 1)):
            p.save()
            cx, cy = 38 if side < 0 else 62, 62
            p.translate(look, 0)
            p.translate(cx, cy)
            p.scale(1.0, max(0.06, openness))
            p.translate(-cx, -cy)
            path = SHAPES[key]
            if not sleeping:
                glow = QColor(color)
                glow.setAlpha(110)
                p.setPen(QPen(glow, 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(eye.red(), eye.green(), eye.blue(), 120 if sleeping else 255))
            p.drawPath(path)
            p.restore()

    def _draw_vents(self, p: QPainter, color: QColor, now: float, level: float, moving: bool, sleeping: bool) -> None:
        """Three slits on the chin: still when quiet, moving with the voice while speaking."""
        vent = QColor(color)
        vent.setAlpha(60 if sleeping else 200)
        p.setPen(QPen(vent, 1.3, Qt.SolidLine, Qt.RoundCap))
        for i, x in enumerate((43.5, 50, 56.5)):
            height = 2.4
            if self.ui_state is UiState.SPEAKING and moving:
                height = 2.0 + 6.5 * min(1.0, level * 1.5) * (0.6 + 0.4 * math.sin(now * 14 + i * 1.7))
            p.drawLine(QPointF(x, 83 - height / 2), QPointF(x, 83 + height / 2))

    def _draw_halo(self, p: QPainter, color: QColor, now: float, moving: bool, reduced: bool, sleeping: bool) -> None:
        if sleeping or self.ui_state is UiState.IDLE:
            return
        c = QColor(color)
        c.setAlpha(150 if self.ui_state is not UiState.ERROR else 200)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 1.1, Qt.SolidLine, Qt.RoundCap))
        rect = QRectF(9, 10, 82, 100)
        if self.ui_state is UiState.PROCESSING and moving:
            start = int((-now * (180 if not reduced else 90)) % 360 * 16)
            p.drawArc(rect, start, 80 * 16)
            p.drawArc(rect, start + 180 * 16, 50 * 16)
        elif self.ui_state is UiState.LISTENING:
            p.drawArc(rect, 40 * 16, 100 * 16)
            p.drawArc(rect, 220 * 16, 100 * 16)
        elif self.ui_state is UiState.SPEAKING:
            p.drawArc(rect, 60 * 16, 60 * 16)
            p.drawArc(rect, 240 * 16, 60 * 16)
        else:  # ERROR
            p.drawArc(rect, 0, 360 * 16)

    def _draw_result_line(self, p: QPainter, y: float = 127.0) -> None:
        """After a command: a thin line under the desk, green when it worked and red when it did not, fading in 0.7 s."""
        fade = (self._pulse_until - _now()) / 0.7
        if fade <= 0 or self.animation == "off":
            return
        line = QColor("#6ee7a8" if self._pulse_ok else COLORS[UiState.ERROR])
        line.setAlpha(int(210 * min(1.0, fade)))
        p.setPen(QPen(line, 1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(14, y), QPointF(86, y))

    def _draw_level_line(self, p: QPainter, color: QColor, level: float, sleeping: bool, y: float = 127.0) -> None:
        """A thin line under the portrait that grows with the voice: the proof that she hears you."""
        if self.ui_state not in (UiState.LISTENING, UiState.SPEAKING) or sleeping:
            return
        half = 6 + 38 * min(1.0, level * 1.4)
        line = QColor(color)
        line.setAlpha(220)
        p.setPen(QPen(line, 1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(50 - half, y), QPointF(50 + half, y))
