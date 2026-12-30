"""Text in images (OCR): screenshots, photographed documents, bank transfers and chats forwarded as pictures become
searchable.

Two engines, neither bundled:
  * windows   – the recogniser built into Windows 10/11 (Windows.Media.Ocr), driven by ocr_windows.ps1 through Windows
                PowerShell. Nothing to install; the languages are the ones Windows has OCR packs for (Settings → Time &
                language → Language: a language with "optical character recognition").
  * tesseract – the open-source Tesseract, if the user installed it (on the PATH or in its usual Windows folder). Works
                on macOS and Linux too.

Each stored image file is read once (by its SHA-256); the reading is kept in image_text with the engine, its version and
the language, and is searchable through image_text_fts. It is derived data, a lead and not evidence: recognition makes
mistakes (a misread accent, a skipped line), so a hit is a picture to look at, and the picture is what counts.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .media import media_kind

HERE = Path(__file__).resolve().parent
WINDOWS_SCRIPT = HERE / "ocr_windows.ps1"
MIN_SIZE = 4 * 1024             # smaller files are stickers and icons, almost never text worth reading
BATCH = 40                      # images per PowerShell start (a start costs ~0.5 s)
TESSERACT_LANGS = ("hun", "eng")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Engine:
    key: str                    # 'windows' | 'tesseract'
    name: str
    version: str
    languages: list[str]        # what this engine can read here
    default_language: str
    note: str = ""


@dataclass
class Reading:
    sha256: str
    text: str = ""
    error: str = ""
    width: int | None = None
    height: int | None = None


# ---- engines ----------------------------------------------------------------------------------------------------------

def _powershell() -> str | None:
    if os.name != "nt":
        return None
    found = shutil.which("powershell.exe") or shutil.which("powershell")
    if found:
        return found
    candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate) if candidate.exists() else None


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)


def windows_engine() -> Engine | None:
    shell = _powershell()
    if shell is None or not WINDOWS_SCRIPT.exists():
        return None
    try:
        done = _run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(WINDOWS_SCRIPT), "-List"], 30)
        info = json.loads(done.stdout.decode("utf-8", "replace").strip() or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    languages = [str(x) for x in (info.get("languages") or []) if x]
    if not languages:
        return None
    hungarian = next((x for x in languages if x.lower().startswith("hu")), None)
    note = "" if hungarian else ("A Windows magyar szövegfelismerője nincs telepítve: az ékezetes betűk egy részét hibásan olvassa "
                                 "(ő → ö, á → å, í → f). Telepítés: Gépház → Idő és nyelv → Nyelv és régió → magyar → Nyelvi beállítások.")
    return Engine("windows", "Windows beépített szövegfelismerő", f"Windows {platform.version()}", languages,
                  hungarian or languages[0], note)


def _tesseract_path() -> str | None:
    found = shutil.which("tesseract")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidate = Path(base) / ("Programs" if base == os.environ.get("LOCALAPPDATA") else "") / "Tesseract-OCR" / "tesseract.exe"
            if candidate.exists():
                return str(candidate)
    for candidate in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", "/usr/bin/tesseract"):
        if Path(candidate).exists():
            return candidate
    return None


def tesseract_engine() -> Engine | None:
    exe = _tesseract_path()
    if exe is None:
        return None
    try:
        version = _run([exe, "--version"], 30)
        listed = _run([exe, "--list-langs"], 30)
    except (OSError, subprocess.SubprocessError):
        return None
    first = (version.stdout or version.stderr).decode("utf-8", "replace").strip().splitlines()
    langs = [x.strip() for x in listed.stdout.decode("utf-8", "replace").splitlines()[1:] if x.strip() and x.strip() != "osd"]
    if not langs:
        return None
    wanted = [x for x in TESSERACT_LANGS if x in langs]
    default = "+".join(wanted) if wanted else langs[0]
    options = ([default] if "+" in default else []) + langs
    note = "" if "hun" in langs else "A Tesseract magyar nyelvi adata (hun) nincs telepítve."
    return Engine("tesseract", "Tesseract", first[0] if first else "tesseract", options, default, note)


def available_engines() -> list[Engine]:
    """The usable engines, the one that can read Hungarian first (Windows first when both or neither can)."""
    found = [e for e in (windows_engine(), tesseract_engine()) if e is not None]
    return sorted(found, key=lambda e: not any(x.lower().startswith("hu") for x in e.languages))


def read_windows(paths: dict[str, Path], language: str, timeout_per_image: float = 30) -> list[Reading]:
    """Reads the images in one PowerShell run. `paths`: sha256 → file."""
    shell = _powershell()
    if shell is None:
        raise RuntimeError("A Windows szövegfelismerő ezen a gépen nem érhető el.")
    with tempfile.TemporaryDirectory(prefix="threadline-ocr-") as tmp:
        given = Path(tmp) / "in.json"
        out = Path(tmp) / "out.jsonl"
        # the Windows file API takes absolute paths only (a relative one fails every image)
        given.write_text(json.dumps([{"key": k, "path": str(Path(p).resolve())} for k, p in paths.items()]), encoding="utf-8")
        done = _run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(WINDOWS_SCRIPT),
                     "-InFile", str(given), "-OutFile", str(out), "-Language", language], 30 + timeout_per_image * len(paths))
        rows = {}
        if out.exists():
            for line in out.read_text(encoding="utf-8-sig").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                rows[str(row.get("key"))] = row
        if not rows and done.returncode != 0:
            raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[:300] or f"PowerShell kilépési kód: {done.returncode}")
    found = []
    for sha in paths:
        row = rows.get(sha)
        if row is None:
            found.append(Reading(sha, error="nem került feldolgozásra"))
            continue
        found.append(Reading(sha, _clean(str(row.get("text") or "")), _windows_error(str(row.get("error") or "")),
                             int(row.get("width") or 0) or None, int(row.get("height") or 0) or None))
    return found


_WINDOWS_ERRORS = {
    "0x88982F50": "a képformátumhoz nincs olvasó ezen a gépen",       # WINCODEC_ERR_COMPONENTNOTFOUND (e.g. HEIC without its extension)
    "0x88982F60": "sérült vagy nem kép fájl",                          # WINCODEC_ERR_BADHEADER
    "0x88982F61": "sérült vagy nem kép fájl",                          # WINCODEC_ERR_BADIMAGE
}


def _windows_error(message: str) -> str:
    for code, text in _WINDOWS_ERRORS.items():
        if code.lower() in message.lower():
            return f"{text} ({code})"
    return message[:300]


def read_tesseract(paths: dict[str, Path], language: str, timeout_per_image: float = 60) -> list[Reading]:
    exe = _tesseract_path()
    if exe is None:
        raise RuntimeError("A Tesseract nem található.")
    found = []
    for sha, path in paths.items():
        try:
            done = _run([exe, str(path), "stdout", "-l", language], timeout_per_image)
        except subprocess.TimeoutExpired:
            found.append(Reading(sha, error="időtúllépés"))
            continue
        except OSError as error:
            found.append(Reading(sha, error=str(error)[:300]))
            continue
        if done.returncode != 0:
            found.append(Reading(sha, error=done.stderr.decode("utf-8", "replace").strip().splitlines()[-1][:300] if done.stderr else
                                 f"kilépési kód: {done.returncode}"))
        else:
            found.append(Reading(sha, _clean(done.stdout.decode("utf-8", "replace"))))
    return found


def _clean(text: str) -> str:
    """Trims every line and drops the empty ones (Tesseract leaves blank lines and a form feed)."""
    return "\n".join(line.strip() for line in text.replace("\f", "\n").splitlines() if line.strip())


READERS: dict[str, Callable[[dict[str, Path], str], list[Reading]]] = {"windows": read_windows, "tesseract": read_tesseract}


# ---- what to read, storing, searching ---------------------------------------------------------------------------------

def images(db: sqlite3.Connection, *, include_small: bool = False) -> list[str]:
    """The distinct stored image files (sha256), in the order they first appear."""
    out, seen = [], set()
    for sha, name, mime, size in db.execute(
            "SELECT blob_sha256, name, mime, size FROM attachment WHERE blob_sha256 IS NOT NULL ORDER BY id"):
        if sha in seen:
            continue
        seen.add(sha)
        if media_kind(mime or "", name or "", True) != "image" or (not include_small and size is not None and size < MIN_SIZE):
            continue
        out.append(sha)
    return out


def to_read(db: sqlite3.Connection, *, include_small: bool = False, redo: bool = False, retry_errors: bool = True) -> list[str]:
    """The images still to read: every one when `redo`, otherwise those without a reading (and those that failed)."""
    shas = images(db, include_small=include_small)
    if redo:
        return shas
    done = {sha for sha, error in db.execute("SELECT blob_sha256, error FROM image_text") if not (retry_errors and error)}
    return [s for s in shas if s not in done]


# A new machine reading: the machine text is replaced; an investigator's correction stays the text; a 'checked' mark
# stays only if the machine text did not change (see core/textreview.py). Every expression of an SQLite UPDATE sees the
# old row, so the comparisons are with the machine text before this reading.
REVIEW_KEEP = """
    review_status = CASE WHEN review_status = 'checked' AND machine_text <> excluded.machine_text THEN '' ELSE review_status END,
    reviewed_by = CASE WHEN review_status = 'checked' AND machine_text <> excluded.machine_text THEN '' ELSE reviewed_by END,
    reviewed_at = CASE WHEN review_status = 'checked' AND machine_text <> excluded.machine_text THEN NULL ELSE reviewed_at END,
    text = CASE WHEN review_status = 'corrected' THEN text ELSE excluded.machine_text END,
    machine_text = excluded.machine_text"""


def store(db: sqlite3.Connection, engine: Engine, language: str, readings: Iterable[Reading]) -> int:
    now = int(time.time() * 1000)
    rows = [(r.sha256, engine.key, engine.version, language, r.text, r.text, r.error, r.width, r.height, now) for r in readings]
    db.executemany(
        """INSERT INTO image_text(blob_sha256, engine, engine_version, language, text, machine_text, error, width, height, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(blob_sha256) DO UPDATE SET engine = excluded.engine, engine_version = excluded.engine_version,
               language = excluded.language, error = excluded.error, width = excluded.width,
               height = excluded.height, created_at = excluded.created_at, """ + REVIEW_KEEP, rows)
    db.commit()
    return len(rows)


def status(db: sqlite3.Connection, *, include_small: bool = False) -> dict:
    shas = images(db, include_small=include_small)
    known = {sha: (text, error) for sha, text, error in db.execute("SELECT blob_sha256, text, error FROM image_text")}
    read = [known[s] for s in shas if s in known]
    return {
        "images": len(shas),
        "read": sum(1 for t, e in read if not e),
        "with_text": sum(1 for t, e in read if t and not e),
        "errors": sum(1 for t, e in read if e),
        "pending": sum(1 for s in shas if s not in known),
        "engines_used": [dict(r) for r in db.execute(
            "SELECT engine, engine_version, language, COUNT(*) AS images, MAX(created_at) AS last FROM image_text "
            "GROUP BY engine, engine_version, language ORDER BY last DESC")],
    }


@dataclass
class OcrJob:
    engine: str
    language: str
    total: int
    done: int = 0
    with_text: int = 0
    errors: int = 0
    status: str = "running"           # running | done | stopped | error
    error: str = ""
    started_at: int = field(default_factory=lambda: int(time.time() * 1000))
    finished_at: int | None = None
    stop: threading.Event = field(default_factory=threading.Event, repr=False)


def run(db: sqlite3.Connection, blobs, engine: Engine, language: str, shas: list[str], job: OcrJob,
        reader: Callable[[dict[str, Path], str], list[Reading]] | None = None, batch: int = BATCH) -> OcrJob:
    """Reads `shas` in batches, storing each batch as it is done (an interruption loses at most one batch)."""
    reader = reader or READERS[engine.key]
    try:
        for start in range(0, len(shas), batch):
            if job.stop.is_set():
                job.status = "stopped"
                break
            chunk = shas[start:start + batch]
            paths = {s: blobs.path_for(s) for s in chunk}
            missing = [Reading(s, error="a fájl hiányzik a tárolóból") for s, p in paths.items() if not p.exists()]
            present = {s: p for s, p in paths.items() if p.exists()}
            readings = (reader(present, language) if present else []) + missing
            store(db, engine, language, readings)
            job.done += len(readings)
            job.with_text += sum(1 for r in readings if r.text and not r.error)
            job.errors += sum(1 for r in readings if r.error)
        else:
            job.status = "done"
    except Exception as error:  # noqa: BLE001 - reported to the user, the stored batches stay
        job.status = "error"
        job.error = str(error)[:300]
    job.finished_at = int(time.time() * 1000)
    return job
