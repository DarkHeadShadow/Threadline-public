"""Turning points in communication: when talk with someone suddenly stops, or suddenly surges.

Plain rules, so every finding can be checked by hand on the timeline:

- silence: no message for at least `silence_days` days, right after a busy stretch (at least `min_before` messages in the
  30 days before the last one). Also at the end: the person's last message is that long before the case's last one.
- surge: a week (Monday-Sunday, Europe/Budapest) with at least `min_surge` messages and at least `factor` times the
  person's usual week (the median of the weeks in which they wrote at all). Back-to-back such weeks are one surge.
- night: a week with at least `min_night` messages between midnight and 6 in the morning (Budapest time), and at least
  `night_factor` times the person's usual night traffic (their night messages per active week). Back-to-back weeks are one.
- channel: the talk with someone starts on a new channel (say Telegram after Messenger) at least `channel_after_days` days
  after their first message, and at least `min_channel` messages go there. When the old channels quiet down at the same time
  (in the 30 days after, at most half of the 30 days before, and there was something to quiet: at least 10), it is a move;
  otherwise a channel added beside the old ones.

Only people with at least `min_messages` messages are looked at. Messages counted are those of the person's timeline
(their own conversations, sent and received).
"""

from __future__ import annotations

import math
import sqlite3
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from .notes import _final_person

ZONE = ZoneInfo("Europe/Budapest")
DAY = 86_400_000
WINDOW = 30 * DAY


@dataclass
class Change:
    kind: str                 # silence | surge
    person_id: int
    person: str
    from_ts: int              # silence: the last message before it; surge: the first day of the first week
    to_ts: int | None         # silence: the first message after it (None: it never resumed in the evidence); surge: end of the last week
    days: float               # length of the silence / the surge
    before: int               # messages in the 30 days before
    after: int                # messages in the 30 days after
    peak: int = 0             # surge: messages in the busiest week
    usual: float = 0.0        # surge: the person's usual week
    score: float = 0.0        # for ordering by weight
    message_id: int = 0       # where to open the timeline
    platform: str = ""        # channel: the new channel
    others_before: dict = field(default_factory=dict)   # channel: messages on the other channels in the 30 days before
    moved: bool = False       # channel: the old channels quieted down as the new one started


@dataclass
class Series:
    person_id: int
    start: int                # Monday 00:00 of the first week (UTC ms)
    weeks: list[int] = field(default_factory=list)
    nights: list[int] = field(default_factory=list)      # the messages of each week between 0 and 6 o'clock


@dataclass
class Changes:
    people: int               # people looked at
    case_end: int | None
    changes: list[Change]
    series: list[Series]


