"""Manual person merges, splits and renames: each is one transaction, one audit entry and fully reversible.

An operation records exactly which contacts, messages and calls it moved. Undo moves exactly those back, so it cannot
disturb anything done in between; to keep that guarantee, only the newest not-yet-undone operation touching a
person can be undone (last in, first out).
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass

from .audit import AuditLog


class PersonError(ValueError):
    """The requested operation is not valid (unknown person, already merged, nothing to split ...)."""


@dataclass(frozen=True)
class OperationResult:
    operation_id: int
    person_id: int


def _now() -> int:
    return int(time.time() * 1000)


def _active_person(db: sqlite3.Connection, person_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM person WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        raise PersonError(f"Person {person_id} does not exist.")
    if row["merged_into"] is not None:
        raise PersonError(f"Person {person_id} was merged into person {row['merged_into']}.")
    return row


def _ids(db: sqlite3.Connection, sql: str, *args) -> list[int]:
    return [r[0] for r in db.execute(sql, args)]


def _set(db: sqlite3.Connection, table: str, column: str, value: int | None, ids: list[int]) -> None:
    for start in range(0, len(ids), 500):  # stay under SQLite's variable limit
        chunk = ids[start:start + 500]
        db.execute(f"UPDATE {table} SET {column} = ? WHERE id IN ({','.join('?' * len(chunk))})", [value, *chunk])


def _set_participants(db: sqlite3.Connection, person_id: int, rows: list[list]) -> None:
    """rows: [message_id, account_id, role] triples whose person_id is set to `person_id`."""
    for message_id, account_id, role in rows:
        db.execute("UPDATE message_participant SET person_id = ? WHERE message_id = ? AND account_id = ? AND role = ?",
                   (person_id, message_id, account_id, role))


def _log(db: sqlite3.Connection, kind: str, actor: str, note: str, payload: dict) -> int:
    return db.execute(
        "INSERT INTO person_operation(kind, ts, actor, note, payload) VALUES (?, ?, ?, ?, ?)",
        (kind, _now(), actor, note, json.dumps(payload))).lastrowid


def _transaction(db: sqlite3.Connection, work):
    db.execute("BEGIN IMMEDIATE")
    try:
        result = work()
        db.execute("COMMIT")
        return result
    except BaseException:
        db.execute("ROLLBACK")
        raise


def merge_persons(db: sqlite3.Connection, audit: AuditLog, keep_id: int, drop_id: int, actor: str = "investigator", note: str = "") -> OperationResult:
    """Fold `drop_id` into `keep_id`: its contacts, messages and calls move over; the dropped row is hidden, not deleted."""
    if keep_id == drop_id:
        raise PersonError("A person cannot be merged into itself.")

    def work() -> OperationResult:
        keep, drop = _active_person(db, keep_id), _active_person(db, drop_id)
        contacts = _ids(db, "SELECT id FROM contact WHERE person_id = ?", drop_id)
        messages = _ids(db, "SELECT id FROM message WHERE person_id = ?", drop_id)
        calls = _ids(db, "SELECT id FROM call WHERE person_id = ?", drop_id)
        participants = [list(r) for r in db.execute("SELECT message_id, account_id, role FROM message_participant WHERE person_id = ?", (drop_id,))]
        _set_participants(db, keep_id, participants)
        # hand-made identifiers follow the person; one the kept person already has would collide, so it is soft-removed instead
        moved_identifiers, dropped_identifiers = [], []
        for ident in db.execute("SELECT id, kind, value FROM person_identifier WHERE person_id = ? AND removed_ts IS NULL", (drop_id,)).fetchall():
            clash = db.execute("SELECT 1 FROM person_identifier WHERE person_id = ? AND kind = ? AND value = ? AND removed_ts IS NULL", (keep_id, ident["kind"], ident["value"])).fetchone()
            if clash:
                db.execute("UPDATE person_identifier SET removed_ts = ? WHERE id = ?", (_now(), ident["id"]))
                dropped_identifiers.append(ident["id"])
            else:
                db.execute("UPDATE person_identifier SET person_id = ? WHERE id = ?", (keep_id, ident["id"]))
                moved_identifiers.append(ident["id"])
        _set(db, "contact", "person_id", keep_id, contacts)
        _set(db, "message", "person_id", keep_id, messages)
        _set(db, "call", "person_id", keep_id, calls)
        keep_was_owner = bool(keep["is_owner"])
        if drop["is_owner"] and not keep_was_owner:
            db.execute("UPDATE person SET is_owner = 1 WHERE id = ?", (keep_id,))
        db.execute("UPDATE person SET merged_into = ? WHERE id = ?", (keep_id, drop_id))
        payload = {"keep": keep_id, "drop": drop_id, "keep_name": keep["name"], "drop_name": drop["name"], "keep_was_owner": keep_was_owner,
                   "contacts": contacts, "messages": messages, "calls": calls, "participants": participants,
                   "identifiers": moved_identifiers, "identifiers_dropped": dropped_identifiers}
        operation = _log(db, "merge", actor, note, payload)
        return OperationResult(operation, keep_id)

    result = _transaction(db, work)
    audit.append("person.merge", {"operation": result.operation_id, "keep": keep_id, "drop": drop_id, "note": note}, actor)
    return result


def _plan_move(db: sqlite3.Connection, person_id: int, contact_ids: list[int]) -> dict:
    """Which contacts, messages, calls and mail-participant rows follow when some of a person's accounts move away.

    A one-to-one conversation moves as a whole (both directions); in a group only the messages those accounts sent move.
    """
    owned = set(_ids(db, "SELECT id FROM contact WHERE person_id = ?", person_id))
    chosen = list(dict.fromkeys(contact_ids))
    if not chosen:
        raise PersonError("Choose at least one account.")
    if not set(chosen) <= owned:
        raise PersonError("Some of the chosen accounts do not belong to this person.")
    marks = ",".join("?" * len(chosen))
    accounts = _ids(db, f"SELECT account_id FROM contact WHERE id IN ({marks})", *chosen)
    amarks = ",".join("?" * len(accounts))
    sent = _ids(db, f"SELECT id FROM message WHERE person_id = ? AND sender_account_id IN ({amarks})", person_id, *accounts)
    conversations = _ids(
        db, f"""SELECT DISTINCT m.conversation_id FROM message m JOIN conversation c ON c.id = m.conversation_id
                WHERE c.is_group = 0 AND m.person_id = ? AND m.sender_account_id IN ({amarks})""", person_id, *accounts)
    whole = []
    for conversation in conversations:
        whole += _ids(db, "SELECT id FROM message WHERE person_id = ? AND conversation_id = ?", person_id, conversation)
    messages = sorted(set(sent) | set(whole))
    calls = _ids(db, "SELECT id FROM call WHERE person_id = ? AND conversation_id IN (SELECT conversation_id FROM message WHERE id IN (%s))"
                 % ",".join("?" * len(messages)), person_id, *messages) if messages else []
    participants = [list(r) for r in db.execute(
        f"SELECT message_id, account_id, role FROM message_participant WHERE person_id = ? AND account_id IN ({amarks})", (person_id, *accounts))]
    # An e-mail whose only link to the old person was through a moved account moves as a whole (its primary person changes).
    for message_id in {row[0] for row in participants}:
        still_linked = db.execute(
            f"SELECT 1 FROM message_participant WHERE message_id = ? AND person_id = ? AND account_id NOT IN ({amarks}) LIMIT 1",
            (message_id, person_id, *accounts)).fetchone()
        primary = db.execute("SELECT person_id FROM message WHERE id = ?", (message_id,)).fetchone()
        if not still_linked and primary and primary["person_id"] == person_id:
            messages.append(message_id)
    return {"contacts": chosen, "messages": sorted(set(messages)), "calls": calls, "participants": participants, "all": set(chosen) == owned}


def _apply_move(db: sqlite3.Connection, plan: dict, to_id: int) -> None:
    _set_participants(db, to_id, plan["participants"])
    _set(db, "contact", "person_id", to_id, plan["contacts"])
    _set(db, "message", "person_id", to_id, plan["messages"])
    _set(db, "call", "person_id", to_id, plan["calls"])


def split_person(db: sqlite3.Connection, audit: AuditLog, person_id: int, contact_ids: list[int], new_name: str,
                 actor: str = "investigator", note: str = "") -> OperationResult:
    """Move some of a person's accounts (contacts) to a new person, together with the messages they belong to."""
    new_name = new_name.strip()
    if not new_name:
        raise PersonError("The new person needs a name.")

    def work() -> OperationResult:
        old = _active_person(db, person_id)
        plan = _plan_move(db, person_id, contact_ids)
        if plan["all"]:
            raise PersonError("Splitting off every account would leave the person empty; rename or merge instead.")
        new_id = db.execute("INSERT INTO person(name, is_owner, created_at) VALUES (?, 0, ?)", (new_name, _now())).lastrowid
        _apply_move(db, plan, new_id)
        payload = {"from": person_id, "to": new_id, "from_name": old["name"], "new_name": new_name,
                   "contacts": plan["contacts"], "messages": plan["messages"], "calls": plan["calls"], "participants": plan["participants"]}
        return OperationResult(_log(db, "split", actor, note, payload), new_id)

    result = _transaction(db, work)
    audit.append("person.split", {"operation": result.operation_id, "from": person_id, "to": result.person_id, "name": new_name, "note": note}, actor)
    return result


