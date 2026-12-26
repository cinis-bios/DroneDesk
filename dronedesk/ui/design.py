"""DroneDesk window surfaces, text and rhythm in Qt logical units. The colours follow the user's reference picture of
2026-12-23: matte greys with a little of the drones' violet in them (grade B, chosen 2026-12-24), panels a step lighter than the ground under them, dark ink, one dark rail."""
BG, SURFACE, RAISED = "#b3b0ba", "#bcb9c3", "#cac7d1"  # the pages' panel, the sidebar and fields, a chosen or lifted card
DEEP = "#a5a2ad"  # the window's ground under its panels
EDGE, EDGE_SOFT = "#918e99", "#cdcad4"  # a field's outline; the light rim of a panel and the rules between groups
TEXT, DIM, ACCENT = "#1d1b21", "#4a4750", "#5b2fb0"
QUIET = "#625f69"  # the dot and tag of something simply off or not connected
BUTTON, BUTTON_HOVER, BUTTON_EDGE = "#c5c2cc", "#d2cfd8", "#98949f"
DANGER, OK, WARN = "#9e1a30", "#1d6b38", "#7d5200"
RAIL, RAIL_ON, RAIL_INK = "#2b2830", "#4a4652", "#f3f1f6"  # the dark rail of groups, its chosen square, its glyphs
LIGHT, LIGHT_TEXT, LIGHT_DIM, LIGHT_EDGE = "#d5d2db", "#1d1b21", "#4a4750", "#e3e0e8"  # the Look page: one step lighter
SPACE_XS, SPACE_SM, SPACE_MD, SPACE_LG, SPACE_XL = 4, 8, 12, 16, 24
RADIUS_SM, RADIUS_MD, RADIUS_LG = 4, 8, 12
FONT_NOTE, FONT_BODY, FONT_TITLE = 9, 10, 22
PRESS, TRANSITION, ENTER, EXIT = 80, 170, 210, 130


# ---------------------------------------------------------------- the greys follow the drone
# Every grey above carries grade B's violet. With a gold drone that violet meets its opposite and the window turns
# muddy, so the greys take the active drone's hue instead: same lightness (every contrast stays), only the hue moves,
# and a little of the drone's strength comes with it. Strong colours (accent, danger, ok, warn) and white are left alone.
HUE = ACCENT  # the colour whose hue the greys wear now; dialogs.set_accent keeps it
_TINTED: dict[tuple[str, str], str] = {}


def _hsl(hex_colour: str) -> tuple[float, float, float]:
    import colorsys

    r, g, b = (int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h, s, l


def tinted(colour: str, hue_of: str | None = None) -> str:
    """`colour` moved to the hue of `hue_of` (the active drone by default) if it is one of the window's greys."""
    import colorsys

    source = (hue_of or HUE).lower()
    colour = colour.lower()
    key = (colour, source)
    if key in _TINTED:
        return _TINTED[key]
    out = colour
    if len(colour) == 7 and colour.startswith("#") and len(source) == 7 and source != ACCENT.lower():  # the default: grade B as it is
        h, s, l = _hsl(colour)
        sh, ss, _ = _hsl(source)
        if 0.01 < s < 0.35 and 225 / 360 <= h <= 320 / 360 and ss > 0.05:  # a violet-tinted grey of grade B
            saturation = min(0.22, s + 0.03 * ss)
            r, g, b = colorsys.hls_to_rgb(sh, l, saturation)
            out = "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))
    _TINTED[key] = out
    return out


def tint_sheet(sheet: str, hue_of: str | None = None) -> str:
    """Every grey written in a style sheet, moved to the drone's hue."""
    import re

    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: tinted(m.group(0), hue_of), sheet)
