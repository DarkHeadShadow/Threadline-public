"""Figures for the report: the program's charts drawn again from the case when the report is made.

A figure is picked on screen with "+ Jelentésbe" and stored as what it shows – its kind and its settings (whose messages,
which period, which filters) – never as a picture of the screen: the report draws it from the data, as plain inline SVG
(no script, no outside reference), so it prints and stays checkable. The settings travel as one canonical JSON string
(sorted keys), so the same figure picked twice is one item.

Kinds: heatmap (weekday × hour), months (messages per month), network (the owner's contacts and their shared groups),
compare (two persons per month), word (one word per month by its main users).
"""

from __future__ import annotations

import html
import json
import math
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Budapest")
KINDS = {"heatmap": "Hőtérkép (a hét napjai és órái)", "months": "Üzenetek havonta", "network": "Kapcsolati háló",
         "compare": "Két személy havonta", "word": "Egy szó útja"}
DAYS = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
PLATFORMS = {"messenger", "instagram", "whatsapp", "telegram", "viber", "email"}
PLATFORM_LABEL = {"messenger": "Messenger", "instagram": "Instagram", "whatsapp": "WhatsApp", "telegram": "Telegram", "viber": "Viber", "email": "E-mail"}
# one hue light → dark for magnitude (the heatmap); two and six categorical slots, checked for colour-blind separation
RAMP = ("#eef2f6", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#0f4a96")
PAIR = ("#257de0", "#f47230")
SIX = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2")
OTHERS = "#9aa0a8"
INK, MUTED, GRID = "#1c1e23", "#5b6470", "#e3e7ec"
FONT = 'font-family="system-ui, Segoe UI, sans-serif"'


class FigureError(ValueError):
    pass


def _e(v: object) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def canonical(params: dict) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _ints(v, name: str, most: int = 8) -> list[int]:
    if not isinstance(v, list) or not v or len(v) > most or not all(isinstance(x, int) and not isinstance(x, bool) for x in v):
        raise FigureError(f"{name}: 1–{most} szám")
    return sorted(set(v))


def clean(db: sqlite3.Connection, params: dict) -> dict:
    """The figure's settings checked and in their canonical form; refused when they do not fit the case."""
    if not isinstance(params, dict) or params.get("kind") not in KINDS:
        raise FigureError(f"Ismeretlen ábra: {params.get('kind') if isinstance(params, dict) else params}")
    kind = params["kind"]
    out: dict = {"kind": kind}
    for k in ("from_ts", "to_ts"):
        if params.get(k) is not None:
            if not isinstance(params[k], int) or isinstance(params[k], bool):
                raise FigureError(f"{k}: időbélyeg")
            out[k] = params[k]
    if kind in ("heatmap", "months"):
        given = [k for k in ("person_id", "person_ids", "conversation_id") if params.get(k) is not None]
        if len(given) > 1:
            raise FigureError("Egyszerre csak egy: személy, személyek vagy beszélgetés.")
        if params.get("person_id") is not None:
            out["person_id"] = _ints([params["person_id"]], "person_id")[0]
        if params.get("person_ids") is not None:
            out["person_ids"] = _ints(params["person_ids"], "person_ids", 6)
        if params.get("conversation_id") is not None:
            out["conversation_id"] = _ints([params["conversation_id"]], "conversation_id")[0]
        if params.get("platforms"):
            p = sorted(set(params["platforms"])) if isinstance(params["platforms"], list) else None
            if not p or not set(p) <= PLATFORMS:
                raise FigureError("platforms")
            out["platforms"] = p
        if params.get("direction") not in (None, ""):
            if params["direction"] not in ("in", "out", "system"):
                raise FigureError("direction")
            out["direction"] = params["direction"]
        if params.get("marked_only"):
            out["marked_only"] = True
        if params.get("attachments_only"):
            out["attachments_only"] = True
    elif kind == "network":
        limit = params.get("limit", 30)
        if not isinstance(limit, int) or not 3 <= limit <= 120:
            raise FigureError("limit: 3–120")
        out["limit"] = limit
    elif kind == "compare":
        a, b = params.get("a"), params.get("b")
        if not all(isinstance(x, int) and not isinstance(x, bool) for x in (a, b)) or a == b:
            raise FigureError("Két különböző személy kell.")
        out["a"], out["b"] = min(a, b), max(a, b)
    elif kind == "word":
        word = str(params.get("word", "")).strip().lower()
        if not 3 <= len(word) <= 60:
            raise FigureError("word: 3–60 betű")
        out["word"] = word
    for pid in [out.get("person_id"), *out.get("person_ids", []), out.get("a"), out.get("b")]:
        if pid is not None and db.execute("SELECT 1 FROM person WHERE id = ? AND merged_into IS NULL", (pid,)).fetchone() is None:
            raise FigureError(f"Nincs ilyen személy: #{pid}")
    if out.get("conversation_id") is not None and db.execute("SELECT 1 FROM conversation WHERE id = ?", (out["conversation_id"],)).fetchone() is None:
        raise FigureError(f"Nincs ilyen beszélgetés: #{out['conversation_id']}")
    return out


def _n(v: float) -> str:
    """Hungarian number: thousands apart, decimal comma."""
    text = f"{v:,.1f}" if isinstance(v, float) and v != int(v) else f"{int(v):,}"
    return text.replace(",", " ").replace(".", ",")


def _pct(share: float) -> str:
    return _n(round(share * 100, 1)) + "%"


def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts / 1000, ZONE).strftime("%Y.%m.%d.")


