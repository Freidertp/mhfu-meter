from __future__ import annotations

from collections.abc import Callable
from typing import Any, overload

from . import ammo as _ammo
from .attacks import attack_name, is_known
from .kitchen import meal_line
from .weapons import WEAPON_NAMES

Json = dict[str, Any]
Rows = list[Json]

STATUS_NAMES = {"poison": "Poison", "ko": "Stun", "s1": "Tranq", "s2": "Sleep", "s4": "Paralysis"}
PHASE_LABELS = ("100-50%", "50-20%", "<20%")
_NONPLAYER = {
    "poison": ("poison", "Poison"),
    "monster": ("monster", "Monsters"),
    "other": ("other", "Other"),
    "remote": ("remote", "Others"),
}


def outcome_word(rec: object) -> tuple[str, str]:
    r = rec if isinstance(rec, dict) else {}
    if r.get("partial"):
        return "partial", "PARTIAL"
    o = str(r.get("outcome") or "")
    if o == "clear" and r.get("captured"):
        return "clear", "CAPTURED"
    return o, o.upper()


@overload
def _num(v: Any) -> float: ...
@overload
def _num(v: Any, d: float) -> float: ...
@overload
def _num(v: Any, d: None) -> float | None: ...
def _num(v: Any, d: float | None = 0) -> float | None:
    if type(v) is int or type(v) is float:
        return v
    try:
        return float(v) if v is not None else d
    except (TypeError, ValueError):
        return d


def _dict(v: object) -> Json:
    return v if isinstance(v, dict) else {}


def _list(v: object) -> list[Any]:
    return v if isinstance(v, list) else []


def _log(log: object) -> Json:
    return log if isinstance(log, dict) else {}


def _hits(log: object) -> Rows:
    return [h for h in _list(_log(log).get("hits")) if isinstance(h, dict)]


def _mons(log: object) -> dict[Any, Json]:
    return {k: v for k, v in _dict(_log(log).get("monsters")).items() if isinstance(v, dict)}


def _hidx(src: object) -> int | None:
    if isinstance(src, str) and src[:1] == "h" and src[1:].isdigit():
        return int(src[1:])
    return None


def _lab(labels: object, src: str) -> tuple[str, str, bool, Any]:
    e = _dict(_dict(labels).get(src))
    kind, label = e.get("kind"), e.get("label")
    if not label:
        if src in _NONPLAYER:
            kind, label = kind or _NONPLAYER[src][0], _NONPLAYER[src][1]
        else:
            i = _hidx(src)
            label = f"P{i + 1}" if i is not None else str(src)
    if not kind:
        kind = _NONPLAYER[src][0] if src in _NONPLAYER else ("player" if _hidx(src) is not None else "other")
    return kind, label, bool(e.get("local")), e.get("weapon")


def _empty_log() -> Json:
    return {"v": 1, "hits": [], "monsters": {}, "hunters": {}, "taken": [], "faints": []}


def _pct(a: float, b: float) -> float:
    return round(100.0 * a / b, 1) if b else 0.0


def _phase(h: Json, mons: dict[Any, Json]) -> int | None:
    m = mons.get(h.get("m"))
    if not m:
        return None
    mx = _num(m.get("max_hp"))
    hpb = h.get("hpb")
    if mx <= 0 or hpb is None:
        return None
    v = _num(hpb) * 100.0
    if v > 50.0 * mx:
        return 0
    return 1 if v >= 20.0 * mx else 2


def _parse_seg(seg_id: object) -> tuple[str | None, str | None, int | None]:
    if seg_id == "quest" or seg_id is None:
        return "quest", None, None
    if not isinstance(seg_id, str):
        return None, None, None
    if seg_id.startswith("m:") and len(seg_id) > 2:
        return "m", seg_id[2:], None
    if seg_id.startswith("p:"):
        key, _, ph = seg_id[2:].rpartition(":")
        if key and ph in ("0", "1", "2"):
            return "p", key, int(ph)
    return None, None, None


def _unique_names(mons: dict[Any, Json], only_large: bool = True) -> dict[str, str]:
    seen: dict[str, int] = {}
    out: dict[str, str] = {}
    for k, m in mons.items():
        if only_large and not m.get("large"):
            continue
        nm = str(m.get("name") or "Monster")
        seen[nm] = seen.get(nm, 0) + 1
        out[k] = nm if seen[nm] == 1 else f"{nm} {seen[nm]}"
    return out


def log_of(obj: object) -> Json:
    if not isinstance(obj, dict):
        return _empty_log()
    lg = obj.get("log")
    if isinstance(lg, dict):
        return lg
    return _convert_old(obj)


def _convert_old(rec: Json) -> Json:
    out = _empty_log()
    out["old"] = True
    mons: dict[Any, Json] = {}
    for m in _list(rec.get("monsters")):
        if not isinstance(m, dict):
            continue
        nm = str(m.get("name") or "Monster")
        e = mons.get(nm)
        if e is None:
            mons[nm] = {
                "name": nm,
                "species": m.get("species"),
                "large": bool(m.get("large")),
                "max_hp": _num(m.get("max_hp")),
                "first_t": None,
                "death_t": None,
                "dead": bool(m.get("dead")),
                "rage": [],
                "hp": [],
            }
        else:
            e["max_hp"] += _num(m.get("max_hp"))
            e["dead"] = e["dead"] and bool(m.get("dead"))
    cum: dict[Any, float] = {}
    hunters: Json = {}
    for s in _list(rec.get("sources")):
        if isinstance(s, dict):
            i = _hidx(s.get("id"))
            if i is not None:
                hunters[str(i)] = {
                    "weapon": s.get("weapon"),
                    "name": s.get("name"),
                    "local": bool(s.get("local")),
                    "hp_max": None,
                    "drawn_s": None,
                }
    for h in _list(rec.get("hits")):
        if not isinstance(h, dict):
            continue
        name = h.get("monster")
        name = name if isinstance(name, str) and name else None
        dmg = _num(h.get("dmg"))
        pre = bool(h.get("pre"))
        t = _num(h.get("t"))
        m = mons.get(name) if name else None
        hpb = None
        if m is not None:
            used = cum.get(name, 0)
            hpb = max(0, m["max_hp"] - used) if m["max_hp"] else None
            cum[name] = used + dmg
            if not pre and dmg > 0:
                if m["first_t"] is None:
                    m["first_t"] = t
                m["last_t"] = t
        src = h.get("source")
        out["hits"].append(
            {
                "t": t,
                "src": src if isinstance(src, str) else "other",
                "m": name,
                "part": h.get("part"),
                "raw": _num(h.get("raw")),
                "dmg": dmg,
                "mot": int(_num(h.get("motion"))),
                "dt": int(_num(h.get("dtype"))),
                "crit": int(_num(h.get("crit"))),
                "ko": _num(h.get("ko")),
                "pre": pre,
                "syn": bool(h.get("synced")),
                "est": bool(h.get("est")),
                "sec": 0,
                "hpb": hpb,
            }
        )
        i = _hidx(src)
        if i is not None and str(i) not in hunters:
            hunters[str(i)] = {"weapon": h.get("weapon"), "name": None, "local": False, "hp_max": None, "drawn_s": None}
    for m in mons.values():
        if m["dead"] and m.get("last_t") is not None:
            m["death_t"] = m["last_t"]
        m.pop("last_t", None)
    out["monsters"] = mons
    out["hunters"] = hunters
    for f in _list(rec.get("faints")):
        if isinstance(f, dict):
            out["faints"].append({"t": _num(f.get("t")), "index": int(_num(f.get("index"))), "m": None, "log": []})
    return out


