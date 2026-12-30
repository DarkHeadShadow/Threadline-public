"""The case's own description: reference number, status, description, and who makes the investigation (name, role).

The program is used by investigators and analysts, so the role is one of those two. A case is known by its reference
number (or, without one, by its folder name); the older "title" field is still read but not shown any more.

Stored in the case (case_meta, schema 0014) so it travels with the case folder; every change is logged (case.update)
with the old and the new value. A closed case can always be opened again and worked on: the status only describes it.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import asdict, dataclass

from .audit import AuditLog
from .notes import _transaction

STATUSES = {"active": "Folyamatban", "suspended": "Felfüggesztve", "closed": "Lezárva"}
ROLES = {"investigator": "Vizsgáló", "analyst": "Elemző"}
FIELDS = ("title", "reference", "status", "description", "author_name", "author_role")
LIMITS = {"title": 120, "reference": 80, "description": 2000, "author_name": 120}


class CaseMetaError(ValueError):
    pass


@dataclass
class CaseMeta:
    title: str = ""
    reference: str = ""
    status: str = "active"
    description: str = ""
    author_name: str = ""
    author_role: str = "investigator"

    @property
    def status_label(self) -> str:
        return STATUSES.get(self.status, self.status)

    @property
    def role_label(self) -> str:
        return ROLES.get(self.author_role, self.author_role)

    def as_dict(self) -> dict:
        return {**asdict(self), "status_label": self.status_label, "role_label": self.role_label}


def read_meta(db: sqlite3.Connection, default_title: str = "") -> CaseMeta:
    """The case's description; a case without one (older schema, or never set) gets the defaults."""
    meta = CaseMeta(title=default_title)
    try:
        rows = db.execute("SELECT key, value FROM case_meta").fetchall()
    except sqlite3.OperationalError:
        return meta
    for key, value in rows:
        if key in FIELDS and value is not None:
            setattr(meta, key, value)
    if not meta.title:
        meta.title = default_title
    if meta.author_role not in ROLES:
        meta.author_role = "investigator"
    return meta


def update_meta(db: sqlite3.Connection, audit: AuditLog, changes: dict, actor: str = "investigator",
                default_title: str = "") -> CaseMeta:
    """Sets the given fields; unknown fields are refused, unchanged ones are not logged."""
    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise CaseMetaError(f"Ismeretlen mező: {', '.join(sorted(unknown))}")
    clean: dict[str, str] = {}
    for key, value in changes.items():
        value = " ".join(str(value).split()) if key != "description" else str(value).strip()
        if key in LIMITS and len(value) > LIMITS[key]:
            raise CaseMetaError(f"Túl hosszú ({key}): legfeljebb {LIMITS[key]} karakter.")
        if key == "status" and value not in STATUSES:
            raise CaseMetaError(f"Ismeretlen státusz: {value}")
        if key == "author_role" and value not in ROLES:
            raise CaseMetaError(f"Ismeretlen szerepkör: {value}")
        clean[key] = value
    old = read_meta(db, default_title)
    changed = {k: {"old": getattr(old, k), "new": v} for k, v in clean.items() if getattr(old, k) != v}
    if changed:
        now = int(time.time() * 1000)
        _transaction(db, lambda: db.executemany(
            "INSERT INTO case_meta(key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            [(k, c["new"], now) for k, c in changed.items()]))
        audit.append("case.update", {"changes": changed}, actor)
    return read_meta(db, default_title)
