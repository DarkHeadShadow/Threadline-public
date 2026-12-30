"""The header and footer of the reports: set once for the program (the organisation's own), and changed for one case
when needed.

Each is three parts (left, centre, right) of plain text with fields in braces, filled when a report is made:
{szervezet} the organisation, {ügy} the case's title, {ügyszám} its reference, {készítő} who investigates, {szerep} their
role, {jelentés} the report's title, {dátum} the day it is made, {oldal} / {oldalak} the page and the number of pages
(in the PDF; on screen they are left out).

The program's own lives in the user's folder (report_layout.json next to the list of recent cases), never in a case; a
case's own in the case (case_meta "report_layout", logged as case.update). In a printed report the header and footer
are on every page (CSS page margin boxes, which the browser's PDF printing draws); on screen they stand at the top and
the bottom. What was used goes into the report's audit entry.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

from .audit import AuditLog

PARTS = ("left", "center", "right")
FIELDS = ("szervezet", "ügy", "ügyszám", "készítő", "szerep", "jelentés", "dátum", "oldal", "oldalak")
MAX_TEXT = 200
DEFAULT = {
    "organization": "",
    "header": {"left": "{szervezet}", "center": "", "right": "{ügyszám}"},
    "footer": {"left": "{jelentés} · {dátum}", "center": "", "right": "{oldal}. oldal / {oldalak}"},
}
FILE_NAME = "report_layout.json"
CASE_KEY = "report_layout"
_FIELD = re.compile(r"\{([^{}]+)\}")


class LayoutError(ValueError):
    pass


def clean(layout: dict | None) -> dict:
    """A layout with every part present and nothing else; text cut to its limit."""
    layout = layout or {}
    out = {"organization": str(layout.get("organization", DEFAULT["organization"]) or "")[:MAX_TEXT]}
    for where in ("header", "footer"):
        given = layout.get(where) or {}
        if not isinstance(given, dict):
            raise LayoutError(f"{where}: left / center / right")
        out[where] = {p: str(given.get(p, DEFAULT[where][p]) or "")[:MAX_TEXT].replace("\r", "") for p in PARTS}
    return out


def unknown_fields(layout: dict) -> list[str]:
    """Fields in braces the program does not know (a typo would otherwise print as it is)."""
    found = {f for where in ("header", "footer") for p in PARTS for f in _FIELD.findall(layout[where][p])}
    return sorted(found - set(FIELDS))


# the program's own -------------------------------------------------------------------------------------------------

def read_global(folder: Path) -> dict:
    try:
        return clean(json.loads((folder / FILE_NAME).read_text(encoding="utf-8")))
    except (OSError, ValueError, LayoutError):
        return clean(None)


def write_global(folder: Path, layout: dict) -> dict:
    layout = clean(layout)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / (FILE_NAME + ".tmp")
    tmp.write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / FILE_NAME)
    return layout


# a case's own ------------------------------------------------------------------------------------------------------

def read_case(db: sqlite3.Connection) -> dict | None:
    try:
        row = db.execute("SELECT value FROM case_meta WHERE key = ?", (CASE_KEY,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None or not row[0]:
        return None
    try:
        return clean(json.loads(row[0]))
    except (ValueError, LayoutError):
        return None


def write_case(db: sqlite3.Connection, audit: AuditLog, layout: dict | None, actor: str = "investigator") -> dict | None:
    """The case's own header and footer; None goes back to the program's."""
    old = read_case(db)
    new = clean(layout) if layout is not None else None
    if new == old:
        return new
    from .notes import _transaction
    now = int(time.time() * 1000)
    if new is None:
        _transaction(db, lambda: db.execute("DELETE FROM case_meta WHERE key = ?", (CASE_KEY,)))
    else:
        _transaction(db, lambda: db.execute(
            """INSERT INTO case_meta(key, value, updated_at) VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
            (CASE_KEY, json.dumps(new, ensure_ascii=False), now)))
    audit.append("case.update", {"changes": {CASE_KEY: {"old": old, "new": new}}}, actor)
    return new


def effective(db: sqlite3.Connection, folder: Path) -> tuple[dict, str]:
    """The layout a report of this case uses, and whose it is ('case' or 'program')."""
    own = read_case(db)
    return (own, "case") if own is not None else (read_global(folder), "program")


# filling and drawing -----------------------------------------------------------------------------------------------

def values(layout: dict, meta, report_title: str, created_at: int) -> dict[str, str]:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day = datetime.fromtimestamp(created_at / 1000, ZoneInfo("Europe/Budapest")).strftime("%Y.%m.%d.")
    return {"szervezet": layout["organization"], "ügy": meta.title, "ügyszám": meta.reference, "készítő": meta.author_name,
            "szerep": meta.role_label if meta.author_name else "", "jelentés": report_title, "dátum": day}


def _pieces(text: str, filled: dict[str, str]) -> list[tuple[str, str]]:
    """The text as ('text', …) and ('page' / 'pages', '') pieces, every other field filled in."""
    out: list[tuple[str, str]] = []
    at = 0
    for m in _FIELD.finditer(text):
        if m.start() > at:
            out.append(("text", text[at:m.start()]))
        name = m.group(1)
        if name == "oldal":
            out.append(("page", ""))
        elif name == "oldalak":
            out.append(("pages", ""))
        else:
            out.append(("text", filled.get(name, m.group(0))))
        at = m.end()
    if at < len(text):
        out.append(("text", text[at:]))
    return out


def _css_string(text: str) -> str:
    """A CSS string literal: backslash, quote and line breaks escaped, and nothing that could end the style element."""
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\A ").replace("<", "\\3C ").replace(">", "\\3E ")
    return f'"{text}"'


def _css_content(text: str, filled: dict[str, str]) -> str:
    parts = []
    for kind, value in _pieces(text, filled):
        parts.append("counter(page)" if kind == "page" else "counter(pages)" if kind == "pages" else _css_string(value))
    return " ".join(parts)


def page_css(layout: dict, filled: dict[str, str]) -> str:
    """@page rules: A4, the header and footer in the margin boxes of every printed page."""
    boxes = []
    for where, edge in (("header", "top"), ("footer", "bottom")):
        for part in PARTS:
            text = layout[where][part]
            if text.strip():
                boxes.append(f"@{edge}-{part} {{ content: {_css_content(text, filled)}; font: 8.5pt system-ui, 'Segoe UI', sans-serif; "
                             f"color: #5b6470; white-space: pre; }}")
    return "@page { size: A4; margin: 20mm 15mm 18mm; " + " ".join(boxes) + " }\n"


_SEP = r"[\s·|–\-/,:]*"
_MARK = "\uE000"   # a private-use character standing in for a removed page field


def screen_text(text: str, filled: dict[str, str]) -> str:
    """The part as shown on screen: the page fields mean nothing there and go, with their words and separators."""
    t = re.sub(r"(?i)(oldal\s*:?\s*)?\{oldal\}\.?(\s*oldal)?", _MARK, text)
    t = re.sub(r"(?i)\{oldalak\}(\s*oldal)?", _MARK, t)
    if _MARK not in t:
        return "".join(v for _, v in _pieces(text, filled))
    t = re.sub(f"{_SEP}{_MARK}(?:{_SEP}{_MARK})*{_SEP}", " ", t)
    return "".join(v for _, v in _pieces(t, filled)).strip()
