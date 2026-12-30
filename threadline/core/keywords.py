"""Keyword lists: saved terms searched in every message body of the case, the hits per term and per person.

A term is one line: words are a phrase (in this order, next to each other), a trailing * lets the last word have any
ending ("fenyeget*" finds "fenyegetés", "fenyegetett"). Case and accents never matter: the search runs on the FTS
index (unicode61, remove_diacritics 2), so "penz*" finds "pénzt". Lines starting with # are comments.

The text read from the attachments is searched too: the text on the images (OCR, image_text) and the speech in the voice
messages (audio_text). A hit there counts for the message the attachment came with, and the hit says where it was found,
because that text is machine-read and can be wrong.
"""

from __future__ import annotations

import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field

from .audit import AuditLog
from .notes import _final_person, _transaction

MAX_TERMS = 200
MAX_TERM_LENGTH = 100
MAX_IDS = 5000
_WORD = re.compile(r"\w+", re.UNICODE)


class KeywordError(ValueError):
    pass


@dataclass
class KeywordList:
    id: int
    name: str
    terms: str
    created_at: int
    updated_at: int

    @property
    def term_list(self) -> list[str]:
        return parse_terms(self.terms)


@dataclass
class TermCount:
    term: str
    count: int
    error: str = ""


@dataclass
class PersonCount:
    person_id: int | None
    person: str
    count: int


@dataclass
class Hit:
    message_id: int
    ts: int
    direction: str
    sender: str
    body: str
    platform: str
    conversation: str
    person_id: int | None
    person: str
    terms: list[str] = field(default_factory=list)
    found_in: list[str] = field(default_factory=list)   # 'message', 'image' (text on an attached image), 'audio' (voice message)
    attachment_text: str = ""                           # the attachment text with the hit, when it was not in the message
    attachment_review: str = ""                         # its review state: '' machine, 'checked', 'corrected' 


# Where the text of an attachment is kept: source name -> (table, its FTS index).
ATTACHMENT_TEXTS = {"image": ("image_text", "image_text_fts"), "audio": ("audio_text", "audio_text_fts")}
SOURCE_ORDER = ("message", "image", "audio")


@dataclass
class Hits:
    messages: int                         # messages with at least one hit (before the term / person filter)
    filtered: int                         # after the filter
    terms: list[TermCount]
    persons: list[PersonCount]
    items: list[Hit]                      # one page of the filtered hits, in time order
    ids: list[int]                        # every filtered message id (for "mark them all"), at most MAX_IDS
    truncated_ids: bool = False


def parse_terms(text: str) -> list[str]:
    """The distinct terms of a list, in order: trimmed, comments and blank lines dropped."""
    seen: dict[str, str] = {}
    for line in text.splitlines():
        term = " ".join(line.split())
        if term and not term.startswith("#"):
            seen.setdefault(term.casefold(), term)
    return list(seen.values())


def fts_expression(term: str, column: str = "body") -> str:
    """The FTS5 query of one term, limited to one column (the message body, or an attachment text). The words are quoted, so nothing typed in the list can
    act as FTS5 syntax; a trailing * becomes a prefix search on the last word."""
    prefix = term.endswith("*")
    words = _WORD.findall(term)
    if not words:
        raise KeywordError("nincs benne kereshető szó")
    if prefix and len(words[-1]) < 2:
        raise KeywordError("a * előtt legalább 2 betű kell")
    phrase = '"' + " ".join(words) + '"'
    return f"{column} : {phrase}{' *' if prefix else ''}"


def _clean(name: str, terms: str) -> tuple[str, str]:
    name = " ".join(name.split())
    if not name or len(name) > 80:
        raise KeywordError("A lista nevének 1–80 karakter hosszúnak kell lennie.")
    parsed = parse_terms(terms)
    if not parsed:
        raise KeywordError("Adj meg legalább egy kifejezést (soronként egyet).")
    if len(parsed) > MAX_TERMS:
        raise KeywordError(f"Egy listában legfeljebb {MAX_TERMS} kifejezés lehet.")
    for term in parsed:
        if len(term) > MAX_TERM_LENGTH:
            raise KeywordError(f"Túl hosszú kifejezés (legfeljebb {MAX_TERM_LENGTH} karakter): {term[:30]}…")
        try:
            fts_expression(term)
        except KeywordError as error:
            raise KeywordError(f"„{term}”: {error}") from None
    return name, "\n".join(line.rstrip() for line in terms.strip().splitlines())


