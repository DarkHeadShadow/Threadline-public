"""Marked messages: the investigator's selection of the messages that matter, across people and conversations.

A mark is the investigator's work, not evidence (like a note). Marking and unmarking go into the audit log with the
message ids, so the selection behind a report can always be traced back.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

from .audit import AuditLog
from .notes import _transaction, resolve_links

MAX_BATCH = 5000


class MarkError(ValueError):
    pass


@dataclass
class MarkedMessage:
    message_id: int
    marked_at: int
    ts: int | None
    sender: str
    snippet: str
    platform: str
    conversation: str
    person_id: int | None     # whose timeline shows it (merges followed)
    person: str
    direction: str


def set_marks(db: sqlite3.Connection, audit: AuditLog, message_ids: list[int], marked: bool, actor: str = "investigator") -> list[int]:
    """Marks or unmarks the messages; returns the ids whose state actually changed (only those are logged)."""
    ids = list(dict.fromkeys(int(i) for i in message_ids))
    if not ids:
        return []
    if len(ids) > MAX_BATCH:
        raise MarkError(f"Egyszerre legfeljebb {MAX_BATCH} üzenet jelölhető.")
    now = int(time.time() * 1000)

    def work() -> list[int]:
        changed: list[int] = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            existing = {r[0] for r in db.execute(f"SELECT id FROM message WHERE id IN ({marks})", chunk)}
            missing = [i for i in chunk if i not in existing]
            if missing:
                raise MarkError(f"Nincs ilyen üzenet: #{missing[0]}")
            already = {r[0] for r in db.execute(f"SELECT message_id FROM message_mark WHERE message_id IN ({marks})", chunk)}
            todo = [i for i in chunk if (i not in already) == marked]
            if marked:
                db.executemany("INSERT INTO message_mark(message_id, created_at) VALUES (?, ?)", [(i, now) for i in todo])
            else:
                db.executemany("DELETE FROM message_mark WHERE message_id = ?", [(i,) for i in todo])
            changed += todo
        return changed

    changed = _transaction(db, work)
    if changed:
        audit.append("message.mark" if marked else "message.unmark", {"messages": changed, "count": len(changed)}, actor)
    return changed


def marked_count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM message_mark").fetchone()[0]


def list_marks(db: sqlite3.Connection) -> list[MarkedMessage]:
    """Every marked message in time order, with what is needed to show it and jump to it."""
    rows = db.execute(
        "SELECT k.message_id, k.created_at, m.direction FROM message_mark k JOIN message m ON m.id = k.message_id ORDER BY m.ts, m.id").fetchall()
    context = resolve_links(db, [r["message_id"] for r in rows])
    out = []
    for r in rows:
        c = context[r["message_id"]]
        out.append(MarkedMessage(message_id=r["message_id"], marked_at=r["created_at"], ts=c.ts, sender=c.sender, snippet=c.snippet,
                                 platform=c.platform, conversation=c.conversation, person_id=c.person_id, person=c.person,
                                 direction=r["direction"]))
    return out
