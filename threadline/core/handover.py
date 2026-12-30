"""Handover package: reports and spreadsheets given to someone else (an authority, a lawyer, an expert) as one ZIP.

The ZIP holds the chosen reports and exports (each checked against the hash the audit log recorded when it was made: a changed
report is never packed), optionally the audit log with its check sheet, a SHA256SUMS.txt of every file in it, and a
printable handover record (who gave what to whom, when, with the hashes). A ZIP cannot hold its own hash, so that goes
into the audit log (handover.create) and is shown to the investigator, with a blank line in the record to copy it to.
The packages are kept in <case>/atadas/.
"""

from __future__ import annotations

import hashlib
import html
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .case import Case
from .overview import audit_export
from .export import export_path, list_exports, verify_export
from .pdf import logged_pdfs, pdf_name, verify_pdf
from .report import _slug, file_sha256, list_reports, report_path, verify_report

ZONE = ZoneInfo("Europe/Budapest")
FOLDER = "atadas"
NAME = re.compile(r"^\d{8}-\d{6}-[a-z0-9-]+(-\d+)?\.zip$")


class HandoverError(ValueError):
    pass


@dataclass
class PackedFile:
    path: str          # inside the ZIP
    sha256: str
    size: int
    what: str


@dataclass
class Handover:
    file: str
    sha256: str
    size: int
    created_at: int
    giver: str
    receiver: str
    reference: str
    files: list[PackedFile] = field(default_factory=list)
    exists: bool = True


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _record(case: Case, when: datetime, giver: str, receiver: str, reference: str, note: str, files: list[PackedFile]) -> str:
    size = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731  (1 234 567: Hungarian thousands)
    rows = "".join(f"<tr><td>{i}</td><td class=\"mono\">{_e(f.path)}</td><td>{_e(f.what)}</td><td class=\"num\">{size(f.size)}</td>"
                   f"<td class=\"mono\">{_e(f.sha256)}</td></tr>" for i, f in enumerate(files, 1))
    return f"""<!DOCTYPE html>
<html lang="hu"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Átadás-átvételi jegyzőkönyv</title>
<style>
body {{ max-width: 960px; margin: 0 auto; padding: 24px; font: 14px/1.5 system-ui, "Segoe UI", sans-serif; color: #1c1e23; }}
h1 {{ font-family: Georgia, serif; font-size: 22px; margin: 0 0 4px; }}
table {{ width: 100%; border-collapse: collapse; margin: 10px 0 16px; font-size: 12.5px; }}
th, td {{ padding: 4px 6px; border: 1px solid #c9ced6; text-align: left; vertical-align: top; }}
th {{ background: #f1f3f6; }}
.mono {{ font-family: ui-monospace, Consolas, monospace; font-size: 11.5px; overflow-wrap: anywhere; }}
.num {{ text-align: right; white-space: nowrap; }}
.facts th {{ width: 230px; }}
.blank {{ display: inline-block; min-width: 520px; border-bottom: 1px solid #555; }}
.sign {{ display: grid; grid-template-columns: 1fr 1fr; gap: 48px; margin-top: 48px; }}
.sign div {{ padding-top: 6px; border-top: 1px solid #555; text-align: center; }}
.muted {{ color: #5b6470; font-size: 12.5px; }}
@media print {{ body {{ padding: 0; }} }}
</style></head><body>
<h1>Átadás-átvételi jegyzőkönyv</h1>
<p class="muted">Threadline – elektronikus bizonyítékok átadása</p>
<table class="facts">
<tr><th>Ügy</th><td>{_e(case.root.name)}</td></tr>
<tr><th>Ügyszám / hivatkozás</th><td>{_e(reference) or '&nbsp;'}</td></tr>
<tr><th>Az átadás időpontja</th><td>{when:%Y.%m.%d. %H:%M:%S} (Europe/Budapest)</td></tr>
<tr><th>Átadó</th><td>{_e(giver) or '&nbsp;'}</td></tr>
<tr><th>Átvevő</th><td>{_e(receiver) or '&nbsp;'}</td></tr>
<tr><th>Megjegyzés</th><td>{_e(note).replace(chr(10), '<br>') or '&nbsp;'}</td></tr>
</table>
<h2 style="font-size:16px">Az átadott fájlok</h2>
<p class="muted">A csomag (ZIP) tartalma ez a jegyzőkönyv, a SHA256SUMS.txt és az alábbi fájlok. Mindegyik SHA-256 hash-e a fájl tartalmából
számolható (Windowsban: <span class="mono">certutil -hashfile &lt;fájl&gt; SHA256</span>); a jelentéseké és a táblázatoké megegyezik a készítésükkor az ügy
audit-naplójába rögzítettel.</p>
<table><tr><th>#</th><th>Fájl a csomagban</th><th>Tartalom</th><th class="num">Bájt</th><th>SHA-256</th></tr>{rows}</table>
<p>A csomag (ZIP) SHA-256 hash-e – a fájl a saját hash-ét nem tartalmazhatja, ezért átadáskor ide kell beírni;
az ügy audit-naplójában (<span class="mono">handover.create</span>) is rögzítve van:</p>
<p><span class="blank">&nbsp;</span></p>
<p>Az átvevő a fájlokat a fenti hash-ekkel egyező tartalommal, sértetlenül átvette.</p>
<div class="sign"><div>Átadó aláírása</div><div>Átvevő aláírása</div></div>
</body></html>
"""


