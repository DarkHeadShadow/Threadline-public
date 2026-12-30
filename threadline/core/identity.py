"""Identifiers (phone, e-mail, username) of a person, edited by hand, and merge suggestions derived from them.

Identifiers that arrived with an import are read from the accounts; only hand-made ones are stored (person_identifier).
Every edit is a reversible, audited operation, like merges and splits.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field

from .audit import AuditLog
from .people import OperationResult, PersonError, _active_person, _log, _transaction

KINDS = ("phone", "email", "username")
_PHONE_LIKE = re.compile(r"^\+?[\d\s().\-/]{7,}$")

# How a source of address-book entries is called in the interface.
BOOK_LABEL = {"telegram": "Telegram névjegyzék", "vcard": "névjegyfájl (vCard)", "google": "Google Névjegyek", "whatsapp": "WhatsApp (megosztott névjegykártya)"}


def book_label(platform: str) -> str:
    return BOOK_LABEL.get(platform, f"{platform} névjegyzék")


def normalize_phone(raw: str) -> str | None:
    """Digits with the country code ('+36 30 123-4567', '06301234567' and '0036301234567' are one number); None if too short."""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("06") and len(digits) >= 9:
        digits = "36" + digits[2:]
    return digits if 7 <= len(digits) <= 15 else None


def normalize_identifier(kind: str, raw: str) -> str:
    raw = raw.strip()
    if kind == "phone":
        value = normalize_phone(raw)
        if value is None:
            raise PersonError("That is not a valid phone number.")
        return value
    if kind == "email":
        value = raw.lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise PersonError("That is not a valid e-mail address.")
        return value
    if kind == "username":
        value = raw.lstrip("@").lower()
        if not value or re.search(r"\s", value):
            raise PersonError("A username cannot be empty or contain spaces.")
        return value
    raise PersonError(f"Unknown identifier kind: {kind}")


def account_identifier(platform: str, identifier: str) -> tuple[str, str] | None:
    """(kind, normalised value) when an account's identifier is a phone number or an address, else None (a plain name or id)."""
    if "@" in identifier and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", identifier.strip()):
        return "email", identifier.strip().lower()
    if _PHONE_LIKE.match(identifier.strip()):
        phone = normalize_phone(identifier)
        if phone:
            return "phone", phone
    return None


def add_identifier(db: sqlite3.Connection, audit: AuditLog, person_id: int, kind: str, raw: str,
                   actor: str = "investigator", note: str = "") -> OperationResult:
    def work() -> OperationResult:
        person = _active_person(db, person_id)
        value = normalize_identifier(kind, raw)
        if db.execute("SELECT 1 FROM person_identifier WHERE person_id = ? AND kind = ? AND value = ? AND removed_ts IS NULL", (person_id, kind, value)).fetchone():
            raise PersonError("The person already has this identifier.")
        identifier_id = db.execute(
            "INSERT INTO person_identifier(person_id, kind, value, raw, created_at) VALUES (?, ?, ?, ?, ?)",
            (person_id, kind, value, raw.strip(), int(time.time() * 1000))).lastrowid
        payload = {"person": person_id, "name": person["name"], "identifier": identifier_id, "kind": kind, "value": value, "action": "add"}
        return OperationResult(_log(db, "identifier", actor, note, payload), person_id)

    result = _transaction(db, work)
    audit.append("person.identifier.add", {"operation": result.operation_id, "person": person_id, "kind": kind, "note": note}, actor)
    return result


def remove_identifier(db: sqlite3.Connection, audit: AuditLog, identifier_id: int, actor: str = "investigator", note: str = "") -> OperationResult:
    def work() -> OperationResult:
        row = db.execute("SELECT * FROM person_identifier WHERE id = ? AND removed_ts IS NULL", (identifier_id,)).fetchone()
        if row is None:
            raise PersonError("That identifier does not exist or was already removed.")
        person = _active_person(db, row["person_id"])
        db.execute("UPDATE person_identifier SET removed_ts = ? WHERE id = ?", (int(time.time() * 1000), identifier_id))
        payload = {"person": row["person_id"], "name": person["name"], "identifier": identifier_id, "kind": row["kind"], "value": row["value"], "action": "remove"}
        return OperationResult(_log(db, "identifier", actor, note, payload), row["person_id"])

    result = _transaction(db, work)
    audit.append("person.identifier.remove", {"operation": result.operation_id, "identifier": identifier_id, "note": note}, actor)
    return result


