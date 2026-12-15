"""Where the avatar window goes when its picture changes size."""

from __future__ import annotations


def anchored(anchor: tuple[int, int], size: tuple[int, int], area: tuple[int, int, int, int]) -> tuple[int, int]:
    """Top-left corner of a window of `size` whose bottom centre stays at `anchor`, kept whole inside `area`.

    Every drone has a window of her own size, so keeping the saved top-left corner would move her when she is
    swapped; the bottom centre (the desk) is what the user put somewhere. `area` is (left, top, right, bottom) the
    way Qt gives an available geometry: right and bottom are the last pixel."""
    w, h = size
    left, top, right, bottom = area
    x = max(left, min(anchor[0] - w // 2, right - w + 1))
    y = max(top, min(anchor[1] - h + 1, bottom - h + 1))
    return x, y


MARGIN = 12  # between the avatar and the sides of the screen, in a corner; down, her desk stands right on the taskbar
OLD_MARGIN = 24  # on every side, before: she hung in the air above the taskbar
SNAP = 14  # let go of this near to a corner, she takes it: small, so that she can also stand right beside it
CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")
Area = tuple[int, int, int, int]  # left, top, right, bottom: the last pixels, as Qt gives them


def standing(full: Area, usable: Area, below: int) -> Area:
    """Where the avatar's window may be on a screen: `usable` of it, and as much of the taskbar as the room under her
    desk (`below`, for a tail) takes. So the desk stands on the taskbar and the tail hangs in front of it."""
    return usable[0], usable[1], usable[2], max(usable[3], min(full[3], usable[3] + below))


def reach(full: Area, size: tuple[int, int]) -> Area:
    """Where the user may put her: anywhere on the monitor `full`, the taskbar too, and up to half of her over its edge."""
    (left, top, right, bottom), (w, h) = full, size
    return left - w // 2, top - h // 2, right + w - w // 2 - 1, bottom + h - h // 2 - 1  # her middle stays on it


def clamped(pos: tuple[int, int], size: tuple[int, int], area: Area) -> tuple[int, int]:
    """`pos` moved so that a window of `size` is whole inside `area` (its top-left corner wins if it is too big)."""
    (x, y), (w, h), (left, top, right, bottom) = pos, size, area
    return max(left, min(x, right - w + 1)), max(top, min(y, bottom - h + 1))


def corner(name: str, size: tuple[int, int], area: Area) -> tuple[int, int]:
    """Where a window of `size` stands in a corner of `area`."""
    (w, h), (left, top, right, bottom) = size, area
    x = left + MARGIN if name.endswith("left") else right - w - MARGIN
    y = top + MARGIN if name.startswith("top") else bottom - h + 1
    return clamped((x, y), size, area)


def corner_at(pos: tuple[int, int], size: tuple[int, int], area: Area, reach: int = 2) -> str:
    """The corner this place is (within `reach` pixels each way), or ""."""
    for name in CORNERS:
        x, y = corner(name, size, area)
        if abs(pos[0] - x) <= reach and abs(pos[1] - y) <= reach:
            return name
    return ""


def old_corner_at(pos: tuple[int, int], size: tuple[int, int], area: Area) -> str:
    """The corner a place saved by an earlier version was: those stood OLD_MARGIN away from every edge."""
    (w, h), (left, top, right, bottom) = size, area
    for name in CORNERS:
        x = left + OLD_MARGIN if name.endswith("left") else right - w - OLD_MARGIN
        y = top + OLD_MARGIN if name.startswith("top") else bottom - h - OLD_MARGIN
        if abs(pos[0] - x) <= 2 and abs(pos[1] - y) <= 2:
            return name
    return ""


def area_for(pos: tuple[int, int], size: tuple[int, int], areas: list[Area]) -> int:
    """The index of the screen a window belongs to: the one under its middle, or else the nearest."""
    cx, cy = pos[0] + size[0] / 2, pos[1] + size[1] / 2

    def distance(area: Area) -> float:
        left, top, right, bottom = area
        return max(left - cx, 0, cx - right) ** 2 + max(top - cy, 0, cy - bottom) ** 2

    return min(range(len(areas)), key=lambda i: distance(areas[i]))


def next_to(her: Area, size: tuple[int, int], area: Area, gap: int = 4) -> tuple[int, int]:
    """Top-left corner of the player beside the avatar's window `her`, never on top of her: on her left, else on her
    right, else above her. Its bottom is at the bottom given in `her`."""
    (left, top, right, bottom), (w, h) = her, size
    y = bottom - h
    if left - gap - w >= area[0]:
        x = left - gap - w
    elif right + gap + w <= area[2]:
        x = right + gap
    elif top - gap - h >= area[1]:
        x, y = (left + right) // 2 - w // 2, top - gap - h
    else:
        x = left - gap - w
    return clamped((x, y), size, area)


def beside(anchor: Area, size: tuple[int, int], area: Area, gap: int = 8) -> tuple[int, int]:
    """Top-left corner of a popup next to `anchor` (the tray icon, a click), whole inside `area`: above it when there is
    room, else below; centred on it and pushed in from the sides. Works for a taskbar on any edge."""
    w, h = size
    x = (anchor[0] + anchor[2]) // 2 - w // 2
    y = min(anchor[1], area[3] + 1) - h - gap
    if y < area[1]:
        y = max(anchor[3], area[1]) + gap
    inner = (area[0] + gap, area[1] + gap, area[2] - gap, area[3] - gap)
    return clamped((x, y), size, inner)
