"""Checking the machine-read texts against the file: the text on an image (OCR) or a voice message's transcript.

The investigator listens to the recording or looks at the image and either marks the machine text as checked, or corrects
it. The corrected text becomes the text the program reads everywhere (search, keyword lists, extracted data, reports);
the machine text is kept beside it, and a correction can be undone. Every step goes into text_review (the full history:
before and after) and into the audit log. What the reports show: whether a text is machine-read, checked, or corrected.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

from .audit import AuditLog
from .casemeta import read_meta
from .notes import _transaction

TABLES = {"image": "image_text", "audio": "audio_text"}
STATUS_LABELS = {"": "gépi, nem ellenőrzött", "checked": "ellenőrzött", "corrected": "javított"}
KIND_LABELS = {"image": "kép szövege", "audio": "hangüzenet átirata"}
MAX_TEXT = 20000


class ReviewError(ValueError):
    pass


@dataclass
class ReviewStep:
    id: int
    action: str
    status: str
    text: str
    previous_text: str
    machine_text: str
    reviewed_by: str
    created_at: int


def _table(kind: str) -> str:
    if kind not in TABLES:
        raise ReviewError(f"Ismeretlen fajta: {kind}")
    return TABLES[kind]


def _row(db: sqlite3.Connection, kind: str, sha256: str) -> sqlite3.Row:
    row = db.execute(f"SELECT id, text, machine_text, review_status, error FROM {_table(kind)} WHERE blob_sha256 = ?",
                     (sha256,)).fetchone()
    if row is None:
        raise ReviewError("Ennek a fájlnak még nincs kiolvasott szövege.")
    if row["error"]:
        raise ReviewError("Ezt a fájlt nem sikerült kiolvasni, nincs mit ellenőrizni.")
    return row


def reviewer(db: sqlite3.Connection) -> str:
    """Who reviews: the investigator named in the case data, if any."""
    meta = read_meta(db)
    return f"{meta.author_name} ({meta.role_label})" if meta.author_name else ""


def review(db: sqlite3.Connection, audit: AuditLog, kind: str, sha256: str, action: str, text: str | None = None,
           actor: str = "investigator") -> dict:
    """action: 'check' (the machine text is right), 'correct' (text replaces it), 'revert' (back to the machine text,
    not checked). Returns the new state."""
    table = _table(kind)
    row = _row(db, kind, sha256)
    previous, machine = row["text"], row["machine_text"]
    if action == "check":
        if row["review_status"] == "corrected":
            raise ReviewError("Ez a szöveg javított, már a vizsgálóé; a gépi szövegre a Visszaállítás visz vissza.")
        new_text, status = machine, "checked"
    elif action == "correct":
        new_text = "\n".join(line.rstrip() for line in (text or "").strip().splitlines())
        if len(new_text) > MAX_TEXT:
            raise ReviewError(f"A szöveg legfeljebb {MAX_TEXT} karakter lehet.")
        if new_text == machine:
            status = "checked"                             # "corrected" to what the machine read: that is a check
        else:
            status = "corrected"
    elif action == "revert":
        new_text, status = machine, ""
    else:
        raise ReviewError(f"Ismeretlen művelet: {action}")
    by = reviewer(db)
    now = int(time.time() * 1000)

    def work():
        db.execute(f"UPDATE {table} SET text = ?, review_status = ?, reviewed_by = ?, reviewed_at = ? WHERE id = ?",
                   (new_text, status, by if status else "", now if status else None, row["id"]))
        db.execute("""INSERT INTO text_review(kind, blob_sha256, action, status, text, previous_text, machine_text, reviewed_by, created_at)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (kind, sha256, action, status, new_text, previous, machine, by, now))
    _transaction(db, work)
    audit.append("text.review", {"kind": kind, "sha256": sha256, "action": action, "status": status, "text": new_text,
                                 "previous_text": previous, "machine_text": machine, "reviewed_by": by}, actor)
    return state(db, kind, sha256)