def list_lists(db: sqlite3.Connection) -> list[KeywordList]:
    return [KeywordList(**dict(r)) for r in db.execute(
        "SELECT id, name, terms, created_at, updated_at FROM keyword_list ORDER BY name COLLATE NOCASE, id")]


def get_list(db: sqlite3.Connection, list_id: int) -> KeywordList:
    row = db.execute("SELECT id, name, terms, created_at, updated_at FROM keyword_list WHERE id = ?", (list_id,)).fetchone()
    if row is None:
        raise KeywordError("Nincs ilyen kulcsszólista.")
    return KeywordList(**dict(row))


def create_list(db: sqlite3.Connection, audit: AuditLog, name: str, terms: str, actor: str = "investigator") -> int:
    name, terms = _clean(name, terms)
    now = int(time.time() * 1000)
    list_id = _transaction(db, lambda: db.execute(
        "INSERT INTO keyword_list(name, terms, created_at, updated_at) VALUES (?, ?, ?, ?)", (name, terms, now, now)).lastrowid)
    audit.append("keywords.create", {"list": list_id, "name": name, "terms": parse_terms(terms)}, actor)
    return list_id


def edit_list(db: sqlite3.Connection, audit: AuditLog, list_id: int, name: str, terms: str, actor: str = "investigator") -> int:
    old = get_list(db, list_id)
    name, terms = _clean(name, terms)
    if (name, terms) == (old.name, old.terms):
        return list_id
    now = int(time.time() * 1000)
    _transaction(db, lambda: db.execute(
        "UPDATE keyword_list SET name = ?, terms = ?, updated_at = ? WHERE id = ?", (name, terms, now, list_id)))
    audit.append("keywords.edit", {"list": list_id, "name": name, "terms": parse_terms(terms), "previous_terms": old.term_list}, actor)
    return list_id


def delete_list(db: sqlite3.Connection, audit: AuditLog, list_id: int, actor: str = "investigator") -> None:
    old = get_list(db, list_id)
    _transaction(db, lambda: db.execute("DELETE FROM keyword_list WHERE id = ?", (list_id,)))
    audit.append("keywords.delete", {"list": list_id, "name": old.name, "terms": old.term_list}, actor)


def _attachment_messages(db: sqlite3.Connection, table: str, fts: str, expression: str) -> list[int]:
    """The messages whose attached file has the term in its read text (only texts read without an error)."""
    return [r[0] for r in db.execute(
        f"""SELECT DISTINCT a.message_id FROM {fts} f JOIN {table} t ON t.id = f.rowid
            JOIN attachment a ON a.blob_sha256 = t.blob_sha256
            WHERE {fts} MATCH ? AND t.error = '' AND a.message_id IS NOT NULL""", (expression,))]


def search_terms(db: sqlite3.Connection, terms: list[str], where: dict[int, set[str]] | None = None
                 ) -> tuple[dict[int, list[str]], list[TermCount]]:
    """Every term searched in every message body and in the text read from the attachments: message id -> the terms
    found in it, and the number of messages per term. where (when given) receives message id -> the sources of the hits."""
    by_message: dict[int, list[str]] = {}
    counts: list[TermCount] = []
    for t in terms:
        found: dict[int, set[str]] = {}
        try:
            for r in db.execute("SELECT rowid FROM message_fts WHERE message_fts MATCH ?", (fts_expression(t),)):
                found.setdefault(r[0], set()).add("message")
            for source, (table, fts) in ATTACHMENT_TEXTS.items():
                try:
                    ids = _attachment_messages(db, table, fts, fts_expression(t, "text"))
                except sqlite3.OperationalError as error:
                    if "no such table" in str(error):           # a case not yet upgraded to the schema with this text
                        continue
                    raise
                for i in ids:
                    found.setdefault(i, set()).add(source)
        except (KeywordError, sqlite3.OperationalError) as error:
            counts.append(TermCount(t, 0, str(error)))
            continue
        counts.append(TermCount(t, len(found)))
        for i, sources in found.items():
            by_message.setdefault(i, []).append(t)
            if where is not None:
                where.setdefault(i, set()).update(sources)
    return by_message, counts


