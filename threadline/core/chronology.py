"""The chronology (schema 0015): the investigator's sequence of events, built from the evidence.

An event has a time – as precisely as it is known: to the minute, to the day, to the month, or approximate – an optional
end (a period), a title, a description, a category, the messages it rests on and the people involved. The people of the
linked messages count as involved without being added by hand.

Work product, not evidence: every save is kept as a revision (a JSON snapshot), a deleted event is hidden, not erased,
and every change goes into the hash-chained audit log with the SHA-256 of the snapshot.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field

from .audit import AuditLog
from .notes import NoteLink, _final_person, _transaction, resolve_links

PRECISIONS = {"time": "időponttal", "day": "napra", "month": "hónapra", "approx": "körülbelül"}
MAX_TITLE = 200
MAX_BODY = 10_000
MAX_LINKS = 200


class ChronologyError(ValueError):
    pass


@dataclass
class EventPerson:
    person_id: int
    name: str
    from_messages: bool               # involved through a linked message (not added by hand)


@dataclass
class Event:
    id: int
    ts: int
    end_ts: int | None
    precision: str
    title: str
    body: str
    category: str
    created_at: int
    updated_at: int
    revisions: int
    messages: list[NoteLink] = field(default_factory=list)
    persons: list[EventPerson] = field(default_factory=list)


@dataclass
class EventIn:
    ts: int
    title: str
    end_ts: int | None = None
    precision: str = "time"
    body: str = ""
    category: str = ""
    message_ids: list[int] = field(default_factory=list)
    person_ids: list[int] = field(default_factory=list)


def _check(db: sqlite3.Connection, e: EventIn) -> EventIn:
    title = " ".join(e.title.split())
    if not title:
        raise ChronologyError("Az eseménynek kell egy rövid megnevezés.")
    if len(title) > MAX_TITLE:
        raise ChronologyError(f"A megnevezés legfeljebb {MAX_TITLE} karakter.")
    body = e.body.replace("\r\n", "\n").strip()
    if len(body) > MAX_BODY:
        raise ChronologyError(f"A leírás legfeljebb {MAX_BODY} karakter.")
    if e.precision not in PRECISIONS:
        raise ChronologyError("Ismeretlen pontosság.")
    if e.end_ts is not None and e.end_ts < e.ts:
        raise ChronologyError("Az esemény vége a kezdete előtt van.")
    messages = list(dict.fromkeys(e.message_ids))
    if len(messages) > MAX_LINKS:
        raise ChronologyError(f"Egy eseményhez legfeljebb {MAX_LINKS} üzenet köthető.")
    if messages:
        found = {r[0] for r in db.execute(f"SELECT id FROM message WHERE id IN ({','.join('?' * len(messages))})", messages)}
        missing = [i for i in messages if i not in found]
        if missing:
            raise ChronologyError(f"Nincs ilyen üzenet: {', '.join(f'#{i}' for i in missing)}.")
    people = []
    for pid in dict.fromkeys(e.person_ids):
        final, _ = _final_person(db, pid)
        if final is None:
            raise ChronologyError(f"Nincs ilyen személy: #{pid}.")
        if final not in people:
            people.append(final)
    return EventIn(ts=int(e.ts), end_ts=e.end_ts, precision=e.precision, title=title, body=body,
                   category=" ".join(e.category.split())[:60], message_ids=messages, person_ids=people)


def _snapshot(e: EventIn) -> str:
    return json.dumps(asdict(e), ensure_ascii=False, sort_keys=True)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _store(db: sqlite3.Connection, event_id: int, e: EventIn) -> None:
    db.execute("DELETE FROM chronology_link WHERE event_id = ?", (event_id,))
    db.executemany("INSERT INTO chronology_link(event_id, message_id) VALUES (?, ?)", [(event_id, m) for m in e.message_ids])
    db.execute("DELETE FROM chronology_person WHERE event_id = ?", (event_id,))
    db.executemany("INSERT INTO chronology_person(event_id, person_id) VALUES (?, ?)", [(event_id, p) for p in e.person_ids])


def _current(db: sqlite3.Connection, event_id: int) -> EventIn:
    row = db.execute("SELECT * FROM chronology_event WHERE id = ?", (event_id,)).fetchone()
    if row is None or row["deleted_at"] is not None:
        raise ChronologyError("Nincs ilyen esemény (vagy már törölték).")
    return EventIn(ts=row["ts"], end_ts=row["end_ts"], precision=row["precision"], title=row["title"], body=row["body"],
                   category=row["category"],
                   message_ids=[r[0] for r in db.execute("SELECT message_id FROM chronology_link WHERE event_id = ? ORDER BY rowid", (event_id,))],
                   person_ids=[r[0] for r in db.execute("SELECT person_id FROM chronology_person WHERE event_id = ? ORDER BY rowid", (event_id,))])


def _audit(e: EventIn, snapshot: str) -> dict:
    return {"ts": e.ts, "end_ts": e.end_ts, "precision": e.precision, "title": e.title, "category": e.category,
            "messages": e.message_ids, "persons": e.person_ids, "sha256": _sha(snapshot), "body_length": len(e.body)}


def create_event(db: sqlite3.Connection, audit: AuditLog, event: EventIn, actor: str = "investigator") -> int:
    e = _check(db, event)
    snapshot = _snapshot(e)
    now = int(time.time() * 1000)

    def work() -> int:
        event_id = db.execute(
            """INSERT INTO chronology_event(ts, end_ts, precision, title, body, category, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (e.ts, e.end_ts, e.precision, e.title, e.body, e.category, now, now)).lastrowid
        _store(db, event_id, e)
        db.execute("INSERT INTO chronology_revision(event_id, revision, action, snapshot, ts) VALUES (?, 1, 'create', ?, ?)",
                   (event_id, snapshot, now))
        return event_id

    event_id = _transaction(db, work)
    audit.append("chronology.create", {"event": event_id, **_audit(e, snapshot)}, actor)
    return event_id


