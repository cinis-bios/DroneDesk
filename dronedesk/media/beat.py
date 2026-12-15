"""A small onset detector over the energy of the local player's own audio buffers (never the speakers' output).

feed() takes the mean square of each buffer; a buffer much louder than the recent average, at least `gap` seconds
after the last one, is a beat. `pulse()` is 1 on a beat and fades to 0, which the avatar turns into a nod."""

from __future__ import annotations


class BeatDetector:
    def __init__(self, ratio: float = 1.45, gap: float = 0.28, decay: float = 0.18) -> None:
        self.ratio, self.gap, self.decay = ratio, gap, decay
        self.average = 0.0
        self.last_beat = -1e9
        self.level = 0.0  # 0..1, a smoothed loudness for gentle sway

    def feed(self, energy: float, now: float) -> bool:
        beat = False
        if self.average > 1e-7 and energy > self.average * self.ratio and now - self.last_beat >= self.gap:
            self.last_beat = now
            beat = True
        self.average = energy if self.average == 0 else self.average * 0.94 + energy * 0.06
        loud = min(1.0, (energy ** 0.5) * 3.0)
        self.level += (loud - self.level) * 0.2
        return beat

    def pulse(self, now: float) -> float:
        since = now - self.last_beat
        return max(0.0, 1.0 - since / self.decay) if since >= 0 else 0.0

    def reset(self) -> None:
        self.average, self.last_beat, self.level = 0.0, -1e9, 0.0
