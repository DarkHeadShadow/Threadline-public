"""A case is one folder: <name>.threadline/ with threadline.db, blobs/ and audit.log."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .audit import AuditLog
from .blobs import BlobStore
from .db import open_db


@dataclass
class Case:
    root: Path
    db: sqlite3.Connection
    blobs: BlobStore
    audit: AuditLog

    def read_connection(self) -> sqlite3.Connection:
        """A fresh read-only connection. SQLite connections are bound to their thread, so each request gets its own."""
        return open_db(self.root / "threadline.db", read_only=True)

    def write_connection(self) -> sqlite3.Connection:
        """A fresh read-write connection for one request (SQLite connections belong to one thread; WAL serialises writers)."""
        return open_db(self.root / "threadline.db")

    def close(self) -> None:
        self.db.close()


def open_case(root: Path | str, *, create: bool = False) -> Case:
    root = Path(root)
    if not root.exists():
        if not create:
            raise FileNotFoundError(f"Case folder does not exist: {root}")
        root.mkdir(parents=True)
    db = open_db(root / "threadline.db")
    case = Case(root=root, db=db, blobs=BlobStore(root / "blobs"), audit=AuditLog(root / "audit.log"))
    if create:
        case.audit.append("case.open", {"path": str(root)})
    return case
