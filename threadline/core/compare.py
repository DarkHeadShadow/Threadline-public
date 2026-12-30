"""Two persons side by side: how their traffic runs in time, the days both were active, the groups they share (and who
answers whom there), the data found with both, where one is named in the other's conversations, the chronology events of
both.

The conversations are the owner's export, so two other persons never talk to each other directly here: what links them is
a group they are both in, the same number or account, being named or given in a conversation, and being active at the
same time. "Their conversations" is the timeline's: a one-to-one chat with them, the group messages they wrote, the e-mails
they are on. The owner is not compared (every conversation is theirs). Nothing is stored.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from .groups import _listed, _writers
from .notes import _final_person
from .identity import account_identifier

ZONE = ZoneInfo("Europe/Budapest")
REPLY_WINDOW_MS = 10 * 60 * 1000          # a message by the other within this after one's own counts as answering it
MENTIONS_SHOWN = 20
SNIPPET = 70


class CompareError(ValueError):
    pass


def _where(pid: int) -> tuple[str, list]:
    return ("(m.person_id = ? OR m.id IN (SELECT message_id FROM message_participant WHERE person_id = ?))", [pid, pid])


def _person(db: sqlite3.Connection, pid: int) -> sqlite3.Row:
    row = db.execute("SELECT id, name, is_owner, merged_into FROM person WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise CompareError(f"Nincs ilyen személy: #{pid}")
    if row["merged_into"] is not None:
        raise CompareError(f"„{row['name']}” össze lett vonva egy másik személlyel; azt válaszd.")
    if row["is_owner"]:
        raise CompareError("A tulajdonos nem vethető össze: minden beszélgetés az övé.")
    return row


def _traffic(db: sqlite3.Connection, pid: int) -> tuple[dict, dict[str, int], set[str]]:
    where, args = _where(pid)
    r = db.execute(f"""SELECT COUNT(*), SUM(m.direction = 'in'), MIN(m.ts), MAX(m.ts) FROM message m WHERE {where}""", args).fetchone()
    platforms = {p: n for p, n in db.execute(
        f"""SELECT c.platform, COUNT(*) FROM message m JOIN conversation c ON c.id = m.conversation_id WHERE {where}
            GROUP BY 1 ORDER BY 2 DESC""", args)}
    months: dict[str, int] = {}
    days: set[str] = set()
    for hour, n in db.execute(f"SELECT m.ts / 3600000, COUNT(*) FROM message m WHERE {where} GROUP BY 1", args):
        d = datetime.fromtimestamp(hour * 3600, ZONE)
        months[d.strftime("%Y-%m")] = months.get(d.strftime("%Y-%m"), 0) + n
        days.add(d.strftime("%Y-%m-%d"))
    return ({"messages": r[0] or 0, "from_them": r[1] or 0, "first_ts": r[2], "last_ts": r[3], "platforms": platforms,
             "active_days": len(days)}, months, days)


def _month_range(first: str, last: str) -> list[str]:
    out, (y, m) = [], (int(first[:4]), int(first[5:]))
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _groups(db: sqlite3.Connection, a: int, b: int) -> list[dict]:
    """The group conversations both are in (wrote there, or the export lists them), with how much each wrote."""
    titles = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id, title, platform FROM conversation WHERE is_group = 1")}
    wrote: dict[int, dict[int, int]] = {}
    finals: dict[int, int] = {}
    for cid, pid, n, _, _ in _writers(db, "m.conversation_id IN (SELECT id FROM conversation WHERE is_group = 1)", []):
        if pid not in finals:
            finals[pid] = _final_person(db, pid)[0]
        p = finals[pid]
        if p in (a, b):
            wrote.setdefault(cid, {}).setdefault(p, 0)
            wrote[cid][p] += n
    listed = {cid: {pid for _, pid in names if pid is not None} for cid, names in _listed(db, list(titles)).items()}
    out = []
    for cid, (title, platform) in titles.items():
        members = set(wrote.get(cid, {})) | ({a, b} & listed.get(cid, set()))
        if {a, b} <= members:
            out.append({"id": cid, "title": title or f"#{cid}", "platform": platform,
                        "a_messages": wrote.get(cid, {}).get(a, 0), "b_messages": wrote.get(cid, {}).get(b, 0)})
    return sorted(out, key=lambda g: (-(g["a_messages"] + g["b_messages"]), g["title"]))


def _interplay(db: sqlite3.Connection, groups: list[dict], a: int, b: int) -> dict:
    """In the shared groups: how often one wrote within ten minutes after the other (the next message of the group)."""
    if not groups:
        return {"a_after_b": 0, "b_after_a": 0, "window_minutes": REPLY_WINDOW_MS // 60000}
    ids = [g["id"] for g in groups]
    finals: dict[int, int] = {}
    a_after_b = b_after_a = 0
    last: dict[int, tuple[int | None, int]] = {}
    rows = db.execute(
        f"""SELECT m.conversation_id, c.person_id, m.ts FROM message m LEFT JOIN contact c ON c.account_id = m.sender_account_id
            WHERE m.conversation_id IN ({','.join('?' * len(ids))}) AND m.kind <> 'call' AND m.direction <> 'system'
            ORDER BY m.conversation_id, m.ts, m.id""", ids)
    for cid, pid, ts in rows:
        if pid is not None and pid not in finals:
            finals[pid] = _final_person(db, pid)[0]
        who = finals.get(pid) if pid is not None else None
        prev = last.get(cid)
        if prev and prev[0] is not None and who is not None and prev[0] != who and ts - prev[1] <= REPLY_WINDOW_MS:
            if prev[0] == a and who == b:
                b_after_a += 1
            elif prev[0] == b and who == a:
                a_after_b += 1
        last[cid] = (who, ts)
    return {"a_after_b": a_after_b, "b_after_a": b_after_a, "window_minutes": REPLY_WINDOW_MS // 60000}


def _identifiers(db: sqlite3.Connection, pid: int) -> set[tuple[str, str]]:
    found = set()
    for platform, identifier in db.execute(
            "SELECT a.platform, a.identifier FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id = ?", (pid,)):
        key = account_identifier(platform, identifier)
        if key:
            found.add(key)
    found |= {(k, v) for k, v in db.execute(
        "SELECT kind, value FROM person_identifier WHERE person_id = ? AND removed_ts IS NULL", (pid,))}
    return found


def _names(db: sqlite3.Connection, pid: int, name: str) -> list[str]:
    """The full names someone goes by (the person's, their accounts' display names): only names of two words or more, as a
    first name alone would find everyone of that name."""
    names = {name} | {r[0] for r in db.execute(
        "SELECT a.display_name FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id = ?", (pid,)) if r[0]}
    return sorted({" ".join(n.split()) for n in names if len(n.split()) >= 2}, key=len, reverse=True)


def _name_pattern(name: str) -> re.Pattern:
    """The full name with the last word in any inflected form (Hungarian: "Próba Béla" also as "Próba Bélát", "Bélának";
    "Teszt Anna" as "Teszt Annával"): a final a / e may turn into á / é, and any ending may follow."""
    words = name.split()
    last = words[-1]
    stem = re.escape(last[:-1]) + ("[aá]" if last[-1] in "aá" else "[eé]" if last[-1] in "eé" else re.escape(last[-1]))
    return re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in words[:-1]) + r"\s+" + stem + r"\w*", re.IGNORECASE)


def _snippet(body: str, at: int, length: int) -> str:
    start, end = max(0, at - SNIPPET), min(len(body), at + length + SNIPPET)
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


def _mentions(db: sqlite3.Connection, entities: list, of: int, about: int, about_name: str) -> dict:
    """Where `about` is named, or their number / address given, in the conversations of `of`."""
    names = _names(db, about, about_name)
    patterns = [(n, _name_pattern(n)) for n in names]
    where, args = _where(of)
    hits: dict[int, dict] = {}
    if patterns:
        for mid, ts, sender, body in db.execute(f"SELECT m.id, m.ts, m.sender, m.body FROM message m WHERE {where} AND m.body <> ''", args):
            for n, pattern in patterns:
                found = pattern.search(body)
                if found:
                    hits[mid] = {"message_id": mid, "ts": ts, "sender": sender or "", "what": found.group(0), "how": "név",
                                 "snippet": _snippet(body, found.start(), found.end() - found.start())}
                    break
    own = _identifiers(db, about)
    for e in entities:
        if (e.kind, e.value) not in own:
            continue
        for o in e.occurrences:
            if o.person_id == of and o.message_id not in hits:
                hits[o.message_id] = {"message_id": o.message_id, "ts": o.ts, "sender": o.sender, "what": e.shown,
                                      "how": "azonosító", "snippet": o.snippet}
    ordered = sorted(hits.values(), key=lambda h: (h["ts"], h["message_id"]))
    return {"total": len(ordered), "names": names, "identifiers": len(own), "items": ordered[:MENTIONS_SHOWN]}


def compare(db: sqlite3.Connection, a: int, b: int, entities: list | None = None, words_total=None) -> dict:
    if a == b:
        raise CompareError("Két különböző személyt válassz.")
    pa, pb = _person(db, a), _person(db, b)
    ta, ma, days_a = _traffic(db, a)
    tb, mb, days_b = _traffic(db, b)
    keys = sorted(set(ma) | set(mb))
    months = [{"month": m, "a": ma.get(m, 0), "b": mb.get(m, 0)} for m in (_month_range(keys[0], keys[-1]) if keys else [])]
    both_days = days_a & days_b
    overlap_from = max(filter(None, [ta["first_ts"], tb["first_ts"]]), default=None)
    overlap_to = min(filter(None, [ta["last_ts"], tb["last_ts"]]), default=None)
    groups = _groups(db, a, b)
    from .shared_ids import shared
    common = []
    for s in shared(db, entities or []):
        by = {p["person_id"]: p for p in s["persons"]}
        if a in by and b in by:
            common.append({"kind": s["kind"], "value": s["value"], "shown": s["shown"], "known": s["known"], "persons": len(s["persons"]),
                           "a": {k: by[a][k] for k in ("messages", "from_them", "first_ts")},
                           "b": {k: by[b][k] for k in ("messages", "from_them", "first_ts")}})
    from .chronology import list_events
    events = [{"id": e.id, "ts": e.ts, "precision": e.precision, "end_ts": e.end_ts, "title": e.title}
              for e in list_events(db, person_id=a) if any(p.person_id == b for p in e.persons)]
    marked = {pid: db.execute(f"SELECT COUNT(*) FROM message_mark k JOIN message m ON m.id = k.message_id WHERE {_where(pid)[0]}",
                              _where(pid)[1]).fetchone()[0] for pid in (a, b)}
    words: list[dict] = []
    if words_total is not None:                  # what the two write together notably more than the rest of the case
        from .terms import shared_characteristic
        words = shared_characteristic(db, a, b, words_total)
    return {
        "words": words,
        "a": {"id": a, "name": pa["name"], **ta, "marked": marked[a]},
        "b": {"id": b, "name": pb["name"], **tb, "marked": marked[b]},
        "months": months,
        "overlap": {"from_ts": overlap_from, "to_ts": overlap_to if overlap_from and overlap_to and overlap_from <= overlap_to else None,
                    "both_days": len(both_days), "first_both_day": min(both_days, default=None), "last_both_day": max(both_days, default=None)},
        "groups": groups,
        "interplay": _interplay(db, groups, a, b),
        "shared": common,
        "mentions": {"a_names_b": _mentions(db, entities or [], a, b, pb["name"]), "b_names_a": _mentions(db, entities or [], b, a, pa["name"])},
        "events": events,
    }
