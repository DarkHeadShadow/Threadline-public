"""vCard (.vcf, versions 2.1 / 3.0 / 4.0) and Google Contacts CSV: names with phone numbers and e-mail addresses."""

from __future__ import annotations

import csv
import io
import quopri
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .evidence import decode_text
from .mimeutil import decode_bytes


@dataclass
class Card:
    name: str
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)


def _unfold(text: str) -> list[str]:
    """RFC 6350 line folding (a continuation starts with a space or tab) plus vCard 2.1 quoted-printable soft breaks ('=' at line end)."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif lines and lines[-1].endswith("=") and re.search(r"ENCODING=QUOTED-PRINTABLE", lines[-1].split(":", 1)[0], re.IGNORECASE):
            lines[-1] = lines[-1][:-1] + raw  # soft line break: the value goes on
        else:
            lines.append(raw)
    return lines


def _value(params: str, value: str) -> str:
    if re.search(r"ENCODING=QUOTED-PRINTABLE|(?:^|;)QUOTED-PRINTABLE", params, re.IGNORECASE):
        charset = re.search(r"CHARSET=([\w-]+)", params, re.IGNORECASE)
        return decode_bytes(quopri.decodestring(value.encode("latin-1", "replace")), charset.group(1) if charset else None)
    return value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").replace("\\N", " ").strip()


def parse_vcards(text: str) -> Iterator[Card]:
    card: Card | None = None
    structured = ""
    for line in _unfold(text):
        head, _, rest = line.partition(":")
        key, _, params = head.partition(";")
        key = key.split(".")[-1].upper()  # "item1.TEL" (Apple) is a TEL
        if key == "BEGIN" and rest.strip().upper() == "VCARD":
            card, structured = Card(""), ""
        elif key == "END" and card is not None:
            name = card.name or structured
            if name and (card.phones or card.emails):
                card.name = name
                yield card
            card = None
        elif card is not None:
            if key == "FN":
                card.name = _value(params, rest)
            elif key == "N":
                parts = [p.strip() for p in _value(params, rest).split(";")]
                family, given = (parts + ["", ""])[:2]
                structured = " ".join(x for x in (given, family) if x)
            elif key == "TEL":
                card.phones.append(re.sub(r"^tel:", "", _value(params, rest), flags=re.IGNORECASE))
            elif key == "EMAIL":
                card.emails.append(_value(params, rest))


_PHONE_COLUMN = re.compile(r"^Phone \d+ - Value$", re.IGNORECASE)
_EMAIL_COLUMN = re.compile(r"^E-?mail \d+ - Value$", re.IGNORECASE)


def looks_like_google_csv(head: str) -> bool:
    first = head.lstrip("﻿").split("\n", 1)[0]
    return ("Given Name" in first or first.startswith("Name,") or "First Name" in first) and bool(re.search(r"Phone \d+ - Value|E-?mail \d+ - Value", first))


def parse_google_csv(text: str) -> Iterator[Card]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    for row in reader:
        name = (row.get("Name") or " ".join(x for x in (row.get("Given Name"), row.get("Additional Name"), row.get("Family Name")) if x)).strip()
        card = Card(name)
        for column, value in row.items():
            if not value or column is None:
                continue
            # one cell can hold several values separated by " ::: "
            if _PHONE_COLUMN.match(column):
                card.phones += [v.strip() for v in value.split(":::") if v.strip()]
            elif _EMAIL_COLUMN.match(column):
                card.emails += [v.strip() for v in value.split(":::") if v.strip()]
        if card.name and (card.phones or card.emails):
            yield card


def parse_contacts_file(data: bytes, name: str) -> list[Card]:
    text = decode_text(data)
    if name.lower().endswith(".vcf") or text.lstrip("﻿").upper().startswith("BEGIN:VCARD"):
        return list(parse_vcards(text))
    if looks_like_google_csv(text[:4096]):
        return list(parse_google_csv(text))
    return []