def labels_of(obj: object) -> dict[Any, Json]:
    out: dict[Any, Json] = {}
    if not isinstance(obj, dict):
        return out
    hunters = _dict(_dict(obj.get("log")).get("hunters"))
    for s in _list(obj.get("sources")):
        if not isinstance(s, dict) or not isinstance(s.get("id"), str):
            continue
        sid = s["id"]
        w = s.get("weapon")
        if not w:
            i = _hidx(sid)
            w = _dict(hunters.get(str(i))).get("weapon") if i is not None else None
        out[sid] = {
            "label": "Felyne" if s.get("label") == "Comrade" else s.get("label") or _lab({}, sid)[1],
            "local": bool(s.get("local")),
            "kind": s.get("kind") or _lab({}, sid)[0],
            "weapon": w or None,
            "name": s.get("name"),
        }
    for k, hv in hunters.items():
        if not str(k).isdigit() or not isinstance(hv, dict):
            continue
        sid = f"h{int(k)}"
        if sid in out:
            continue
        fel = bool(hv.get("felyne"))
        out[sid] = {
            "label": (hv.get("name") or "Felyne") if fel else hv.get("name") or f"P{int(k) + 1}",
            "local": bool(hv.get("local")),
            "kind": "comrade" if fel else "player",
            "weapon": hv.get("weapon") or None,
            "name": hv.get("name"),
        }
    return out


def segments(log: object) -> Rows:
    log = _log(log)
    mons = _mons(log)
    names = _unique_names(mons)
    if not names:
        return [{"id": "quest", "label": "Quest"}]
    has: dict[str, set[int | None]] = {}
    for h in _hits(log):
        k = h.get("m")
        if k in names:
            has.setdefault(k, set()).add(_phase(h, mons))
    out = [{"id": "quest", "label": "Quest"}]
    for k, nm in names.items():
        if k not in has:
            continue
        out.append({"id": "m:" + k, "label": nm})
        out.extend({"id": f"p:{k}:{ph}", "label": f"{nm} {PHASE_LABELS[ph]}"} for ph in (0, 1, 2) if ph in has[k])
    return out


def seg_hits(log: object, seg_id: object) -> Rows:
    kind, key, ph = _parse_seg(seg_id)
    hs = _hits(log)
    if kind == "quest":
        return hs
    if kind == "m":
        return [h for h in hs if h.get("m") == key]
    if kind == "p":
        mons = _mons(log)
        return [h for h in hs if h.get("m") == key and _phase(h, mons) == ph]
    return []


def _end_time(log: object) -> float:
    t = 0.0
    for h in _hits(log):
        t = max(t, _num(h.get("t")))
    for e in _list(_log(log).get("taken")):
        if isinstance(e, dict):
            t = max(t, _num(e.get("t")))
    return t


def _window_from(log: object, kind: str, key: str | None, hits: Rows) -> tuple[float, float]:
    live = [_num(h.get("t")) for h in hits if not h.get("pre")]
    cw = _list(_log(log).get("combat"))
    if kind == "quest" and len(cw) == 2:
        return float(_num(cw[0])), max(float(_num(cw[0])), float(_num(cw[1])))
    if kind == "quest":
        t0 = min(live) if live else 0.0
        mons = _mons(log)
        large = [m for m in mons.values() if m.get("large")]
        if large and all(m.get("death_t") is not None for m in large):
            t1 = max(_num(m["death_t"]) for m in large)
        else:
            t1 = max(live) if live else 0.0
            for e in _list(_log(log).get("taken")):
                if isinstance(e, dict):
                    t1 = max(t1, _num(e.get("t")))
    elif kind == "m":
        m = _dict(_mons(log).get(key))
        t0 = _num(m["first_t"]) if m.get("first_t") is not None else min(live) if live else 0.0
        t1 = _num(m["death_t"]) if m.get("death_t") is not None else (max(live) if live else t0)
    else:
        if not live:
            return 0.0, 0.0
        t0, t1 = min(live), max(live)
    t1 = max(t1, t0)
    return float(t0), float(t1)


def seg_window(log: object, seg_id: object) -> tuple[float, float]:
    kind, key, _ = _parse_seg(seg_id)
    if kind is None:
        return 0.0, 0.0
    return _window_from(log, kind, key, seg_hits(log, seg_id))


def quest_times(log: object) -> Json | None:
    cw = _list(_log(log).get("combat"))
    if len(cw) == 2:
        a, b = float(_num(cw[0])), float(_num(cw[1]))
    else:
        live = [_num(h.get("t")) for h in _hits(log) if not h.get("pre")]
        if not live:
            return None
        a, b = seg_window(log, "quest")
        a = min(live)
    return {"search_s": round(max(0.0, a), 1), "fight_s": round(max(0.0, b - a), 1)}


def _agg(hits: Rows) -> dict[Any, Json]:
    agg: dict[Any, Json] = {}
    for h in hits:
        src = h.get("src")
        a = agg.get(src)
        if a is None:
            a = agg[src] = {
                "damage": 0,
                "live": 0,
                "hits": 0,
                "max": 0,
                "min": None,
                "ad": 0,
                "an": 0,
                "crits": 0,
                "negs": 0,
                "ko": 0,
                "est": 0,
                "syn": 0,
            }
        d = _num(h.get("dmg"))
        a["damage"] += d
        if not h.get("pre"):
            a["live"] += d
            a["hits"] += not h.get("dot")
            a["syn"] += bool(h.get("syn") and not h.get("dot"))
            if not h.get("syn"):
                if d > a["max"]:
                    a["max"] = d
                if d > 0 and (a["min"] is None or d < a["min"]):
                    a["min"] = d
                a["ad"] += d
                a["an"] += 1
            c = h.get("crit")
            if c == 1:
                a["crits"] += 1
            elif c == -1:
                a["negs"] += 1
            a["ko"] += _num(h.get("ko"))
        if h.get("est"):
            a["est"] += d
    return agg