def attachment_texts(db: sqlite3.Connection, message_id: int) -> list[tuple[str, str, str]]:
    """(source, text, review state) of every attachment of a message that has read text: images first, then voice messages."""
    out: list[tuple[str, str, str]] = []
    for source, (table, _) in ATTACHMENT_TEXTS.items():
        try:
            out += [(source, r[0], r[1]) for r in db.execute(
                f"""SELECT t.text, t.review_status FROM attachment a JOIN {table} t ON t.blob_sha256 = a.blob_sha256
                    WHERE a.message_id = ? AND t.error = '' AND t.text <> '' ORDER BY a.id""", (message_id,))]
        except sqlite3.OperationalError:
            pass
    return out


def _fold_keep_length(text: str) -> str:
    """Lower-case, accent-free, one character per character (so positions map back); the same as the UI's keywordMatch.ts."""
    out = []
    for ch in text:
        folded = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)).lower()
        out.append(folded if len(folded) == 1 else ch.lower() if len(ch.lower()) == 1 else ch)
    return "".join(out)


_NOT_WORD = r"[^\w]+"


def match_ranges(text: str, terms: list[str]) -> list[tuple[int, int]]:
    """[start, end) of every place a term occurs in the text, merged; the search's own rules (words, trailing *)."""
    folded = _fold_keep_length(text)
    ranges: list[tuple[int, int]] = []
    for term in terms:
        words = _WORD.findall(_fold_keep_length(term))
        if not words:
            continue
        body = _NOT_WORD.join(re.escape(w) for w in words)
        tail = r"\w*" if term.strip().endswith("*") else r"(?!\w)"
        ranges += [(m.start(), m.end()) for m in re.finditer(rf"(?<!\w){body}{tail}", folded)]
    merged: list[list[int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def run_list(db: sqlite3.Connection, list_id: int, *, term: str | None = None, person_id: int | None = None,
             offset: int = 0, limit: int = 100) -> Hits:
    """Searches every term in every message body and attachment text. The counts are over the whole case; term /
    person_id narrow the list."""
    terms = get_list(db, list_id).term_list
    where: dict[int, set[str]] = {}
    by_message, counts = search_terms(db, terms, where)

    rows: dict[int, sqlite3.Row] = {}
    ids = list(by_message)
    for start in range(0, len(ids), 900):
        chunk = ids[start:start + 900]
        for r in db.execute(
                f"""SELECT m.id, m.ts, m.direction, m.sender, substr(m.body, 1, 2000) AS body, c.platform, m.conversation,
                           COALESCE(m.person_id, (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id
                                                  ORDER BY mp.rowid LIMIT 1)) AS person_id
                    FROM message m JOIN conversation c ON c.id = m.conversation_id
                    WHERE m.id IN ({','.join('?' * len(chunk))})""", chunk):
            rows[r["id"]] = r
    people: dict[int | None, tuple[int | None, str]] = {}
    hits: list[Hit] = []
    for mid, r in rows.items():
        if r["person_id"] not in people:
            people[r["person_id"]] = _final_person(db, r["person_id"])
        pid, name = people[r["person_id"]]
        hits.append(Hit(message_id=mid, ts=r["ts"], direction=r["direction"], sender=r["sender"] or "", body=r["body"] or "",
                        platform=r["platform"], conversation=r["conversation"] or "", person_id=pid, person=name,
                        terms=by_message[mid], found_in=[x for x in SOURCE_ORDER if x in where.get(mid, ())]))
    hits.sort(key=lambda h: (h.ts, h.message_id))

    per_person: dict[int | None, PersonCount] = {}
    for h in hits:
        per_person.setdefault(h.person_id, PersonCount(h.person_id, h.person or "—", 0)).count += 1
    shown = [h for h in hits if (term is None or term in h.terms) and (person_id is None or h.person_id == person_id)]
    for h in shown[offset:offset + limit]:
        if h.found_in != ["message"]:
            texts = [(text, review) for _, text, review in attachment_texts(db, h.message_id) if match_ranges(text, h.terms)]
            h.attachment_text, h.attachment_review = (texts[0][0][:2000], texts[0][1]) if texts else ("", "")
    return Hits(messages=len(hits), filtered=len(shown), terms=counts,
                persons=sorted(per_person.values(), key=lambda p: (-p.count, p.person)),
                items=shown[offset:offset + limit], ids=[h.message_id for h in shown[:MAX_IDS]],
                truncated_ids=len(shown) > MAX_IDS)
