"""Investigator notes on messages and persons (schema 0010).

Notes are work product, not evidence: they are stored apart from the imported data, every save is kept as a revision,
and each change goes into the hash-chained audit log with the SHA-256 of the text. A deleted note is hidden, not erased.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from dataclasses import dataclass, field

from .audit import AuditLog

MAX_LENGTH = 20_000
# A link to a message inside a note's text: [[üzenet:123]] (also accepted: [[msg:123]]).
LINK = re.compile(r"\[\[(?:üzenet|uzenet|msg):(\d+)\]\]", re.IGNORECASE)


def link_ids(body: str) -> list[int]:
    """The linked message ids, in order of first appearance."""
    return list(dict.fromkeys(int(m) for m in LINK.findall(body)))


def split_links(body: str) -> list[str | int]:
    """The text cut at the links: plain pieces are str, links are the message id (int)."""
    parts: list[str | int] = []
    last = 0
    for m in LINK.finditer(body):
        if m.start() > last:
            parts.append(body[last:m.start()])
        parts.append(int(m.group(1)))
        last = m.end()
    if last < len(body):
        parts.append(body[last:])
    return parts


class NoteError(ValueError):
    pass


@dataclass
class NoteLink:
    """What a linked message is, so the link can show it and jump to it."""
    message_id: int
    exists: bool = True
    ts: int | None = None
    sender: str = ""
    snippet: str = ""
    platform: str = ""
    conversation: str = ""
    person_id: int | None = None      # whose timeline the message is on (merges followed)
    person: str = ""


@dataclass
class Note:
    id: int
    message_id: int | None
    person_id: int | None
    body: str
    created_at: int
    updated_at: int
    revisions: int
    # context for lists: who the note is about and, for a message note, what the message is
    person: str = ""
    message_ts: int | None = None
    message_sender: str = ""
    message_snippet: str = ""
    platform: str = ""
    about_person_id: int | None = None   # the person whose timeline the note belongs to (a message note: the message's person)
    links: list[NoteLink] = field(default_factory=list)
    # in a person's list: "person" (about the person), "message" (on one of the person's messages) or "link" (only
    # links to one of them, e.g. a general note); empty elsewhere
    relation: str = ""


@dataclass
class Revision:
    revision: int
    action: str
    body: str
    ts: int
    sha256: str


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean(body: str) -> str:
    body = body.replace("\r\n", "\n").strip()
    if not body:
        raise NoteError("A jegyzet nem lehet üres.")
    if len(body) > MAX_LENGTH:
        raise NoteError(f"A jegyzet legfeljebb {MAX_LENGTH} karakter lehet.")
    return body


def _transaction(db: sqlite3.Connection, work):
    db.execute("BEGIN IMMEDIATE")
    try:
        result = work()
        db.execute("COMMIT")
        return result
    except BaseException:
        db.execute("ROLLBACK")
        raise


def _live(db: sqlite3.Connection, note_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM note WHERE id = ?", (note_id,)).fetchone()
    if row is None or row["deleted_at"] is not None:
        raise NoteError("Nincs ilyen jegyzet (vagy már törölték).")
    return row


def create_note(db: sqlite3.Connection, audit: AuditLog, body: str, *, message_id: int | None = None,
                person_id: int | None = None, actor: str = "investigator") -> int:
    if message_id is not None and person_id is not None:
        raise NoteError("A jegyzet egy üzenethez, egy személyhez vagy az ügyhöz (általános) tartozik, egyszerre csak egyhez.")
    body = _clean(body)
    _check_links(db, body)
    if message_id is not None and db.execute("SELECT 1 FROM message WHERE id = ?", (message_id,)).fetchone() is None:
        raise NoteError("Nincs ilyen üzenet.")
    if person_id is not None:
        person = db.execute("SELECT merged_into FROM person WHERE id = ?", (person_id,)).fetchone()
        if person is None:
            raise NoteError("Nincs ilyen személy.")
        if person["merged_into"] is not None:
            raise NoteError("Ez a személy össze lett vonva; a jegyzetet a megmaradt személyhez írd.")
    now = int(time.time() * 1000)

    def work() -> int:
        note_id = db.execute("INSERT INTO note(message_id, person_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                             (message_id, person_id, body, now, now)).lastrowid
        db.execute("INSERT INTO note_revision(note_id, revision, action, body, ts) VALUES (?, 1, 'create', ?, ?)", (note_id, body, now))
        _store_links(db, note_id, body)
        return note_id

    note_id = _transaction(db, work)
    target = {"message": message_id} if message_id is not None else {"person": person_id} if person_id is not None else {"general": True}
    audit.append("note.create", {"note": note_id, **target, "sha256": _sha(body), "length": len(body), "links": link_ids(body)}, actor)
    return note_id


def edit_note(db: sqlite3.Connection, audit: AuditLog, note_id: int, body: str, actor: str = "investigator") -> int:
    body = _clean(body)
    _check_links(db, body)
    now = int(time.time() * 1000)

    def work() -> int | None:
        current = _live(db, note_id)
        if current["body"] == body:
            return None                     # nothing changed: no revision, no audit entry
        revision = db.execute("SELECT MAX(revision) FROM note_revision WHERE note_id = ?", (note_id,)).fetchone()[0] + 1
        db.execute("UPDATE note SET body = ?, updated_at = ? WHERE id = ?", (body, now, note_id))
        db.execute("INSERT INTO note_revision(note_id, revision, action, body, ts) VALUES (?, ?, 'edit', ?, ?)", (note_id, revision, body, now))
        _store_links(db, note_id, body)
        return revision

    revision = _transaction(db, work)
    if revision is not None:
        audit.append("note.edit", {"note": note_id, "revision": revision, "sha256": _sha(body), "length": len(body),
                                   "links": link_ids(body)}, actor)
    return note_id


def delete_note(db: sqlite3.Connection, audit: AuditLog, note_id: int, actor: str = "investigator") -> int:
    now = int(time.time() * 1000)

    def work() -> int:
        current = _live(db, note_id)
        revision = db.execute("SELECT MAX(revision) FROM note_revision WHERE note_id = ?", (note_id,)).fetchone()[0] + 1
        db.execute("UPDATE note SET deleted_at = ? WHERE id = ?", (now, note_id))
        db.execute("INSERT INTO note_revision(note_id, revision, action, body, ts) VALUES (?, ?, 'delete', ?, ?)",
                   (note_id, revision, current["body"], now))
        return revision

    revision = _transaction(db, work)
    audit.append("note.delete", {"note": note_id, "revision": revision}, actor)
    return note_id


def _check_links(db: sqlite3.Connection, body: str) -> None:
    ids = link_ids(body)
    if not ids:
        return
    found = {r[0] for r in db.execute(f"SELECT id FROM message WHERE id IN ({','.join('?' * len(ids))})", ids)}
    missing = [i for i in ids if i not in found]
    if missing:
        raise NoteError(f"A jegyzet nem létező üzenetre hivatkozik: {', '.join(f'#{i}' for i in missing)}.")


def _store_links(db: sqlite3.Connection, note_id: int, body: str) -> None:
    db.execute("DELETE FROM note_link WHERE note_id = ?", (note_id,))
    db.executemany("INSERT INTO note_link(note_id, message_id) VALUES (?, ?)", [(note_id, i) for i in link_ids(body)])


def _final_person(db: sqlite3.Connection, person_id: int | None) -> tuple[int | None, str]:
    seen = set()
    while person_id is not None and person_id not in seen:
        seen.add(person_id)
        row = db.execute("SELECT name, merged_into FROM person WHERE id = ?", (person_id,)).fetchone()
        if row is None:
            return None, ""
        if row["merged_into"] is None:
            return person_id, row["name"]
        person_id = row["merged_into"]
    return None, ""


def resolve_links(db: sqlite3.Connection, ids: list[int]) -> dict[int, NoteLink]:
    """The context of linked messages; an id not in the case shows as missing."""
    out: dict[int, NoteLink] = {}
    if not ids:
        return out
    rows = db.execute(
        f"""SELECT m.id, m.ts, m.sender, substr(m.body, 1, 160) AS snippet, c.platform, m.conversation, m.person_id,
                   (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id ORDER BY mp.rowid LIMIT 1) AS participant
            FROM message m JOIN conversation c ON c.id = m.conversation_id WHERE m.id IN ({','.join('?' * len(ids))})""", ids)
    for r in rows:
        person_id, person = _final_person(db, r["person_id"] if r["person_id"] is not None else r["participant"])
        out[r["id"]] = NoteLink(message_id=r["id"], ts=r["ts"], sender=r["sender"] or "", snippet=r["snippet"] or "",
                                platform=r["platform"], conversation=r["conversation"] or "", person_id=person_id, person=person)
    for i in ids:
        out.setdefault(i, NoteLink(message_id=i, exists=False))
    return out


def _with_merged(db: sqlite3.Connection, person_id: int) -> list[int]:
    """The person and everyone merged into it (directly or through a chain): their notes are this person's now."""
    ids, frontier = [person_id], [person_id]
    while frontier:
        found = [r[0] for r in db.execute(
            f"SELECT id FROM person WHERE merged_into IN ({','.join('?' * len(frontier))})", frontier)]
        frontier = [i for i in found if i not in ids]
        ids += frontier
    return ids


