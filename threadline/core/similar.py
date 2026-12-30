"""Similar images: the same picture resized, recompressed, slightly cropped or brightened – not byte-identical, so the
SHA-256 does not pair them (see duplicates.py for identical files).

Each image gets a 64-bit difference hash (dHash): the picture shrunk to 9×8 grey pixels, one bit per neighbouring pair
(is the left one brighter?). Two images whose hashes differ in only a few bits look alike. The hash is computed by the
program's own window (the browser engine decodes every usual format; no image library is needed here) and sent to the
server, which keeps it in <case>/cache/kephash.json – derived data, not evidence: it can be deleted and recomputed.

The hash only sees the grey structure, so the same layout in other colours (a recoloured wallpaper) would match; the
window also sends the picture's average colour ("<hash>:<rrggbb>"), and by default two images pair only if that is close
too. Images with almost no detail (a flat colour, a tiny sticker) hash to nearly the same value and would all "match"; the
window marks them as flat and they are left out. A match is a lead to look at, never proof that two images are the same.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .media import media_kind
from .notes import _final_person

MAX_DISTANCE = 12
MIN_SIZE = 10 * 1024                       # smaller files are mostly stickers and icons
CACHE = "cache/kephash.json"
_HEX = set("0123456789abcdef")


COLOUR_DISTANCE = 0.05                     # in chromaticity (r, g, b) / (r + g + b): the hue, not the brightness
DARK = 30                                  # r + g + b below this: too dark to have a hue; colour does not decide


def _valid_hash(value: str) -> bool:
    if value in ("flat", "error"):
        return True
    bits, _, colour = value.partition(":")
    return len(bits) == 16 and set(bits) <= _HEX and (colour == "" or (len(colour) == 6 and set(colour) <= _HEX))


def _colour(value: str) -> tuple[float, float, float] | None:
    """The average colour's hue as chromaticity (brightening or cropping a copy hardly moves it); None when unknown or too dark."""
    colour = value.partition(":")[2]
    if not colour:
        return None
    r, g, b = int(colour[0:2], 16), int(colour[2:4], 16), int(colour[4:6], 16)
    total = r + g + b
    return (r / total, g / total, b / total) if total >= DARK else None


class HashStore:
    """sha256 of the image file -> its dHash (16 hex digits), "flat" or "error"."""

    def __init__(self, root: Path) -> None:
        self.path = root / CACHE
        self._data: dict[str, str] | None = None

    def load(self) -> dict[str, str]:
        if self._data is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and _valid_hash(v)}
            except (OSError, ValueError):
                self._data = {}
        return self._data

    def add(self, items: dict[str, str]) -> int:
        data = self.load()
        added = 0
        for sha, value in items.items():
            if len(sha) == 64 and set(sha) <= _HEX and _valid_hash(value) and data.get(sha) != value:
                data[sha] = value
                added += 1
        if added:
            self.path.parent.mkdir(exist_ok=True)
            partial = self.path.with_suffix(".json.partial")
            partial.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
            os.replace(partial, self.path)
        return added


@dataclass
class Place:
    message_id: int
    ts: int
    sender: str
    direction: str
    platform: str
    conversation: str
    person_id: int | None
    person: str
    name: str


@dataclass
class SimilarImage:
    sha256: str
    hash: str
    size: int | None
    mime: str
    places: list[Place] = field(default_factory=list)


@dataclass
class SimilarGroup:
    images: list[SimilarImage]
    distance: int                          # the largest difference inside the group (bits of 64)
    first_ts: int
    conversations: int
    persons: int


def images_to_hash(db: sqlite3.Connection, store: HashStore, *, hide_small: bool = True) -> list[dict]:
    """Stored images that have no hash yet: {sha256, mime, name}."""
    known = store.load()
    out = []
    seen = set()
    for sha, name, mime, size in db.execute(
            "SELECT blob_sha256, name, mime, size FROM attachment WHERE blob_sha256 IS NOT NULL ORDER BY id"):
        if sha in seen or sha in known:
            continue
        seen.add(sha)
        if media_kind(mime or "", name or "", True) != "image" or (hide_small and size is not None and size < MIN_SIZE):
            continue
        out.append({"sha256": sha, "mime": mime or "", "name": name or ""})
    return out


