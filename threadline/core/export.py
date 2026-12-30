"""Tables for spreadsheets: the timeline, search results, marked messages, keyword hits, calls, extracted data and image
metadata as CSV or Excel (.xlsx), so they can be sorted, filtered and counted outside the program.

Every message row carries where it came from (source, file in the source, record id, original time stamp, the file's
SHA-256): a row lifted out of the spreadsheet can still be traced back to the evidence. The file is written into the
case folder (exports/) and its SHA-256 goes into the audit log (export.create) with what was exported and with which
filters – the same as a report – so a spreadsheet handed out can later be checked against the log.

Written with the standard library only. Excel: real date cells (Europe/Budapest), a frozen, filterable header, and a
second sheet "Forrás" describing the export. Text Excel cannot hold is changed, and this is said on that sheet: control
characters (not allowed in XML) become "�", a cell is cut at 32 767 characters (Excel's limit). CSV: UTF-8 with BOM, ";"
separated (Hungarian Excel), and a cell starting with = + - @ gets a leading ' so that Excel does not run it as a formula.
"""

from __future__ import annotations

import csv
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from .case import Case
from .notes import _final_person
from .report import _slug, file_sha256

ZONE = ZoneInfo("Europe/Budapest")
FORMATS = ("csv", "xlsx")
EXPORT_NAME = re.compile(r"^\d{8}-\d{6}-[a-z0-9-]+\.(csv|xlsx)$")
MAX_ROWS = 1_000_000                      # Excel holds 1 048 576 rows
CELL_LIMIT = 32_767
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
DIRECTION = {"in": "kapott", "out": "küldött", "system": "rendszer"}


class ExportError(ValueError):
    pass


@dataclass
class Column:
    name: str
    kind: str = "text"                    # text | int | float | time (ms, shown in Europe/Budapest)
    width: int = 18


@dataclass
class Table:
    title: str                            # what it is, for the file name and the "Forrás" sheet
    columns: list[Column]
    rows: list[list] = field(default_factory=list)


# --- tables -----------------------------------------------------------------------------------------------------------

