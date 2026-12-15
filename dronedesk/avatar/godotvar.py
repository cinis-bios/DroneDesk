"""Reader for Godot 4 binary Variants (what FileAccess.store_var writes), enough for PNGTuber Remix saves.

The files come from outside, so this is parsing only: nothing in them is ever
executed, evaluated or imported. Every read is bounds-checked, container sizes
are validated against the bytes that remain, nesting depth is capped, and an
unknown type raises instead of being guessed at.
"""

from __future__ import annotations

import struct

MAX_DEPTH = 48


class VariantError(ValueError):
    pass


class Vec(tuple):
    """A Vector2/3/4, Rect2, Transform2D or Color: just the floats."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.d, self.p = data, 0

    def left(self) -> int:
        return len(self.d) - self.p

    def take(self, n: int) -> bytes:
        if n < 0 or n > self.left():
            raise VariantError(f"read of {n} bytes past the end (at {self.p} of {len(self.d)})")
        chunk = self.d[self.p:self.p + n]
        self.p += n
        return chunk

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def f32(self) -> float:
        return struct.unpack("<f", self.take(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self.take(8))[0]

    def pad(self, n: int) -> None:
        if n % 4:
            self.take(4 - n % 4)

    def string(self) -> str:
        n = self.u32()
        text = self.take(n).decode("utf-8", "replace")
        self.pad(n)
        return text

    def count(self, min_item: int) -> int:
        n = self.u32() & 0x7FFFFFFF
        if n * min_item > self.left():
            raise VariantError(f"container of {n} items cannot fit in the {self.left()} bytes left")
        return n


def _decode(r: _Reader, depth: int):
    if depth > MAX_DEPTH:
        raise VariantError("nesting too deep")
    header = r.u32()
    kind, flags = header & 0xFF, header >> 16
    if kind == 0:
        return None
    if kind == 1:
        return bool(r.u32())
    if kind == 2:
        return r.i64() if flags & 1 else r.i32()
    if kind == 3:
        return r.f64() if flags & 1 else r.f32()
    if kind in (4, 21):
        return r.string()
    if kind == 5:
        return Vec((r.f32(), r.f32()))
    if kind == 6:
        return Vec((r.i32(), r.i32()))
    if kind == 7:
        return Vec(r.f32() for _ in range(4))
    if kind == 8:
        return Vec(r.i32() for _ in range(4))
    if kind == 9:
        return Vec(r.f32() for _ in range(3))
    if kind == 10:
        return Vec(r.i32() for _ in range(3))
    if kind == 11:
        return Vec(r.f32() for _ in range(6))
    if kind in (12, 14, 15, 20):
        return Vec(r.f32() for _ in range(4))
    if kind == 13:
        return Vec(r.i32() for _ in range(4))
    if kind == 24:  # Object: Remix stores input events this way; keep the properties, run nothing
        if flags & 1:
            return ("object-id", r.i64())
        name = r.string()
        if not name:
            return None
        out = {"__class__": name}
        for _ in range(r.count(8)):
            key = r.string()
            out[key] = _decode(r, depth + 1)
        return out
    if kind == 27:
        out = {}
        for _ in range(r.count(8)):
            key = _decode(r, depth + 1)
            out[key] = _decode(r, depth + 1)
        return out
    if kind == 28:
        return [_decode(r, depth + 1) for _ in range(r.count(4))]
    if kind == 29:
        n = r.u32()
        data = r.take(n)
        r.pad(n)
        return data
    if kind == 30:
        return [r.i32() for _ in range(r.count(4))]
    if kind == 31:
        return [r.i64() for _ in range(r.count(8))]
    if kind == 32:
        return [r.f32() for _ in range(r.count(4))]
    if kind == 33:
        return [r.f64() for _ in range(r.count(8))]
    if kind == 34:
        return [r.string() for _ in range(r.count(4))]
    if kind == 35:
        return [Vec((r.f32(), r.f32())) for _ in range(r.count(8))]
    if kind == 36:
        return [Vec(r.f32() for _ in range(3)) for _ in range(r.count(12))]
    if kind == 37:
        return [Vec(r.f32() for _ in range(4)) for _ in range(r.count(16))]
    raise VariantError(f"unsupported variant type {kind} at byte {r.p}")


def load_store_var(data: bytes):
    """FileAccess.store_var: a uint32 byte length, then one encoded variant."""
    r = _Reader(data)
    length = r.u32()
    if length != len(data) - 4:
        raise VariantError(f"length prefix {length} does not match the file ({len(data) - 4} bytes follow)")
    value = _decode(r, 0)
    if r.left():
        raise VariantError(f"{r.left()} unexpected trailing bytes")
    return value
