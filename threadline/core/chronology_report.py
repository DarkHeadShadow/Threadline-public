"""The chronology as a report: the events in time order, each with the messages it rests on (full text, provenance).

Written like every other report – into <case>/reports/, its SHA-256 logged as report.create – so it is listed, checked
and handed over the same way. The events are the investigator's statements and are marked as such; the quoted messages
are the evidence.
"""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .case import Case
from .casemeta import read_meta
from .chronology import PRECISIONS, Event, list_events
from .report import CSS, PLATFORM, ReportError, ReportResult, _HashingWriter, _e, _fmt_local, _fmt_utc, _row, _slug

ZONE = ZoneInfo("Europe/Budapest")
MONTHS = ("január", "február", "március", "április", "május", "június", "július", "augusztus", "szeptember", "október", "november", "december")
EXTRA_CSS = """
.event { margin: 18px 0; padding: 10px 14px; border: 1px solid var(--line); border-left: 5px solid var(--accent); border-radius: 6px; break-inside: avoid-page; }
.event h3 { margin: 0 0 2px; font-size: 16px; }
.event .when { font-weight: 700; color: var(--accent); }
.event .cat { display: inline-block; margin-left: 6px; padding: 0 8px; border: 1px solid var(--line); border-radius: 999px; font-size: 11px; color: var(--muted); }
.event .text { white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0; padding: 6px 10px; background: #fff8e6; border: 1px dashed #b07d12; border-radius: 4px; }
.event .tag { display: block; color: #7a5600; font-size: 11px; font-weight: 700; }
.event .msg { margin-left: 0; margin-right: 0; }
"""


def when_text(ts: int, precision: str, end_ts: int | None = None) -> str:
    """The event's time as precisely as it is known."""
    def one(value: int) -> str:
        local = datetime.fromtimestamp(value / 1000, ZONE)
        if precision == "month":
            return f"{local.year}. {MONTHS[local.month - 1]}"
        if precision in ("day", "approx"):
            return f"{local:%Y.%m.%d.}"
        return f"{local:%Y.%m.%d. %H:%M}"
    text = one(ts) + (f" – {one(end_ts)}" if end_ts is not None and end_ts != ts else "")
    return ("kb. " + text) if precision == "approx" else text


def _message_html(db: sqlite3.Connection, message_id: int) -> str:
    r = db.execute(
        """SELECT m.id, m.ts, m.direction, m.sender, m.body, m.conversation, c.platform, s.path AS source_path, s.sha256 AS source_sha256,
                  p.file_path, p.record_id, p.raw_ts, p.raw_tz, p.sha256 AS file_sha256
           FROM message m JOIN conversation c ON c.id = m.conversation_id
           LEFT JOIN provenance p ON p.id = m.provenance_id LEFT JOIN source s ON s.id = p.source_id WHERE m.id = ?""", (message_id,)).fetchone()
    if r is None:
        return f'<p class="bad">#{message_id}: az üzenet nincs az ügyben.</p>'
    atts = db.execute("SELECT name, blob_sha256 FROM attachment WHERE message_id = ? AND name <> 'eredeti.html' ORDER BY id", (message_id,)).fetchall()
    att_html = "".join(f"<div>📎 {_e(a['name'] or 'melléklet')} <span class=\"mono\">{_e(a['blob_sha256'] or 'hiányzik')}</span></div>" for a in atts)
    return (
        f'<div class="msg {_e(r["direction"])} p-{_e(r["platform"])}"><div class="head"><b>{_e(r["sender"] or "—")}</b>'
        f'<span>{_e(_fmt_local(r["ts"]))}</span><span>{_e(_fmt_utc(r["ts"]))}</span><span>{_e(PLATFORM.get(r["platform"], r["platform"]))}</span>'
        f'<span>{_e(r["conversation"] or "")}</span><span>#{r["id"]}</span></div>'
        f'<div class="body">{_e(r["body"] or "")}</div>' + (f'<div class="atts">{att_html}</div>' if att_html else "")
        + f'<details class="prov"><summary>Forrás</summary><table>{_row("Forrás", r["source_path"] or "")}{_row("Forrás SHA-256", r["source_sha256"] or "")}'
          f'{_row("Fájl a forrásban", r["file_path"] or "")}{_row("Rekord-azonosító", r["record_id"] or "")}'
          f'{_row("Eredeti időbélyeg", f"{r["raw_ts"] or ""} {r["raw_tz"] or ""}".strip())}{_row("Fájl SHA-256", r["file_sha256"] or "")}</table></details></div>')


def _event_html(db: sqlite3.Connection, e: Event) -> str:
    persons = ", ".join(p.name for p in e.persons)
    parts = [f'<div class="event" id="e{e.id}"><div class="when">{_e(when_text(e.ts, e.precision, e.end_ts))}'
             + (f'<span class="cat">{_e(e.category)}</span>' if e.category else "") + "</div>",
             f"<h3>{_e(e.title)}</h3>"]
    if persons:
        parts.append(f'<div class="muted">Érintettek: {_e(persons)}</div>')
    if e.body:
        parts.append(f'<div class="text"><span class="tag">Vizsgálói megállapítás</span>{_e(e.body)}</div>')
    if e.messages:
        parts.append(f'<div class="muted stats-note">Alátámasztó üzenetek ({len(e.messages)}):</div>')
        parts += [_message_html(db, m.message_id) for m in e.messages]
    else:
        parts.append('<div class="muted stats-note">Nincs hozzá kötött üzenet.</div>')
    parts.append("</div>")
    return "".join(parts)


