"""The same file in several places: attachments are stored by their SHA-256, so equal content means an equal hash.

A file in several conversations often means it was forwarded; the earliest occurrence shows who had it first (as far
as the evidence goes: an earlier copy may be in a conversation that was not exported). Small files are mostly
stickers and icons, so the list can hide them. The stored HTML original of an e-mail is never counted.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from .media import media_kind
from .notes import _final_person

SMALL = 10 * 1024


@dataclass
class Occurrence:
    attachment_id: int
    message_id: int
    ts: int
    direction: str
    sender: str
    conversation: str
    platform: str
    is_group: bool
    person_id: int | None
    person: str
    name: str


@dataclass
class DuplicateGroup:
    sha256: str
    name: str
    mime: str
    size: int | None
    kind: str
    count: int                 # attachments with this content
    conversations: int
    persons: int
    first: Occurrence
    names: list[str] = field(default_factory=list)


@dataclass
class DuplicatePage:
    total: int
    counts: dict[str, int]     # per kind, under the other filters
    items: list[DuplicateGroup]


_OCCURRENCE = """
    SELECT a.id AS attachment_id, a.blob_sha256 AS sha, a.name, a.mime, a.size, m.id AS message_id, m.ts, m.direction,
           COALESCE(m.sender, '') AS sender, COALESCE(m.conversation, '') AS conversation, m.conversation_id,
           c.platform, c.is_group,
           COALESCE(m.person_id, (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id ORDER BY mp.rowid LIMIT 1)) AS person_id
    FROM attachment a JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
"""


def _person_of(db: sqlite3.Connection, cache: dict, person_id: int | None) -> tuple[int | None, str]:
    if person_id not in cache:
        cache[person_id] = _final_person(db, person_id)
    return cache[person_id]


def _make(db: sqlite3.Connection, row: sqlite3.Row, cache: dict) -> Occurrence:
    pid, name = _person_of(db, cache, row["person_id"])
    return Occurrence(attachment_id=row["attachment_id"], message_id=row["message_id"], ts=row["ts"], direction=row["direction"],
                      sender=row["sender"], conversation=row["conversation"], platform=row["platform"], is_group=bool(row["is_group"]),
                      person_id=pid, person=name, name=row["name"])


def duplicate_groups(db: sqlite3.Connection, *, kind: str | None = None, min_conversations: int = 1, hide_small: bool = True,
                     person_id: int | None = None, offset: int = 0, limit: int = 50) -> DuplicatePage:
    """Files present more than once, the ones spread over the most conversations first."""
    rows = db.execute(_OCCURRENCE + """
        WHERE a.blob_sha256 IN (SELECT blob_sha256 FROM attachment WHERE blob_sha256 IS NOT NULL AND name <> 'eredeti.html'
                                GROUP BY blob_sha256 HAVING COUNT(*) > 1)
          AND a.name <> 'eredeti.html'
        ORDER BY a.blob_sha256, m.ts, m.id""").fetchall()
    cache: dict = {}
    groups: list[DuplicateGroup] = []
    current: list[sqlite3.Row] = []

    def close(group_rows: list[sqlite3.Row]) -> None:
        if not group_rows:
            return
        first = group_rows[0]
        persons = {_person_of(db, cache, r["person_id"])[0] for r in group_rows}
        if person_id is not None and person_id not in persons:
            return
        names = list(dict.fromkeys(r["name"] for r in group_rows if r["name"]))
        size = max((r["size"] for r in group_rows if r["size"] is not None), default=None)
        groups.append(DuplicateGroup(
            sha256=first["sha"], name=names[0] if names else "", mime=first["mime"], size=size,
            kind=media_kind(first["mime"], names[0] if names else first["name"]), count=len(group_rows),
            conversations=len({r["conversation_id"] for r in group_rows}), persons=len(persons - {None}),
            first=_make(db, first, cache), names=names[:5]))

    for row in rows:
        if current and row["sha"] != current[0]["sha"]:
            close(current)
            current = []
        current.append(row)
    close(current)

    groups = [g for g in groups if g.conversations >= min_conversations and not (hide_small and (g.size or 0) < SMALL)]
    counts: dict[str, int] = {}
    for g in groups:
        counts[g.kind] = counts.get(g.kind, 0) + 1
    shown = [g for g in groups if kind is None or g.kind == kind]
    shown.sort(key=lambda g: (-g.conversations, -g.count, g.first.ts))
    return DuplicatePage(total=len(shown), counts=counts, items=shown[offset:offset + limit])


def occurrences(db: sqlite3.Connection, sha256: str) -> list[Occurrence]:
    """Every place a file appears, in time order."""
    cache: dict = {}
    return [_make(db, r, cache) for r in db.execute(
        _OCCURRENCE + " WHERE a.blob_sha256 = ? AND a.name <> 'eredeti.html' ORDER BY m.ts, m.id", (sha256,))]


def copies(db: sqlite3.Connection, sha256: str) -> int:
    return db.execute("SELECT COUNT(*) FROM attachment WHERE blob_sha256 = ? AND name <> 'eredeti.html'", (sha256,)).fetchone()[0]
