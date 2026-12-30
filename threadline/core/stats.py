"""Statistics of one timeline view: the same messages the timeline shows under the same filters, counted.

Every number is computed from stored timestamps in Europe/Budapest local time (DST-correct, via zoneinfo), so a
month, a weekday or an hour here is the same one the timeline's day separators show.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Budapest")
DAY_MS = 86_400_000


@dataclass
class Gap:
    days: float
    from_ts: int
    to_ts: int


@dataclass
class TimelineStats:
    total: int = 0
    directions: dict[str, int] = field(default_factory=dict)
    platforms: dict[str, int] = field(default_factory=dict)
    months: list[dict] = field(default_factory=list)        # [{"month": "2024-03", "counts": {platform: n}}], no hole in the range
    heatmap: list[list[int]] = field(default_factory=list)   # [weekday 0=Monday][hour 0..23]
    first_ts: int | None = None
    last_ts: int | None = None
    active_days: int = 0
    span_days: int = 0
    longest_gap: Gap | None = None
    reply_in: float | None = None     # median minutes until the counterpart answers the owner
    reply_out: float | None = None    # median minutes until the owner answers the counterpart
    replies_in: int = 0
    replies_out: int = 0


def timeline_stats(db: sqlite3.Connection, where: str, args: list) -> TimelineStats:
    rows = db.execute(
        f"""SELECT m.ts, m.direction, m.conversation_id, c.platform FROM message m JOIN conversation c ON c.id = m.conversation_id
            {where} ORDER BY m.conversation_id, m.ts, m.id""", args).fetchall()
    out = TimelineStats(total=len(rows), heatmap=[[0] * 24 for _ in range(7)])
    if not rows:
        return out
    directions: Counter = Counter()
    platforms: Counter = Counter()
    months: dict[str, Counter] = {}
    days: set[str] = set()
    waits: dict[str, list[float]] = {"in": [], "out": []}
    previous = None
    for ts, direction, conversation, platform in rows:
        local = datetime.fromtimestamp(ts / 1000, ZONE)
        directions[direction] += 1
        platforms[platform] += 1
        months.setdefault(local.strftime("%Y-%m"), Counter())[platform] += 1
        days.add(local.strftime("%Y-%m-%d"))
        out.heatmap[local.weekday()][local.hour] += 1
        # a reply: the turn passes from one side to the other within the same conversation
        if (previous and previous[2] == conversation and direction in ("in", "out")
                and previous[1] in ("in", "out") and previous[1] != direction):
            waits[direction].append((ts - previous[0]) / 60_000)
        if direction in ("in", "out"):
            previous = (ts, direction, conversation)
        elif previous and previous[2] != conversation:
            previous = None

    times = sorted(r[0] for r in rows)
    out.first_ts, out.last_ts = times[0], times[-1]
    gap = max(zip(times, times[1:]), key=lambda pair: pair[1] - pair[0], default=None)
    if gap and gap[1] > gap[0]:
        out.longest_gap = Gap(days=round((gap[1] - gap[0]) / DAY_MS, 1), from_ts=gap[0], to_ts=gap[1])
    out.directions, out.platforms = dict(directions), dict(platforms)
    out.active_days = len(days)
    first, last = datetime.fromtimestamp(times[0] / 1000, ZONE), datetime.fromtimestamp(times[-1] / 1000, ZONE)
    out.span_days = (last.date() - first.date()).days + 1
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):   # every month in the range, empty ones too: a silence is data
        key = f"{year:04d}-{month:02d}"
        out.months.append({"month": key, "counts": dict(months.get(key, {}))})
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if waits["in"]:
        out.reply_in, out.replies_in = round(median(waits["in"]), 1), len(waits["in"])
    if waits["out"]:
        out.reply_out, out.replies_out = round(median(waits["out"]), 1), len(waits["out"])
    return out
