"""Characteristic words: what a person (or a group, or two persons together) writes about notably more than the rest of
the case – the topics at a glance, and the slang or code words that stand out.

Words are runs of at least three letters, lower-cased; Hungarian filler words, the export's own system texts ("csatlakozott
a videohíváshoz", "üzenet visszavonva") and web-address parts are left out. A scope's words are compared to the rest of the
case with the weighted log-odds ratio with an informative prior (Monroe, Colaresi & Quinn 2008): the z-score says how
much more often the scope uses a word than the rest does, and it does not let a word seen twice outweigh one seen fifty
times. Only words used at least `min_count` times in at least two messages count.

The case-wide counts are kept by the caller (they change only when the messages do); a scope is counted when asked.
Nothing is stored. A word list is a lead to read the messages, not a finding.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass

WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
PRIOR = 500.0          # how strongly the case's own word use is assumed beforehand (at most a tenth of its words)
MIN_COUNT = 3
TOP = 40

# Hungarian filler words (articles, conjunctions, pronouns, common verbs and adverbs), chat fillers, and the words of the
# exports' own system messages; they say nothing about what someone writes about.
STOPWORDS = frozenset("""
a az egy és is nem meg hogy van mert most vagy csak majd kell akkor már azt lesz vagyok igen nagyon nekem nincs volt
fel még itt ezt jól ott mit neked minden lehet mikor így oké hát úgy sem vissza aha vele amit oda legyen mindig volna
hol engem nagy lenne sok jön biztos azért mindegy kellene ami aki ahol amikor amely ennek annak ezért arra erre ebben
abban rá ide oda innen onnan ezek azok ők mi ti ő én te ön önök maga magát magam magad nektek nekünk neki nekik tőle
tőled tőlem tőlünk vagy vagyunk vagytok vannak voltam voltál volt voltunk voltak leszek leszel leszünk lesznek legyen
lett lettem kell kellett kéne lehetne tud tudok tudsz tudunk tudnak tudom tudod tudja tudjuk tudtam tudtad tudta
akar akarok akarsz akarom akarod akarja mond mondta mondtam mondod mondom megy megyek mész megyünk mennek ment mentem
menni jövök jössz jöttem jött gyere gyertek csinál csinálsz csinálok csinálom csinálod látom látod láttam látta
van vannak nincs nincsen sincs sincsen semmi semmit valami valamit valaki valakit minden mindent mindenki senki
sehol mindenhol valahol bármi bármit akármi így úgy ilyen olyan ilyenkor olyankor mennyi ennyi annyi hány ahány
mikor amikor akkor ekkor azóta eddig addig majd mindjárt rögtön most mostanában ma tegnap holnap holnapután reggel este
délután délelőtt éjjel napot nap napja hét héten hetet hónap év éve évben idő ideje időben órakor óra perc percet
de ha hanem pedig viszont tehát vagyis illetve mint mintha ahogy ahogyan hiszen ugyanis sőt se sem sincs csak is
még már mégis mégsem persze talán biztosan biztos tényleg valóban igazán nagyon kicsit picit kissé eléggé elég
túl annyira ennyire szerintem szerinted szerinte szóval tulajdonképpen amúgy egyébként különben aztán utána előtte
alatt felett mellett között között után előtt miatt nélkül szerint helyett iránt felé ellen óta múlva keresztül
való vagyis mert miért hogyan hogy hogyha amennyiben ameddig amíg mialatt mielőtt miután mihelyt
szia sziasztok szió hello helló hali halihó csá csao csőváz puszi pusszi puszipuszi xoxo hehe haha hahaha hihi
jaj juj aha ahha oké okés oks okes okay igen ige jah ja jaja ja-ja nem-nem asszem aszem hmm hm nah na naa
köszi köszönöm köszönjük kösz koszi koszonom köszike köszii kösszi szivesen szívesen bocs bocsi bocsánat sajnálom
jó jól jók rossz szép szépen szuper király tök nagyon
facebook messenger instagram whatsapp telegram viber com hu www https http html php net org link share
csatlakozott videohíváshoz videohívás hanghíváshoz hanghívás hívás felvette véget ért nem fogadott hívást
megosztott üzenet üzenetet visszavonva visszavont exportba írta címét csoportba csoportból csoporthoz hozzáadta
eltávolította elhagyta nevezte átnevezte reagált reakció melléklet mellékletet fénykép fényképet videó videót
hangüzenet hangüzenetet matrica matricát gif gifet elküldött küldött küldte küldtem küldöm küldd
becenevet becenevét becenév beállította állított állította csatlakozott chathez chathoz témát témáját
""".split())


@dataclass
class Term:
    word: str
    count: int            # in the scope
    messages: int         # messages of the scope with it
    rest: int             # in the rest of the case
    z: float              # how much more the scope uses it than the rest (weighted log-odds z-score)


def words(text: str) -> list[str]:
    return [w for w in (m.lower() for m in WORD.findall(URL.sub(" ", text))) if w not in STOPWORDS]


def _texts(db: sqlite3.Connection, where: str = "1", args: list | None = None):
    return db.execute(f"""SELECT m.id, m.body FROM message m WHERE {where} AND m.body <> '' AND m.kind <> 'call'
                          AND m.direction <> 'system'""", args or [])


def case_counts(db: sqlite3.Connection) -> Counter:
    """Every word of the case with its count (the base every scope is compared with)."""
    total: Counter = Counter()
    for _, body in _texts(db):
        total.update(words(body))
    return total


def scope_counts(db: sqlite3.Connection, where: str, args: list) -> tuple[Counter, Counter]:
    """(count, messages with it) of each word in the scope."""
    count: Counter = Counter()
    in_messages: Counter = Counter()
    for _, body in _texts(db, where, args):
        found = words(body)
        count.update(found)
        in_messages.update(set(found))
    return count, in_messages


def characteristic(scope: Counter, in_messages: Counter, total: Counter, *, top: int = TOP, min_count: int = MIN_COUNT) -> list[Term]:
    """The scope's words that it uses notably more than the rest of the case, the strongest first."""
    n_scope = sum(scope.values())
    n_total = sum(total.values())
    n_rest = n_total - n_scope
    if not n_scope or n_rest <= 0:
        return []
    prior = min(PRIOR, n_total / 10)         # a small case must not drown in its prior
    out = []
    for w, y_s in scope.items():
        if y_s < min_count or in_messages[w] < 2:
            continue
        y_r = max(0, total.get(w, y_s) - y_s)
        a_w = prior * total.get(w, y_s) / n_total
        d = (math.log((y_s + a_w) / (n_scope + prior - y_s - a_w)) - math.log((y_r + a_w) / (n_rest + prior - y_r - a_w)))
        z = d / math.sqrt(1 / (y_s + a_w) + 1 / (y_r + a_w))
        if z > 1.96:                       # clearly more than the rest, not by chance
            out.append(Term(w, y_s, in_messages[w], y_r, round(z, 2)))
    return sorted(out, key=lambda t: -t.z)[:top]


