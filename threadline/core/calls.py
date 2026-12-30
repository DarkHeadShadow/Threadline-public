"""Calls: the call records the importers stored as messages (kind 'call'), counted and listed.

What a call record holds depends on the export. Telegram writes who started the call (the message's sender), the
duration of an answered call and the reason a call ended without one ("missed", "busy" -> "nem fogadott"); Messenger
writes the duration only. The importers put these into the message text ("Hívás · 42 mp", "Hívás (nem fogadott)"),
and this module reads them back from there; nothing is guessed beyond that:

- caller: the owner when the sender's name is one the owner sends messages with on that platform, else the other side;
- status: answered (has a duration), missed (the export says so), or unknown (neither: e.g. hung up before answering).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .notes import _final_person

ZONE = ZoneInfo("Europe/Budapest")
_DURATION = re.compile(r"·\s*(\d+)\s*mp")
_MISSED = "(nem fogadott)"


@dataclass
class Call:
    message_id: int
    ts: int
    platform: str
    conversation: str
    is_group: bool
    person_id: int | None
    person: str
    caller: str                 # the name the export gives
    outgoing: bool | None       # the owner called; None when it cannot be told (no owner name on that platform)
    status: str                 # answered | missed | unknown
    duration_s: int | None


@dataclass
class CallTotals:
    calls: int = 0
    outgoing: int = 0
    incoming: int = 0
    answered: int = 0
    missed: int = 0
    unknown: int = 0
    duration_s: int = 0
    first_ts: int | None = None
    last_ts: int | None = None

    def add(self, c: Call) -> None:
        self.calls += 1
        self.outgoing += c.outgoing is True
        self.incoming += c.outgoing is False
        setattr(self, c.status, getattr(self, c.status) + 1)
        self.duration_s += c.duration_s or 0
        self.first_ts = c.ts if self.first_ts is None else min(self.first_ts, c.ts)
        self.last_ts = c.ts if self.last_ts is None else max(self.last_ts, c.ts)


@dataclass
class PersonCalls(CallTotals):
    person_id: int | None = None
    person: str = ""


@dataclass
class CallPage:
    totals: CallTotals
    persons: list[PersonCalls]
    months: list[dict]                  # [{"month": "2025-03", "calls": n, "outgoing": n, "incoming": n, "missed": n}], every month in the range
    filtered: int
    items: list[Call] = field(default_factory=list)


def parse_call(body: str) -> tuple[str, int | None]:
    match = _DURATION.search(body or "")
    if match:
        return "answered", int(match.group(1))
    return ("missed" if _MISSED in (body or "") else "unknown"), None


def _owner_names(db: sqlite3.Connection) -> dict[str, set[str]]:
    """Per platform, the names the owner's sent messages carry."""
    names: dict[str, set[str]] = {}
    for platform, sender in db.execute(
            """SELECT DISTINCT c.platform, m.sender FROM message m JOIN conversation c ON c.id = m.conversation_id
               WHERE m.direction = 'out' AND m.sender <> ''"""):
        names.setdefault(platform, set()).add(sender)
    # the owner as the owner settings know it: the owner's name and the display names of the owner's accounts
    for platform, name in db.execute(
            """SELECT a.platform, a.display_name FROM account a JOIN contact ct ON ct.account_id = a.id
               JOIN person p ON p.id = ct.person_id WHERE p.is_owner = 1 AND a.display_name <> ''
               UNION SELECT c.platform, p.name FROM person p, (SELECT DISTINCT platform FROM conversation) c WHERE p.is_owner = 1"""):
        names.setdefault(platform, set()).add(name)
    return names


def all_calls(db: sqlite3.Connection, where: str = "", args: list | None = None) -> list[Call]:
    """Every call record (optionally narrowed by a WHERE over m / c), in time order."""
    owners = _owner_names(db)
    cache: dict = {}
    out: list[Call] = []
    for r in db.execute(
            f"""SELECT m.id, m.ts, m.body, m.sender, m.person_id, c.platform, c.is_group, COALESCE(m.conversation, '') AS conversation
                FROM message m JOIN conversation c ON c.id = m.conversation_id
                WHERE m.kind = 'call' {('AND ' + where) if where else ''} ORDER BY m.ts, m.id""", args or []):
        if r["person_id"] not in cache:
            cache[r["person_id"]] = _final_person(db, r["person_id"])
        pid, name = cache[r["person_id"]]
        status, duration = parse_call(r["body"])
        known = owners.get(r["platform"])
        out.append(Call(message_id=r["id"], ts=r["ts"], platform=r["platform"], conversation=r["conversation"],
                        is_group=bool(r["is_group"]), person_id=pid, person=name, caller=r["sender"] or "",
                        outgoing=(r["sender"] in known) if known else None, status=status, duration_s=duration))
    return out


def call_page(db: sqlite3.Connection, *, person_ids: list[int] | None = None, direction: str | None = None,
              status: str | None = None, offset: int = 0, limit: int = 100) -> CallPage:
    where, args = "", []
    if person_ids:
        marks = ",".join("?" * len(person_ids))
        where = f"(m.person_id IN ({marks}) OR m.id IN (SELECT message_id FROM message_participant WHERE person_id IN ({marks})))"
        args = list(person_ids) * 2
    calls = all_calls(db, where, args)
    totals = CallTotals()
    persons: dict[int | None, PersonCalls] = {}
    months: dict[str, dict] = {}
    for c in calls:
        totals.add(c)
        persons.setdefault(c.person_id, PersonCalls(person_id=c.person_id, person=c.person or "—")).add(c)
        key = datetime.fromtimestamp(c.ts / 1000, ZONE).strftime("%Y-%m")
        month = months.setdefault(key, {"month": key, "calls": 0, "outgoing": 0, "incoming": 0, "missed": 0})
        month["calls"] += 1
        if c.outgoing is not None:
            month["outgoing" if c.outgoing else "incoming"] += 1
        month["missed"] += c.status == "missed"
    shown = [c for c in calls
             if (direction is None or (direction == "out") == bool(c.outgoing) and c.outgoing is not None)
             and (status is None or c.status == status)]
    return CallPage(totals=totals, persons=sorted(persons.values(), key=lambda p: (-p.calls, p.person)),
                    months=_every_month(months), filtered=len(shown), items=shown[offset:offset + limit])


def _every_month(months: dict[str, dict]) -> list[dict]:
    if not months:
        return []
    keys = sorted(months)
    year, month = map(int, keys[0].split("-"))
    last = tuple(map(int, keys[-1].split("-")))
    out = []
    while (year, month) <= last:
        key = f"{year:04d}-{month:02d}"
        out.append(months.get(key, {"month": key, "calls": 0, "outgoing": 0, "incoming": 0, "missed": 0}))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out
