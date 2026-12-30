"""Tolerant decoding for old and odd mail: RFC 2047 words, 8-bit headers, wrong charsets, bad dates, HTML-only bodies."""

from __future__ import annotations

import base64
import binascii
import codecs
import quopri
import re
import unicodedata
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser

CHARSET_ALIASES = {
    "latin2": "iso-8859-2", "latin-2": "iso-8859-2", "l2": "iso-8859-2", "iso_8859-2": "iso-8859-2", "iso-8859-2:1987": "iso-8859-2",
    "cp1250": "windows-1250", "cp-1250": "windows-1250", "x-cp1250": "windows-1250", "ms-ee": "windows-1250",
    "latin1": "windows-1252", "iso-8859-1": "windows-1252", "cp1252": "windows-1252",
    "us-ascii": "utf-8", "ascii": "utf-8", "ansi_x3.4-1968": "utf-8", "utf8": "utf-8",
    "unknown-8bit": "", "x-unknown": "", "default": "", "8bit": "",
}

_ENCODED_WORD = re.compile(rb"=\?([^?\s]+)\?([bBqQ])\?([^?\s]*)\?=")
_GENERIC_NAMES = {"noreply", "no reply", "no-reply", "info", "support", "ertesites", "hirlevel", "ugyfelszolgalat", "bank", "via", "notifications", "newsletter"}
_GENERIC_LOCALS = {"noreply", "no-reply", "donotreply", "do-not-reply", "info", "support", "newsletter", "hirlevel", "notifications", "notification", "mailer-daemon", "postmaster", "admin", "office"}


def normalize_ascii(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


def canonical_charset(name: str | None) -> str | None:
    """A codec name Python knows, or None when the label is useless ('unknown-8bit')."""
    if not name:
        return None
    label = name.strip().strip('"').lower()
    label = CHARSET_ALIASES.get(label, label)
    if not label:
        return None
    try:
        return codecs.lookup(label).name
    except LookupError:
        return None


def decode_bytes(data: bytes, charset: str | None = None) -> str:
    """Declared charset first, then UTF-8, then windows-1250 (old Hungarian mail). Never raises."""
    codec = canonical_charset(charset)
    if codec:
        try:
            return data.decode(codec)
        except (UnicodeDecodeError, LookupError):
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("windows-1250", errors="replace")


def _decode_word_payload(encoding: str, payload: bytes) -> bytes:
    if encoding.lower() == "b":
        cleaned = re.sub(rb"[^A-Za-z0-9+/]", b"", payload)
        cleaned += b"=" * (-len(cleaned) % 4)
        try:
            return base64.b64decode(cleaned)
        except (binascii.Error, ValueError):
            return payload
    return quopri.decodestring(payload.replace(b"_", b" "), header=True)


def decode_header_bytes(raw: bytes) -> str:
    """Decode a header value given as raw bytes (folded lines allowed).

    Adjacent encoded words with the same charset are joined at the byte level before decoding, so a UTF-8 character
    split across two words survives. Raw 8-bit text outside encoded words is UTF-8, falling back to windows-1250.
    """
    unfolded = re.sub(rb"\r?\n[ \t]+", b" ", raw).strip()
    out: list[str] = []
    position = 0
    pending: tuple[str, bytearray] | None = None  # (charset, bytes) of the encoded words seen since the last literal text
    gap = b""

    def flush() -> None:
        nonlocal pending
        if pending:
            out.append(decode_bytes(bytes(pending[1]), pending[0]))
            pending = None

    for match in _ENCODED_WORD.finditer(unfolded):
        literal = unfolded[position:match.start()]
        if pending is not None and not literal.strip():
            gap = literal  # whitespace between two encoded words is dropped
        else:
            flush()
            if literal:
                out.append(decode_bytes(literal))
        charset = (match.group(1).split(b"*")[0].decode("ascii", "replace")).lower()  # RFC 2231 language suffix
        data = _decode_word_payload(match.group(2).decode(), match.group(3))
        if pending is not None and canonical_charset(pending[0]) == canonical_charset(charset):
            pending[1].extend(data)
        else:
            flush()
            pending = (charset, bytearray(data))
        position = match.end()
    flush()
    tail = unfolded[position:]
    if tail:
        out.append(decode_bytes(tail))
    del gap
    return "".join(out)


def parse_addresses(raw: bytes) -> list[tuple[str, str]]:
    """[(display name, lower-case address)] from an address-list header. Names may be encoded words."""
    text = raw.decode("latin-1")  # byte-preserving, so encoded names can be decoded properly afterwards
    result = []
    for name, address in getaddresses([text]):
        address = address.strip().strip("<>").lower()
        if "@" not in address:
            continue
        decoded = decode_header_bytes(name.strip().strip('"').encode("latin-1", "replace")) if name else ""
        result.append((decoded.strip(), address))
    return result


def parse_date(value: str | None) -> tuple[datetime | None, bool]:
    """(datetime, carries_a_zone). Comments like '(CET)' are removed; unparsable dates give (None, False)."""
    if not value:
        return None, False
    cleaned = re.sub(r"\([^)]*\)", "", value).strip()
    try:
        parsed = parsedate_to_datetime(cleaned)
    except (TypeError, ValueError, IndexError):
        return None, False
    if parsed.tzinfo is None:  # also what Python returns for "-0000": a zone-less time
        return parsed, False
    return parsed.astimezone(timezone.utc), True


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style", "head", "title"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head", "title"):
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Plain-text view of an HTML mail body (scripts, styles and tracking images contribute nothing)."""
    extractor = _TextExtractor()
    try:
        extractor.feed(html)
        extractor.close()
    except Exception:  # noqa: BLE001 - malformed HTML must never abort an import
        return re.sub(r"<[^>]+>", " ", html)
    text = "".join(extractor.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def strip_reply_prefixes(subject: str) -> str:
    pattern = re.compile(r"^\s*(?:re|fw|fwd|aw|wg|vá|válasz|tov|továbbítás|ref)(?:\[\d+\])?\s*:\s*", re.IGNORECASE)
    previous = None
    while previous != subject:
        previous = subject
        subject = pattern.sub("", subject)
    return subject.strip()


def is_generic_address(address: str) -> bool:
    return address.split("@")[0].lower() in _GENERIC_LOCALS


def person_label(name: str, address: str) -> str:
    """Who a mail participant is called. A display name is trusted only when it is clearly a person's name;
    otherwise the address stands for them, so one company mailbox never merges unrelated senders."""
    words = name.split()
    plain = normalize_ascii(name)
    if (len(words) >= 2 and "@" not in name and plain not in _GENERIC_NAMES and plain.split()[0] not in _GENERIC_NAMES
            and not is_generic_address(address)):
        return " ".join(words)
    return address
