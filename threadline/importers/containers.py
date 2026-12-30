"""Forensic container formats that wrap a file system: split ZIPs (WinZip AES encrypted), as written by Oxygen Forensic Detective.

Oxygen's targeted acquisition ("BITAF") ships as a set next to each other:

    <name>.z01      first (data) segment of a split ZIP; starts with the 4-byte split marker PK\\x07\\x08
    <name>.odb      the LAST segment: the central directory and end-of-archive record (disk number 1), despite the odd extension
    <name>.odr      CSV listing of the acquired files (path, size, timestamps, deleted flag)
    <name>.odblist  SQLite index of the extractions, <name>.ocpk the package descriptor

The entries are AES-256 encrypted (ZIP method 99), so the password chosen at export time is required.
Nothing here writes to the evidence; every member is streamed.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import BinaryIO

import pyzipper


class PasswordRequired(RuntimeError):
    """The container is encrypted and no password was given."""


class WrongPassword(RuntimeError):
    """The password does not match the container."""


class ConcatFile(io.RawIOBase):
    """A read-only, seekable view over several files laid end to end. Only ever opens them for reading."""

    def __init__(self, paths: list[Path]) -> None:
        self._files = [open(p, "rb") for p in paths]
        self.sizes = [os.path.getsize(p) for p in paths]
        self.starts = [sum(self.sizes[:i]) for i in range(len(self.sizes))]
        self._size = sum(self.sizes)
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        base = {os.SEEK_SET: 0, os.SEEK_CUR: self._pos, os.SEEK_END: self._size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = self._size - self._pos
        chunks: list[bytes] = []
        while size > 0 and self._pos < self._size:
            index = max(i for i, start in enumerate(self.starts) if start <= self._pos)
            handle = self._files[index]
            handle.seek(self._pos - self.starts[index])
            part = handle.read(min(size, self.sizes[index] - (self._pos - self.starts[index])))
            if not part:
                break
            chunks.append(part)
            self._pos += len(part)
            size -= len(part)
        return b"".join(chunks)

    def readinto(self, buffer) -> int:
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self) -> None:
        for handle in self._files:
            handle.close()
        super().close()


def open_split_zip(segments: list[Path], password: str | None = None) -> pyzipper.AESZipFile:
    """Open a split ZIP given its segments in order (data segments first, the one with the central directory last).

    Python's zipfile assumes a single disk, so header offsets are re-based here: an entry's offset is relative to the start of
    the disk named in its central-directory record.
    """
    if len(segments) > 2:
        # Only the two-segment layout (one data segment + the directory) has been checked against a sample.
        raise NotImplementedError("Split archives with more than one data segment are not supported yet: a sample is needed to verify the layout.")
    joined = ConcatFile(segments)
    archive = pyzipper.AESZipFile(joined)
    last_start = joined.starts[-1]
    for info in archive.infolist():
        raw = info.header_offset - last_start  # zipfile added the start of the directory segment
        info.header_offset = joined.starts[min(info.volume, len(segments) - 1)] + raw
    if password is not None:
        archive.setpassword(password.encode("utf-8"))
    return archive


def is_encrypted(info) -> bool:
    return bool(info.flag_bits & 0x1)


def open_member(archive: pyzipper.AESZipFile, info, password: str | None) -> BinaryIO:
    if is_encrypted(info) and password is None:
        raise PasswordRequired(f"The container is encrypted; a password is needed to read {info.filename}.")
    try:
        return archive.open(info)
    except RuntimeError as error:
        if "password" in str(error).lower():
            raise WrongPassword("The password does not match this container.") from error
        raise
