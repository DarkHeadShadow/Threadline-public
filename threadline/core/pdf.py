"""A report as PDF: printed by the Chromium-based browser already on the machine (Edge on Windows; Chrome, Chromium or
Edge elsewhere), headless, with a throwaway profile, from a private copy of the report – nothing goes over the network
(the report's own Content-Security-Policy forbids any request) and the user's browser profile is never touched.

The PDF is made only from a report that still matches the hash logged when it was made, is written next to it
(<case>/reports/<same name>.pdf), and its SHA-256 goes into the audit log (report.pdf) with the report it was made from.
A PDF is a rendering of the report, not a new report: the HTML stays the authoritative file.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .case import Case
from .report import ReportError, file_sha256, report_path, verify_report

TIMEOUT_S = 300


def find_browser(environ: dict | None = None) -> Path | None:
    """A Chromium-based browser that can print to PDF, or None."""
    env = os.environ if environ is None else environ
    if env.get("THREADLINE_PDF_BROWSER"):
        candidate = Path(env["THREADLINE_PDF_BROWSER"])
        return candidate if candidate.is_file() else None
    candidates: list[Path] = []
    if sys.platform == "win32":
        for base in (env.get("PROGRAMFILES(X86)"), env.get("PROGRAMFILES"), env.get("LOCALAPPDATA")):
            if base:
                candidates += [Path(base) / "Microsoft/Edge/Application/msedge.exe", Path(base) / "Google/Chrome/Application/chrome.exe"]
    elif sys.platform == "darwin":
        candidates += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                       Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                       Path("/Applications/Chromium.app/Contents/MacOS/Chromium")]
    for found in (shutil.which(n) for n in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
                                             "chromium", "chromium-browser", "chrome", "msedge")):
        if found:
            candidates.append(Path(found))
    return next((c for c in candidates if c.is_file()), None)


@dataclass
class PdfResult:
    file: str
    sha256: str
    size: int
    created_at: int


def pdf_name(report: str) -> str:
    return report[: -len(".html")] + ".pdf"


def render_pdf(browser: Path, html: Path, target: Path) -> None:
    """Prints `html` to `target` with the headless browser. Raises ReportError when it does not produce a PDF."""
    work = Path(tempfile.mkdtemp(prefix="threadline-pdf-"))
    try:
        source = work / "jelentes.html"                 # an ASCII path the browser takes as a file URL without trouble
        shutil.copyfile(html, source)
        out = work / "out.pdf"
        command = [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                   "--disable-extensions", "--disable-background-networking", "--disable-sync", "--disable-component-update",
                   f"--user-data-dir={work / 'profile'}", "--no-pdf-header-footer", f"--print-to-pdf={out}", source.as_uri()]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        deadline = time.monotonic() + TIMEOUT_S
        try:
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIMEOUT_S, creationflags=flags, check=False)
        except subprocess.TimeoutExpired:
            raise ReportError(f"A PDF nem készült el {TIMEOUT_S} másodperc alatt.") from None
        # Edge's launcher may return at once and leave the printing to a child process: wait for a complete file.
        if not _wait_complete(out, deadline):
            raise ReportError("A böngésző nem készített PDF-et ebből a jelentésből.")
        partial = target.with_suffix(".pdf.partial")
        shutil.copyfile(out, partial)
        os.replace(partial, target)
    finally:
        for _ in range(60):                             # the browser may hold its profile for a while after printing
            shutil.rmtree(work, ignore_errors=True)
            if not work.exists():
                break
            time.sleep(0.5)


def _wait_complete(out: Path, deadline: float) -> bool:
    """True once `out` is a whole PDF (starts with %PDF-, ends with %%EOF) and has stopped growing."""
    last = -1
    while time.monotonic() < deadline:
        if out.is_file():
            size = out.stat().st_size
            if size == last and size > 0:
                data = out.read_bytes()
                if data[:5] == b"%PDF-" and b"%%EOF" in data[-1024:]:
                    return True
            last = size
        time.sleep(0.3)
    return False


def create_pdf(case: Case, report: str, *, browser: Path | None = None, actor: str = "user") -> PdfResult:
    browser = browser or find_browser()
    if browser is None:
        raise ReportError("PDF-hez Microsoft Edge, Google Chrome vagy Chromium kell a gépen; egyik sem található.")
    try:
        ok, logged, _ = verify_report(case, report)
    except FileNotFoundError:
        raise ReportError(f"A jelentés fájlja hiányzik: {report}") from None
    if not ok:
        raise ReportError("A jelentés nem egyezik a készítéskor rögzített hash-sel; nem készül belőle PDF.")
    source = report_path(case, report)
    target = source.with_name(pdf_name(report))
    render_pdf(browser, source, target)
    digest, size = file_sha256(target), target.stat().st_size
    created_at = int(time.time() * 1000)
    case.audit.append("report.pdf", {"file": f"reports/{target.name}", "sha256": digest, "size": size,
                                     "report": f"reports/{report}", "report_sha256": logged, "renderer": browser.name}, actor)
    return PdfResult(target.name, digest, size, created_at)


def logged_pdfs(case: Case) -> dict[str, dict]:
    """report file name -> its latest PDF as logged: {file, sha256, size, created_at}."""
    out: dict[str, dict] = {}
    for entry in case.audit.entries():
        if entry.get("action") == "report.pdf":
            d = entry.get("details") or {}
            out[str(d.get("report", "")).removeprefix("reports/")] = {
                "file": str(d.get("file", "")).removeprefix("reports/"), "sha256": str(d.get("sha256", "")),
                "size": int(d.get("size") or 0), "created_at": int(entry.get("ts") or 0)}
    return out


def pdf_path(case: Case, report: str) -> Path:
    report_path(case, report)                           # validates the name
    path = case.root / "reports" / pdf_name(report)
    if not path.is_file():
        raise FileNotFoundError(path.name)
    return path


def verify_pdf(case: Case, report: str) -> tuple[bool, str, str]:
    logged = logged_pdfs(case).get(report, {}).get("sha256", "")
    current = file_sha256(pdf_path(case, report))
    return bool(logged) and logged == current, logged, current
