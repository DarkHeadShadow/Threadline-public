"""Group conversations: who is in them, who writes how much, when the group was alive.

A third of a case can be group chat, and a group is read differently from a one-to-one thread: who is in it, who carries
it, whether the owner is active or only reads, when it started and went quiet. Members: everyone who wrote in it (the
sender's account → person), for e-mail the listed recipients (message_participant), and the members the chat export lists
(conversation_member: Messenger / Instagram), also those who never wrote. A listed name is matched to a person by the
names the people wrote under in that conversation, then by the accounts of the same platform; an unmatched name stays a
name. Nothing is stored; counted when asked.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .notes import _final_person

ZONE = ZoneInfo("Europe/Budapest")


@dataclass
class Group:
    id: int
    title: str
    platform: str
    messages: int
    first_ts: int | None
    last_ts: int | None
    members: int
    writers: int                     # members who wrote at least one message
    owner_messages: int              # how much the owner wrote in it
    listed: int = 0                  # members the export lists (0: no member list stored for it)


@dataclass
class Member:
    person_id: int | None
    person: str
    is_owner: bool
    messages: int
    first_ts: int | None
    last_ts: int | None


@dataclass
class GroupDetail:
    group: Group
    members: list[Member] = field(default_factory=list)
    months: list[dict] = field(default_factory=list)


def _owner_ids(db: sqlite3.Connection) -> set[int]:
    return {r[0] for r in db.execute("SELECT id FROM person WHERE is_owner = 1 AND merged_into IS NULL")}


def _writers(db: sqlite3.Connection, where: str, args: list) -> list[tuple]:
    """(conversation, person, messages, first, last) per sender person, from the sender's account."""
    return db.execute(
        f"""SELECT m.conversation_id, c.person_id, COUNT(*), MIN(m.ts), MAX(m.ts)
            FROM message m JOIN contact c ON c.account_id = m.sender_account_id
            WHERE c.person_id IS NOT NULL AND m.kind <> 'call' AND {where}
            GROUP BY m.conversation_id, c.person_id""", args).fetchall()


def _norm(name: str) -> str:
    return " ".join((name or "").casefold().split())


def _listed(db: sqlite3.Connection, ids: list[int]) -> dict[int, list[tuple[str, int | None]]]:
    """The listed members of these conversations, each as (name, person id or None when no person goes by that name)."""
    out: dict[int, list[tuple[str, int | None]]] = {}
    try:
        rows = db.execute(f"SELECT conversation_id, name FROM conversation_member WHERE conversation_id IN ({','.join('?' * len(ids))})",
                          ids).fetchall() if ids else []
    except sqlite3.OperationalError:          # a case before the member list was stored
        return out
    if not rows:
        return out
    wanted = {r[0] for r in rows}
    marks = ",".join("?" * len(wanted))
    in_conversation = {(cid, _norm(sender)): pid for cid, sender, pid in db.execute(
        f"""SELECT DISTINCT m.conversation_id, m.sender, c.person_id FROM message m JOIN contact c ON c.account_id = m.sender_account_id
            WHERE m.conversation_id IN ({marks}) AND c.person_id IS NOT NULL""", list(wanted))}
    platform = {cid: pl for cid, pl in db.execute(f"SELECT id, platform FROM conversation WHERE id IN ({marks})", list(wanted))}
    on_platform: dict[tuple[str, str], int] = {}
    for pl, name, pid in db.execute(
            """SELECT a.platform, a.display_name, c.person_id FROM account a JOIN contact c ON c.account_id = a.id
               WHERE c.person_id IS NOT NULL AND a.display_name <> ''"""):
        on_platform.setdefault((pl, _norm(name)), pid)
    for cid, name in rows:
        key = _norm(name)
        pid = in_conversation.get((cid, key)) or on_platform.get((platform.get(cid, ""), key))
        out.setdefault(cid, []).append((name, pid))
    return out