def _rnd(v: float) -> int | float:
    return int(v) if v == int(v) else round(v, 1)


def damage_table(log: object, seg_id: object, labels: object) -> Json:
    hs = seg_hits(log, seg_id)
    kind, key, _ = _parse_seg(seg_id)
    t0, t1 = _window_from(log, kind, key, hs) if kind else (0.0, 0.0)
    combat = max(0.0, t1 - t0)
    agg = _agg(hs)
    total = sum(a["damage"] for a in agg.values())
    rows = []
    for src, a in agg.items():
        if a["damage"] <= 0:
            continue
        k, label, local, weapon = _lab(labels, src)
        n = a["hits"]
        rows.append(
            {
                "id": src,
                "label": label,
                "local": local,
                "kind": k,
                "weapon": weapon,
                "damage": _rnd(a["damage"]),
                "pct": _pct(a["damage"], total),
                "dps": round(a["live"] / max(combat, 1.0), 2) if combat > 0 else 0.0,
                "hits": n,
                "max_hit": _rnd(a["max"]),
                "min_hit": _rnd(a["min"] or 0),
                "avg_hit": round(a["ad"] / a["an"], 1) if a["an"] else 0.0,
                "crit_pct": _pct(a["crits"], n),
                "neg_pct": _pct(a["negs"], n),
                "ko": _rnd(a["ko"]),
                "est": a["est"] > 0,
                "hits_low": k == "player" and a["syn"] > 0,
            }
        )
    rows.sort(key=lambda r: -r["damage"])
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    live = sum(a["live"] for a in agg.values())
    return {
        "rows": rows,
        "total": {
            "damage": _rnd(total),
            "dps": round(live / max(combat, 1.0), 2) if combat > 0 else 0.0,
            "hits": sum(a["hits"] for a in agg.values()),
        },
        "combat_s": round(combat, 1),
    }


def _gunner_ammo(log: object, hits: Rows, src: str, weapon: str | None) -> bool:
    return weapon in ("hbg", "lbg") and any(
        h.get("src") == src and h.get("ammo") is not None and not h.get("pre") for h in hits
    )


def seg_shots(log: object, seg_id: object, hits: Rows | None = None) -> Rows:
    kind, key, _ = _parse_seg(seg_id)
    shots = [x for x in _list(_log(log).get("shots")) if isinstance(x, dict)]
    if kind == "quest":
        return shots
    if kind == "m":
        return [x for x in shots if x.get("m") == key]
    if kind == "p":
        hs = hits if hits is not None else seg_hits(log, seg_id)
        ts = [_num(h.get("t")) for h in hs]
        if not ts:
            return []
        lo, hi = min(ts), max(ts)
        return [x for x in shots if x.get("m") == key and lo <= _num(x.get("t")) <= hi]
    return []


def _attacks_by_ammo(log: object, seg_id: object, src: str, hits: Rows, weapon: str | None) -> Rows:
    groups: dict[Any, Json] = {}
    total = 0.0
    other: Rows = []
    for h in hits:
        if h.get("src") != src:
            continue
        d = _num(h.get("dmg"))
        total += d
        a = h.get("ammo")
        if a is None or h.get("pre"):
            other.append(h)
            continue
        g = groups.get(a)
        if g is None:
            g = groups[a] = {
                "ammo": a,
                "hits": 0,
                "damage": 0,
                "min": None,
                "max": 0,
                "crits": 0,
                "negs": 0,
                "ko": 0,
                "est": False,
                "st": {},
                "asleep": 0,
                "para": 0,
                "shots": 0,
            }
        g["hits"] += 1
        g["damage"] += d
        g["min"] = d if g["min"] is None else min(g["min"], d)
        g["max"] = max(g["max"], d)
        g["ko"] += _num(h.get("ko"))
        c = h.get("crit")
        if c == 1:
            g["crits"] += 1
        elif c == -1:
            g["negs"] += 1
        if h.get("est"):
            g["est"] = True
        ms = int(_num(h.get("ms")))
        g["asleep"] += bool(ms & 2)
        g["para"] += bool(ms & 8)
        for k, v in _dict(h.get("st")).items():
            g["st"][k] = g["st"].get(k, 0) + _num(v)
    for x in seg_shots(log, seg_id, hits):
        if x.get("src") != src or x.get("ammo") is None:
            continue
        a = x["ammo"]
        g = groups.get(a)
        if g is None:
            g = groups[a] = {
                "ammo": a,
                "hits": 0,
                "damage": 0,
                "min": None,
                "max": 0,
                "crits": 0,
                "negs": 0,
                "ko": 0,
                "est": False,
                "st": {},
                "asleep": 0,
                "para": 0,
                "shots": 0,
            }
        g["shots"] += 1
        for k, v in _dict(x.get("st")).items():
            g["st"][k] = g["st"].get(k, 0) + _num(v)
    rows = []
    for g in groups.values():
        n = g["hits"]
        a = g["ammo"]
        rows.append(
            {
                "key": f"a:{a}",
                "ammo": a,
                "name": _ammo.name(a),
                "short": _ammo.short(a),
                "mot": None,
                "mots": [],
                "dt": None,
                "known": True,
                "weapon": weapon,
                "hits": n,
                "damage": _rnd(g["damage"]),
                "pct": _pct(g["damage"], total),
                "min": _rnd(g["min"] or 0),
                "max": _rnd(g["max"]),
                "avg": round(g["damage"] / n, 1) if n else None,
                "crit_pct": _pct(g["crits"], n),
                "neg_pct": _pct(g["negs"], n),
                "ko": _rnd(g["ko"]),
                "est": g["est"],
                "status": {k: _rnd(v) for k, v in g["st"].items() if v},
                "asleep_hits": g["asleep"],
                "para_hits": g["para"],
                "shots": g["shots"] + n,
            }
        )
    rows.extend(_attacks_plain(other, weapon, total))
    rows.sort(key=lambda r: -r["damage"])
    return rows