def undo_identifier(db: sqlite3.Connection, payload: dict) -> int:
    if payload["action"] == "add":
        db.execute("UPDATE person_identifier SET removed_ts = ? WHERE id = ?", (int(time.time() * 1000), payload["identifier"]))
    else:
        db.execute("UPDATE person_identifier SET removed_ts = NULL WHERE id = ?", (payload["identifier"],))
    return payload["person"]


def person_identifiers(db: sqlite3.Connection, person_id: int) -> list[dict]:
    """Everything known about how a person can be reached: from their accounts (read-only), the owner's address book (read-only)
    and typed in by hand (editable). A phone number also lists the names the address book gives it."""
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    accounts: list[tuple[str, str]] = []
    for row in db.execute(
            """SELECT a.platform, a.identifier FROM contact c JOIN account a ON a.id = c.account_id
               WHERE c.person_id = ? ORDER BY a.platform, a.identifier""", (person_id,)):
        accounts.append((row["platform"], row["identifier"]))
        classified = account_identifier(row["platform"], row["identifier"])
        if classified and classified not in seen:
            seen.add(classified)
            found.append({"id": None, "kind": classified[0], "value": classified[1], "raw": row["identifier"], "origin": row["platform"]})
    for platform, identifier in accounts:  # a number or address the export's address book attaches to one of the person's accounts
        for entry in db.execute("SELECT kind, value, raw, platform FROM address_book_entry WHERE platform = ? AND account_identifier = ?", (platform, identifier)):
            if (entry["kind"], entry["value"]) not in seen:
                seen.add((entry["kind"], entry["value"]))
                found.append({"id": None, "kind": entry["kind"], "value": entry["value"], "raw": entry["raw"], "origin": book_label(entry["platform"])})
    own_name = db.execute("SELECT name FROM person WHERE id = ?", (person_id,)).fetchone()
    # An address-book entry with the same name is a likely, not a certain, match; it is labelled as such.
    wanted_names = {_name_tokens(n) for n in [own_name["name"] if own_name else "", *[r[0] for r in db.execute(
        "SELECT a.display_name FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id = ?", (person_id,))]] if n}
    wanted_names.discard(frozenset())
    if wanted_names:
        for entry in db.execute("SELECT platform, name, kind, value, raw FROM address_book_entry ORDER BY name, value"):
            if _name_tokens(entry["name"]) in wanted_names and (entry["kind"], entry["value"]) not in seen:
                seen.add((entry["kind"], entry["value"]))
                found.append({"id": None, "kind": entry["kind"], "value": entry["value"], "raw": entry["raw"], "origin": f"{book_label(entry['platform'])} (név alapján)"})
    for row in db.execute("SELECT id, kind, value, raw FROM person_identifier WHERE person_id = ? AND removed_ts IS NULL ORDER BY id", (person_id,)):
        found.append({"id": row["id"], "kind": row["kind"], "value": row["value"], "raw": row["raw"], "origin": "manual"})
    for item in found:
        names = []
        if item["kind"] in ("phone", "email"):
            names = [r["name"] for r in db.execute("SELECT DISTINCT name FROM address_book_entry WHERE kind = ? AND value = ? ORDER BY name", (item["kind"], item["value"]))
                     if not own_name or _name_tokens(r["name"]) != _name_tokens(own_name["name"])]
        item["names"] = names
    return found


@dataclass
class Suggestion:
    a_id: int
    b_id: int
    strength: str                       # strong | weak
    reasons: list[str] = field(default_factory=list)
    rank: int = 0                       # 0 shared identifier; name only: same 1, similar 2, one inside the other 3

    @property
    def kind(self) -> str:
        """For filtering the list: shared identifier (strong), same / similar name, or one name inside the other."""
        return "strong" if self.strength == "strong" else {1: "same", 2: "similar"}.get(self.rank, "part")


_EDGE_PUNCTUATION = re.compile(r"^[\W_]+|[\W_]+$")


