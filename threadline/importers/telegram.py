"""Telegram Desktop "Export chat history" (JSON): a single chat or the full export with chats.list."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime, timezone

from .base import AttachmentRec, ContactRec, ConversationRec, MessageRec, ProvenanceRec, ReactionRec
from .evidence import Evidence, decode_text

_MESSENGER_MARKERS = re.compile(r'"sender_name"\s*:|"threadName"\s*:|"senderName"\s*:')
_CHAT_TYPE = re.compile(r'"type"\s*:\s*"(?:personal_chat|private_group|public_group|private_supergroup|public_supergroup|private_channel|public_channel|saved_messages|bot_chat|[a-z_]*(?:chat|group|channel))"')
_MEDIA_KIND = {
    "voice_message": "audio", "audio_file": "audio", "video_file": "video", "video_message": "video",
    "animation": "image", "sticker": "sticker",
}


def is_telegram_head(head: str) -> bool:
    if _MESSENGER_MARKERS.search(head):
        return False
    if re.search(r'"personal_information"\s*:\s*\{', head) or re.search(r'"chats"\s*:\s*\{\s*"about"', head):
        return True  # a full export lists profile data and contacts before "chats", so "messages" is far past the prefix
    return bool(re.search(r'"messages"\s*:', head) and _CHAT_TYPE.search(head))


def telegram_text(value: object) -> str:
    """`text` is a string, or a list mixing strings and {type, text} entities (links, bold, ...)."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in value if isinstance(part, (str, dict)))
    return ""


class TelegramImporter:
    kind = "telegram"
    hint_kind = "telegram_profile"

    def _json_files(self, evidence: Evidence) -> list[str]:
        found = []
        for logical in evidence.files:
            if logical.lower().endswith(".json"):
                with evidence.open(logical) as handle:
                    if is_telegram_head(decode_text(handle.read(8192))):
                        found.append(logical)
        return found

    def detect(self, evidence: Evidence) -> bool:
        return bool(self._json_files(evidence))

    def iter_contacts(self, evidence: Evidence) -> Iterator[ContactRec]:
        """The owner's own number (personal_information) and the address book (contacts.list) of a full export."""
        for path in self._json_files(evidence):
            data = json.loads(decode_text(evidence.read(path)))
            personal = data.get("personal_information")
            if isinstance(personal, dict) and personal.get("phone_number"):
                name = " ".join(x for x in (personal.get("first_name"), personal.get("last_name")) if x).strip()
                identifier = f"user{personal['user_id']}" if personal.get("user_id") else None
                yield ContactRec("telegram", name or "(a tulajdonos)", str(personal["phone_number"]), identifier)
            contacts = data.get("contacts")
            for entry in (contacts.get("list", []) if isinstance(contacts, dict) else []):
                name = " ".join(x for x in (entry.get("first_name"), entry.get("last_name")) if x).strip()
                if name and entry.get("phone_number"):
                    identifier = f"user{entry['user_id']}" if entry.get("user_id") else None  # newer exports may carry it
                    yield ContactRec("telegram", name, str(entry["phone_number"]), identifier)

    def iter_conversations(self, evidence: Evidence) -> Iterator[ConversationRec]:
        for path in self._json_files(evidence):
            data = json.loads(decode_text(evidence.read(path)))
            personal = data.get("personal_information") if isinstance(data.get("personal_information"), dict) else {}
            owner = " ".join(x for x in (personal.get("first_name"), personal.get("last_name")) if x).strip()
            chats_block = data.get("chats")
            if isinstance(chats_block, dict):
                chats = [*chats_block.get("list", []), *(data.get("left_chats") or {}).get("list", [])]
            else:
                chats = [data]
            for chat in chats:
                yield self._conversation(evidence, chat, path, owner)

    def _conversation(self, evidence: Evidence, chat: dict, path: str, owner: str) -> ConversationRec:
        title = str(chat.get("name") or chat.get("title") or "Telegram")
        chat_type = str(chat.get("type") or "")
        messages: list[MessageRec] = []
        for record in chat.get("messages", []):
            message = self._message(evidence, record, path, owner or title)
            if message is not None:
                messages.append(message)
        messages.sort(key=lambda m: m.ts)
        # The chat id is stable across exports, so the same chat in a later export joins this conversation.
        external_id = f"telegram:{chat['id']}" if "id" in chat else f"{path}#{title}"
        return ConversationRec(
            platform="telegram", external_id=external_id, title=title, is_group=bool(re.search(r"group|channel", chat_type)),
            messages=messages, owner_hints=[owner] if owner else [], partner=title if chat_type == "personal_chat" else None)

    @staticmethod
    def _message(evidence: Evidence, record: dict, path: str, fallback_sender: str) -> MessageRec | None:
        raw = record.get("date_unixtime")
        try:
            ts = int(raw) * 1000 if raw is not None else None
        except (TypeError, ValueError):
            ts = None
        if ts is None:
            return None
        service = record.get("type") == "service"
        sender = str(record.get("actor") if service else record.get("from") or record.get("actor") or fallback_sender)
        sender_id = str(record.get("actor_id") if service else record.get("from_id") or "")
        text = telegram_text(record.get("text"))
        kind = "text"
        if service:
            action = str(record.get("action") or "")
            if action == "phone_call":
                duration = record.get("duration_seconds")
                reason = record.get("discard_reason")
                text = "Hívás" + (f" · {duration} mp" if duration else "") + (" (nem fogadott)" if reason in ("missed", "busy") else "")
                kind = "call"
            else:
                text = " ".join(x for x in (f"[{action}]", text, ", ".join(map(str, record.get("members", []) or []))) if x)
                kind = "system"
        if record.get("forwarded_from") and text:
            text = f"[Továbbítva: {record['forwarded_from']}] {text}"
        elif record.get("forwarded_from"):
            text = f"[Továbbítva: {record['forwarded_from']}]"
        attachments: list[AttachmentRec] = []
        media_type = str(record.get("media_type") or "")
        for field, default_kind in (("photo", "image"), ("file", "")):
            reference = record.get(field)
            if not isinstance(reference, str) or not reference:
                continue
            kind_name = _MEDIA_KIND.get(media_type, default_kind) if field == "file" else default_kind
            name = str(record.get("file_name") or reference.rsplit("/", 1)[-1])
            if reference.startswith("("):  # "(File not included. Change data exporting settings ...)"
                attachments.append(AttachmentRec(name=media_type or name, omitted=True, kind=kind_name))
            else:
                attachments.append(AttachmentRec(name=name, evidence_path=evidence.resolve(reference, path), kind=kind_name))
        if media_type == "sticker" and not text:
            text = str(record.get("sticker_emoji") or "")
        raw_local = str(record.get("date") or "")
        return MessageRec(
            ts=ts, sender=sender, sender_id=sender_id, body=text.strip(), kind=kind, system=service,
            provenance=ProvenanceRec(file_path=path, record_id=f"id {record.get('id', '')}", raw_ts=raw_local, raw_tz="local time as written; epoch from date_unixtime"),
            attachments=attachments, reactions=_reactions(record.get("reactions"), raw_local, ts))