def _names(db: sqlite3.Connection, ids: list[int]) -> list[str]:
    return [(db.execute("SELECT name FROM person WHERE id = ?", (i,)).fetchone() or ["#" + str(i)])[0] for i in ids]


def describe(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    """(title, the settings in words) of a figure."""
    kind = p["kind"]
    scope = []
    if kind in ("heatmap", "months"):
        if "person_id" in p:
            scope.append(_names(db, [p["person_id"]])[0])
        elif "person_ids" in p:
            scope.append("közös idővonal: " + ", ".join(_names(db, p["person_ids"])))
        elif "conversation_id" in p:
            row = db.execute("SELECT title FROM conversation WHERE id = ?", (p["conversation_id"],)).fetchone()
            scope.append(f"beszélgetés: {row[0] if row else '#' + str(p['conversation_id'])}")
        else:
            scope.append("az egész ügy")
        if p.get("platforms"):
            scope.append("csatorna: " + ", ".join(PLATFORM_LABEL.get(x, x) for x in p["platforms"]))
        if p.get("direction"):
            scope.append({"in": "csak kapott", "out": "csak küldött", "system": "csak rendszerüzenet"}[p["direction"]])
        if p.get("marked_only"):
            scope.append("csak megjelöltek")
        if p.get("attachments_only"):
            scope.append("csak melléklettel")
    elif kind == "network":
        scope.append(f"a {p['limit']} legtöbb üzenetet váltó személy")
    elif kind == "compare":
        scope.append(" – ".join(_names(db, [p["a"], p["b"]])))
    elif kind == "word":
        scope.append(f"„{p['word']}”")
    if p.get("from_ts") or p.get("to_ts"):
        scope.append(f"időszak: {_day(p['from_ts']) if p.get('from_ts') else '…'} – {_day(p['to_ts'] - 1) if p.get('to_ts') else '…'}")
    return KINDS[kind], " · ".join(scope)


def _where(p: dict) -> tuple[str, list]:
    clauses, args = ["m.kind <> 'call'"], []
    if "person_id" in p or "person_ids" in p:
        ids = [p["person_id"]] if "person_id" in p else p["person_ids"]
        marks = ",".join("?" * len(ids))
        clauses.append(f"(m.person_id IN ({marks}) OR m.id IN (SELECT message_id FROM message_participant WHERE person_id IN ({marks})))")
        args += ids * 2
    if "conversation_id" in p:
        clauses.append("m.conversation_id = ?")
        args.append(p["conversation_id"])
    if p.get("platforms"):
        clauses.append(f"m.conversation_id IN (SELECT id FROM conversation WHERE platform IN ({','.join('?' * len(p['platforms']))}))")
        args += p["platforms"]
    if p.get("direction"):
        clauses.append("m.direction = ?")
        args.append(p["direction"])
    if p.get("marked_only"):
        clauses.append("m.id IN (SELECT message_id FROM message_mark)")
    if p.get("attachments_only"):
        clauses.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id AND a.name <> 'eredeti.html')")
    if p.get("from_ts") is not None:
        clauses.append("m.ts >= ?")
        args.append(p["from_ts"])
    if p.get("to_ts") is not None:
        clauses.append("m.ts < ?")
        args.append(p["to_ts"])
    return " AND ".join(clauses), args


