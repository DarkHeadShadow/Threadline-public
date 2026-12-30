"""A copy of the case's database and audit log, taken before an operation that writes a lot (an import).

The blobs are not copied: they are content-addressed and only ever added, so an import cannot change an existing one.
The copy is a consistent SQLite snapshot (the backup API, WAL included), checked with integrity_check, and the
SHA-256 of both files goes into the audit log.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .case import Case

DB_NAME = "threadline.db"


@dataclass
class BackupResult:
    path: Path
    db_sha256: str
    audit_sha256: str
    size: int
    schema: int
    messages: int


def _sha(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def backup_case(case: Case, reason: str, actor: str = "system") -> BackupResult:
    """Writes <case>.mentes-<time>-<reason>/ next to the case folder and logs it."""
    stamp = datetime.now(ZoneInfo("Europe/Budapest")).strftime("%Y%m%d-%H%M%S")
    target = case.root.parent / f"{case.root.name}.mentes-{stamp}-{reason}"
    n = 1
    while target.exists():
        n += 1
        target = case.root.parent / f"{case.root.name}.mentes-{stamp}-{reason}-{n}"
    target.mkdir(parents=True)
    try:
        source = sqlite3.connect(f"file:{(case.root / DB_NAME).as_posix()}?mode=ro", uri=True)
        copy = sqlite3.connect(target / DB_NAME)
        try:
            source.backup(copy)
            check = copy.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"A mentés épség-ellenőrzése nem sikerült: {check}")
            schema = copy.execute("PRAGMA user_version").fetchone()[0]
            messages = copy.execute("SELECT COUNT(*) FROM message").fetchone()[0]
        finally:
            copy.close()
            source.close()
        audit = case.root / "audit.log"
        if audit.exists():
            shutil.copy2(audit, target / "audit.log")
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    result = BackupResult(path=target, db_sha256=_sha(target / DB_NAME),
                          audit_sha256=_sha(target / "audit.log") if (target / "audit.log").exists() else "",
                          size=sum(f.stat().st_size for f in target.iterdir()), schema=schema, messages=messages)
    case.audit.append("backup.create", {"path": str(target), "reason": reason, "db_sha256": result.db_sha256,
                                        "audit_sha256": result.audit_sha256, "schema": schema, "messages": messages}, actor)
    return result


# --- the backups next to the case: list, check, delete ------------------------------------------------------------

BACKUP_FILES = {DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm", "audit.log"}
OLD_BLOBS = "blobs"     # early hand-made backups copied the blob folder too


class BackupError(ValueError):
    pass


@dataclass
class BackupInfo:
    name: str
    created_at: int             # ms; the database file's time (the folder name says it too, when the app made it)
    size: int
    schema: int | None
    messages: int | None
    audit_entries: int | None
    has_blobs: bool
    unexpected: list[str]       # files that are not part of a backup: such a folder is never deleted
    error: str = ""


def _pattern(case: Case) -> re.Pattern:
    return re.compile(rf"^{re.escape(case.root.name)}\.mentes-[0-9A-Za-z._-]+$")


def _folder(case: Case, name: str) -> Path:
    if not _pattern(case).match(name):
        raise BackupError("Ez nem az ügy biztonsági mentése.")
    folder = case.root.parent / name
    if folder.resolve().parent != case.root.resolve().parent or not folder.is_dir():
        raise BackupError("Nincs ilyen biztonsági mentés.")
    return folder


def _readonly(db_path: Path) -> sqlite3.Connection:
    # immutable: SQLite neither writes nor creates anything next to the copy (no -shm, no -wal)
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True)


def _size(folder: Path) -> int:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def _info(case: Case, folder: Path) -> BackupInfo:
    db_path = folder / DB_NAME
    unexpected = sorted(p.name for p in folder.iterdir() if p.name not in BACKUP_FILES and not (p.name == OLD_BLOBS and p.is_dir()))
    info = BackupInfo(name=folder.name, created_at=int((db_path if db_path.exists() else folder).stat().st_mtime * 1000),
                      size=_size(folder), schema=None, messages=None, audit_entries=None,
                      has_blobs=(folder / OLD_BLOBS).is_dir(), unexpected=unexpected)
    if not db_path.exists():
        info.error = "nincs benne adatbázis"
        return info
    try:
        db = _readonly(db_path)
        try:
            info.schema = db.execute("PRAGMA user_version").fetchone()[0]
            info.messages = db.execute("SELECT COUNT(*) FROM message").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error as error:
        info.error = f"az adatbázis nem olvasható: {error}"
    if (folder / "audit.log").exists():
        from .audit import verify_file
        info.audit_entries = verify_file(folder / "audit.log").entries
    return info


def list_backups(case: Case) -> list[BackupInfo]:
    """The case's backup folders next to it, newest first."""
    pattern = _pattern(case)
    found = [_info(case, p) for p in case.root.parent.iterdir() if p.is_dir() and pattern.match(p.name)]
    return sorted(found, key=lambda b: b.created_at, reverse=True)


@dataclass
class BackupCheck:
    name: str
    ok: bool
    integrity: str
    audit_ok: bool | None
    audit_entries: int | None
    audit_error: str
    db_sha256: str


def check_backup(case: Case, name: str) -> BackupCheck:
    """SQLite integrity_check of the copy and the hash chain of its audit log; nothing is written."""
    from .audit import verify_file
    folder = _folder(case, name)
    db_path = folder / DB_NAME
    if not db_path.exists():
        raise BackupError("A mentésben nincs adatbázis.")
    try:
        db = _readonly(db_path)
        try:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error as error:
        integrity = str(error)
    audit = verify_file(folder / "audit.log") if (folder / "audit.log").exists() else None
    return BackupCheck(name=name, ok=integrity == "ok" and (audit is None or audit.ok), integrity=integrity,
                       audit_ok=audit.ok if audit else None, audit_entries=audit.entries if audit else None,
                       audit_error=audit.error if audit else "", db_sha256=_sha(db_path))


def delete_backup(case: Case, name: str, actor: str = "investigator") -> BackupInfo:
    """Removes one backup folder for good. Only a folder holding backup files and nothing else; logged with its hash."""
    folder = _folder(case, name)
    info = _info(case, folder)
    if info.unexpected:
        raise BackupError(f"A mappában a mentéshez nem tartozó fájl is van ({', '.join(info.unexpected[:3])}); "
                          "ezt a program nem törli. Nézd meg kézzel.")
    db_sha = _sha(folder / DB_NAME) if (folder / DB_NAME).exists() else ""
    shutil.rmtree(folder)
    case.audit.append("backup.delete", {"name": name, "size": info.size, "db_sha256": db_sha, "schema": info.schema,
                                        "messages": info.messages, "had_blobs": info.has_blobs}, actor)
    return info
