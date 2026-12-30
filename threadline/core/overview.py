"""The case at a glance: what is in it, who matters most, what the investigator has done so far.

Everything is counted from the database and the audit log at the moment of asking; nothing here is stored.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .audit import AuditLog

ZONE = ZoneInfo("Europe/Budapest")

ACTION_LABELS = {
    "case.open": "Ügy létrehozása",
    "import": "Importálás",
    "import.skipped": "Importálás kihagyva (már betöltött forrás)",
    "backup.create": "Biztonsági mentés",
    "person.merge": "Személyek összevonása",
    "person.split": "Személy szétválasztása",
    "person.move": "Fiók áthelyezése",
    "person.rename": "Átnevezés",
    "person.owner": "Tulajdonos beállítása",
    "person.undo": "Művelet visszavonása",
    "person.identifier.add": "Azonosító hozzáadása",
    "person.identifier.remove": "Azonosító eltávolítása",
    "person.suggestion.dismiss": "Javaslat elvetése",
    "note.create": "Jegyzet írása",
    "note.edit": "Jegyzet módosítása",
    "note.delete": "Jegyzet törlése",
    "message.mark": "Üzenetek megjelölése",
    "message.unmark": "Jelölés levétele",
    "keywords.create": "Kulcsszólista létrehozása",
    "keywords.edit": "Kulcsszólista módosítása",
    "keywords.delete": "Kulcsszólista törlése",
    "report.create": "Jelentés készítése",
    "reactions.backfill": "Reakciók pótlása",
    "members.backfill": "Csoporttagok pótlása",
    "backup.delete": "Biztonsági mentés törlése",
    "audit.export": "Az audit-napló exportja",
    "handover.create": "Átadási csomag készítése",
    "export.create": "Táblázat (export) készítése",
    "report.pdf": "Jelentés PDF-be",
    "source.verify": "Forrás újraellenőrzése",
    "chronology.create": "Kronológia: új esemény",
    "chronology.edit": "Kronológia: esemény módosítása",
    "chronology.delete": "Kronológia: esemény törlése",
    "case.update": "Ügyadatok módosítása",
    "ocr.run": "Szövegfelismerés a képeken",
    "speech.run": "Hangüzenetek átírása",
    "text.review": "Kiolvasott szöveg ellenőrzése",
    "report.draft.create": "Jelentésszerkesztő: új jelentés",
    "report.draft.edit": "Jelentésszerkesztő: fejezetek módosítása",
    "report.draft.delete": "Jelentésszerkesztő: jelentés törlése",
    "report.items.add": "Jelentésszerkesztő: anyag hozzáadása",
    "report.items.remove": "Jelentésszerkesztő: anyag eltávolítása",
    "report.items.edit": "Jelentésszerkesztő: megjegyzés",
    "report.items.order": "Jelentésszerkesztő: sorrend",
    "source.remove": "Forrás eltávolítása az ügyből",
    "source.relocate": "Forrás új helye (ujjlenyomattal igazolva)",
    "source.paths": "Forrásútvonalak abszolúttá alakítva",
}


@dataclass
class SourceInfo:
    id: int
    kind: str
    path: str
    imported_at: int
    messages: int


@dataclass
class Contact:
    id: int
    name: str
    messages: int
    first_ts: int | None
    last_ts: int | None


@dataclass
class Activity:
    ts: int
    action: str
    label: str
    summary: str
    actor: str


@dataclass
class Overview:
    messages: int
    first_ts: int | None
    last_ts: int | None
    persons: int
    owners: list[str]
    platforms: dict[str, int]
    sources: list[SourceInfo]
    attachments: int
    attachments_missing: int
    calls: int
    marks: int
    notes: int
    keyword_lists: int
    reports: int
    audit_ok: bool
    audit_entries: int
    audit_error: str
    top: list[Contact] = field(default_factory=list)
    months: list[dict] = field(default_factory=list)       # [{"month": "2025-03", "messages": n}], every month in the range
    recent: list[Activity] = field(default_factory=list)
    progress: list[dict] = field(default_factory=list)     # where the investigation stands, step by step (see progress())


def _summary(action: str, d: dict) -> str:
    """One short line of the entry's details, for people; the audit log itself stays the full record."""
    if action == "import":
        parts = [str(d.get("importer") or d.get("kind") or ""), str(d.get("path") or d.get("evidence") or "")]
        if d.get("messages") is not None:
            parts.append(f"{d['messages']} üzenet")
        return " · ".join(p for p in parts if p)
    if action == "report.create":
        return f"{d.get('person', '')} · {d.get('messages', '')} üzenet"
    if action in ("message.mark", "message.unmark"):
        return f"{d.get('count', len(d.get('messages', [])))} üzenet"
    if action.startswith("keywords."):
        return f"„{d.get('name', '')}” · {len(d.get('terms', []))} kifejezés"
    if action == "handover.create":
        return f"{d.get('receiver') or '—'} · {len(d.get('files', []))} fájl" + (f" · {d['reference']}" if d.get("reference") else "")
    if action == "backup.create":
        return str(d.get("path", ""))
    if action == "person.rename":
        return f"→ {d.get('name', '')}"
    if action == "ocr.run":
        state = {"done": "kész", "stopped": "megállítva", "error": "hiba"}.get(str(d.get("status")), str(d.get("status", "")))
        return (f"{d.get('engine', '')} ({d.get('language', '')}) · {d.get('images', 0)} kép, {d.get('with_text', 0)} szöveggel"
                f"{', ' + str(d.get('errors')) + ' hibás' if d.get('errors') else ''} · {state}")
    if action == "text.review":
        what = {"image": "kép szövege", "audio": "hangüzenet átirata"}.get(d.get("kind"), "")
        how = {"check": "ellenőrizve, helyes", "correct": "javítva", "revert": "visszaállítva a gépire"}.get(d.get("action"), d.get("action", ""))
        return f"{what}: {how}"
    if action == "members.backfill":
        return f"{d.get('members_added', 0)} tag, {d.get('conversations', 0)} beszélgetés · {d.get('path', '')}"
    if action == "speech.run":
        state = {"done": "kész", "stopped": "megállítva", "error": "hiba"}.get(str(d.get("status")), str(d.get("status", "")))
        minutes = round(int(d.get("seconds") or 0) / 60)
        return (f"{d.get('model', '')} ({d.get('language', '')}) · {d.get('recordings', 0)} felvétel, {minutes} perc, "
                f"{d.get('with_text', 0)} beszéddel{', ' + str(d.get('errors')) + ' hibás' if d.get('errors') else ''} · {state}")
    if action == "source.verify":
        from .sources import STATUS
        return f"#{d.get('source_id', '')} {d.get('kind', '')} · {STATUS.get(str(d.get('status')), d.get('status', ''))}"
    if action == "report.pdf":
        return str(d.get("file", "")).removeprefix("reports/")
    if action == "export.create":
        return f"{d.get('title', '')} · {d.get('rows', '')} sor · {str(d.get('format', '')).upper()}"
    if action.startswith("chronology."):
        return f"#{d.get('event', '')} {d.get('title', '')}".strip()
    if action.startswith("note."):
        return f"#{d.get('note', '')}"
    return ""