def create_handover(case: Case, reports: list[str], *, exports: list[str] | None = None, include_audit: bool = True, giver: str = "", receiver: str = "",
                    reference: str = "", note: str = "", actor: str = "investigator") -> Handover:
    reports = list(dict.fromkeys(reports))
    exports = list(dict.fromkeys(exports or []))
    if not reports and not exports:
        raise HandoverError("Válassz legalább egy jelentést vagy táblázatot.")
    known = {r.file: r for r in list_reports(case)}
    pdf_made = logged_pdfs(case)
    files: list[PackedFile] = []
    payload: list[tuple[str, bytes]] = []
    for name in reports:
        if name not in known:
            raise HandoverError(f"Ismeretlen jelentés: {name}")
        try:
            ok, logged, current = verify_report(case, name)
        except FileNotFoundError:
            raise HandoverError(f"A jelentés fájlja hiányzik: {name}") from None
        if not ok:
            raise HandoverError(f"A(z) {name} jelentés nem egyezik a készítéskor rögzített hash-sel; nem csomagolható.")
        data = report_path(case, name).read_bytes()
        entry = known[name]
        files.append(PackedFile(f"jelentesek/{name}", current, len(data), f"vizsgálati jelentés: {entry.person}, {entry.messages} üzenet"))
        payload.append((f"jelentesek/{name}", data))
        if name in pdf_made and (case.root / "reports" / pdf_name(name)).is_file():   # its PDF goes along, checked the same way
            ok, _, pdf_sha = verify_pdf(case, name)
            if not ok:
                raise HandoverError(f"A(z) {pdf_name(name)} PDF nem egyezik a készítéskor rögzített hash-sel; nem csomagolható.")
            pdf_data = (case.root / "reports" / pdf_name(name)).read_bytes()
            files.append(PackedFile(f"jelentesek/{pdf_name(name)}", pdf_sha, len(pdf_data), f"a fenti jelentés PDF-változata ({name})"))
            payload.append((f"jelentesek/{pdf_name(name)}", pdf_data))
    sheets = {e.file: e for e in list_exports(case)}
    for name in exports:
        if name not in sheets:
            raise HandoverError(f"Ismeretlen táblázat: {name}")
        try:
            ok, logged, current = verify_export(case, name)
        except FileNotFoundError:
            raise HandoverError(f"A táblázat fájlja hiányzik: {name}") from None
        if not ok:
            raise HandoverError(f"A(z) {name} táblázat nem egyezik a készítéskor rögzített hash-sel; nem csomagolható.")
        data = export_path(case, name).read_bytes()
        entry = sheets[name]
        files.append(PackedFile(f"tablazatok/{name}", current, len(data),
                                f"táblázat ({'Excel' if entry.format == 'xlsx' else 'CSV'}): {entry.title}, {entry.rows} sor"))
        payload.append((f"tablazatok/{name}", data))
    if include_audit:
        zipped, _, facts = audit_export(case.audit, case.root.name)
        with zipfile.ZipFile(io.BytesIO(zipped)) as inner:
            for member, what in (("audit.log", f"az ügy audit-naplója ({facts['entries']} bejegyzés, a lánc ép: {'igen' if facts['ok'] else 'NEM'})"),
                                 ("ELLENORZES.txt", "az audit-napló ellenőrzési jegyzéke")):
                data = inner.read(member)
                files.append(PackedFile(f"audit/{member}", hashlib.sha256(data).hexdigest(), len(data), what))
                payload.append((f"audit/{member}", data))

    now = datetime.now(ZONE)
    record = _record(case, now, giver.strip(), receiver.strip(), reference.strip(), note.strip(), files).encode("utf-8")
    sums = "".join(f"{f.sha256}  {f.path}\n" for f in files)
    sums += f"{hashlib.sha256(record).hexdigest()}  ATADAS-ATVETELI-JEGYZOKONYV.html\n"
    folder = case.root / FOLDER
    folder.mkdir(exist_ok=True)
    base = f"{now:%Y%m%d-%H%M%S}-{_slug(reference or receiver or 'atadas')}"
    target = folder / f"{base}.zip"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{base}-{n}.zip"
    partial = target.with_suffix(".zip.partial")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("ATADAS-ATVETELI-JEGYZOKONYV.html", record)
            z.writestr("SHA256SUMS.txt", sums.encode("utf-8"))
            for path, data in payload:
                z.writestr(path, data)
        partial.replace(target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    result = Handover(file=target.name, sha256=file_sha256(target), size=target.stat().st_size, created_at=int(now.timestamp() * 1000),
                      giver=giver.strip(), receiver=receiver.strip(), reference=reference.strip(), files=files)
    case.audit.append("handover.create", {
        "file": f"{FOLDER}/{target.name}", "sha256": result.sha256, "size": result.size, "giver": result.giver,
        "receiver": result.receiver, "reference": result.reference, "note": note.strip(),
        "files": [{"path": f.path, "sha256": f.sha256, "size": f.size} for f in files]}, actor)
    return result


def list_handovers(case: Case) -> list[Handover]:
    """As the audit log recorded them, newest first."""
    found = []
    for entry in case.audit.entries():
        if entry.get("action") != "handover.create":
            continue
        d = entry.get("details") or {}
        name = str(d.get("file", "")).removeprefix(f"{FOLDER}/")
        found.append(Handover(file=name, sha256=str(d.get("sha256", "")), size=int(d.get("size") or 0), created_at=int(entry.get("ts") or 0),
                              giver=str(d.get("giver", "")), receiver=str(d.get("receiver", "")), reference=str(d.get("reference", "")),
                              files=[PackedFile(f.get("path", ""), f.get("sha256", ""), int(f.get("size") or 0), "") for f in d.get("files", [])],
                              exists=(case.root / FOLDER / name).is_file()))
    return sorted(found, key=lambda h: h.created_at, reverse=True)


def handover_path(case: Case, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise HandoverError("Érvénytelen csomagnév.")
    path = case.root / FOLDER / name
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def verify_handover(case: Case, name: str) -> tuple[bool, str, str]:
    logged = next((h.sha256 for h in list_handovers(case) if h.file == name), "")
    current = file_sha256(handover_path(case, name))
    return bool(logged) and logged == current, logged, current