def attacks(log: object, seg_id: object, src: str) -> Rows:
    idx = _hidx(src)
    weapon = _dict(_dict(_dict(log).get("hunters")).get(str(idx))).get("weapon") if idx is not None else None
    hits = seg_hits(log, seg_id)
    if _gunner_ammo(log, hits, src, weapon):
        return _attacks_by_ammo(log, seg_id, src, hits, weapon)
    total = sum(_num(h.get("dmg")) for h in hits if h.get("src") == src)
    felyne = bool(_dict(_dict(_dict(log).get("hunters")).get(str(idx))).get("felyne")) if idx is not None else False
    rows = _attacks_plain([h for h in hits if h.get("src") == src], weapon, total, felyne)
    rows.sort(key=lambda r: -r["damage"])
    return rows


def _attacks_plain(hits: Rows, weapon: str | None, total: float, felyne: bool = False) -> Rows:
    groups: dict[Any, Json] = {}
    for h in hits:
        d = _num(h.get("dmg"))
        mot = dt = name = None
        known = True
        dot = bool(h.get("dot"))
        if dot:
            key, name = "dot", "Poison"
        elif h.get("pre"):
            key = "pre"
        elif felyne:
            mot, dt = int(_num(h.get("mot"))), int(_num(h.get("dt")))
            name = f"Attack (power {mot})" if mot else "Attack (unknown power)"
            known = False
            key = f"c:{mot}:{dt}"
        elif h.get("syn") and not _num(h.get("mot")):
            key = "sync"
        else:
            mot, dt = int(_num(h.get("mot"))), int(_num(h.get("dt")))
            w = weapon or h.get("weapon")
            name = attack_name(w, mot, dt)
            known = is_known(w, mot, dt)
            key = "n:" + name if known else f"u:{mot}"
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "key": key,
                "mots": {},
                "dt": dt,
                "name": name,
                "known": known,
                "hits": 0,
                "damage": 0,
                "min": None,
                "max": 0,
                "crits": 0,
                "negs": 0,
                "ko": 0,
                "est": key == "sync",
            }
        if mot is not None:
            g["mots"][mot] = g["mots"].get(mot, 0) + 1
        g["damage"] += d
        if dot:
            g["dot"] = True
            if h.get("est"):
                g["est"] = True
            continue
        g["hits"] += 1
        g["min"] = d if g["min"] is None else min(g["min"], d)
        g["max"] = max(g["max"], d)
        g["ko"] += _num(h.get("ko"))
        c = h.get("crit")
        if c == 1:
            g["crits"] += 1
        elif c == -1:
            g["negs"] += 1
        if h.get("est"):
            g["est"] = True
    rows = []
    for g in groups.values():
        n = g["hits"]
        mots = g["mots"]
        top = max(mots, key=lambda m: (mots[m], -m)) if mots else None
        name = g["name"] or {"pre": "Before meter started", "sync": "Estimated (partner's console)"}[g["key"]]
        rows.append(
            {
                "key": g["key"],
                "mot": top,
                "mots": sorted(mots),
                "dt": g["dt"],
                "name": name,
                "known": g["known"],
                "weapon": weapon,
                "hits": n,
                "damage": _rnd(g["damage"]),
                "pct": _pct(g["damage"], total),
                "min": _rnd(g["min"] or 0),
                "max": _rnd(g["max"]),
                "avg": round(g["damage"] / n, 1) if n else 0.0,
                "crit_pct": _pct(g["crits"], n),
                "neg_pct": _pct(g["negs"], n),
                "ko": _rnd(g["ko"]),
                "est": g["est"],
                "dot": bool(g.get("dot")),
            }
        )
    rows.sort(key=lambda r: -r["damage"])
    return rows


def _part_entry(mons: dict[Any, Json], species: Any, part: Any) -> Json | None:
    if not isinstance(part, int) or part < 0:
        return None
    for m in mons.values():
        if m.get("species") != species:
            continue
        for e in _list(m.get("parts")):
            if isinstance(e, dict) and e.get("i") == part:
                return e
    return None


def parts(log: object, seg_id: object, src: str | None = None) -> Rows:
    mons = _mons(log)
    species_name: dict[Any, Any] = {}
    for m in mons.values():
        species_name.setdefault(m.get("species"), m.get("name") or "Monster")
    groups: dict[Any, Json] = {}
    total = 0.0
    for h in seg_hits(log, seg_id):
        if src is not None and h.get("src") != src:
            continue
        mon = mons.get(h.get("m"))
        if mon is None:
            continue
        sp = mon.get("species")
        part = h.get("part")
        key = f"{sp}:{part}"
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "key": key,
                "species": sp,
                "monster": species_name.get(sp, "Monster"),
                "part": part,
                "damage": 0,
                "hits": 0,
                "ad": 0,
                "an": 0,
            }
        d = _num(h.get("dmg"))
        g["damage"] += d
        total += d
        if not h.get("pre") and not h.get("dot"):
            g["hits"] += 1
            if not h.get("syn"):
                g["ad"] += d
                g["an"] += 1
    rows = [
        {
            "key": g["key"],
            "species": g["species"],
            "monster": g["monster"],
            "part": g["part"],
            "damage": _rnd(g["damage"]),
            "pct": _pct(g["damage"], total),
            "hits": g["hits"],
            "avg": round(g["ad"] / g["an"], 1) if g["an"] else 0.0,
        }
        for g in groups.values()
        if g["damage"] > 0
    ]
    for r in rows:
        e = _part_entry(mons, r["species"], r["part"])
        if e is not None:
            r["broken"] = bool(e.get("broken"))
            r["count"] = int(_num(e.get("count")))
            r["dur"] = _num(e.get("dur"))
            r["max"] = _num(e.get("max"))
    rows.sort(key=lambda r: -r["damage"])
    return rows


def ko_table(log: object, seg_id: object, labels: object) -> Rows:
    ko: dict[Any, float] = {}
    for h in seg_hits(log, seg_id):
        if h.get("pre"):
            continue
        v = _num(h.get("kov")) if h.get("kov") is not None else _num(h.get("ko"))
        if v:
            ko[h.get("src")] = ko.get(h.get("src"), 0) + v
    total = sum(v for v in ko.values() if v > 0)
    rows = []
    for src, v in ko.items():
        if v <= 0:
            continue
        _, label, local, _w = _lab(labels, src)
        rows.append({"id": src, "label": label, "local": local, "ko": _rnd(v), "pct": _pct(v, total)})
    rows.sort(key=lambda r: -r["ko"])
    return rows


def _seg_monster(log: object, seg_id: object) -> tuple[str | None, Json | None]:
    mons = _mons(log)
    kind, key, _ = _parse_seg(seg_id)
    if kind in ("m", "p"):
        return (key, mons[key]) if key in mons else (None, None)
    if kind == "quest":
        for k, m in mons.items():
            if m.get("large"):
                return k, m
    return None, None