def _monday(ts: int) -> datetime:
    local = datetime.fromtimestamp(ts / 1000, ZONE)
    return (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def _runs(values: list[int], threshold: float) -> list[tuple[int, int]]:
    """The stretches of back-to-back weeks at or over the threshold, as (first, last) week indexes."""
    out, w = [], 0
    while w < len(values):
        if values[w] >= threshold:
            end = w
            while end + 1 < len(values) and values[end + 1] >= threshold:
                end += 1
            out.append((w, end))
            w = end + 1
        else:
            w += 1
    return out


NIGHT_HOURS = range(0, 6)
MOVE_MIN_BEFORE = 10


def find_changes(db: sqlite3.Connection, *, silence_days: int = 30, min_before: int = 50, factor: float = 5.0,
                 min_surge: int = 50, min_messages: int = 100, night_factor: float = 4.0, min_night: int = 20,
                 min_channel: int = 20, channel_after_days: int = 30) -> Changes:
    owners = {r[0] for r in db.execute("SELECT id FROM person WHERE is_owner = 1")}
    case_end = db.execute("SELECT MAX(ts) FROM message").fetchone()[0]
    cache: dict = {}
    per_person: dict[int, list[tuple[int, int, str]]] = {}
    for pid, ts, mid, platform in db.execute(
            """SELECT m.person_id, m.ts, m.id, c.platform FROM message m JOIN conversation c ON c.id = m.conversation_id
               WHERE m.person_id IS NOT NULL ORDER BY m.ts, m.id"""):
        if pid not in cache:
            cache[pid] = _final_person(db, pid)
        final = cache[pid][0]
        if final is None or final in owners:
            continue
        per_person.setdefault(final, []).append((ts, mid, platform))
    names = {r[0]: r[1] for r in db.execute("SELECT id, name FROM person")}

    changes: list[Change] = []
    series: list[Series] = []
    looked = 0
    for pid, rows in per_person.items():
        if len(rows) < min_messages:
            continue
        looked += 1
        times = [t for t, _, _ in rows]
        count = lambda lo, hi: bisect_right(times, hi) - bisect_left(times, lo)  # noqa: E731
        found: list[Change] = []
        gap = silence_days * DAY
        for i in range(len(times) - 1):
            if times[i + 1] - times[i] >= gap:
                before = count(times[i] - WINDOW, times[i])
                if before >= min_before:
                    days = (times[i + 1] - times[i]) / DAY
                    found.append(Change("silence", pid, names.get(pid, ""), times[i], times[i + 1], round(days, 1), before,
                                        count(times[i + 1], times[i + 1] + WINDOW), score=before * math.log(days), message_id=rows[i][1]))
        if case_end is not None and case_end - times[-1] >= gap:
            before = count(times[-1] - WINDOW, times[-1])
            if before >= min_before:
                days = (case_end - times[-1]) / DAY
                found.append(Change("silence", pid, names.get(pid, ""), times[-1], None, round(days, 1), before, 0,
                                    score=before * math.log(days), message_id=rows[-1][1]))

        first = _monday(times[0])
        last = _monday(max(times[-1], case_end or times[-1]))   # to the case's end, so a silence at the end shows
        weeks = [0] * ((last - first).days // 7 + 1)
        nights = [0] * len(weeks)
        week_first_msg: dict[int, int] = {}
        night_first_msg: dict[int, int] = {}
        for t, mid, _ in rows:
            local = datetime.fromtimestamp(t / 1000, ZONE)
            w = ((local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0) - first).days // 7
            weeks[w] += 1
            week_first_msg.setdefault(w, mid)
            if local.hour in NIGHT_HOURS:
                nights[w] += 1
                night_first_msg.setdefault(w, mid)
        busy = [w for w in weeks if w]
        usual = median(busy) if busy else 0
        for w, end in _runs(weeks, max(min_surge, factor * usual)):
            start_ts = int((first + timedelta(weeks=w)).timestamp() * 1000)
            end_ts = int((first + timedelta(weeks=end + 1)).timestamp() * 1000)
            peak = max(weeks[w:end + 1])
            found.append(Change("surge", pid, names.get(pid, ""), start_ts, end_ts, round((end_ts - start_ts) / DAY, 1),
                                count(start_ts - WINDOW, start_ts - 1), count(end_ts, end_ts + WINDOW), peak=peak,
                                usual=round(usual, 1), score=peak / max(usual, 1), message_id=week_first_msg[w]))
        # night: weeks far over the person's usual night traffic
        active = sum(1 for v in weeks if v)
        usual_night = sum(nights) / active if active else 0
        for w, end in _runs(nights, max(min_night, night_factor * usual_night)):
            start_ts = int((first + timedelta(weeks=w)).timestamp() * 1000)
            end_ts = int((first + timedelta(weeks=end + 1)).timestamp() * 1000)
            peak = max(nights[w:end + 1])
            found.append(Change("night", pid, names.get(pid, ""), start_ts, end_ts, round((end_ts - start_ts) / DAY, 1),
                                sum(nights[max(0, w - 4):w]), sum(nights[end + 1:end + 5]), peak=peak, usual=round(usual_night, 1),
                                score=peak / max(usual_night, 1), message_id=night_first_msg[w]))

        # channel: a new channel later on, and whether the old ones quieted down
        by_platform: dict[str, list[tuple[int, int]]] = {}
        for t, mid, platform in rows:
            by_platform.setdefault(platform, []).append((t, mid))
        if len(by_platform) > 1:
            for platform, items in by_platform.items():
                start = items[0][0]
                if start - times[0] < channel_after_days * DAY or len(items) < min_channel:
                    continue
                others = {p: sum(1 for t, _ in v if start - WINDOW <= t < start) for p, v in by_platform.items() if p != platform}
                before = sum(others.values())
                after = sum(1 for t, _, p in rows if p != platform and start <= t < start + WINDOW)
                on_new = sum(1 for t, _ in items if start <= t < start + WINDOW)
                moved = before >= MOVE_MIN_BEFORE and after <= before / 2
                found.append(Change("channel", pid, names.get(pid, ""), start, start + WINDOW, 30.0, before, after, peak=on_new,
                                    score=on_new * (2 if moved else 1) / 10, message_id=items[0][1], platform=platform,
                                    others_before={p: n for p, n in others.items() if n}, moved=moved))
        if found:
            changes += found
            series.append(Series(pid, int(first.timestamp() * 1000), weeks, nights))
    changes.sort(key=lambda c: c.from_ts)
    return Changes(people=looked, case_end=case_end, changes=changes, series=series)
