"""Image metadata (EXIF): when and with what the picture was taken, where (GPS), and how that compares to when it was sent.

Read straight from the stored attachment, read-only, with no outside library: JPEG (APP1), PNG (eXIf), WebP (EXIF chunk),
HEIC/HEIF/AVIF (the "Exif" item of the meta box) and TIFF. Only the TIFF structure is interpreted (IFD0, the Exif IFD,
the GPS IFD); every offset is bounds-checked and each IFD read once, so a damaged or crafted file cannot loop or crash it.

Time: "DateTimeOriginal" has no time zone unless the camera also wrote "OffsetTimeOriginal". Without it the time is taken
as Europe/Budapest (the zone the rest of the program shows) and marked as such: a picture taken abroad may then be off by
hours. The GPS time stamp is UTC by definition. Many messengers (Messenger, WhatsApp) strip most of the metadata on sending:
an image without EXIF says nothing about where it came from.
"""

from __future__ import annotations

import sqlite3
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Budapest")
HEAD = 512 * 1024                     # JPEG/PNG/WebP keep the metadata near the start
_TYPES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}

IFD0 = {0x010E: "description", 0x010F: "make", 0x0110: "model", 0x0112: "orientation", 0x0131: "software", 0x0132: "modified",
        0x013B: "artist", 0x8298: "copyright", 0x8769: "_exif", 0x8825: "_gps"}
EXIF = {0x9003: "taken", 0x9004: "digitized", 0x9010: "modified_offset", 0x9011: "taken_offset", 0xA002: "width", 0xA003: "height",
        0xA420: "unique_id", 0xA431: "serial", 0xA433: "lens_make", 0xA434: "lens"}
GPS = {1: "lat_ref", 2: "lat", 3: "lon_ref", 4: "lon", 5: "alt_ref", 6: "alt", 7: "time", 0x1D: "date"}


@dataclass
class ExifData:
    make: str = ""
    model: str = ""
    software: str = ""
    lens: str = ""
    serial: str = ""                  # the camera body's serial number, when written
    unique_id: str = ""
    artist: str = ""
    copyright: str = ""
    description: str = ""
    taken: str = ""                   # as written: "2024:05:12 14:30:05"
    taken_offset: str = ""            # "+02:00" when the camera wrote it
    taken_ts: int | None = None       # ms; with the offset, else read as Europe/Budapest
    taken_zone_known: bool = False
    modified: str = ""
    width: int | None = None
    height: int | None = None
    orientation: int | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    gps_alt: float | None = None
    gps_ts: int | None = None         # ms, UTC

    @property
    def empty(self) -> bool:
        return not (self.make or self.model or self.software or self.taken or self.gps_lat is not None or self.serial
                    or self.artist or self.unique_id or self.modified)


# --- containers -------------------------------------------------------------------------------------------------------

