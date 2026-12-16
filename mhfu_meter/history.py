from __future__ import annotations

ROWS = 2


def clamp_off(off, total, rows):
    return max(0, min(int(off or 0), max(0, total - rows)))


def page_label(off, total, rows):
    if total <= 0:
        return "0"
    return "%d-%d of %d" % (off + 1, min(total, off + rows), total)


def session_line(table):
    if not table or not table.get("quests"):
        return None
    rows = table.get("rows") or []
    me = next((r for r in rows if r.get("local")), rows[0] if rows else None)
    carts = int((me or {}).get("carts") or 0)
    return (int(table["quests"]), (me or {}).get("damage", 0), (me or {}).get("dps", 0.0), carts)
