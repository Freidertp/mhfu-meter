from __future__ import annotations

import json
import subprocess
from typing import Any

from .. import analysis as A
from .. import kitchen
from . import paint as paint_mod
from . import tooltip, uistate, views
from .paint import K, Painter, fmt_int, fmt_time, fnum, hp_color, src_color
from .uistate import MODE_IDS
from .views import _my_player

GAME_CLASS = "PPSSPPSDL"
VIEWS = MODE_IDS
REFRESH_MS = 200
STATUS_TEXT = {
    "no_emulator": "PPSSPP not running",
    "no_game": "No game loaded",
    "unsupported": "Unsupported game",
}
DRILL_MODE = {"attacks": "damage", "part": "parts", "taken": "taken", "cart": "carts", "koattacks": "ko"}


def sanitize(snap: Any) -> dict[str, Any]:
    if not isinstance(snap, dict):
        raise TypeError("snapshot is not a dict")
    out = dict(snap)
    out["status"] = str(snap.get("status") or "no_emulator")
    for key in ("monsters", "sources", "hits"):
        v = snap.get(key)
        out[key] = [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
    for key in ("quest", "compare", "totals"):
        out[key] = snap.get(key) if isinstance(snap.get(key), dict) else None
    return out


def _status_line(status: Any) -> str:
    if status in STATUS_TEXT:
        return STATUS_TEXT[status]
    if status == "village":
        return "Waiting for quest"
    return str(status)


def use_state_theme(state: dict[str, Any]) -> None:
    th = paint_mod.use(state.get("theme"))
    if state.get("font"):
        f = state["font"]
        paint_mod.use(
            th.variant(
                font=f + ", " + th.font,
                font_num=f + ", " + (th.font_num or th.font),
                font_title=f + ", " + (th.font_title or th.font),
            )
        )


def render(cr: Any, state: dict[str, Any], width: float, opacity: float, draw: bool = True) -> float:
    uistate.ensure(state)
    use_state_theme(state)
    snap = state["snap"]
    status = snap["status"]
    p = Painter(cr, width, opacity, draw)
    p.hover = state.get("hover")
    p.ranks = bool(state.get("rank_numbers")) or K.force_ranks
    p.sources = snap["sources"]
    if draw:
        height = state.get("hint_h")
        if height is None:
            height = render(cr, state, width, opacity, draw=False)
        p.call("draw_panel", width, height, opacity)

    main = [m for m in snap["monsters"] if m.get("large", True)] or snap["monsters"]
    live = status in ("quest", "ended")
    state["title_h"] = K.title_h

    if state["compact"]:
        h = K.compact_h
        th = h - 6
        if live and main:
            m = main[0]
            pct = max(0.0, min(100.0, fnum(m.get("pct"))))
            me = next((s for s in snap["sources"] if s.get("local")), None)
            p.text(f"{m.get('name', '?')}", K.pad, 0, th, 11.5, True, w=width * 0.36, role="title")
            p.text(f"{pct:.0f}%", K.pad + width * 0.36 + 4, 0, th, 11, True, hp_color(pct), w=36, align="r")
            if me:
                nums = f"{fmt_int(me.get('damage'))}  {fnum(me.get('dps')):.1f}/s"
                nw = p.measure(nums, 11, role="num") + 2
                p.text(nums, width - K.pad, 0, th, 11, False, K.txt, align="r", role="num")
                lab = str(me.get("label") or "You")
                nmax = max(
                    20, width - K.pad - nw - 8 - (K.pad + width * 0.36 + 44) - (K.icon_w + 2 if me.get("weapon") else 0)
                )
                lw = min(nmax, p.measure(lab, 11, True) + 2)
                lx = width - K.pad - nw - 6 - lw
                p.text(lab, lx, 0, th, 11, True, K.txt, w=lw)
                if me.get("weapon"):
                    p.icon(me["weapon"], lx - 2 - K.icon_w, 0, th, src_color(me.get("id")), 1.0)
            p.call("draw_hp_bar", K.pad, th + 1, width - 2 * K.pad, 3, pct, hp_color(pct), False)
        else:
            p.text(_status_line(status), K.pad, 0, th, 11, False, K.dim, w=width - 2 * K.pad)
        state["hdr_bottom"] = h
        state["regions"], state["menu_regions"], state["tips"], state["tip_rows"] = [], [], {}, {}
        state["_clipped"] = p.clipped
        return h

    cx = views.Ctx(state)
    view = state["view"]
    drill = state.get("drill")
    if drill and DRILL_MODE.get(drill[0]) != view:
        drill = state["drill"] = None
    shown_live = live or cx.saved
    geo = views.title_bar(p, state, cx, live)
    y = K.title_h + 4
    y += views.chips_row(p, state, cx, live, y)
    ml = kitchen.meal_line((state.get("saved") or {}).get("meal")) if cx.saved else None
    if ml:
        p.text(ml, K.pad + 2, y, 15, 9.5, False, K.dim, w=width - 2 * K.pad - 4)
        y += 16

    if not shown_live and status in STATUS_TEXT and view != "history":
        y += p.message(STATUS_TEXT[status], y + 2, 30)
    elif not shown_live and status == "village" and view == "damage" and not drill:
        y = _idle_view(p, snap, state, cx, y)
    else:
        if drill and status == "quest" and not cx.saved and main:
            y += p.hp_block(main[0], y, []) + 4
        elif views.quest_summary(state, cx) and view == "damage":
            pass
        elif shown_live and not cx.saved and not drill and view not in views.NO_HP_MODES:
            for m in main[:2]:
                y += p.hp_block(m, y, _bars(snap, m)) + 2
            if not main:
                y += p.message("No target", y)
            y += 2
        y = _body(p, state, cx, y, view, drill, live)
    bottom = views.dropdown(p, state, cx, geo)
    state["hdr_bottom"] = K.title_h
    state["regions"], state["menu_regions"], state["tips"] = p.regions, p.menu_regions, p.tips
    state["tip_rows"] = p.tip_rows
    state["_clipped"] = p.clipped
    if draw and state.get("tip_inpanel"):
        tooltip.draw_inpanel(cr, state, width, max(y + K.pad, bottom + K.pad))
    return max(y + K.pad, bottom + K.pad)


def _bars(snap: dict[str, Any], m: dict[str, Any]) -> list[Any]:
    try:
        mon = ((snap.get("log") or {}).get("monsters") or {}).get(m.get("key"))
        return A.status_bars(mon, (snap.get("quest") or {}).get("elapsed_s") or 0) if mon else []
    except Exception:
        return []


def _body(
    p: Painter, st: dict[str, Any], cx: views.Ctx, y: float, view: str, drill: tuple[Any, ...] | None, live: bool
) -> float:
    if drill:
        kind, arg = drill[0], drill[1] if len(drill) > 1 else None
        if kind == "attacks":
            return views.view_attacks(p, st, cx, y, arg)
        if kind == "koattacks":
            return views.view_attacks(p, st, cx, y, arg, ko_only=True)
        if kind == "part":
            return views.view_part_who(p, st, cx, y, arg)
        if kind == "taken":
            return views.view_taken_drill(p, st, cx, y, arg)
        if kind == "cart":
            return views.view_cart_drill(p, st, cx, y, arg)
    if view == "damage":
        return views.view_damage(p, st, cx, y)
    if view == "attacks":
        return views.view_attacks(p, st, cx, y, cx.local) if not cx.is_session else views._not_session(p, y)
    if view == "hits":
        return views.view_hits(p, st, cx, y, live)
    if view == "history":
        return views.view_history(p, st, cx, y, live)
    fn = {
        "parts": views.view_parts,
        "taken": views.view_taken,
        "carts": views.view_carts,
        "ko": views.view_ko,
        "status": views.view_status,
        "activity": views.view_activity,
        "areas": views.view_areas,
        "timeline": views.view_timeline,
        "compare": views.view_compare,
        "food": views.view_food,
    }.get(view)
    return fn(p, st, cx, y) if fn else y


def _idle_view(p: Painter, snap: dict[str, Any], state: dict[str, Any], cx: views.Ctx, y: float) -> float:
    last = (state.get("history") or [None])[0]
    if not last:
        return y + p.message("Waiting for quest", y + 2, 30)
    p.text("Last quest", K.pad, y, 16, 10, False, K.dim)
    o, ow = A.outcome_word(
        {"outcome": last.get("outcome") or "ended", "captured": last.get("captured"), "partial": last.get("partial")}
    )
    p.text(ow, p.W - K.pad, y, 16, 10, True, K.outcome_colors.get(o, K.dim), align="r")
    y += 18
    tg = ", ".join(str(t) for t in (last.get("targets") or [])) or "?"
    p.text(tg, K.pad, y, 18, 12, True, w=p.W - 2 * K.pad - 60)
    p.text(fmt_time(last.get("duration_s")), p.W - K.pad, y, 18, 11, True, align="r")
    y += 22
    pl = [x for x in (last.get("players") or []) if isinstance(x, dict)]
    top = max([fnum(x.get("damage")) for x in pl] or [0])
    me = _my_player(pl, state)
    any_icon = any(x.get("weapon") for x in pl[:4])
    for i, x in enumerate(pl[:4]):
        y += p.row(
            y,
            {
                "label": str(x.get("label", "?")),
                "local": x is me,
                "color": src_color(f"h{i}"),
                "weapon": x.get("weapon"),
                "frac": fnum(x.get("damage")) / top if top else 0,
                "cells": [
                    cx.n(x.get("damage")),
                    f"{fnum(x.get('pct')):.1f}%",
                    f"{fnum(x.get('dps')):.1f}",
                ],
            },
            (54, 42, 38),
            any_icon=any_icon,
        )
    return y


def _hypr_json(*args: str) -> Any:
    try:
        out = subprocess.run(["hyprctl", *args, "-j"], capture_output=True, text=True, timeout=1.5, check=False)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def game_monitor_name() -> str | None:
    clients, monitors = _hypr_json("clients"), _hypr_json("monitors")
    if not isinstance(clients, list) or not isinstance(monitors, list):
        return None
    for c in clients:
        if c.get("class") == GAME_CLASS and c.get("mapped", True):
            for m in monitors:
                if m.get("id") == c.get("monitor"):
                    return m.get("name")
    return None
