"""The importer contract.

An importer reads evidence (never writes to it) and yields neutral records. It does not touch the
database: core/ingest.py stores the records, hashes attachments into the blob store and writes provenance.

    detect(evidence) -> bool            does this importer recognise the evidence?
    iter_conversations(evidence)        yields ConversationRec; may be a lazy generator (large mailboxes)
    owner_hints(evidence) -> list[str]  optional: display names / e-mail addresses of the evidence owner, known up front
    iter_contacts(evidence)             optional: the owner's address book (ContactRec); stored, never turned into people
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from .evidence import Evidence


@dataclass(frozen=True)
class ProvenanceRec:
    file_path: str            # logical path inside the evidence
    record_id: str = ""       # line number / row id / message id / byte offset in that file
    raw_ts: str = ""          # the timestamp exactly as the source wrote it
    raw_tz: str = ""          # zone information; says "assumed" when the source had none


@dataclass
class AttachmentRec:
    name: str = ""
    evidence_path: str | None = None   # logical path of the file inside the evidence; None = not in the evidence
    data: bytes | None = None          # content that does not exist as a file (an e-mail part)
    mime: str = ""
    omitted: bool = False              # the export deliberately left the media out
    kind: str = ""                     # image | video | audio | document | sticker | html
    content_id: str = ""               # e-mail: the MIME Content-ID without < >, what "cid:" references in the HTML point to


@dataclass(frozen=True)
class ParticipantRec:
    address: str                       # lower-case e-mail address
    name: str = ""                     # display name as written in the header, decoded
    role: str = "to"                   # from | to | cc | bcc


@dataclass
class EmailRec:
    subject: str = ""
    message_id: str = ""
    in_reply_to: str = ""
    references: list[str] = field(default_factory=list)
    labels: str = ""
    participants: list[ParticipantRec] = field(default_factory=list)


@dataclass(frozen=True)
class ContactRec:
    """One address-book entry: a name with a phone number or an e-mail address (kind). Optionally the platform id of the account it belongs to."""
    platform: str                      # where the entry came from: telegram | vcard | google | whatsapp
    name: str
    value: str                         # a phone number or an e-mail address, as written; normalised on storage
    account_identifier: str | None = None
    kind: str = "phone"                # phone | email


@dataclass(frozen=True)
class ReactionRec:
    """One person's emoji reaction to a message. actor '' = the export counted it without naming who."""
    emoji: str
    actor: str = ""
    actor_id: str = ""                 # the platform's stable id for the actor (a Telegram id), when the export gives one
    ts: int | None = None              # UTC milliseconds; None when the export gives no time
    raw_ts: str = ""
    raw_tz: str = ""


@dataclass
class MessageRec:
    ts: int                            # UTC milliseconds
    sender: str
    body: str
    provenance: ProvenanceRec
    kind: str = "text"                 # text | system | call | email
    system: bool = False
    sender_id: str = ""                # the platform's stable id for the sender (an e-mail address, a Telegram id)
    attachments: list[AttachmentRec] = field(default_factory=list)
    email: EmailRec | None = None
    reactions: list[ReactionRec] = field(default_factory=list)


@dataclass
class ConversationRec:
    platform: str
    external_id: str
    title: str
    is_group: bool
    messages: list[MessageRec]
    owner_hints: list[str] = field(default_factory=list)   # display names probably belonging to the evidence owner
    partner: str | None = None
    link_ids: list[str] = field(default_factory=list)      # e-mail: every Message-ID in the thread, to rejoin it across imports
    members: list[str] = field(default_factory=list)       # the chat's members as the export lists them (also those who never wrote)


class Importer(Protocol):
    kind: str

    def detect(self, evidence: Evidence) -> bool: ...

    def iter_conversations(self, evidence: Evidence) -> Iterable[ConversationRec] | Iterator[ConversationRec]: ...