def edit_event(db: sqlite3.Connection, audit: AuditLog, event_id: int, event: EventIn, actor: str = "investigator") -> int:
    e = _check(db, event)
    snapshot = _snapshot(e)
    now = int(time.time() * 1000)

    def work() -> int | None:
        if _snapshot(_current(db, event_id)) == snapshot:
            return None                                   # nothing changed: no revision, no audit entry
        revision = db.execute("SELECT MAX(revision) FROM chronology_revision WHERE event_id = ?", (event_id,)).fetchone()[0] + 1
        db.execute("""UPDATE chronology_event SET ts = ?, end_ts = ?, precision = ?, title = ?, body = ?, category = ?, updated_at = ?
                      WHERE id = ?""", (e.ts, e.end_ts, e.precision, e.title, e.body, e.category, now, event_id))
        _store(db, event_id, e)
        db.execute("INSERT INTO chronology_revision(event_id, revision, action, snapshot, ts) VALUES (?, ?, 'edit', ?, ?)",
                   (event_id, revision, snapshot, now))
        return revision

    revision = _transaction(db, work)
    if revision is not None:
        audit.append("chronology.edit", {"event": event_id, "revision": revision, **_audit(e, snapshot)}, actor)
    return event_id


def delete_event(db: sqlite3.Connection, audit: AuditLog, event_id: int, actor: str = "investigator") -> None:
    now = int(time.time() * 1000)

    def work() -> tuple[int, EventIn]:
        current = _current(db, event_id)
        revision = db.execute("SELECT MAX(revision) FROM chronology_revision WHERE event_id = ?", (event_id,)).fetchone()[0] + 1
        db.execute("UPDATE chronology_event SET deleted_at = ? WHERE id = ?", (now, event_id))
        db.execute("INSERT INTO chronology_revision(event_id, revision, action, snapshot, ts) VALUES (?, ?, 'delete', ?, ?)",
                   (event_id, revision, _snapshot(current), now))
        return revision, current

    revision, current = _transaction(db, work)
    audit.append("chronology.delete", {"event": event_id, "revision": revision, "title": current.title}, actor)