def _utc(ts: int | None) -> str:
    return datetime.fromtimestamp(ts / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z" if ts is not None else ""


MESSAGE_COLUMNS = [
    Column("Üzenet-azonosító", "int", 10), Column("Időpont (Budapest)", "time", 20), Column("Időpont (UTC)", "text", 24),
    Column("Platform", "text", 11), Column("Beszélgetés", "text", 24), Column("Irány", "text", 9), Column("Küldő", "text", 22),
    Column("Személy", "text", 22), Column("Fajta", "text", 9), Column("Tárgy", "text", 24), Column("Szöveg", "text", 60),
    Column("Mellékletek", "text", 28), Column("Mellékletek SHA-256", "text", 30), Column("Reakciók", "text", 14),
    Column("Megjelölt", "text", 9), Column("Forrás", "text", 30), Column("Forrás SHA-256", "text", 30),
    Column("Fájl a forrásban", "text", 30), Column("Rekord-azonosító", "text", 14), Column("Eredeti időbélyeg", "text", 22),
    Column("Fájl SHA-256", "text", 30),
]


def message_table(db: sqlite3.Connection, title: str, where: str, args: list, *, extra_join: str = "", order: str = "m.ts, m.id",
                  extra: dict[int, list] | None = None, extra_columns: list[Column] | None = None) -> Table:
    """The messages matching `where` (SQL over m = message, c = conversation), one row each, with provenance."""
    rows = db.execute(
        f"""SELECT m.id, m.ts, m.direction, m.kind, m.body, m.sender, m.conversation, c.platform, e.subject,
                   COALESCE(m.person_id, (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id
                                          ORDER BY mp.rowid LIMIT 1)) AS person_id,
                   s.kind AS source_kind, s.path AS source_path, s.sha256 AS source_sha256,
                   p.file_path, p.record_id, p.raw_ts, p.raw_tz, p.sha256 AS file_sha256,
                   EXISTS (SELECT 1 FROM message_mark k WHERE k.message_id = m.id) AS marked
            FROM message m JOIN conversation c ON c.id = m.conversation_id
            LEFT JOIN email_meta e ON e.message_id = m.id
            LEFT JOIN provenance p ON p.id = m.provenance_id LEFT JOIN source s ON s.id = p.source_id
            {extra_join} {where} ORDER BY {order} LIMIT ?""", [*args, MAX_ROWS + 1]).fetchall()
    if len(rows) > MAX_ROWS:
        raise ExportError(f"Több mint {MAX_ROWS:,} sor; szűkítsd a szűrőkkel.".replace(",", " "))
    ids = [r["id"] for r in rows]
    attachments: dict[int, list[tuple[str, str]]] = {}
    reactions: dict[int, list[str]] = {}
    for start in range(0, len(ids), 900):
        chunk = ids[start:start + 900]
        marks = ",".join("?" * len(chunk))
        for a in db.execute(f"SELECT message_id, name, blob_sha256 FROM attachment WHERE message_id IN ({marks}) ORDER BY id", chunk):
            attachments.setdefault(a[0], []).append((a[1] or "", a[2] or "hiányzik"))
        for x in db.execute(f"SELECT message_id, emoji, actor FROM reaction WHERE message_id IN ({marks}) ORDER BY id", chunk):
            reactions.setdefault(x[0], []).append(f"{x[1]} {x[2]}".strip())
    people: dict = {}
    table = Table(title, MESSAGE_COLUMNS + (extra_columns or []))
    for r in rows:
        if r["person_id"] not in people:
            people[r["person_id"]] = _final_person(db, r["person_id"])
        atts = attachments.get(r["id"], [])
        raw_ts = f"{r['raw_ts']} {r['raw_tz']}".strip() if r["raw_ts"] else ""
        table.rows.append([
            r["id"], r["ts"], _utc(r["ts"]), r["platform"], r["conversation"] or "", DIRECTION.get(r["direction"], r["direction"]),
            r["sender"] or "", people[r["person_id"]][1], r["kind"], r["subject"] or "", r["body"] or "",
            " | ".join(name for name, _ in atts), " | ".join(sha for _, sha in atts), " | ".join(reactions.get(r["id"], [])),
            "igen" if r["marked"] else "", f"{r['source_kind'] or ''}: {r['source_path'] or ''}".strip(": "), r["source_sha256"] or "",
            r["file_path"] or "", r["record_id"] or "", raw_ts, r["file_sha256"] or "",
            *(extra or {}).get(r["id"], [""] * len(extra_columns or [])),
        ])
    return table


CALL_STATUS = {"answered": "fogadott", "missed": "nem fogadott", "unknown": "nem tudni"}


def call_table(calls: list, title: str) -> Table:
    table = Table(title, [
        Column("Üzenet-azonosító", "int", 10), Column("Időpont (Budapest)", "time", 20), Column("Időpont (UTC)", "text", 24),
        Column("Platform", "text", 11), Column("Beszélgetés", "text", 24), Column("Csoportos", "text", 9), Column("Személy", "text", 22),
        Column("Hívó (az export szerint)", "text", 22), Column("Irány", "text", 12), Column("Állapot", "text", 12),
        Column("Hossz (mp)", "int", 10)])
    for c in calls:
        direction = "kimenő" if c.outgoing else "bejövő" if c.outgoing is False else "nem tudni"
        table.rows.append([c.message_id, c.ts, _utc(c.ts), c.platform, c.conversation, "igen" if c.is_group else "", c.person,
                           c.caller, direction, CALL_STATUS.get(c.status, c.status), c.duration_s])
    return table


def entity_table(entities: list, labels: dict[str, str], title: str) -> Table:
    """One row per message an item occurs in: sortable by value, person or time."""
    table = Table(title, [
        Column("Fajta", "text", 14), Column("Érték (egységes)", "text", 30), Column("Ahogy írták", "text", 26), Column("Pénznem", "text", 14),
        Column("Kié (az ügy szerint)", "text", 22), Column("Üzenet-azonosító", "int", 10), Column("Időpont (Budapest)", "time", 20),
        Column("Időpont (UTC)", "text", 24), Column("Platform", "text", 11), Column("Beszélgetés", "text", 24), Column("Irány", "text", 9),
        Column("Küldő", "text", 22), Column("Személy", "text", 22), Column("Hol található", "text", 18), Column("Melléklet", "text", 22),
        Column("Részlet", "text", 60)])
    for e in entities:
        for o in e.occurrences:
            table.rows.append([labels.get(e.kind, e.kind), e.value, o.raw, e.detail, e.known, o.message_id, o.ts, _utc(o.ts), o.platform,
                               o.conversation, DIRECTION.get(o.direction, o.direction), o.sender, o.person,
                               _found_in(o.source, o.review), o.attachment, o.snippet])
    return table


def image_table(images: list, title: str) -> Table:
    table = Table(title, [
        Column("Üzenet-azonosító", "int", 10), Column("Elküldve (Budapest)", "time", 20), Column("Elküldve (UTC)", "text", 24),
        Column("Platform", "text", 11), Column("Beszélgetés", "text", 24), Column("Küldő", "text", 22), Column("Személy", "text", 22),
        Column("Fájlnév", "text", 24), Column("Fájl SHA-256", "text", 30), Column("Készült (ahogy a kép írja)", "text", 20),
        Column("Időeltolás", "text", 10), Column("Készült (Budapest)", "time", 20), Column("Időzóna ismert", "text", 9),
        Column("Küldés − készítés (perc)", "int", 12), Column("Gyártó", "text", 14), Column("Típus", "text", 18), Column("Sorozatszám", "text", 16),
        Column("Szoftver", "text", 18), Column("Objektív", "text", 18), Column("Szerző", "text", 16), Column("Képazonosító", "text", 20),
        Column("Szélesség", "float", 9), Column("Magasság (GPS, m)", "float", 9), Column("GPS-idő (UTC)", "text", 24),
        Column("Jelzések", "text", 20)])
    label = {"gps": "helyadat", "later": "később készült", "old": "régebbi kép", "edited": "szerkesztett"}
    for i in images:
        e = i.exif
        table.rows.append([
            i.message_id, i.ts, _utc(i.ts), i.platform, i.conversation, i.sender, i.person, i.name, i.sha256, e.taken, e.taken_offset,
            e.taken_ts, ("igen" if e.taken_zone_known else "nem") if e.taken else "", round(i.delta_ms / 60000) if i.delta_ms is not None else None,
            e.make, e.model, e.serial, e.software, e.lens, e.artist, e.unique_id, e.gps_lat, e.gps_alt, _utc(e.gps_ts) if e.gps_ts else "",
            ", ".join(label.get(f, f) for f in i.flags)])
    # latitude and longitude side by side, where a map program expects them
    at = next(n for n, c in enumerate(table.columns) if c.name == "Szélesség")
    table.columns[at] = Column("GPS szélesség", "float", 11)
    table.columns.insert(at + 1, Column("GPS hosszúság", "float", 11))
    for row, i in zip(table.rows, images):
        row.insert(at + 1, i.exif.gps_lon)
    return table


def chronology_table(events: list, title: str) -> Table:
    """One row per event, its messages as ids (and the first one's provenance is in the message export)."""
    from .chronology import PRECISIONS
    table = Table(title, [
        Column("Esemény", "int", 8), Column("Kezdete (Budapest)", "time", 20), Column("Vége (Budapest)", "time", 20),
        Column("Pontosság", "text", 12), Column("Megnevezés", "text", 40), Column("Kategória", "text", 16), Column("Érintettek", "text", 30),
        Column("Leírás (vizsgálói)", "text", 60), Column("Üzenetek száma", "int", 9), Column("Üzenet-azonosítók", "text", 24),
        Column("Üzenetek (idő, küldő, részlet)", "text", 80), Column("Változatok", "int", 9)])
    for e in events:
        table.rows.append([
            e.id, e.ts, e.end_ts, PRECISIONS.get(e.precision, e.precision), e.title, e.category, ", ".join(p.name for p in e.persons), e.body,
            len(e.messages), ", ".join(str(m.message_id) for m in e.messages),
            " | ".join(f"{_local(m.ts):%Y.%m.%d. %H:%M} {m.sender}: {m.snippet}" if m.ts else f"#{m.message_id} (hiányzik)" for m in e.messages),
            e.revisions])
    return table


# --- writers ----------------------------------------------------------------------------------------------------------

def _local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts / 1000, ZONE)


