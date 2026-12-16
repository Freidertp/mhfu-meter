from __future__ import annotations

from typing import Any

from .. import analysis as A
from .paint import WHITE, K, Painter, fnum, hp_color
from .views import Ctx

ICON = 15
NUMS_SIZE = 13
LINE_BAR = 3


def local_row(cx: Ctx) -> dict[str, Any] | None:
    tbl = cx.memo("damage", lambda: A.damage_table(cx.log, "quest", cx.labels), "quest") or {"rows": []}
    rows = tbl["rows"]
    row = next((r for r in rows if r["id"] == cx.local), None)
    return row or next((r for r in rows if r.get("local")), None)


def numbers(cx: Ctx, row: dict[str, Any]) -> str:
    return "{} ({:.1f})".format(cx.n(row["damage"]), fnum(row["dps"]))


def draw(
    p: Painter, state: dict[str, Any], snap: dict[str, Any], main: list[dict[str, Any]], live: bool, status_line: str
) -> float:
    W = p.W
    h = K.compact_h
    pad = K.pad
    if not (live and main):
        p.text(status_line, pad, 0, h - 6, 11, False, K.dim, w=W - 2 * pad)
        return h
    cx = Ctx(state)
    m = main[0]
    pct = max(0.0, min(100.0, fnum(m.get("pct"))))
    dead = bool(m.get("dead")) or fnum(m.get("hp")) <= 0
    by, bh = 3, h - 6
    bw = W - 2 * pad
    gy, gh = (h - 5, 3) if K.hp_bar_h <= LINE_BAR else (by, bh)
    p.call("draw_hp_bar", pad, gy, bw, gh, pct, hp_color(pct), dead)
    for key, alpha in (("capture_pct", 0.9), ("limp_pct", 0.45)):
        v = m.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 100 and not dead:
            p.rect(pad + bw * v / 100.0 - 0.5, gy, 1, gh, K.green if key == "capture_pct" else WHITE, alpha, 0)
    cy = by + bh / 2
    row = local_row(cx)
    nums_left = W - pad - 4
    icon_x = None
    if row:
        nums = numbers(cx, row)
        nw = p.measure(nums, NUMS_SIZE, True, role="num") + 2
        p.text(nums, nums_left, by, bh, NUMS_SIZE, True, K.txt, w=nw, align="r", role="num")
        nums_left -= nw
        if row.get("weapon"):
            icon_x = nums_left - 6 - ICON
    x = pad + 4
    name = str(m.get("name") or "?")
    nw = min(W * 0.34, p.measure(name, 13, True, role="title") + 2)
    p.text(name, x, by, bh, 13, True, K.dim if dead else K.txt, w=nw, role="title")
    x += nw + 8
    ps = "Dead" if dead else f"{pct:.0f}%"
    pw = p.measure(ps, 13, True, role="num") + 2
    p.text(ps, x, by, bh, 13, True, K.dim if dead else K.txt, w=pw, role="num")
    x += pw + 10
    ti = None if dead else p.target_of(m)
    gap = 8
    if ti:
        end = x + p.target_w(ti)
        if icon_x is not None and end > icon_x - gap:
            icon_x = None
        if end > nums_left - gap:
            ti = None
    if icon_x is not None and row:
        p.icon(row["weapon"], icon_x, by, bh, K.local_icon or K.local_edge, 1.0, size=ICON)
    if ti:
        p.target_tag(x, cy, ti)
    return h