_SELECT = """
    SELECT n.id, n.message_id, n.person_id, n.body, n.created_at, n.updated_at,
           (SELECT COUNT(*) FROM note_revision r WHERE r.note_id = n.id) AS revisions,
           COALESCE(pp.name, mp.name, '') AS person, m.ts AS message_ts, COALESCE(m.sender, '') AS message_sender,
           COALESCE(substr(m.body, 1, 200), '') AS message_snippet, COALESCE(c.platform, '') AS platform,
           COALESCE(n.person_id, m.person_id) AS about_person_id
    FROM note n
    LEFT JOIN person pp ON pp.id = n.person_id
    LEFT JOIN message m ON m.id = n.message_id
    LEFT JOIN person mp ON mp.id = m.person_id
    LEFT JOIN conversation c ON c.id = m.conversation_id
"""


def list_notes(db: sqlite3.Connection, *, person_id: int | None = None, message_id: int | None = None) -> list[Note]:
    """Live notes. For a message: the notes on it and the notes linking to it. For a person: the notes on the person,
    on every message of the person's timeline, and the notes linking to those messages. Without a filter: all of
    them, general notes included."""
    where, args = ["n.deleted_at IS NULL"], []
    if message_id is not None:
        where.append("(n.message_id = ? OR n.id IN (SELECT note_id FROM note_link WHERE message_id = ?))")
        args += [message_id, message_id]
    if person_id is not None:
        ids = _with_merged(db, person_id)
        marks = ",".join("?" * len(ids))
        timeline = f"""SELECT id FROM message WHERE person_id IN ({marks})
            UNION SELECT message_id FROM message_participant WHERE person_id IN ({marks})"""
        where.append(f"""(n.person_id IN ({marks}) OR n.message_id IN ({timeline})
            OR n.id IN (SELECT note_id FROM note_link WHERE message_id IN ({timeline})))""")
        args += ids * 5
    rows = db.execute(f"{_SELECT} WHERE {' AND '.join(where)} ORDER BY n.person_id IS NULL, COALESCE(m.ts, n.created_at), n.id", args)
    notes = [Note(**dict(r)) for r in rows]
    links = resolve_links(db, list(dict.fromkeys(i for n in notes for i in link_ids(n.body))))
    for n in notes:
        n.links = [links[i] for i in link_ids(n.body)]
    if person_id is not None:
        on_timeline = {r[0] for r in db.execute(f"{timeline}", ids * 2)} if any(n.message_id for n in notes) else set()
        for n in notes:
            n.relation = "person" if n.person_id in ids else "message" if n.message_id in on_timeline else "link"
    return notes


def note_history(db: sqlite3.Connection, note_id: int) -> list[Revision]:
    rows = db.execute("SELECT revision, action, body, ts FROM note_revision WHERE note_id = ? ORDER BY revision", (note_id,)).fetchall()
    if not rows:
        raise NoteError("Nincs ilyen jegyzet.")
    return [Revision(**dict(r), sha256=_sha(r["body"])) for r in rows]