STATUS_BAR_SLOTS = (
    ("ko", "Stun", "STUNNED", "stun"),
    ("s1", "Tranq", "TRANQUILIZED", "s1"),
    ("s2", "Sleep", "ASLEEP", "s2"),
    ("poison", "Poison", "POISONED", "poison"),
    ("s4", "Paralysis", "PARALYZED", "s4"),
)


def status_bars(mon_log: object, now_t: object, window: float = 4.0) -> Rows:
    m = _dict(mon_log)
    st = _dict(m.get("status"))
    if not st:
        return []
    t_now = _num(now_t)
    recent = set()
    for ev in _list(m.get("events")):
        if isinstance(ev, (list, tuple)) and len(ev) >= 2 and isinstance(ev[1], str):
            t = _num(ev[0], None)
            if t is not None and t_now - window <= t <= t_now:
                recent.add(ev[1])
    out = []
    for slot, name, word, kind in STATUS_BAR_SLOTS:
        v = st.get(slot)
        if not isinstance(v, dict):
            continue
        thr, acc = _num(v.get("thr")), _num(v.get("acc"))
        if thr <= 0:
            continue
        trig = bool(v.get("active")) or kind in recent
        if slot == "s1":
            acc = min(acc, thr)
        if acc <= 0 and not trig:
            continue
        out.append(
            {
                "slot": slot,
                "name": name,
                "word": word,
                "acc": acc,
                "thr": thr,
                "frac": 1.0 if trig else max(0.0, min(1.0, acc / thr)),
                "triggered": trig,
            }
        )
    return out


def statuses(log: object, seg_id: object, labels: object) -> Json:
    log = _log(log)
    _k, m = _seg_monster(log, seg_id)
    mon: Json = {}
    for slot, v in _dict(_dict(m).get("status")).items():
        if isinstance(v, dict):
            acc, thr = _num(v.get("acc")), _num(v.get("thr"))
            tranq = slot == "s1"
            mon[slot] = {
                "name": STATUS_NAMES.get(slot, str(slot)),
                "acc": min(acc, thr) if tranq and thr > 0 else acc,
                "thr": thr,
                "count": int(_num(v.get("count"))),
                "active": bool(v.get("active")),
            }
    agg: dict[Any, Json] = {}
    for h in seg_hits(log, seg_id):
        if h.get("pre"):
            continue
        a = agg.setdefault(h.get("src"), {"poison": 0, "s2": 0, "s4": 0, "ko": 0})
        for slot, n in _dict(h.get("st")).items():
            if slot in a:
                a[slot] += _num(n)
        a["ko"] += _num(h.get("kov")) if h.get("kov") is not None else _num(h.get("ko"))
    rows = []
    for src, a in agg.items():
        if not any(a.values()):
            continue
        _, label, local, _w = _lab(labels, src)
        rows.append(dict(id=src, label=label, local=local, **{k: _rnd(v) for k, v in a.items()}))
    rows.sort(key=lambda r: -(r["poison"] + r["s2"] + r["s4"] + r["ko"]))
    return {"monster": mon, "rows": rows}


def breaks(log: object) -> Rows:
    out: Rows = []
    seen: set[tuple[str, Any]] = set()
    mons = _mons(log)
    for k, m in mons.items():
        for e in _list(m.get("events")):
            if isinstance(e, (list, tuple)) and len(e) >= 4 and e[1] == "break":
                seen.add((k, e[2]))
                out.append({"m": k, "monster": m.get("name") or "Monster", "part": e[2], "t": e[0], "src": e[3]})
        out.extend(
            {
                "m": k,
                "monster": m.get("name") or "Monster",
                "part": p["i"],
                "t": p.get("t"),
                "src": p.get("src"),
            }
            for p in _list(m.get("parts"))
            if (
                isinstance(p, dict)
                and p.get("broken")
                and isinstance(p.get("i"), int)
                and p["i"] >= 0
                and (k, p["i"]) not in seen
            )
        )
    out.sort(key=lambda r: (r["t"] is None, _num(r["t"])))
    return out


def stuns(log: object, key: str | None = None) -> Rows:
    out: Rows = []
    for k, m in _mons(log).items():
        if key is not None and k != key:
            continue
        out.extend(
            {"m": k, "monster": m.get("name") or "Monster", "t": e[0], "src": e[3]}
            for e in _list(m.get("events"))
            if isinstance(e, (list, tuple)) and len(e) >= 4 and e[1] == "stun"
        )
    out.sort(key=lambda r: _num(r["t"]))
    return out


def _taken_rows(log: object, seg_id: object, labels: object) -> tuple[Rows, float]:
    log = _log(log)
    kind, key, _ = _parse_seg(seg_id)
    if kind is None:
        return [], 0.0
    t0, t1 = seg_window(log, seg_id)
    combat = max(0.0, t1 - t0)
    rows: dict[int, Json] = {}

    def row(i: int) -> Json:
        r = rows.get(i)
        if r is None:
            sid = f"h{i}"
            _, label, local, _w = _lab(labels, sid)
            r = rows[i] = {
                "id": sid,
                "label": label,
                "local": local,
                "taken": 0,
                "dtps": 0.0,
                "hits": 0,
                "max_hit": 0,
                "heal": 0,
                "faints": 0,
            }
        return r

    for k in _dict(log.get("hunters")):
        if str(k).isdigit():
            row(int(k))
    for e in _list(log.get("taken")):
        if not isinstance(e, dict):
            continue
        i = e.get("h")
        if not isinstance(i, int):
            continue
        t = _num(e.get("t"))
        if t < t0 - 1e-6 or t > t1 + 1e-6:
            continue
        if kind != "quest" and e.get("m") != key:
            continue
        r = row(i)
        d = _num(e.get("d"))
        if e.get("kind") == "heal" or d > 0:
            r["heal"] += abs(d)
        else:
            r["taken"] += -d
            r["hits"] += 1
            r["max_hit"] = max(r["max_hit"], -d)
    for f in _list(log.get("faints")):
        if not isinstance(f, dict) or not isinstance(f.get("index"), int):
            continue
        t = _num(f.get("t"))
        if t < t0 - 1e-6 or t > t1 + 1e-6:
            continue
        if kind != "quest" and f.get("m") != key:
            continue
        row(f["index"])["faints"] += 1
    out = sorted(rows.items())
    res = []
    for _i, r in out:
        r["dtps"] = round(r["taken"] / max(combat, 1.0), 2) if combat > 0 else 0.0
        for k2 in ("taken", "max_hit", "heal"):
            r[k2] = _rnd(r[k2])
        res.append(r)
    return res, combat


