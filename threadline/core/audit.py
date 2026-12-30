"""Append-only audit log: one JSON object per line, hash-chained so any edit or removal is detectable."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

GENESIS = "0" * 64


def _digest(previous: str, body: dict[str, Any]) -> str:
    payload = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((previous + payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    entries: int
    error: str = ""
    bad_entry: int | None = None     # 1-based number of the first entry that breaks the chain
    last_hash: str = ""              # the chain's head: whoever holds it can tell whether entries were cut off the end


class AuditLog:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def _last_hash(self) -> str:
        last = GENESIS
        for entry in self.entries():
            last = entry["hash"]
        return last

    def append(self, action: str, details: dict[str, Any] | None = None, actor: str = "system") -> dict[str, Any]:
        with self._lock:
            body = {
                "ts": int(time.time() * 1000),
                "actor": actor,
                "action": action,
                "details": details or {},
            }
            previous = self._last_hash()
            entry = {**body, "prev": previous, "hash": _digest(previous, body)}
            line = json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
            # O_APPEND: the OS positions every write at the end, so the file is only ever extended.
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
            try:
                os.write(fd, line.encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
            return entry

    def entries(self) -> Iterator[dict[str, Any]]:
        with open(self.path, "r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)

    def verify(self) -> VerifyResult:
        return verify_file(self.path)


def verify_file(path: Path | str) -> VerifyResult:
    """Checks a log's hash chain without opening it for writing (e.g. the copy inside a backup)."""
    previous = GENESIS
    count = 0
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                entry = json.loads(line)
                body = {key: entry[key] for key in ("ts", "actor", "action", "details")}
                if entry["prev"] != previous:
                    return VerifyResult(False, count, f"Chain broken at entry {count + 1}: previous hash does not match.", count + 1, previous)
                if entry["hash"] != _digest(previous, body):
                    return VerifyResult(False, count, f"Entry {count + 1} was modified.", count + 1, previous)
                previous = entry["hash"]
                count += 1
    except (json.JSONDecodeError, KeyError) as error:
        return VerifyResult(False, count, f"Entry {count + 1} is unreadable: {error}", count + 1, previous)
    return VerifyResult(True, count, last_hash=previous)
