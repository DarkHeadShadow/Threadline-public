"""Taking a source out of the case: for evidence that got in by mistake (a test export, the wrong person's file).

Everything the source brought goes, in one transaction: its conversations and messages (with their attachments, reactions,
e-mail headers, marks, notes and note links, search index rows – by the database's own cascades and triggers), its calls,
the provenance rows, its accounts and address-book entries and owner signals, the persons that existed only because of it,
the links of chronology events and report drafts to the removed messages, and the machine-read texts (OCR, transcripts)
of files no other message has. What other sources share is kept: an account another source also uses stays (it is
re-attributed to that source), a person with messages, accounts, identifiers or the investigator's notes from elsewhere
stays.

The files themselves stay in the blob store: a backup holds the database and the audit log, not the files, so a backup
made before the removal can always be restored completely; a file no message refers to is shown nowhere. The removal is
one audit entry (source.remove) with the reason and what was removed; the caller makes a backup first.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field

from .audit import AuditLog
from .notes import _transaction


class RemovalError(ValueError):
    pass


@dataclass
class Removal:
    source_id: int
    kind: str
    path: str
    sha256: str | None
    conversations: int = 0
    messages: int = 0
    attachments: int = 0
    calls: int = 0
    accounts: int = 0
    accounts_kept: int = 0             # shared with another source: kept, re-attributed
    address_book: int = 0
    persons: list[dict] = field(default_factory=list)
    notes: int = 0
    marks: int = 0
    chronology_links: int = 0
    report_items: int = 0
    read_texts: int = 0                # OCR / transcripts of files no other message has
    files_taken_off: int = 0           # files this source added to messages that stay


def _ids(db: sqlite3.Connection, sql: str, args: tuple = ()) -> list[int]:
    return [r[0] for r in db.execute(sql, args)]


def _marks(n: int) -> str:
    return ",".join("?" * n)


def preview(db: sqlite3.Connection, source_id: int) -> Removal:
    """What a removal would take, without changing anything."""
    return _plan(db, source_id)[0]


def _plan(db: sqlite3.Connection, source_id: int) -> tuple[Removal, dict]:
    src = db.execute("SELECT id, kind, path, sha256 FROM source WHERE id = ?", (source_id,)).fetchone()
    if src is None:
        raise RemovalError(f"Nincs ilyen forrás: #{source_id}")
    r = Removal(src[0], src[1], src[2], src[3])
    conv = _ids(db, "SELECT id FROM conversation WHERE source_id = ?", (source_id,))
    prov = _ids(db, "SELECT id FROM provenance WHERE source_id = ?", (source_id,))
    msgs = _ids(db, "SELECT id FROM message WHERE provenance_id IN (SELECT id FROM provenance WHERE source_id = ?)", (source_id,))
    # a conversation can hold messages from another source too (a later, fuller export): then it stays
    other_in_conv = set(_ids(db, f"""SELECT DISTINCT m.conversation_id FROM message m JOIN provenance p ON p.id = m.provenance_id
                                     WHERE p.source_id <> ? AND m.conversation_id IN ({_marks(len(conv))})""", (source_id, *conv))) if conv else set()
    conv_gone = [c for c in conv if c not in other_in_conv]
    m = tuple(msgs)
    r.conversations, r.messages = len(conv_gone), len(msgs)
    if msgs:
        r.attachments = db.execute(f"SELECT COUNT(*) FROM attachment WHERE message_id IN ({_marks(len(m))})", m).fetchone()[0]
        r.marks = db.execute(f"SELECT COUNT(*) FROM message_mark WHERE message_id IN ({_marks(len(m))})", m).fetchone()[0]
        r.notes = db.execute(f"SELECT COUNT(*) FROM note WHERE message_id IN ({_marks(len(m))}) AND deleted_at IS NULL", m).fetchone()[0]
        r.chronology_links = db.execute(f"SELECT COUNT(*) FROM chronology_link WHERE message_id IN ({_marks(len(m))})", m).fetchone()[0]
        r.report_items = db.execute(f"SELECT COUNT(*) FROM report_item WHERE kind = 'message' AND ref IN ({_marks(len(m))})",
                                    tuple(str(i) for i in m)).fetchone()[0]
    r.calls = db.execute(f"SELECT COUNT(*) FROM call WHERE provenance_id IN ({_marks(len(prov))})", tuple(prov)).fetchone()[0] if prov else 0
    # files only these messages have: their machine-read texts go (the files stay, see above)
    shas = set(_ids(db, f"SELECT DISTINCT blob_sha256 FROM attachment WHERE message_id IN ({_marks(len(m))}) AND blob_sha256 IS NOT NULL", m)) if m else set()
    # files this source added to messages of other sources come off those messages
    gone = set(msgs)
    added = [row for row in db.execute("SELECT id, message_id, blob_sha256 FROM attachment WHERE added_by_source = ?", (source_id,))
             if row[1] not in gone]
    r.files_taken_off = len(added)
    taken = {row[0] for row in added}
    shas |= {row[2] for row in added}
    kept_shas = {row[2] for row in db.execute(
        f"SELECT id, message_id, blob_sha256 FROM attachment WHERE blob_sha256 IN ({_marks(len(shas))})", tuple(shas))
        if row[1] not in gone and row[0] not in taken} if shas else set()
    orphan_shas = sorted(shas - kept_shas)
    if orphan_shas:
        q = _marks(len(orphan_shas))
        r.read_texts = sum(db.execute(f"SELECT COUNT(*) FROM {t} WHERE blob_sha256 IN ({q})", orphan_shas).fetchone()[0]
                           for t in ("image_text", "audio_text"))
    accounts = _ids(db, "SELECT id FROM account WHERE source_id = ?", (source_id,))
    r.address_book = db.execute("SELECT COUNT(*) FROM address_book_entry WHERE source_id = ?", (source_id,)).fetchone()[0]
    return r, {"conversations": conv_gone, "provenance": prov, "messages": msgs, "orphan_shas": orphan_shas, "accounts": accounts}


def remove_source(db: sqlite3.Connection, audit: AuditLog, source_id: int, reason: str, actor: str = "investigator") -> Removal:
    """Takes the source and everything only it brought out of the case (one transaction, one audit entry)."""
    reason = " ".join(str(reason or "").split())
    if len(reason) < 5:
        raise RemovalError("Írd le röviden, miért kerül ki a forrás (legalább 5 karakter): ez az audit-naplóba kerül.")
    r, plan = _plan(db, source_id)
    msgs, prov, conv, shas, accounts = plan["messages"], plan["provenance"], plan["conversations"], plan["orphan_shas"], plan["accounts"]

    def work():
        # persons touched: their fate is decided after the messages and accounts are gone
        touched: set[int] = set()
        for chunk in _chunks(msgs):
            q = _marks(len(chunk))
            touched |= set(_ids(db, f"SELECT person_id FROM message WHERE id IN ({q}) AND person_id IS NOT NULL", tuple(chunk)))
            touched |= set(_ids(db, f"SELECT person_id FROM message_participant WHERE message_id IN ({q})", tuple(chunk)))
            db.execute(f"DELETE FROM chronology_link WHERE message_id IN ({q})", tuple(chunk))
            db.execute(f"DELETE FROM report_item WHERE kind = 'message' AND ref IN ({q})", tuple(str(i) for i in chunk))
            db.execute(f"DELETE FROM message WHERE id IN ({q})", tuple(chunk))   # cascades: attachments, reactions, marks, notes, links, headers
        for chunk in _chunks(prov):
            q = _marks(len(chunk))
            touched |= set(_ids(db, f"SELECT person_id FROM call WHERE provenance_id IN ({q}) AND person_id IS NOT NULL", tuple(chunk)))
            db.execute(f"DELETE FROM call WHERE provenance_id IN ({q})", tuple(chunk))
        for chunk in _chunks(conv):
            q = _marks(len(chunk))
            db.execute(f"DELETE FROM conversation_member WHERE conversation_id IN ({q})", tuple(chunk))
            db.execute(f"DELETE FROM call WHERE conversation_id IN ({q})", tuple(chunk))
            db.execute(f"DELETE FROM conversation WHERE id IN ({q})", tuple(chunk))
        # the source's remaining conversations (shared with another source's messages) move to that source
        for cid, other in db.execute("""SELECT c.id, MIN(p.source_id) FROM conversation c JOIN message m ON m.conversation_id = c.id
                                        JOIN provenance p ON p.id = m.provenance_id WHERE c.source_id = ? GROUP BY c.id""", (source_id,)).fetchall():
            db.execute("UPDATE conversation SET source_id = ? WHERE id = ?", (other, cid))
        for chunk in _chunks(prov):
            db.execute(f"DELETE FROM provenance WHERE id IN ({_marks(len(chunk))})", tuple(chunk))
        # accounts: gone when nothing refers to them any more; one another source uses is kept and re-attributed
        for acc in accounts:
            used_by = db.execute("""SELECT MIN(p.source_id) FROM message m JOIN provenance p ON p.id = m.provenance_id
                                    WHERE m.sender_account_id = ? OR m.id IN (SELECT message_id FROM message_participant WHERE account_id = ?)""",
                                 (acc, acc)).fetchone()[0]
            if used_by is None:                  # only a reaction may still name it: then that message's source keeps it
                used_by = db.execute("""SELECT MIN(p.source_id) FROM reaction r JOIN message m ON m.id = r.message_id
                                        JOIN provenance p ON p.id = m.provenance_id WHERE r.actor_account_id = ?""", (acc,)).fetchone()[0]
            if used_by is None:
                person = db.execute("SELECT person_id FROM contact WHERE account_id = ?", (acc,)).fetchone()
                if person and person[0] is not None:
                    touched.add(person[0])
                db.execute("DELETE FROM contact WHERE account_id = ?", (acc,))
                db.execute("DELETE FROM account WHERE id = ?", (acc,))
                r.accounts += 1
            else:
                db.execute("UPDATE account SET source_id = ? WHERE id = ?", (used_by, acc))
                r.accounts_kept += 1
        # filled slots go back to what the earlier export had; rows this source added are deleted
        db.execute("DELETE FROM attachment WHERE added_by_source = ? AND prior_name IS NULL", (source_id,))
        db.execute("""UPDATE attachment SET blob_sha256 = NULL, size = NULL, name = prior_name, mime = prior_mime,
                      added_by_source = NULL, prior_name = NULL, prior_mime = NULL WHERE added_by_source = ?""", (source_id,))
        db.execute("DELETE FROM address_book_entry WHERE source_id = ?", (source_id,))
        db.execute("DELETE FROM owner_signal WHERE source_id = ?", (source_id,))
        for chunk in _chunks(shas):
            q = _marks(len(chunk))
            db.execute(f"DELETE FROM image_text WHERE blob_sha256 IN ({q})", tuple(chunk))
            db.execute(f"DELETE FROM audio_text WHERE blob_sha256 IN ({q})", tuple(chunk))
            db.execute(f"DELETE FROM text_review WHERE blob_sha256 IN ({q})", tuple(chunk))
        # persons that existed only because of this source
        for pid in sorted(touched):
            row = db.execute("SELECT id, name, is_owner FROM person WHERE id = ?", (pid,)).fetchone()
            if row is None or _still_used(db, pid):
                continue
            db.execute("DELETE FROM suggestion_dismissal WHERE person_a = ? OR person_b = ?", (pid, pid))
            db.execute("DELETE FROM person WHERE id = ?", (pid,))
            r.persons.append({"id": row[0], "name": row[1], "is_owner": bool(row[2])})
        db.execute("DELETE FROM source WHERE id = ?", (source_id,))
    _transaction(db, work)
    audit.append("source.remove", {"reason": reason, **asdict(r)}, actor)
    return r


def _still_used(db: sqlite3.Connection, pid: int) -> bool:
    checks = (
        "SELECT 1 FROM message WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM message_participant WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM contact WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM call WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM note WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM person_identifier WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM chronology_person WHERE person_id = ? LIMIT 1",
        "SELECT 1 FROM person WHERE merged_into = ? LIMIT 1",
    )
    if any(db.execute(sql, (pid,)).fetchone() for sql in checks):
        return True
    if db.execute("SELECT 1 FROM report_item WHERE kind IN ('person', 'compare') AND (ref = ? OR ref LIKE ? OR ref LIKE ?) LIMIT 1",
                  (str(pid), f"{pid}-%", f"%-{pid}")).fetchone():
        return True
    for (ref,) in db.execute("SELECT ref FROM report_item WHERE kind = 'figure'"):    # a chart picked for a report draws them
        try:
            p = json.loads(ref)
        except ValueError:
            continue
        if pid in [p.get("person_id"), p.get("a"), p.get("b"), *(p.get("person_ids") or [])]:
            return True
    return False


def _chunks(items: list, size: int = 500):
    for i in range(0, len(items), size):
        yield items[i:i + size]

