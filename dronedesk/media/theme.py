"""Per-character accent tokens for the player: Uzi purple, the disassembly drones and Cyn in shades of gold."""

from __future__ import annotations

from dataclasses import dataclass

ACCENTS = {
    "uzi": "#a35cff",
    "n": "#f2c230",
    "v": "#e6a92e",
    "j": "#d9b24a",
    "cyn": "#f5d36b",
    "nori": "#6fd0ff",
}
DEFAULT = "#a35cff"
# The soundtrack's albums, by folder, in the colours of their own covers: (the light of the titles, the second colour)
SHOW = {
    "pilot": ("#3fb4ff", "#d6f1ff"),
    "volume1": ("#6fb0ea", "#b264ff"),
    "volume2": ("#d9a648", "#f6e451"),
    "volume3": ("#e25a68", "#f0c63c"),
}


@dataclass(frozen=True)
class Tokens:
    accent: str
    panel: str = "#141226"  # glass base (drawn with alpha)
    panel_edge: str = "#2a2546"
    text: str = "#f2f0ff"
    text_dim: str = "#a7a2c4"


def cover_colours(image) -> tuple[str, str] | None:
    """The two strongest colours of a cover (a QImage), made light enough to be read on the dark player; None for a grey one."""
    import colorsys

    small = image.scaled(32, 32)
    kinds = [[0.0, 0.0, 0.0, 0.0] for _ in range(18)]  # by hue: weight, and the sums of r, g, b
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            r, g, b = c.redF(), c.greenF(), c.blueF()
            hue, full, bright = colorsys.rgb_to_hsv(r, g, b)
            weight = full * full * bright
            for i, part in enumerate((1.0, r, g, b)):
                kinds[int(hue * 18) % 18][i] += weight * part
    if sum(k[0] for k in kinds) < 8.0:  # of 1024 points: black, white and grey
        return None
    order = sorted(range(18), key=lambda i: -kinds[i][0])
    other = next((i for i in order[1:] if min((i - order[0]) % 18, (order[0] - i) % 18) >= 3 and kinds[i][0] > kinds[order[0]][0] * 0.06), None)

    def readable(i: int, shift: float = 0.0) -> str:
        weight, r, g, b = kinds[i]
        hue, full, _bright = colorsys.rgb_to_hsv(r / weight, g / weight, b / weight)
        hue = (hue + shift) % 1.0
        full = min(0.72, max(0.42, full))
        bright = 1.0 if 0.55 < hue < 0.8 else 0.9  # blue and violet are dark to the eye
        return "#" + "".join(f"{round(v * 255):02x}" for v in colorsys.hsv_to_rgb(hue, full, bright))

    return readable(order[0]), readable(other) if other is not None else readable(order[0], 0.08)


def accent_for(character_id: str, nori_accent: str = "") -> str:
    if character_id == "nori" and _valid(nori_accent):
        return nori_accent
    return ACCENTS.get(character_id, DEFAULT)


def tokens_for(character_id: str, nori_accent: str = "") -> Tokens:
    return Tokens(accent_for(character_id, nori_accent))


def _valid(color: str) -> bool:
    return isinstance(color, str) and len(color) == 7 and color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:])