def taken_table(log: object, seg_id: object, labels: object) -> Rows:
    return _taken_rows(log, seg_id, labels)[0]


def carts(log: object, labels: object) -> Rows:
    log = _log(log)
    names = {k: m.get("name") for k, m in _mons(log).items()}
    out = []
    for f in _list(log.get("faints")):
        if not isinstance(f, dict):
            continue
        i = f.get("index")
        sid = f"h{i}" if isinstance(i, int) else None
        _, label, local, _w = _lab(labels, sid) if sid else (None, "?", False, None)
        out.append(
            {
                "t": _num(f.get("t")),
                "index": i,
                "id": sid,
                "label": label,
                "local": local,
                "m": f.get("m"),
                "monster": names.get(f.get("m")),
                "log": _list(f.get("log")),
            }
        )
    return out


def rage_stats(log: object, key: str) -> Json:
    m = _dict(_mons(log).get(key))
    end = m.get("death_t")
    qend = _log(log).get("end")
    end = _num(end) if end is not None else (_num(qend) if qend is not None else _end_time(log))
    start = _num(m.get("first_t")) if m.get("first_t") is not None else 0.0
    durs, now = [], False
    for iv in _list(m.get("rage")):
        if not isinstance(iv, (list, tuple)) or not iv:
            continue
        a = _num(iv[0])
        b = iv[1] if len(iv) > 1 else None
        if b is None:
            now = m.get("death_t") is None
            b = end
        durs.append(max(0.0, _num(b) - a))
    span = max(0.0, end - start)
    up = sum(durs)
    return {
        "uptime_pct": round(min(100.0, 100.0 * up / span), 1) if span > 0 else 0.0,
        "count": len(durs),
        "durations": [round(d, 1) for d in durs],
        "mean_s": round(up / len(durs), 1) if durs else 0.0,
        "enraged_now": now,
    }


def first_hit(log: object, key: str | None = None) -> Json | None:
    best = None
    for h in _hits(log):
        if h.get("pre") or _num(h.get("dmg")) <= 0 or (key is not None and h.get("m") != key):
            continue
        t = _num(h.get("t"))
        if best is None or t < best[0]:
            best = (t, h.get("src"))
    return {"t": best[0], "src": best[1]} if best else None


def killing_blows(log: object) -> Rows:
    mons = _mons(log)
    last: dict[Any, tuple[float, Any]] = {}
    for h in _hits(log):
        k = h.get("m")
        if k in mons and mons[k].get("death_t") is not None and not h.get("pre") and _num(h.get("dmg")) > 0:
            t = _num(h.get("t"))
            if k not in last or t >= last[k][0]:
                last[k] = (t, h.get("src"))
    out = [{"m": k, "name": mons[k].get("name"), "src": s, "t": t} for k, (t, s) in last.items()]
    out.sort(key=lambda r: r["t"])
    return out


def activity(log: object, seg_id: object, labels: object) -> Rows:
    log = _log(log)
    hs = seg_hits(log, seg_id)
    t0, t1 = seg_window(log, seg_id)
    combat = max(0.0, t1 - t0)
    times: dict[Any, list[float]] = {}
    for h in hs:
        s = h.get("src")
        if _hidx(s) is not None and not h.get("pre"):
            times.setdefault(s, []).append(_num(h.get("t")))
    hunters = _dict(log.get("hunters"))
    for k in hunters:
        if str(k).isdigit():
            times.setdefault(f"h{int(k)}", [])
    rows = []
    for s in sorted(times, key=lambda sid: _hidx(sid) or 0):
        ts = sorted(times[s])
        act = 0.0
        for j, t in enumerate(ts):
            act += 1.0
            if j:
                act += min(5.0, t - ts[j - 1])
        _, label, local, _w = _lab(labels, s)
        drawn = _dict(hunters.get(str(_hidx(s)))).get("drawn_s")
        rows.append(
            {
                "id": s,
                "label": label,
                "local": local,
                "active_s": round(act, 1),
                "active_pct": round(min(100.0, 100.0 * act / combat), 1) if combat > 0 else 0.0,
                "drawn_pct": (round(min(100.0, 100.0 * _num(drawn) / combat), 1) if combat > 0 else 0.0)
                if drawn is not None
                else None,
            }
        )
    return rows


def areas(log: object, seg_id: object) -> Rows:
    g: dict[int, list[float]] = {}
    total = 0.0
    for h in seg_hits(log, seg_id):
        if h.get("pre"):
            continue
        sec = int(_num(h.get("sec")))
        d = _num(h.get("dmg"))
        e = g.setdefault(sec, [0, 0])
        e[0] += d
        e[1] += 1
        total += d
    rows = [{"sec": s, "damage": _rnd(v[0]), "pct": _pct(v[0], total), "hits": v[1]} for s, v in g.items()]
    rows.sort(key=lambda r: -r["damage"])
    return rows


def timeline(log: object, key: str, labels: object) -> Json:
    log = _log(log)
    m = _dict(_mons(log).get(key))
    mx = _num(m.get("max_hp"))
    hp = [
        [_num(p[0]), round(100.0 * _num(p[1]) / mx, 1) if mx > 0 else 0.0]
        for p in _list(m.get("hp"))
        if isinstance(p, (list, tuple)) and len(p) >= 2
    ]
    cum: dict[Any, list[list[float]]] = {}
    run: dict[Any, float] = {}
    last_hit = 0.0
    first_hit_t = None
    for h in _hits(log):
        if h.get("m") != key:
            continue
        d = _num(h.get("dmg"))
        t = _num(h.get("t"))
        last_hit = max(last_hit, t)
        if not h.get("pre") and first_hit_t is None:
            first_hit_t = t
        if d <= 0:
            continue
        s = h.get("src")
        run[s] = run.get(s, 0) + d
        cum.setdefault(s, []).append([t, _rnd(run[s])])
    death = m.get("death_t")
    death = _num(death) if death is not None else None
    t1 = death if death is not None else max(last_hit, hp[-1][0] if hp else 0.0)
    t0 = _num(m["first_t"]) if m.get("first_t") is not None else hp[0][0] if hp else first_hit_t or 0.0
    t1 = max(t1, t0)
    rage = []
    for iv in _list(m.get("rage")):
        if isinstance(iv, (list, tuple)) and iv:
            b = iv[1] if len(iv) > 1 and iv[1] is not None else t1
            rage.append([_num(iv[0]), _num(b)])
    return {
        "t0": t0,
        "t1": t1,
        "hp": hp,
        "rage": rage,
        "faints": [_num(f.get("t")) for f in _list(log.get("faints")) if isinstance(f, dict)],
        "death_t": death,
        "cum": cum,
    }