def groups(db: sqlite3.Connection) -> list[Group]:
    """Every group conversation of the case, the busiest first."""
    owners = _owner_ids(db)
    people: dict = {}

    def final(pid):
        if pid not in people:
            people[pid] = _final_person(db, pid)[0]
        return people[pid]

    base = {r[0]: r for r in db.execute(
        """SELECT c.id, c.title, c.platform, COUNT(m.id), MIN(m.ts), MAX(m.ts) FROM conversation c
           LEFT JOIN message m ON m.conversation_id = c.id WHERE c.is_group = 1 GROUP BY c.id""")}
    members: dict[int, set] = {cid: set() for cid in base}
    writers: dict[int, set] = {cid: set() for cid in base}
    owner_msgs: dict[int, int] = {cid: 0 for cid in base}
    for cid, pid, n, _, _ in _writers(db, "m.conversation_id IN (SELECT id FROM conversation WHERE is_group = 1)", []):
        p = final(pid)
        members[cid].add(p)
        writers[cid].add(p)
        if p in owners:
            owner_msgs[cid] += n
    for cid, pid in db.execute(
            """SELECT DISTINCT m.conversation_id, mp.person_id FROM message_participant mp JOIN message m ON m.id = mp.message_id
               WHERE m.conversation_id IN (SELECT id FROM conversation WHERE is_group = 1)"""):
        members[cid].add(final(pid))
    listed = _listed(db, list(base))
    for cid, names in listed.items():
        for name, pid in names:
            members[cid].add(final(pid) if pid is not None else ("name", _norm(name)))
    out = [Group(cid, r[1] or f"#{cid}", r[2], r[3], r[4], r[5], len(members[cid] - {None}), len(writers[cid] - {None}), owner_msgs[cid],
                 len(listed.get(cid, [])))
           for cid, r in base.items()]
    return sorted(out, key=lambda g: (-g.messages, g.title))


def detail(db: sqlite3.Connection, conversation_id: int) -> GroupDetail | None:
    """One group: its members with how much and when each wrote (the silent members too), and its messages per month."""
    group = next((g for g in groups(db) if g.id == conversation_id), None)
    if group is None:
        return None
    owners = _owner_ids(db)
    stats: dict = {}
    for _, pid, n, lo, hi in _writers(db, "m.conversation_id = ?", [conversation_id]):
        p, name = _final_person(db, pid)
        s = stats.setdefault(p, [name, 0, lo, hi])
        s[1] += n
        s[2], s[3] = min(s[2], lo), max(s[3], hi)
    for (pid,) in db.execute(
            """SELECT DISTINCT mp.person_id FROM message_participant mp JOIN message m ON m.id = mp.message_id
               WHERE m.conversation_id = ?""", (conversation_id,)):
        p, name = _final_person(db, pid)
        stats.setdefault(p, [name, 0, None, None])
    unmatched: list[str] = []
    for name, pid in _listed(db, [conversation_id]).get(conversation_id, []):
        if pid is None:
            unmatched.append(name)
            continue
        p, final_name = _final_person(db, pid)
        stats.setdefault(p, [final_name, 0, None, None])
    members = sorted((Member(p, s[0], p in owners, s[1], s[2], s[3]) for p, s in stats.items() if p is not None),
                     key=lambda m: (-m.messages, m.person))
    members += [Member(None, name, False, 0, None, None) for name in sorted(set(unmatched), key=str.casefold)]
    per_month: dict[str, int] = {}
    for hour, n in db.execute("SELECT ts / 3600000, COUNT(*) FROM message WHERE conversation_id = ? GROUP BY 1", (conversation_id,)):
        key = datetime.fromtimestamp(hour * 3600, ZONE).strftime("%Y-%m")
        per_month[key] = per_month.get(key, 0) + n
    months = []
    if per_month:
        year, month = map(int, min(per_month).split("-"))
        end = tuple(map(int, max(per_month).split("-")))
        while (year, month) <= end:
            key = f"{year:04d}-{month:02d}"
            months.append({"month": key, "messages": per_month.get(key, 0)})
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return GroupDetail(group, members, months)


def as_dict(d: GroupDetail) -> dict:
    return asdict(d)
