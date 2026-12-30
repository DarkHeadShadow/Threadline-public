"""WhatsApp "Export chat" (.txt, usually zipped with media): iOS, Android, English and Hungarian variants."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .base import AttachmentRec, ContactRec, ConversationRec, MessageRec, ProvenanceRec
from .evidence import Evidence, decode_text

INVISIBLE = re.compile("[‎‏‪-‮⁦-⁩]")
_BRACKET = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
_STAMP = re.compile(r"^(.*?)\s*,?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?$", re.IGNORECASE)
_FORWARD = re.compile(r"^\[(Sokszor továbbítva|Továbbítva|Forwarded many times|Forwarded)\]\s*", re.IGNORECASE)
_OMITTED = re.compile(
    r"^<(?:(?:media|média) (?:omitted|kihagyva)|(?P<word>[^\W\d_]+) (?:omitted|kihagyva|nélkül))>[ \t]*(?P<name>[^\n]*)$",
    re.IGNORECASE | re.UNICODE)
_BARE_OMITTED = re.compile(r"^(?:image omitted|kép kihagyva)$", re.IGNORECASE)
_ALBUM = re.compile(r"^<(?:album típusú üzenet|album message)>$", re.IGNORECASE)
_IOS_ATTACHMENT = re.compile(r"^<(?:attached|csatolva):\s*([^>]+)>(?:\r?\n[\s\S]*)?$", re.IGNORECASE)
_ANDROID_ATTACHMENT = re.compile(r"^(.+?)\s+\((?:file attached|fájl csatolva)\)(?:\r?\n[\s\S]*)?$", re.IGNORECASE)
_ENCRYPTION_NOTICE = re.compile(r"end-to-end encrypted|végponttól végpontig titkosított|végpontok közötti titkosítás", re.IGNORECASE)
_MEDIA_FILE = re.compile(
    r"^WhatsApp (Image|Video|Audio|Document|Sticker) (\d{4})-(\d{2})-(\d{2}) at (\d{1,2})\.(\d{2})\.(\d{2})(?: (\d+))?(?:\.\w+)?$",
    re.IGNORECASE)
_KINDS = {
    "kép": "image", "image": "image", "photo": "image", "gif": "image", "videó": "video", "video": "video",
    "hang": "audio", "audio": "audio", "dokumentum": "document", "document": "document", "matrica": "sticker", "sticker": "sticker",
}


@dataclass
class _Line:
    first: int
    second: int
    third: int
    year_first: bool
    hour: int
    minute: int
    second_of_minute: int
    meridiem: str | None
    raw: str
    tail: str


def _parse_line(line: str) -> _Line | None:
    clean = INVISIBLE.sub("", line).replace(" ", " ").lstrip()
    bracket = _BRACKET.match(clean)
    if bracket:
        prefix, tail = bracket.group(1), bracket.group(2)
    else:
        separator = clean.find(" - ")
        if separator < 0:
            return None
        prefix, tail = clean[:separator], clean[separator + 3:]
    stamp = _STAMP.match(prefix)
    if not stamp:
        return None
    parts = [p.strip() for p in re.split(r"[./-]\s*", stamp.group(1).strip()) if p.strip()]
    if len(parts) != 3 or not all(re.fullmatch(r"\d{1,4}", p) for p in parts):
        return None
    year_first = len(parts[0]) == 4
    if not year_first and len(parts[2]) not in (2, 4):
        return None
    meridiem = stamp.group(5).upper() if stamp.group(5) else None
    hour = int(stamp.group(2))
    if meridiem and not 1 <= hour <= 12:
        return None
    numbers = [int(p) for p in parts]
    return _Line(numbers[0], numbers[1], numbers[2], year_first, hour, int(stamp.group(3)), int(stamp.group(4) or 0), meridiem, prefix, tail)


def _date_order(lines: list[_Line]) -> str:
    """'ymd' | 'dmy' | 'mdy', decided once per file from the lines whose order is unambiguous."""
    if any(line.year_first for line in lines):
        return "ymd"
    day_first = sum(1 for line in lines if line.first > 12)
    month_first = sum(1 for line in lines if line.second > 12)
    if day_first != month_first:
        return "dmy" if day_first > month_first else "mdy"
    # No evidence: a 12-hour clock (AM/PM) is the US convention, month first; otherwise day first.
    return "mdy" if any(line.meridiem for line in lines) else "dmy"


def _to_local(line: _Line, order: str) -> datetime | None:
    if order == "ymd":
        year, month, day = line.first, line.second, line.third
    else:
        year = line.third + 2000 if line.third < 100 else line.third
        day, month = (line.first, line.second) if order == "dmy" else (line.second, line.first)
    hour = line.hour
    if line.meridiem:
        hour = hour % 12 + (12 if line.meridiem == "PM" else 0)
    try:
        return datetime(year, month, day, hour, line.minute, line.second_of_minute)
    except ValueError:
        return None


def _partner_from_path(path: str) -> str | None:
    for part in reversed(re.split(r"[!/]", path)):
        stem = re.sub(r"\.(?:zip|txt)$", "", part, flags=re.IGNORECASE)
        match = re.search(r"WhatsApp\s+Chat\s+(?:with\s+|-\s*)(.+)$", stem, re.IGNORECASE) or re.search(r"WhatsApp-csevegés\s*[–-]\s*(.+)$", stem, re.IGNORECASE)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def _group_title_from_path(path: str) -> str | None:
    for part in re.split(r"[!/]", path):
        match = re.match(r"^WhatsApp-csevegés\s*[–-]\s*(.+)$", part, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def looks_like_whatsapp(text: str) -> bool:
    return any(_parse_line(line) for line in text.splitlines()[:40])


class WhatsAppImporter:
    kind = "whatsapp"
    hint_kind = "whatsapp_partner"

    def __init__(self, timezone: str = "Europe/Budapest") -> None:
        # WhatsApp writes local wall-clock time without a zone, so one must be assumed (and is recorded as assumed).
        self.zone = ZoneInfo(timezone)

    def _txt_files(self, evidence: Evidence) -> list[str]:
        found = []
        for logical in evidence.files:
            if logical.lower().endswith(".txt"):
                with evidence.open(logical) as handle:
                    head = handle.read(32_768)
                if looks_like_whatsapp(decode_text(head)):
                    found.append(logical)
        return found

    def detect(self, evidence: Evidence) -> bool:
        return bool(self._txt_files(evidence))

    def iter_contacts(self, evidence: Evidence) -> Iterator[ContactRec]:
        """Contact cards (.vcf) that were shared in the chat: a name and number someone chose to send. WhatsApp exports no address book."""
        from .contacts import contact_records
        from .vcard import parse_contacts_file
        for logical in evidence.files:
            if logical.lower().endswith(".vcf"):
                yield from contact_records("whatsapp", logical, parse_contacts_file(evidence.read(logical), logical))

    def iter_conversations(self, evidence: Evidence) -> Iterator[ConversationRec]:
        index = evidence.index_by_name()
        media = self._media_by_stamp(evidence)
        for path in self._txt_files(evidence):
            yield self._conversation(evidence, path, index, media)

    # -- internals -----------------------------------------------------------------------------------------

    @staticmethod
    def _media_by_stamp(evidence: Evidence) -> dict[tuple[str, datetime], list[str]]:
        pools: dict[tuple[str, datetime], list[tuple[int, str]]] = {}
        for logical in evidence.files:
            match = _MEDIA_FILE.match(logical.rsplit("/", 1)[-1])
            if not match:
                continue
            kind = _KINDS[match.group(1).lower()]
            when = datetime(int(match.group(2)), int(match.group(3)), int(match.group(4)), int(match.group(5)), int(match.group(6)), int(match.group(7)))
            pools.setdefault((kind, when), []).append((int(match.group(8) or 1), logical))
        return {key: [p for _n, p in sorted(value)] for key, value in pools.items()}

    @staticmethod
    def _resolve(name: str, chat_path: str, index: dict[str, list[str]]) -> str | None:
        candidates = index.get(name.replace("\\", "/").rsplit("/", 1)[-1].lower(), [])
        if not candidates:
            return None
        chat_dir = chat_path.rsplit("/", 1)[0] if "/" in chat_path else ""
        return max(candidates, key=lambda c: (c.startswith(chat_dir + "/") if chat_dir else False, len(_common_suffix(c.lower(), name.lower()))))

    def _conversation(self, evidence: Evidence, path: str, index: dict[str, list[str]], media: dict) -> ConversationRec:
        text = decode_text(evidence.read(path))
        raw_lines = text.split("\n")
        raw_lines = [line[:-1] if line.endswith("\r") else line for line in raw_lines]
        parsed = [_parse_line(line) for line in raw_lines]
        order = _date_order([p for p in parsed if p])
        used: dict[str, int] = {}
        entries: list[dict] = []
        for number, (line, entry) in enumerate(zip(raw_lines, parsed), start=1):
            if entry is None:
                if entries and INVISIBLE.sub("", line):
                    entries[-1]["text"] += "\n" + INVISIBLE.sub("", line)
                continue
            colon = entry.tail.find(": ")
            sender = entry.tail[:colon] if 0 < colon <= 100 else ""
            entries.append({
                "line": number, "entry": entry, "sender": sender,
                "text": entry.tail[colon + 2:] if sender else entry.tail,
            })

        messages: list[MessageRec] = []
        for item in entries:
            entry: _Line = item["entry"]
            local = _to_local(entry, order)
            if local is None:
                continue
            message = self._message(item, local, path, index, media, used)
            if message is not None:
                messages.append(message)
        messages.sort(key=lambda m: m.ts)

        partner = _partner_from_path(path)
        group_title = _group_title_from_path(path)
        senders = list(dict.fromkeys(m.sender for m in messages if not m.system))
        owner_hints: list[str] = []
        if partner and len(senders) == 2:
            owner_hints = [s for s in senders if s.casefold() != partner.casefold()]
        return ConversationRec(
            platform="whatsapp", external_id=path, title=group_title or partner or path.rsplit("/", 1)[-1],
            is_group=len(senders) > 2, messages=messages, owner_hints=owner_hints, partner=partner)

    def _message(self, item: dict, local: datetime, path: str, index: dict[str, list[str]], media: dict, used: dict[str, int]) -> MessageRec | None:
        entry: _Line = item["entry"]
        text: str = item["text"]
        attachments: list[AttachmentRec] = []
        system = not item["sender"]
        if _ENCRYPTION_NOTICE.search(text):
            system = True
        forwarded = ""
        tag = _FORWARD.match(text)
        if tag:
            forwarded = tag.group(1)
            text = text[tag.end():]
        stripped = text.strip()
        omitted = _OMITTED.match(stripped)
        if omitted or _BARE_OMITTED.match(stripped):
            word = (omitted.group("word") or "kép").casefold() if omitted else "kép"
            kind = _KINDS.get(word, "")
            name = (omitted.group("name") or "").strip() if omitted else ""
            attachment = AttachmentRec(name=name, omitted=True, kind=kind)
            if kind:
                pool = media.get((kind, local))
                if pool:
                    taken = used.get(f"{kind}|{local}", 0)
                    if taken < len(pool):
                        attachment.evidence_path = pool[taken]
                        attachment.name = pool[taken].rsplit("/", 1)[-1]
                        attachment.omitted = False
                        used[f"{kind}|{local}"] = taken + 1
            attachments.append(attachment)
            text = ""
        elif _ALBUM.match(stripped):
            return None  # the album header has no content of its own; its media arrive as separate messages
        else:
            reference = _IOS_ATTACHMENT.match(text) or _ANDROID_ATTACHMENT.match(text)
            if reference:
                name = reference.group(1).strip()
                attachments.append(AttachmentRec(name=name, evidence_path=self._resolve(name, path, index)))
                newline = text.find("\n")
                text = text[newline + 1:] if newline >= 0 else ""
        if forwarded and text.strip():
            text = f"[{forwarded}] {text}"
        ts = int(local.replace(tzinfo=self.zone).timestamp() * 1000)
        return MessageRec(
            ts=ts, sender=item["sender"] or "Rendszerüzenet", body=text.strip(),
            provenance=ProvenanceRec(file_path=path, record_id=f"line {item['line']}", raw_ts=entry.raw, raw_tz=f"{self.zone.key} (assumed)"),
            kind="system" if system else "text", system=system, attachments=attachments)


def _common_suffix(a: str, b: str) -> str:
    count = 0
    while count < min(len(a), len(b)) and a[-1 - count] == b[-1 - count]:
        count += 1
    return a[len(a) - count:]
