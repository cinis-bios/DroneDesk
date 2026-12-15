"""A PNGTuber Remix model (.pngRemix) as a stack of layers that can be flattened and painted.

Only used when importing artwork (scripts/import_avatar.py); DroneDesk itself never
reads .pngRemix files at run time, only the PNG layers this module writes.

How Remix lays things out, as read from the data (checked against a model: the
default pose reassembles into one aligned character):
  * sprites form a tree; saving lists them depth-first, and later siblings are
    painted on top of earlier ones. Every layer image is a full-size canvas.
  * a node has position / rotation / scale / offset. `position` is where its
    pivot is, `offset` shifts the picture (and the node's children) away from
    that pivot, so a layer can be rotated about a pivot without moving.
        world(node) = world(parent) * T(position) * R(rotation) * S(scale) * T(offset)
    and the picture is centred on the origin of that final frame.
  * "flipped_h"/"flipped_v" mirror the PICTURE only (Godot's Sprite2D.flip_h): the offset and the children are
    not mirrored. The pack stores a left strand as a flipped copy of the right one with its own, already negative
    offset; mirroring the whole frame put every such copy back on the right, on top of the original (J lost her
    left pigtail, every mini character had hair piled on one side).
  * ten saved "states" (the 1-0 toggles in the app) each hold their own
    visibility and pose per sprite.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from .godotvar import load_store_var

MAX_FILE = 200 * 1024 * 1024


class RemixError(ValueError):
    pass


@dataclass
class Layer:
    """One drawable picture, in paint order."""

    order: int
    path: str  # "10.-FACE/2.-EYES/6.-EYES_NORMAL"
    image_id: int
    world: QTransform
    hframes: int = 1
    vframes: int = 1
    frame: int = 0
    tint: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    flip_h: bool = False  # mirror the picture in place
    flip_v: bool = False


@dataclass
class Node:
    id: float
    parent: float
    name: str
    image_id: int
    kind: str
    states: list[dict]
    flip_h: bool = False
    flip_v: bool = False
    children: list["Node"] = field(default_factory=list)
    path: str = ""
    order: int = 0


def _vec(value, default=(0.0, 0.0)) -> tuple[float, float]:
    try:
        return float(value[0]), float(value[1])
    except (TypeError, IndexError, ValueError):
        return default


class Model:
    def __init__(self, raw: dict) -> None:
        try:
            self.version = str(raw["version"])
            sprites = raw["sprites_array"]
            self.images = {int(im["id"]): im for im in raw["image_manager_data"] if im.get("runtime_texture")}
        except (KeyError, TypeError) as error:
            raise RemixError(f"this does not look like a PNGTuber Remix model ({error})") from error
        self.settings = raw.get("settings_dict", {})
        nodes = {}
        for s in sprites:
            nodes[s["sprite_id"]] = Node(
                id=s["sprite_id"], parent=s["parent_id"], name=str(s["sprite_name"]), image_id=int(s.get("image_id") or 0),
                kind=str(s.get("sprite_type", "")), states=s["states"],
                flip_h=bool(s.get("flipped_h")), flip_v=bool(s.get("flipped_v")),
            )
        self.by_id = nodes
        self.roots: list[Node] = []
        for node in nodes.values():
            parent = nodes.get(node.parent)
            (parent.children if parent else self.roots).append(node)
        self.order: list[Node] = []
        self._number(self.roots, "")

    @classmethod
    def load(cls, path: str | Path) -> "Model":
        path = Path(path)
        if path.stat().st_size > MAX_FILE:
            raise RemixError("file is too large to be a character model")
        return cls(load_store_var(path.read_bytes()))

    # ------------------------------------------------------------ structure

    def _number(self, nodes: list[Node], prefix: str) -> None:
        for node in nodes:
            node.path = f"{prefix}{node.name}"
            node.order = len(self.order)
            self.order.append(node)
            self._number(node.children, node.path + "/")

    def find(self, path: str) -> Node:
        for node in self.order:
            if node.path == path:
                return node
        raise RemixError(f"no layer {path!r}")

    def subtree_orders(self, path: str) -> tuple[int, int]:
        """(first, last) paint order of a node and everything below it."""
        node = self.find(path)
        last = node.order
        stack = list(node.children)
        while stack:
            child = stack.pop()
            last = max(last, child.order)
            stack.extend(child.children)
        return node.order, last

    def image(self, image_id: int) -> QImage:
        entry = self.images.get(image_id)
        if entry is None:
            raise RemixError(f"missing picture {image_id}")
        image = QImage.fromData(bytes(entry["runtime_texture"]), "PNG")
        if image.isNull():
            raise RemixError(f"picture {entry.get('image_name')!r} is not a readable PNG")
        return image.convertToFormat(QImage.Format_ARGB32_Premultiplied)

    # ------------------------------------------------------------ flattening

    def layers(self, state: int, visible: dict[str, bool] | None = None) -> list[Layer]:
        """Visible pictures in paint order for saved state `state` (0-9).

        `visible` overrides a sprite's flag by its path; a hidden folder hides everything inside it.
        """
        visible = visible or {}
        out: list[Layer] = []

        def walk(node: Node, parent_world: QTransform) -> None:
            st = node.states[state]
            world = self._world(parent_world, node, st)
            if not visible.get(node.path, bool(st.get("visible"))):
                return
            if node.image_id and node.image_id in self.images:
                out.append(self._layer(node, st, world))
            for child in node.children:
                walk(child, world)

        for root in self.roots:
            walk(root, QTransform())
        return out

    def layer(self, state: int, path: str, frame: int | None = None, frames: int | None = None) -> Layer:
        """One sprite on its own, placed where it sits in the model, whether or not it is shown.

        `frames` cuts a horizontal strip into that many equal frames and `frame` picks one (the
        mouth sheets are saved this way).
        """
        node = self.find(path)
        chain, cursor = [], node
        while cursor is not None:
            chain.append(cursor)
            cursor = self.by_id.get(cursor.parent)
        world = QTransform()
        for item in reversed(chain):
            world = self._world(world, item, item.states[state])
        if not node.image_id or node.image_id not in self.images:
            raise RemixError(f"layer {path!r} has no picture")
        out = self._layer(node, node.states[state], world)
        if frames:
            out.hframes, out.vframes, out.frame = frames, 1, frame or 0
        return out

    def _chain(self, node: Node) -> list[Node]:
        chain, cursor = [], node
        while cursor is not None:
            chain.append(cursor)
            cursor = self.by_id.get(cursor.parent)
        return chain  # the node first, its root last

    def pivot(self, state: int, path: str) -> tuple[float, float]:
        """Where a sprite's pivot is in the model (the point Remix swings it around): its `position` in its parent."""
        node = self.find(path)
        world = QTransform()
        for item in reversed(self._chain(node)[1:]):
            world = self._world(world, item, item.states[state])
        x, y = _vec(node.states[state].get("position"))
        point = world.map(QPointF(x, y))
        return point.x(), point.y()

    def shown_in(self, path: str) -> int | None:
        """The first saved state in which this sprite and every folder above it is visible; None: never."""
        chain = self._chain(self.find(path))
        for state in range(len(chain[0].states)):
            if all(bool(item.states[state].get("visible")) for item in chain):
                return state
        return None

    def pictures_under(self, path: str) -> list[Node]:
        """The sprite itself and everything below it that has a picture, in paint order."""
        first, last = self.subtree_orders(path)
        return [n for n in self.order[first:last + 1] if n.image_id and n.image_id in self.images]

    @staticmethod
    def _world(parent_world: QTransform, node: Node, st: dict) -> QTransform:
        x, y = _vec(st.get("position"))
        ox, oy = _vec(st.get("offset"))
        sx, sy = _vec(st.get("scale"), (1.0, 1.0))
        world = QTransform(parent_world)
        world.translate(x, y)
        world.rotateRadians(float(st.get("rotation") or 0.0))
        world.scale(sx, sy)
        world.translate(ox, oy)
        return world

    @staticmethod
    def _layer(node: Node, st: dict, world: QTransform) -> Layer:
        tint = st.get("colored") or (1.0, 1.0, 1.0, 1.0)
        return Layer(node.order, node.path, node.image_id, world,
                     hframes=int(st.get("hframes") or 1), vframes=int(st.get("vframes") or 1),
                     frame=int(st.get("frame") or 0), tint=tuple(float(c) for c in tint),
                     flip_h=node.flip_h != bool(st.get("flip_h")), flip_v=node.flip_v != bool(st.get("flip_v")))

    # -------------------------------------------------------------- painting

    def paint(self, layers: list[Layer], rect: QRectF, scale: float = 1.0) -> QImage:
        """Draw layers onto a transparent image covering `rect` (model coordinates)."""
        width, height = max(1, math.ceil(rect.width() * scale)), max(1, math.ceil(rect.height() * scale))
        canvas = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(scale, scale)
        painter.translate(-rect.left(), -rect.top())
        cache: dict[int, QImage] = {}
        for layer in layers:
            image = cache.get(layer.image_id) or cache.setdefault(layer.image_id, self.image(layer.image_id))
            painter.save()
            painter.setTransform(layer.world * painter.transform())
            if layer.flip_h or layer.flip_v:
                painter.scale(-1.0 if layer.flip_h else 1.0, -1.0 if layer.flip_v else 1.0)
            fw, fh = image.width() / layer.hframes, image.height() / layer.vframes
            col, row = layer.frame % layer.hframes, layer.frame // layer.hframes
            source = QRectF(col * fw, row * fh, fw, fh)
            painter.setOpacity(max(0.0, min(1.0, layer.tint[3])))
            painter.drawImage(QRectF(-fw / 2, -fh / 2, fw, fh), image, source)
            painter.restore()
        painter.end()
        return canvas
