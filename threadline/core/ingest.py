"""Stores importer output in a case: source, accounts, persons, conversations, messages, provenance, blobs, audit.

Conversations are consumed one at a time, so a lazy importer (a multi-gigabyte mailbox) never has to fit in memory.
"""

from __future__ import annotations

import json
import mimetypes
import re
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from ..importers.base import AttachmentRec, ConversationRec, Importer, MessageRec, ReactionRec
from ..importers.evidence import Evidence
from ..importers.mimeutil import person_label
from .identity import normalize_phone
from .case import Case
from .owner import apply_owner, frequency_owner, known_owner_identities, record_signals


def normalize_name(name: str) -> str:
    """Accent-free, lower-case, word order ignored ("Péter Minta" = "Minta Péter"): how names are compared across platforms."""
    folded = unicodedata.normalize("NFKD", name.casefold())
    return " ".join(sorted("".join(c for c in folded if not unicodedata.combining(c)).split()))


@dataclass
class IngestResult:
    source_id: int
    duplicate: bool
    conversations: int = 0
    messages: int = 0
    messages_skipped: int = 0
    attachments_stored: int = 0
    attachments_missing: int = 0
    attachments_omitted: int = 0
    contacts: int = 0
    reactions: int = 0
    attachments_added: int = 0         # files this import brought to messages that were already in the case


def plan_attachments(stored: list, incoming: list) -> list | None:
    """How the files of a re-imported message fit the stored one: a list of (row id to fill, or None for a new row,
    attachment, blob). Empty when nothing is new; None when the two cannot be the same message (another file).

    `stored` are the message's attachment rows, `incoming` the (attachment, blob) pairs that do have a file."""
    if not stored:
        return [(None, a, blob) for a, blob in incoming]
    free = list(stored)
    rest = []
    for attachment, blob in incoming:  # files the message already has
        same = next((r for r in free if r["blob_sha256"] == blob), None)
        if same is None:
            rest.append((attachment, blob))
        else:
            free.remove(same)
    plan = []
    for attachment, blob in rest:
        name = attachment.name
        empty = [r for r in free if r["blob_sha256"] is None]
        slot = next((r for r in empty if r["name"] == name), None) or next(
            (r for r in empty if r["name"] in ("", "failed to download media") or r["name"].startswith(name + " ")), None)
        if slot is not None:
            free.remove(slot)
            plan.append((slot["id"], attachment, blob))
        elif any(r["name"] == name for r in stored):
            plan.append((None, attachment, blob))  # same file name, other bytes (e.g. another download quality): keep both
        else:
            return None
    return plan