def person_scope(pid: int) -> tuple[str, list]:
    """The messages a person wrote: in a one-to-one chat the incoming ones, in a group their own (by the sender's account)."""
    return ("""(m.direction = 'in' AND (m.person_id = ? OR m.sender_account_id IN (SELECT account_id FROM contact WHERE person_id = ?)))""",
            [pid, pid])


def users(db: sqlite3.Connection, word: str, limit: int = 20) -> list[dict]:
    """Who writes this word, and how often (the messages they wrote themselves)."""
    word = word.lower()
    like = f"%{word}%"
    per: dict[int, dict] = {}
    for mid, body, pid, name, ts in db.execute(
            """SELECT m.id, m.body, p.id, p.name, m.ts FROM message m JOIN contact c ON c.account_id = m.sender_account_id
               JOIN person p ON p.id = c.person_id
               WHERE m.direction = 'in' AND m.kind <> 'call' AND p.merged_into IS NULL AND lower(m.body) LIKE ?""", (like,)):
        n = words(body).count(word)
        if not n:
            continue
        u = per.setdefault(pid, {"person_id": pid, "person": name, "count": 0, "messages": 0, "first_ts": ts, "last_ts": ts})
        u["count"] += n
        u["messages"] += 1
        u["first_ts"], u["last_ts"] = min(u["first_ts"], ts), max(u["last_ts"], ts)
    return sorted(per.values(), key=lambda u: -u["count"])[:limit]


def shared_characteristic(db: sqlite3.Connection, a: int, b: int, total: Counter, top: int = 30, min_each: int = 2) -> list[dict]:
    """Words the two write together notably more than the rest of the case, used by each of them at least `min_each`
    times: a shared way of talking (a topic, a nickname, a code word)."""
    (wa, ia), (wb, ib) = scope_counts(db, *person_scope(a)), scope_counts(db, *person_scope(b))
    both, in_both = wa + wb, ia + ib
    found = characteristic(both, in_both, total, top=10 * top)
    return [{"word": t.word, "a": wa[t.word], "b": wb[t.word], "rest": t.rest, "z": t.z}
            for t in found if wa[t.word] >= min_each and wb[t.word] >= min_each][:top]


# words in time -----------------------------------------------------------------------------------------------------

EMERGING_AFTER_DAYS = 60       # a word counts as new when the case had been running this long before it first appears
EMERGING_MIN_COUNT = 10
EMERGING_MIN_PERSONS = 2
EXPECTED_BEFORE = 3.0      # uses one would have expected in a person's earlier writing, had the word been theirs already
ACTIVE_BEFORE = 300        # words a person must have written before a word appeared to count as taking it up
EMERGING_TOP = 50
SPREAD_SHOWN = 30


def _writers(db: sqlite3.Connection) -> dict[int, tuple[int, str]]:
    """Account → (person, name) of whoever writes from it (merges followed: the contact points at the live person)."""
    return {acc: (pid, name) for acc, pid, name in db.execute(
        """SELECT c.account_id, p.id, p.name FROM contact c JOIN person p ON p.id = c.person_id WHERE p.merged_into IS NULL""")}


