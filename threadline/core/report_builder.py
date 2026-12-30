"""The report builder: one large report of the case, put together from chapters and from material picked anywhere in the
program.

A report being built (report_draft, schema 0020) is a list of chapters in order, each on or off, each with the
investigator's own text before it. The program's chapters fill themselves from the case when the report is made (the
sources, how the work went, the statistics, the people, the groups, the data found with several people, the marked
messages, the chronology, the notes); the investigator's own chapters are text only. "Kijelölt anyag" holds what was
added with "+ Jelentésbe" (report_item): messages, persons, groups, found data, chronology events, notes – in the
investigator's order, each with an optional comment.

The finished report is written like every other (core/report.py): one self-contained HTML file in <case>/reports/,
without any script, its SHA-256 in the audit log (report.create, kind "composite"), so it is listed, checked, printed to
PDF and handed over the same way. The header and footer (core/report_layout.py) go on every printed page.
Every change of a draft is logged (report.draft.*, report.items.*): the report is work product, and its making can be
followed.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .audit import AuditLog
from .case import Case
from .casemeta import read_meta
from .notes import _transaction
from .report import (BUDAPEST, CSS, PLATFORM, ReportError, ReportResult, _HashingWriter, _e, _fmt_local, _fmt_utc,
                     _note_html, _num, _row, _slug, _stats_html, _write_messages)
from . import report_layout

SECTIONS = (  # key, title, on by default, what it holds (shown in the builder)
    ("cover", "Címlap", True, "Az ügy, a készítő, a dátum."),
    ("toc", "Tartalom", True, "A fejezetek listája."),
    ("case", "Az ügy", True, "Ügyszám, státusz, leírás, a vizsgálatot készítő."),
    ("sources", "Felhasznált források", True, "Minden importált forrás: típus, útvonal, SHA-256, mikor, hány üzenet, az utolsó újraellenőrzés."),
    ("process", "A feldolgozás menete", True, "Folyamatábra a vizsgálat lépéseiről (Áttekintés), és a munka az audit-napló szerint."),
    ("stats", "Statisztikák", True, "Üzenetek havonta (diagram és táblázat), csatornák, a hét napjai, napszakok, beszélgetések, hívások, fájlok."),
    ("persons", "A legfontosabb személyek", True, "A 15 legtöbb üzenetet váltó személy: forgalom, időszak, fiókok."),
    ("groups", "Csoportos beszélgetések", True, "A 15 legforgalmasabb csoport: tagok, üzenetek, a tulajdonos részvétele."),
    ("shared", "Közös adatok", True, "Telefonszámok, címek, számlák, amelyek több személynél is előfordulnak; a legtöbb adaton osztozó párok."),
    ("changes", "Kommunikációs változások", True, "Elhallgatások, megugrások, szokatlan éjszakai hetek, csatornaváltások (a Változások oldal alapküszöbeivel), a legjelentősebb 30."),
    ("items", "Kijelölt anyag", True, "Amit a „+ Jelentésbe” gombbal adtál hozzá, a te sorrendedben, megjegyzéssel."),
    ("marked", "Megjelölt üzenetek", True, "Az összes megjelölt (★) üzenet, teljes forrásadatokkal és a hozzájuk írt jegyzetekkel."),
    ("chronology", "Kronológia", True, "Az események időrendben, az alátámasztó üzenetekkel."),
    ("notes", "Vizsgálói jegyzetek", False, "Az általános és a személyekről írt jegyzetek."),
    ("summary", "Összegzés", True, "A te szöveged (üresen kimarad)."),
    ("integrity", "A jelentés hitelessége", True, "Az audit-napló állapota, a séma, a fejléc forrása; hogyan ellenőrizhető a fájl."),
)
SECTION_KEYS = tuple(k for k, *_ in SECTIONS)
TEXT_ONLY = {"summary"}
KINDS = {"message": "Üzenet", "person": "Személy", "group": "Csoport", "data": "Kinyert adat", "event": "Kronológia-esemény", "note": "Jegyzet",
         "compare": "Két személy összevetése", "figure": "Ábra", "heading": "Alcím"}
_HEADING = re.compile(r"^h\d{1,16}$")      # an investigator's subheading between the items: its text is in the comment
DATA_KINDS = {"phone": "Telefonszám", "email": "E-mail-cím", "url": "Webcím", "iban": "IBAN", "account": "Bankszámlaszám", "crypto": "Kriptocím"}
MAX_TITLE = 120
CONTEXT_CHOICES = (0, 2, 5, 10)      # messages before and after a picked one, from the same conversation
MAX_TEXT = 20000
MAX_ITEMS = 2000
MAX_ADD = 1000
TOP = 15
DEFAULT_TITLE = "Összefoglaló jelentés"
_CUSTOM = re.compile(r"^custom-\d{1,6}$")

BUILDER_CSS = """
.page-head, .page-foot { display: flex; justify-content: space-between; gap: 12px; font-size: 11px; color: var(--muted); border-bottom: 1px solid var(--line); padding-bottom: 4px; margin-bottom: 16px; }
.page-foot { border-bottom: 0; border-top: 1px solid var(--line); padding-top: 4px; margin: 28px 0 0; }
.page-head span, .page-foot span { flex: 1; white-space: pre-wrap; } .page-head span:nth-child(2), .page-foot span:nth-child(2) { text-align: center; }
.page-head span:last-child, .page-foot span:last-child { text-align: right; }
.cover { min-height: 70vh; display: flex; flex-direction: column; justify-content: center; gap: 6px; break-after: page; }
.cover .org { font-size: 15px; color: var(--muted); letter-spacing: .04em; text-transform: uppercase; }
.cover h1 { font-size: 34px; margin: 10px 0 4px; } .cover .sub { font-size: 18px; color: var(--accent); }
.cover table { max-width: 560px; margin-top: 26px; }
section.chapter { break-before: page; } section.chapter.first { break-before: auto; }
.chapter > h2 { font-size: 22px; border-bottom: 2px solid var(--accent); }
.intro { white-space: pre-wrap; overflow-wrap: anywhere; margin: 8px 0 14px; padding: 8px 12px; border-left: 4px solid var(--accent); background: #f3f6fa; }
.intro .tag, .comment .tag { display: block; font-size: 11px; font-weight: 700; color: var(--accent); }
.comment { white-space: pre-wrap; overflow-wrap: anywhere; margin: 14px 0 4px; padding: 6px 10px; border: 1px dashed #b07d12; border-radius: 4px; background: #fff8e6; font-size: 13px; }
.comment .tag { color: #7a5600; }
.msg.ctx { opacity: .62; font-size: 13px; } .msg.focus { box-shadow: 0 0 0 2px #24527a; }
@media print { .msg.ctx { opacity: .75; } }
.item { margin: 10px 0 22px; } .item > h4 { font-size: 15px; margin: 14px 0 4px; }
.item-heading { font-size: 18px; margin: 26px 0 6px; padding-bottom: 3px; border-bottom: 1px solid var(--line); color: var(--accent); break-after: avoid; }
.toc ol { line-height: 1.9; } .toc a { color: inherit; text-decoration: none; }
.flow { width: 100%; height: auto; margin: 8px 0 14px; }
figure.fig { margin: 8px 0 14px; break-inside: avoid; } figure.fig svg { display: block; max-width: 100%; height: auto; }
figure.fig figcaption { font-size: 12px; margin-top: 4px; }
.chart { width: 100%; height: auto; margin: 4px 0 10px; }
.state-done { color: #1e7a3c; font-weight: 600; } .state-partial, .state-warn { color: #8a5a00; font-weight: 600; } .state-todo { color: #b3261e; font-weight: 600; }
@media print { .page-head, .page-foot { display: none; } .cover { min-height: 230mm; } }
"""


class BuilderError(ValueError):
    pass


def _now() -> int:
    return int(time.time() * 1000)


# drafts ------------------------------------------------------------------------------------------------------------

def default_sections() -> list[dict]:
    return [{"key": k, "on": on, "title": t, "text": ""} for k, t, on, _ in SECTIONS]


def catalog() -> list[dict]:
    return [{"key": k, "title": t, "on": on, "about": about, "text_only": k in TEXT_ONLY} for k, t, on, about in SECTIONS]


def _clean_sections(given: list) -> list[dict]:
    if not isinstance(given, list):
        raise BuilderError("A fejezetek listája hiányzik.")
    out, seen = [], set()
    titles = {k: t for k, t, *_ in SECTIONS}
    for s in given:
        if not isinstance(s, dict):
            raise BuilderError("Hibás fejezet.")
        key = str(s.get("key", ""))
        if key not in titles and not _CUSTOM.fullmatch(key):
            raise BuilderError(f"Ismeretlen fejezet: {key}")
        if key in seen:
            raise BuilderError(f"Kétszer szereplő fejezet: {key}")
        seen.add(key)
        title = " ".join(str(s.get("title") or titles.get(key, "")).split())[:MAX_TITLE]
        if not title:
            raise BuilderError("A saját fejezetnek címe kell.")
        text = str(s.get("text") or "").replace("\r\n", "\n")
        if len(text) > MAX_TEXT:
            raise BuilderError(f"Túl hosszú szöveg ({title}): legfeljebb {MAX_TEXT} karakter.")
        clean = {"key": key, "on": bool(s.get("on", True)), "title": title, "text": text}
        if key == "items":                                # the messages picked: with how many of their neighbours
            context = s.get("context", 0)
            if context not in CONTEXT_CHOICES:
                raise BuilderError(f"Környezet: {', '.join(map(str, CONTEXT_CHOICES))} üzenet.")
            clean["context"] = context
        out.append(clean)
    for k, t, _, _ in SECTIONS:                           # a chapter left out stays known, switched off
        if k not in seen:
            out.append({"key": k, "on": False, "title": t, "text": ""})
    return out


def _title(title: str) -> str:
    title = " ".join(str(title or "").split())
    if not title:
        raise BuilderError("A jelentésnek címe kell.")
    if len(title) > MAX_TITLE:
        raise BuilderError(f"Túl hosszú cím: legfeljebb {MAX_TITLE} karakter.")
    return title


def create_draft(db: sqlite3.Connection, audit: AuditLog, title: str = DEFAULT_TITLE, actor: str = "investigator") -> int:
    title, now = _title(title), _now()
    draft_id = _transaction(db, lambda: db.execute(
        "INSERT INTO report_draft(title, sections, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (title, json.dumps(default_sections(), ensure_ascii=False), now, now)).lastrowid)
    audit.append("report.draft.create", {"draft_id": draft_id, "title": title}, actor)
    return draft_id


def _row_of(db: sqlite3.Connection, draft_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM report_draft WHERE id = ? AND deleted_at IS NULL", (draft_id,)).fetchone()
    if row is None:
        raise BuilderError("Nincs ilyen jelentésterv.")
    return row


def list_drafts(db: sqlite3.Connection) -> list[dict]:
    return [{"id": r["id"], "title": r["title"], "created_at": r["created_at"], "updated_at": r["updated_at"], "items": r["items"]}
            for r in db.execute(
                """SELECT d.*, (SELECT COUNT(*) FROM report_item i WHERE i.draft_id = d.id) AS items FROM report_draft d
                   WHERE d.deleted_at IS NULL ORDER BY d.updated_at DESC, d.id DESC""")]


def update_draft(db: sqlite3.Connection, audit: AuditLog, draft_id: int, *, title: str | None = None, sections: list | None = None,
                 actor: str = "investigator") -> None:
    row = _row_of(db, draft_id)
    new_title = _title(title) if title is not None else row["title"]
    new_sections = _clean_sections(sections) if sections is not None else json.loads(row["sections"])
    old_sections = json.loads(row["sections"])
    if new_title == row["title"] and new_sections == old_sections:
        return
    _transaction(db, lambda: db.execute("UPDATE report_draft SET title = ?, sections = ?, updated_at = ? WHERE id = ?",
                                        (new_title, json.dumps(new_sections, ensure_ascii=False), _now(), draft_id)))
    changed = sorted({s["key"] for s in new_sections} ^ {s["key"] for s in old_sections}
                     | {s["key"] for s in new_sections for o in old_sections if o["key"] == s["key"] and o != s})
    audit.append("report.draft.edit", {"draft_id": draft_id, "title": new_title, "changed_sections": changed,
                                       "order": [s["key"] for s in new_sections if s["on"]]}, actor)


def delete_draft(db: sqlite3.Connection, audit: AuditLog, draft_id: int, actor: str = "investigator") -> None:
    row = _row_of(db, draft_id)
    _transaction(db, lambda: db.execute("UPDATE report_draft SET deleted_at = ? WHERE id = ?", (_now(), draft_id)))
    audit.append("report.draft.delete", {"draft_id": draft_id, "title": row["title"]}, actor)


# the material picked for a draft -----------------------------------------------------------------------------------

def _check_item(db: sqlite3.Connection, kind: str, ref: str) -> str:
    """The item's key in its stored form; refused when the case has no such thing."""
    if kind not in KINDS:
        raise BuilderError(f"Ismeretlen tétel: {kind}")
    ref = str(ref).strip()
    if kind == "data":
        k, _, value = ref.partition(":")
        if k not in DATA_KINDS or not value:
            raise BuilderError("Kinyert adat: „fajta:érték”.")
        return ref
    if kind == "heading":
        if not _HEADING.fullmatch(ref):
            raise BuilderError("Alcím: „h<szám>”.")
        return ref
    if kind == "figure":
        from .figures import FigureError, canonical, clean
        try:
            return canonical(clean(db, json.loads(ref)))
        except (ValueError, FigureError) as error:
            raise BuilderError(f"Ábra: {error}") from None
    if kind == "compare":
        a, _, b = ref.partition("-")
        if not (a.isdigit() and b.isdigit()) or a == b:
            raise BuilderError("Összevetés: „személy-személy”.")
        for pid in (a, b):
            if db.execute("SELECT 1 FROM person WHERE id = ? AND merged_into IS NULL AND is_owner = 0", (int(pid),)).fetchone() is None:
                raise BuilderError(f"Nincs ilyen személy: #{pid}")
        return f"{min(int(a), int(b))}-{max(int(a), int(b))}"
    if not ref.isdigit():
        raise BuilderError(f"Hibás azonosító: {ref}")
    sql = {"message": "SELECT 1 FROM message WHERE id = ?", "person": "SELECT 1 FROM person WHERE id = ? AND merged_into IS NULL",
           "group": "SELECT 1 FROM conversation WHERE id = ? AND is_group = 1",
           "event": "SELECT 1 FROM chronology_event WHERE id = ? AND deleted_at IS NULL",
           "note": "SELECT 1 FROM note WHERE id = ? AND deleted_at IS NULL"}[kind]
    if db.execute(sql, (int(ref),)).fetchone() is None:
        raise BuilderError(f"Nincs ilyen {KINDS[kind].lower()}: #{ref}")
    return str(int(ref))


def add_items(db: sqlite3.Connection, audit: AuditLog, draft_id: int, items: list[dict], actor: str = "investigator") -> int:
    """Appends the items not yet in the draft; returns how many were added."""
    _row_of(db, draft_id)
    if len(items) > MAX_ADD:
        raise BuilderError(f"Egyszerre legfeljebb {MAX_ADD} tétel adható hozzá.")
    clean = list(dict.fromkeys((i.get("kind", ""), _check_item(db, str(i.get("kind", "")), str(i.get("ref", "")))) for i in items))
    texts = {(i.get("kind"), str(i.get("ref", "")).strip()): " ".join(str(i.get("comment") or "").split())[:MAX_TITLE] for i in items}
    if any(k == "heading" and not texts.get((k, r)) for k, r in clean):
        raise BuilderError("Az alcímnek szövege kell.")
    have = {(r[0], r[1]) for r in db.execute("SELECT kind, ref FROM report_item WHERE draft_id = ?", (draft_id,))}
    new = [x for x in clean if x not in have]
    if not new:
        return 0
    if len(have) + len(new) > MAX_ITEMS:
        raise BuilderError(f"Egy jelentésben legfeljebb {MAX_ITEMS} kijelölt tétel lehet.")
    now = _now()

    def work():
        top = db.execute("SELECT COALESCE(MAX(position), 0) FROM report_item WHERE draft_id = ?", (draft_id,)).fetchone()[0]
        db.executemany("INSERT INTO report_item(draft_id, kind, ref, position, added_at, comment) VALUES (?, ?, ?, ?, ?, ?)",
                       [(draft_id, k, r, top + i + 1, now, texts.get((k, r), "") if k == "heading" else "") for i, (k, r) in enumerate(new)])
        db.execute("UPDATE report_draft SET updated_at = ? WHERE id = ?", (now, draft_id))
    _transaction(db, work)
    audit.append("report.items.add", {"draft_id": draft_id, "items": [{"kind": k, "ref": r} for k, r in new]}, actor)
    return len(new)


def remove_item(db: sqlite3.Connection, audit: AuditLog, draft_id: int, item_id: int, actor: str = "investigator") -> None:
    row = db.execute("SELECT kind, ref FROM report_item WHERE id = ? AND draft_id = ?", (item_id, draft_id)).fetchone()
    if row is None:
        raise BuilderError("Nincs ilyen tétel a jelentésben.")
    _transaction(db, lambda: (db.execute("DELETE FROM report_item WHERE id = ?", (item_id,)),
                              db.execute("UPDATE report_draft SET updated_at = ? WHERE id = ?", (_now(), draft_id))))
    audit.append("report.items.remove", {"draft_id": draft_id, "items": [{"kind": row["kind"], "ref": row["ref"]}]}, actor)


def edit_item(db: sqlite3.Connection, audit: AuditLog, draft_id: int, item_id: int, comment: str, actor: str = "investigator") -> None:
    row = db.execute("SELECT kind, ref, comment FROM report_item WHERE id = ? AND draft_id = ?", (item_id, draft_id)).fetchone()
    if row is None:
        raise BuilderError("Nincs ilyen tétel a jelentésben.")
    comment = str(comment or "").replace("\r\n", "\n").strip()
    if row["kind"] == "heading":                     # a subheading: one line, never empty
        comment = " ".join(comment.split())[:MAX_TITLE]
        if not comment:
            raise BuilderError("Az alcímnek szövege kell.")
    if len(comment) > MAX_TEXT:
        raise BuilderError(f"Túl hosszú megjegyzés: legfeljebb {MAX_TEXT} karakter.")
    if comment == row["comment"]:
        return
    _transaction(db, lambda: (db.execute("UPDATE report_item SET comment = ? WHERE id = ?", (comment, item_id)),
                              db.execute("UPDATE report_draft SET updated_at = ? WHERE id = ?", (_now(), draft_id))))
    audit.append("report.items.edit", {"draft_id": draft_id, "item": {"kind": row["kind"], "ref": row["ref"]},
                                       "comment_chars": len(comment)}, actor)


def order_items(db: sqlite3.Connection, audit: AuditLog, draft_id: int, item_ids: list[int], actor: str = "investigator") -> None:
    _row_of(db, draft_id)
    have = [r[0] for r in db.execute("SELECT id FROM report_item WHERE draft_id = ? ORDER BY position, id", (draft_id,))]
    if sorted(have) != sorted(item_ids) or len(set(item_ids)) != len(item_ids):
        raise BuilderError("A sorrendben a jelentés minden tételének pontosan egyszer kell szerepelnie.")
    if have == list(item_ids):
        return
    _transaction(db, lambda: (db.executemany("UPDATE report_item SET position = ? WHERE id = ?",
                                             [(i + 1, item_id) for i, item_id in enumerate(item_ids)]),
                              db.execute("UPDATE report_draft SET updated_at = ? WHERE id = ?", (_now(), draft_id))))
    audit.append("report.items.order", {"draft_id": draft_id, "items": len(item_ids)}, actor)


def _phone(value: str) -> str:
    return f"+{value}"


def item_label(db: sqlite3.Connection, kind: str, ref: str) -> tuple[str, str, bool]:
    """(label, detail, still there) of an item, for the builder's list."""
    if kind == "heading":
        return "", "", True
    if kind == "data":
        k, _, value = ref.partition(":")
        return (_phone(value) if k == "phone" else value), DATA_KINDS.get(k, k), True
    if kind == "figure":
        from .figures import FigureError, clean, describe
        try:
            title, settings = describe(db, clean(db, json.loads(ref)))
            return title, settings, True
        except (ValueError, FigureError) as error:
            return "Ábra", str(error), False
    if kind == "compare":
        rows = [db.execute("SELECT name, merged_into FROM person WHERE id = ?", (int(x),)).fetchone() for x in ref.split("-")]
        names = [r["name"] if r else "?" for r in rows]
        return " – ".join(names), "", all(r is not None and r["merged_into"] is None for r in rows)
    i = int(ref)
    if kind == "message":
        r = db.execute("""SELECT m.ts, m.sender, m.body, m.conversation, c.platform FROM message m
                          JOIN conversation c ON c.id = m.conversation_id WHERE m.id = ?""", (i,)).fetchone()
        if r is None:
            return f"#{i}", "", False
        body = " ".join((r["body"] or "").split())
        return (f"{r['sender'] or '—'}: {body[:120]}{'…' if len(body) > 120 else ''}",
                f"{_fmt_local(r['ts'])} · {PLATFORM.get(r['platform'], r['platform'])} · {r['conversation'] or ''}", True)
    if kind == "person":
        r = db.execute("SELECT name, merged_into FROM person WHERE id = ?", (i,)).fetchone()
        return (r["name"], "összevonva" if r["merged_into"] else "", r["merged_into"] is None) if r else (f"#{i}", "", False)
    if kind == "group":
        r = db.execute("SELECT title, platform FROM conversation WHERE id = ?", (i,)).fetchone()
        return (r["title"] or f"#{i}", PLATFORM.get(r["platform"], r["platform"]), True) if r else (f"#{i}", "", False)
    if kind == "event":
        r = db.execute("SELECT title, ts, deleted_at FROM chronology_event WHERE id = ?", (i,)).fetchone()
        return (r["title"], _fmt_local(r["ts"]), r["deleted_at"] is None) if r else (f"#{i}", "", False)
    r = db.execute("SELECT body, deleted_at FROM note WHERE id = ?", (i,)).fetchone()
    if r is None:
        return f"#{i}", "", False
    body = " ".join(r["body"].split())
    return body[:120] + ("…" if len(body) > 120 else ""), "", r["deleted_at"] is None


def get_draft(db: sqlite3.Connection, draft_id: int) -> dict:
    row = _row_of(db, draft_id)
    items = []
    for r in db.execute("SELECT * FROM report_item WHERE draft_id = ? ORDER BY position, id", (draft_id,)):
        label, detail, exists = item_label(db, r["kind"], r["ref"])
        items.append({"id": r["id"], "kind": r["kind"], "ref": r["ref"], "comment": r["comment"], "added_at": r["added_at"],
                      "label": label, "detail": detail, "exists": exists})
    return {"id": row["id"], "title": row["title"], "created_at": row["created_at"], "updated_at": row["updated_at"],
            "sections": json.loads(row["sections"]), "items": items}


# drawing -------------------------------------------------------------------------------------------------------------

STATE_LABEL = {"done": "kész", "partial": "folyamatban", "todo": "hátravan", "info": "áttekintés", "warn": "részben"}
STATE_COLOR = {"done": ("#e3f2e8", "#1e7a3c"), "partial": ("#fdf1d8", "#8a5a00"), "warn": ("#fdf1d8", "#8a5a00"),
               "todo": ("#fbe4e2", "#b3261e"), "info": ("#e8eef6", "#24527a")}


def _flow_svg(steps: list[dict]) -> str:
    """The steps of the investigation as boxes joined by arrows, four in a row, each coloured by its state."""
    per_row, w, h, gap_x, gap_y = 4, 190, 64, 40, 34
    rows = (len(steps) + per_row - 1) // per_row
    width, height = per_row * w + (per_row - 1) * gap_x + 4, rows * h + (rows - 1) * gap_y + 4
    parts = [f'<svg class="flow" viewBox="0 0 {width} {height}" role="img" aria-label="A vizsgálat lépései és állapotuk" '
             'xmlns="http://www.w3.org/2000/svg" font-family="system-ui, Segoe UI, sans-serif">',
             '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
             '<path d="M0,0 L10,5 L0,10 z" fill="#5b6470"/></marker></defs>']
    centres = []
    for i, s in enumerate(steps):
        r, c = divmod(i, per_row)
        x, y = 2 + c * (w + gap_x), 2 + r * (h + gap_y)
        fill, ink = STATE_COLOR.get(s["state"], STATE_COLOR["info"])
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{ink}" stroke-width="1.5"/>'
                     f'<text x="{x + w / 2}" y="{y + 27}" text-anchor="middle" font-size="14" font-weight="700" fill="#1c1e23">{_e(s["title"])}</text>'
                     f'<text x="{x + w / 2}" y="{y + 48}" text-anchor="middle" font-size="12" fill="{ink}">{_e(STATE_LABEL.get(s["state"], s["state"]))}</text>')
        centres.append((x, y))
    for i in range(len(centres) - 1):
        (x1, y1), (x2, y2) = centres[i], centres[i + 1]
        if y1 == y2:
            parts.append(f'<line x1="{x1 + w}" y1="{y1 + h / 2}" x2="{x2 - 3}" y2="{y2 + h / 2}" stroke="#5b6470" stroke-width="1.5" marker-end="url(#arr)"/>')
        else:   # to the start of the next row
            parts.append(f'<path d="M{x1 + w / 2},{y1 + h} V{y1 + h + gap_y / 2} H{x2 + w / 2} V{y2 - 3}" fill="none" stroke="#5b6470" '
                         'stroke-width="1.5" marker-end="url(#arr)"/>')
    parts.append("</svg>")
    return "".join(parts)


def _month_chart(months: list[tuple[str, int]]) -> str:
    """Messages per month as bars (Budapest time); the table under it carries the same numbers."""
    if len(months) < 2:
        return ""
    top = max(n for _, n in months) or 1
    width, height, left, bottom, top_pad = 900, 220, 46, 26, 10
    plot_w, plot_h = width - left - 6, height - bottom - top_pad
    step = plot_w / len(months)
    bar = max(1.0, min(step - 2, 28.0))                       # few months: narrow bars, not slabs
    parts = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Üzenetek havonta" xmlns="http://www.w3.org/2000/svg" '
             'font-family="system-ui, Segoe UI, sans-serif" font-size="11" fill="#5b6470">']
    for frac in (0, .5, 1):
        y = top_pad + plot_h * (1 - frac)
        parts.append(f'<line x1="{left}" x2="{width - 6}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e3e7ec"/>'
                     f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{_num(round(top * frac))}</text>')
    for i, (month, n) in enumerate(months):
        h = plot_h * n / top
        x = left + i * step + (step - bar) / 2
        if n:
            parts.append(f'<rect x="{x:.1f}" y="{top_pad + plot_h - h:.1f}" width="{bar:.1f}" height="{max(h, .8):.1f}" rx="{min(2, bar / 2):.1f}" fill="#24527a">'
                         f'<title>{month}: {_num(n)}</title></rect>')
        if month.endswith("-01") or i == 0:
            parts.append(f'<text x="{left + i * step:.1f}" y="{height - 8}">{month[:4]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _intro(section: dict) -> str:
    return f'<div class="intro"><span class="tag">A vizsgáló szövege</span>{_e(section["text"])}</div>' if section["text"].strip() else ""


def _months(db: sqlite3.Connection) -> list[tuple[str, int]]:
    counts: Counter = Counter()
    for hour, n in db.execute("SELECT ts / 3600000, COUNT(*) FROM message GROUP BY 1"):
        counts[datetime.fromtimestamp(hour * 3600, BUDAPEST).strftime("%Y-%m")] += n
    if not counts:
        return []
    first, last = min(counts), max(counts)
    out, (y, m) = [], (int(first[:4]), int(first[5:]))
    while f"{y:04d}-{m:02d}" <= last:
        out.append((f"{y:04d}-{m:02d}", counts.get(f"{y:04d}-{m:02d}", 0)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


_HEAD_ROW = re.compile(r"<table>(<tr>(?:<th[^>]*>.*?</th>)+</tr>)", re.DOTALL)


def _thead(html: str) -> str:
    """A table's first row of headings as <thead>: a printed table that runs onto the next page repeats it there."""
    return _HEAD_ROW.sub(r"<table><thead>\1</thead>", html)


@dataclass
class _Ctx:
    case: Case
    db: sqlite3.Connection
    entities: list
    embed_media: bool
    totals: dict
    messages: set
    words: object = None              # the case's word counts (core/terms.py), counted when an item needs them
    context: int = 0                  # messages before and after each picked message

    def words_total(self):
        if self.words is None:
            from .terms import case_counts
            self.words = case_counts(self.db)
        return self.words


def _sec_case(ctx: _Ctx, meta) -> str:
    out = ["<table>", _row("Ügyszám", meta.reference or "—"), _row("Megnevezés", meta.title or "—"), _row("Státusz", meta.status_label),
           _row("A vizsgálatot készítő", f"{meta.author_name} ({meta.role_label})" if meta.author_name else "—"), "</table>"]
    if meta.description:
        out.append(f'<p style="white-space: pre-wrap">{_e(meta.description)}</p>')
    db = ctx.db
    n = db.execute("""SELECT (SELECT COUNT(*) FROM message), (SELECT MIN(ts) FROM message), (SELECT MAX(ts) FROM message),
                             (SELECT COUNT(*) FROM person WHERE merged_into IS NULL), (SELECT COUNT(*) FROM conversation),
                             (SELECT COUNT(*) FROM attachment WHERE name <> 'eredeti.html'), (SELECT COUNT(*) FROM source)""").fetchone()
    out += ["<h3>Az ügy terjedelme</h3><table>", _row("Üzenetek", _num(n[0])), _row("Időszak", f"{_fmt_local(n[1])} – {_fmt_local(n[2])}"),
            _row("Személyek", _num(n[3])), _row("Beszélgetések", _num(n[4])), _row("Mellékletek", _num(n[5])), _row("Források", _num(n[6])), "</table>"]
    return "".join(out)


def _sec_sources(ctx: _Ctx) -> str:
    from .sources import last_checks
    checks = last_checks(ctx.case.audit)
    rows = ctx.db.execute("""SELECT s.id, s.kind, s.path, s.sha256, s.imported_at,
                                    (SELECT COUNT(*) FROM message m JOIN provenance p ON p.id = m.provenance_id WHERE p.source_id = s.id) AS n
                             FROM source s ORDER BY s.id""").fetchall()
    if not rows:
        return "<p>Az ügyben még nincs importált forrás.</p>"
    out = ["<table><tr><th>#</th><th>Típus</th><th>Útvonal</th><th class=\"num\">Üzenet</th><th>SHA-256</th><th>Importálva</th><th>Újraellenőrzés</th></tr>"]
    for s in rows:
        check = checks.get(s["id"])
        state = ("—" if not check else f"<span class=\"{'ok' if check.get('ok') else 'bad'}\">{'egyezik' if check.get('ok') else 'ELTÉR'}</span> "
                 f"({_e(_fmt_local(check.get('ts')))})")
        out.append(f"<tr><td>{s['id']}</td><td>{_e(s['kind'])}</td><td class=\"mono\">{_e(s['path'])}</td><td class=\"num\">{_num(s['n'])}</td>"
                   f"<td class=\"mono\">{_e(s['sha256'] or '— (mappa: fájlonként, az üzeneteknél)')}</td><td>{_e(_fmt_local(s['imported_at']))}</td><td>{state}</td></tr>")
    out.append("</table><p class=\"muted stats-note\">Az SHA-256 az importáláskor rögzített ujjlenyomat; az „Újraellenőrzés” a fájl legutóbbi "
               "összevetése ezzel (Források → Újraellenőrzés).</p>")
    return "".join(out)


def _sec_process(ctx: _Ctx) -> str:
    from .overview import ACTION_LABELS, progress
    entries = list(ctx.case.audit.entries())
    steps = progress(ctx.db, entries, ctx.case.audit.verify().ok, ctx.case.root)
    out = [_flow_svg(steps), "<table><tr><th>Lépés</th><th>Állapot</th><th>Részletek</th></tr>"]
    for s in steps:
        items = "<br>".join(f"{_e(i['label'])}: <b>{_e(i['value'])}</b>" + (f" <span class=\"muted\">– {_e(i['hint'])}</span>" if i.get("hint") else "")
                            for i in s["items"])
        out.append(f"<tr><td><b>{_e(s['title'])}</b></td><td class=\"state-{_e(s['state'])}\">{_e(STATE_LABEL.get(s['state'], s['state']))}</td><td>{items}</td></tr>")
    out.append("</table>")
    by: dict[str, list[int]] = {}
    for e in entries:
        by.setdefault(e.get("action", ""), []).append(int(e.get("ts") or 0))
    out.append("<h3>A munka az audit-napló szerint</h3><p class=\"muted stats-note\">Minden művelet, amelyet a program az ügyön végzett, "
               "a hash-láncolt audit-naplóban; műveletenként hányszor, először és utoljára.</p>"
               "<table><tr><th>Művelet</th><th class=\"num\">Alkalom</th><th>Először</th><th>Utoljára</th></tr>")
    for action, times in sorted(by.items(), key=lambda kv: min(kv[1])):
        out.append(f"<tr><td>{_e(ACTION_LABELS.get(action, action))}</td><td class=\"num\">{_num(len(times))}</td>"
                   f"<td>{_e(_fmt_local(min(times)))}</td><td>{_e(_fmt_local(max(times)))}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _sec_stats(ctx: _Ctx) -> str:
    db = ctx.db
    platforms = db.execute("""SELECT c.platform, COUNT(*) AS n, MIN(m.ts) AS first, MAX(m.ts) AS last FROM message m
                              JOIN conversation c ON c.id = m.conversation_id GROUP BY c.platform ORDER BY n DESC""").fetchall()
    total = sum(p["n"] for p in platforms) or 1
    top = max((p["n"] for p in platforms), default=1)
    out = ["<h3>Üzenetek havonta</h3>", _month_chart(_months(db)),
           "<h3>Csatornák</h3><table><tr><th>Csatorna</th><th class=\"num\">Üzenet</th><th class=\"num\">Arány</th><th></th><th>Időszak</th></tr>"]
    for p in platforms:
        width = max(0.5, 100 * p["n"] / top)
        out.append(f"<tr><td>{_e(PLATFORM.get(p['platform'], p['platform']))}</td><td class=\"num\">{_num(p['n'])}</td>"
                   f"<td class=\"num\">{100 * p['n'] / total:.1f}%</td><td class=\"bar-cell\"><div class=\"bar\" style=\"width:{width:.1f}%\"></div></td>"
                   f"<td>{_e(_fmt_local(p['first'])[:11])} – {_e(_fmt_local(p['last'])[:11])}</td></tr>")
    out.append("</table>")
    out.append(_stats_html(db, "1", [], False).replace("<h2>Statisztika</h2>", "", 1))
    return "".join(out)


def _sec_persons(ctx: _Ctx) -> str:
    rows = ctx.db.execute(
        f"""SELECT p.id, p.name, p.is_owner, COUNT(*) AS n, SUM(m.direction = 'in') AS n_in, SUM(m.direction = 'out') AS n_out,
                   MIN(m.ts) AS first, MAX(m.ts) AS last,
                   (SELECT COUNT(*) FROM contact c WHERE c.person_id = p.id) AS accounts
            FROM message m JOIN person p ON p.id = m.person_id WHERE p.merged_into IS NULL
            GROUP BY p.id ORDER BY n DESC, p.name LIMIT {TOP}""").fetchall()
    if not rows:
        return "<p>Nincs személyhez kötött üzenet.</p>"
    out = ["<p class=\"muted stats-note\">A személy beszélgetései: négyszemközti beszélgetésben vele váltott, csoportban az általa írt üzenetek.</p>"
           "<table><tr><th>Személy</th><th class=\"num\">Üzenet</th><th class=\"num\">Tőle</th><th class=\"num\">Neki</th><th class=\"num\">Fiók</th><th>Időszak</th></tr>"]
    for r in rows:
        out.append(f"<tr><td>{_e(r['name'])}{' <span class=\"muted\">(tulajdonos)</span>' if r['is_owner'] else ''}</td><td class=\"num\">{_num(r['n'])}</td>"
                   f"<td class=\"num\">{_num(r['n_in'] or 0)}</td><td class=\"num\">{_num(r['n_out'] or 0)}</td><td class=\"num\">{_num(r['accounts'])}</td>"
                   f"<td>{_e(_fmt_local(r['first'])[:11])} – {_e(_fmt_local(r['last'])[:11])}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _sec_groups(ctx: _Ctx) -> str:
    from .groups import groups
    found = groups(ctx.db)
    if not found:
        return "<p>Az ügyben nincs csoportos beszélgetés.</p>"
    out = [f"<p>{_num(len(found))} csoportos beszélgetés; ebből {_num(sum(1 for g in found if not g.owner_messages))}-ban a tulajdonos nem írt.</p>",
           "<table><tr><th>Csoport</th><th>Csatorna</th><th class=\"num\">Üzenet</th><th class=\"num\">Tag</th><th class=\"num\">A tulajdonostól</th><th>Időszak</th></tr>"]
    for g in found[:TOP]:
        out.append(f"<tr><td>{_e(g.title)}</td><td>{_e(PLATFORM.get(g.platform, g.platform))}</td><td class=\"num\">{_num(g.messages)}</td>"
                   f"<td class=\"num\">{_num(g.members)}</td><td class=\"num\">{_num(g.owner_messages) if g.owner_messages else '–'}</td>"
                   f"<td>{_e(_fmt_local(g.first_ts)[:11])} – {_e(_fmt_local(g.last_ts)[:11])}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _data_value(kind: str, value: str, shown: str) -> str:
    return f"{shown} (+{value})" if kind == "phone" and shown != f"+{value}" else shown


def _shared_person(p: dict) -> str:
    wrote = f", ebből {_num(p['from_them'])} tőle" if p["from_them"] else ""
    return f"{_e(p['person'])} <span class=\"muted\">· {_num(p['messages'])} üzenet{wrote} · {_e(_fmt_local(p['first_ts'])[:11])}</span>"


def _sec_shared(ctx: _Ctx) -> str:
    from .shared_ids import pairs, shared
    items = shared(ctx.db, ctx.entities)
    if not items:
        return "<p>Nincs olyan telefonszám, cím, számla, amely több személynél is előfordulna.</p>"
    out = [f"<p>{_num(len(items))} adat fordul elő egynél több személy beszélgetéseiben (webcímek nélkül).</p>",
           "<h3>Kik osztoznak a legtöbb adaton</h3><table><tr><th>Személyek</th><th class=\"num\">Közös adat</th></tr>"]
    for p in pairs(items, 10):
        out.append(f"<tr><td>{_e(p['a']['name'])} – {_e(p['b']['name'])}</td><td class=\"num\">{_num(p['items'])}</td></tr>")
    out.append("</table><h3>Az adatok</h3><table><tr><th>Adat</th><th>Kié</th><th>Kiknél (először → utoljára)</th></tr>")
    for s in items[:40]:
        people = "<br>".join(_shared_person(p) for p in s["persons"])
        out.append(f"<tr><td>{_e(DATA_KINDS.get(s['kind'], s['kind']))}: <span class=\"mono\">{_e(_data_value(s['kind'], s['value'], s['shown']))}</span></td>"
                   f"<td>{_e(s['known'] or '—')}</td><td>{people}</td></tr>")
    out.append("</table>" + (f"<p class=\"muted stats-note\">Az első 40 a {_num(len(items))}-ból; a többi a programban (Közös adatok).</p>" if len(items) > 40 else ""))
    return "".join(out)


CHANGE_LABEL = {"silence": "Elhallgatás", "surge": "Megugrás", "night": "Éjszakai aktivitás", "channel": "Csatornaváltás"}
CHANGES_SHOWN = 30


def _change_text(c) -> str:
    if c.kind == "silence":
        return (f"{_num(round(c.days))} nap csend, előtte 30 nap alatt {_num(c.before)} üzenet; "
                + (f"utána 30 nap alatt {_num(c.after)}." if c.to_ts else "azóta nincs üzenet (a bizonyíték végéig)."))
    if c.kind == "surge":
        return f"{_num(c.peak)} üzenet egy héten, a szokásos {c.usual:g}/hét {c.peak / max(c.usual, 1):.1f}-szerese."
    if c.kind == "night":
        return f"{_num(c.peak)} éjszakai (0–6 óra) üzenet egy héten, a szokásos {c.usual:g}/hét {c.peak / max(c.usual, 1):.1f}-szerese."
    others = ", ".join(PLATFORM.get(p, p) for p in c.others_before) or "—"
    return (f"{'Átköltözés' if c.moved else 'Új csatorna a régi mellett'}: {PLATFORM.get(c.platform, c.platform)} – az első 30 napban "
            f"{_num(c.peak)} üzenet ott; a többi csatornán ({others}) előtte 30 nap alatt {_num(c.before)}, utána {_num(c.after)}.")


def _sec_changes(ctx: _Ctx) -> str:
    from .changes import find_changes
    found = find_changes(ctx.db)
    if not found.changes:
        return f"<p>Az alapküszöbökkel nincs találat ({_num(found.people)} személy vizsgálva).</p>"
    counts = Counter(c.kind for c in found.changes)
    top = sorted(found.changes, key=lambda c: -c.score)[:CHANGES_SHOWN]
    out = [f"<p>{_num(found.people)} személy vizsgálva (akivel legalább 100 üzenet volt): "
           + ", ".join(f"{CHANGE_LABEL[k].lower()} {_num(counts[k])}" for k in CHANGE_LABEL if counts.get(k)) + ". "
           "A szabályok egyszerűek és kézzel ellenőrizhetők (Változások oldal); a program nem ítél, azt mutatja, hol érdemes megnézni.</p>",
           "<table><tr><th>Fajta</th><th>Személy</th><th>Mikor</th><th>Mi történt</th></tr>"]
    for c in sorted(top, key=lambda c: c.from_ts):
        when = (_fmt_local(c.from_ts)[:11] + (f" – {_fmt_local(c.to_ts - (0 if c.kind == 'silence' else 1))[:11]}" if c.to_ts and c.kind != "channel" else
                                              " óta" if c.kind == "silence" else ""))
        out.append(f"<tr><td>{_e(CHANGE_LABEL[c.kind])}</td><td>{_e(c.person)}</td><td>{_e(when)}</td><td>{_e(_change_text(c))}</td></tr>")
    out.append("</table>" + (f"<p class=\"muted stats-note\">A {_num(CHANGES_SHOWN)} legjelentősebb a {_num(len(found.changes))}-ból, időrendben.</p>"
                             if len(found.changes) > CHANGES_SHOWN else ""))
    return "".join(out)


def _item_person(ctx: _Ctx, pid: int) -> str:
    from .profile import profile
    p = profile(ctx.db, pid, ctx.entities, None, ctx.words_total())
    if p is None:
        return "<p class=\"muted\">A személy azóta össze lett vonva vagy nincs meg.</p>"
    t = p["traffic"]
    out = ["<table>", _row("Üzenetek", f"{_num(t['messages'])} (tőle: {_num(t['from_them'])}, neki: {_num(t['to_them'])}"
                                       + (f", hívás: {_num(t['calls'])}" if t["calls"] else "") + ")"),
           _row("Időszak", f"{_fmt_local(t['first_ts'])} – {_fmt_local(t['last_ts'])}"),
           _row("Csatornák", ", ".join(f"{PLATFORM.get(k, k)}: {_num(v)}" for k, v in t["platforms"].items()) or "—"),
           _row("Beszélgetések", f"{_num(t['one_to_one'])} négyszemközti, {_num(t['group_conversations'])} csoportos"),
           _row("Fiókok", "; ".join(f"{PLATFORM.get(a['platform'], a['platform'])}: {a['display_name'] or a['identifier']}"
                                    + (f" ({a['identifier']})" if a["display_name"] and a["identifier"] != a["display_name"] else "") for a in p["accounts"]) or "—"),
           _row("Csoportok", ", ".join(g["title"] for g in p["groups"][:12]) + (f" és még {len(p['groups']) - 12}" if len(p["groups"]) > 12 else "") or "—")]
    found = [f"{DATA_KINDS.get(k, k)}: " + ", ".join(_data_value(k, f["value"], f["shown"]) for f in v["top"][:5]) for k, v in p["extracted"].items()]
    if found:
        out.append(_row("Kinyert adatok", "; ".join(found)))
    if p["shared_with"]:
        out.append(_row("Ugyanezek az adatok", ", ".join(f"{o['name']} ({o['items']})" for o in p["shared_with"])))
    if p["terms"]:
        out.append(_row("Jellemző kifejezései", ", ".join(f"{t['word']} ({t['count']})" for t in p["terms"][:20])
                        + " – amit az ügy többi részénél feltűnően gyakrabban ír"))
    w = p["work"]
    out.append(_row("A vizsgálat", f"{_num(w['marked'])} megjelölt üzenet, {_num(w['notes'])} jegyzet, {_num(w['chronology'])} kronológia-esemény"))
    out.append("</table>")
    return "".join(out)


def _item_group(ctx: _Ctx, gid: int) -> str:
    from .groups import detail
    d = detail(ctx.db, gid)
    if d is None:
        return "<p class=\"muted\">A csoport nincs meg.</p>"
    g = d.group
    out = [f"<p>{_e(PLATFORM.get(g.platform, g.platform))} · {_num(g.messages)} üzenet · {_num(g.members)} tag · "
           f"{_e(_fmt_local(g.first_ts)[:11])} – {_e(_fmt_local(g.last_ts)[:11])}</p>",
           "<table><tr><th>Tag</th><th class=\"num\">Üzenet</th><th>Mikor írt</th></tr>"]
    for m in d.members:
        out.append(f"<tr><td>{_e(m.person)}{' <span class=\"muted\">(tulajdonos)</span>' if m.is_owner else ''}</td><td class=\"num\">{_num(m.messages)}</td>"
                   f"<td>{_e(f'{_fmt_local(m.first_ts)[:11]} – {_fmt_local(m.last_ts)[:11]}' if m.messages else 'nem írt (csak tag)')}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _item_data(ctx: _Ctx, ref: str) -> str:
    from .shared_ids import _owners, _persons
    kind, _, value = ref.partition(":")
    e = next((x for x in ctx.entities if x.kind == kind and x.value == value), None)
    if e is None:
        return "<p class=\"muted\">Ez az adat már nem fordul elő az ügy szövegeiben.</p>"
    persons = _persons(e, _owners(ctx.db))
    out = ["<table>", _row("Fajta", DATA_KINDS.get(kind, kind)), _row("Érték", _data_value(kind, value, e.shown)),
           _row("Kié", e.known or "— (az ügy nem tudja)"), _row("Előfordulás", f"{_num(e.messages)} üzenetben, {_fmt_local(e.first_ts)} – {_fmt_local(e.last_ts)}")]
    if persons:
        out.append(_row("Kiknél", "; ".join(f"{p['person']}: {_num(p['messages'])} üzenet" + (f", ebből {_num(p['from_them'])} tőle" if p["from_them"] else "")
                                            for p in persons)))
    if any(s != "message" for s in e.sources):
        out.append(_row("Forrás", "gépi szöveg is (kép / hangüzenet) – egy-egy jegy tévedhet, a fájl a mérvadó"))
    out.append("</table><table><tr><th>Időpont</th><th>Küldő</th><th>Beszélgetés</th><th>Szövegrészlet</th></tr>")
    for o in e.occurrences[:30]:
        out.append(f"<tr><td>{_e(_fmt_local(o.ts))}</td><td>{_e(o.sender or '—')}</td><td>{_e(PLATFORM.get(o.platform, o.platform))}: {_e(o.conversation)}</td>"
                   f"<td>{_e(o.snippet)}</td></tr>")
    out.append("</table>" + (f"<p class=\"muted stats-note\">Az első 30 a {_num(len(e.occurrences))} előfordulásból.</p>" if len(e.occurrences) > 30 else ""))
    return "".join(out)


def _item_figure(ctx: _Ctx, ref: str) -> str:
    """A chart drawn again from the case with the settings it was picked with (core/figures.py)."""
    from .figures import FigureError, render
    try:
        title, settings, svg, facts = render(ctx.db, json.loads(ref))
    except (ValueError, FigureError) as error:
        return f"<p class=\"muted\">Az ábra nem rajzolható meg: {_e(error)}</p>"
    return (f"<figure class=\"fig\">{svg or '<p class=\"muted\">Nincs mit ábrázolni.</p>'}<figcaption><b>{_e(settings)}</b>"
            f"{' – ' + _e(facts) if facts else ''}<br><span class=\"muted\">Az ábrát a program a jelentés készítésekor rajzolta az ügy adataiból, "
            f"ugyanazokkal a beállításokkal, amelyekkel a képernyőn kijelölték.</span></figcaption></figure>")


def _item_compare(ctx: _Ctx, ref: str) -> str:
    from .compare import CompareError, compare
    a, b = (int(x) for x in ref.split("-"))
    try:
        c = compare(ctx.db, a, b, ctx.entities, ctx.words_total())
    except CompareError as error:
        return f"<p class=\"muted\">{_e(error)}</p>"
    pa, pb, o, i = c["a"], c["b"], c["overlap"], c["interplay"]
    out = ["<table><tr><th></th><th>" + _e(pa["name"]) + "</th><th>" + _e(pb["name"]) + "</th></tr>"]
    for label, ka in (("Üzenet", "messages"), ("Tőle", "from_them"), ("Aktív nap", "active_days"), ("Megjelölt", "marked")):
        out.append(f"<tr><td>{label}</td><td class=\"num\">{_num(pa[ka])}</td><td class=\"num\">{_num(pb[ka])}</td></tr>")
    out.append(f"<tr><td>Időszak</td><td>{_e(_fmt_local(pa['first_ts'])[:11])} – {_e(_fmt_local(pa['last_ts'])[:11])}</td>"
               f"<td>{_e(_fmt_local(pb['first_ts'])[:11])} – {_e(_fmt_local(pb['last_ts'])[:11])}</td></tr></table>")
    out.append("<table>" + _row("Mindketten aktívak", f"{_num(o['both_days'])} napon" + (f" ({o['first_both_day']} – {o['last_both_day']})" if o["both_days"] else ""))
               + _row("Közös csoportok", ", ".join(f"{g['title']} ({g['a_messages']} / {g['b_messages']})" for g in c["groups"][:10]) or "nincs")
               + (_row("Egymásra írtak a közös csoportokban", f"{pa['name']} {_num(i['a_after_b'])}× írt {pb['name']} után, {pb['name']} {_num(i['b_after_a'])}× "
                       f"{pa['name']} után ({i['window_minutes']} percen belül)") if c["groups"] else "")
               + _row("Közös adatok", ", ".join(_data_value(s["kind"], s["value"], s["shown"]) for s in c["shared"][:15]) or "nincs")
               + _row(f"{pa['name']} beszélgetéseiben {pb['name']}", f"{_num(c['mentions']['a_names_b']['total'])} említés (név vagy azonosító)")
               + _row(f"{pb['name']} beszélgetéseiben {pa['name']}", f"{_num(c['mentions']['b_names_a']['total'])} említés (név vagy azonosító)")
               + _row("Közös kronológia-események", ", ".join(e["title"] for e in c["events"]) or "nincs")
               + _row("Közös szóhasználat", ", ".join(f"{w['word']} ({w['a']} / {w['b']})" for w in c["words"][:20])
                      or "nincs olyan szó, amely mindkettejükre jellemző") + "</table>")
    for key, who, whom in (("a_names_b", pa, pb), ("b_names_a", pb, pa)):
        m = c["mentions"][key]
        if m["items"]:
            out.append(f"<table><tr><th colspan=\"3\">{_e(whom['name'])} említése {_e(who['name'])} beszélgetéseiben</th></tr>"
                       + "".join(f"<tr><td>{_e(_fmt_local(x['ts']))}</td><td>{_e(x['sender'] or '—')}</td><td>{_e(x['snippet'])}</td></tr>" for x in m["items"][:10])
                       + "</table>")
    return "".join(out)


def _with_context(db: sqlite3.Connection, message_id: int, context: int) -> list[int]:
    """The message and up to `context` messages before and after it in its conversation (time order)."""
    row = db.execute("SELECT conversation_id, ts FROM message WHERE id = ?", (message_id,)).fetchone()
    if row is None or not context:
        return [message_id]
    before = [r[0] for r in db.execute(
        "SELECT id FROM message WHERE conversation_id = ? AND (ts < ? OR (ts = ? AND id < ?)) ORDER BY ts DESC, id DESC LIMIT ?",
        (row[0], row[1], row[1], message_id, context))]
    after = [r[0] for r in db.execute(
        "SELECT id FROM message WHERE conversation_id = ? AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT ?",
        (row[0], row[1], row[1], message_id, context))]
    return before[::-1] + [message_id] + after


def _write_items(out, ctx: _Ctx, items: list[sqlite3.Row]) -> None:
    from .chronology import list_events
    from .chronology_report import _event_html
    if not items:
        out.write("<p class=\"muted\">Nincs kijelölt anyag: a program bármely részén a „+ Jelentésbe” gombbal adható hozzá.</p>")
        return
    n = 0
    for it in items:
        if it["kind"] == "heading":
            out.write(f"<h3 class=\"item-heading\">{_e(it['comment'])}</h3>\n")
            continue
        n += 1
        label, detail, _ = item_label(ctx.db, it["kind"], it["ref"])
        named = it["kind"] in ("person", "group", "data", "event", "compare", "figure")
        out.write(f"<div class=\"item\" id=\"i{it['id']}\"><h4>{n}. {_e(KINDS[it['kind']])}{': ' + _e(label) if named else ''}</h4>")
        if it["comment"]:
            out.write(f"<div class=\"comment\"><span class=\"tag\">Vizsgálói megjegyzés – nem a bizonyíték része</span>{_e(it['comment'])}</div>")
        kind, ref = it["kind"], it["ref"]
        if kind == "message":
            ids = _with_context(ctx.db, int(ref), ctx.context)
            if len(ids) > 1:
                out.write(f"<p class=\"muted stats-note\">A kijelölt üzenet kiemelve; előtte és utána legfeljebb {ctx.context} üzenet "
                          "ugyanabból a beszélgetésből, halványabban (a környezet, nem a kijelölt anyag).</p>")
            ctx.totals["focus"] = {int(ref)}
            ctx.totals["present"] |= set(ids)
            _write_messages(out, ctx.case, ctx.db, f"m.id IN ({','.join('?' * len(ids))})", ids, ctx.embed_media, ctx.totals, include_notes=True)
            ctx.totals.pop("focus", None)
            ctx.messages.add(int(ref))
        elif kind == "person":
            out.write(_thead(_item_person(ctx, int(ref))))
        elif kind == "group":
            out.write(_thead(_item_group(ctx, int(ref))))
        elif kind == "data":
            out.write(_thead(_item_data(ctx, ref)))
        elif kind == "compare":
            out.write(_thead(_item_compare(ctx, ref)))
        elif kind == "figure":
            out.write(_item_figure(ctx, ref))
        elif kind == "event":
            found = list_events(ctx.db, event_ids=[int(ref)])
            out.write(_event_html(ctx.db, found[0]) if found else "<p class=\"muted\">Az eseményt azóta törölték.</p>")
        elif kind == "note":
            r = ctx.db.execute("""SELECT body, created_at, updated_at, deleted_at, (SELECT COUNT(*) FROM note_revision v WHERE v.note_id = note.id) AS revisions
                                  FROM note WHERE id = ?""", (int(ref),)).fetchone()
            out.write(_note_html(r["body"], r["created_at"], r["updated_at"], r["revisions"], ctx.db, ctx.totals["present"])
                      if r is not None and r["deleted_at"] is None else "<p class=\"muted\">A jegyzetet azóta törölték.</p>")
        out.write("</div>\n")


def _write_marked(out, ctx: _Ctx) -> None:
    n = ctx.db.execute("SELECT COUNT(*) FROM message_mark").fetchone()[0]
    if not n:
        out.write("<p class=\"muted\">Nincs megjelölt üzenet.</p>")
        return
    out.write(f"<p>{_num(n)} megjelölt üzenet, időrendben, a hozzájuk írt jegyzetekkel.</p>")
    _write_messages(out, ctx.case, ctx.db, "m.id IN (SELECT message_id FROM message_mark)", [], ctx.embed_media, ctx.totals, include_notes=True)
    ctx.messages |= {r[0] for r in ctx.db.execute("SELECT message_id FROM message_mark")}


def _sec_chronology(ctx: _Ctx) -> str:
    from .chronology import list_events
    from .chronology_report import _event_html
    events = list_events(ctx.db)
    if not events:
        return "<p class=\"muted\">A kronológia üres.</p>"
    return (f"<p>{_num(len(events))} esemény időrendben. Az események a vizsgáló megállapításai; az idézett üzenetek a bizonyítékok.</p>"
            + "".join(_event_html(ctx.db, e) for e in events))


def _sec_notes(ctx: _Ctx) -> str:
    from .notes import list_notes
    notes = [n for n in list_notes(ctx.db) if n.message_id is None]
    if not notes:
        return "<p class=\"muted\">Nincs általános vagy személyről írt jegyzet (az üzenetekhez írtak az üzeneteknél szerepelnek).</p>"
    out = []
    for n in sorted(notes, key=lambda n: (n.person_id is not None, n.person, n.created_at)):
        out.append(f"<p class=\"muted stats-note\">{_e(n.person) if n.person_id is not None else 'Általános jegyzet'}</p>")
        out.append(_note_html(n.body, n.created_at, n.updated_at, n.revisions, ctx.db, ctx.totals["present"]))
    return "".join(out)


def _sec_integrity(ctx: _Ctx, layout_from: str) -> str:
    state = ctx.case.audit.verify()
    chain = (f"<span class=\"ok\">ép</span> ({state.entries} bejegyzés)" if state.ok else f"<span class=\"bad\">SÉRÜLT</span>: {_e(state.error)}")
    schema = ctx.db.execute("PRAGMA user_version").fetchone()[0]
    return ("<table>" + _row("Ügy mappája", f"<span class=\"mono\">{_e(ctx.case.root.resolve())}</span>", raw=True) + _row("Adatbázis-séma", f"v{schema}")
            + _row("Audit-napló hash-lánca", chain, raw=True)
            + _row("Fejléc és lábléc", "az ügy saját beállítása" if layout_from == "case" else "a program beállítása") + "</table>"
            "<p>A fájl SHA-256 hash-e nem lehet benne a fájlban, ezért az ügy audit-naplójába kerül (<code>report.create</code> bejegyzés, "
            "ugyanezzel az időponttal). Egy átadott példány akkor egyezik a most készülttel, ha a hash-e megegyezik az ott rögzítettel. "
            "A vizsgáló szövegei és megjegyzései keretben, jelölve szerepelnek: nem a bizonyíték részei.</p>")


def generate(case: Case, db: sqlite3.Connection, draft_id: int, layout_folder: Path, *, embed_media: bool = False,
             entities: list | None = None, actor: str = "user", preview_dir: Path | None = None) -> ReportResult:
    """Writes the draft as one report file and logs it (report.create, kind composite).

    preview_dir: a look before making it – written there instead of <case>/reports/, and not logged: a preview is not a
    report and must never pass for one (the caller shows it and deletes it)."""
    draft = get_draft(db, draft_id)
    sections = [s for s in draft["sections"] if s["on"]]
    sections = [s for s in sections if not ((s["key"] in TEXT_ONLY or s["key"].startswith("custom-")) and not s["text"].strip())]
    if not any(s["key"] not in ("cover", "toc") for s in sections):
        raise ReportError("A jelentésben nincs bekapcsolt fejezet.")
    needs_scan = any(s["key"] == "shared" for s in sections) or any(i["kind"] in ("data", "person", "compare") for i in draft["items"])
    if entities is None and needs_scan:
        from .entities import scan
        entities = scan(db)
    entities = entities or []
    title_default = case.root.name[:-len(".threadline")] if case.root.name.lower().endswith(".threadline") else case.root.name
    meta = read_meta(db, title_default)
    layout, layout_from = report_layout.effective(db, layout_folder)
    created_at = int(time.time() * 1000)
    filled = report_layout.values(layout, meta, draft["title"], created_at)
    items = db.execute("SELECT * FROM report_item WHERE draft_id = ? ORDER BY position, id", (draft_id,)).fetchall()
    item_messages = {int(i["ref"]) for i in items if i["kind"] == "message"}
    marked = {r[0] for r in db.execute("SELECT message_id FROM message_mark")}
    present = item_messages | (marked if any(s["key"] == "marked" for s in sections) else set())
    totals = {"attachments": 0, "embedded": 0, "embedded_bytes": 0, "notes": 0, "marked": marked, "present": present, "note_ids": set()}
    ctx = _Ctx(case, db, entities, embed_media, totals, set())
    ctx.context = next((s.get("context", 0) for s in draft["sections"] if s["key"] == "items"), 0)

    reports_dir = preview_dir if preview_dir is not None else case.root / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(created_at / 1000, BUDAPEST).strftime("%Y%m%d-%H%M%S")
    target = reports_dir / f"{stamp}-{_slug('jelentes-' + draft['title'])}.html"
    n = 1
    while target.exists():
        n += 1
        target = reports_dir / f"{stamp}-{_slug('jelentes-' + draft['title'])}-{n}.html"
    partial = target.with_suffix(".html.partial")
    from .chronology_report import EXTRA_CSS
    head_parts = [report_layout.screen_text(layout["header"][p], filled) for p in report_layout.PARTS]
    foot_parts = [report_layout.screen_text(layout["footer"][p], filled) for p in report_layout.PARTS]
    numbered = [s for s in sections if s["key"] not in ("cover", "toc")]
    number = {s["key"]: i for i, s in enumerate(numbered, 1)}
    try:
        with open(partial, "wb") as handle:
            out = _HashingWriter(handle)
            out.write("<!DOCTYPE html>\n<html lang=\"hu\"><head><meta charset=\"utf-8\">"
                      "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; media-src data:; "
                      "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
                      "<meta name=\"referrer\" content=\"no-referrer\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                      f"<meta name=\"generator\" content=\"Threadline\"><title>{_e(draft['title'])}</title>"
                      f"<style>{report_layout.page_css(layout, filled)}{CSS}{EXTRA_CSS}{BUILDER_CSS}</style></head><body>\n")
            if any(head_parts):
                out.write("<div class=\"page-head\">" + "".join(f"<span>{_e(t)}</span>" for t in head_parts) + "</div>\n")
            first = True
            for s in sections:
                key = s["key"]
                if key == "cover":
                    out.write("<div class=\"cover\">" + (f"<div class=\"org\">{_e(layout['organization'])}</div>" if layout["organization"] else "")
                              + f"<h1>{_e(draft['title'])}</h1><div class=\"sub\">{_e(meta.title or title_default)}</div><table>"
                              + _row("Ügyszám", meta.reference or "—")
                              + _row("Készítette", f"{meta.author_name} ({meta.role_label})" if meta.author_name else "—")
                              + _row("Készült", f"{_fmt_local(created_at)} (Europe/Budapest) · {_fmt_utc(created_at)}")
                              + "</table>" + _intro(s) + "</div>\n")
                    continue
                if key == "toc":
                    out.write("<nav class=\"toc\"><h2>Tartalom</h2><ol>" + "".join(
                        f"<li><a href=\"#s-{_e(x['key'])}\">{_e(x['title'])}</a></li>" for x in numbered) + "</ol>" + _intro(s) + "</nav>\n")
                    continue
                out.write(f"<section class=\"chapter{' first' if first and not any(x['key'] in ('cover', 'toc') for x in sections) else ''}\" id=\"s-{_e(key)}\">"
                          f"<h2>{number[key]}. {_e(s['title'])}</h2>")
                first = False
                if key in TEXT_ONLY or key.startswith("custom-"):
                    out.write(f"<div style=\"white-space: pre-wrap; overflow-wrap: anywhere\">{_e(s['text'])}</div></section>\n")
                    continue
                out.write(_intro(s))
                if key == "case":
                    out.write(_thead(_sec_case(ctx, meta)))
                elif key == "sources":
                    out.write(_thead(_sec_sources(ctx)))
                elif key == "process":
                    out.write(_thead(_sec_process(ctx)))
                elif key == "stats":
                    out.write(_thead(_sec_stats(ctx)))
                elif key == "persons":
                    out.write(_thead(_sec_persons(ctx)))
                elif key == "groups":
                    out.write(_thead(_sec_groups(ctx)))
                elif key == "shared":
                    out.write(_thead(_sec_shared(ctx)))
                elif key == "changes":
                    out.write(_thead(_sec_changes(ctx)))
                elif key == "items":
                    _write_items(out, ctx, items)
                elif key == "marked":
                    _write_marked(out, ctx)
                elif key == "chronology":
                    out.write(_thead(_sec_chronology(ctx)))
                elif key == "notes":
                    out.write(_thead(_sec_notes(ctx)))
                elif key == "integrity":
                    out.write(_thead(_sec_integrity(ctx, layout_from)))
                out.write("</section>\n")
            if any(foot_parts):
                out.write("<div class=\"page-foot\">" + "".join(f"<span>{_e(t)}</span>" for t in foot_parts) + "</div>\n")
            out.write("</body></html>\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    result = ReportResult(path=target, sha256=out.hasher.hexdigest(), size=out.size, messages=len(ctx.messages),
                          attachments=totals["attachments"], attachments_embedded=totals["embedded"], created_at=created_at,
                          person_id=None, person_name=draft["title"])
    if preview_dir is not None:
        return result
    sources = [r[0] for r in db.execute("SELECT id FROM source ORDER BY id")]
    case.audit.append("report.create", {
        "file": f"reports/{target.name}", "sha256": result.sha256, "size": result.size, "kind": "composite", "draft_id": draft_id,
        "person_id": None, "person_ids": [], "person": draft["title"], "from_ts": None, "to_ts": None, "messages": result.messages,
        "attachments": result.attachments, "attachments_embedded": result.attachments_embedded, "embed_media": embed_media,
        "filters": {"composite": True}, "sections": [s["key"] for s in sections],
        "items": [{"kind": i["kind"], "ref": i["ref"]} for i in items],
        "layout": {"from": layout_from, **layout}, "sources": sources, "audit_chain_ok": case.audit.verify().ok,
        "author": {"name": meta.author_name, "role": meta.author_role}, "case": {"reference": meta.reference}}, actor=actor)
    return result