def _item(label: str, value: str, section: str, state: str = "info", hint: str = "") -> dict:
    """One line of a step. state: done (finished), todo (not started), warn (started or waiting for a decision), info (a count)."""
    return {"label": label, "value": value, "section": section, "state": state, "hint": hint}


def _num(n: int) -> str:
    return f"{n:,}".replace(",", "\u00a0")


def _date(ts: int | None) -> str:
    return datetime.fromtimestamp(ts / 1000, ZONE).strftime("%Y. %m. %d.") if ts else ""


def _step(key: str, title: str, section: str, items: list[dict], state: str | None = None) -> dict:
    """A step's state from its items unless given: done when every task item is done, todo when none is, else partial."""
    if state is None:
        tasks = [i["state"] for i in items if i["state"] != "info"]
        state = ("info" if not tasks else "done" if all(t == "done" for t in tasks)
                 else "todo" if all(t == "todo" for t in tasks) else "partial")
    return {"key": key, "title": title, "section": section, "state": state, "items": items}


def _share(done: int, total: int) -> str:
    return "done" if done == total else "todo" if done == 0 else "warn"


def _last_backup(case_root: Path | None) -> int | None:
    """When the newest backup folder next to the case was written (its database file), without opening any of them."""
    if case_root is None or not case_root.parent.is_dir():
        return None
    times = [int((f / 'threadline.db').stat().st_mtime * 1000) for f in case_root.parent.glob(f'{case_root.name}.mentes-*')
             if (f / 'threadline.db').is_file()]
    return max(times, default=None)