def _csv_cell(value: object, kind: str) -> object:
    if value is None:
        return ""
    if kind == "time":
        return _local(int(value)).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value                                  # never a formula when opened in Excel
    return value


def write_csv(path: Path, table: Table) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\r\n")
        writer.writerow([c.name for c in table.columns])
        for row in table.rows:
            writer.writerow([_csv_cell(v, c.kind) for v, c in zip(row, table.columns)])


def _col(n: int) -> str:
    name = ""
    n += 1
    while n:
        n, rest = divmod(n - 1, 26)
        name = chr(65 + rest) + name
    return name


def _text(value: str) -> tuple[str, bool]:
    clean = _BAD_XML.sub("�", value)
    changed = clean != value
    if len(clean) > CELL_LIMIT:
        clean, changed = clean[:CELL_LIMIT - 1] + "…", True
    return escape(clean), changed


def _serial(ts: int) -> float:
    local = _local(ts).replace(tzinfo=None)
    return (local - datetime(1899, 12, 30)).total_seconds() / 86400


def _sheet(out, columns: list[Column], rows, header_style: int = 1) -> int:
    """Writes one worksheet; returns how many cells had to be changed (see the module doc)."""
    changed = 0
    out.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
              '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
              '</sheetView></sheetViews><cols>')
    out.write("".join(f'<col min="{i + 1}" max="{i + 1}" width="{c.width}" customWidth="1"/>' for i, c in enumerate(columns)))
    out.write('</cols><sheetData><row r="1">')
    out.write("".join(f'<c r="{_col(i)}1" t="inlineStr" s="{header_style}"><is><t>{escape(c.name)}</t></is></c>' for i, c in enumerate(columns)))
    out.write("</row>")
    n = 1
    for row in rows:
        n += 1
        cells = []
        for i, (value, c) in enumerate(zip(row, columns)):
            if value is None or value == "":
                continue
            ref = f"{_col(i)}{n}"
            if c.kind == "time" and isinstance(value, int):
                cells.append(f'<c r="{ref}" s="2"><v>{_serial(value):.10f}</v></c>')
            elif c.kind in ("int", "float") and isinstance(value, (int, float)):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                text, bad = _text(str(value))
                changed += bad
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
        out.write(f'<row r="{n}">{"".join(cells)}</row>')
    out.write(f'</sheetData><autoFilter ref="A1:{_col(len(columns) - 1)}{max(n, 1)}"/></worksheet>')
    return changed


