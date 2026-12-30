"""Who is the evidence owner? Signals recorded at import, scored candidates, and a reversible way to set it.

Direction (sent / received) and whose timeline a message lands on both depend on the owner, so changing the owner
re-derives them. That re-derivation is logged with the exact rows it changed, so it can be undone.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field

from .audit import AuditLog
from .people import OperationResult, PersonError, _active_person, _log, _transaction

SIGNAL_WEIGHTS = {"manual": 5.0, "telegram_profile": 3.0, "mailbox_headers": 2.5, "frequency": 2.0, "whatsapp_partner": 1.5}


def _normalize(name: str) -> str:
    from .ingest import normalize_name
    return normalize_name(name)


@dataclass
class Candidate:
    person_id: int
    name: str
    score: float
    reasons: list[str] = field(default_factory=list)
    is_owner: bool = False


def frequency_owner(speakers_per_conversation: list[set[str]]) -> str | None:
    """The name that speaks in at least half (and at least two) of the conversations, if it is clearly ahead of the rest.

    This is the plan's rule for exports that do not say who the owner is (a Facebook takeout lists the owner in every thread).
    """
    total = len(speakers_per_conversation)
    counts: Counter = Counter()
    for speakers in speakers_per_conversation:
        counts.update({_normalize(s): s for s in speakers}.keys())
    if total < 2 or not counts:
        return None
    ranked = counts.most_common(2)
    best, best_count = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0
    if best_count < 2 or best_count < total / 2 or best_count <= runner_up:
        return None
    for speakers in speakers_per_conversation:
        for speaker in speakers:
            if _normalize(speaker) == best:
                return speaker
    return None


def record_signals(db: sqlite3.Connection, source_id: int | None, kind: str, values, note: str = "") -> None:
    weight = SIGNAL_WEIGHTS.get(kind, 1.0)
    for value in dict.fromkeys(v for v in values if v):
        db.execute("INSERT INTO owner_signal(source_id, kind, value, weight, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                   (source_id, kind, value, weight, note, int(time.time() * 1000)))


def known_owner_identities(db: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """(normalised names, e-mail addresses) of everything already linked to an owner person: later imports reuse them."""
    names, addresses = set(), set()
    for row in db.execute("SELECT name FROM person WHERE is_owner = 1 AND merged_into IS NULL"):
        names.add(_normalize(row["name"]))
    for row in db.execute(
            """SELECT a.identifier, a.display_name FROM account a JOIN contact c ON c.account_id = a.id
               JOIN person p ON p.id = c.person_id WHERE p.is_owner = 1 AND p.merged_into IS NULL"""):
        if "@" in row["identifier"]:
            addresses.add(row["identifier"].lower())
        if row["display_name"] and "@" not in row["display_name"]:
            names.add(_normalize(row["display_name"]))
    return names, addresses


def owner_persons(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute("SELECT id, name FROM person WHERE is_owner = 1 AND merged_into IS NULL ORDER BY id").fetchall()


def candidates(db: sqlite3.Connection) -> list[Candidate]:
    """Every person with at least one reason to be the owner, best first."""
    persons = {r["id"]: Candidate(r["id"], r["name"], 0.0, [], bool(r["is_owner"]))
               for r in db.execute("SELECT id, name, is_owner FROM person WHERE merged_into IS NULL")}
    # signals recorded at import time, matched by name or by address
    keys: dict[str, set[int]] = {}
    for r in db.execute("SELECT c.person_id, a.identifier, a.display_name FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id IS NOT NULL"):
        if r["person_id"] not in persons:
            continue
        keys.setdefault(r["identifier"].lower(), set()).add(r["person_id"])
        if r["display_name"]:
            keys.setdefault(_normalize(r["display_name"]), set()).add(r["person_id"])
    for pid, c in persons.items():
        keys.setdefault(_normalize(c.name), set()).add(pid)
    seen: set[tuple[int, str, str]] = set()
    for s in db.execute("SELECT kind, value, weight FROM owner_signal"):
        for pid in keys.get(s["value"].lower() if "@" in s["value"] else _normalize(s["value"]), ()):
            if (pid, s["kind"], s["value"]) not in seen:
                seen.add((pid, s["kind"], s["value"]))
                persons[pid].score += s["weight"]
                persons[pid].reasons.append({
                    "telegram_profile": "a Telegram-profil neve", "mailbox_headers": "a postafiók fejléceiből (Delivered-To / Elküldött levelek)",
                    "whatsapp_partner": "a másik fél a WhatsApp-fájl nevében", "frequency": "a legtöbb beszélgetés résztvevője",
                    "manual": "kézzel megadva"}.get(s["kind"], s["kind"]) + f": {s['value']}")
    # presence across chat conversations
    chats = db.execute("SELECT COUNT(*) FROM conversation WHERE platform <> 'email'").fetchone()[0]
    if chats >= 2:
        for r in db.execute(
                """SELECT c.person_id, COUNT(DISTINCT m.conversation_id) n FROM message m JOIN conversation v ON v.id = m.conversation_id
                   JOIN contact c ON c.account_id = m.sender_account_id
                   WHERE v.platform <> 'email' AND m.direction <> 'system' AND c.person_id IS NOT NULL GROUP BY c.person_id"""):
            if r["person_id"] in persons and r["n"] >= 2 and r["n"] >= chats / 2:
                persons[r["person_id"]].score += 2.0
                persons[r["person_id"]].reasons.append(f"szerepel a csevegések {round(100 * r['n'] / chats)}%-ában ({r['n']}/{chats})")
    mails = db.execute("SELECT COUNT(*) FROM message WHERE kind = 'email'").fetchone()[0]
    if mails >= 5:
        for r in db.execute(
                """SELECT c.person_id, COUNT(DISTINCT e.message_id) n FROM email_meta e JOIN account a ON a.identifier = e.from_addr AND a.platform = 'email'
                   JOIN contact c ON c.account_id = a.id GROUP BY c.person_id"""):
            if r["person_id"] in persons and r["n"] >= 0.4 * mails:
                persons[r["person_id"]].score += 1.0
                persons[r["person_id"]].reasons.append(f"a levelek {round(100 * r['n'] / mails)}%-ának feladója")
    return sorted((c for c in persons.values() if c.score > 0 or c.is_owner), key=lambda c: (-c.score, c.name))


def _rederive(db: sqlite3.Connection, owner_ids: set[int]) -> dict[str, list]:
    """Recompute direction, the counterpart person and e-mail participants for the given owner persons.

    Returns exactly what changed (old values), so the caller can store it for an undo."""
    owner_accounts = {r[0] for r in db.execute(
        f"SELECT account_id FROM contact WHERE person_id IN ({','.join('?' * len(owner_ids))})", list(owner_ids))} if owner_ids else set()
    person_of = {r["account_id"]: r["person_id"] for r in db.execute("SELECT account_id, person_id FROM contact")}
    changed_messages: list[list] = []

    def update_message(message_id: int, old_direction: str, old_person, new_direction: str, new_person) -> None:
        if (old_direction, old_person) != (new_direction, new_person):
            changed_messages.append([message_id, old_direction, old_person])
            db.execute("UPDATE message SET direction = ?, person_id = ? WHERE id = ?", (new_direction, new_person, message_id))

    # chats
    for conv in db.execute("SELECT id, is_group FROM conversation WHERE platform <> 'email'").fetchall():
        rows = db.execute("SELECT id, direction, person_id, sender_account_id FROM message WHERE conversation_id = ?", (conv["id"],)).fetchall()
        speakers = {r["sender_account_id"] for r in rows if r["direction"] != "system" and r["sender_account_id"] is not None}
        others = {person_of.get(a) for a in speakers if a not in owner_accounts and person_of.get(a) is not None}
        counterpart = next(iter(others)) if not conv["is_group"] and len(others) == 1 else None
        one_to_one_unknown = not conv["is_group"] and not others  # only the owner speaks: the old assignment is all we know
        for r in rows:
            if r["direction"] == "system":
                new_direction, new_person = "system", (counterpart if counterpart is not None else (r["person_id"] if one_to_one_unknown else None))
            else:
                owner_sent = r["sender_account_id"] in owner_accounts
                new_direction = "out" if owner_sent else "in"
                if counterpart is not None:
                    new_person = counterpart
                elif one_to_one_unknown:
                    new_person = r["person_id"]
                else:
                    new_person = None if owner_sent else person_of.get(r["sender_account_id"])
            update_message(r["id"], r["direction"], r["person_id"], new_direction, new_person)

    # e-mail: direction, primary person and the participant rows
    removed: list[list] = []
    added: list[list] = []
    accounts = {r["identifier"]: r["id"] for r in db.execute("SELECT id, identifier FROM account WHERE platform = 'email'")}
    for m in db.execute(
            """SELECT m.id, m.direction, m.person_id, m.sender_account_id, e.to_json, e.cc_json, e.from_addr
               FROM message m JOIN email_meta e ON e.message_id = m.id""").fetchall():
        from_account = accounts.get(m["from_addr"]) or m["sender_account_id"]
        wanted: list[tuple[int, str]] = []
        if from_account is not None:
            wanted.append((from_account, "from"))
        for role, blob in (("to", m["to_json"]), ("cc", m["cc_json"])):
            for entry in json.loads(blob):
                account = accounts.get(entry["addr"])
                if account is not None:
                    wanted.append((account, role))
        existing = {(r["account_id"], r["role"]): r["person_id"] for r in db.execute(
            "SELECT account_id, role, person_id FROM message_participant WHERE message_id = ?", (m["id"],))}
        desired = {(a, role) for a, role in wanted if a not in owner_accounts}
        desired |= {key for key in existing if key[1] == "bcc" and key[0] not in owner_accounts}  # bcc rows have no header to rebuild them from
        for key, person_id in existing.items():
            if key not in desired:
                removed.append([m["id"], key[0], person_id, key[1]])
                db.execute("DELETE FROM message_participant WHERE message_id = ? AND account_id = ? AND role = ?", (m["id"], *key))
        for account, role in sorted(desired - set(existing)):
            person_id = person_of.get(account)
            if person_id is None:
                continue
            added.append([m["id"], account, role])
            db.execute("INSERT OR IGNORE INTO message_participant(message_id, account_id, person_id, role) VALUES (?, ?, ?, ?)", (m["id"], account, person_id, role))
        owner_sent = from_account in owner_accounts
        if owner_sent:
            primary = next((a for a, role in wanted if role in ("to", "cc") and a not in owner_accounts), None)
        else:
            primary = from_account if from_account is not None and from_account not in owner_accounts else None
        update_message(m["id"], m["direction"], m["person_id"], "out" if owner_sent else "in", person_of.get(primary) if primary is not None else None)
    return {"messages": changed_messages, "participants_removed": removed, "participants_added": added}


def apply_owner(db: sqlite3.Connection, audit: AuditLog, person_ids: list[int], actor: str = "investigator", note: str = "") -> OperationResult:
    """Declare these persons the evidence owner and re-derive direction and timelines. Logged, and fully undoable."""
    wanted = list(dict.fromkeys(person_ids))
    if not wanted:
        raise PersonError("Choose at least one person.")

    def work() -> OperationResult:
        names = [_active_person(db, pid)["name"] for pid in wanted]
        flags = {r["id"]: r["is_owner"] for r in db.execute("SELECT id, is_owner FROM person")}
        db.execute("UPDATE person SET is_owner = CASE WHEN id IN (%s) THEN 1 ELSE 0 END" % ",".join("?" * len(wanted)), wanted)
        changes = _rederive(db, set(wanted))
        payload = {"global": True, "persons": wanted, "names": names, "flags": {str(k): v for k, v in flags.items()
                                                                                   if (k in wanted) != bool(v)}, **changes}
        record_signals(db, None, "manual", names, note)
        return OperationResult(_log(db, "owner", actor, note, payload), wanted[0])

    result = _transaction(db, work)
    audit.append("person.owner", {"operation": result.operation_id, "persons": wanted, "note": note}, actor)
    return result


def undo_owner(db: sqlite3.Connection, payload: dict) -> int:
    for message_id, direction, person_id in payload["messages"]:
        db.execute("UPDATE message SET direction = ?, person_id = ? WHERE id = ?", (direction, person_id, message_id))
    for message_id, account_id, role in payload["participants_added"]:
        db.execute("DELETE FROM message_participant WHERE message_id = ? AND account_id = ? AND role = ?", (message_id, account_id, role))
    for message_id, account_id, person_id, role in payload["participants_removed"]:
        db.execute("INSERT OR IGNORE INTO message_participant(message_id, account_id, person_id, role) VALUES (?, ?, ?, ?)",
                   (message_id, account_id, person_id, role))
    for person_id, flag in payload["flags"].items():
        db.execute("UPDATE person SET is_owner = ? WHERE id = ?", (flag, int(person_id)))
    return payload["persons"][0]