def progress(db: sqlite3.Connection, entries: list[dict], audit_ok: bool, case_root: Path | None = None) -> list[dict]:
    """The steps of an investigation as the menu groups them (1. Beolvasás … 7. Jelentés, átadás, Hitelesség), each with
    what the case shows of it: what is done, what is still waiting, and plain counts where nothing can be "done" (the
    analysis views). Only facts from the database and the audit log: the program does not know what was looked at."""
    from . import ocr, speech
    from .identity import suggestions

    scalar = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    last: dict[str, int] = {}
    count: dict[str, int] = {}
    for e in entries:
        action = e.get("action", "")
        last[action] = e.get("ts", 0)
        count[action] = count.get(action, 0) + 1
    steps = []

    sources = scalar("SELECT COUNT(*) FROM source")
    missing = scalar("SELECT COUNT(*) FROM attachment WHERE name <> 'eredeti.html' AND blob_sha256 IS NULL")
    verified = last.get("source.verify")
    items = [_item("Forrás", _num(sources), "import", "done" if sources else "todo"),
             _item("Források ellenőrzése", f"utoljára {_date(verified)}" if verified else "még nem volt", "sources", "info",
                   "Egyeznek-e a forrásfájlok az importáláskori ujjlenyomattal")]
    if missing:
        items.append(_item("Hiányzó melléklet", _num(missing), "sources", "info", "Ezeket a fájlokat az export csak megemlíti, nincsenek benne"))
    steps.append(_step("ingest", "1. Beolvasás", "import", items))

    items = []
    o = ocr.status(db)
    if o["images"]:
        read = o["images"] - o["pending"]
        items.append(_item("Szöveg a képeken", f"{_num(read)} / {_num(o['images'])} kép", "ocr", _share(read, o["images"]),
                           f"{_num(o['pending'])} kép vár" if o["pending"] else ""))
    v = speech.status(db)
    if v["recordings"]:
        done = v["recordings"] - v["pending"]
        items.append(_item("Hangüzenetek átirata", f"{_num(done)} / {_num(v['recordings'])} felvétel", "speech", _share(done, v["recordings"]),
                           f"{_num(v['pending'])} felvétel vár" if v["pending"] else ""))
    w = speech.status(db, include_video=True)
    videos, videos_pending = w["recordings"] - v["recordings"], w["pending"] - v["pending"]
    if videos:
        items.append(_item("Videók hangja", f"{_num(videos - videos_pending)} / {_num(videos)} videó", "speech", "info",
                           "Nem kötelező: a Hangüzenetek átirata oldalon a „videók hangja is” kapcsolóval indítható"))
    if not items:
        items.append(_item("Kép vagy hangfelvétel", "nincs", "ocr", "info"))
    steps.append(_step("process", "2. Feldolgozás", "ocr", items))

    owners = scalar("SELECT COUNT(*) FROM person WHERE is_owner = 1 AND merged_into IS NULL")
    waiting = len(suggestions(db))
    steps.append(_step("persons", "3. Személyek", "persons", [
        _item("Tulajdonos", "beállítva" if owners else "nincs felismerve", "settings", "done" if owners else "todo",
              "" if owners else "Ettől függ, melyik üzenet küldött és melyik kapott"),
        _item("Összevonási javaslat", f"{_num(waiting)} vár döntésre" if waiting else "nincs függőben", "suggestions",
              "warn" if waiting else "done", "Elfogadni vagy elvetni a javaslatok oldalon lehet" if waiting else ""),
        _item("Összevonás eddig", _num(count.get("person.merge", 0)), "operations", "info"),
    ]))

    calls = scalar("SELECT COUNT(*) FROM message WHERE kind = 'call'")
    items = [_item("Személy", _num(scalar("SELECT COUNT(*) FROM person WHERE merged_into IS NULL AND is_owner = 0")), "network", "info")]
    if calls:
        items.append(_item("Hívás", _num(calls), "calls", "info"))
    steps.append(_step("map", "4. Feltérképezés", "network", items))

    steps.append(_step("review", "5. Átvizsgálás", "timeline", [
        _item("Kulcsszólista", _num(scalar("SELECT COUNT(*) FROM keyword_list")), "keywords", "info"),
        _item("Táblázatos export", _num(count.get("export.create", 0)), "reports", "info"),
    ]))

    from .textreview import unchecked_in_marked
    marks = scalar("SELECT COUNT(*) FROM message_mark")
    unchecked = unchecked_in_marked(db)
    notes = scalar("SELECT COUNT(*) FROM note WHERE deleted_at IS NULL")
    events = scalar("SELECT COUNT(*) FROM chronology_event WHERE deleted_at IS NULL")
    steps.append(_step("assess", "6. Értékelés", "marks", [
        _item("Megjelölt üzenet", _num(marks), "marks", "info"),
        *([_item("Ellenőrizetlen gépi szöveg", f"{_num(unchecked)} megjelölt üzenetben", "review", "warn",
                 "Kép szövege vagy hangüzenet átirata, amelyet még senki nem vetett össze a fájllal")] if unchecked else []),
        _item("Jegyzet", _num(notes), "notes", "info"),
        _item("Kronológia-esemény", _num(events), "chronology", "info"),
    ], state="partial" if marks + notes + events else "todo"))

    reports = count.get("report.create", 0) + count.get("report.pdf", 0)
    packages = count.get("handover.create", 0)
    steps.append(_step("report", "7. Jelentés, átadás", "reports", [
        _item("Jelentés", _num(reports), "reports", "info"),
        _item("Átadási csomag", _num(packages) + (f" · utoljára {_date(last.get('handover.create'))}" if packages else ""), "reports", "info"),
    ], state="done" if packages else "partial" if reports else "todo"))

    backup = _last_backup(case_root) or last.get("backup.create")
    steps.append(_step("integrity", "Hitelesség", "audit", [
        _item("Audit-napló lánca", "ép" if audit_ok else "SÉRÜLT", "audit", "done" if audit_ok else "warn",
              "" if audit_ok else "A részletek és a hiba helye az Audit oldalon"),
        _item("Biztonsági mentés", f"utoljára {_date(backup)}" if backup else "még nem volt", "settings", "done" if backup else "warn",
              "Importálás előtt magától készül; kézzel a Beállítások oldalon"),
    ], state=None if audit_ok and backup else "warn"))
    return steps