def _naive_ms(value: str) -> int | None:
    """Telegram's local "2024-05-01T12:34:56" read as if it were UTC, in milliseconds (None if unreadable)."""
    try:
        return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp() * 1000)
    except (TypeError, ValueError):
        return None


def _reactions(value: object, message_local: str, message_ts: int) -> list[ReactionRec]:
    """[{"type": "emoji", "emoji": "👍", "count": 2, "recent": [{"from": .., "from_id": .., "date": ..}]}].

    The reaction "date" is local time without a zone, like the message's own "date". The message also has
    date_unixtime, so the difference of the two is the exporting machine's UTC offset; it is applied to the reaction
    (exact unless a DST change falls between the message and the reaction). When count is above the named entries
    ("recent" is capped on large groups), the rest is kept as unnamed reactions, so the totals stay right."""
    local_ms = _naive_ms(message_local)
    offset = local_ms - message_ts if local_ms is not None else None
    found: list[ReactionRec] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        emoji = str(item.get("emoji") or "")
        if not emoji:
            emoji = "[egyedi matrica]" if item.get("type") == "custom_emoji" else f"[{item.get('type') or 'reakció'}]"
        recent = [r for r in item.get("recent") or [] if isinstance(r, dict)]
        for entry in recent:
            raw = str(entry.get("date") or "")
            naive = _naive_ms(raw) if raw else None
            ts = naive - offset if naive is not None and offset is not None else None
            found.append(ReactionRec(
                emoji=emoji, actor=str(entry.get("from") or ""), actor_id=str(entry.get("from_id") or ""), ts=ts, raw_ts=raw,
                raw_tz="local time as written; UTC offset taken from the message (date vs date_unixtime)" if ts is not None else ""))
        count = item.get("count")
        if isinstance(count, int) and count > len(recent):
            found.extend(ReactionRec(emoji=emoji) for _ in range(count - len(recent)))
    return found
