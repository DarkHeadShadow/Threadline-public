"""Unsent and deleted messages: who took messages back, how many, when, and in bursts.

The exports keep the trace, not the text: Messenger marks an unsent message (is_unsent; stored as a system message
"Üzenet visszavonva" with the sender's name), WhatsApp leaves "This message was deleted" / "Ez az üzenet törölve lett"
in its place. What was in them cannot be recovered from the export – but who did it, in which conversation and when
(a burst of take-backs on one evening, right before or after something) is itself a lead.

Who did it: the sender's name, matched to the accounts that wrote in the same conversation (system rows carry no
account); the owner when it is one of the owner's names. Nothing is stored: counted when asked.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .notes import _final_person

ZONE = ZoneInfo("Europe/Budapest")
UNSENT_TEXT = "Üzenet visszavonva"                      # what the Messenger importer writes for is_unsent
DELETED = re.compile(r"^\s*(?:this message was deleted|you deleted this message|ez az üzenet törölve lett|"
                     r"ezt az üzenetet törölték|törölted ezt az üzenetet)\.?\s*$", re.IGNORECASE)
BURST_GAP_MS = 10 * 60 * 1000                            # take-backs at most 10 minutes apart belong together
BURST_MIN = 3


@dataclass
class Unsent:
    message_id: int
    ts: int
    conversation_id: int
    conversation: str
    platform: str
    sender: str
    by_owner: bool
    by_person_id: int | None          # who took it back (None: not known)
    by_person: str
    person_id: int | None             # the counterpart the conversation belongs to
    person: str
    how: str                          # 'unsent' (Messenger) | 'deleted' (WhatsApp)


@dataclass
class Burst:
    start_ts: int
    end_ts: int
    count: int
    sender: str
    by_owner: bool
    conversation_id: int
    conversation: str
    platform: str
    first_message_id: int
    person_id: int | None
    person: str


@dataclass
class UnsentReport:
    items: list[Unsent] = field(default_factory=list)
    bursts: list[Burst] = field(default_factory=list)


def _norm(name: str) -> str:
    return " ".join(name.casefold().split())


def scan(db: sqlite3.Connection) -> UnsentReport:
    rows = db.execute(
        """SELECT m.id, m.ts, m.conversation_id, COALESCE(m.conversation, '') AS conversation, c.platform, m.sender, m.person_id, m.body, m.kind
           FROM message m JOIN conversation c ON c.id = m.conversation_id
           WHERE (m.kind = 'system' AND m.body = ?) OR (m.kind <> 'call' AND length(m.body) < 60)
           ORDER BY m.ts, m.id""", (UNSENT_TEXT,)).fetchall()
    found = [r for r in rows if (r["kind"] == "system" and r["body"] == UNSENT_TEXT) or DELETED.match(r["body"] or "")]
    if not found:
        return UnsentReport()
    owner_names = {_norm(r[0]) for r in db.execute(
        """SELECT p.name FROM person p WHERE p.is_owner = 1 AND p.merged_into IS NULL
           UNION SELECT a.display_name FROM account a JOIN contact c ON c.account_id = a.id JOIN person p ON p.id = c.person_id
           WHERE p.is_owner = 1""") if r[0]}
    # in each conversation: who wrote under which name (the accounts of the ordinary messages)
    conversations = {r["conversation_id"] for r in found}
    writers: dict[tuple[int, str], int] = {}
    marks = ",".join("?" * len(conversations))
    for conv, sender, pid in db.execute(
            f"""SELECT DISTINCT m.conversation_id, m.sender, c.person_id FROM message m JOIN contact c ON c.account_id = m.sender_account_id
                WHERE m.conversation_id IN ({marks}) AND c.person_id IS NOT NULL""", list(conversations)):
        writers.setdefault((conv, _norm(sender or "")), pid)
    people: dict = {}

    def person(pid):
        if pid not in people:
            people[pid] = _final_person(db, pid)
        return people[pid]

    items = []
    for r in found:
        name = _norm(r["sender"] or "")
        by_owner = bool(name) and name in owner_names
        by_pid, by_name = person(writers.get((r["conversation_id"], name)))
        pid, pname = person(r["person_id"])
        items.append(Unsent(r["id"], r["ts"], r["conversation_id"], r["conversation"], r["platform"], r["sender"] or "", by_owner,
                            by_pid, by_name or r["sender"] or "", pid, pname,
                            "unsent" if r["kind"] == "system" else "deleted"))
    return UnsentReport(items, bursts(items))


def bursts(items: list[Unsent]) -> list[Burst]:
    """Runs of take-backs by one sender in one conversation, each at most BURST_GAP_MS after the previous one."""
    by_key: dict[tuple[int, str], list[Unsent]] = {}
    for x in items:
        by_key.setdefault((x.conversation_id, _norm(x.sender)), []).append(x)
    out: list[Burst] = []
    for run_items in by_key.values():
        run: list[Unsent] = []
        for x in sorted(run_items, key=lambda i: (i.ts, i.message_id)) + [None]:
            if x is not None and run and x.ts - run[-1].ts <= BURST_GAP_MS:
                run.append(x)
                continue
            if len(run) >= BURST_MIN:
                f = run[0]
                out.append(Burst(f.ts, run[-1].ts, len(run), f.sender, f.by_owner, f.conversation_id, f.conversation, f.platform,
                                 f.message_id, f.person_id, f.person))
            run = [x] if x is not None else []
    return sorted(out, key=lambda b: (-b.count, b.start_ts))


def summary(report: UnsentReport) -> dict:
    """Counts: all, by the owner, by others; per person (the counterpart); per month (Budapest time)."""
    per_person: dict = {}
    per_month: dict[str, int] = {}
    for x in report.items:
        p = per_person.setdefault(x.person_id, {"person_id": x.person_id, "person": x.person or "—", "count": 0, "by_owner": 0, "by_them": 0})
        p["count"] += 1
        p["by_owner" if x.by_owner else "by_them"] += 1
        month = datetime.fromtimestamp(x.ts / 1000, ZONE).strftime("%Y-%m")
        per_month[month] = per_month.get(month, 0) + 1
    months = []
    if per_month:
        year, month = map(int, min(per_month).split("-"))
        end = tuple(map(int, max(per_month).split("-")))
        while (year, month) <= end:
            key = f"{year:04d}-{month:02d}"
            months.append({"month": key, "count": per_month.get(key, 0)})
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    by_owner = sum(1 for x in report.items if x.by_owner)
    return {"total": len(report.items), "by_owner": by_owner, "by_others": len(report.items) - by_owner,
            "persons": sorted(per_person.values(), key=lambda p: (-p["count"], p["person"])), "months": months,
            "bursts": len(report.bursts)}


def context(db: sqlite3.Connection, message_id: int, around: int = 3) -> dict:
    """The messages right before and after one in its conversation (what the take-back sits between)."""
    row = db.execute("SELECT conversation_id, ts, id FROM message WHERE id = ?", (message_id,)).fetchone()
    if row is None:
        return {"before": [], "after": []}
    cols = "id, ts, direction, kind, sender, substr(body, 1, 400) AS body"
    before = db.execute(f"""SELECT {cols} FROM message WHERE conversation_id = ? AND (ts < ? OR (ts = ? AND id < ?))
                            ORDER BY ts DESC, id DESC LIMIT ?""", (row[0], row[1], row[1], row[2], around)).fetchall()
    after = db.execute(f"""SELECT {cols} FROM message WHERE conversation_id = ? AND (ts > ? OR (ts = ? AND id > ?))
                           ORDER BY ts, id LIMIT ?""", (row[0], row[1], row[1], row[2], around)).fetchall()
    return {"before": [dict(r) for r in reversed(before)], "after": [dict(r) for r in after]}
