from __future__ import annotations

import copy
import re
from typing import Any

from . import addrs

FPS = addrs.FRAMES_PER_SEC
ANCHOR_TOL_S = 60.0
TIMER_TOL = 20 * FPS
WALL_TOL_S = 120.0
MAX_WANT = 20
WANT_MAX_AGE_S = 2 * 86400
NUM_MAX = 1e15
_ID = re.compile(r"^[0-9]{8}-[0-9]{6}(-[0-9]{1,3})?$")

Record = dict[str, Any]
Key = dict[str, Any]


def is_partial(rec: object) -> bool:
    return bool(isinstance(rec, dict) and rec.get("partial"))


def _num(v: object) -> int | float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= NUM_MAX else None


def _items(v: object) -> list[Any]:
    return v if isinstance(v, list) else []


def quest_key(rec: object) -> Key | None:
    if not isinstance(rec, dict):
        return None
    sp = rec.get("span")
    if not isinstance(sp, dict):
        return None
    span = {k: _num(sp.get(k)) for k in ("wall0", "wall1", "timer0", "timer1")}
    if any(v is None for v in span.values()):
        return None
    mons: list[list[int]] = [
        [int(m["species"]), int(m["max_hp"])]
        for m in _items(rec.get("monsters"))
        if isinstance(m, dict)
        and m.get("large")
        and _num(m.get("species")) is not None
        and _num(m.get("max_hp")) is not None
    ]
    names: list[str] = []
    for p in _items(rec.get("players")):
        if isinstance(p, dict):
            n = p.get("name") or p.get("label")
            if isinstance(n, str) and n and n not in names:
                names.append(n[:32])
    return {"span": span, "mons": mons[:8], "names": names[:8]}


def clean_key(k: object) -> Key | None:
    if not isinstance(k, dict):
        return None
    try:
        rec = {
            "span": k.get("span"),
            "monsters": [
                {"large": True, "species": m[0], "max_hp": m[1]}
                for m in (k.get("mons") or [])[:8]
                if isinstance(m, list) and len(m) == 2
            ],
            "players": [{"name": n} for n in (k.get("names") or [])[:8] if isinstance(n, str)],
        }
    except (TypeError, AttributeError):
        return None
    return quest_key(rec)


def _anchors(span: dict[str, Any], off: float = 0.0) -> tuple[float, float]:
    return (span["wall0"] + off + span["timer0"] / FPS, span["wall1"] + off + span["timer1"] / FPS)


def same_quest(part: Key | None, full: Key | None, off: float = 0.0) -> bool:
    if not part or not full:
        return False
    a, b = part["span"], full["span"]
    if not (b["timer1"] - TIMER_TOL <= a["timer1"] and a["timer0"] <= b["timer0"] + TIMER_TOL):
        return False
    if a["wall0"] > b["wall1"] + off + WALL_TOL_S or a["wall1"] < b["wall0"] + off - WALL_TOL_S:
        return False
    fa = _anchors(b, off)
    lo, hi = min(fa) - ANCHOR_TOL_S, max(fa) + ANCHOR_TOL_S
    if not all(lo <= x <= hi for x in _anchors(a)):
        return False
    if not set(part["names"]) & set(full["names"]):
        return False
    if not (part["mons"] and full["mons"]):
        return True
    return bool({tuple(m) for m in part["mons"]} & {tuple(m) for m in full["mons"]})


def adopt(
    peer_rec: Record,
    partials: list[Record],
    local_name: str | None,
    peer_label: str | None,
    peers: list[str] | None = None,
) -> Record:
    rec = copy.deepcopy(peer_rec)
    rec.pop("partial", None)
    rid = rec.get("id")
    if not (isinstance(rid, str) and _ID.match(rid)):
        rid = min(p["id"] for p in partials)
    rec["id"] = rid
    me = local_name
    if not me:
        for p in partials:
            for pl in _items(p.get("players")):
                if isinstance(pl, dict) and pl.get("local") and pl.get("name"):
                    me = pl["name"]
    if me:
        for k in ("players", "sources"):
            for x in _items(rec.get(k)):
                if isinstance(x, dict) and "local" in x:
                    x["local"] = x.get("name") == me
        hun = (rec.get("log") or {}).get("hunters") if isinstance(rec.get("log"), dict) else None
        if isinstance(hun, dict):
            for h in hun.values():
                if isinstance(h, dict) and "local" in h:
                    h["local"] = h.get("name") == me
    rec.pop("meal", None)
    for p in partials:
        if p.get("meal"):
            rec["meal"] = p["meal"]
            break
    link = dict(rec.get("link") or {}) if isinstance(rec.get("link"), dict) else {}
    link.update({"from_peer": True, "peer": peer_label or link.get("peer")})
    if peers:
        link["peers"] = sorted(peers)
    rec["link"] = link
    rec["supersedes"] = sorted(p["id"] for p in partials)
    return rec


def valid_record(rec: object) -> bool:
    if not isinstance(rec, dict) or not isinstance(rec.get("id"), str):
        return False
    if not isinstance(rec.get("players"), list) or not isinstance(rec.get("started"), str):
        return False
    return quest_key(rec) is not None