def _chunks(value: int, parts: int) -> list[int]:
    """The 64 bits cut into `parts` pieces (each tagged with its index, so pieces at different places never meet)."""
    out, bits, start = [], 64, 0
    for i in range(parts):
        width = bits // parts + (1 if i < bits % parts else 0)
        out.append((i << 16) | ((value >> start) & ((1 << width) - 1)))
        start += width
    return out


def similar_groups(db: sqlite3.Connection, store: HashStore, *, max_distance: int = 8, hide_small: bool = True,
                   person_id: int | None = None, same_colour: bool = True) -> tuple[list[SimilarGroup], dict]:
    """Groups of images whose hashes differ in at most `max_distance` bits (any two linked through such pairs)."""
    max_distance = max(0, min(MAX_DISTANCE, max_distance))
    known = store.load()
    rows = db.execute(
        """SELECT a.blob_sha256, a.name, a.mime, a.size, m.id, m.ts, m.sender, m.direction, c.platform, m.conversation,
                  COALESCE(m.person_id, (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id ORDER BY mp.rowid LIMIT 1))
           FROM attachment a JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
           WHERE a.blob_sha256 IS NOT NULL ORDER BY m.ts, m.id""").fetchall()
    images: dict[str, SimilarImage] = {}
    people: dict = {}
    for sha, name, mime, size, mid, ts, sender, direction, platform, conversation, pid in rows:
        value = known.get(sha)
        if not value or value in ("flat", "error"):
            continue
        if hide_small and size is not None and size < MIN_SIZE:
            continue
        if pid not in people:
            people[pid] = _final_person(db, pid)
        image = images.setdefault(sha, SimilarImage(sha, value, size, mime or ""))
        image.places.append(Place(mid, ts, sender or "", direction, platform, conversation or "", *people[pid], name or ""))
    shas = list(images)
    values = [int(images[s].hash[:16], 16) for s in shas]
    colours = [_colour(images[s].hash) for s in shas]

    def colour_ok(a: int, b: int) -> bool:
        ca, cb = colours[a], colours[b]
        return not same_colour or ca is None or cb is None or sum((x - y) ** 2 for x, y in zip(ca, cb)) <= COLOUR_DISTANCE ** 2
    parent = list(range(len(shas)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Pigeonhole: two hashes within d bits agree exactly on at least one of d+1 pieces, so only images sharing a piece
    # are compared – far fewer than all pairs.
    parts = max_distance + 1
    buckets: dict[int, list[int]] = {}
    for i, v in enumerate(values):
        for key in _chunks(v, parts):
            buckets.setdefault(key, []).append(i)
    pairs: dict[tuple[int, int], int] = {}
    for members in buckets.values():
        if len(members) < 2:
            continue
        for x in range(len(members)):
            a = members[x]
            for b in members[x + 1:]:
                if (a, b) in pairs:
                    continue
                d = (values[a] ^ values[b]).bit_count()
                if d <= max_distance and colour_ok(a, b):
                    pairs[(a, b)] = d
                    ra, rb = find(a), find(b)
                    if ra != rb:
                        parent[rb] = ra
    groups: dict[int, list[int]] = {}
    for i in range(len(shas)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        group_images = [images[shas[i]] for i in members]
        if person_id is not None and not any(p.person_id == person_id for img in group_images for p in img.places):
            continue
        group_images.sort(key=lambda img: min(p.ts for p in img.places))
        inside = set(members)
        distance = max((d for (a, b), d in pairs.items() if a in inside and b in inside), default=0)
        places = [p for img in group_images for p in img.places]
        out.append(SimilarGroup(group_images, distance, min(p.ts for p in places), len({(p.platform, p.conversation) for p in places}),
                                len({p.person_id for p in places if p.person_id is not None})))
    out.sort(key=lambda g: (-len(g.images), -g.conversations, g.first_ts))
    stats = {"hashed": sum(1 for v in known.values() if v not in ("flat", "error")), "flat": sum(1 for v in known.values() if v == "flat"),
             "errors": sum(1 for v in known.values() if v == "error"), "missing": len(images_to_hash(db, store, hide_small=hide_small)),
             "groups": len(out)}
    return out, stats