def state(db: sqlite3.Connection, kind: str, sha256: str) -> dict:
    row = db.execute(f"SELECT text, machine_text, review_status, reviewed_by, reviewed_at FROM {_table(kind)} WHERE blob_sha256 = ?",
                     (sha256,)).fetchone()
    if row is None:
        raise ReviewError("Ennek a fájlnak még nincs kiolvasott szövege.")
    return {**dict(row), "status_label": STATUS_LABELS.get(row["review_status"], row["review_status"])}


def history(db: sqlite3.Connection, kind: str, sha256: str) -> list[ReviewStep]:
    _table(kind)
    return [ReviewStep(**dict(r)) for r in db.execute(
        """SELECT id, action, status, text, previous_text, machine_text, reviewed_by, created_at FROM text_review
           WHERE kind = ? AND blob_sha256 = ? ORDER BY id""", (kind, sha256))]


def counts(db: sqlite3.Connection) -> dict[str, dict[str, int]]:
    """Per kind: how many texts (with text, read without error) are machine-only, checked, corrected."""
    out = {}
    for kind, table in TABLES.items():
        c = {"": 0, "checked": 0, "corrected": 0}
        for status, n in db.execute(f"SELECT review_status, COUNT(*) FROM {table} WHERE error = '' AND machine_text <> '' GROUP BY 1"):
            c[status] = n
        out[kind] = c
    return out


def unchecked_in_marked(db: sqlite3.Connection) -> int:
    """Marked messages that rest on a machine-read text nobody checked yet (an attachment with unchecked read text)."""
    return db.execute(
        """SELECT COUNT(DISTINCT k.message_id) FROM message_mark k JOIN attachment a ON a.message_id = k.message_id
           WHERE EXISTS (SELECT 1 FROM image_text t WHERE t.blob_sha256 = a.blob_sha256 AND t.error = '' AND t.machine_text <> '' AND t.review_status = '')
              OR EXISTS (SELECT 1 FROM audio_text t WHERE t.blob_sha256 = a.blob_sha256 AND t.error = '' AND t.machine_text <> '' AND t.review_status = '')"""
    ).fetchone()[0]


SCOPES = ("marked", "keyword", "all")


def worklist(db: sqlite3.Connection, scope: str = "marked", keyword_list_id: int | None = None, term: str | None = None) -> dict:
    """The machine-read texts to check, in the order of the messages they came with: of the marked messages, of a keyword
    list's hits (one term of it, if given), or of the whole case. One entry per file (a forwarded recording is checked
    once), at its first message in the scope. Only texts with something to check (read without error, not empty).
    Returns every entry with its state and the counts, so the page can show how far the checking got."""
    if scope not in SCOPES:
        raise ReviewError(f"Ismeretlen kör: {scope}")
    wanted: set[int] | None = None
    if scope == "marked":
        wanted = {r[0] for r in db.execute("SELECT message_id FROM message_mark")}
    elif scope == "keyword":
        from . import keywords as kw
        if keyword_list_id is None:
            raise ReviewError("Válassz kulcsszólistát.")
        try:
            terms = kw.get_list(db, keyword_list_id).term_list
        except kw.KeywordError as error:
            raise ReviewError(str(error)) from None
        if term is not None and term not in terms:
            raise ReviewError(f"A(z) „{term}” kifejezés nincs a listában.")
        wanted = set(kw.search_terms(db, [term] if term else terms)[0])
    first: dict[tuple[str, str], dict] = {}
    for kind, table in TABLES.items():
        for mid, ts, sha, status in db.execute(
                f"""SELECT a.message_id, m.ts, t.blob_sha256, t.review_status FROM attachment a
                    JOIN message m ON m.id = a.message_id JOIN {table} t ON t.blob_sha256 = a.blob_sha256
                    WHERE t.error = '' AND t.machine_text <> '' ORDER BY m.ts, m.id"""):
            if wanted is not None and mid not in wanted:
                continue
            first.setdefault((kind, sha), {"kind": kind, "sha256": sha, "message_id": mid, "ts": ts, "status": status})
    items = sorted(first.values(), key=lambda x: (x["ts"], x["message_id"], x["kind"]))
    counts = {"total": len(items), "unchecked": 0, "checked": 0, "corrected": 0}
    for x in items:
        counts[x["status"] or "unchecked"] += 1
    return {"scope": scope, "counts": counts, "items": items}