def _jpeg(data: bytes) -> bytes | None:
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return None
        marker = data[at + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            at += 2
            continue
        if marker in (0xD9, 0xDA):                       # end of image / start of scan: no metadata after this
            return None
        length = struct.unpack(">H", data[at + 2:at + 4])[0]
        if marker == 0xE1 and data[at + 4:at + 10] == b"Exif\0\0":
            return data[at + 10:at + 2 + length]
        at += 2 + length
    return None


def _png(data: bytes) -> bytes | None:
    at = 8
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind == b"eXIf":
            return data[at + 8:at + 8 + length]
        if kind == b"IEND":
            return None
        at += 12 + length
    return None


def _webp(data: bytes) -> bytes | None:
    at = 12
    while at + 8 <= len(data):
        kind, length = struct.unpack("<4sI", data[at:at + 8])
        if kind == b"EXIF":
            chunk = data[at + 8:at + 8 + length]
            return chunk[6:] if chunk.startswith(b"Exif\0\0") else chunk
        at += 8 + length + (length & 1)
    return None


def _boxes(data: bytes, start: int, end: int):
    at = start
    while at + 8 <= end:
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        head = 8
        if size == 1:
            if at + 16 > end:
                return
            size, head = struct.unpack(">Q", data[at + 8:at + 16])[0], 16
        elif size == 0:
            size = end - at
        if size < head or at + size > end:
            return
        yield kind, at + head, at + size
        at += size


def _heif(path: Path) -> bytes | None:
    """The Exif item of a HEIC/HEIF/AVIF file: find it in iinf, its place in iloc, read it from the file."""
    with path.open("rb") as f:
        data = f.read(HEAD)
        meta = next(((s, e) for k, s, e in _boxes(data, 0, len(data)) if k == b"meta"), None)
        if meta is None:
            return None
        item, places = None, {}
        for kind, s, e in _boxes(data, meta[0] + 4, meta[1]):           # meta is a full box: 4 bytes version/flags
            if kind == b"iinf":
                version = data[s]
                first = s + 4 + (4 if version else 2)
                for k2, s2, _ in _boxes(data, first, e):
                    if k2 == b"infe" and data[s2] >= 2:
                        id_size = 2 if data[s2] == 2 else 4
                        item_id = int.from_bytes(data[s2 + 4:s2 + 4 + id_size], "big")
                        if data[s2 + 4 + id_size + 2:s2 + 4 + id_size + 6] == b"Exif":
                            item = item_id
            elif kind == b"iloc":
                version = data[s]
                sizes = data[s + 4] << 8 | data[s + 5]
                off_size, len_size, base_size = sizes >> 12, (sizes >> 8) & 15, (sizes >> 4) & 15
                index_size = sizes & 15 if version in (1, 2) else 0
                at = s + 6
                count_size = 2 if version < 2 else 4
                count = int.from_bytes(data[at:at + count_size], "big")
                at += count_size

                def num(n: int) -> int:
                    nonlocal at
                    value = int.from_bytes(data[at:at + n], "big") if n else 0
                    at += n
                    return value
                for _ in range(min(count, 10_000)):
                    item_id = num(2 if version < 2 else 4)
                    if version in (1, 2):
                        num(2)                                            # construction method
                    num(2)                                                # data reference index
                    base = num(base_size)
                    extents = num(2)
                    spans = []
                    for _ in range(min(extents, 1000)):
                        num(index_size)
                        spans.append((base + num(off_size), num(len_size)))
                    places[item_id] = spans
                    if at > e:
                        break
        if item is None or item not in places or not places[item]:
            return None
        offset, length = places[item][0]
        if not 8 <= length <= 4 * 1024 * 1024:
            return None
        f.seek(offset)
        blob = f.read(length)
    skip = int.from_bytes(blob[:4], "big")
    return blob[4 + skip:] if 4 + skip < len(blob) else None


def tiff_block(path: Path) -> bytes | None:
    """The TIFF structure holding the EXIF of an image file, or None."""
    with path.open("rb") as f:
        data = f.read(HEAD)
    if data[:2] == b"\xff\xd8":
        return _jpeg(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _png(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp(data)
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"heim", b"heis", b"avif", b"hevc"):
        return _heif(path)
    if data[:4] in (b"II*\0", b"MM\0*"):
        return data
    return None


# --- TIFF -------------------------------------------------------------------------------------------------------------

def _ifd(t: bytes, offset: int, order: str, names: dict[int, str], seen: set[int]) -> dict[str, object]:
    out: dict[str, object] = {}
    if offset in seen or not 8 <= offset <= len(t) - 2:
        return out
    seen.add(offset)
    count = struct.unpack(order + "H", t[offset:offset + 2])[0]
    for i in range(min(count, 500)):
        at = offset + 2 + i * 12
        if at + 12 > len(t):
            break
        tag, kind, n = struct.unpack(order + "HHI", t[at:at + 8])
        if tag not in names or kind not in _TYPES:
            continue
        size = _TYPES[kind] * n
        if size > 4:
            where = struct.unpack(order + "I", t[at + 8:at + 12])[0]
            if where + size > len(t):
                continue
            raw = t[where:where + size]
        else:
            raw = t[at + 8:at + 8 + size]
        if kind == 2:
            value: object = raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        elif kind == 7:
            value = raw.split(b"\0", 1)[0].decode("ascii", "replace").strip() if tag in (0xA420,) else raw
        elif kind in (3, 4, 9, 1):
            fmt = {1: "B", 3: "H", 4: "I", 9: "i"}[kind]
            values = struct.unpack(order + fmt * n, raw)
            value = values[0] if n == 1 else values
        else:
            fmt = "I" if kind == 5 else "i"
            parts = struct.unpack(order + fmt * (2 * n), raw)
            values = tuple(parts[j] / parts[j + 1] if parts[j + 1] else 0.0 for j in range(0, len(parts), 2))
            value = values[0] if n == 1 else values
        out[names[tag]] = value
    return out


def _degrees(value: object, ref: object, negative: str) -> float | None:
    if not isinstance(value, tuple) or len(value) != 3:
        return None
    d, m, s = value
    result = d + m / 60 + s / 3600
    if not -180 <= result <= 180 or (d, m, s) == (0, 0, 0):
        return None
    return round(-result if str(ref).upper().startswith(negative) else result, 6)


def _time(text: str, offset: str) -> tuple[int | None, bool]:
    try:
        moment = datetime.strptime(text[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None, False
    if moment.year < 1990:
        return None, False
    if offset and len(offset) >= 6 and offset[0] in "+-":
        try:
            hours, minutes = int(offset[1:3]), int(offset[4:6])
            zone = timezone((1 if offset[0] == "+" else -1) * timedelta(hours=hours, minutes=minutes))
            return int(moment.replace(tzinfo=zone).timestamp() * 1000), True
        except ValueError:
            pass
    return int(moment.replace(tzinfo=ZONE).timestamp() * 1000), False


def parse_tiff(t: bytes) -> ExifData | None:
    if len(t) < 8 or t[:2] not in (b"II", b"MM"):
        return None
    order = "<" if t[:2] == b"II" else ">"
    seen: set[int] = set()
    root = _ifd(t, struct.unpack(order + "I", t[4:8])[0], order, IFD0, seen)
    exif = _ifd(t, root["_exif"], order, EXIF, seen) if isinstance(root.get("_exif"), int) else {}
    gps = _ifd(t, root["_gps"], order, GPS, seen) if isinstance(root.get("_gps"), int) else {}
    text = lambda d, k: d.get(k) if isinstance(d.get(k), str) else ""  # noqa: E731
    e = ExifData(make=text(root, "make"), model=text(root, "model"), software=text(root, "software"), artist=text(root, "artist"),
                 copyright=text(root, "copyright"), description=text(root, "description"), modified=text(root, "modified"),
                 lens=" ".join(x for x in (text(exif, "lens_make"), text(exif, "lens")) if x), serial=text(exif, "serial"),
                 unique_id=text(exif, "unique_id"), taken=text(exif, "taken") or text(exif, "digitized"), taken_offset=text(exif, "taken_offset"))
    if e.make and e.model.lower().startswith(e.make.lower()):
        e.make = ""                                                       # "Apple" + "Apple iPhone" → just the model
    for key in ("width", "height"):
        if isinstance(exif.get(key), int):
            setattr(e, key, exif[key])
    if isinstance(root.get("orientation"), int):
        e.orientation = root["orientation"]
    if e.taken:
        e.taken_ts, e.taken_zone_known = _time(e.taken, e.taken_offset)
    e.gps_lat = _degrees(gps.get("lat"), gps.get("lat_ref"), "S")
    e.gps_lon = _degrees(gps.get("lon"), gps.get("lon_ref"), "W")
    if e.gps_lat is None or e.gps_lon is None:
        e.gps_lat = e.gps_lon = None
    elif isinstance(gps.get("alt"), float):
        e.gps_alt = round(-gps["alt"] if gps.get("alt_ref") == 1 or gps.get("alt_ref") == b"\x01" else gps["alt"], 1)
    if e.gps_lat is not None and isinstance(gps.get("date"), str) and isinstance(gps.get("time"), tuple) and len(gps["time"]) == 3:
        try:
            h, m, s = gps["time"]
            day = datetime.strptime(gps["date"], "%Y:%m:%d").replace(tzinfo=timezone.utc)
            e.gps_ts = int((day + timedelta(hours=h, minutes=m, seconds=s)).timestamp() * 1000)
        except (ValueError, OverflowError):
            pass
    return e


def read_exif(path: Path) -> ExifData | None:
    """The metadata of an image file, or None when it has none (or is not an image this module reads)."""
    try:
        block = tiff_block(path)
        found = parse_tiff(block) if block else None
    except (OSError, struct.error, ValueError, IndexError):
        return None
    return found if found is not None and not found.empty else None


# --- the case ---------------------------------------------------------------------------------------------------------

DAY = 86_400_000
LATER_TOLERANCE = 10 * 60_000         # taken after it was sent: more than clock drift


@dataclass
class ImageMeta:
    attachment_id: int
    sha256: str
    name: str
    message_id: int
    ts: int                           # when the message was sent
    direction: str
    sender: str
    platform: str
    conversation: str
    person_id: int | None
    person: str
    exif: ExifData
    delta_ms: int | None              # sent − taken
    flags: list[str]


def _flags(e: ExifData, sent: int, delta: int | None) -> list[str]:
    flags = []
    if e.gps_lat is not None:
        flags.append("gps")
    if delta is not None:
        if delta < -LATER_TOLERANCE - (0 if e.taken_zone_known else 3 * 3_600_000):
            flags.append("later")                                   # "taken" after it was sent: the date was changed or the clock was wrong
        elif delta > 30 * DAY:
            flags.append("old")
    if e.software and not e.make and not e.model:
        flags.append("edited")
    return flags


def scan(db: sqlite3.Connection, blobs_root: Path) -> list[ImageMeta]:
    """Every stored image attachment with metadata, in message order. One file is read once even if sent many times."""
    from .notes import _final_person
    cache: dict[str, ExifData | None] = {}
    people: dict = {}
    found: list[ImageMeta] = []
    for r in db.execute(
            """SELECT a.id, a.blob_sha256, a.name, a.mime, m.id, m.ts, m.direction, COALESCE(m.sender, ''), c.platform,
                      COALESCE(m.conversation, ''), m.person_id
               FROM attachment a JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
               WHERE a.blob_sha256 IS NOT NULL ORDER BY m.ts, m.id, a.id"""):
        sha, name, mime = r[1], r[2] or "", (r[3] or "").lower()
        if not (mime.startswith("image/") or name.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".tif", ".tiff"))):
            continue
        if sha not in cache:
            path = blobs_root / sha[:2] / sha[2:4] / sha
            cache[sha] = read_exif(path) if path.is_file() else None
        e = cache[sha]
        if e is None:
            continue
        if r[10] not in people:
            people[r[10]] = _final_person(db, r[10])
        pid, pname = people[r[10]]
        delta = r[5] - e.taken_ts if e.taken_ts is not None else None
        found.append(ImageMeta(r[0], sha, name, r[4], r[5], r[6], r[7], r[8], r[9], pid, pname, e, delta, _flags(e, r[5], delta)))
    return found
