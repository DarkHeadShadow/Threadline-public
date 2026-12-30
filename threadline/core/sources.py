"""Checking the evidence again: is every imported source still where it was, and unchanged since the import?

A single-file source (a ZIP, a mailbox, a database) is hashed again the same way the import did (several files: the hash
of their sorted hashes) and compared with the hash recorded then. A folder has no single hash; for it every file the
messages were read from is hashed again and compared with the hash recorded for that file at the import. The evidence
is only read, never written. Each check goes into the audit log (source.verify) with its result.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .audit import AuditLog

STATUS = {"ok": "egyezik", "changed": "MEGVÁLTOZOTT", "missing": "nem található", "partial": "részben ellenőrizhető"}


@dataclass
class SourceCheck:
    source_id: int
    kind: str
    path: str
    status: str                       # ok | changed | missing | partial
    method: str                       # file | files-in-folder
    recorded: str                     # the hash recorded at the import ('' for a folder)
    current: str                      # the hash now ('' when it could not be computed)
    checked_files: int = 0
    changed_files: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    seconds: float = 0.0
    checked_at: int = 0


def _file_hash(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def roots_of(label: str) -> list[Path]:
    """The evidence paths as the import recorded them (several are joined with "; ")."""
    return [Path(p) for p in label.split("; ") if p]


def verify_source(db: sqlite3.Connection, audit: AuditLog, source_id: int, actor: str = "investigator") -> SourceCheck:
    row = db.execute("SELECT id, kind, path, sha256 FROM source WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise ValueError("Nincs ilyen forrás.")
    started = time.monotonic()
    roots = roots_of(row["path"])
    check = SourceCheck(row["id"], row["kind"], row["path"], "ok", "file", row["sha256"] or "", "")
    missing = [str(r) for r in roots if not r.exists()]
    if missing:
        check.status, check.missing_files = "missing", missing
    elif row["sha256"]:
        hashes = [_file_hash(r) for r in roots]
        check.current = hashes[0] if len(hashes) == 1 else hashlib.sha256(",".join(sorted(hashes)).encode()).hexdigest()
        check.checked_files = len(roots)
        if check.current != row["sha256"]:
            check.status = "changed"
    else:
        # a folder: every file a message was read from, against the hash recorded for it at the import
        from ..importers.evidence import Evidence
        check.method = "files-in-folder"
        evidence = Evidence(*roots)
        recorded = db.execute(
            "SELECT DISTINCT file_path, sha256 FROM provenance WHERE source_id = ? AND sha256 IS NOT NULL AND sha256 <> ''", (source_id,)).fetchall()
        for file_path, digest in recorded:
            try:
                now = evidence.sha256(file_path)
            except (KeyError, FileNotFoundError, OSError, ValueError):
                check.missing_files.append(file_path)
                continue
            check.checked_files += 1
            if now != digest:
                check.changed_files.append(file_path)
        if check.changed_files:
            check.status = "changed"
        elif check.missing_files:
            check.status = "partial" if check.checked_files else "missing"
        elif not check.checked_files:
            check.status = "partial"
    check.seconds = round(time.monotonic() - started, 2)
    check.checked_at = int(time.time() * 1000)
    audit.append("source.verify", {k: v for k, v in asdict(check).items() if k not in ("checked_at",)}, actor)
    return check


def last_checks(audit: AuditLog) -> dict[int, dict]:
    """source id -> the latest check as logged."""
    out: dict[int, dict] = {}
    for entry in audit.entries():
        if entry.get("action") == "source.verify":
            d = entry.get("details") or {}
            if isinstance(d.get("source_id"), int):
                out[d["source_id"]] = {**d, "checked_at": int(entry.get("ts") or 0)}
    return out


class RelocateError(ValueError):
    pass


def relocate_source(db: sqlite3.Connection, audit: AuditLog, source_id: int, new_path: str, actor: str = "investigator") -> dict:
    """The evidence was moved or renamed: its new place is accepted only when it is the very same evidence – a file with
    the SHA-256 recorded at the import, or a folder whose files the messages were read from all match their recorded
    hashes. Only the recorded path changes (logged: source.relocate, with the old and the new place)."""
    row = db.execute("SELECT id, kind, path, sha256 FROM source WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise RelocateError("Nincs ilyen forrás.")
    if "; " in row["path"]:
        raise RelocateError("Több fájlból importált forrás helye nem adható meg egyben.")
    target = Path(str(new_path).strip().strip('"'))
    if not target.exists():
        raise RelocateError(f"Nem található: {target}")
    started = time.monotonic()
    if row["sha256"]:
        if not target.is_file():
            raise RelocateError("Ez a forrás egyetlen fájl volt: fájlt válassz, ne mappát.")
        current = _file_hash(target)
        if current != row["sha256"]:
            raise RelocateError("Ez nem ugyanaz a fájl: az ujjlenyomata (SHA-256) eltér az importáláskor rögzítettől.")
        checked = 1
    else:
        if not target.is_dir():
            raise RelocateError("Ez a forrás mappa volt: mappát válassz.")
        from ..importers.evidence import Evidence
        evidence = Evidence(target)
        recorded = db.execute("SELECT DISTINCT file_path, sha256 FROM provenance WHERE source_id = ? AND sha256 IS NOT NULL AND sha256 <> ''",
                              (source_id,)).fetchall()
        if not recorded:
            raise RelocateError("Ehhez a mappához nincs rögzített fájl-ujjlenyomat, így nem igazolható, hogy ugyanaz.")
        bad = []
        for file_path, digest in recorded:
            try:
                if evidence.sha256(file_path) != digest:
                    bad.append(file_path)
            except (KeyError, FileNotFoundError, OSError, ValueError):
                bad.append(file_path)
        if bad:
            raise RelocateError(f"Ez nem ugyanaz a mappa: {len(bad)} fájl hiányzik vagy eltér (pl. {bad[0]}).")
        checked = len(recorded)
    old = row["path"]
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("UPDATE source SET path = ? WHERE id = ?", (str(target), source_id))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    result = {"source_id": source_id, "old_path": old, "new_path": str(target), "sha256": row["sha256"] or "", "checked_files": checked,
              "seconds": round(time.monotonic() - started, 2)}
    audit.append("source.relocate", result, actor)
    return result


def absolutize_paths(db: sqlite3.Connection, audit: AuditLog, base: Path, actor: str = "system") -> list[dict]:
    """Sources recorded with relative paths (imports before paths were made absolute) found from `base` – the folder the
    program reads them from now – get their absolute paths, so they are found from anywhere. Only when every file is there;
    the files themselves are the same ones the program already reads (the same resolution), so nothing is hashed. Logged."""
    changes = []
    for sid, label in db.execute("SELECT id, path FROM source ORDER BY id").fetchall():
        roots = roots_of(label)
        if not roots or all(r.is_absolute() for r in roots):
            continue
        new_roots = [r if r.is_absolute() else (base / r).absolute() for r in roots]
        if not all(r.exists() for r in new_roots):
            continue                                        # left as it is: the investigator can point to it (Új hely)
        changes.append({"source_id": sid, "old_path": label, "new_path": "; ".join(str(r) for r in new_roots)})
    if not changes:
        return []
    db.execute("BEGIN IMMEDIATE")
    try:
        db.executemany("UPDATE source SET path = ? WHERE id = ?", [(c["new_path"], c["source_id"]) for c in changes])
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    audit.append("source.paths", {"base": str(base.absolute()), "changes": changes}, actor)
    return changes
