"""Who is connected to whom: the owner's contacts by message count, and the group conversations they share.

The exports give no member list for a group, so "member" here means an active participant: someone who wrote in it.
Two people are linked when both wrote in the same group; the link's weight is the number of such groups.
With a period (from_ts / to_ts) only the messages of that period count: who was in touch, and who wrote together, then.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from .notes import _final_person


@dataclass
class Node:
    id: int
    name: str
    direct: int          # messages in one-to-one conversations with the owner
    group: int           # messages the person wrote in group conversations
    total: int
    first_ts: int | None
    last_ts: int | None
    groups: int          # group conversations the person wrote in
    primary_group: int | None   # the group the person wrote most in (to place group mates side by side)


@dataclass
class Edge:
    a: int
    b: int
    groups: int
    names: list[str] = field(default_factory=list)   # a few of the shared groups' titles


@dataclass
class Group:
    id: int
    title: str
    platform: str
    messages: int
    members: list[int]   # active participants among the shown people


@dataclass
class Network:
    owners: list[str]
    people: int          # contacts in the case (before the limit)
    nodes: list[Node]
    edges: list[Edge]
    groups: list[Group]
    first_ts: int | None = None    # the whole case's first and last message (for choosing a period)
    last_ts: int | None = None


def contact_network(db: sqlite3.Connection, limit: int = 30, *, from_ts: int | None = None, to_ts: int | None = None) -> Network:
    period, args = "", []
    if from_ts is not None:
        period += " AND m.ts >= ?"
        args.append(from_ts)
    if to_ts is not None:
        period += " AND m.ts < ?"
        args.append(to_ts)
    owners = {r[0]: r[1] for r in db.execute("SELECT id, name FROM person WHERE is_owner = 1 AND merged_into IS NULL")}
    cache: dict = {}

    def final(pid: int | None) -> int | None:
        if pid not in cache:
            cache[pid] = _final_person(db, pid)[0]
        return cache[pid]

    stats: dict[int, dict] = {}
    for pid, is_group, n, lo, hi in db.execute(
            """SELECT m.person_id, c.is_group, COUNT(*), MIN(m.ts), MAX(m.ts) FROM message m JOIN conversation c ON c.id = m.conversation_id
               WHERE m.person_id IS NOT NULL{period} GROUP BY m.person_id, c.is_group""".format(period=period), args):
        p = final(pid)
        if p is None or p in owners:
            continue
        s = stats.setdefault(p, {"direct": 0, "group": 0, "first": lo, "last": hi})
        s["group" if is_group else "direct"] += n
        s["first"], s["last"] = min(s["first"], lo), max(s["last"], hi)

    members: dict[int, dict[int, int]] = {}      # group id -> {person: messages written there}
    for conv, pid, n in db.execute(
            """SELECT m.conversation_id, m.person_id, COUNT(*) FROM message m JOIN conversation c ON c.id = m.conversation_id
               WHERE c.is_group = 1 AND m.person_id IS NOT NULL{period} GROUP BY 1, 2""".format(period=period), args):
        p = final(pid)
        if p is not None and p not in owners:
            members.setdefault(conv, {})[p] = members.setdefault(conv, {}).get(p, 0) + n

    names = {r[0]: r[1] for r in db.execute("SELECT id, name FROM person WHERE merged_into IS NULL")}
    ranked = sorted(stats, key=lambda p: (-(stats[p]["direct"] + stats[p]["group"]), names.get(p, "")))
    shown = ranked[:max(1, limit)]
    chosen = set(shown)

    group_rows = {r[0]: r for r in db.execute(
        f"SELECT c.id, c.title, c.platform, COUNT(m.id) FROM conversation c LEFT JOIN message m ON m.conversation_id = c.id{period} "
        "WHERE c.is_group = 1 GROUP BY c.id", args)}
    per_person_groups: dict[int, dict[int, int]] = {}
    for conv, people in members.items():
        for p, n in people.items():
            per_person_groups.setdefault(p, {})[conv] = n

    nodes = []
    for p in shown:
        s = stats[p]
        mine = per_person_groups.get(p, {})
        nodes.append(Node(id=p, name=names.get(p, f"#{p}"), direct=s["direct"], group=s["group"], total=s["direct"] + s["group"],
                          first_ts=s["first"], last_ts=s["last"], groups=len(mine),
                          primary_group=max(mine, key=lambda g: mine[g]) if mine else None))

    pairs: dict[tuple[int, int], list[int]] = {}
    groups: list[Group] = []
    for conv, people in members.items():
        inside = sorted(p for p in people if p in chosen)
        if len(inside) < 1:
            continue
        row = group_rows.get(conv)
        groups.append(Group(id=conv, title=(row[1] if row else "") or "(cím nélkül)", platform=row[2] if row else "",
                            messages=row[3] if row else 0, members=inside))
        for i, a in enumerate(inside):
            for b in inside[i + 1:]:
                pairs.setdefault((a, b), []).append(conv)
    titles = {g.id: g.title for g in groups}
    edges = [Edge(a=a, b=b, groups=len(convs), names=[titles[c] for c in sorted(convs, key=lambda c: -group_rows[c][3])[:3]])
             for (a, b), convs in pairs.items()]
    edges.sort(key=lambda e: -e.groups)
    groups.sort(key=lambda g: (-len(g.members), -g.messages))
    first, last = db.execute("SELECT MIN(ts), MAX(ts) FROM message").fetchone()
    return Network(owners=sorted(owners.values()), people=len(stats), nodes=nodes, edges=edges, groups=groups, first_ts=first, last_ts=last)
