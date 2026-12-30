"""The cases this computer has opened, and switching to another one from the UI.

The list lives in the user's own folder (%LOCALAPPDATA%\\Threadline\\recent.json), never inside a case. Another case is
only read here: immutably (nothing touched) unless it was left with a -wal file, when a plain read-only connection may add
the -shm index beside it, as opening it would anyway; its data is never changed. Switching
starts a new Threadline process on the chosen case and closes this one: one case per process, always.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .core.casemeta import read_meta, update_meta

MAX_RECENT = 100
DB_NAME = "threadline.db"
SUFFIX = ".threadline"


class CaseError(ValueError):
    pass


@dataclass
class CaseInfo:
    path: str
    name: str
    exists: bool
    current: bool
    opened_at: int
    messages: int | None = None
    schema: int | None = None
    first_ts: int | None = None
    last_ts: int | None = None
    title: str = ""
    reference: str = ""
    status: str = ""
    status_label: str = ""
    author_name: str = ""
    author_role: str = ""
    role_label: str = ""
    error: str = ""


def default_title(folder: Path) -> str:
    """A case without a title is called by its folder name, without the .threadline ending."""
    return folder.name[: -len(SUFFIX)] if folder.name.lower().endswith(SUFFIX) else folder.name


def case_facts(folder: Path) -> dict:
    """Message count, schema and span of a case; read-only (see the module note on -wal)."""
    db_path = folder / DB_NAME
    if not db_path.is_file():
        return {"error": "nincs benne Threadline-adatbázis"}
    try:
        # A case left with a -wal file holds part of its data there, which an immutable read would not see: then a plain
        # read-only connection (it may add the -shm index next to it, as the app itself does); else nothing is touched.
        wal = (folder / f"{DB_NAME}-wal").exists()
        db = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro{'' if wal else '&immutable=1'}", uri=True)
        try:
            schema = db.execute("PRAGMA user_version").fetchone()[0]
            count, first, last = db.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM message").fetchone()
            meta = read_meta(db, default_title(folder))
        finally:
            db.close()
        facts = {"messages": count, "schema": schema, "first_ts": first, "last_ts": last}
        return {**facts, **{k: v for k, v in meta.as_dict().items() if k != "description"}}
    except sqlite3.Error as error:
        return {"error": f"nem olvasható: {error}"}


class CaseDirectory:
    def __init__(self, store: Path, current: Path, switch: Callable[[Path, bool], None] | None = None) -> None:
        self.store = store
        self.current = current.resolve()
        self.switch = switch

    def _load(self) -> list[dict]:
        try:
            items = json.loads(self.store.read_text(encoding="utf-8"))
            return [i for i in items if isinstance(i, dict) and isinstance(i.get("path"), str)]
        except (OSError, ValueError):
            return []

    def remember(self, path: Path) -> None:
        path = path.resolve()
        items = [i for i in self._load() if Path(i["path"]) != path]
        items.insert(0, {"path": str(path), "opened_at": int(time.time() * 1000)})
        self.store.parent.mkdir(parents=True, exist_ok=True)
        self.store.write_text(json.dumps(items[:MAX_RECENT], ensure_ascii=False, indent=1), encoding="utf-8")

    def forget(self, path: str) -> None:
        """Removes a case from the list only; the case folder itself is not touched."""
        folder = Path(path).resolve()
        if folder == self.current:
            raise CaseError("A most nyitott ügy nem vehető le a listáról.")
        items = [i for i in self._load() if Path(i["path"]).resolve() != folder]
        self.store.parent.mkdir(parents=True, exist_ok=True)
        self.store.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

    def create(self, parent: str, name: str, meta: dict) -> Path:
        """Makes a new, empty case with its description (title, reference, the name on the reports …)."""
        from .core.case import open_case
        folder = self.check_create(parent, name)
        case = open_case(folder, create=True)
        try:
            update_meta(case.db, case.audit, {k: v for k, v in meta.items() if v not in (None, "")}, default_title=default_title(folder))
        finally:
            case.close()
        self.remember(folder)
        return folder

    def last(self) -> Path | None:
        """The most recently opened case that still exists."""
        return next((Path(i["path"]) for i in self._load() if (Path(i["path"]) / DB_NAME).is_file()), None)

    def recent(self) -> list[CaseInfo]:
        found = []
        items = self._load()
        if not any(Path(i["path"]) == self.current for i in items):
            items.insert(0, {"path": str(self.current), "opened_at": 0})
        for i in items:
            folder = Path(i["path"])
            info = CaseInfo(path=str(folder), name=folder.name, exists=folder.is_dir(), current=folder == self.current,
                            opened_at=int(i.get("opened_at") or 0))
            if info.exists:
                for key, value in case_facts(folder).items():
                    setattr(info, key, value)
            found.append(info)
        return found

    def check_open(self, path: str) -> Path:
        folder = Path(path.strip().strip('"')).expanduser()
        if not folder.is_absolute():
            raise CaseError("Teljes elérési utat adj meg (pl. D:\\Ügyek\\minta.threadline).")
        if not (folder / DB_NAME).is_file():
            raise CaseError("Ebben a mappában nincs Threadline-ügy (hiányzik a threadline.db).")
        return folder.resolve()

    def check_create(self, parent: str, name: str) -> Path:
        base = Path(parent.strip().strip('"')).expanduser()
        if not base.is_absolute() or not base.is_dir():
            raise CaseError("A szülőmappa nem létezik (teljes elérési utat adj meg).")
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().rstrip(".")
        if not clean:
            raise CaseError("Adj nevet az új ügynek.")
        if not clean.lower().endswith(SUFFIX):
            clean += SUFFIX
        folder = base / clean
        if folder.exists() and any(folder.iterdir()):
            raise CaseError(f"A(z) {folder} mappa már létezik és nem üres; válassz másik nevet.")
        return folder

    def open(self, folder: Path, create: bool = False) -> None:
        if self.switch is None:
            raise CaseError("Ügyváltás csak a program saját ablakából vagy indításából lehetséges.")
        if folder.resolve() == self.current and not create:
            raise CaseError("Ez az ügy van most is nyitva.")
        self.switch(folder, create)


def to_dict(info: CaseInfo) -> dict:
    return asdict(info)
