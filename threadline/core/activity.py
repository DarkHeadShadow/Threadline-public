"""When people write: the messages counted by weekday and hour (Europe/Budapest), for the whole case or a person.

A 7 × 24 grid (Monday first, hours 0–23) plus a few plain facts read from it: the busiest hour and day, the share of the
night (0–6 h) and of the weekend. Comparing people's grids shows whose rhythm differs, or when one person's rhythm
changed (with a period filter). Calls are left out (they are not written messages); system lines too.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Budapest")
DAYS = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")


@dataclass
class Activity:
    grid: list[list[int]] = field(default_factory=lambda: [[0] * 24 for _ in range(7)])
    total: int = 0
    first_ts: int | None = None
    last_ts: int | None = None
    peak_day: int | None = None            # 0 = Monday
    peak_hour: int | None = None
    peak_cell: tuple[int, int] | None = None
    night_share: float = 0.0               # 0–6 h
    weekend_share: float = 0.0


def activity(db: sqlite3.Connection, where: str = "", args: list | None = None) -> Activity:
    """Counts the messages matching `where` (SQL over m = message) into the weekday × hour grid."""
    out = Activity()
    clause = f"AND {where}" if where else ""
    offsets: dict[int, int] = {}           # local offset per hour bucket, computed once per hour instead of per message
    for (ts,) in db.execute(f"SELECT m.ts FROM message m WHERE m.kind <> 'call' AND m.direction <> 'system' {clause}", args or []):
        bucket = ts // 3_600_000
        offset = offsets.get(bucket)
        if offset is None:
            offset = offsets[bucket] = int(datetime.fromtimestamp(bucket * 3600, ZONE).utcoffset().total_seconds())
        local = ts // 1000 + offset
        hour = (local // 3600) % 24
        day = (local // 86400 + 3) % 7       # 1970-01-01 was a Thursday
        out.grid[day][hour] += 1
        out.total += 1
        out.first_ts = ts if out.first_ts is None else min(out.first_ts, ts)
        out.last_ts = ts if out.last_ts is None else max(out.last_ts, ts)
    if out.total:
        days = [sum(row) for row in out.grid]
        hours = [sum(out.grid[d][h] for d in range(7)) for h in range(24)]
        out.peak_day = max(range(7), key=lambda d: days[d])
        out.peak_hour = max(range(24), key=lambda h: hours[h])
        out.peak_cell = max(((d, h) for d in range(7) for h in range(24)), key=lambda c: out.grid[c[0]][c[1]])
        out.night_share = round(sum(hours[:6]) / out.total, 4)
        out.weekend_share = round((days[5] + days[6]) / out.total, 4)
    return out
