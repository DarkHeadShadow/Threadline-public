"""Data found in the message texts: phone numbers, e-mail and web addresses, bank accounts (IBAN, Hungarian), crypto addresses.

Every candidate is checked so that a date, an amount or a random number is not taken for one:
- phone: starts with +, 00, 06 or 36 and has 9–15 digits (a Hungarian one exactly 36 + 8 or 9); compared in the normalised form the rest of the program uses
  ("+36 30 123 4567" = "06-30/123-4567");
- IBAN: country code, the mod-97 check digits;
- Hungarian bank account: 2×8 or 3×8 digits, each 8-digit block passing the 9-7-3-1 check;
- crypto: by currency, each with its own check (see crypto_currency): Bitcoin and Litecoin (Base58Check version byte, or the bech32
  checksum), Dogecoin, Tron (where USDT TRC-20 lives) and XRP (Base58Check), Ethereum and the chains sharing its addresses ("0x" + 40
  hex digits), Monero (95 Base58 characters starting with 4 or 8), Solana (32 bytes in Base58 – only when the message also names
  Solana, as a long Base58 word would otherwise pass).
The text read from the attachments is scanned too: the text on the images (OCR) and the speech in the voice messages. An item
found there belongs to the message the file came with, and says so (Occurrence.source), as machine-read text can be wrong
by a digit – the checksums of the accounts and addresses catch that, a phone number has none.
Nothing is stored: the case's messages are scanned when asked (and the result kept until the messages change).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field

from .identity import account_identifier, normalize_phone
from .notes import _final_person

KINDS = {"phone": "Telefonszám", "email": "E-mail-cím", "url": "Webcím", "iban": "IBAN", "account": "Bankszámlaszám", "crypto": "Kriptocím"}

_PHONE = re.compile(r"(?<![\w+/.,-])(?:\+|00)?\d[\d \-/().]{7,20}\d(?![\w/])")
_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}(?![\w-])")
_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'`]+", re.IGNORECASE)
_URL_TAIL = re.compile(r"[.,;:!?)\]}'\"»”]+$")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
_ACCOUNT = re.compile(r"(?<![\d-])\d{8}[- ]\d{8}(?:[- ]\d{8})?(?![\d-])")
_CRYPTO = re.compile(r"(?<!\w)(?:(?:bc1|ltc1)[a-z0-9]{8,87}|0x[a-fA-F0-9]{40}|[1-9A-HJ-NP-Za-km-z]{25,95})(?!\w)")
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_XRP = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
_BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_SOLANA_CONTEXT = re.compile(r"\b(?:sol|solana|phantom)\b", re.IGNORECASE)
CURRENCIES = ("Bitcoin", "Ethereum / EVM", "Tron (TRC-20)", "Litecoin", "Dogecoin", "XRP", "Monero", "Solana")
_IBAN_LENGTH = {"HU": 28, "DE": 22, "AT": 20, "SK": 24, "RO": 24, "GB": 22, "CH": 21, "FR": 27, "IT": 27, "ES": 24, "NL": 18,
                "BE": 16, "PL": 28, "CZ": 24, "HR": 21, "SI": 19, "RS": 22, "UA": 29, "IE": 22, "LU": 20, "PT": 25, "SE": 24}


def _iban_ok(iban: str) -> bool:
    if iban[:2] in _IBAN_LENGTH and len(iban) != _IBAN_LENGTH[iban[:2]]:
        return False
    if not 15 <= len(iban) <= 34:
        return False
    moved = iban[4:] + iban[:4]
    digits = "".join(str(int(c, 36)) for c in moved)
    return int(digits) % 97 == 1


def _b58decode(text: str, alphabet: str = _B58) -> bytes | None:
    number = 0
    for ch in text:
        at = alphabet.find(ch)
        if at < 0:
            return None
        number = number * 58 + at
    body = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    return bytes(len(text) - len(text.lstrip(alphabet[0]))) + body


def _b58check(text: str, alphabet: str = _B58) -> bytes | None:
    """The payload (version byte first) when the last 4 bytes are the double-SHA-256 checksum of the rest."""
    raw = _b58decode(text, alphabet)
    if raw is None or len(raw) < 5:
        return None
    payload, check = raw[:-4], raw[-4:]
    return payload if hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4] == check else None


def _bech32_ok(address: str) -> bool:
    hrp, _, data = address.rpartition("1")
    if not hrp or len(data) < 6 or any(c not in _BECH32 for c in data):
        return False
    values = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + [_BECH32.index(c) for c in data]
    check = 1
    for v in values:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            if (top >> i) & 1:
                check ^= g
    return check in (1, 0x2BC830A3)                                # bech32 (segwit v0) or bech32m (taproot)


# Base58Check version bytes: Bitcoin P2PKH/P2SH, Litecoin L/M, Dogecoin D/9-A, Tron T.
_VERSIONS = {0x00: "Bitcoin", 0x05: "Bitcoin", 0x30: "Litecoin", 0x32: "Litecoin", 0x1E: "Dogecoin", 0x16: "Dogecoin", 0x41: "Tron (TRC-20)"}


def crypto_currency(address: str, context: str = "") -> str | None:
    """The currency of a crypto address, or None when it is not a valid one. Solana counts only when the context names it."""
    if address.startswith("0x"):
        return "Ethereum / EVM" if len(address) == 42 else None
    if address.startswith(("bc1", "ltc1")):
        return ("Bitcoin" if address.startswith("bc1") else "Litecoin") if _bech32_ok(address) else None
    if len(address) == 95 and address[0] in "48" and _b58decode(address) is not None:
        return "Monero"
    if address[0] == "r" and 25 <= len(address) <= 35:
        payload = _b58check(address, _B58_XRP)
        if payload is not None and len(payload) == 21 and payload[0] == 0:
            return "XRP"
    if 26 <= len(address) <= 35:
        payload = _b58check(address)
        if payload is not None and len(payload) == 21 and payload[0] in _VERSIONS:
            return _VERSIONS[payload[0]]
    if 32 <= len(address) <= 44 and _SOLANA_CONTEXT.search(context):
        raw = _b58decode(address)
        if raw is not None and len(raw) == 32 and any(c.isdigit() for c in address) and any(c.isupper() for c in address):
            return "Solana"
    return None


def _hu_block_ok(block: str) -> bool:
    weights = (9, 7, 3, 1, 9, 7, 3, 1)
    return sum(int(d) * w for d, w in zip(block, weights)) % 10 == 0


def find(text: str) -> list[tuple[str, str, str]]:
    """(kind, normalised value, as written) for everything recognised in a text, in order of appearance."""
    found: list[tuple[int, str, str, str]] = []
    taken: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in taken)

    for m in _URL.finditer(text):
        raw = _URL_TAIL.sub("", m.group(0))
        if len(raw) < 8:
            continue
        value = raw if raw.lower().startswith("http") else "http://" + raw
        found.append((m.start(), "url", value.rstrip("/"), raw))
        taken.append((m.start(), m.start() + len(raw)))
    for m in _EMAIL.finditer(text):
        if free(m.start(), m.end()):
            found.append((m.start(), "email", m.group(0).lower(), m.group(0)))
            taken.append(m.span())
    for m in _IBAN.finditer(text):
        compact = m.group(0).replace(" ", "")
        if free(*m.span()) and _iban_ok(compact):
            found.append((m.start(), "iban", compact, m.group(0)))
            taken.append(m.span())
    for m in _ACCOUNT.finditer(text):
        blocks = re.split(r"[- ]", m.group(0))
        if free(*m.span()) and all(_hu_block_ok(b) for b in blocks) and not all(set(b) == {"0"} for b in blocks):
            found.append((m.start(), "account", "-".join(blocks), m.group(0)))
            taken.append(m.span())
    for m in _CRYPTO.finditer(text):
        if free(*m.span()) and crypto_currency(m.group(0), text):
            found.append((m.start(), "crypto", m.group(0), m.group(0)))
            taken.append(m.span())
    for m in _PHONE.finditer(text):
        raw = m.group(0).strip()
        digits = re.sub(r"\D", "", raw)
        if not free(*m.span()) or not 9 <= len(digits) <= 15:
            continue
        if not (raw.startswith("+") or digits.startswith(("00", "06", "36"))):
            continue
        if re.search(r"\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}", raw):       # a date, not a number
            continue
        phone = normalize_phone(raw)
        if phone and phone.startswith("36") and len(phone) not in (10, 11):
            continue                                           # a Hungarian number is 36 + 8 or 9 digits; longer is an id
        if phone:
            found.append((m.start(), "phone", phone, raw))
            taken.append(m.span())
    return [(kind, value, raw) for _, kind, value, raw in sorted(found)]


@dataclass
class Occurrence:
    message_id: int
    ts: int
    direction: str
    sender: str
    conversation: str
    platform: str
    person_id: int | None
    person: str
    raw: str
    snippet: str
    source: str = "message"           # 'message', 'image' (text on an attached image), 'audio' (voice message transcript)
    attachment: str = ""              # the attached file's name, when the item was in its read text
    review: str = ""                  # that text's review state: '' machine, 'checked', 'corrected' (core/textreview.py)


SOURCES = {"message": "üzenet", "image": "kép szövege", "audio": "hangüzenet"}
_ATTACHMENT_TEXTS = (("image", "image_text"), ("audio", "audio_text"))


@dataclass
class Entity:
    kind: str
    value: str
    shown: str                        # how it was written the first time
    count: int
    messages: int
    persons: int
    first_ts: int
    last_ts: int
    senders: list[str] = field(default_factory=list)
    known: str = ""                   # whose it is, when the case knows (an account, a typed-in identifier, the address book)
    detail: str = ""                  # crypto: the currency
    sources: list[str] = field(default_factory=list)   # where it was found: 'message', 'image', 'audio'
    occurrences: list[Occurrence] = field(default_factory=list)


def _snippet(body: str, raw: str, width: int = 70) -> str:
    at = body.find(raw)
    if at < 0:
        return body[: width * 2]
    start, end = max(0, at - width), min(len(body), at + len(raw) + width)
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


def _known(db: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """Phone numbers and addresses the case can put a name to."""
    names: dict[tuple[str, str], str] = {}
    for platform, identifier, person in db.execute(
            """SELECT a.platform, a.identifier, p.name FROM account a JOIN contact c ON c.account_id = a.id
               JOIN person p ON p.id = c.person_id WHERE p.merged_into IS NULL"""):
        key = account_identifier(platform, identifier)
        if key:
            names.setdefault(key, person)
    for kind, value, person in db.execute(
            "SELECT i.kind, i.value, p.name FROM person_identifier i JOIN person p ON p.id = i.person_id WHERE i.removed_ts IS NULL"):
        names.setdefault((kind, value), person)
    try:
        for kind, value, name in db.execute("SELECT kind, value, name FROM address_book_entry"):
            names.setdefault((kind, value), f"{name} (névjegyzék)")
    except sqlite3.OperationalError:
        pass
    return names


def _texts(db: sqlite3.Connection):
    """Every text to scan, in time order: (message row values, text, source, attachment name)."""
    columns = """m.id, m.ts, m.direction, m.sender, COALESCE(m.conversation, '') AS conversation, c.platform, m.person_id"""
    rows = [(tuple(r[:7]), r[7], "message", "", "") for r in db.execute(
        f"""SELECT {columns}, m.body FROM message m JOIN conversation c ON c.id = m.conversation_id
            WHERE m.body <> '' AND m.kind <> 'call'""")]
    for source, table in _ATTACHMENT_TEXTS:
        try:
            rows += [(tuple(r[:7]), r[7], source, r[8] or "", r[9]) for r in db.execute(
                f"""SELECT {columns}, t.text, a.name, t.review_status FROM attachment a
                    JOIN {table} t ON t.blob_sha256 = a.blob_sha256 AND t.error = '' AND t.text <> ''
                    JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
                    ORDER BY a.id""")]
        except sqlite3.OperationalError as error:
            if "no such table" not in str(error):         # a case not yet upgraded to the schema with this text
                raise
    order = {name: i for i, name in enumerate(SOURCES)}
    rows.sort(key=lambda row: (row[0][1], row[0][0], order[row[2]]))
    return rows


def scan(db: sqlite3.Connection) -> list[Entity]:
    """Every recognised item of every message and of the text read from its attachments, grouped by its normalised value,
    the most frequent first."""
    groups: dict[tuple[str, str], Entity] = {}
    people: dict = {}
    seen: dict[tuple[str, str], set] = {}
    for r, text, source, attachment, review in _texts(db):
        items = find(text)
        if not items:
            continue
        if r[6] not in people:
            people[r[6]] = _final_person(db, r[6])
        pid, pname = people[r[6]]
        for kind, value, raw in items:
            e = groups.get((kind, value))
            if e is None:
                e = groups[(kind, value)] = Entity(kind, value, raw, 0, 0, 0, r[1], r[1])
                seen[(kind, value)] = set()
            e.count += 1
            where = (r[0], source, attachment)
            if where not in seen[(kind, value)]:
                seen[(kind, value)].add(where)
                e.occurrences.append(Occurrence(r[0], r[1], r[2], r[3] or "", r[4], r[5], pid, pname, raw,
                                                _snippet(text, raw), source, attachment, review))
            if source not in e.sources:
                e.sources.append(source)
            e.last_ts = r[1]
            if r[3] and r[3] not in e.senders:
                e.senders.append(r[3])
    known = _known(db)
    for e in groups.values():
        e.persons = len({o.person_id for o in e.occurrences if o.person_id is not None})
        e.messages = len({o.message_id for o in e.occurrences})
        e.sources.sort(key=list(SOURCES).index)
        lookup = ("phone", e.value) if e.kind == "phone" else ("email", e.value) if e.kind == "email" else None
        if lookup and lookup in known:
            e.known = known[lookup]
        if e.kind == "crypto":
            e.detail = crypto_currency(e.value, "solana") or ""
    return sorted(groups.values(), key=lambda e: (-e.messages, e.kind, e.value))