def list_events(db: sqlite3.Connection, *, person_id: int | None = None, category: str | None = None,
                event_ids: list[int] | None = None) -> list[Event]:
    """The live events in time order, with their messages and people (merges followed).
    person_id: only events that person is involved in (added by hand or through a linked message)."""
    rows = db.execute("SELECT * FROM chronology_event WHERE deleted_at IS NULL ORDER BY ts, id").fetchall()
    if event_ids is not None:
        wanted = set(event_ids)
        rows = [r for r in rows if r["id"] in wanted]
    links: dict[int, list[int]] = {}
    for event_id, message_id in db.execute("SELECT event_id, message_id FROM chronology_link ORDER BY rowid"):
        links.setdefault(event_id, []).append(message_id)
    hand: dict[int, list[int]] = {}
    for event_id, pid in db.execute("SELECT event_id, person_id FROM chronology_person ORDER BY rowid"):
        hand.setdefault(event_id, []).append(pid)
    resolved = resolve_links(db, sorted({m for ids in links.values() for m in ids}))
    revisions = dict(db.execute("SELECT event_id, COUNT(*) FROM chronology_revision GROUP BY event_id").fetchall())
    names: dict[int | None, tuple[int | None, str]] = {}
    out = []
    for r in rows:
        if category is not None and r["category"] != category:
            continue
        messages = sorted((resolved[m] for m in links.get(r["id"], [])), key=lambda link: (link.ts or 0, link.message_id))
        persons: dict[int, EventPerson] = {}
        for pid in hand.get(r["id"], []):
            if pid not in names:
                names[pid] = _final_person(db, pid)
            final, name = names[pid]
            if final is not None:
                persons.setdefault(final, EventPerson(final, name, False))
        for link in messages:
            if link.person_id is not None:
                persons.setdefault(link.person_id, EventPerson(link.person_id, link.person, True))
        if person_id is not None and person_id not in persons:
            continue
        out.append(Event(id=r["id"], ts=r["ts"], end_ts=r["end_ts"], precision=r["precision"], title=r["title"], body=r["body"],
                         category=r["category"], created_at=r["created_at"], updated_at=r["updated_at"],
                         revisions=revisions.get(r["id"], 0), messages=messages, persons=list(persons.values())))
    return out


def event_history(db: sqlite3.Connection, event_id: int) -> list[dict]:
    rows = db.execute("SELECT revision, action, snapshot, ts FROM chronology_revision WHERE event_id = ? ORDER BY revision",
                      (event_id,)).fetchall()
    if not rows:
        raise ChronologyError("Nincs ilyen esemény.")
    return [{"revision": r["revision"], "action": r["action"], "ts": r["ts"], **json.loads(r["snapshot"])} for r in rows]


def categories(db: sqlite3.Connection) -> list[str]:
    return [r[0] for r in db.execute(
        "SELECT category FROM chronology_event WHERE deleted_at IS NULL AND category <> '' GROUP BY category ORDER BY COUNT(*) DESC, category")]


def events_of_messages(db: sqlite3.Connection, message_ids: list[int]) -> dict[int, list[int]]:
    """For message details: which live events a message is part of."""
    if not message_ids:
        return {}
    out: dict[int, list[int]] = {}
    for m, e in db.execute(
            f"""SELECT l.message_id, l.event_id FROM chronology_link l JOIN chronology_event e ON e.id = l.event_id
                WHERE e.deleted_at IS NULL AND l.message_id IN ({','.join('?' * len(message_ids))})""", message_ids):
        out.setdefault(m, []).append(e)
    return out
