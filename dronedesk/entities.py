"""Entity resolution: known names (artists, songs, apps, sites) and the spellings the recogniser gives them.

A recogniser that has never heard of "Astra" writes "эйстра" (GigaAM, Whisper: both, on the user's voice). No
model can know that this is the artist the user means, but DroneDesk can: the user (and this file) names the entities
that matter, with the spellings seen so far, and this stage maps what was heard onto the canonical Latin name,
using the context of the command ("поставь музыку ..." asks for music, so only music entities are considered).

Deliberately conservative:

* only names in the store are ever produced; nothing is transliterated, an unknown Cyrillic word stays as it is;
* an alias is replaced only as whole words and only when its kind fits the slot of the command;
* a sound-alike match (consonant skeleton of the Russian spelling against the Latin name) is accepted only in the
  music slots, only for a whole query, and only when one entity is clearly the best; with two plausible
  entities the result is "ambiguous" and the caller asks instead of guessing;
* a Russian word that merely resembles an alias in another context ("найди астра цветок") is left alone.

The store is data, not code: `entities.json` in the DroneDesk data folder extends or overrides the built-in seed
(`{"entities": [{"name": "Astra", "kind": "artist", "aliases": ["эйстра"]}]}`). Nothing here reads or writes audio
or transcripts; the file holds names only.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .commands.normalize import normalize
from .latinize import sound_of_latin, sound_of_russian

log = logging.getLogger("dronedesk.entities")

MIN_SOUND = 0.9  # skeleton similarity for a sound-alike match
MARGIN = 0.05  # the best entity must beat the next one by this much, else the answer is "ambiguous"
MIN_LETTERS = 4  # shorter words are never matched by sound

# What each command slot may contain.
MUSIC = frozenset({"artist", "song"})
SLOTS: dict[str, tuple[frozenset[str], bool]] = {
    # tool -> (kinds allowed, sound-alike matching allowed)
    "music.play": (MUSIC, True),
    "web.youtube": (MUSIC | {"video"}, True),
    "web.search": (MUSIC | {"video", "app", "site"}, False),
}


@dataclass(frozen=True)
class Entity:
    name: str  # canonical, Latin where the real name is
    kind: str  # artist | song | video | app | site
    aliases: tuple[str, ...] = ()  # spellings the recogniser has produced, Cyrillic or Latin


@dataclass
class Resolution:
    status: str  # "exact" | "sound" | "ambiguous" | "none"
    query: str  # the query to use: canonical when resolved, otherwise the one given
    entity: Entity | None = None
    candidates: tuple[Entity, ...] = field(default_factory=tuple)


# Names the user has asked for or tried so far (SPEECH_HANDOFF.md); the user's own file adds to them.
SEED: tuple[Entity, ...] = (
    Entity("Astra", "artist", ("эйстра", "астра", "эстра", "эсра", "estra")),
    Entity("Imagine Dragons", "artist", ("имэджин драгонс", "имаджин драгонс", "имэджин дрэгонс", "имэджин драгенс", "иэджин драгонс")),
    Entity("Linkin Park", "artist", ("линкин парк",)),
    Entity("Eminem", "artist", ("эминем",)),
    Entity("Believer", "song", ("беливер",)),
    Entity("Lose Yourself", "song", ("лус юрселф", "лу ерсел", "лус юрсэл")),
)


def _words(text: str) -> list[str]:
    return normalize(text).split()


class EntityStore:
    def __init__(self, path: Path | None = None, seed: tuple[Entity, ...] = SEED) -> None:
        self.path = path
        self._seed = seed
        self._mtime = -1.0
        self._library: tuple[Entity, ...] = ()  # artists of the user's music folders (set_library): this run only
        self.entities: list[Entity] = list(seed)
        self._reload()

    # ------------------------------------------------------------------ data

    def _reload(self) -> None:
        """Pick up the user's file, again whenever it changes (editing it needs no restart)."""
        if self.path is None:
            return
        try:
            mtime = self.path.stat().st_mtime if self.path.exists() else 0.0
        except OSError:
            return
        if mtime == self._mtime:
            return
        self._mtime = mtime
        merged = {e.name.lower(): e for e in self._library}
        merged.update({e.name.lower(): e for e in self._seed})  # a seeded name keeps its spellings
        if mtime:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for item in raw.get("entities", []):
                    entity = Entity(str(item["name"]), str(item.get("kind", "artist")), tuple(str(a) for a in item.get("aliases", [])))
                    old = merged.get(entity.name.lower())
                    if old is not None:  # the user's aliases extend the seed's
                        entity = Entity(entity.name, entity.kind, tuple(dict.fromkeys(old.aliases + entity.aliases)))
                    merged[entity.name.lower()] = entity
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                log.error("entities file unreadable (%s); using the built-in names", error)
        self.entities = list(merged.values())

    def set_library(self, artists: list[str]) -> None:
        """The artists of the user's own music folders become known names: "включи эй джей диспирито" can then be
        matched by sound to "AJ DiSpirito" like a seeded name. Kept in memory only; the user's file is not touched and
        still wins (its spellings extend the name)."""
        self._library = tuple(Entity(name, "artist") for name in artists if name.strip())
        self._mtime = -1.0
        self._reload()

    def add(self, name: str, kind: str, alias: str) -> None:
        """Remember one more spelling of an entity (written to the user's file; names only)."""
        if self.path is None:
            return
        data: dict = {"entities": []}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        items = data.setdefault("entities", [])
        item = next((i for i in items if i.get("name", "").lower() == name.lower()), None)
        if item is None:
            item = {"name": name, "kind": kind, "aliases": []}
            items.append(item)
        if alias not in item["aliases"]:
            item["aliases"].append(alias)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self._mtime = -1.0
        self._reload()

    # --------------------------------------------------------------- lookup

    def resolve(self, query: str, tool: str) -> Resolution:
        """Resolve the query of a command that goes to `tool` ("music.play", "web.youtube", "web.search")."""
        slot = SLOTS.get(tool)
        words = _words(query)
        if slot is None or not words:
            return Resolution("none", query)
        self._reload()
        kinds, by_sound = slot
        pool = [e for e in self.entities if e.kind in kinds]

        # 1. exact: whole words of the query equal a known spelling (or the canonical name itself); left to right,
        #    the longest spelling first, so "имэджин драгонс believer" gives both names
        out, i, replaced, entity = [], 0, False, None
        while i < len(words):
            for size in range(len(words) - i, 0, -1):
                span = " ".join(words[i:i + size])
                hits = [e for e in pool if span == e.name.lower() or span in (_norm_alias(a) for a in e.aliases)]
                if len({e.name for e in hits}) > 1:
                    return Resolution("ambiguous", query, None, tuple({e.name: e for e in hits}.values()))
                if hits:
                    entity = hits[0]
                    out.append(entity.name)
                    i += size
                    replaced = True
                    break
            else:
                out.append(words[i])
                i += 1
        if replaced:
            return Resolution("exact", " ".join(out), entity, (entity,))

        # 2. sound-alike, music slots only, whole query only, Russian letters only
        heard = sound_of_russian(query)
        if by_sound and not re.search("[a-zA-Z]", query) and len(re.sub(r"[^а-яё]", "", query.lower())) >= MIN_LETTERS and heard:
            scored = []
            for entity in pool:
                written = sound_of_latin(entity.name)
                if written and 0.9 <= len(written) / len(heard) <= 1.15:
                    scored.append((difflib.SequenceMatcher(None, heard, written).ratio(), entity))
            scored = sorted((s for s in scored if s[0] >= MIN_SOUND), key=lambda s: -s[0])
            if len(scored) == 1 or (len(scored) > 1 and scored[0][0] - scored[1][0] >= MARGIN):
                return Resolution("sound", scored[0][1].name, scored[0][1], (scored[0][1],))
            if len(scored) > 1:
                return Resolution("ambiguous", query, None, tuple(e for _s, e in scored))
        return Resolution("none", query)

    def knows(self, query: str) -> bool:
        """Is this (whole) query a known name or spelling, in any slot? Lets "поставь имэджин драгонс" mean music."""
        self._reload()
        text = " ".join(_words(query))
        return any(text == e.name.lower() or text in (_norm_alias(a) for a in e.aliases) for e in self.entities if e.kind in MUSIC)


def _norm_alias(alias: str) -> str:
    return " ".join(_words(alias))