def compare(log: object, seg_id: object, a: str, b: str, labels: object) -> list[tuple[str, Any, Any]]:
    log = _log(log)
    hs = seg_hits(log, seg_id)
    kind, key, _ = _parse_seg(seg_id)
    t0, t1 = _window_from(log, kind, key, hs) if kind else (0.0, 0.0)
    combat = max(0.0, t1 - t0)
    agg = _agg(hs)
    tk = {r["id"]: r for r in taken_table(log, seg_id, labels)}
    act = {r["id"]: r for r in activity(log, seg_id, labels)}
    z = {"damage": 0, "live": 0, "hits": 0, "max": 0, "ad": 0, "an": 0, "crits": 0, "negs": 0, "ko": 0}

    def vals(s: str) -> list[Any]:
        x = agg.get(s, z)
        return [
            x["damage"],
            round(x["live"] / max(combat, 1.0), 2) if combat > 0 else 0.0,
            x["hits"],
            round(x["ad"] / x["an"], 1) if x["an"] else 0.0,
            x["max"],
            _pct(x["crits"], x["hits"]),
            x["ko"],
            _dict(tk.get(s)).get("taken", 0),
            _dict(tk.get(s)).get("faints", 0),
            _dict(act.get(s)).get("active_pct", 0.0),
        ]

    va, vb = vals(a), vals(b)
    names = ("Damage", "DPS", "Hits", "Avg hit", "Max hit", "Crit %", "Stun", "Taken", "Carts", "Active %")
    return [(n, x, y) for n, x, y in zip(names, va, vb)]


def session_table(records: object, labels_fn: Callable[[Json], dict[Any, Json]] = labels_of) -> Json:
    people: dict[Any, Json] = {}
    n = 0
    total = 0
    for rec in _list(records):
        if not isinstance(rec, dict) or rec.get("partial"):
            continue
        n += 1
        log = log_of(rec)
        try:
            labels = labels_fn(rec)
        except Exception:
            labels = {}
        hs = _hits(log)
        t0, t1 = _window_from(log, "quest", None, hs)
        combat = max(0.0, t1 - t0)
        cart_of: dict[str, int] = {}
        for f in _list(log.get("faints")):
            if isinstance(f, dict) and isinstance(f.get("index"), int):
                cart_of[f"h{f['index']}"] = cart_of.get(f"h{f['index']}", 0) + 1
        seen = set()
        for src, a in _agg(hs).items():
            kind, label, local, _w = _lab(labels, src)
            if kind != "player" or a["damage"] <= 0:
                continue
            ident = _dict(labels.get(src)).get("name") or label
            p = people.get(ident)
            if p is None:
                p = people[ident] = {
                    "label": ident,
                    "local": False,
                    "damage": 0,
                    "live": 0,
                    "combat": 0.0,
                    "quests": 0,
                    "carts": 0,
                }
            p["local"] = p["local"] or local
            p["damage"] += a["damage"]
            p["live"] += a["live"]
            if ident not in seen:
                seen.add(ident)
                p["quests"] += 1
                p["combat"] += combat
            p["carts"] += cart_of.get(src, 0)
            total += a["damage"]
    rows = [
        {
            "label": p["label"],
            "local": p["local"],
            "damage": _rnd(p["damage"]),
            "pct": _pct(p["damage"], total),
            "dps": round(p["live"] / max(p["combat"], 1.0), 2) if p["combat"] > 0 else 0.0,
            "quests": p["quests"],
            "carts": p["carts"],
        }
        for p in people.values()
    ]
    rows.sort(key=lambda r: -r["damage"])
    return {"rows": rows, "quests": n, "total": _rnd(total)}


def _my(players: object) -> Json | None:
    ps = [p for p in _list(players) if isinstance(p, dict)]
    for p in ps:
        if p.get("local") is True:
            return p
    for p in ps:
        if p.get("label") == "You":
            return p
    return ps[0] if ps else None


def _runs_for(history: object, species: Any) -> Rows:
    return [
        r
        for r in _list(history)
        if isinstance(r, dict) and not r.get("partial") and species in _list(r.get("target_species"))
    ]


def species_runs(history: object, species: Any) -> Rows:
    runs = _runs_for(history, species)
    runs.sort(key=lambda r: str(r.get("started") or ""))
    out = []
    for r in runs:
        me = _my(r.get("players")) or {}
        out.append(
            {
                "id": r.get("id"),
                "started": r.get("started"),
                "duration_s": _num(r.get("duration_s")),
                "outcome": r.get("outcome"),
                "my_dps": _num(me.get("dps")),
                "my_pct": _num(me.get("pct")),
                "carts": int(_num(r.get("carts"))),
            }
        )
    return out


def best_delta(elapsed_s: object, history: object, species: Any) -> Json | None:
    clears = [
        _num(r.get("duration_s"))
        for r in _runs_for(history, species)
        if r.get("outcome") == "clear" and _num(r.get("duration_s")) > 0
    ]
    if not clears:
        return None
    best = min(clears)
    return {"best_s": best, "delta_s": round(_num(elapsed_s) - best, 1)}


def best_delta_excluding(
    elapsed_s: object, history: object, species: Any, quest_id: object = None, started: object = None
) -> Json | None:
    runs = [
        r
        for r in _list(history)
        if isinstance(r, dict)
        and not (quest_id is not None and r.get("id") == quest_id)
        and not (quest_id is None and started is not None and r.get("started") == started)
    ]
    return best_delta(elapsed_s, runs, species)


def is_hunter_kind(kind: object) -> bool:
    return kind in ("player", "comrade")


def _row_is_hunter(r: Json, labels: object) -> bool:
    return is_hunter_kind(r.get("kind") or _dict(_dict(labels).get(str(r.get("id")))).get("kind"))


def hunters_first(rows: object, labels: object = None) -> Rows:
    rs = [r for r in _list(rows) if isinstance(r, dict)]
    out = [dict(r) for r in rs if _row_is_hunter(r, labels)] + [dict(r) for r in rs if not _row_is_hunter(r, labels)]
    rank = 0
    for r in out:
        if _row_is_hunter(r, labels):
            rank += 1
            r["rank"] = rank
        else:
            r["rank"] = None
    return out