def store_reactions(db, platform: str, message_id: int, reactions: list[ReactionRec]) -> int:
    """Adds the reactions a message does not have yet (counted per emoji + actor, so repeating it adds nothing) and
    returns how many were added. Only an existing account of the platform is linked: reacting alone never creates a person."""
    have = Counter((r["emoji"], r["actor"]) for r in db.execute("SELECT emoji, actor FROM reaction WHERE message_id = ?", (message_id,)))
    added = 0
    for reaction in reactions:
        key = (reaction.emoji, reaction.actor)
        if have[key] > 0:
            have[key] -= 1
            continue
        account = None
        if reaction.actor:
            row = db.execute("SELECT id FROM account WHERE platform = ? AND identifier = ?", (platform, reaction.actor_id or reaction.actor)).fetchone()
            account = row["id"] if row else None
        db.execute(
            "INSERT INTO reaction(message_id, emoji, actor, actor_account_id, ts, raw_ts, raw_tz) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (message_id, reaction.emoji, reaction.actor, account, reaction.ts, reaction.raw_ts, reaction.raw_tz))
        added += 1
    return added


def _split_owner_hints(items) -> tuple[set[str], set[str]]:
    """(normalised names, lower-case e-mail addresses)"""
    names = {normalize_name(i) for i in items if "@" not in i}
    addresses = {i.strip().lower() for i in items if "@" in i}
    return names, addresses


Progress = Callable[[str, dict], None]


def ingest(case: Case, importer: Importer, evidence: Evidence, owner_names: tuple[str, ...] = (),
           progress: Progress | None = None) -> IngestResult:
    """Import evidence once. The same evidence file (by SHA-256) is never imported twice.

    `progress(stage, counters)` is told what is happening: "hash", "read", "store" (after each conversation, with
    the running counts, the conversation's title and, when known, the number of conversations) and "finish"."""
    report = progress or (lambda stage, counters: None)
    db = case.db
    report("hash", {})
    digest = evidence.source_sha256()
    if digest:
        existing = db.execute("SELECT id FROM source WHERE sha256 = ? AND kind = ?", (digest, importer.kind)).fetchone()
        if existing:
            case.audit.append("import.skipped", {"kind": importer.kind, "path": evidence.label, "sha256": digest, "reason": "already imported"})
            return IngestResult(source_id=existing["id"], duplicate=True)

    report("read", {})
    iterator = importer.iter_conversations(evidence)
    signal_kind = getattr(importer, "hint_kind", "manual")
    if owner_names:
        hints, signal_kind = list(owner_names), "manual"
    elif hasattr(importer, "owner_hints"):
        hints = list(importer.owner_hints(evidence))  # known up front, so a lazy importer can stay lazy
    else:
        iterator = list(iterator)  # the hints travel with the conversations; read them all first
        hints = [h for c in iterator for h in c.owner_hints]
        if not hints:
            guessed = frequency_owner([{m.sender for m in c.messages if not m.system} for c in iterator if not c.is_group])
            if guessed:
                hints, signal_kind = [guessed], "frequency"
    owners, owner_ids = _split_owner_hints(hints)
    known_names, known_addresses = known_owner_identities(db)  # an owner found by an earlier import stays the owner
    owners |= known_names
    owner_ids |= known_addresses

    result = IngestResult(source_id=0, duplicate=False)
    stored_files: dict[str, str] = {}
    file_hashes: dict[str, str] = {}
    if digest and len(evidence.roots) == 1:
        file_hashes[evidence.root.name] = digest  # the evidence file was just hashed; do not read a huge mailbox again
    seen_email_ids: set[str] = set()
    newly_owner: set[int] = set()

    db.execute("BEGIN IMMEDIATE")
    try:
        source_id = db.execute(
            "INSERT INTO source(kind, path, sha256, imported_at) VALUES (?, ?, ?, ?)",
            (importer.kind, evidence.label, digest, int(time.time() * 1000))).lastrowid
        result.source_id = source_id
        record_signals(db, source_id, signal_kind, hints)
        rows = {r["id"]: r for r in db.execute("SELECT id, name, merged_into, is_owner FROM person")}

        def final(person_id: int) -> int:
            while rows[person_id]["merged_into"] is not None:  # a manually merged person: new records follow the merge
                person_id = rows[person_id]["merged_into"]
            return person_id

        # A name never links two accounts: namesakes stay separate people, and the same-name pair is only offered as a
        # merge suggestion. The one exception is the owner, whom the evidence or the investigator identifies by name.
        namesakes: dict[str, list[int]] = {}
        for r in sorted(rows.values(), key=lambda r: (not r["is_owner"], r["id"])):  # an owner comes first
            namesakes.setdefault(normalize_name(r["name"]), []).append(final(r["id"]))

        def person_for(name: str, owner: bool = False) -> int:
            """The person for an account seen for the first time."""
            key = normalize_name(name)
            is_owner = owner or key in owners
            known = namesakes.get(key, [])
            if known and is_owner and (key in owners or not _is_plain_contact(known[0])):
                if _is_plain_contact(known[0]):
                    newly_owner.add(known[0])  # apply_owner below flags and re-derives, logged
                return known[0]
            person_id = db.execute(
                "INSERT INTO person(name, is_owner, created_at) VALUES (?, ?, ?)",
                (name, int(is_owner), int(time.time() * 1000))).lastrowid
            rows[person_id] = {"merged_into": None}
            namesakes.setdefault(key, []).insert(0 if is_owner else len(known), person_id)
            return person_id

        def _is_plain_contact(person_id: int) -> bool:
            return db.execute("SELECT is_owner FROM person WHERE id = ?", (person_id,)).fetchone()["is_owner"] == 0

        def person_of(account_id: int, fallback_name: str) -> int:
            """The person an account is linked to (honours manual merges and splits), else the person for its name."""
            row = db.execute("SELECT person_id FROM contact WHERE account_id = ?", (account_id,)).fetchone()
            return row["person_id"] if row and row["person_id"] is not None else person_for(fallback_name)

        def account_for(platform: str, name: str, identifier: str = "", person_name: str = "", owner: bool = False) -> int:
            identifier = identifier or name
            row = db.execute("SELECT id FROM account WHERE platform = ? AND identifier = ?", (platform, identifier)).fetchone()
            if row:
                return row["id"]
            account_id = db.execute(
                "INSERT INTO account(source_id, platform, identifier, display_name) VALUES (?, ?, ?, ?)", (source_id, platform, identifier, name)).lastrowid
            db.execute("INSERT INTO contact(account_id, person_id, display_name) VALUES (?, ?, ?)",
                       (account_id, person_for(person_name or name, owner), name))
            return account_id

        def store_attachments(conversation: ConversationRec) -> dict[int, str | None]:
            blobs: dict[int, str | None] = {}
            for message in conversation.messages:
                for attachment in message.attachments:
                    if attachment.omitted:
                        result.attachments_omitted += 1
                        blobs[id(attachment)] = None
                    elif attachment.data is not None:
                        blobs[id(attachment)] = case.blobs.put_bytes(attachment.data)
                        result.attachments_stored += 1
                    elif attachment.evidence_path is None:
                        result.attachments_missing += 1
                        blobs[id(attachment)] = None
                    else:
                        if attachment.evidence_path not in stored_files:
                            with evidence.open(attachment.evidence_path) as handle:
                                stored_files[attachment.evidence_path] = case.blobs.put_stream(handle)
                            result.attachments_stored += 1
                        blobs[id(attachment)] = stored_files[attachment.evidence_path]
            return blobs

        def insert_provenance(message: MessageRec) -> int:
            provenance = message.provenance
            if provenance.file_path not in file_hashes:
                try:
                    file_hashes[provenance.file_path] = evidence.sha256(provenance.file_path)
                except KeyError:
                    file_hashes[provenance.file_path] = ""
            return db.execute(
                "INSERT INTO provenance(source_id, file_path, record_id, raw_ts, raw_tz, sha256) VALUES (?, ?, ?, ?, ?, ?)",
                (source_id, provenance.file_path, provenance.record_id, provenance.raw_ts, provenance.raw_tz, file_hashes[provenance.file_path])).lastrowid

        def insert_attachments(message_id: int, message: MessageRec, blobs: dict[int, str | None]) -> None:
            for attachment in message.attachments:
                blob = blobs.get(id(attachment))
                mime = attachment.mime or mimetypes.guess_type(attachment.name)[0] or ""
                db.execute(
                    "INSERT INTO attachment(message_id, blob_sha256, name, mime, size, content_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (message_id, blob, attachment.name, mime, case.blobs.path_for(blob).stat().st_size if blob else None, attachment.content_id))

        def insert_reactions(conversation: ConversationRec, pending: list[tuple[int, MessageRec]]) -> None:
            # After the conversation's messages, so a reactor whose first message comes later is still linked to their account.
            for message_id, message in pending:
                result.reactions += store_reactions(db, conversation.platform, message_id, message.reactions)

        def complete_attachments(message_id: int, plan: list) -> None:
            for row_id, attachment, blob in plan:
                mime = attachment.mime or mimetypes.guess_type(attachment.name)[0] or ""
                size = case.blobs.path_for(blob).stat().st_size
                if row_id is None:
                    db.execute(
                        "INSERT INTO attachment(message_id, blob_sha256, name, mime, size, content_id, added_by_source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (message_id, blob, attachment.name, mime, size, attachment.content_id, source_id))
                else:
                    db.execute(
                        """UPDATE attachment SET prior_name = name, prior_mime = mime, blob_sha256 = ?, name = ?, mime = ?, size = ?,
                           added_by_source = ? WHERE id = ?""", (blob, attachment.name or "", mime, size, source_id, row_id))
                result.attachments_added += 1

        def take_earlier_copy(candidates: list[int], message: MessageRec, blobs: dict[int, str | None]) -> int | None:
            """Which of the stored messages with the same time, sender and text this one repeats, if any; files the
            stored one is missing are added to it."""
            incoming = [(a, blobs[id(a)]) for a in message.attachments if blobs.get(id(a))]
            best = None
            for message_id in candidates:
                stored = db.execute("SELECT id, blob_sha256, name FROM attachment WHERE message_id = ? ORDER BY id", (message_id,)).fetchall()
                if incoming:
                    plan = plan_attachments(stored, incoming)
                    cost = None if plan is None else len(plan)
                else:  # nothing to add: leave the copies that have files for the ones that bring them
                    plan, cost = [], sum(1 for r in stored if r["blob_sha256"])
                if cost is not None and (best is None or cost < best[0]):
                    best = (cost, message_id, plan)
            if best is None:
                return None
            candidates.remove(best[1])
            complete_attachments(best[1], best[2])
            return best[1]

        def chat_conversation(conversation: ConversationRec) -> int:
            known = db.execute("SELECT id FROM conversation WHERE platform = ? AND external_id = ?", (conversation.platform, conversation.external_id)).fetchone()
            if known:
                return known["id"]
            return db.execute(
                "INSERT INTO conversation(source_id, platform, external_id, title, is_group) VALUES (?, ?, ?, ?, ?)",
                (source_id, conversation.platform, conversation.external_id, conversation.title, int(conversation.is_group))).lastrowid

        def ingest_chat(conversation: ConversationRec, blobs: dict[int, str | None]) -> None:
            conversation_id = chat_conversation(conversation)
            store_members(db, conversation_id, conversation.members)
            already: dict[tuple, list[int]] = {}
            for r in db.execute("SELECT id, ts, sender, body FROM message WHERE conversation_id = ? ORDER BY id", (conversation_id,)):
                already.setdefault((r["ts"], r["sender"], r["body"]), []).append(r["id"])
            pending_reactions: list[tuple[int, MessageRec]] = []
            speakers = list(dict.fromkeys(m.sender for m in conversation.messages if not m.system))
            counterparts = [s for s in speakers if normalize_name(s) not in owners]
            if not counterparts and conversation.partner and not conversation.is_group and normalize_name(conversation.partner) not in owners:
                counterparts = [conversation.partner]  # e.g. a chat holding only a call: the title still names the other side
            # In a one-to-one chat every message belongs to the counterpart's timeline, both directions.
            one_to_one = not conversation.is_group and len(counterparts) == 1
            sender_ids = {m.sender: m.sender_id for m in conversation.messages if m.sender_id}
            for message in conversation.messages:
                signature = (message.ts, message.sender, message.body)
                existing_id = take_earlier_copy(already[signature], message, blobs) if already.get(signature) else None
                if existing_id is not None:  # present from an earlier import: keep the first copy, completed with its files
                    result.messages_skipped += 1
                    if message.reactions:
                        pending_reactions.append((existing_id, message))
                    continue
                provenance_id = insert_provenance(message)
                sender_owner = normalize_name(message.sender) in owners
                if message.system:
                    direction, sender_account = "system", None
                else:
                    direction = "out" if sender_owner else "in"
                    sender_account = account_for(conversation.platform, message.sender, message.sender_id)
                if one_to_one:
                    person_id = person_of(account_for(conversation.platform, counterparts[0], sender_ids.get(counterparts[0], "")), counterparts[0])
                elif message.system or sender_owner:
                    person_id = None
                else:
                    person_id = person_of(sender_account, message.sender)
                message_id = db.execute(
                    """INSERT INTO message(conversation_id, person_id, sender_account_id, ts, direction, kind, body, sender, conversation, provenance_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (conversation_id, person_id, sender_account, message.ts, direction, message.kind, message.body, message.sender,
                     conversation.title, provenance_id)).lastrowid
                result.messages += 1
                insert_attachments(message_id, message, blobs)
                if message.reactions:
                    pending_reactions.append((message_id, message))
            insert_reactions(conversation, pending_reactions)

        def email_conversation(conversation: ConversationRec) -> int:
            """A thread joins an earlier conversation when any of its Message-IDs is already known."""
            for start in range(0, len(conversation.link_ids), 500):
                chunk = conversation.link_ids[start:start + 500]
                found = db.execute(
                    f"SELECT m.conversation_id FROM email_meta e JOIN message m ON m.id = e.message_id WHERE e.message_id_hdr IN ({','.join('?' * len(chunk))}) LIMIT 1",
                    chunk).fetchone()
                if found:
                    return found["conversation_id"]
            return chat_conversation(conversation)

        def is_owner_participant(address: str, name: str) -> bool:
            return address in owner_ids or (bool(name) and normalize_name(name) in owners)

        def ingest_email(conversation: ConversationRec, blobs: dict[int, str | None]) -> None:
            conversation_id = email_conversation(conversation)
            for message in conversation.messages:
                email = message.email
                assert email is not None
                if email.message_id:
                    duplicate = email.message_id in seen_email_ids or db.execute(
                        "SELECT 1 FROM email_meta WHERE message_id_hdr = ? LIMIT 1", (email.message_id,)).fetchone()
                    seen_email_ids.add(email.message_id)
                else:
                    duplicate = db.execute(
                        "SELECT 1 FROM email_meta e JOIN message m ON m.id = e.message_id WHERE m.ts = ? AND e.from_addr = ? AND e.subject = ? LIMIT 1",
                        (message.ts, message.sender_id, email.subject)).fetchone()
                if duplicate:
                    result.messages_skipped += 1
                    continue
                provenance_id = insert_provenance(message)
                sender_is_owner = is_owner_participant(message.sender_id, message.sender if message.sender != message.sender_id else "")
                participants = []
                for p in email.participants:
                    owner = is_owner_participant(p.address, p.name)
                    account = account_for("email", p.name or p.address, p.address, person_label(p.name, p.address), owner)
                    participants.append((p, owner, account))
                sender_account = next((a for p, _o, a in participants if p.role == "from"), None)
                counterparts = [(p, a) for p, owner, a in participants if not owner]
                if sender_is_owner:
                    primary = next(((p, a) for p, a in counterparts if p.role in ("to", "cc", "bcc")), None)
                else:
                    primary = next(((p, a) for p, a in counterparts if p.role == "from"), None)
                person_id = person_of(primary[1], person_label(primary[0].name, primary[0].address)) if primary else None
                message_id = db.execute(
                    """INSERT INTO message(conversation_id, person_id, sender_account_id, ts, direction, kind, body, sender, conversation, provenance_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (conversation_id, person_id, sender_account, message.ts, "out" if sender_is_owner else "in", "email", message.body,
                     message.sender, email.subject or conversation.title, provenance_id)).lastrowid
                for p, a in counterparts:
                    db.execute("INSERT OR IGNORE INTO message_participant(message_id, account_id, person_id, role) VALUES (?, ?, ?, ?)",
                               (message_id, a, person_of(a, person_label(p.name, p.address)), p.role))
                as_json = lambda role: json.dumps([{"name": p.name, "addr": p.address} for p, _o, _a in participants if p.role == role], ensure_ascii=False)  # noqa: E731
                db.execute(
                    "INSERT INTO email_meta(message_id, subject, message_id_hdr, in_reply_to, refs, labels, to_json, cc_json, from_addr) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (message_id, email.subject, email.message_id, email.in_reply_to, " ".join(email.references), email.labels,
                     as_json("to"), as_json("cc"), message.sender_id))
                result.messages += 1
                insert_attachments(message_id, message, blobs)

        total = len(iterator) if isinstance(iterator, list) else None
        for conversation in iterator:
            blobs = store_attachments(conversation)
            result.conversations += 1
            (ingest_email if conversation.platform == "email" else ingest_chat)(conversation, blobs)
            report("store", {"conversations": result.conversations, "total": total, "messages": result.messages,
                             "skipped": result.messages_skipped, "attachments": result.attachments_stored,
                             "current": conversation.title})
        report("finish", {"conversations": result.conversations, "messages": result.messages})
        for contact in (importer.iter_contacts(evidence) if hasattr(importer, "iter_contacts") else ()):
            value = normalize_phone(contact.value) if contact.kind == "phone" else contact.value.strip().lower()
            if contact.kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value or ""):
                value = None
            if value and contact.name and db.execute(
                    "INSERT OR IGNORE INTO address_book_entry(source_id, platform, name, kind, value, raw, account_identifier) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (source_id, contact.platform, contact.name, contact.kind, value, contact.value, contact.account_identifier)).rowcount:
                result.contacts += 1
        # People the evidence names as its owner who were already in the case, even if they do not speak in this import.
        for key in owners:
            newly_owner.update(p for p in namesakes.get(key, []) if _is_plain_contact(p))
        for address in owner_ids:
            row = db.execute("SELECT c.person_id FROM account a JOIN contact c ON c.account_id = a.id WHERE a.platform = 'email' AND a.identifier = ?", (address,)).fetchone()
            if row and row["person_id"] is not None and _is_plain_contact(row["person_id"]):
                newly_owner.add(row["person_id"])
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    if newly_owner:
        # This import revealed that people already in the case are the owner. Re-derive direction for what was imported before,
        # as one logged, undoable operation.
        owners_now = sorted({r["id"] for r in db.execute("SELECT id FROM person WHERE is_owner = 1 AND merged_into IS NULL")} | newly_owner)
        apply_owner(db, case.audit, owners_now, actor="import", note=f"felismerve az importáláskor ({importer.kind})")
    case.audit.append("import", {
        "kind": importer.kind, "path": evidence.label, "sha256": digest, "conversations": result.conversations,
        "messages": result.messages, "attachments_stored": result.attachments_stored,
        "attachments_missing": result.attachments_missing, "attachments_omitted": result.attachments_omitted, "contacts": result.contacts,
        "reactions": result.reactions, "attachments_added_to_earlier_messages": result.attachments_added})
    return result


@dataclass
class BackfillResult:
    source_id: int | None              # None: this evidence was never imported into the case
    messages_with_reactions: int = 0   # messages in the evidence that carry reactions
    messages_matched: int = 0          # ... of which were found in the case
    messages_unmatched: int = 0        # ... and not found (e.g. the conversation was never imported)
    reactions_added: int = 0
    reactions_present: int = 0         # already stored, so skipped


def store_members(db, conversation_id: int, names: list[str]) -> int:
    """The chat's member list as the export gives it; a name already stored is skipped. Returns how many were added."""
    added = 0
    for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
        added += db.execute("INSERT OR IGNORE INTO conversation_member(conversation_id, name) VALUES (?, ?)", (conversation_id, name)).rowcount
    return added


@dataclass
class MembersBackfill:
    source_id: int | None
    conversations: int = 0             # conversations of the evidence found in the case
    unmatched: int = 0                 # ... not found (never imported)
    members_added: int = 0


def backfill_members(db, audit, importer: Importer, evidence: Evidence, actor: str = "investigator") -> MembersBackfill:
    """Reads the member lists of evidence imported before they were stored, and adds them to its conversations.

    Nothing else changes: no message, person or account is created; running it again adds nothing. One transaction and
    one audit entry."""
    source_id = find_source(db, importer, evidence)
    result = MembersBackfill(source_id)
    if source_id is None:
        return result
    db.execute("BEGIN IMMEDIATE")
    try:
        for conversation in importer.iter_conversations(evidence):
            if not conversation.members:
                continue
            known = db.execute("SELECT id FROM conversation WHERE platform = ? AND external_id = ?",
                               (conversation.platform, conversation.external_id)).fetchone()
            if known is None:
                result.unmatched += 1
                continue
            result.conversations += 1
            result.members_added += store_members(db, known[0], conversation.members)
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    audit.append("members.backfill", {"kind": importer.kind, "path": evidence.label, "source_id": source_id,
                                      "conversations": result.conversations, "unmatched": result.unmatched,
                                      "members_added": result.members_added}, actor)
    return result


def find_source(db, importer: Importer, evidence: Evidence) -> int | None:
    """The source row of evidence imported earlier: by SHA-256 for files, by path for a folder (which has no single hash)."""
    digest = evidence.source_sha256()
    if digest:
        row = db.execute("SELECT id FROM source WHERE sha256 = ? AND kind = ? ORDER BY id LIMIT 1", (digest, importer.kind)).fetchone()
    else:
        row = db.execute("SELECT id FROM source WHERE sha256 IS NULL AND path = ? AND kind = ? ORDER BY id LIMIT 1",
                         (evidence.label, importer.kind)).fetchone()
    return row["id"] if row else None


def backfill_reactions(case: Case, importer: Importer, evidence: Evidence) -> BackfillResult:
    """Reads the reactions of evidence that was imported before reactions were stored, and adds the missing ones.

    Nothing else changes: no message, person or attachment is created or moved, and running it again adds nothing.
    A message is found by its provenance (same source, file and record) first; a message that an earlier import
    already held was not stored again for this source, so it is found like the import would: in the same
    conversation, by time, sender and text, in order of occurrence. One transaction and one audit entry."""
    db = case.db
    source_id = find_source(db, importer, evidence)
    result = BackfillResult(source_id=source_id)
    if source_id is None:
        return result
    db.execute("BEGIN IMMEDIATE")
    try:
        for conversation in importer.iter_conversations(evidence):
            if conversation.platform == "email" or not any(m.reactions for m in conversation.messages):
                continue
            known = db.execute("SELECT id FROM conversation WHERE platform = ? AND external_id = ?",
                               (conversation.platform, conversation.external_id)).fetchone()
            by_signature: dict[tuple, list[int]] = {}
            if known:
                for r in db.execute("SELECT id, ts, sender, body FROM message WHERE conversation_id = ? ORDER BY id", (known["id"],)):
                    by_signature.setdefault((r["ts"], r["sender"], r["body"]), []).append(r["id"])
            for message in conversation.messages:
                ids = by_signature.get((message.ts, message.sender, message.body), [])
                if not message.reactions:
                    if ids:
                        ids.pop(0)  # keep the occurrence order the import used
                    continue
                exact = known and db.execute(
                    """SELECT m.id FROM message m JOIN provenance p ON p.id = m.provenance_id
                       WHERE m.conversation_id = ? AND m.ts = ? AND p.source_id = ? AND p.file_path = ? AND p.record_id = ? LIMIT 1""",
                    (known["id"], message.ts, source_id, message.provenance.file_path, message.provenance.record_id)).fetchone()
                if exact:
                    message_id = exact["id"]
                    if message_id in ids:
                        ids.remove(message_id)
                else:
                    message_id = ids.pop(0) if ids else None
                result.messages_with_reactions += 1
                if message_id is None:
                    result.messages_unmatched += 1
                    continue
                result.messages_matched += 1
                added = store_reactions(db, conversation.platform, message_id, message.reactions)
                result.reactions_added += added
                result.reactions_present += len(message.reactions) - added
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    case.audit.append("reactions.backfill", {
        "kind": importer.kind, "path": evidence.label, "source_id": source_id, "reactions_added": result.reactions_added,
        "reactions_present": result.reactions_present, "messages_matched": result.messages_matched,
        "messages_unmatched": result.messages_unmatched})
    return result