def _svg_open(w: int, h: int, label: str) -> str:
    return f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{_e(label)}" xmlns="http://www.w3.org/2000/svg" {FONT}>'


def _heatmap(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    from .activity import activity
    where, args = _where(p)
    a = activity(db, where, args)
    if not a.total:
        return "", "Nincs üzenet."
    top = max(max(r) for r in a.grid) or 1
    cw, ch, left, head = 30, 24, 78, 22
    w, h = left + 24 * cw + 4, head + 7 * ch + 40
    out = [_svg_open(w, h, "Üzenetek a hét napjai és órái szerint")]
    for hour in range(24):
        if hour % 3 == 0:
            out.append(f'<text x="{left + hour * cw + 2}" y="{head - 7}" font-size="11" fill="{MUTED}">{hour}</text>')
    for d, row in enumerate(a.grid):
        y = head + d * ch
        out.append(f'<text x="{left - 8}" y="{y + ch / 2 + 4}" text-anchor="end" font-size="12" fill="{INK}">{DAYS[d]}</text>')
        for hour, v in enumerate(row):
            level = 0 if v == 0 else 1 + min(len(RAMP) - 2, int(v / top * (len(RAMP) - 1)))
            out.append(f'<rect x="{left + hour * cw + 1}" y="{y + 1}" width="{cw - 2}" height="{ch - 2}" rx="3" fill="{RAMP[level]}">'
                       f'<title>{DAYS[d]} {hour}–{hour + 1} óra: {v}</title></rect>')
    ly = head + 7 * ch + 14
    out.append(f'<text x="{left}" y="{ly + 11}" font-size="11" fill="{MUTED}">kevesebb</text>')
    for i, c in enumerate(RAMP[1:]):
        out.append(f'<rect x="{left + 58 + i * 20}" y="{ly}" width="18" height="14" rx="3" fill="{c}"/>')
    out.append(f'<text x="{left + 58 + (len(RAMP) - 1) * 20 + 6}" y="{ly + 11}" font-size="11" fill="{MUTED}">több (legfeljebb {_n(top)} egy órában)</text></svg>')
    facts = (f"{_n(a.total)} üzenet, {_day(a.first_ts)} – {_day(a.last_ts)}; legaktívabb: {DAYS[a.peak_day]}, {a.peak_hour}–{a.peak_hour + 1} óra; "
             f"éjjel (0–6 óra) {_pct(a.night_share)}, hétvégén {_pct(a.weekend_share)}; budapesti idő")
    return "".join(out), facts


def _month_axis(keys: list[str]) -> list[str]:
    if not keys:
        return []
    out, (y, m) = [], (int(keys[0][:4]), int(keys[0][5:]))
    while f"{y:04d}-{m:02d}" <= keys[-1]:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _bars(series: list[tuple[str, list[tuple[float, str]]]], label: str, legend: list[tuple[str, str]] | None = None) -> str:
    """Stacked bars per month: series = [(month, [(value, colour), …])]."""
    w, h, left, bottom, top_pad = 900, 230, 50, 26, 12 + (22 if legend else 0)
    totals = [sum(v for v, _ in parts) for _, parts in series]
    top = max(totals) or 1
    plot_w, plot_h = w - left - 6, h - bottom - top_pad
    step = plot_w / max(1, len(series))
    bar = max(1.0, min(step - 2, 28.0))
    out = [_svg_open(w, h, label)]
    if legend:
        x = left
        for name, colour in legend:
            out.append(f'<rect x="{x}" y="2" width="11" height="11" rx="2" fill="{colour}"/><text x="{x + 15}" y="12" font-size="12" fill="{INK}">{_e(name)}</text>')
            x += 22 + 7 * len(name)
    for frac in (0, .5, 1):
        y = top_pad + plot_h * (1 - frac)
        out.append(f'<line x1="{left}" x2="{w - 6}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>'
                   f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">{round(top * frac)}</text>')
    for i, (month, parts) in enumerate(series):
        x = left + i * step + (step - bar) / 2
        y = top_pad + plot_h
        for v, colour in parts:
            if v <= 0:
                continue
            hh = plot_h * v / top
            y -= hh
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{max(hh - (1 if len(parts) > 1 else 0), .8):.1f}" fill="{colour}">'
                       f'<title>{month}: {round(v)}</title></rect>')
        if month.endswith("-01") or i == 0:
            out.append(f'<text x="{left + i * step:.1f}" y="{h - 8}" font-size="11" fill="{MUTED}">{month[:4]}</text>')
    out.append("</svg>")
    return "".join(out)


SHORT_MONTHS = ("jan.", "febr.", "márc.", "ápr.", "máj.", "jún.", "júl.", "aug.", "szept.", "okt.", "nov.", "dec.")


def _month_label(month: str) -> str:
    return f"{month[:4]}. {SHORT_MONTHS[int(month[5:]) - 1]}"


def _months(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    where, args = _where(p)
    counts: dict[str, int] = {}
    for hour, n in db.execute(f"SELECT m.ts / 3600000, COUNT(*) FROM message m WHERE {where} GROUP BY 1", args):
        k = datetime.fromtimestamp(hour * 3600, ZONE).strftime("%Y-%m")
        counts[k] = counts.get(k, 0) + n
    if not counts:
        return "", "Nincs üzenet."
    axis = _month_axis(sorted(counts))
    busiest = max(counts, key=counts.get)
    svg = _bars([(m, [(counts.get(m, 0), PAIR[0])]) for m in axis], "Üzenetek havonta")
    return svg, f"{_n(sum(counts.values()))} üzenet {len(axis)} hónapban; a legtöbb {_month_label(busiest)}: {_n(counts[busiest])}; budapesti idő"


def _compare(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    from .compare import compare
    c = compare(db, p["a"], p["b"])
    months = c["months"]
    if not months:
        return "", "Nincs üzenet."
    w, h, left, bottom, top_pad = 900, 230, 50, 26, 34
    top = max(max(m["a"], m["b"]) for m in months) or 1
    plot_w, plot_h = w - left - 6, h - bottom - top_pad
    x = (lambda i: left + (i * plot_w / max(1, len(months) - 1))) if len(months) > 1 else (lambda i: left + plot_w / 2)
    y = lambda v: top_pad + plot_h * (1 - v / top)  # noqa: E731
    out = [_svg_open(w, h, "Két személy üzenetei havonta")]
    for i, (name, colour) in enumerate(((c["a"]["name"], PAIR[0]), (c["b"]["name"], PAIR[1]))):
        out.append(f'<line x1="{left + i * 220}" x2="{left + i * 220 + 18}" y1="8" y2="8" stroke="{colour}" stroke-width="3"/>'
                   f'<text x="{left + i * 220 + 24}" y="12" font-size="12" fill="{INK}">{_e(name)}</text>')
    for frac in (0, .5, 1):
        out.append(f'<line x1="{left}" x2="{w - 6}" y1="{y(top * frac):.1f}" y2="{y(top * frac):.1f}" stroke="{GRID}"/>'
                   f'<text x="{left - 6}" y="{y(top * frac) + 4:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">{round(top * frac)}</text>')
    for key, colour in (("a", PAIR[0]), ("b", PAIR[1])):
        pts = " ".join(f"{x(i):.1f},{y(m[key]):.1f}" for i, m in enumerate(months))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="2"/>')
    for i, m in enumerate(months):
        if m["month"].endswith("-01") or i == 0:
            out.append(f'<text x="{x(i):.1f}" y="{h - 8}" font-size="11" fill="{MUTED}">{m["month"][:4]}</text>')
    out.append("</svg>")
    o = c["overlap"]
    return "".join(out), (f"{c['a']['name']}: {_n(c['a']['messages'])} üzenet, {c['b']['name']}: {_n(c['b']['messages'])}; "
                          f"mindketten aktívak {_n(o['both_days'])} napon; budapesti idő")


def _word(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    from .terms import word_path
    path = word_path(db, p["word"])
    if not path["count"]:
        return "", f"A(z) „{p['word']}” szó nem fordul elő"
    leaders = path["leaders"]
    series = []
    for m in path["months"]:
        parts = [(m["by"].get(str(l["person_id"]), 0), SIX[i]) for i, l in enumerate(leaders)]
        parts.append((m["total"] - sum(v for v, _ in parts), OTHERS))
        series.append((m["month"], parts))
    legend = [(l["person"], SIX[i]) for i, l in enumerate(leaders)] + ([("többiek", OTHERS)] if path["persons"] > len(leaders) else [])
    first = path["spread"][0]
    return (_bars(series, f"A(z) „{p['word']}” szó havonta", legend),
            f"{_n(path['count'])}× {_n(path['persons'])} személytől; először {first['person']}, {_day(first['first_ts'])}; budapesti idő")


def _network(db: sqlite3.Connection, p: dict) -> tuple[str, str]:
    from .network import contact_network
    net = contact_network(db, p["limit"], from_ts=p.get("from_ts"), to_ts=p.get("to_ts"))
    if not net.nodes:
        return "", "Nincs kapcsolat."
    w, h = 1000, 800
    cx, cy = w / 2, h / 2 - 20
    radius = h / 2 - 110
    nodes = sorted(net.nodes, key=lambda n: (n.primary_group or 0, -n.total))      # group mates side by side
    top = max(n.total for n in nodes) or 1
    pos = {}
    for i, n in enumerate(nodes):
        ang = 2 * math.pi * i / len(nodes) - math.pi / 2
        pos[n.id] = (cx + radius * math.cos(ang), cy + radius * math.sin(ang), ang)
    top_direct = max((n.direct for n in nodes), default=1) or 1
    top_groups = max((e.groups for e in net.edges), default=1) or 1
    out = [_svg_open(w, h, "Kapcsolati háló")]
    for e in net.edges:
        if e.a in pos and e.b in pos:
            (x1, y1, _), (x2, y2, _) = pos[e.a], pos[e.b]
            out.append(f'<path d="M{x1:.1f},{y1:.1f} Q{cx:.1f},{cy:.1f} {x2:.1f},{y2:.1f}" fill="none" stroke="{PAIR[1]}" stroke-opacity=".45" '
                       f'stroke-width="{1 + 3 * e.groups / top_groups:.1f}"><title>közös csoport: {e.groups}</title></path>')
    for n in nodes:
        x, y, _ = pos[n.id]
        if n.direct:
            out.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="{PAIR[0]}" stroke-opacity=".55" '
                       f'stroke-width="{0.8 + 5 * n.direct / top_direct:.1f}"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="22" fill="{INK}"/><text x="{cx}" y="{cy + 40}" text-anchor="middle" font-size="13" font-weight="700" '
               f'fill="{INK}">{_e(", ".join(net.owners) or "a tulajdonos")}</text>')
    for n in nodes:
        x, y, ang = pos[n.id]
        r = 5 + 13 * math.sqrt(n.total / top)
        lx, ly = cx + (radius + r + 8) * math.cos(ang), cy + (radius + r + 8) * math.sin(ang)
        anchor = "start" if math.cos(ang) > 0.2 else "end" if math.cos(ang) < -0.2 else "middle"
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{PAIR[0]}" stroke="#fff" stroke-width="2"><title>{_e(n.name)}: {n.total}</title></circle>'
                   f'<text x="{lx:.1f}" y="{ly + 4:.1f}" text-anchor="{anchor}" font-size="11" fill="{INK}">{_e(n.name)}</text>')
    out.append(f'<line x1="20" x2="44" y1="{h - 30}" y2="{h - 30}" stroke="{PAIR[0]}" stroke-width="3"/><text x="50" y="{h - 26}" font-size="11" fill="{MUTED}">'
               f'négyszemközti beszélgetés a tulajdonossal (vastagság: üzenetszám)</text>'
               f'<line x1="20" x2="44" y1="{h - 12}" y2="{h - 12}" stroke="{PAIR[1]}" stroke-width="3"/><text x="50" y="{h - 8}" font-size="11" fill="{MUTED}">'
               f'közös csoportos beszélgetés (vastagság: közös csoportok száma)</text></svg>')
    return "".join(out), (f"{len(nodes)} személy a {_n(net.people)}-ból; a pont mérete az üzenetszámmal arányos, a közös csoportokban írók egymás mellett")


def render(db: sqlite3.Connection, params: dict) -> tuple[str, str, str, str]:
    """(title, settings in words, svg, facts) of a figure; the svg is empty when there is nothing to draw."""
    p = clean(db, params)
    title, settings = describe(db, p)
    svg, facts = {"heatmap": _heatmap, "months": _months, "compare": _compare, "word": _word, "network": _network}[p["kind"]](db, p)
    return title, settings, svg, facts