def _month(ts: int) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(ts / 1000, ZoneInfo("Europe/Budapest")).strftime("%Y-%m")


def emerging(db: sqlite3.Connection, *, after_days: int = EMERGING_AFTER_DAYS, min_count: int = EMERGING_MIN_COUNT,
             min_adopters: int = EMERGING_MIN_PERSONS, active_words: int = ACTIVE_BEFORE, top: int = EMERGING_TOP) -> dict:
    """Words that appeared during the case and were taken up. An adopter is a person who, at the rate they use the word
    once they started, would have used it at least `EXPECTED_BEFORE` times in what they had written before (at least
    `active_words` words) – and did not: the word is new to them, not just to the case. That leaves out common words that
    only look new because their users joined the case later or write little. Ranked by the number of adopters."""
    writers = _writers(db)
    written: Counter = Counter()                         # words each person wrote so far
    first: dict[str, tuple[int, int, int | None]] = {}   # word -> (ts, message id, person)
    count: Counter = Counter()
    use: dict[str, dict[int, list]] = {}                 # word -> person -> [first ts, words written before it, uses]
    start = None
    for mid, ts, acc, body in db.execute(
            """SELECT m.id, m.ts, m.sender_account_id, m.body FROM message m WHERE m.body <> '' AND m.kind <> 'call'
               AND m.direction <> 'system' ORDER BY m.ts, m.id"""):
        if start is None:
            start = ts
        who = writers.get(acc, (None, ""))[0]
        found = words(body)
        count.update(found)
        for w in set(found):
            if w not in first:
                first[w] = (ts, mid, who)
            if who is not None:
                u = use.setdefault(w, {}).get(who)
                if u is None:
                    use[w][who] = [ts, written[who], 0]
        if who is not None:
            for w in found:
                use[w][who][2] += 1
            written[who] += len(found)
    if start is None:
        return {"start_ts": None, "items": []}
    names = {pid: name for pid, name in writers.values()}
    limit = start + after_days * 86_400_000
    items = []
    for w, (ts, mid, who) in first.items():
        if ts < limit or count[w] < min_count:
            continue
        # adopters: already writing before the word existed (so they could have used it), took it up later
        adopters = [p for p, (t, before, n) in use.get(w, {}).items() if p != who and t > ts and n >= 2
                    and before >= active_words and n / max(1, written[p] - before) * before >= EXPECTED_BEFORE]
        if len(adopters) < min_adopters:
            continue
        items.append({"word": w, "first_ts": ts, "first_message_id": mid, "first_person_id": who, "first_person": names.get(who, ""),
                      "count": count[w], "persons": len(use.get(w, {})), "adopters": len(adopters)})
    items.sort(key=lambda i: (-i["adopters"], -i["count"], i["first_ts"]))
    return {"start_ts": start, "after_days": after_days, "items": items[:top]}


def word_path(db: sqlite3.Connection, word: str, top_persons: int = 6) -> dict:
    """One word in time: its use per month (in total and by the persons who use it most), and the order it spread in –
    who wrote it first, and when each one after."""
    word = word.lower().strip()
    writers = _writers(db)
    months: dict[str, Counter] = {}
    spread: dict[int | None, dict] = {}
    total = 0
    for mid, ts, acc, body, pid_conv in db.execute(
            """SELECT m.id, m.ts, m.sender_account_id, m.body, m.person_id FROM message m
               WHERE m.body <> '' AND m.kind <> 'call' AND m.direction <> 'system' AND lower(m.body) LIKE ? ORDER BY m.ts, m.id""",
            (f"%{word}%",)):
        n = words(body).count(word)
        if not n:
            continue
        total += n
        who, name = writers.get(acc, (None, ""))
        months.setdefault(_month(ts), Counter())[who] += n
        s = spread.get(who)
        if s is None:
            s = spread[who] = {"person_id": who, "person": name or "(ismeretlen küldő)", "first_ts": ts, "first_message_id": mid,
                               "first_conversation_person_id": pid_conv, "count": 0, "messages": 0}
        s["count"] += n
        s["messages"] += 1
    order = sorted(spread.values(), key=lambda s: s["first_ts"])
    leaders = [s["person_id"] for s in sorted(spread.values(), key=lambda s: -s["count"])[:top_persons]]
    series = []
    if months:
        keys = sorted(months)
        y, m = int(keys[0][:4]), int(keys[0][5:])
        while f"{y:04d}-{m:02d}" <= keys[-1]:
            k = f"{y:04d}-{m:02d}"
            c = months.get(k, Counter())
            series.append({"month": k, "total": sum(c.values()), "by": {str(p): c.get(p, 0) for p in leaders}})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return {"word": word, "count": total, "persons": len(spread), "leaders": [{"person_id": s["person_id"], "person": s["person"]}
            for s in (spread[p] for p in leaders)], "months": series, "spread": order[:SPREAD_SHOWN]}
