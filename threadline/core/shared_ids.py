"""Data found in the conversations of more than one person: the same phone number, e-mail address, bank account or crypto
address turning up with different people – a link the contact lists do not show.

Built on the extracted-data scan (core/entities.py); nothing is stored. "Whose conversation" is the timeline's: in a
one-to-one chat the other party, in a group the person who wrote the message (the owner's own group messages belong to no one
here). The owner is never one of the persons: everything they wrote is in someone's conversation already.
Web addresses are left out unless asked for: common sites (a webshop, a news page) would fill the list.
"""

from __future__ import annotations

import sqlite3
from itertools import combinations

PAIRS_SHOWN = 30


def _owners(db: sqlite3.Connection) -> set[int]:
    return {r[0] for r in db.execute("SELECT id FROM person WHERE is_owner = 1 AND merged_into IS NULL")}


def _persons(entity, owners: set[int]) -> list[dict]:
    """Per person: how many messages carry it, how many of them they wrote, when first and last."""
    by: dict[int, dict] = {}
    for o in entity.occurrences:
        if o.person_id is None or o.person_id in owners:
            continue
        p = by.get(o.person_id)
        if p is None:
            p = by[o.person_id] = {"person_id": o.person_id, "person": o.person, "messages": set(), "from_them": set(),
                                   "first_ts": o.ts, "last_ts": o.ts}
        p["messages"].add(o.message_id)
        if o.direction == "in":
            p["from_them"].add(o.message_id)
        p["first_ts"], p["last_ts"] = min(p["first_ts"], o.ts), max(p["last_ts"], o.ts)
    out = [{**p, "messages": len(p["messages"]), "from_them": len(p["from_them"])} for p in by.values()]
    return sorted(out, key=lambda p: (p["first_ts"], p["person"]))     # who had it first, first


def shared(db: sqlite3.Connection, entities: list, include_urls: bool = False, min_persons: int = 2) -> list[dict]:
    """The items found with at least `min_persons` different persons, the most widely shared first."""
    owners = _owners(db)
    out = []
    for e in entities:
        if e.kind == "url" and not include_urls:
            continue
        persons = _persons(e, owners)
        if len(persons) < min_persons:
            continue
        out.append({"kind": e.kind, "value": e.value, "shown": e.shown, "known": e.known, "detail": e.detail,
                    "sources": list(e.sources), "messages": e.messages, "first_ts": e.first_ts, "last_ts": e.last_ts,
                    "persons": persons})
    return sorted(out, key=lambda s: (-len(s["persons"]), -s["messages"], s["kind"], s["value"]))


def pairs(items: list[dict], limit: int = PAIRS_SHOWN) -> list[dict]:
    """Pairs of persons by how many of these items both have: who shares the most with whom."""
    found: dict[tuple[int, int], dict] = {}
    for s in items:
        for a, b in combinations(sorted(s["persons"], key=lambda p: p["person_id"]), 2):
            key = (a["person_id"], b["person_id"])
            p = found.get(key)
            if p is None:
                p = found[key] = {"a": {"id": a["person_id"], "name": a["person"]}, "b": {"id": b["person_id"], "name": b["person"]},
                                  "items": 0, "kinds": {}}
            p["items"] += 1
            p["kinds"][s["kind"]] = p["kinds"].get(s["kind"], 0) + 1
    ranked = sorted(found.values(), key=lambda p: (-p["items"], p["a"]["name"], p["b"]["name"]))
    return ranked[:limit]


def shared_with(db: sqlite3.Connection, entities: list, person_id: int, limit: int = 8) -> list[dict]:
    """For one person: the others who have the same items in their conversations, and how many (web addresses left out)."""
    others: dict[int, dict] = {}
    for s in shared(db, entities):
        if not any(p["person_id"] == person_id for p in s["persons"]):
            continue
        for p in s["persons"]:
            if p["person_id"] == person_id:
                continue
            o = others.setdefault(p["person_id"], {"id": p["person_id"], "name": p["person"], "items": 0})
            o["items"] += 1
    return sorted(others.values(), key=lambda o: (-o["items"], o["name"]))[:limit]
