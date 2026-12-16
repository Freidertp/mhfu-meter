from __future__ import annotations

from typing import Any

from .analysis import outcome_word

ROWS = 2


def clamp_off(off: float | None, total: int, rows: int) -> int:
    return max(0, min(int(off or 0), max(0, total - rows)))


def page_label(off: int, total: int, rows: int) -> str:
    if total <= 0:
        return "0"
    return f"{off + 1}-{min(total, off + rows)} of {total}"


def session_line(table: dict[str, Any] | None) -> tuple[int, Any, Any, int] | None:
    if not table or not table.get("quests"):
        return None
    rows = table.get("rows") or []
    me = next((r for r in rows if r.get("local")), rows[0] if rows else None)
    carts = int((me or {}).get("carts") or 0)
    return (int(table["quests"]), (me or {}).get("damage", 0), (me or {}).get("dps", 0.0), carts)


def _species_list(rec: dict[str, Any]) -> list[Any]:
    ts = rec.get("target_species")
    return list(ts) if isinstance(ts, (list, tuple)) else []


def _duration(rec: dict[str, Any]) -> float:
    try:
        return float(rec.get("duration_s") or 0)
    except (TypeError, ValueError):
        return 0.0


def best_clear_ids(records: list[dict[str, Any]]) -> dict[Any, Any]:
    fastest: dict[Any, tuple[float, Any]] = {}
    firsts: set[Any] = set()
    for r in records:
        ts = _species_list(r)
        if not ts:
            continue
        firsts.add(ts[0])
        d = _duration(r)
        if r.get("outcome") != "clear" or r.get("partial") or d <= 0:
            continue
        for s in ts:
            cur = fastest.get(s)
            if cur is None or d < cur[0]:
                fastest[s] = (d, r.get("id"))
    return {s: fastest[s][1] for s in firsts if s in fastest}


def history_word(rec: dict[str, Any], best: dict[Any, Any]) -> tuple[str, str] | None:
    o, ow = outcome_word(rec)
    if o == "clear" and not rec.get("partial"):
        ts = _species_list(rec)
        if ts and best.get(ts[0]) == rec.get("id"):
            return "best", "Best"
    words = {"fail": "Failed", "CAPTURED": "Captured", "abandoned": "Abandoned", "partial": "Partial", "ended": "Ended"}
    w = words.get(ow) or words.get(o)
    return (o, w) if w else None
