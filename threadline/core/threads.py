"""E-mail thread view: the reply tree of one mail, built only from its headers (Message-ID, In-Reply-To, References).

Forensic rules:
- Only header links count. Mails are never joined by a similar subject: that would be a guess.
- A mail that the headers name but the case does not hold is shown as a missing link, with its Message-ID, so the
  gap is visible instead of the tree silently closing over it.
- A reply dated earlier than the mail it answers is flagged: a wrong clock, a time-zone error or an altered mail.

The thread is the whole connected component, not only the importer's conversation: a later import can bring mails that
link two conversations created earlier, and those are followed here too.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

MAX_MESSAGES = 2000
_CHUNK = 500


@dataclass
class ThreadNode:
    header_id: str                  # Message-ID, or "#<message id>" for a mail without one
    depth: int = 0
    message_id: int | None = None   # None: a missing link
    parent: str | None = None
    ts: int | None = None
    sender: str = ""
    from_addr: str = ""
    direction: str = ""
    subject: str = ""
    snippet: str = ""
    attachments: int = 0
    person_id: int | None = None
    earlier_than_parent: bool = False
    children: list[ThreadNode] = field(default_factory=list)


@dataclass
class EmailThread:
    nodes: list[ThreadNode]         # depth-first, each reply under the mail it answers
    messages: int
    missing: int
    truncated: bool


def _links(row: sqlite3.Row) -> tuple[str, list[str]]:
    """(In-Reply-To, References) of a mail; the parent is In-Reply-To, or the last References entry."""
    refs = [r for r in (row["refs"] or "").split() if r]
    return row["in_reply_to"] or "", refs


def _rows(db: sqlite3.Connection, column: str, values: list) -> list[sqlite3.Row]:
    found: list[sqlite3.Row] = []
    for start in range(0, len(values), _CHUNK):
        chunk = values[start:start + _CHUNK]
        found += db.execute(
            f"""SELECT e.message_id, e.message_id_hdr, e.in_reply_to, e.refs, e.subject, e.from_addr,
                       m.ts, m.sender, m.direction, m.body, m.person_id, m.conversation_id,
                       (SELECT COUNT(*) FROM attachment a WHERE a.message_id = m.id AND a.name <> 'eredeti.html') AS attachments
                FROM email_meta e JOIN message m ON m.id = e.message_id
                WHERE {column} IN ({','.join('?' * len(chunk))})""", chunk).fetchall()
    return found


def email_thread(db: sqlite3.Connection, message_id: int) -> EmailThread | None:
    """The reply tree around `message_id`; None when it is not an e-mail."""
    start = _rows(db, "e.message_id", [message_id])
    if not start:
        return None
    members: dict[int, sqlite3.Row] = {}
    queue = [*start, *_rows(db, "m.conversation_id", [start[0]["conversation_id"]])]
    known_ids: set[str] = set()
    truncated = False
    while queue:
        fresh = [r for r in queue if r["message_id"] not in members]
        for row in fresh:
            members[row["message_id"]] = row
        if len(members) >= MAX_MESSAGES:
            truncated = True
            break
        ids: set[str] = set()
        for row in fresh:
            reply, refs = _links(row)
            ids.update(i for i in (row["message_id_hdr"], reply, *refs) if i)
        ids -= known_ids
        known_ids |= ids
        if not ids:
            break
        wanted = sorted(ids)
        queue = _rows(db, "e.message_id_hdr", wanted) + _rows(db, "e.in_reply_to", wanted)
        queue += _referencing(db, wanted, set(members))

    nodes: dict[str, ThreadNode] = {}
    for row in members.values():
        key = row["message_id_hdr"] or f"#{row['message_id']}"
        nodes[key] = ThreadNode(
            header_id=key, message_id=row["message_id"], ts=row["ts"], sender=row["sender"], from_addr=row["from_addr"],
            direction=row["direction"], subject=row["subject"], snippet=_snippet(row["body"]), attachments=row["attachments"],
            person_id=row["person_id"])
    # parents: In-Reply-To, else the last References entry; a missing mail named in References gets its own parent
    # from the entry before it, so the chain of gaps keeps its order
    for row in members.values():
        key = row["message_id_hdr"] or f"#{row['message_id']}"
        reply, refs = _links(row)
        chain = [r for r in refs if r != key]
        if reply and reply != key and (not chain or chain[-1] != reply):
            chain.append(reply)
        for before, item in zip([None, *chain], chain):
            if item not in nodes:
                nodes[item] = ThreadNode(header_id=item)
            if before is not None and nodes[item].message_id is None and nodes[item].parent is None:
                nodes[item].parent = before
        if chain:
            nodes[key].parent = chain[-1]
    for node in nodes.values():         # a looped References chain must not hide mails: break the cycle at its oldest link
        seen, walk = {node.header_id}, node
        while walk.parent is not None:
            if walk.parent in seen or walk.parent not in nodes:
                walk.parent = None
                break
            seen.add(walk.parent)
            walk = nodes[walk.parent]

    roots: list[ThreadNode] = []
    for node in nodes.values():
        (nodes[node.parent].children if node.parent else roots).append(node)
    first: dict[str, int] = {}

    def earliest(node: ThreadNode) -> int:
        if node.header_id not in first:
            times = [earliest(c) for c in node.children]
            if node.ts is not None:
                times.append(node.ts)
            first[node.header_id] = min(times) if times else 0
        return first[node.header_id]

    flat: list[ThreadNode] = []

    def walk_tree(node: ThreadNode, depth: int, parent_ts: int | None) -> None:
        node.depth = depth
        node.earlier_than_parent = node.ts is not None and parent_ts is not None and node.ts < parent_ts
        flat.append(node)
        for child in sorted(node.children, key=lambda c: (earliest(c), c.header_id)):
            walk_tree(child, depth + 1, node.ts if node.ts is not None else parent_ts)

    for root in sorted(roots, key=lambda r: (earliest(r), r.header_id)):
        walk_tree(root, 0, None)
    return EmailThread(nodes=flat, messages=sum(n.message_id is not None for n in flat),
                       missing=sum(n.message_id is None for n in flat), truncated=truncated)


def _referencing(db: sqlite3.Connection, ids: list[str], have: set[int]) -> list[sqlite3.Row]:
    """Mails that name one of `ids` only in References (In-Reply-To is matched directly). References has no index, so
    candidates are narrowed by LIKE, then checked exactly."""
    out: list[sqlite3.Row] = []
    for start in range(0, len(ids), 50):
        chunk = ids[start:start + 50]
        rows = db.execute(
            "SELECT message_id FROM email_meta WHERE " + " OR ".join(["refs LIKE ? ESCAPE '\\'"] * len(chunk)),
            [f"%{_like(i)}%" for i in chunk]).fetchall()
        candidates = [r["message_id"] for r in rows if r["message_id"] not in have]
        if candidates:
            wanted = set(chunk)
            out += [r for r in _rows(db, "e.message_id", candidates) if wanted & set(r["refs"].split())]
    return out


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(body: str, limit: int = 280) -> str:
    text = re.sub(r"\s+", " ", body or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