def move_accounts(db: sqlite3.Connection, audit: AuditLog, person_id: int, contact_ids: list[int], to_person_id: int,
                  actor: str = "investigator", note: str = "") -> OperationResult:
    """Attach some of a person's accounts to another existing person (fixing a wrong automatic link)."""
    if person_id == to_person_id:
        raise PersonError("The accounts are already on that person.")

    def work() -> OperationResult:
        source, target = _active_person(db, person_id), _active_person(db, to_person_id)
        plan = _plan_move(db, person_id, contact_ids)
        _apply_move(db, plan, to_person_id)
        payload = {"from": person_id, "to": to_person_id, "from_name": source["name"], "to_name": target["name"],
                   "contacts": plan["contacts"], "messages": plan["messages"], "calls": plan["calls"], "participants": plan["participants"]}
        return OperationResult(_log(db, "move", actor, note, payload), to_person_id)

    result = _transaction(db, work)
    audit.append("person.move", {"operation": result.operation_id, "from": person_id, "to": to_person_id, "contacts": contact_ids, "note": note}, actor)
    return result


def rename_person(db: sqlite3.Connection, audit: AuditLog, person_id: int, new_name: str, actor: str = "investigator") -> OperationResult:
    new_name = new_name.strip()
    if not new_name:
        raise PersonError("The name cannot be empty.")

    def work() -> OperationResult:
        old = _active_person(db, person_id)
        db.execute("UPDATE person SET name = ? WHERE id = ?", (new_name, person_id))
        return OperationResult(_log(db, "rename", actor, "", {"person": person_id, "old": old["name"], "new": new_name}), person_id)

    result = _transaction(db, work)
    audit.append("person.rename", {"operation": result.operation_id, "person": person_id, "name": new_name}, actor)
    return result