def quest_highlights(
    rows: object, labels: object, stun_count: int, broken_count: int
) -> list[tuple[str, float, str | None]]:
    hunters = [r for r in _list(rows) if isinstance(r, dict) and _row_is_hunter(r, labels)]
    items: list[tuple[str, float, str | None]] = []
    if hunters:
        b = max(hunters, key=lambda r: _num(r.get("max_hit")))
        if _num(b.get("max_hit")) > 0:
            items.append(("Biggest hit", _num(b.get("max_hit")), str(b.get("label") or "")))
    if stun_count > 0:
        items.append(("Stuns", float(stun_count), None))
    if broken_count > 0:
        items.append(("Parts broken", float(broken_count), None))
    return items


def fmt_num(n: object, style: str = "full") -> str:
    v = _num(n)
    try:
        if v != v or v in (float("inf"), float("-inf")):
            return "0"
    except Exception:
        return "0"
    neg = v < 0
    v = abs(v)
    if style != "short":
        s = f"{round(v):,}"
    elif v < 999.5:
        s = str(round(v))
    elif v < 999500:
        k = v / 1000.0
        s = f"{round(k)}k" if k >= 9.95 else (f"{k:.1f}k").replace(".0k", "k")
    else:
        m = v / 1e6
        s = f"{round(m)}M" if m >= 9.95 else (f"{m:.1f}M").replace(".0M", "M")
    return "-" + s if neg and s != "0" else s


def _mmss(s: object) -> str:
    s = int(max(0, _num(s)))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _wname(w: str | None) -> str | None:
    return WEAPON_NAMES.get(w, w) if w else None


def _who(r: Json) -> str:
    w = _wname(r.get("weapon"))
    return "{} [{}]".format(r["label"], w) if w else str(r["label"])


def summary_text(obj: object, seg_id: str | None = "quest", mode: str | None = "damage") -> str:
    try:
        return _summary(obj, seg_id, mode)
    except Exception:
        return "MHFU"


def _summary(obj: object, seg_id: str | None, mode: str | None) -> str:
    obj = obj if isinstance(obj, dict) else {}
    log = log_of(obj)
    labels = labels_of(obj)
    seg_id = seg_id or "quest"
    mode = mode or "damage"
    segs = {s["id"]: s["label"] for s in segments(log)}
    q = _dict(obj.get("quest"))
    if seg_id != "quest" and seg_id in segs:
        title = segs[seg_id]
    else:
        tg: list[Any] = [t for t in _list(obj.get("targets")) if isinstance(t, str)]
        if not tg:
            tg = [m.get("name") for m in _list(obj.get("monsters")) if isinstance(m, dict) and m.get("large")]
        if not tg:
            tg = [m.get("name") for m in _mons(log).values() if m.get("large")]
        title = ", ".join(str(t) for t in tg if t) or "Quest"
    outcome = obj.get("outcome") or q.get("outcome")
    dur = obj.get("duration_s")
    if dur is None:
        dur = q.get("elapsed_s")
    if dur is None:
        dur = seg_window(log, "quest")[1]
    nc = int(_num(obj.get("carts") if "carts" in obj else q.get("carts")))
    head = f"MHFU {title}"
    if outcome:
        captured = (obj.get("captured") or q.get("captured")) and outcome == "clear"
        head += f" ({'captured' if captured else outcome})"
    head += f" {_mmss(dur)}"
    if nc:
        head += f", {nc} cart{'' if nc == 1 else 's'}"
    lines = [head]
    qt = quest_times(log) if seg_id == "quest" else None
    if qt is None and seg_id == "quest" and obj.get("search_s") is not None:
        qt = {"search_s": _num(obj.get("search_s")), "fight_s": _num(obj.get("combat_s"))}
    if qt:
        lines.append("Search {}, fight {}".format(_mmss(qt["search_s"]), _mmss(qt["fight_s"])))
    ml = meal_line(obj.get("meal"))
    if ml:
        lines.append(ml)
    if mode == "taken":
        for i, r in enumerate(sorted(taken_table(log, seg_id, labels), key=lambda r: -_num(r["taken"])), 1):
            if r["taken"] <= 0 and not r["faints"]:
                continue
            _, label, _l, w = _lab(labels, r["id"])
            who = _who({"label": label, "weapon": w})
            s = f"{i}. {who} {fmt_num(r['taken'])} taken, {r['hits']} hits, max {fmt_num(r['max_hit'])}"
            if r["faints"]:
                s += f", {r['faints']} cart{'' if r['faints'] == 1 else 's'}"
            lines.append(s)
    elif mode == "ko":
        for i, r in enumerate(ko_table(log, seg_id, labels), 1):
            lines.append(f"{i}. {r['label']} {fmt_num(r['ko'])} stun ({r['pct']:.1f}%)")
    elif mode == "parts":
        for i, r in enumerate(parts(log, seg_id)[:10], 1):
            lines.append(f"{i}. {r['monster']} part {r['part']} {fmt_num(r['damage'])} ({r['pct']:.1f}%)")
    elif mode.startswith("attacks:"):
        src = mode[8:]
        lines.append(f"{_lab(labels, src)[1]} attacks")
        for i, r in enumerate(attacks(log, seg_id, src)[:10], 1):
            t = "~" if r["est"] else ""
            damage, avg = fmt_num(r["damage"]), fmt_num(r["avg"])
            lines.append(f"{i}. {r['name']}, {r['hits']} hits, {t}{damage} ({r['pct']:.1f}%) avg {t}{avg}")
    else:
        tbl = damage_table(log, seg_id, labels)
        rows = tbl["rows"]
        if rows:
            for r in rows:
                t = "~" if r["est"] else ""
                lines.append(
                    f"{r['rank']}. {_who(r)} {t}{fmt_num(r['damage'])} ({r['pct']:.1f}%) {t}{r['dps']:.1f} DPS"
                )
        else:
            for i, p in enumerate(
                sorted(
                    [p for p in _list(obj.get("players")) if isinstance(p, dict)], key=lambda p: -_num(p.get("damage"))
                ),
                1,
            ):
                who = _who({"label": p.get("name") or p.get("label") or "?", "weapon": p.get("weapon")})
                damage, pct, dps = fmt_num(p.get("damage")), _num(p.get("pct")), _num(p.get("dps"))
                lines.append(f"{i}. {who} {damage} ({pct:.1f}%) {dps:.1f} DPS")
    try:
        bl = breaks(log)
        if bl:
            lines.append(
                "Breaks: "
                + ", ".join(
                    "{} part {}{}{}".format(
                        b["monster"],
                        b["part"],
                        " @ " + _mmss(b["t"]) if b["t"] is not None else "",
                        " ({})".format(_lab(labels, b["src"])[1]) if b["src"] else "",
                    )
                    for b in bl
                )
            )
        sl = stuns(log)
        if sl:
            lines.append(f"Stuns: {len(sl)}")
    except Exception:
        pass
    return "\n".join(lines)