def create_chronology_report(case: Case, db: sqlite3.Connection, *, person_id: int | None = None, category: str | None = None,
                             event_ids: list[int] | None = None, actor: str = "user") -> ReportResult:
    events = list_events(db, person_id=person_id, category=category, event_ids=event_ids)
    if not events:
        raise ReportError("Nincs esemény a kronológiában (ezzel a szűréssel).")
    created_at = int(time.time() * 1000)
    stamp = datetime.fromtimestamp(created_at / 1000, ZONE).strftime("%Y%m%d-%H%M%S")
    folder = case.root / "reports"
    folder.mkdir(exist_ok=True)
    target = folder / f"{stamp}-kronologia.html"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{stamp}-kronologia-{n}.html"
    partial = target.with_suffix(".html.partial")
    title_default = case.root.name[:-len(".threadline")] if case.root.name.lower().endswith(".threadline") else case.root.name
    meta = read_meta(db, title_default)
    person = _e(next((p.name for e in events for p in e.persons if p.person_id == person_id), "")) if person_id is not None else ""
    messages = sorted({m.message_id for e in events for m in e.messages})
    audit_state = case.audit.verify()
    filters = "; ".join(x for x in (f"személy: {person}" if person else "", f"kategória: {_e(category)}" if category else "",
                                    f"kiválasztott események: {len(events)}" if event_ids is not None else "") if x)
    try:
        with open(partial, "wb") as handle:
            out = _HashingWriter(handle)
            out.write(
                "<!DOCTYPE html>\n<html lang=\"hu\"><head><meta charset=\"utf-8\">"
                "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
                "<meta name=\"referrer\" content=\"no-referrer\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                f"<meta name=\"generator\" content=\"Threadline\"><title>Kronológia</title><style>{CSS}{EXTRA_CSS}</style></head><body>\n")
            out.write(f"<h1>Kronológia{' – ' + person if person else ''}</h1><p class=\"muted\">Threadline – beszélgetések egy idővonalon. Készült: "
                      f"{_e(_fmt_local(created_at))} (Europe/Budapest) · {_e(_fmt_utc(created_at))}</p>\n")
            out.write("<h2>Összefoglaló</h2><table>")
            out.write(_row("Ügyszám", meta.reference or "— (nincs megadva: Ügyek → Ez az ügy)"))
            out.write(_row("A vizsgálatot készítő", f"{meta.author_name} ({meta.role_label})" if meta.author_name else "— (nincs megadva: Ügyek → Ez az ügy)"))
            out.write(_row("Események", f"{len(events)} · {when_text(events[0].ts, events[0].precision)} – "
                                        f"{when_text(events[-1].end_ts or events[-1].ts, events[-1].precision)}"))
            out.write(_row("Szűrés", filters or "a teljes kronológia"))
            out.write(_row("Alátámasztó üzenetek", f"{len(messages)} különböző üzenet, teljes szöveggel és forrásadatokkal"))
            out.write(_row("Mi a bizonyíték", "Az események megnevezése, időpontja és leírása a vizsgáló megállapítása (sárga keret), nem a bizonyíték része. "
                                    "Az alatta idézett üzenetek a bizonyítékból származnak, változtatás nélkül."))
            out.write(_row("Pontosság", "; ".join(f"{label}" for label in PRECISIONS.values()) + " – az eseménynél jelölve (pl. „kb.”)"))
            out.write(_row("Audit-napló", "ép" if audit_state.ok else f"HIBA: {audit_state.error}"))
            out.write("</table>\n<h2>Áttekintés</h2><table><tr><th>Időpont</th><th>Esemény</th><th>Kategória</th><th>Érintettek</th><th class=\"num\">Üzenet</th></tr>")
            for e in events:
                out.write(f"<tr><td>{_e(when_text(e.ts, e.precision, e.end_ts))}</td><td>{_e(e.title)}</td><td>{_e(e.category)}</td>"
                          f"<td>{_e(', '.join(p.name for p in e.persons))}</td><td class=\"num\">{len(e.messages)}</td></tr>")
            out.write("</table>\n<h2>Események</h2>")
            for e in events:
                out.write(_event_html(db, e))
            out.write('<h2>A jelentés hitelessége</h2><p>A fájl SHA-256 hash-e nem lehet benne a fájlban, ezért az ügy audit-naplójába '
                      'kerül (<code>report.create</code> bejegyzés, ugyanezzel az időponttal).</p></body></html>\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    result = ReportResult(path=target, sha256=out.hasher.hexdigest(), size=out.size, messages=len(messages), attachments=0,
                          attachments_embedded=0, created_at=created_at, person_id=None, person_name="Kronológia")
    case.audit.append("report.create", {
        "file": f"reports/{target.name}", "sha256": result.sha256, "size": result.size, "person_id": None, "person_ids": [],
        "person": "Kronológia" + (f" – {person}" if person else ""), "from_ts": None, "to_ts": None, "messages": len(messages),
        "filters": {"chronology": {"events": [e.id for e in events], "person_id": person_id, "category": category}},
        "audit_chain_ok": audit_state.ok, "author": {"name": meta.author_name, "role": meta.author_role},
        "case": {"reference": meta.reference}}, actor=actor)
    return result
