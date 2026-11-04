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