def case_overview(db: sqlite3.Connection, audit: AuditLog, top: int = 8, recent: int = 10, case_root: Path | None = None) -> Overview:
    scalar = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    total, first, last = db.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM message").fetchone()
    platforms = {r[0]: r[1] for r in db.execute(
        "SELECT c.platform, COUNT(*) FROM message m JOIN conversation c ON c.id = m.conversation_id GROUP BY c.platform ORDER BY 2 DESC")}
    per_source = {r[0]: r[1] for r in db.execute(
        "SELECT p.source_id, COUNT(*) FROM message m JOIN provenance p ON p.id = m.provenance_id GROUP BY p.source_id")}
    sources = [SourceInfo(id=r[0], kind=r[1], path=r[2], imported_at=r[3], messages=per_source.get(r[0], 0)) for r in db.execute(
        "SELECT id, kind, path, imported_at FROM source ORDER BY imported_at, id")]
    # a person's messages: their own, plus the mails they are on (each message once: mp.person_id <> m.person_id)
    counts: dict[int, list] = {}
    for pid, n, lo, hi in db.execute(
            """SELECT person_id, COUNT(*), MIN(ts), MAX(ts) FROM message WHERE person_id IS NOT NULL GROUP BY person_id
               UNION ALL
               SELECT mp.person_id, COUNT(*), MIN(m.ts), MAX(m.ts) FROM message_participant mp JOIN message m ON m.id = mp.message_id
               WHERE m.person_id IS NULL OR m.person_id <> mp.person_id GROUP BY mp.person_id"""):
        c = counts.setdefault(pid, [0, lo, hi])
        c[0] += n
        c[1], c[2] = min(c[1], lo), max(c[2], hi)
    people = {r[0]: r[1] for r in db.execute("SELECT id, name FROM person WHERE merged_into IS NULL AND is_owner = 0")}
    contacts = sorted((Contact(id=pid, name=people[pid], messages=c[0], first_ts=c[1], last_ts=c[2]) for pid, c in counts.items() if pid in people),
                      key=lambda x: (-x.messages, x.name))[:top]

    # counted per UTC hour in SQL, then each hour placed in its Budapest month: the offset is always whole hours
    per_month: dict[str, int] = {}
    for hour, n in db.execute("SELECT ts / 3600000, COUNT(*) FROM message GROUP BY 1"):
        key = datetime.fromtimestamp(hour * 3600, ZONE).strftime("%Y-%m")
        per_month[key] = per_month.get(key, 0) + n
    months: list[dict] = []
    if per_month:
        year, month = map(int, min(per_month).split("-"))
        end = tuple(map(int, max(per_month).split("-")))
        while (year, month) <= end:
            key = f"{year:04d}-{month:02d}"
            months.append({"month": key, "messages": per_month.get(key, 0)})
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    entries = list(audit.entries())
    state = audit.verify()
    activity = [Activity(ts=e.get("ts", 0), action=e.get("action", ""), label=ACTION_LABELS.get(e.get("action", ""), e.get("action", "")),
                         summary=_summary(e.get("action", ""), e.get("details") or {}), actor=e.get("actor", ""))
                for e in reversed(entries[-recent:])]
    return Overview(
        messages=total, first_ts=first, last_ts=last,
        persons=scalar("SELECT COUNT(*) FROM person WHERE merged_into IS NULL AND is_owner = 0"),
        owners=[r[0] for r in db.execute("SELECT name FROM person WHERE is_owner = 1 AND merged_into IS NULL ORDER BY name")],
        platforms=platforms, sources=sources,
        attachments=scalar("SELECT COUNT(*) FROM attachment WHERE name <> 'eredeti.html'"),
        attachments_missing=scalar("SELECT COUNT(*) FROM attachment WHERE name <> 'eredeti.html' AND blob_sha256 IS NULL"),
        calls=scalar("SELECT COUNT(*) FROM message WHERE kind = 'call'"),
        marks=scalar("SELECT COUNT(*) FROM message_mark"),
        notes=scalar("SELECT COUNT(*) FROM note WHERE deleted_at IS NULL"),
        keyword_lists=scalar("SELECT COUNT(*) FROM keyword_list"),
        reports=sum(1 for e in entries if e.get("action") == "report.create"),
        audit_ok=state.ok, audit_entries=state.entries, audit_error=state.error,
        top=contacts, months=months, recent=activity, progress=progress(db, entries, state.ok, case_root))


