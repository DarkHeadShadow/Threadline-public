"""Read-only view of evidence: a folder, a ZIP (nested ZIPs included) or a single file.

Logical paths use '/', and '!/' marks "inside an archive": 'export.zip!/Chat/_chat.txt'.
Nothing here ever opens a file for writing.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from .containers import PasswordRequired, WrongPassword, is_encrypted, open_member, open_split_zip  # noqa: F401

MAX_NESTING = 8
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")


def _zip_member_name(info: zipfile.ZipInfo) -> str:
    """Python decodes non-UTF-8 ZIP names as cp437; Hungarian Windows writes cp852, so re-decode those."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp852")
    except UnicodeError:
        return info.filename


class Evidence:
    """One or more roots (a takeout is often split over several ZIPs) presented as a single file set."""

    def __init__(self, *roots: Path | str, password: str | None = None) -> None:
        if not roots:
            raise ValueError("Evidence needs at least one path.")
        flat = [Path(r) for r in (roots[0] if len(roots) == 1 and isinstance(roots[0], (list, tuple)) else roots)]
        self.roots = flat
        self.password = password
        self.encrypted: set[str] = set()      # logical paths of members that need the password
        self.root = flat[0]
        self._openers: dict[str, Callable[[], BinaryIO]] = {}
        self._index: dict[str, list[str]] | None = None
        self._real: dict[str, Path] = {}      # logical path -> the file on disk, when there is one
        self._spool: Path | None = None       # temp folder holding archive members that were copied out for random access
        for root in flat:
            if root.is_dir():
                for current, _dirs, names in os.walk(root):
                    for name in sorted(names):
                        full = Path(current) / name
                        logical = full.relative_to(root).as_posix()
                        self._add_file(logical, lambda p=full: open(p, "rb"), 0)
                        if logical in self._openers:
                            self._real[logical] = full
            elif root.is_file():
                self._add_file(root.name, lambda r=root: open(r, "rb"), 0)
                if root.name in self._openers:
                    self._real[root.name] = root
            else:
                raise FileNotFoundError(f"Evidence not found: {root}")
        self._attach_split_archives()

    def _attach_split_archives(self) -> None:
        """A split ZIP is a set of files next to each other: <name>.z01 ... plus the last segment (<name>.zip, or Oxygen's <name>.odb).
        The last segment is expanded into its members, read through the whole set."""
        for final in [n for n in list(self._openers) if n.lower().endswith((".odb", ".zip"))]:
            stem = final[:-4]
            first = next((n for n in self._openers if n.lower() == stem.lower() + ".z01"), None)
            if first is None:
                continue
            for member in [m for m in self._openers if m.startswith(final + "!/")]:  # a lone last segment lists nonsense; drop it
                del self._openers[member]
            segments = [first]
            while (nxt := next((n for n in self._openers if n.lower() == f"{stem}.z{len(segments) + 1:02d}".lower()), None)) is not None:
                segments.append(nxt)
            paths = [self.local_path(n) for n in [*segments, final]]
            archive = open_split_zip(paths, self.password)
            for info in archive.infolist():
                if info.is_dir():
                    continue
                logical = f"{final}!/{_zip_member_name(info)}"
                if is_encrypted(info):
                    self.encrypted.add(logical)
                self._openers[logical] = lambda a=archive, i=info: open_member(a, i, self.password)
            self._openers.pop(final, None)
            for segment in segments:
                self._openers.pop(segment, None)

    @property
    def requires_password(self) -> bool:
        """Some members are encrypted and no password was given."""
        return bool(self.encrypted) and self.password is None

    @property
    def label(self) -> str:
        """The evidence paths as the case records them: absolute, so the case finds them wherever the program is started from."""
        return "; ".join(str(r.absolute()) for r in self.roots)

    def _add_file(self, logical: str, opener: Callable[[], BinaryIO], depth: int) -> None:
        if logical.lower().endswith(".zip"):
            if depth >= MAX_NESTING:
                raise ValueError(f"ZIP nesting deeper than {MAX_NESTING}: {logical}")
            try:
                archive = zipfile.ZipFile(opener())
            except zipfile.BadZipFile:
                self._openers[logical] = opener
                return
            for info in archive.infolist():
                if info.is_dir():
                    continue
                member = f"{logical}!/{_zip_member_name(info)}"
                self._add_file(member, lambda a=archive, i=info: a.open(i), depth + 1)
            return
        self._openers[logical] = opener

    @property
    def files(self) -> list[str]:
        return sorted(self._openers)

    def open(self, logical: str) -> BinaryIO:
        return self._openers[logical]()

    def read(self, logical: str) -> bytes:
        with self.open(logical) as handle:
            return handle.read()

    def sha256(self, logical: str) -> str:
        hasher = hashlib.sha256()
        with self.open(logical) as handle:
            while chunk := handle.read(1024 * 1024):
                hasher.update(chunk)
        return hasher.hexdigest()

    def source_sha256(self) -> str | None:
        """Hash of the evidence when every root is a single file; for several files, the hash of their sorted hashes."""
        if not all(r.is_file() for r in self.roots):
            return None
        cached = getattr(self, "_source_sha256", None)
        if cached:
            return cached    # a multi-gigabyte takeout is hashed once, not for the duplicate check and again for the import
        hashes = []
        for root in self.roots:
            hasher = hashlib.sha256()
            with open(root, "rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    hasher.update(chunk)
            hashes.append(hasher.hexdigest())
        self._source_sha256 = hashes[0] if len(hashes) == 1 else hashlib.sha256(",".join(sorted(hashes)).encode()).hexdigest()
        return self._source_sha256

    def resolve(self, reference: str, source_path: str) -> str | None:
        """Pair a path written in an export with a file in the evidence.

        Tries the path relative to the exporting file first, then the longest shared path ending (same archive preferred).
        """
        if self._index is None:
            self._index = self.index_by_name()
        wanted = reference.replace("\\", "/").lstrip("/")
        base = source_path.rsplit("/", 1)[0] if "/" in source_path else ""
        direct = f"{base}/{wanted}" if base else wanted
        if direct in self._openers:
            return direct
        candidates = self._index.get(wanted.rsplit("/", 1)[-1].lower(), [])
        if not candidates:
            return None
        lowered = wanted.lower()

        def score(candidate: str) -> tuple[int, int]:
            low = candidate.lower()
            shared = 0
            while shared < min(len(low), len(lowered)) and low[-1 - shared] == lowered[-1 - shared]:
                shared += 1
            return shared, int(candidate.split("!/")[0] == source_path.split("!/")[0])

        return max(candidates, key=score)

    def local_path(self, logical: str) -> Path:
        """A real file to read with seek(). Files on disk are used as they are; archive members are copied to a temp folder once."""
        if logical in self._real:
            return self._real[logical]
        if self._spool is None:
            self._spool = Path(tempfile.mkdtemp(prefix="threadline-spool-"))
        target = self._spool / f"{len(self._real)}-{hashlib.sha1(logical.encode()).hexdigest()[:12]}"
        if not target.exists():
            with self.open(logical) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
        self._real[logical] = target
        return target

    def close(self) -> None:
        if self._spool is not None:
            shutil.rmtree(self._spool, ignore_errors=True)
            self._spool = None

    def __enter__(self) -> "Evidence":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def index_by_name(self) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for logical in self._openers:
            index.setdefault(logical.rsplit("/", 1)[-1].lower(), []).append(logical)
        return index


def decode_text(data: bytes) -> str:
    """UTF-8 (BOM tolerated), UTF-16 with BOM, else windows-1250 for old Hungarian exports."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1250", errors="replace")

