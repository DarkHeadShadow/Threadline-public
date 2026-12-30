"""Investigation report: one person's timeline as a single, self-contained, offline HTML file.

The report is evidence handed to someone else, so it carries what is needed to check it:
- for every message: Budapest and UTC time, direction, channel, the source file, record id, original timestamp and the
  SHA-256 of the source file; for every attachment its SHA-256;
- the sources used (path, SHA-256, import time) and the state of the audit chain when the report was made;
- the SHA-256 of the finished file goes into the case's audit log ("report.create"), so a copy can later be compared.

The file has no script at all and its own Content-Security-Policy: it loads nothing from anywhere. Message text and
names are always HTML-escaped; an HTML e-mail is shown as its parsed plain text, never as markup.
It is written straight to disk and hashed while it is written, so a large report never has to fit in memory.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .case import Case
from .media import media_kind
from .stats import timeline_stats
from .calls import all_calls
from . import keywords as kw
from .casemeta import read_meta
from .notes import link_ids, list_notes, resolve_links, split_links

BUDAPEST = ZoneInfo("Europe/Budapest")
EMBED_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
               "audio/mpeg", "audio/ogg", "audio/mp4", "audio/wav", "audio/webm", "video/mp4", "video/webm"}
MAX_EMBED_FILE = 25 * 1024 * 1024
MAX_EMBED_TOTAL = 500 * 1024 * 1024
PLATFORM = {"messenger": "Messenger", "instagram": "Instagram", "whatsapp": "WhatsApp", "telegram": "Telegram",
            "viber": "Viber", "email": "E-mail"}
DIRECTION = {"in": "kapott", "out": "küldött", "system": "rendszer"}
DAYS = ["hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap"]
MONTHS = ["január", "február", "március", "április", "május", "június", "július", "augusztus", "szeptember", "október",
          "november", "december"]

CSS = """
:root { color-scheme: light; --line: #d5dbe1; --muted: #5b6470; --accent: #24527a; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 980px; padding: 24px; font: 14px/1.5 system-ui, "Segoe UI", sans-serif; color: #1c1e23; background: #fff; }
h1, h2 { font-family: Georgia, "Times New Roman", serif; margin: 0 0 8px; }
h1 { font-size: 26px; } h2 { font-size: 18px; margin-top: 28px; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 12px; font-size: 13px; }
th, td { text-align: left; vertical-align: top; padding: 4px 8px; border-bottom: 1px solid var(--line); }
th { color: var(--muted); font-weight: 600; white-space: nowrap; }
.mono, code { font-family: ui-monospace, Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }
.muted { color: var(--muted); }
.ok { color: #1e7a3c; font-weight: 600; } .bad { color: #b3261e; font-weight: 600; }
.day { margin: 22px 0 6px; font-weight: 700; color: var(--accent); break-after: avoid; }
.msg { border: 1px solid var(--line); border-left: 4px solid var(--p, #888); border-radius: 6px; padding: 8px 12px; margin: 6px 0; break-inside: avoid; }
.msg.out { margin-left: 8%; background: #f6f8fb; } .msg.in { margin-right: 8%; } .msg.system { opacity: .85; font-style: italic; }
.head { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; color: var(--muted); }
.head b { color: #1c1e23; }
.body { white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0; }
.subject { font-weight: 600; margin-top: 4px; }
.atts, .reactions { margin: 4px 0; font-size: 12px; }
.note { margin: 6px 0; padding: 6px 10px; border: 1px dashed #b07d12; border-radius: 4px; background: #fff8e6; font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; }
.note .ref { color: #24527a; font-weight: 600; white-space: normal; }
.note span.ref { color: #6b5a33; }
.note .tag { display: block; margin-bottom: 2px; color: #7a5600; font-size: 11px; font-weight: 700; white-space: normal; }
.atts img, .atts video { display: block; max-width: 100%; max-height: 360px; margin: 4px 0; border-radius: 4px; }
details.prov { font-size: 12px; color: var(--muted); }
details.prov table { margin: 4px 0 0; }
.p-messenger { --p: #7a4ce0; } .p-instagram { --p: #c2367a; } .p-whatsapp { --p: #1e9e5a; }
.p-telegram { --p: #2b8fd0; } .p-viber { --p: #6e4fa8; } .p-email { --p: #b3672b; }
.bar-cell { width: 45%; }
.bar { height: 10px; min-width: 1px; background: #24527a; border-radius: 0 3px 3px 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.bar.empty { background: none; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.stats-note { font-size: 12px; }
.head .marked { color: #8a5a00; font-weight: 700; }
mark { background: #ffe58a; color: inherit; padding: 0 1px; border-radius: 2px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.kw-found { font-size: 12px; color: #6b5a33; }
.read-text { margin: 4px 0 6px; padding: 4px 8px; border-left: 3px solid #c9b98f; background: #faf7ef; white-space: pre-wrap; font-size: 13px; }
.read-label { display: block; font-size: 11px; color: #6b5a33; font-style: italic; }
.read-text.checked, .read-text.corrected { border-left-color: #3f8f5f; background: #f1f8f3; }
.read-machine { display: block; margin-top: 3px; font-size: 11px; color: #6b6b6b; }
@media print { body { max-width: none; padding: 0; } details.prov { display: block; } details.prov > summary { display: none; }
  details.prov:not([open]) > table { display: table; } a { color: inherit; } }
"""


class ReportError(ValueError):
    pass


@dataclass
class ReportResult:
    path: Path
    sha256: str
    size: int
    messages: int
    attachments: int
    attachments_embedded: int
    created_at: int
    person_id: int | None
    person_name: str
    counts: dict = field(default_factory=dict)


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts / 1000, BUDAPEST)


def _fmt_local(ts: int | None) -> str:
    return _local(ts).strftime("%Y.%m.%d. %H:%M:%S") if ts is not None else "—"


def _fmt_utc(ts: int | None) -> str:
    return datetime.fromtimestamp(ts / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts is not None else "—"


def _day(ts: int) -> str:
    d = _local(ts)
    return f"{d.year}. {MONTHS[d.month - 1]} {d.day}., {DAYS[d.weekday()]}"


def _size(n: int | None) -> str:
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def _slug(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-").lower()[:40] or "szemely"


class _HashingWriter:
    def __init__(self, handle) -> None:
        self.handle = handle
        self.hasher = hashlib.sha256()
        self.size = 0

    def write(self, text: str) -> None:
        data = text.encode("utf-8")
        self.hasher.update(data)
        self.handle.write(data)
        self.size += len(data)


def _person(db: sqlite3.Connection, person_id: int) -> sqlite3.Row:
    row = db.execute("SELECT id, name, is_owner, merged_into FROM person WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        raise ReportError(f"Nincs ilyen személy: #{person_id}")
    if row["merged_into"] is not None:
        raise ReportError(f"A(z) #{person_id} személy össze lett vonva a(z) #{row['merged_into']} személlyel; arra készíts jelentést.")
    return row


MAX_SHARED = 6


def create_report(case: Case, db: sqlite3.Connection, person_id: int | None, *, from_ts: int | None = None, to_ts: int | None = None,
                  platforms: list[str] | None = None, direction: str | None = None, attachments_only: bool = False,
                  marked_only: bool = False, embed_media: bool = True, include_notes: bool = True, actor: str = "user",
                  person_ids: list[int] | None = None, keyword_list_id: int | None = None, keyword_term: str | None = None) -> ReportResult:
    """Writes <case>/reports/<time>-<name>.html and logs its SHA-256. from_ts/to_ts: UTC ms, inclusive / exclusive.

    platforms / direction / attachments_only narrow the report the same way the timeline filter bar does. A narrowed
    report says so at the top, with how many of the period's messages it holds, and the filters go into the audit entry:
    a filtered view must never pass for the whole timeline.

    include_notes puts the investigator's notes in, each marked as a note and not evidence.

    marked_only keeps the messages the investigator marked (core/marks.py). Without a person (person_id None) it is the
    marked messages of the whole case, across people: the selection report.

    person_ids (with or instead of person_id): several people's timelines together, in one time order (the shared
    timeline); a group message they are all in appears once.

    keyword_list_id keeps the messages a keyword list finds (core/keywords.py; keyword_term: only that term's hits); the
    found words are highlighted, and the list's terms as they were at that moment go into the report and the audit entry."""
    people = list(dict.fromkeys(([person_id] if person_id is not None else []) + list(person_ids or [])))
    keyword = None
    if keyword_list_id is not None:
        try:
            keyword_list = kw.get_list(db, keyword_list_id)
        except kw.KeywordError as error:
            raise ReportError(str(error)) from None
        terms = keyword_list.term_list
        if keyword_term is not None and keyword_term not in terms:
            raise ReportError(f"A(z) „{keyword_term}” kifejezés nincs a listában.")
        by_message, term_counts = kw.search_terms(db, [keyword_term] if keyword_term else terms)
        if len(by_message) > MAX_KEYWORD_HITS:
            raise ReportError(f"A listának {len(by_message)} találata van; egy jelentésbe legfeljebb {MAX_KEYWORD_HITS} fér. "
                              "Szűkíts egy kifejezésre vagy személyre.")
        keyword = {"id": keyword_list.id, "name": keyword_list.name, "terms": terms, "term": keyword_term,
                   "hits": by_message, "counts": term_counts}
    if not people and not marked_only and keyword is None:
        raise ReportError("Válassz személyt, vagy a megjelölt üzenetekből készíts jelentést.")
    if len(people) > MAX_SHARED:
        raise ReportError(f"Legfeljebb {MAX_SHARED} személy közös idővonaláról készülhet jelentés.")
    rows = [_person(db, pid) for pid in people]
    person = rows[0] if len(rows) == 1 else None
    group = rows if len(rows) > 1 else []
    if from_ts is not None and to_ts is not None and from_ts >= to_ts:
        raise ReportError("Az időszak vége a kezdete előtt van.")
    if direction not in (None, "", "in", "out", "system"):
        raise ReportError(f"Ismeretlen irány: {direction}")
    platforms = sorted(set(platforms or []))
    direction = direction or None
    where = ["1"]
    args: list = []
    if people:
        marks = ",".join("?" * len(people))
        where.append(f"(m.person_id IN ({marks}) OR m.id IN (SELECT message_id FROM message_participant WHERE person_id IN ({marks})))")
        args += people * 2
    if from_ts is not None:
        where.append("m.ts >= ?")
        args.append(from_ts)
    if to_ts is not None:
        where.append("m.ts < ?")
        args.append(to_ts)
    period_condition, period_args = " AND ".join(where), list(args)
    if platforms:
        where.append(f"m.conversation_id IN (SELECT id FROM conversation WHERE platform IN ({','.join('?' * len(platforms))}))")
        args += platforms
    if direction:
        where.append("m.direction = ?")
        args.append(direction)
    if attachments_only:
        where.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id AND a.name <> 'eredeti.html')")
    if marked_only:
        where.append("m.id IN (SELECT message_id FROM message_mark)")
    if keyword is not None:
        # ids from the database itself, inlined: a list of thousands would not fit SQLite's parameter limit
        where.append(f"m.id IN ({','.join(str(int(i)) for i in keyword['hits']) or 'NULL'})")
    condition = " AND ".join(where)
    filters = {"platforms": platforms, "direction": direction, "attachments_only": attachments_only, "marked_only": marked_only}
    if keyword is not None:
        filters["keyword_list"] = {"id": keyword["id"], "name": keyword["name"], "term": keyword["term"]}
    filtered = bool(platforms or direction or attachments_only or marked_only or keyword)
    period_total = db.execute(f"SELECT COUNT(*) FROM message m WHERE {period_condition}", period_args).fetchone()[0]

    stats = db.execute(
        f"""SELECT COUNT(*) AS n, MIN(m.ts) AS first, MAX(m.ts) AS last, SUM(m.direction = 'in') AS n_in,
                   SUM(m.direction = 'out') AS n_out, SUM(m.direction = 'system') AS n_sys
            FROM message m WHERE {condition}""", args).fetchone()
    if not stats["n"] and keyword is not None:
        raise ReportError("A kulcsszólistának ebben a terjedelemben nincs találata.")
    if not stats["n"] and marked_only:
        raise ReportError("Ebben a terjedelemben nincs megjelölt üzenet." if person is not None or from_ts or to_ts
                          else "Még nincs megjelölt üzenet: az idővonalon a ☆ jellel jelölhetsz meg egy üzenetet.")
    if not stats["n"]:
        raise ReportError("A választott szűrőknek ebben az időszakban nincs megfelelő üzenete." if filtered
                          else "A választott személyeknek ebben az időszakban nincs üzenete." if group
                          else "A választott személynek ebben az időszakban nincs üzenete.")
    per_platform = Counter({r["platform"]: r["n"] for r in db.execute(
        f"SELECT c.platform, COUNT(*) AS n FROM message m JOIN conversation c ON c.id = m.conversation_id WHERE {condition} GROUP BY c.platform",
        args)})
    # the people the report is about: one, or for a selection everyone whose timeline holds a marked message
    involved = [(person["id"], person["name"], stats["n"])] if person is not None else [
        (g["id"], g["name"], db.execute(
            f"""SELECT COUNT(*) FROM message m WHERE {condition}
                AND (m.person_id = ? OR m.id IN (SELECT message_id FROM message_participant WHERE person_id = ?))""",
            [*args, g["id"], g["id"]]).fetchone()[0]) for g in group] if group else [
        (r["id"], r["name"], r["n"]) for r in db.execute(
            f"""SELECT p.id, p.name, COUNT(*) AS n FROM message m JOIN person p ON p.id = COALESCE(m.person_id,
                    (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id ORDER BY mp.rowid LIMIT 1))
                WHERE {condition} GROUP BY p.id ORDER BY n DESC, p.name""", args)]
    ids = [i for i, _, _ in involved] or [0]
    marks = ",".join("?" * len(ids))
    accounts = db.execute(
        f"""SELECT p.name AS person, a.platform, a.identifier, a.display_name FROM contact ct JOIN account a ON a.id = ct.account_id
            JOIN person p ON p.id = ct.person_id WHERE ct.person_id IN ({marks}) ORDER BY p.name, a.platform, a.identifier""", ids).fetchall()
    manual_ids = db.execute(
        f"""SELECT p.name AS person, i.kind, i.raw FROM person_identifier i JOIN person p ON p.id = i.person_id
            WHERE i.person_id IN ({marks}) AND i.removed_ts IS NULL ORDER BY p.name, i.kind, i.value""", ids).fetchall()
    sources = db.execute(
        f"""SELECT DISTINCT s.id, s.kind, s.path, s.sha256, s.imported_at FROM message m
            JOIN provenance p ON p.id = m.provenance_id JOIN source s ON s.id = p.source_id WHERE {condition} ORDER BY s.id""",
        args).fetchall()
    audit_state = case.audit.verify()
    schema = db.execute("PRAGMA user_version").fetchone()[0]

    created_at = int(time.time() * 1000)
    reports_dir = case.root / "reports"
    reports_dir.mkdir(exist_ok=True)
    stamp = datetime.fromtimestamp(created_at / 1000, BUDAPEST).strftime("%Y%m%d-%H%M%S")
    if keyword is not None:
        title_name = f"kulcsszavak: {keyword['name']}" + (f" – {person['name']}" if person is not None else "")
        label = f"kulcsszavak-{keyword['name']}" + (f"-{person['name']}" if person is not None else "")
    elif person is not None:
        label = title_name = person["name"]
    elif group:
        title_name = "közös idővonal: " + ", ".join(g["name"] for g in group)
        label = "kozos-" + "-".join(g["name"] for g in group)[:60]
    else:
        label, title_name = "megjelolt-uzenetek", "megjelölt üzenetek"
    target = reports_dir / f"{stamp}-{_slug(label)}.html"
    n = 1
    while target.exists():
        n += 1
        target = reports_dir / f"{stamp}-{_slug(label)}-{n}.html"
    partial = target.with_suffix(".html.partial")

    totals = {"attachments": 0, "embedded": 0, "embedded_bytes": 0, "notes": 0}
    person_notes = []
    if include_notes:
        seen_notes: set[int] = set()
        for pid in people:
            for n in list_notes(db, person_id=pid):
                if n.person_id is not None and n.id not in seen_notes:
                    seen_notes.add(n.id)
                    person_notes.append(n)
    totals["marked"] = {r[0] for r in db.execute(f"SELECT m.id FROM message m WHERE {condition} AND m.id IN (SELECT message_id FROM message_mark)", args)}
    # the messages in this report: a link in a note points into the report only when its message is here
    totals["present"] = {r[0] for r in db.execute(f"SELECT m.id FROM message m WHERE {condition}", args)} if include_notes else set()
    totals["note_ids"] = set()
    keyword_html = ""
    if keyword is not None:
        in_report = {r[0] for r in db.execute(f"SELECT m.id FROM message m WHERE {condition}", args)}
        totals["highlight"] = {i: t for i, t in keyword["hits"].items() if i in in_report}
        keyword_html = _keyword_html(keyword, totals["highlight"])
    period = (from_ts, to_ts, filters, period_total)
    title_default = case.root.name[:-len(".threadline")] if case.root.name.lower().endswith(".threadline") else case.root.name
    meta = read_meta(db, title_default)
    try:
        with open(partial, "wb") as handle:
            out = _HashingWriter(handle)
            _write_head(out, person, stats, per_platform, accounts, manual_ids, sources, audit_state, schema, created_at,
                        period, case.root, embed_media, person_notes if include_notes else None, db, totals["present"],
                        keyword_html + _stats_html(db, condition, args, filtered, replies=bool(people)), involved,
                        title_name if group else "", title_name if keyword is not None else "", meta)
            _write_messages(out, case, db, condition, args, embed_media, totals, include_notes)
            out.write(
                '<h2>A jelentés hitelessége</h2><p>A fájl SHA-256 hash-e nem lehet benne a fájlban, ezért az ügy audit-naplójába '
                'kerül (<code>report.create</code> bejegyzés, ugyanezzel az időponttal). Egy átadott példány akkor egyezik a '
                'most készülttel, ha a hash-e megegyezik az ott rögzítettel.</p></body></html>\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise

    result = ReportResult(
        path=target, sha256=out.hasher.hexdigest(), size=out.size, messages=stats["n"], attachments=totals["attachments"],
        attachments_embedded=totals["embedded"], created_at=created_at, person_id=person["id"] if person is not None else None, person_name=title_name,
        counts=dict(per_platform))
    case.audit.append("report.create", {
        "file": f"reports/{target.name}", "sha256": result.sha256, "size": result.size, "person_id": result.person_id,
        "person_ids": people,
        "person": title_name, "from_ts": from_ts, "to_ts": to_ts, "messages": result.messages,
        "attachments": result.attachments, "attachments_embedded": result.attachments_embedded, "embed_media": embed_media,
        "filters": filters, "period_messages": period_total,
        "notes": len(totals["note_ids"] | {n.id for n in person_notes}) if include_notes else None,
        "sources": [s["id"] for s in sources], "audit_chain_ok": audit_state.ok,
        "author": {"name": meta.author_name, "role": meta.author_role}, "case": {"reference": meta.reference},
        "marked": sorted(totals["marked"]), "persons": [i for i, _, _ in involved],
        **({"keyword_list": {"id": keyword["id"], "name": keyword["name"], "terms": keyword["terms"], "term": keyword["term"]}}
           if keyword is not None else {})}, actor=actor)
    return result


SHORT_MONTHS = ("jan.", "febr.", "márc.", "ápr.", "máj.", "jún.", "júl.", "aug.", "szept.", "okt.", "nov.", "dec.")
DAYPARTS = (("éjjel", 0, 6), ("reggel", 6, 9), ("délelőtt", 9, 12), ("délután", 12, 18), ("este", 18, 24))
KIND_LABEL = {"image": "kép", "video": "videó", "audio": "hang", "document": "dokumentum", "missing": "hiányzó (csak említve)"}


def _num(n: int | float) -> str:
    return f"{n:,}".replace(",", "\u00a0")


def _bar(n: int, top: int) -> str:
    width = 0 if not top else max(0.5, 100 * n / top) if n else 0
    return f"<td class=\"bar-cell\"><div class=\"bar{'' if n else ' empty'}\" style=\"width:{width:.1f}%\"></div></td>"


def _minutes(value: float | None, count: int) -> str:
    if value is None:
        return "nincs adat"
    shown = f"{value:.0f} perc" if value < 120 else f"{value / 60:.1f} óra".replace(".", ",")
    return f"{shown} ({_num(count)} váltás alapján)"


def _stats_html(db: sqlite3.Connection, condition: str, args: list, filtered: bool, replies: bool = True) -> str:
    """Counts over exactly the messages of this report, in Europe/Budapest time. Plain tables (with a bar beside each
    number) so the section prints and reads without scripts."""
    st = timeline_stats(db, f"WHERE {condition}", args)
    if not st.total:
        return ""
    out = ["<h2>Statisztika</h2>",
           f"<p class=\"muted stats-note\">A jelentésben szereplő {_num(st.total)} üzenetre"
           f"{' (a szűrők után)' if filtered else ''}, Europe/Budapest idő szerint. A válaszidő az, amennyi idő alatt egy "
           "beszélgetésen belül a szó a másik félhez kerül; a medián a szokásos értéket mutatja, a kiugró várakozások nem torzítják.</p>",
           "<table>"]
    out.append(_row("Aktív napok", f"{_num(st.active_days)} nap a {_num(st.span_days)} napos időszakból"))
    if st.longest_gap:
        out.append(_row("Leghosszabb csend", f"{str(st.longest_gap.days).replace('.', ',')} nap: {_fmt_local(st.longest_gap.from_ts)} – {_fmt_local(st.longest_gap.to_ts)}"))
    if replies:   # a selection of single messages says nothing about how fast anyone answers
        out.append(_row("Medián válaszidő – ő válaszol", _minutes(st.reply_in, st.replies_in)))
        out.append(_row("Medián válaszidő – a tulajdonos válaszol", _minutes(st.reply_out, st.replies_out)))
    out.append("</table>")

    platforms = sorted(st.platforms, key=lambda p: -st.platforms[p])
    if len(st.months) > 1:
        top = max(sum(m["counts"].values()) for m in st.months)
        out.append("<h3>Havonta</h3><table><tr><th>Hónap</th>")
        if len(platforms) > 1:
            out.extend(f"<th class=\"num\">{_e(PLATFORM.get(p, p))}</th>" for p in platforms)
        out.append("<th class=\"num\">Összesen</th><th></th></tr>")
        for m in st.months:
            year, month = m["month"].split("-")
            total = sum(m["counts"].values())
            out.append(f"<tr><td>{year}. {SHORT_MONTHS[int(month) - 1]}</td>")
            if len(platforms) > 1:
                out.extend(f"<td class=\"num\">{_num(m['counts'].get(p, 0)) if m['counts'].get(p) else '–'}</td>" for p in platforms)
            out.append(f"<td class=\"num\">{_num(total) if total else '–'}</td>{_bar(total, top)}</tr>")
        out.append("</table>")

    days = [sum(row) for row in st.heatmap]
    out.append("<h3>A hét napjai</h3><table><tr><th>Nap</th><th class=\"num\">Üzenet</th><th></th></tr>")
    out.extend(f"<tr><td>{DAYS[i]}</td><td class=\"num\">{_num(n)}</td>{_bar(n, max(days))}</tr>" for i, n in enumerate(days))
    out.append("</table>")
    parts = [(label, sum(row[h] for row in st.heatmap for h in range(start, end)), start, end) for label, start, end in DAYPARTS]
    top = max(n for _, n, _, _ in parts)
    out.append("<h3>Napszakok</h3><table><tr><th>Napszak</th><th class=\"num\">Üzenet</th><th></th></tr>")
    out.extend(f"<tr><td>{label} <span class=\"muted\">({start}–{end} óra)</span></td><td class=\"num\">{_num(n)}</td>{_bar(n, top)}</tr>"
               for label, n, start, end in parts)
    out.append("</table>")

    conversations = db.execute(
        f"""SELECT c.platform, c.title, c.is_group, COUNT(*) AS n, MIN(m.ts) AS first, MAX(m.ts) AS last
            FROM message m JOIN conversation c ON c.id = m.conversation_id WHERE {condition}
            GROUP BY c.id ORDER BY n DESC, first LIMIT 16""", args).fetchall()
    if conversations:
        shown = conversations[:15]
        out.append("<h3>Beszélgetések</h3><table><tr><th>Csatorna</th><th>Beszélgetés</th><th class=\"num\">Üzenet</th><th>Időszak</th></tr>")
        for c in shown:
            title = c["title"] or "(cím nélkül)"
            out.append(f"<tr><td>{_e(PLATFORM.get(c['platform'], c['platform']))}</td><td>{_e(title)}{' <span class=\"muted\">(csoport)</span>' if c['is_group'] else ''}</td>"
                       f"<td class=\"num\">{_num(c['n'])}</td><td>{_local(c['first']):%Y.%m.%d.} – {_local(c['last']):%Y.%m.%d.}</td></tr>")
        out.append("</table>")
        if len(conversations) > 15:
            out.append("<p class=\"muted stats-note\">A 15 legtöbb üzenetet tartalmazó beszélgetés; a többi az idővonalon látható.</p>")

    calls = all_calls(db, condition, args)
    if calls:
        talk = sum(c.duration_s or 0 for c in calls)
        out.append("<h3>Hívások</h3><table>")
        out.append(_row("Hívások", f"{_num(len(calls))} (a tulajdonos kezdeményezte: {_num(sum(c.outgoing is True for c in calls))}, "
                                   f"őt hívták: {_num(sum(c.outgoing is False for c in calls))})"))
        out.append(_row("Fogadott / nem fogadott", f"{_num(sum(c.status == 'answered' for c in calls))} / {_num(sum(c.status == 'missed' for c in calls))}"
                        + (f", időtartam nélkül: {_num(sum(c.status == 'unknown' for c in calls))}" if any(c.status == "unknown" for c in calls) else "")))
        out.append(_row("Beszélgetési idő összesen", f"{talk // 3600} óra {talk % 3600 // 60} perc"))
        out.append("</table>")

    kinds: Counter = Counter()
    for a in db.execute(f"SELECT a.mime, a.name, a.blob_sha256 FROM attachment a JOIN message m ON m.id = a.message_id "
                        f"WHERE {condition} AND a.name <> 'eredeti.html'", args):
        kinds[media_kind(a["mime"], a["name"], a["blob_sha256"] is not None)] += 1
    if kinds:
        out.append("<h3>Fájlok</h3><table><tr><th>Fajta</th><th class=\"num\">Darab</th></tr>")
        out.extend(f"<tr><td>{KIND_LABEL[k]}</td><td class=\"num\">{_num(kinds[k])}</td></tr>" for k in KIND_LABEL if kinds.get(k))
        out.append("</table>")
    return "\n".join(out) + "\n"


MAX_KEYWORD_HITS = 20000


def _highlighted(text: str, terms: list[str]) -> str:
    out, at = [], 0
    for start, end in kw.match_ranges(text, terms):
        out.append(_e(text[at:start]) + f"<mark>{_e(text[start:end])}</mark>")
        at = end
    return "".join(out) + _e(text[at:])


def _keyword_html(keyword: dict, in_report: dict[int, list[str]]) -> str:
    """The keyword list as it was when the report was made, and the hits per term among the report's messages."""
    per_term: Counter = Counter(t for found in in_report.values() for t in found)
    shown = [keyword["term"]] if keyword["term"] else keyword["terms"]
    rows = "".join(f"<tr><td class=\"mono\">{_e(t)}</td><td class=\"num\">{_num(per_term.get(t, 0))}</td></tr>" for t in shown)
    return ("<h2>Kulcsszavak</h2>"
            f"<p>A(z) <strong>„{_e(keyword['name'])}”</strong> kulcsszólista "
            + (f"egy kifejezésének (<span class=\"mono\">{_e(keyword['term'])}</span>) " if keyword["term"] else "")
            + "találatai, a lista ekkori állapota szerint. Kis- és nagybetű, ékezet nem számít; a szó végi * bármilyen toldalékot "
            "enged, több szó: kifejezés, ebben a sorrendben. Az üzenetek szövegében, valamint a mellékletekből gépileg kiolvasott "
            "szövegben (képek szövege, hangüzenetek átirata) keresett; ez utóbbi tévedhet, ott a fájl a mérvadó. A talált részek kiemelve.</p>"
            "<table><tr><th>Kifejezés</th><th class=\"num\">Üzenet a jelentésben</th></tr>" + rows + "</table>\n")


def _scope_text(from_ts: int | None, to_ts: int | None) -> str:
    """Whole days when both bounds are Budapest midnights (what the app and the CLI send), exact times otherwise."""
    def midnight(ts: int | None) -> bool:
        return ts is None or _local(ts).strftime("%H:%M:%S.%f") == "00:00:00.000000"
    if midnight(from_ts) and midnight(to_ts):
        first = _local(from_ts).strftime("%Y.%m.%d.") if from_ts is not None else "kezdettől"
        last = _local(to_ts - 1).strftime("%Y.%m.%d.") if to_ts is not None else "végéig"
        return f"{first} – {last} (mindkét nap beleértve, Europe/Budapest)"
    return (f"{_fmt_local(from_ts) if from_ts is not None else 'kezdettől'} – "
            f"{_fmt_local(to_ts) if to_ts is not None else 'végéig'} (a záró időpont nem tartozik bele)")


def describe_filters(filters: dict) -> list[str]:
    parts = []
    if filters.get("platforms"):
        parts.append("csak " + ", ".join(PLATFORM.get(p, p) for p in filters["platforms"]))
    if filters.get("direction"):
        parts.append({"in": "csak kapott", "out": "csak küldött", "system": "csak rendszerüzenet"}.get(filters["direction"], filters["direction"]))
    if filters.get("attachments_only"):
        parts.append("csak mellékletes üzenetek")
    if filters.get("marked_only"):
        parts.append("csak a vizsgáló által megjelölt üzenetek")
    if filters.get("keyword_list"):
        k = filters["keyword_list"]
        parts.append(f"csak a(z) „{k.get('name', '')}” kulcsszólista találatai" + (f" (csak: {k['term']})" if k.get("term") else ""))
    return parts


def _filter_text(filters: dict, shown: int, period_total: int) -> str:
    parts = describe_filters(filters)
    if not parts:
        return "nincs: a terjedelem minden üzenete szerepel"
    return (f"<span class=\"bad\">RÉSZLEGES JELENTÉS</span> – {_e('; '.join(parts))}. "
            f"A terjedelem {period_total} üzenetéből {shown} szerepel; a többi szándékosan kimaradt.")


def _row(label: str, value: str, raw: bool = False) -> str:
    return f"<tr><th>{_e(label)}</th><td>{value if raw else _e(value)}</td></tr>"


def _write_head(out, person, stats, per_platform, accounts, manual_ids, sources, audit_state, schema, created_at, period,
                case_root: Path, embed_media: bool, person_notes: list | None = None, db: sqlite3.Connection | None = None,
                present: set[int] | None = None, stats_html: str = "", involved: list | None = None, group_title: str = "",
                custom_title: str = "", meta=None) -> None:
    from_ts, to_ts, filters, period_total = period
    title = (f"Vizsgálati jelentés – {custom_title}" if custom_title
             else f"Vizsgálati jelentés – {person['name']}" if person is not None else f"Vizsgálati jelentés – {group_title}" if group_title
             else "Vizsgálati jelentés – megjelölt üzenetek")
    out.write(
        "<!DOCTYPE html>\n<html lang=\"hu\"><head><meta charset=\"utf-8\">"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; media-src data:; "
        "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        "<meta name=\"referrer\" content=\"no-referrer\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<meta name=\"generator\" content=\"Threadline\"><title>{_e(title)}</title><style>{CSS}</style></head><body>\n")
    out.write(f"<h1>{_e(title)}</h1><p class=\"muted\">Threadline – beszélgetések egy idővonalon. Készült: "
              f"{_e(_fmt_local(created_at))} (Europe/Budapest) · {_e(_fmt_utc(created_at))}</p>\n")

    if from_ts is None and to_ts is None:
        scope = ("a személy teljes idővonala" if person is not None
                 else "a személyek teljes közös idővonala (egy csoportos üzenet egyszer szerepel)" if group_title
                 else "az egész ügy, minden személy")
    else:
        scope = _scope_text(from_ts, to_ts)
    channels = ", ".join(f"{PLATFORM.get(p, p)}: {c}" for p, c in per_platform.most_common())
    out.write("<h2>Összefoglaló</h2><table>")
    if meta is not None:
        out.write(_row("Ügyszám", meta.reference or "— (nincs megadva: Ügyek → Ez az ügy)"))
        out.write(_row("A vizsgálatot készítő", f"{meta.author_name} ({meta.role_label})" if meta.author_name
                       else "— (nincs megadva: Ügyek → Ez az ügy)"))
    if person is not None:
        out.write(_row("Személy", f"{person['name']} (#{person['id']})" + (" – a mentés tulajdonosa" if person["is_owner"] else "")))
    else:
        out.write(_row("Személyek", ", ".join(f"{name} (#{pid}): {n} üzenet" for pid, name, n in involved or [])
                       + (" – egy üzenet több személynél is szerepelhet (közös csoport, levél), ezért az összeg nagyobb lehet" if group_title else "")))
    out.write(_row("Terjedelem", scope))
    out.write(_row("Szűrők", _filter_text(filters, stats["n"], period_total), raw=True))
    out.write(_row("Első és utolsó üzenet", f"{_fmt_local(stats['first'])} – {_fmt_local(stats['last'])}"))
    out.write(_row("Üzenetek", f"{stats['n']} (kapott: {stats['n_in'] or 0}, küldött: {stats['n_out'] or 0}, rendszer: {stats['n_sys'] or 0})"))
    out.write(_row("Csatornák", channels))
    out.write(_row("Mellékletek", "a megjeleníthető képek, hangok és videók beágyazva (fájlonként legfeljebb 25 MB), a többi a hash-ével felsorolva"
                   if embed_media else "nincsenek beágyazva, csak a nevük, méretük és SHA-256 hash-ük szerepel"))
    out.write(_row("Időzóna", "Az időpontok Europe/Budapest szerint, mellettük UTC-ben. Az eredeti, exportban szereplő érték "
                              "és a zónára vonatkozó megjegyzés üzenetenként a forrásadatoknál látható."))
    out.write(_row("Vizsgálói jegyzetek", "nincsenek a jelentésben" if person_notes is None else
                   "a vizsgáló saját megjegyzései sárga, szaggatott keretben, „Vizsgálói jegyzet” jelöléssel; nem a bizonyíték részei"))
    out.write("</table>\n")
    if person_notes:
        out.write("<h2>Vizsgálói jegyzetek a személyről</h2>" if person is not None else "<h2>Vizsgálói jegyzetek a személyekről</h2>")
        for n in person_notes:
            if person is None:
                out.write(f"<p class=\"muted stats-note\">{_e(n.person)}</p>")
            out.write(_note_html(n.body, n.created_at, n.updated_at, n.revisions, db, present or set()))

    out.write(stats_html)
    many = person is None   # a selection: say whose identifier each row is
    out.write("<h2>Azonosítók</h2><table><tr>" + ("<th>Személy</th>" if many else "")
              + "<th>Csatorna</th><th>Azonosító</th><th>Megjelenített név</th></tr>")
    for a in accounts:
        out.write("<tr>" + (f"<td>{_e(a['person'])}</td>" if many else "")
                  + f"<td>{_e(PLATFORM.get(a['platform'], a['platform']))}</td><td class=\"mono\">{_e(a['identifier'])}</td><td>{_e(a['display_name'])}</td></tr>")
    for i in manual_ids:
        out.write("<tr>" + (f"<td>{_e(i['person'])}</td>" if many else "")
                  + f"<td>kézzel megadva ({_e(i['kind'])})</td><td class=\"mono\">{_e(i['raw'])}</td><td></td></tr>")
    out.write("</table>\n")

    out.write("<h2>Felhasznált források</h2><table><tr><th>#</th><th>Típus</th><th>Útvonal</th><th>SHA-256</th><th>Importálva</th></tr>")
    for s in sources:
        out.write(f"<tr><td>{s['id']}</td><td>{_e(s['kind'])}</td><td class=\"mono\">{_e(s['path'])}</td>"
                  f"<td class=\"mono\">{_e(s['sha256'] or '— (mappa: fájlonként, lásd az üzeneteknél)')}</td><td>{_e(_fmt_local(s['imported_at']))}</td></tr>")
    out.write("</table>\n")

    chain = (f"<span class=\"ok\">ép</span> ({audit_state.entries} bejegyzés)" if audit_state.ok
             else f"<span class=\"bad\">SÉRÜLT</span>: {_e(audit_state.error)}")
    out.write("<h2>Az ügy állapota a jelentés készítésekor</h2><table>")
    out.write(_row("Ügy mappája", f"<span class=\"mono\">{_e(case_root.resolve())}</span>", raw=True))
    out.write(_row("Adatbázis-séma", f"v{schema}"))
    out.write(_row("Audit-napló hash-lánca", chain, raw=True))
    out.write("</table>\n<h2>Idővonal</h2>\n")


_URL = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_URL_TAIL = re.compile(r"[.,;:!?)\]}'\"»”]+$")


def _text_with_urls(text: str) -> str:
    """Escaped text; web addresses written in a note become links (same rule as the UI's noteLinks.ts)."""
    out, last = [], 0
    for match in _URL.finditer(text):
        url = _URL_TAIL.sub("", match.group(0))
        if len(url) < 10:
            continue
        out.append(_e(text[last:match.start()]))
        out.append(f"<a href=\"{_e(url)}\" rel=\"noopener noreferrer\">{_e(url)}</a>")
        last = match.start() + len(url)
    out.append(_e(text[last:]))
    return "".join(out)


def _note_body_html(body: str, db: sqlite3.Connection | None, present: set[int]) -> str:
    """The note's text, its [[üzenet:<id>]] links as references: a link into the report when the message is in it."""
    if db is None or not link_ids(body):
        return _text_with_urls(body)
    links = resolve_links(db, link_ids(body))
    out = []
    for part in split_links(body):
        if isinstance(part, str):
            out.append(_text_with_urls(part))
            continue
        link = links[part]
        label = f"{link.sender or '—'}, {_fmt_local(link.ts)} (#{part})" if link.exists else f"#{part}"
        if part in present:
            out.append(f"<a class=\"ref\" href=\"#m{part}\">↪ {_e(label)}</a>")
        else:
            out.append(f"<span class=\"ref\">↪ üzenet {_e(label)} – nincs ebben a jelentésben</span>")
    return "".join(out)


def _note_html(body: str, created_at: int, updated_at: int, revisions: int, db: sqlite3.Connection | None = None,
               present: set[int] | None = None) -> str:
    changed = f", utoljára módosítva {_fmt_local(updated_at)}, {revisions}. változat" if revisions > 1 else ""
    return (f"<aside class=\"note\"><span class=\"tag\">Vizsgálói jegyzet – nem a bizonyíték része (rögzítve {_e(_fmt_local(created_at))}"
            f"{_e(changed)})</span>{_note_body_html(body, db, present or set())}</aside>")


def _write_messages(out, case: Case, db: sqlite3.Connection, condition: str, args: list, embed_media: bool, totals: dict,
                    include_notes: bool = False) -> None:
    rows = db.execute(
        f"""SELECT m.id, m.ts, m.direction, m.kind, m.body, m.sender, m.conversation, c.platform, c.is_group,
                   e.subject, e.to_json, e.cc_json, e.from_addr,
                   p.source_id, p.file_path, p.record_id, p.raw_ts, p.raw_tz, p.sha256 AS file_sha256
            FROM message m JOIN conversation c ON c.id = m.conversation_id JOIN provenance p ON p.id = m.provenance_id
            LEFT JOIN email_meta e ON e.message_id = m.id
            WHERE {condition} ORDER BY m.ts, m.id""", args)
    last_day = ""
    for m in rows:
        day = _day(m["ts"])
        if day != last_day:
            out.write(f"<div class=\"day\">{_e(day)}</div>\n")
            last_day = day
        platform = PLATFORM.get(m["platform"], m["platform"])
        focus = totals.get("focus")
        role = "" if focus is None else " focus" if m["id"] in focus else " ctx"
        out.write(f"<article class=\"msg {m['direction']} p-{_e(m['platform'])}{role}\" id=\"m{m['id']}\"><div class=\"head\">"
                  f"<b>{_e(m['sender'] or '—')}</b><span>{_e(DIRECTION.get(m['direction'], m['direction']))}</span>"
                  f"<span>{_e(platform)}{' · csoport' if m['is_group'] else ''}: {_e(m['conversation'])}</span>"
                  f"<span>{_e(_fmt_local(m['ts']))}</span><span class=\"mono\">{_e(_fmt_utc(m['ts']))}</span>"
                  f"<span class=\"mono\">#{m['id']}</span>"
                  + ("<span class=\"marked\">★ megjelölt</span>" if m["id"] in totals.get("marked", ()) else "") + "</div>")
        if m["subject"] is not None:
            out.write(f"<div class=\"subject\">{_e(m['subject'] or '(nincs tárgy)')}</div>")
            recipients = [f"{a['name']} <{a['addr']}>" if a.get("name") else a["addr"] for a in json.loads(m["to_json"] or "[]")]
            copies = [f"{a['name']} <{a['addr']}>" if a.get("name") else a["addr"] for a in json.loads(m["cc_json"] or "[]")]
            out.write(f"<div class=\"head\"><span>Feladó: {_e(m['from_addr'])}</span><span>Címzett: {_e(', '.join(recipients) or '—')}</span>"
                      + (f"<span>Másolat: {_e(', '.join(copies))}</span>" if copies else "") + "</div>")
        found = totals.get("highlight", {}).get(m["id"])
        if m["body"]:
            out.write(f"<div class=\"body\">{_highlighted(m['body'], found) if found else _e(m['body'])}</div>")
        if found:
            out.write(f"<div class=\"kw-found\">Kulcsszó: {_e(', '.join(found))}</div>")
        reactions = db.execute("SELECT emoji, actor, ts FROM reaction WHERE message_id = ? ORDER BY id", (m["id"],)).fetchall()
        if reactions:
            items = [f"{_e(r['emoji'])} {_e(r['actor'] or 'névtelen')}" + (f" ({_e(_fmt_local(r['ts']))})" if r["ts"] is not None else "")
                     for r in reactions]
            out.write(f"<div class=\"reactions\">Reakciók: {' · '.join(items)}</div>")
        _write_attachments(out, case, db, m["id"], embed_media, totals, found)
        if include_notes:
            # the notes on this message and the notes that link to it
            for n in db.execute(
                    """SELECT id, body, created_at, updated_at, (SELECT COUNT(*) FROM note_revision r WHERE r.note_id = note.id) AS revisions
                       FROM note WHERE deleted_at IS NULL
                       AND (message_id = ? OR id IN (SELECT note_id FROM note_link WHERE message_id = ?)) ORDER BY id""",
                    (m["id"], m["id"])).fetchall():
                out.write(_note_html(n["body"], n["created_at"], n["updated_at"], n["revisions"], db, totals.get("present", set())))
                totals["notes"] += 1
                totals.setdefault("note_ids", set()).add(n["id"])
        out.write("<details class=\"prov\"><summary>Forrásadatok</summary><table>"
                  + _row("Forrás", f"#{m['source_id']}")
                  + _row("Fájl a forrásban", f"<span class=\"mono\">{_e(m['file_path'])}</span>", raw=True)
                  + _row("Rekord", m["record_id"] or "—")
                  + _row("Eredeti időbélyeg", f"{m['raw_ts'] or '—'}" + (f" ({m['raw_tz']})" if m["raw_tz"] else ""))
                  + _row("Fájl SHA-256", f"<span class=\"mono\">{_e(m['file_sha256'] or '—')}</span>", raw=True)
                  + "</table></details></article>\n")


_READ_TEXT = (("image_text", "Szöveg a képen", "gépi felismerés (OCR)"),
              ("audio_text", "A hangüzenet átirata", "gépi beszédfelismerés"))


def _read_text_html(db: sqlite3.Connection, sha: str, terms: list[str] | None) -> str:
    """The text read from an attachment, with what it is: machine-read (the file decides), checked by the investigator
    against the file, or corrected by them (the machine text shown too). A voice message's transcript always goes into
    the report; an image's text when a keyword was found in it or the investigator reviewed it (screenshots can carry
    pages of text that nobody asked for)."""
    for table, label, machine in _READ_TEXT:
        try:
            row = db.execute(f"SELECT text, machine_text, review_status, reviewed_by, reviewed_at FROM {table} "
                             "WHERE blob_sha256 = ? AND error = ''", (sha,)).fetchone()
        except sqlite3.OperationalError:
            continue
        if not row or not row["text"]:
            continue
        found = bool(terms) and bool(kw.match_ranges(row["text"], terms))
        if table == "image_text" and not found and not row["review_status"]:
            continue
        who = f"{row['reviewed_by'] or 'a vizsgáló'}, {_fmt_local(row['reviewed_at'])}" if row["review_status"] else ""
        state = {"checked": f"a fájllal összevetve, helyes ({who})",
                 "corrected": f"a vizsgáló javította ({who})"}.get(row["review_status"], f"{machine}, nem ellenőrzött – a fájl a mérvadó")
        body = _highlighted(row["text"], terms) if found else _e(row["text"])
        original = (f"<span class=\"read-machine\">A gépi szöveg volt: {_e(row['machine_text'])}</span>"
                    if row["review_status"] == "corrected" else "")
        return (f"<div class=\"read-text {row['review_status'] or 'machine'}\"><span class=\"read-label\">{_e(label)} – {_e(state)}</span>"
                f"{body}{original}</div>")
    return ""


def _write_attachments(out, case: Case, db: sqlite3.Connection, message_id: int, embed_media: bool, totals: dict,
                       found: list[str] | None = None) -> None:
    atts = db.execute(
        "SELECT name, mime, size, blob_sha256 FROM attachment WHERE message_id = ? AND name <> 'eredeti.html' ORDER BY id",
        (message_id,)).fetchall()
    if not atts:
        return
    out.write("<div class=\"atts\">")
    for a in atts:
        totals["attachments"] += 1
        sha = a["blob_sha256"]
        mime = (a["mime"] or "").split(";")[0].strip().lower()
        label = (f"📎 {_e(a['name'] or 'melléklet')} · {_e(mime or 'ismeretlen típus')} · {_e(_size(a['size']))} · "
                 + (f"SHA-256 <span class=\"mono\">{_e(sha)}</span>" if sha else "<b>a fájl nincs benne az exportban</b>"))
        out.write(f"<div>{label}</div>")
        size = a["size"] or 0
        if (embed_media and sha and mime in EMBED_TYPES and size <= MAX_EMBED_FILE
                and totals["embedded_bytes"] + size <= MAX_EMBED_TOTAL and case.blobs.exists(sha)):
            element = "img" if mime.startswith("image/") else "audio" if mime.startswith("audio/") else "video"
            opening = '<img alt=""' if element == "img" else f"<{element} controls"
            out.write(f'{opening} src="data:{mime};base64,')
            with open(case.blobs.path_for(sha), "rb") as handle:
                while chunk := handle.read(3 * 256 * 1024):   # multiple of 3: base64 pieces join without padding
                    out.write(base64.b64encode(chunk).decode("ascii"))
            out.write('">' if element == "img" else f'"></{element}>')
            totals["embedded"] += 1
            totals["embedded_bytes"] += size
        if sha:
            out.write(_read_text_html(db, sha, found))
    out.write("</div>")


REPORT_NAME = re.compile(r"^\d{8}-\d{6}-[a-z0-9-]+\.html$")


@dataclass
class ReportEntry:
    file: str                 # file name inside <case>/reports/
    sha256: str               # as logged when the report was made
    size: int
    created_at: int
    person_id: int | None     # None: the selection report of the marked messages
    person: str
    messages: int
    from_ts: int | None
    to_ts: int | None
    exists: bool
    filters: dict = field(default_factory=dict)


def list_reports(case: Case) -> list[ReportEntry]:
    """Reports as the audit log recorded them, newest first. The log, not the folder, is the authority."""
    found: list[ReportEntry] = []
    for entry in case.audit.entries():
        if entry.get("action") != "report.create":
            continue
        d = entry.get("details") or {}
        name = str(d.get("file", "")).removeprefix("reports/")
        found.append(ReportEntry(
            file=name, sha256=str(d.get("sha256", "")), size=int(d.get("size") or 0), created_at=int(entry.get("ts") or 0),
            person_id=d.get("person_id"), person=str(d.get("person", "")), messages=int(d.get("messages") or 0),
            from_ts=d.get("from_ts"), to_ts=d.get("to_ts"), exists=(case.root / "reports" / name).is_file(),
            filters=d.get("filters") or {}))
    return sorted(found, key=lambda r: r.created_at, reverse=True)


def report_path(case: Case, name: str) -> Path:
    if not REPORT_NAME.fullmatch(name):
        raise ReportError("Érvénytelen jelentésnév.")
    path = case.root / "reports" / name
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_report(case: Case, name: str) -> tuple[bool, str, str]:
    """(matches, logged hash, current hash): does the file on disk still match what the audit log recorded?"""
    logged = next((r.sha256 for r in list_reports(case) if r.file == name), "")
    current = file_sha256(report_path(case, name))
    return bool(logged) and logged == current, logged, current