# --- the audit log, browsable ------------------------------------------------------------------------------------

@dataclass
class AuditItem:
    number: int          # 1-based position in the log
    ts: int
    actor: str
    action: str
    label: str
    summary: str
    details: dict
    prev: str
    hash: str


@dataclass
class AuditPage:
    total: int
    filtered: int
    actions: dict[str, int]          # every action in the log with its count (for the filter)
    labels: dict[str, str]
    items: list[AuditItem]


def _fold(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def audit_page(audit: AuditLog, *, action: str | None = None, from_ts: int | None = None, to_ts: int | None = None,
               q: str = "", offset: int = 0, limit: int = 100) -> AuditPage:
    """The log's entries, newest first, filtered by action, time (UTC ms, to exclusive) and words (in the label,
    summary, actor or details; accents and case do not matter, every word must occur)."""
    import json
    entries = list(audit.entries())
    counts: dict[str, int] = {}
    for e in entries:
        counts[e.get("action", "")] = counts.get(e.get("action", ""), 0) + 1
    words = _fold(q).split()
    shown: list[AuditItem] = []
    for number in range(len(entries), 0, -1):
        e = entries[number - 1]
        act, ts = e.get("action", ""), e.get("ts", 0)
        if (action and act != action) or (from_ts is not None and ts < from_ts) or (to_ts is not None and ts >= to_ts):
            continue
        details = e.get("details") or {}
        item = AuditItem(number=number, ts=ts, actor=e.get("actor", ""), action=act, label=ACTION_LABELS.get(act, act),
                         summary=_summary(act, details), details=details, prev=e.get("prev", ""), hash=e.get("hash", ""))
        if words:
            haystack = _fold(" ".join((item.label, item.summary, item.actor, act, json.dumps(details, ensure_ascii=False))))
            if not all(w in haystack for w in words):
                continue
        shown.append(item)
    return AuditPage(total=len(entries), filtered=len(shown), actions=counts,
                     labels={a: ACTION_LABELS.get(a, a) for a in counts}, items=shown[offset:offset + limit])


def audit_export(audit: AuditLog, case_name: str) -> tuple[bytes, str, dict]:
    """A ZIP of the log exactly as it is, and a check sheet (its SHA-256, entry count, chain head, verification)."""
    import hashlib
    import io
    import zipfile
    from .audit import verify_file
    raw = Path(audit.path).read_bytes()
    state = verify_file(audit.path)
    digest = hashlib.sha256(raw).hexdigest()
    now = datetime.now(ZONE)
    sheet = "\n".join([
        "Threadline – az audit-napló exportja", "",
        f"Ügy: {case_name}",
        f"Exportálva: {now:%Y.%m.%d. %H:%M:%S} (Europe/Budapest)",
        "Fájl: audit.log (változatlan másolat, soronként egy JSON-bejegyzés)",
        f"Méret: {len(raw)} bájt",
        f"SHA-256: {digest}",
        f"Bejegyzések: {state.entries}",
        f"A lánc utolsó hash-e: {state.last_hash}",
        f"A hash-lánc ellenőrzése: {'ép' if state.ok else 'SÉRÜLT – ' + state.error}", "",
        "Ellenőrzés: minden bejegyzés \"hash\" mezője = SHA-256(az előző bejegyzés hash-e + a bejegyzés {ts, actor, action, details}",
        "részének kanonikus JSON-ja (kulcsok ábécérendben, szóköz nélkül, UTF-8)); az első bejegyzés előzője 64 darab \"0\".",
        "A fájl SHA-256-ja a Windowsban: certutil -hashfile audit.log SHA256", "",
    ])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("audit.log", raw)
        z.writestr("ELLENORZES.txt", sheet.encode("utf-8"))
    name = f"audit-{case_name}-{now:%Y%m%d-%H%M%S}.zip"
    return buffer.getvalue(), name, {"sha256": digest, "entries": state.entries, "last_hash": state.last_hash, "ok": state.ok}
