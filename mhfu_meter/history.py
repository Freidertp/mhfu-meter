from __future__ import annotations

from typing import Any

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