def _touching(payload: dict) -> set[int]:
    return {v for k, v in payload.items() if k in ("keep", "drop", "from", "to", "person")}


def blocked_by(this: dict, later: dict) -> bool:
    """A later, still-active operation blocks undoing this one when they touch the same people.
    An owner change re-derives every timeline, so it conflicts with everything."""
    return bool(this.get("global") or later.get("global") or (_touching(this) & _touching(later)))


def undo_operation(db: sqlite3.Connection, audit: AuditLog, operation_id: int, actor: str = "investigator") -> OperationResult:
    def work() -> OperationResult:
        row = db.execute("SELECT * FROM person_operation WHERE id = ?", (operation_id,)).fetchone()
        if row is None:
            raise PersonError(f"Operation {operation_id} does not exist.")
        if row["undone_ts"] is not None:
            raise PersonError(f"Operation {operation_id} was already undone.")
        payload = json.loads(row["payload"])
        people = _touching(payload)
        for later in db.execute("SELECT id, payload FROM person_operation WHERE id > ? AND undone_ts IS NULL", (operation_id,)):
            if blocked_by(payload, json.loads(later["payload"])):
                raise PersonError(f"Operation {later['id']} touches the same people and must be undone first.")
        if row["kind"] == "merge":
            _set(db, "contact", "person_id", payload["drop"], payload["contacts"])
            _set(db, "message", "person_id", payload["drop"], payload["messages"])
            _set(db, "call", "person_id", payload["drop"], payload["calls"])
            _set_participants(db, payload["drop"], payload.get("participants", []))
            for identifier_id in payload.get("identifiers", []):
                db.execute("UPDATE person_identifier SET person_id = ? WHERE id = ?", (payload["drop"], identifier_id))
            for identifier_id in payload.get("identifiers_dropped", []):
                db.execute("UPDATE person_identifier SET removed_ts = NULL WHERE id = ?", (identifier_id,))
            db.execute("UPDATE person SET merged_into = NULL WHERE id = ?", (payload["drop"],))
            db.execute("UPDATE person SET is_owner = ? WHERE id = ?", (int(payload["keep_was_owner"]), payload["keep"]))
            restored = payload["drop"]
        elif row["kind"] in ("split", "move"):
            _set(db, "contact", "person_id", payload["from"], payload["contacts"])
            _set(db, "message", "person_id", payload["from"], payload["messages"])
            _set(db, "call", "person_id", payload["from"], payload["calls"])
            _set_participants(db, payload["from"], payload.get("participants", []))
            if row["kind"] == "split":
                db.execute("UPDATE person SET merged_into = ? WHERE id = ?", (payload["from"], payload["to"]))  # hide the empty person
            restored = payload["from"]
        elif row["kind"] == "identifier":
            from .identity import undo_identifier  # identity.py builds on this module, so import it lazily
            restored = undo_identifier(db, payload)
        elif row["kind"] == "owner":
            from .owner import undo_owner  # owner.py builds on this module, so import it lazily
            restored = undo_owner(db, payload)
        else:  # rename
            db.execute("UPDATE person SET name = ? WHERE id = ?", (payload["old"], payload["person"]))
            restored = payload["person"]
        db.execute("UPDATE person_operation SET undone_ts = ?, undone_by = ? WHERE id = ?", (_now(), actor, operation_id))
        return OperationResult(operation_id, restored)

    result = _transaction(db, work)
    audit.append("person.undo", {"operation": operation_id}, actor)
    return result