def _name_tokens(name: str) -> frozenset[str]:
    from .ingest import normalize_name
    words = (_EDGE_PUNCTUATION.sub("", t) for t in normalize_name(name).split())
    return frozenset(t for t in words if len(t) >= 2)


MAX_NAME_BUCKET = 150
NAME_RANK = {"same": 1, "similar": 2, "part": 3}
LINK_LABELS = {"typo": "egy betű eltérés", "prefix": "rövidebb alak", "ne": "-né alak: lehet ugyanaz a nő, vagy a házastársa"}


def _name_words(name: str) -> dict[str, str]:
    """Normalized word -> the word as written, to show "Anamária" rather than "anamária" in a reason."""
    from .ingest import normalize_name
    found = {}
    for word in name.split():
        key = _EDGE_PUNCTUATION.sub("", normalize_name(word))
        if len(key) >= 2:
            found[key] = _EDGE_PUNCTUATION.sub("", word)
    return found


def _one_edit(x: str, y: str) -> bool:
    """One letter added, dropped, changed or two neighbours swapped ("Annamária" / "Anamária", "Benedek" / "Benedec")."""
    if abs(len(x) - len(y)) > 1 or x == y:
        return False
    if len(x) == len(y):
        diff = [i for i in range(len(x)) if x[i] != y[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and x[diff[0]] == y[diff[1]] and x[diff[1]] == y[diff[0]])
    short, long = sorted((x, y), key=len)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def token_link(x: str, y: str) -> str | None:
    """How two different name words may be the same word: a typo, a shorter form ("Kriszt" / "Krisztina") or the -né form."""
    short, long = sorted((x, y), key=len)
    if long == short + "ne" and len(short) >= 3:
        return "ne"
    if len(short) >= 4 and long.startswith(short):
        return "prefix"
    if len(short) >= 4 and _one_edit(x, y):
        return "typo"
    return None


def compare_names(a: frozenset[str], b: frozenset[str], rare=lambda word: True) -> tuple[str, list[tuple[str, str, str]]] | None:
    """Whether two names (normalized word sets) may belong to one human.

    same: the same words (accents and order already ignored). similar: every word of the shorter name pairs up with a word of
    the other, at least as many exactly as loosely ("Teszt Benedek" / "Benedek Tesztt"). part: one name's words are all in the
    other ("Anna" / "Teszt Anna"); a single common word is not enough. Returns (kind, [(word in a, word in b, link)]).
    """
    if not a or not b:
        return None
    if a == b:
        return "same", []
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    if small < large:
        return ("part", []) if len(small) > 1 or all(rare(w) for w in small) else None
    exact = small & large
    rest_small, rest_large = sorted(small - exact), sorted(large - exact)
    if not exact or len(small) < 2 or len(rest_small) > len(exact) or len(rest_small) > 3:
        return None
    links: list[tuple[str, str, str]] = []
    used: set[str] = set()
    for word in rest_small:
        match = next(((other, how) for other in rest_large if other not in used and (how := token_link(word, other))), None)
        if match is None:
            return None
        used.add(match[0])
        links.append((word, match[0], match[1]))
    if a is not small:
        links = [(y, x, how) for x, y, how in links]
    return "similar", links


def suggestions(db: sqlite3.Connection, limit: int = 300) -> list[Suggestion]:
    """Pairs of people who may be the same human.

    strong: they share a phone number or e-mail address (from accounts or typed in). weak: one name's words are all part of the
    other's ("Anna" and "Teszt Anna"). Pairs already merged, or dismissed as "different people", are left out.
    """
    persons = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM person WHERE merged_into IS NULL")}
    owners = {r["id"] for r in db.execute("SELECT id FROM person WHERE is_owner = 1 AND merged_into IS NULL")}
    dismissed = {(r["person_a"], r["person_b"]) for r in db.execute("SELECT person_a, person_b FROM suggestion_dismissal")}
    pairs: dict[tuple[int, int], Suggestion] = {}

    def add(first: int, second: int, strength: str, reason: str, rank: int = 0) -> None:
        if first == second or first not in persons or second not in persons:
            return
        key = (min(first, second), max(first, second))
        if key in dismissed or (first in owners) != (second in owners):
            return  # an owner and a contact are never the same human here; use the owner settings instead
        found = pairs.setdefault(key, Suggestion(key[0], key[1], strength, rank=rank))
        if strength == "strong":
            found.strength = "strong"
        found.rank = min(found.rank, rank)
        if reason not in found.reasons:
            found.reasons.append(reason)

    holders: dict[tuple[str, str], set[int]] = {}
    for row in db.execute("SELECT c.person_id, a.platform, a.identifier FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id IS NOT NULL"):
        classified = account_identifier(row["platform"], row["identifier"])
        if classified:
            holders.setdefault(classified, set()).add(row["person_id"])
    for row in db.execute("SELECT person_id, kind, value FROM person_identifier WHERE removed_ts IS NULL"):
        holders.setdefault((row["kind"], row["value"]), set()).add(row["person_id"])
    for (kind, value), ids in holders.items():
        ordered = sorted(i for i in ids if i in persons)
        for index, first in enumerate(ordered):
            for second in ordered[index + 1:]:
                label = "azonos telefonszám" if kind == "phone" else "azonos e-mail-cím" if kind == "email" else "azonos felhasználónév"
                add(first, second, "strong", f"{label}: {('+' + value) if kind == 'phone' else value}")

    tokens = {pid: _name_tokens(name) for pid, name in persons.items()}
    by_name: dict[frozenset[str], list[int]] = {}
    for pid, words in tokens.items():
        if words:
            by_name.setdefault(words, []).append(pid)
    # The owner's address book says "this number is Teszt Elek": whoever holds the number and whoever is named that may be one human.
    book_holders = {key: ids for key, ids in holders.items() if key[0] in ("phone", "email")}
    account_owner = {(r["platform"], r["identifier"]): r["person_id"] for r in db.execute(
        "SELECT a.platform, a.identifier, c.person_id FROM account a JOIN contact c ON c.account_id = a.id WHERE c.person_id IS NOT NULL")}
    for entry in db.execute("SELECT platform, name, kind, value, account_identifier FROM address_book_entry"):
        holding = set(book_holders.get((entry["kind"], entry["value"]), ()))
        if entry["account_identifier"] and (entry["platform"], entry["account_identifier"]) in account_owner:
            holding.add(account_owner[(entry["platform"], entry["account_identifier"])])
        named = by_name.get(_name_tokens(entry["name"]), []) if _name_tokens(entry["name"]) else []
        shown = f"+{entry['value']}" if entry["kind"] == "phone" else entry["value"]
        for holder in holding:
            for namesake in named:
                add(holder, namesake, "strong", f"a(z) {book_label(entry['platform'])} szerint {shown} „{entry['name']}” néven szerepel")

    words = {pid: _name_words(name) for pid, name in persons.items()}
    by_token: dict[str, list[int]] = {}
    for pid, found_words in tokens.items():
        if " · " in persons[pid] or persons[pid] == "Facebook-felhasználó":  # deleted accounts: the shared label says nothing
            continue  # "Név · Eladó autó": a Marketplace listing's thread, not a human's name
        for word in found_words:
            by_token.setdefault(word, []).append(pid)
    seen: set[tuple[int, int]] = set()
    for word, ids in by_token.items():
        if len(ids) > MAX_NAME_BUCKET:
            continue  # a very common word ("kovács", "anna") cannot anchor a pair on its own
        for index, first in enumerate(ids):
            for second in ids[index + 1:]:
                key = (min(first, second), max(first, second))
                if key in seen:
                    continue
                seen.add(key)
                small, large = sorted((first, second), key=lambda i: (len(tokens[i]), i))
                verdict = compare_names(tokens[small], tokens[large], rare=lambda w: len(by_token.get(w, ())) <= 40)
                if verdict is None:
                    continue
                kind, links = verdict
                if kind == "same":
                    shown = f"„{persons[first]}”" if persons[first] == persons[second] else f"„{persons[first]}” és „{persons[second]}”"
                    reason = f"azonos név: {shown}"
                elif kind == "similar":
                    parts = ", ".join(f"„{words[small].get(x, x)}” ≈ „{words[large].get(y, y)}” ({LINK_LABELS[how]})" for x, y, how in links)
                    reason = f"hasonló név: „{persons[small]}” – „{persons[large]}”; {parts}"
                else:
                    reason = f"a(z) „{persons[small]}” név része a(z) „{persons[large]}” névnek"
                add(first, second, "weak", reason, rank=NAME_RANK[kind])

    return sorted(pairs.values(), key=lambda s: (s.strength != "strong", s.rank, -len(s.reasons), s.a_id))[:limit]


@dataclass
class SuggestionGroup:
    hub: int                            # the person the pairs share (a single pair: its first person)
    items: list[Suggestion]             # the pairs, each with the other person as b_id
    strength: str                       # strong if any pair is
    ambiguous: bool                     # name-only pairs for one person with 3 or more candidates: at most one can be right


AMBIGUOUS = 3


def group_suggestions(found: list[Suggestion]) -> list[SuggestionGroup]:
    """The pairs gathered around the person they share: "Anna Anna" with each "… Anna" is one decision (which one, if any),
    not ten. A person in two or more pairs becomes a group (the most-paired first); the rest stay single pairs. Order:
    strong groups, then the clear name pairs, then the ambiguous groups (many candidates on a name alone)."""
    degree: dict[int, int] = {}
    for x in found:
        degree[x.a_id] = degree.get(x.a_id, 0) + 1
        degree[x.b_id] = degree.get(x.b_id, 0) + 1
    left = list(found)
    groups: list[SuggestionGroup] = []
    for hub in sorted(degree, key=lambda i: (-degree[i], i)):
        mine = [x for x in left if hub in (x.a_id, x.b_id)]
        if len(mine) < 2:
            continue
        left = [x for x in left if hub not in (x.a_id, x.b_id)]
        items = [x if x.a_id == hub else Suggestion(hub, x.a_id, x.strength, list(x.reasons), x.rank) for x in mine]
        items.sort(key=lambda x: (x.strength != "strong", x.rank, -len(x.reasons), x.b_id))
        strong = any(x.strength == "strong" for x in items)
        groups.append(SuggestionGroup(hub, items, "strong" if strong else "weak", not strong and len(items) >= AMBIGUOUS))
    groups += [SuggestionGroup(x.a_id, [x], x.strength, False) for x in left]
    return sorted(groups, key=lambda g: (g.strength != "strong", g.ambiguous, min(x.rank for x in g.items), -len(g.items), g.hub))


def shared_conversations(db: sqlite3.Connection, ids: set[int]) -> dict[int, set[int]]:
    """For each person: the conversations they have messages in (own, or as a participant)."""
    out: dict[int, set[int]] = {i: set() for i in ids}
    if not ids:
        return out
    marks = ",".join("?" * len(ids))
    for pid, conv in db.execute(
            f"""SELECT person_id, conversation_id FROM message WHERE person_id IN ({marks})
                UNION SELECT mp.person_id, m.conversation_id FROM message_participant mp JOIN message m ON m.id = mp.message_id
                WHERE mp.person_id IN ({marks})""", [*ids, *ids]):
        out[pid].add(conv)
    return out


def dismiss_suggestions(db: sqlite3.Connection, audit: AuditLog, pairs: list[tuple[int, int]], actor: str = "investigator") -> int:
    """Several pairs dismissed at once ("none of these"); each pair logged as a dismissal of its own. Every pair is checked
    first, so a stale list (someone merged meanwhile) dismisses nothing rather than half of it."""
    for first, second in pairs:
        if first == second:
            raise PersonError("Choose two different people.")
        _active_person(db, first)
        _active_person(db, second)
    for first, second in pairs:
        dismiss_suggestion(db, audit, first, second, actor)
    return len(pairs)


def dismiss_suggestion(db: sqlite3.Connection, audit: AuditLog, first: int, second: int, actor: str = "investigator") -> None:
    if first == second:
        raise PersonError("Choose two different people.")
    _active_person(db, first)
    _active_person(db, second)
    low, high = min(first, second), max(first, second)
    db.execute("INSERT OR IGNORE INTO suggestion_dismissal(person_a, person_b, ts) VALUES (?, ?, ?)", (low, high, int(time.time() * 1000)))
    audit.append("person.suggestion.dismiss", {"a": low, "b": high}, actor)