class _Utf8:
    def __init__(self, handle) -> None:
        self.handle = handle

    def write(self, text: str) -> None:
        self.handle.write(text.encode("utf-8"))


def write_xlsx(path: Path, table: Table, about: list[tuple[str, str]]) -> int:
    """A workbook with the table ("Adatok") and what it is ("Forrás"). Returns the number of changed cells."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   '<sheet name="Adatok" sheetId="1" r:id="rId1"/><sheet name="Forrás" sheetId="2" r:id="rId2"/></sheets>'
                   '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
                   f"Adatok!$A$1:${_col(len(table.columns) - 1)}${len(table.rows) + 1}</definedName></definedNames></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
                   '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '</Relationships>')
        z.writestr("xl/styles.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy\\.mm\\.dd\\.\\ hh:mm:ss"/></numFmts>'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FFDCE6F1"/><bgColor indexed="64"/></patternFill></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
                   '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        with z.open("xl/worksheets/sheet1.xml", "w") as handle:
            changed = _sheet(_Utf8(handle), table.columns, table.rows)
        notes = list(about)
        if changed:
            notes.append(("Módosított cellák", f"{changed} cellában vezérlőkarakter „�” jelre cserélve, vagy a szöveg 32 767 karakternél "
                                               "levágva (az Excel korlátai). Az eredeti szöveg az ügyben változatlan."))
        with z.open("xl/worksheets/sheet2.xml", "w") as handle:
            _sheet(_Utf8(handle), [Column("Adat", "text", 28), Column("Érték", "text", 100)], [list(n) for n in notes])
    return changed


# --- the case ---------------------------------------------------------------------------------------------------------

@dataclass
class ExportResult:
    path: Path
    sha256: str
    size: int
    rows: int
    created_at: int


@dataclass
class ExportEntry:
    file: str
    sha256: str
    size: int
    created_at: int
    kind: str
    title: str
    rows: int
    format: str
    filters: dict
    exists: bool


def create_export(case: Case, db: sqlite3.Connection, table: Table, fmt: str, *, kind: str, filters: dict, actor: str = "user") -> ExportResult:
    """Writes <case>/exports/<time>-<title>.<fmt> and logs it (export.create) with its SHA-256."""
    from .casemeta import read_meta
    if fmt not in FORMATS:
        raise ExportError(f"Formátum: {', '.join(FORMATS)}")
    if not table.rows:
        raise ExportError("Nincs mit exportálni: a szűrőknek egy sor sem felel meg.")
    meta = read_meta(db)
    created = datetime.now(ZONE)
    created_at = int(created.timestamp() * 1000)
    folder = case.root / "exports"
    folder.mkdir(exist_ok=True)
    target = folder / f"{created:%Y%m%d-%H%M%S}-{_slug(table.title)}.{fmt}"
    n = 2
    while target.exists():
        target = folder / f"{created:%Y%m%d-%H%M%S}-{_slug(table.title)}-{n}.{fmt}"
        n += 1
    about = [
        ("Tartalom", table.title), ("Sorok", str(len(table.rows))), ("Szűrők", describe(filters) or "nincs"),
        ("Ügyszám", meta.reference or case.root.name), ("Ügy mappája", case.root.name),
        ("A vizsgálatot készítő", f"{meta.author_name} ({meta.role_label})" if meta.author_name else "—"),
        ("Készült", f"{created:%Y.%m.%d. %H:%M:%S} (Europe/Budapest)"),
        ("Időpontok", "„Budapest” oszlop: Europe/Budapest szerinti idő; „UTC” oszlop: egyezményes világidő, ezredmásodpercre."),
        ("Ellenőrzés", "A fájl SHA-256 lenyomata az ügy audit-naplójában (export.create) szerepel; a Jelentések oldalon ellenőrizhető."),
        ("Program", "Threadline"),
    ]
    try:
        if fmt == "csv":
            write_csv(target, table)
            changed = 0
        else:
            changed = write_xlsx(target, table, about)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    digest = file_sha256(target)
    size = target.stat().st_size
    case.audit.append("export.create", {
        "file": f"exports/{target.name}", "sha256": digest, "size": size, "format": fmt, "kind": kind, "title": table.title,
        "rows": len(table.rows), "filters": filters, "changed_cells": changed,
        "author": {"name": meta.author_name, "role": meta.author_role}, "case": {"reference": meta.reference}}, actor=actor)
    return ExportResult(target, digest, size, len(table.rows), created_at)


FILTER_LABELS = {"person": "személy", "persons": "személyek", "platforms": "platform", "direction": "irány", "attachments_only": "csak mellékletes",
                 "marked_only": "csak megjelölt", "from_ts": "ettől", "to_ts": "eddig", "q": "keresés", "keyword_list": "kulcsszólista",
                 "term": "kifejezés", "status": "állapot", "kind": "fajta", "currency": "pénznem", "flag": "jelzés", "conversation_id": "beszélgetés",
                 "has_attachment": "van melléklet", "attachment_name": "mellékletnév", "attachment_mime": "melléklettípus", "message_kind": "üzenetfajta"}


def describe(filters: dict) -> str:
    parts = []
    for key, value in filters.items():
        if value in (None, "", [], False):
            continue
        if key in ("from_ts", "to_ts") and isinstance(value, int):
            value = f"{_local(value):%Y.%m.%d. %H:%M}"
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        parts.append(f"{FILTER_LABELS.get(key, key)}: {'igen' if value is True else value}")
    return "; ".join(parts)


def list_exports(case: Case) -> list[ExportEntry]:
    """Exports as the audit log recorded them, newest first."""
    found = []
    for entry in case.audit.entries():
        if entry.get("action") != "export.create":
            continue
        d = entry.get("details") or {}
        name = str(d.get("file", "")).removeprefix("exports/")
        found.append(ExportEntry(file=name, sha256=str(d.get("sha256", "")), size=int(d.get("size") or 0), created_at=int(entry.get("ts") or 0),
                                 kind=str(d.get("kind", "")), title=str(d.get("title", "")), rows=int(d.get("rows") or 0),
                                 format=str(d.get("format", "")), filters=d.get("filters") or {}, exists=(case.root / "exports" / name).is_file()))
    return sorted(found, key=lambda e: e.created_at, reverse=True)


def export_path(case: Case, name: str) -> Path:
    if not EXPORT_NAME.fullmatch(name):
        raise ExportError("Érvénytelen fájlnév.")
    path = case.root / "exports" / name
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def verify_export(case: Case, name: str) -> tuple[bool, str, str]:
    logged = next((e.sha256 for e in list_exports(case) if e.file == name), "")
    current = file_sha256(export_path(case, name))
    return bool(logged) and logged == current, logged, current


FOUND_IN = {"message": "üzenet", "image": "kép szövege (OCR)", "audio": "hangüzenet átirata"}
REVIEW = {"": "gépi, nem ellenőrzött", "checked": "ellenőrzött", "corrected": "javított"}


def _found_in(source: str, review: str) -> str:
    return FOUND_IN.get(source, source) + (f" – {REVIEW.get(review, review)}" if source != "message" else "")


def keyword_extra(hits) -> tuple[dict[int, list], list[Column]]:
    return ({h.message_id: [", ".join(h.terms), ", ".join(_found_in(x, h.attachment_review) for x in h.found_in), h.attachment_text] for h in hits},
            [Column("Talált kifejezések", "text", 24), Column("Hol található", "text", 18), Column("Melléklet kiolvasott szövege", "text", 60)])
