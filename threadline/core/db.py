"""SQLite connection, PRAGMAs, numbered migrations and the schema-version guard."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

SCHEMA_DIR = Path(__file__).parent / "schema"
_MIGRATION_NAME = re.compile(r"^(\d{4})_[A-Za-z0-9_]+\.sql$")

PRAGMAS = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 3000",
    "PRAGMA synchronous = NORMAL",
)


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer Threadline than this one."""

    def __init__(self, found: int, known: int) -> None:
        super().__init__(
            f"The case database has schema version {found}, but this Threadline only knows up to {known}. "
            "Update Threadline, or open the case read-only."
        )
        self.found = found
        self.known = known


def migrations(directory: Path = SCHEMA_DIR) -> list[tuple[int, Path]]:
    """Numbered migration files in order. Gaps and duplicates are errors."""
    found: list[tuple[int, Path]] = []
    for path in sorted(directory.glob("*.sql")):
        match = _MIGRATION_NAME.match(path.name)
        if not match:
            raise ValueError(f"Migration file name must look like 0001_name.sql: {path.name}")
        found.append((int(match.group(1)), path))
    for expected, (number, path) in enumerate(found, start=1):
        if number != expected:
            raise ValueError(f"Migration numbering is not contiguous at {path.name} (expected {expected:04d}).")
    return found


def latest_version(directory: Path = SCHEMA_DIR) -> int:
    found = migrations(directory)
    return found[-1][0] if found else 0


def _connect(path: Path | str, read_only: bool) -> sqlite3.Connection:
    # check_same_thread=False: a connection is used by exactly one request/job, never concurrently from two
    # threads, but FastAPI's threadpool can enter and exit a sync generator dependency on different worker
    # threads for the same request, which the default thread-affinity check would otherwise reject.
    if read_only:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, isolation_level=None, check_same_thread=False)
    else:
        conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)  # explicit transactions only
    conn.row_factory = sqlite3.Row
    for pragma in PRAGMAS:
        if read_only and "journal_mode" in pragma:
            continue  # changing the journal mode needs write access
        conn.execute(pragma)
    return conn


def user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection, directory: Path = SCHEMA_DIR) -> int:
    """Apply pending migrations, each in its own transaction. Returns the resulting version."""
    available = migrations(directory)
    known = available[-1][0] if available else 0
    current = user_version(conn)
    if current > known:
        raise SchemaTooNewError(current, known)
    pending = [(number, path) for number, path in available if number > current]
    if not pending:
        return current
    # SQLite's documented way to rebuild a table: foreign keys off during the change (else DROP TABLE would run its
    # ON DELETE CASCADE actions), then foreign_key_check before committing. The pragma only works outside a transaction.
    fk_was_on = bool(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for number, path in pending:
            script = path.read_text(encoding="utf-8")
            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in _split_statements(script):
                    conn.execute(statement)
                broken = conn.execute("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise sqlite3.IntegrityError(f"Migration {number} breaks {len(broken)} foreign key(s), e.g. {tuple(broken[0])}.")
                conn.execute(f"PRAGMA user_version = {number}")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
    finally:
        if fk_was_on:
            conn.execute("PRAGMA foreign_keys = ON")
    return user_version(conn)


def _split_statements(script: str) -> list[str]:
    """Split a migration into statements at each ';' that really ends one (trigger bodies stay whole)."""
    statements: list[str] = []
    start = 0
    for index, char in enumerate(script):
        if char != ";":
            continue
        chunk = script[start:index + 1]
        if sqlite3.complete_statement(chunk):
            if _has_code(chunk):
                statements.append(chunk.strip())
            start = index + 1
    if _has_code(script[start:]):
        raise ValueError("Migration ends with an incomplete statement.")
    return statements


def _has_code(text: str) -> bool:
    return any(line.strip() and not line.strip().startswith("--") for line in text.splitlines())


def open_db(path: Path | str, *, read_only: bool = False) -> sqlite3.Connection:
    """Open a case database.

    Read-write: migrates an older database forward, refuses a newer one (SchemaTooNewError).
    Read-only: never writes; a newer schema is still refused because queries could be wrong.
    """
    conn = _connect(path, read_only)
    try:
        if read_only:
            current = user_version(conn)
            known = latest_version()
            if current > known:
                raise SchemaTooNewError(current, known)
        else:
            migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn
