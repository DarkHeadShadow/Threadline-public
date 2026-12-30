"""A person's profile: what the case knows about one person, gathered from every part of the program on one page.

The accounts and identifiers, the traffic (who wrote how much, when, where), calls, the groups they are in, the data
found in their conversations (phone numbers, accounts, addresses…), the messages taken back, the voice messages and how
many of their transcripts were checked, and the investigator's own work on them (marks, notes, chronology). Nothing is
stored; each part links to the page that shows it in full.

Their messages: the timeline's definition – the messages of their conversations (message.person_id) and the e-mails
they are on (message_participant).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from .groups import _listed, _norm, _writers  # noqa: F401  (shared helpers of the group view)

ENTITY_TOP = 8
ZONE = ZoneInfo("Europe/Budapest")


def _their_messages(person_id: int) -> tuple[str, list]:
    return ("(m.person_id = ? OR m.id IN (SELECT message_id FROM message_participant WHERE person_id = ?))", [person_id, person_id])


def profile(db: sqlite3.Connection, person_id: int, entities: list | None = None, unsent=None, words_total=None) -> dict | None:
    person = db.execute("SELECT id, name, is_owner FROM person WHERE id = ? AND merged_into IS NULL", (person_id,)).fetchone()
    if person is None:
        return None
    where, args = _their_messages(person_id)
    scalar = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731

    # traffic
    row = db.execute(f"""SELECT COUNT(*), SUM(m.direction = 'in'), SUM(m.direction = 'out'), SUM(m.kind = 'call'), MIN(m.ts), MAX(m.ts)
                         FROM message m WHERE {where}""", args).fetchone()
    platforms = {p: n for p, n in db.execute(
        f"""SELECT c.platform, COUNT(*) FROM message m JOIN conversation c ON c.id = m.conversation_id WHERE {where}
            GROUP BY c.platform ORDER BY 2 DESC""", args)}
    conversations = db.execute(
        f"""SELECT SUM(c.is_group = 0), SUM(c.is_group = 1) FROM conversation c
            WHERE c.id IN (SELECT DISTINCT m.conversation_id FROM message m WHERE {where})""", args).fetchone()
    years: dict[str, int] = {}
    for hour, n in db.execute(f"SELECT m.ts / 3600000, COUNT(*) FROM message m WHERE {where} GROUP BY 1", args):
        year = datetime.fromtimestamp(hour * 3600, ZONE).strftime("%Y")             # Budapest time, like everywhere else
        years[year] = years.get(year, 0) + n
    per_year = [{"year": y, "messages": years[y]} for y in sorted(years)]
    traffic = {"messages": row[0] or 0, "from_them": row[1] or 0, "to_them": row[2] or 0, "calls": row[3] or 0,
               "first_ts": row[4], "last_ts": row[5], "platforms": platforms,
               "one_to_one": conversations[0] or 0, "group_conversations": conversations[1] or 0, "per_year": per_year}

    # accounts
    accounts = [dict(r) for r in db.execute(
        """SELECT a.platform, a.identifier, a.display_name, (SELECT COUNT(*) FROM message m WHERE m.sender_account_id = a.id) AS messages
           FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id = ? ORDER BY messages DESC""", (person_id,))]

    # groups: where they wrote, or the export lists them
    group_rows = {r[0]: r for r in db.execute("SELECT id, title, platform FROM conversation WHERE is_group = 1")}
    mine: dict[int, int] = {}
    for cid, pid, n, _, _ in _writers(db, "m.conversation_id IN (SELECT id FROM conversation WHERE is_group = 1) AND c.person_id = ?", [person_id]):
        mine[cid] = mine.get(cid, 0) + n
    for cid, names in _listed(db, list(group_rows)).items():
        if any(pid == person_id for _, pid in names):
            mine.setdefault(cid, 0)
    groups = sorted(({"id": cid, "title": group_rows[cid][1] or f"#{cid}", "platform": group_rows[cid][2], "messages": n}
                     for cid, n in mine.items() if cid in group_rows), key=lambda g: (-g["messages"], g["title"]))

    # data found in their conversations (from the extracted-data scan the caller keeps)
    found = []
    for e in entities or []:
        here = [o for o in e.occurrences if o.person_id == person_id]
        if here:
            found.append({"kind": e.kind, "value": e.value, "shown": e.shown, "detail": e.detail, "known": e.known,
                          "messages": len({o.message_id for o in here}), "from_them": sum(1 for o in here if o.direction == "in"),
                          "sources": sorted({o.source for o in here})})
    by_kind: dict[str, list] = {}
    for f in sorted(found, key=lambda f: (-f["messages"], f["value"])):
        by_kind.setdefault(f["kind"], []).append(f)
    extracted = {k: {"count": len(v), "top": v[:ENTITY_TOP]} for k, v in by_kind.items()}
    from .shared_ids import shared_with
    others = shared_with(db, entities or [], person_id)                 # the others with the same numbers, accounts, addresses

    # the words they write notably more than the rest of the case (core/terms.py)
    terms = []
    if words_total is not None:
        from dataclasses import asdict
        from .terms import characteristic, person_scope, scope_counts
        count, in_messages = scope_counts(db, *person_scope(person_id))
        terms = [asdict(t) for t in characteristic(count, in_messages, words_total, top=24)]

    # messages taken back in their conversations
    taken = [x for x in (unsent.items if unsent is not None else []) if x.person_id == person_id]
    bursts = [b for b in (unsent.bursts if unsent is not None else []) if b.person_id == person_id]
    unsent_out = {"total": len(taken), "by_owner": sum(1 for x in taken if x.by_owner), "by_them": sum(1 for x in taken if not x.by_owner),
                  "bursts": len(bursts)}

    # attachments, voice messages and their transcripts
    media = {k: n for k, n in db.execute(
        f"""SELECT CASE WHEN a.mime LIKE 'image/%' THEN 'image' WHEN a.mime LIKE 'video/%' THEN 'video'
                        WHEN a.mime LIKE 'audio/%' THEN 'audio' ELSE 'other' END, COUNT(*)
            FROM attachment a JOIN message m ON m.id = a.message_id WHERE {where} AND a.name <> 'eredeti.html' GROUP BY 1""", args)}
    try:
        voice = db.execute(
            f"""SELECT COUNT(DISTINCT t.blob_sha256), SUM(t.review_status = 'checked'), SUM(t.review_status = 'corrected')
                FROM attachment a JOIN message m ON m.id = a.message_id JOIN audio_text t ON t.blob_sha256 = a.blob_sha256
                WHERE {where} AND t.error = '' AND t.machine_text <> ''""", args).fetchone()
        transcripts = {"transcribed": voice[0] or 0, "checked": voice[1] or 0, "corrected": voice[2] or 0}
    except sqlite3.OperationalError:
        transcripts = {"transcribed": 0, "checked": 0, "corrected": 0}

    # the investigator's work on them
    work = {
        "marked": scalar(f"SELECT COUNT(*) FROM message_mark k JOIN message m ON m.id = k.message_id WHERE {where}", *args),
        "notes": scalar(f"""SELECT COUNT(*) FROM note n WHERE n.deleted_at IS NULL AND (n.person_id = ? OR n.message_id IN
                            (SELECT m.id FROM message m WHERE {where}))""", person_id, *args),
        "chronology": scalar("""SELECT COUNT(*) FROM chronology_person p JOIN chronology_event e ON e.id = p.event_id
                                WHERE p.person_id = ? AND e.deleted_at IS NULL""", person_id),
    }
    return {"person": {"id": person["id"], "name": person["name"], "is_owner": bool(person["is_owner"])}, "traffic": traffic,
            "accounts": accounts, "groups": groups, "extracted": extracted, "shared_with": others, "terms": terms, "unsent": unsent_out, "media": media,
            "transcripts": transcripts, "work": work}
