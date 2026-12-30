"""Facebook Messenger and Instagram ("Download your information", JSON) plus end-to-end encrypted Messenger exports."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator

from .base import AttachmentRec, ConversationRec, MessageRec, ProvenanceRec, ReactionRec
from .evidence import Evidence, decode_text

_LEGACY = re.compile(r'"sender_name"\s*:|"participants"\s*:\s*\[\s*\{')
_E2EE = re.compile(r'"threadName"\s*:|"senderName"\s*:')
_MEDIA_FIELDS = (("photos", "image"), ("videos", "video"), ("audio_files", "audio"), ("files", "document"), ("gifs", "image"))
_UNAVAILABLE_SENDER = "Facebook-felhasználó"
_LINK_WITHOUT_ADDRESS = "[Megosztott link – a Facebook az exportba nem írta bele a címét]"
_EMPTY_RECORD = "[Tartalom nélküli üzenet – az exportban csak a küldő és az időpont szerepel]"


def fix_mojibake(value: str) -> str:
    """Facebook writes UTF-8 bytes as Latin-1 characters ("KovÃ¡cs"); undo that when the text really is UTF-8."""
    if not any("À" <= c <= "ÿ" for c in value):
        return value
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def _thread_key(path: str) -> str:
    """Stable key across the parts of one export: path inside the archive, without message_N.json."""
    logical = path.rsplit("!/", 1)[-1]
    return re.sub(r"/message_\d+\.json$", "", logical, flags=re.IGNORECASE).removesuffix(".json")


def _is_messenger_json(head: str) -> bool:
    return bool(re.search(r'"messages"\s*:', head) and (_LEGACY.search(head) or _E2EE.search(head) or re.search(r'"participants"\s*:', head)))


class MessengerImporter:
    kind = "messenger"

    def _json_files(self, evidence: Evidence) -> list[str]:
        found = []
        for logical in evidence.files:
            if not logical.lower().endswith(".json"):
                continue
            with evidence.open(logical) as handle:
                head = decode_text(handle.read(8192))
            if _is_messenger_json(head):
                found.append(logical)
        return found

    def detect(self, evidence: Evidence) -> bool:
        return bool(self._json_files(evidence))

    def iter_conversations(self, evidence: Evidence) -> Iterator[ConversationRec]:
        index = evidence.index_by_name()
        threads: dict[str, list[str]] = {}
        for path in self._json_files(evidence):
            threads.setdefault(_thread_key(path), []).append(path)
        for key, paths in sorted(threads.items()):
            yield self._conversation(evidence, key, sorted(paths), index)

    def _conversation(self, evidence: Evidence, key: str, paths: list[str], index: dict[str, list[str]]) -> ConversationRec:
        platform = "instagram" if "instagram" in key.lower() else "messenger"
        title = ""
        participants: list[str] = []
        merged: list[MessageRec] = []
        counts: Counter = Counter()
        for path in paths:
            data = json.loads(decode_text(evidence.read(path)))
            file_title = fix_mojibake(str(data.get("title") or data.get("threadName") or ""))
            if not title:
                title = re.sub(r"_\d+$", "", file_title) if data.get("threadName") else file_title
            for person in data.get("participants", []):
                name = person.get("name", "") if isinstance(person, dict) else person
                name = fix_mojibake(str(name))
                if name and name not in participants:
                    participants.append(name)
            local: list[MessageRec] = []
            for number, record in enumerate(data.get("messages", []), start=1):
                message = self._message(record, path, number, index)
                if message is not None:
                    if message.sender == _UNAVAILABLE_SENDER:
                        message.sender_id = f"{_UNAVAILABLE_SENDER} @ {key}"  # deleted accounts of different threads are not one
                    local.append(message)
            # Overlapping parts of one export repeat messages; keep each message as often as the busiest single part has it.
            seen: Counter = Counter()
            for message in local:
                signature = (message.ts, message.sender, message.body[:60], len(message.attachments))
                seen[signature] += 1
                if seen[signature] > counts[signature]:
                    counts[signature] += 1
                    merged.append(message)
        merged.sort(key=lambda m: m.ts)
        senders = {m.sender for m in merged if not m.system}
        title = title or key.rsplit("/", 1)[-1].replace("_", " ") or "Beszélgetés"
        return ConversationRec(
            platform=platform, external_id=key, title=title,
            is_group=len(set(participants) | senders) > 2, messages=merged, partner=title, members=participants)

    @staticmethod
    def _message(record: dict, path: str, number: int, index: dict[str, list[str]]) -> MessageRec | None:
        e2ee = isinstance(record.get("senderName"), str) or isinstance(record.get("timestamp"), (int, float))
        sender = fix_mojibake(str(record.get("senderName" if e2ee else "sender_name") or ""))
        raw = record.get("timestamp" if e2ee else "timestamp_ms")
        if not isinstance(raw, (int, float)):
            return None
        ts = int(raw * 1000) if e2ee and raw < 1e12 else int(raw)
        sender = sender or _UNAVAILABLE_SENDER  # deleted accounts export an empty name
        text = fix_mojibake(str(record.get("text" if e2ee else "content") or ""))
        unsent = bool(record.get("isUnsent" if e2ee else "is_unsent"))
        call = not e2ee and record.get("type") == "Call"
        kind, system = "text", False
        if unsent:
            text, kind, system = "Üzenet visszavonva", "system", True
        elif call:
            duration = record.get("call_duration")
            text = f"Hívás{f' · {duration} mp' if isinstance(duration, (int, float)) and duration > 0 else ''}"
            kind, system = "call", True
        share = record.get("share")
        link = fix_mojibake(str(share.get("link") or "")) if isinstance(share, dict) else ""
        if link and link not in text:
            text = f"{text}\n{link}" if text else link

        attachments: list[AttachmentRec] = []

        remote: list[str] = []

        def add(uri: str, kind_name: str) -> None:
            uri = fix_mojibake(uri)
            if not uri:
                return
            if re.match(r"https?://", uri, re.IGNORECASE):
                # media Facebook only linked to its CDN: the file is not in the export, but the link is evidence too
                remote.append(uri)
                name = uri.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1] or "távoli fájl"
                attachments.append(AttachmentRec(name=f"{name} (csak távoli hivatkozás, nincs az exportban)", omitted=True, kind=kind_name))
                return
            if uri.lower() == "failed to download media":
                attachments.append(AttachmentRec(name=uri, omitted=True, kind=kind_name))
                return
            attachments.append(AttachmentRec(name=uri.rsplit("/", 1)[-1], evidence_path=_resolve(uri, path, index), kind=kind_name))

        if e2ee:
            for item in record.get("media", []) or []:
                add(str(item.get("uri", "")) if isinstance(item, dict) else "", "")
        else:
            for field, kind_name in _MEDIA_FIELDS:
                for item in record.get(field, []) or []:
                    add(str(item.get("uri", "")) if isinstance(item, dict) else "", kind_name)
            sticker = record.get("sticker")
            if isinstance(sticker, dict):
                add(str(sticker.get("uri", "")), "sticker")
        text = text.strip()
        for uri in remote:
            text = f"{text}\n{uri}" if text else uri
        if not text and not attachments:
            # say why the bubble is empty instead of showing nothing; brackets mark text the program wrote, not the sender
            text = _LINK_WITHOUT_ADDRESS if e2ee and record.get("type") == "link" else _EMPTY_RECORD
        return MessageRec(
            ts=ts, sender=sender, body=text,
            provenance=ProvenanceRec(file_path=path, record_id=f"#{number}", raw_ts=str(raw), raw_tz="UTC (epoch)"),
            kind=kind, system=system, attachments=attachments, reactions=_reactions(record.get("reactions")))


def _reactions(value: object) -> list[ReactionRec]:
    """Both the takeout and the E2EE export write [{"reaction": "❤", "actor": "Name"}], without a time; the takeout
    with the same Latin-1 mojibake as the text. A "timestamp" (epoch seconds), if a variant has one, is kept."""
    found: list[ReactionRec] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or not item.get("reaction"):
            continue
        raw = item.get("timestamp")
        ts = int(raw * 1000) if isinstance(raw, (int, float)) and raw < 1e12 else int(raw) if isinstance(raw, (int, float)) else None
        found.append(ReactionRec(
            emoji=fix_mojibake(str(item["reaction"])), actor=fix_mojibake(str(item.get("actor") or "")) or _UNAVAILABLE_SENDER,
            ts=ts, raw_ts=str(raw) if ts is not None else "", raw_tz="UTC (epoch)" if ts is not None else ""))
    return found


def _resolve(uri: str, source_path: str, index: dict[str, list[str]]) -> str | None:
    """Pair an export-relative URI with a file in the evidence: longest shared path ending wins, then same archive."""
    wanted = uri.replace("\\", "/").lstrip("/").lower()
    candidates = index.get(wanted.rsplit("/", 1)[-1], [])
    if not candidates:
        return None

    def score(candidate: str) -> tuple[int, int]:
        logical = candidate.lower()
        shared = 0
        while shared < min(len(logical), len(wanted)) and logical[-1 - shared] == wanted[-1 - shared]:
            shared += 1
        return shared, int(candidate.split("!/")[0] == source_path.split("!/")[0])

    return max(candidates, key=score)
