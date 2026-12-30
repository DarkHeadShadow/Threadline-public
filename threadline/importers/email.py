"""E-mail: .eml files and mbox files (Gmail Takeout, Thunderbird folders, Apple Mail), however large.

Two passes keep memory flat. Pass 1 walks each mbox once to find message boundaries and reads only the headers; mails
are then grouped into threads (Message-ID / In-Reply-To / References). Pass 2 parses one thread at a time, seeking to
each mail by offset, so a 20 GB mailbox never has to fit in memory.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from email.parser import BytesParser
from email import policy
from zoneinfo import ZoneInfo

from .base import AttachmentRec, ConversationRec, EmailRec, MessageRec, ParticipantRec, ProvenanceRec
from .evidence import Evidence
from .mimeutil import (
    decode_bytes, decode_header_bytes, html_to_text, parse_addresses, parse_date, strip_reply_prefixes,
)

_CHUNK = 8 * 1024 * 1024
_MAX_DEPTH = 10
_HEADER_PEEK = 64 * 1024
_FROM_LINE = re.compile(rb"From \S+ +[A-Za-z]{3} +[A-Za-z]{3} +\d{1,2} +\d{1,2}:\d{2}")
_FROM_LINE_LOOSE = re.compile(rb"From \S+[^\n]*\n")
_ID = re.compile(r"<([^<>\s]+)>")
_SENT_FOLDERS = {"sent", "sent items", "sent mail", "elküldött", "elküldött elemek", "elküldött levelek", "outbox"}
_SENT_LABELS = {"sent", "elküldött", "elküldött levelek", "elküldött elemek"}


@dataclass
class _Entry:
    source: str                      # logical path of the file holding the mail
    offset: int                      # where the mail starts (for mbox: the "From " line)
    length: int
    is_mbox: bool
    message_id: str = ""
    in_reply_to: str = ""
    references: list[str] = field(default_factory=list)
    delivered_to: list[str] = field(default_factory=list)
    labels: str = ""
    sender: str = ""
    recipients: list[str] = field(default_factory=list)

    @property
    def ids(self) -> list[str]:
        return [i for i in dict.fromkeys([self.message_id, self.in_reply_to, *self.references]) if i]


def _raw_headers(head: bytes) -> dict[str, list[bytes]]:
    message = BytesParser(policy=policy.compat32).parsebytes(head, headersonly=True)
    headers: dict[str, list[bytes]] = {}
    for name, value in message.raw_items():
        headers.setdefault(name.lower(), []).append(value.encode("ascii", "surrogateescape") if isinstance(value, str) else bytes(value))
    return headers


def _first(headers: dict[str, list[bytes]], name: str) -> bytes:
    values = headers.get(name)
    return values[0] if values else b""


def _ids_in(raw: bytes) -> list[str]:
    return _ID.findall(raw.decode("latin-1"))


def find_mbox_offsets(path, size: int = 0) -> list[int]:
    """Byte offsets of every "From " separator line.

    A separator starts a line and either looks like a classic mbox From_ line (sender plus asctime date), or follows a blank
    line (or the start of the file) and starts with "From ". Body lines that begin with "From " are escaped by the mailer
    (">From ") and so never qualify.
    """
    offsets: list[int] = []
    position = 0
    previous_blank = True
    with open(path, "rb", buffering=_CHUNK) as handle:
        for line in handle:
            if line.startswith(b"From ") and (_FROM_LINE.match(line) or (previous_blank and _FROM_LINE_LOOSE.match(line))):
                offsets.append(position)
            previous_blank = line in (b"\n", b"\r\n")
            position += len(line)
    return offsets


class EmailImporter:
    kind = "email"
    hint_kind = "mailbox_headers"

    def __init__(self, timezone: str = "Europe/Budapest") -> None:
        # Mails without a zone in their Date header are assumed to be local time; that is recorded in the provenance.
        self.zone = ZoneInfo(timezone)
        self._scans: dict[int, list[_Entry]] = {}

    # -- discovery ------------------------------------------------------------------------------------------

    @staticmethod
    def _sources(evidence: Evidence) -> list[tuple[str, bool]]:
        found = []
        for logical in evidence.files:
            base = logical.rsplit("/", 1)[-1]
            lowered = base.lower()
            if lowered.endswith(".eml"):
                found.append((logical, False))
            elif lowered.endswith((".mbox", ".mbx")):
                found.append((logical, True))
            elif "." not in base:
                with evidence.open(logical) as handle:
                    if handle.read(5) == b"From ":
                        found.append((logical, True))
        return found

    def detect(self, evidence: Evidence) -> bool:
        return bool(self._sources(evidence))

    # -- pass 1 ---------------------------------------------------------------------------------------------

    def _scan(self, evidence: Evidence) -> list[_Entry]:
        cached = self._scans.get(id(evidence))
        if cached is not None:
            return cached
        entries: list[_Entry] = []
        for logical, is_mbox in self._sources(evidence):
            path = evidence.local_path(logical)
            size = path.stat().st_size
            if is_mbox:
                offsets = find_mbox_offsets(path, size)
                bounds = list(zip(offsets, [*offsets[1:], size]))
            else:
                bounds = [(0, size)]
            with open(path, "rb") as handle:
                for start, end in bounds:
                    entries.append(self._index(handle, logical, start, end - start, is_mbox))
        self._scans[id(evidence)] = entries
        return entries

    @staticmethod
    def _index(handle, logical: str, start: int, length: int, is_mbox: bool) -> _Entry:
        handle.seek(start)
        head = handle.read(min(length, _HEADER_PEEK))
        while length > len(head) and not re.search(rb"\r?\n\r?\n", head):  # very long Received chains need more than the first peek
            more = handle.read(min(length - len(head), _HEADER_PEEK * 4))
            if not more:
                break
            head += more
        if is_mbox:
            head = head.split(b"\n", 1)[1] if b"\n" in head else b""
        headers = _raw_headers(head)
        entry = _Entry(source=logical, offset=start, length=length, is_mbox=is_mbox)
        ids = _ids_in(_first(headers, "message-id"))
        entry.message_id = ids[0] if ids else ""
        reply = _ids_in(_first(headers, "in-reply-to"))
        entry.in_reply_to = reply[0] if reply else ""
        entry.references = _ids_in(_first(headers, "references"))
        for name in ("delivered-to", "x-original-to"):
            entry.delivered_to += [a for _n, a in parse_addresses(b", ".join(headers.get(name, [])))]
        entry.labels = decode_header_bytes(_first(headers, "x-gmail-labels"))
        sender = parse_addresses(_first(headers, "from"))
        entry.sender = sender[0][1] if sender else ""
        for name in ("to", "cc"):
            entry.recipients += [a for _n, a in parse_addresses(b", ".join(headers.get(name, [])))]
        return entry

    # -- owner ----------------------------------------------------------------------------------------------

    def owner_hints(self, evidence: Evidence) -> list[str]:
        entries = self._scan(evidence)
        if not entries:
            return []
        hints: Counter = Counter()
        for entry in entries:
            for address in set(entry.delivered_to):
                hints[address] += 1
        owners = [a for a, count in hints.items() if count >= 0.2 * max(hints.values())] if hints else []
        for entry in entries:
            folder = entry.source.rsplit("/", 1)[-1].lower()
            labels = {part.strip().lower() for part in entry.labels.split(",")}
            if entry.sender and (folder in _SENT_FOLDERS or labels & _SENT_LABELS):
                owners.append(entry.sender)
        if not owners:  # last resort: the address that appears in most mails
            seen: Counter = Counter()
            for entry in entries:
                for address in {entry.sender, *entry.recipients}:
                    if address:
                        seen[address] += 1
            if seen:
                top, count = seen.most_common(1)[0]
                if count >= 0.4 * len(entries):
                    owners.append(top)
        return list(dict.fromkeys(owners))

    # -- pass 2 ---------------------------------------------------------------------------------------------

    def iter_conversations(self, evidence: Evidence) -> Iterator[ConversationRec]:
        entries = self._scan(evidence)
        parent: dict[str, str] = {}

        def find(item: str) -> str:
            while parent.setdefault(item, item) != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        for number, entry in enumerate(entries):
            ids = entry.ids or [f"noid:{entry.source}:{entry.offset}"]
            for other in ids[1:]:
                parent[find(other)] = find(ids[0])
            find(ids[0])
        groups: dict[str, list[_Entry]] = {}
        for entry in entries:
            ids = entry.ids or [f"noid:{entry.source}:{entry.offset}"]
            groups.setdefault(find(ids[0]), []).append(entry)
        seen_ids: set[str] = set()
        handles: dict[str, object] = {}
        try:
            for members in groups.values():
                messages: list[MessageRec] = []
                links: set[str] = set()
                for entry in sorted(members, key=lambda e: (e.source, e.offset)):
                    links.update(entry.ids)
                    if entry.message_id:
                        if entry.message_id in seen_ids:
                            continue  # the same mail under another Gmail label or in another folder
                        seen_ids.add(entry.message_id)
                    handle = handles.get(entry.source)
                    if handle is None:
                        handle = handles[entry.source] = open(evidence.local_path(entry.source), "rb")
                    message = self._message(handle, entry)
                    if message is not None:
                        messages.append(message)
                if not messages:
                    continue
                messages.sort(key=lambda m: m.ts)
                first = messages[0].email
                root = min(links) if links else f"noid:{members[0].source}:{members[0].offset}"
                yield ConversationRec(
                    platform="email", external_id=f"email:{root}", title=strip_reply_prefixes(first.subject if first else "") or "(nincs tárgy)",
                    is_group=False, messages=messages, link_ids=sorted(links))
        finally:
            for handle in handles.values():
                handle.close()  # type: ignore[attr-defined]

    def _message(self, handle, entry: _Entry) -> MessageRec | None:
        handle.seek(entry.offset)
        data = handle.read(entry.length)
        from_line = b""
        if entry.is_mbox:
            from_line, _, data = data.partition(b"\n")
            data = re.sub(rb"(?m)^>(>*From )", rb"\1", data)  # mboxrd: undo the ">From " escaping of body lines
        message = BytesParser(policy=policy.compat32).parsebytes(data)
        headers: dict[str, list[bytes]] = {}
        for name, value in message.raw_items():
            headers.setdefault(name.lower(), []).append(value.encode("ascii", "surrogateescape") if isinstance(value, str) else bytes(value))

        senders = parse_addresses(_first(headers, "from"))
        sender_name, sender_address = senders[0] if senders else ("", "")
        participants: list[ParticipantRec] = []
        if sender_address:
            participants.append(ParticipantRec(sender_address, sender_name, "from"))
        for role, header in (("to", "to"), ("cc", "cc"), ("bcc", "bcc")):
            for name, address in parse_addresses(b", ".join(headers.get(header, []))):
                participants.append(ParticipantRec(address, name, role))
        subject = decode_header_bytes(_first(headers, "subject")).strip()

        when, raw_date, zone_note = self._date(headers, from_line)
        if when is None:
            return None
        ts = int(when.timestamp() * 1000)

        texts, htmls, attachments = [], [], []
        self._walk(message, 0, texts, htmls, attachments)
        body = "\n\n".join(t for t in texts if t.strip()).strip()
        if not body and htmls:
            body = html_to_text("\n".join(htmls))
        for html in htmls:  # keep the original formatting for the sandboxed "original view"
            attachments.append(AttachmentRec(name="eredeti.html", data=html.encode("utf-8"), mime="text/html; charset=utf-8", kind="html"))

        email = EmailRec(
            subject=subject, message_id=entry.message_id, in_reply_to=entry.in_reply_to, references=entry.references,
            labels=entry.labels, participants=participants)
        return MessageRec(
            ts=ts, sender=sender_name or sender_address or "(ismeretlen feladó)", sender_id=sender_address, body=body, kind="email", email=email,
            attachments=attachments,
            provenance=ProvenanceRec(file_path=entry.source, record_id=f"offset {entry.offset}" + (f" · {entry.message_id}" if entry.message_id else ""),
                                     raw_ts=raw_date, raw_tz=zone_note))

    # -- parts ----------------------------------------------------------------------------------------------

    def _date(self, headers: dict[str, list[bytes]], from_line: bytes) -> tuple[datetime | None, str, str]:
        raw = decode_header_bytes(_first(headers, "date")).strip()
        parsed, has_zone = parse_date(raw)
        note = "from the Date header"
        if parsed is None and from_line:  # fallback 1: the mbox "From " line
            stamp = re.sub(rb"^From \S+\s+", b"", from_line).strip().decode("latin-1")
            for fmt in ("%a %b %d %H:%M:%S %Y", "%a %b %d %H:%M:%S %z %Y"):
                try:
                    parsed, has_zone = datetime.strptime(re.sub(r"\s+", " ", stamp), fmt), "%z" in fmt
                    raw, note = stamp, "Date header missing; taken from the mbox From line"
                    break
                except ValueError:
                    continue
        if parsed is None:  # fallback 2: the newest Received header
            for received in headers.get("received", []):
                _, _, tail = received.rpartition(b";")
                parsed, has_zone = parse_date(tail.decode("latin-1").strip())
                if parsed is not None:
                    raw, note = tail.decode("latin-1").strip(), "Date header missing; taken from a Received header"
                    break
        if parsed is None:
            return None, raw, ""
        if not has_zone:
            parsed = parsed.replace(tzinfo=self.zone)
            note = f"{self.zone.key} (assumed); {note}"
        return parsed, raw, note

    def _walk(self, part, depth: int, texts: list[str], htmls: list[str], attachments: list[AttachmentRec]) -> None:
        content_type = part.get_content_type()
        if content_type == "message/rfc822":
            inner = part.get_payload()
            blob = b"".join(m.as_bytes() for m in inner) if isinstance(inner, list) else b""
            title = ""
            if isinstance(inner, list) and inner:
                for key, value in inner[0].raw_items():
                    if key.lower() == "subject":
                        title = decode_header_bytes(value.encode("ascii", "surrogateescape") if isinstance(value, str) else bytes(value))
                        break
            title = re.sub(r'[\\/:*?"<>|\r\n]+', " ", title).strip()
            attachments.append(AttachmentRec(name=f"{title or 'továbbított levél'}.eml", data=blob, mime="message/rfc822"))
            return
        if part.is_multipart():
            if depth >= _MAX_DEPTH:
                return
            for sub in part.get_payload():
                self._walk(sub, depth + 1, texts, htmls, attachments)
            return
        name = self._filename(part)
        disposition = (part.get("Content-Disposition") or "").split(";")[0].strip().lower()
        payload = part.get_payload(decode=True) or b""
        if content_type in ("text/plain", "text/html") and not name and disposition != "attachment":
            text = decode_bytes(payload, part.get_content_charset())
            (texts if content_type == "text/plain" else htmls).append(text)
            return
        cid = (part.get("Content-ID") or "").strip().strip("<>").strip()
        if not name:
            extension = (content_type.split("/")[-1] or "bin").split("+")[0]
            name = f"{cid or 'melléklet'}.{extension}" if "." not in (cid or "") else cid
        attachments.append(AttachmentRec(name=name, data=payload, mime=content_type, content_id=cid))

    @staticmethod
    def _filename(part) -> str:
        name = part.get_filename()
        if not name:
            return ""
        if isinstance(name, tuple):  # an undecoded RFC 2231 triple
            name = str(name[2])
        try:
            raw = name.encode("ascii", "surrogateescape")
        except UnicodeEncodeError:
            return name.strip()
        return decode_header_bytes(raw).strip()

