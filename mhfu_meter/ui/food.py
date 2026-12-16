from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .. import kitchen
from .paint import K, lerp

if TYPE_CHECKING:
    from .paint import Painter
    from .themes import RGB

Action = tuple[Any, ...]
Tip = tuple[str, str]

TOP_N = 4
B_GROUPS = 6
TRACK = (0.6, 0.8, 1.0)
RULE = (0.75, 0.85, 1.0)


def type_color(t: int) -> RGB:
    if t == 1:
        return lerp(K.red, K.amber, 0.35)
    if t == 3:
        return K.green
    if t == 4:
        return K.amber
    if t == 2:
        return K.accent
    return K.cyan


def effect_color(c: dict[str, Any]) -> RGB:
    e = kitchen.main_effect(c)
    return K.dim if e is None or c["negative"] else type_color(e[0])


def stacked(c: dict[str, Any]) -> bool:
    return not c["negative"] and len(c["effects"]) > 1


def effect_w(p: Painter, c: dict[str, Any], size: float) -> float:
    if stacked(c):
        e = kitchen.ordered_effects(c)
        return (
            max(p.measure(kitchen.one_effect(e[0]), size, True), p.measure(kitchen.one_effect(e[1]), size - 2, True))
            + 2
        )
    return p.measure(c["effect"], size, True) + 2


def effect_cell(p: Painter, xr: float, y: float, h: float, c: dict[str, Any], size: float, alpha: float = 1.0) -> None:
    if not stacked(c):
        p.text(c["effect"], xr, y, h, size, True, effect_color(c), alpha, align="r")
        return
    e = kitchen.ordered_effects(c)
    p.text(kitchen.one_effect(e[0]), xr, y + 1, h * 0.55, size, True, type_color(e[0][0]), alpha, align="r")
    p.text(
        kitchen.one_effect(e[1]),
        xr,
        y + h * 0.5,
        h * 0.45,
        size - 2,
        True,
        type_color(e[1][0]),
        alpha * 0.85,
        align="r",
    )


def _cut(p: Painter, s: str, size: float, bold: bool, maxw: float) -> str:
    if p.measure(s, size, bold) <= maxw:
        return s
    while len(s) > 1 and p.measure(s + "...", size, bold) > maxw:
        s = s[:-1]
    return s.rstrip(" ,+") + "..."


def tag_w(p: Painter, n: int) -> float:
    return p.measure(f"+{n}", 8.5, True) + 12 if n > 0 else 0


def _tag(p: Painter, x: float, y: float, h: float, n: int, alpha: float = 1.0) -> float:
    if n <= 0:
        return 0
    s = f"+{n}"
    w = p.measure(s, 8.5, True) + 8
    th = 13
    ty = y + (h - th) / 2
    p.rect(x + 4, ty, w, th, K.ink, 0.10 * alpha, 0)
    p.text(s, x + 8, ty, th, 8.5, True, K.dim, alpha)
    return w + 4


def pair(
    p: Painter,
    x: float,
    y: float,
    h: float,
    c: dict[str, Any],
    size: float = 11,
    color: RGB | None = None,
    alpha: float = 1.0,
    maxw: float = 999,
) -> None:
    color = K.txt if color is None else color
    l, lm, r, rm = kitchen.pick(c)
    sep = "  +  "
    sw = p.measure(sep, size)
    room = maxw - sw - tag_w(p, lm) - tag_w(p, rm)
    lw, rw = p.measure(l, size) + 1, p.measure(r, size) + 1
    if lw + rw > room:
        half = room / 2
        if lw <= half:
            rw = room - lw
        elif rw <= half:
            lw = room - rw
        else:
            lw = rw = half
    p.text(l, x, y, h, size, False, color, alpha, w=lw)
    x += lw
    x += _tag(p, x, y, h, lm, alpha)
    p.text(sep, x, y, h, size, False, K.dim, alpha * 0.9)
    x += sw
    p.text(r, x, y, h, size, False, color, alpha, w=rw)
    _tag(p, x + rw, y, h, rm, alpha)


def _hover(p: Painter, act: Action, x: float, y: float, w: float, h: float) -> None:
    if act == p.hover:
        p.rect(x, y, w, h, K.ink, 0.07, 0)


def _row_region(p: Painter, act: Action, y: float, h: float, c: dict[str, Any], x0: float | None = None) -> None:
    p.region(K.pad if x0 is None else x0, y, p.W - K.pad, y + h, act)
    p.tip(act, *kitchen.options_tip(c))


def duty(k: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in k.get("chefs") or [] if c.get("on_duty")]


def _more_link(p: Painter, st: dict[str, Any], y: float, n: int, label: str) -> float:
    act = ("food_more",)
    h = 22
    _hover(p, act, K.pad, y, p.W - 2 * K.pad, h)
    s = "Show less" if st.get("food_more") else label % n
    p.text(s, K.pad + 4, y, h, 9.5, False, K.accent if act == p.hover else K.dim)
    if not st.get("food_more"):
        p.tri(K.pad + 14 + p.measure(s, 9.5), y + h / 2, K.dim, 0.8, 2.6)
    p.region(K.pad, y, p.W - K.pad, y + h, act)
    return y + h


def _small_rows(p: Painter, rows: list[dict[str, Any]], y: float, base: int) -> float:
    for i, c in enumerate(rows):
        rh = 30 if stacked(c) else 19
        act = ("food", base + i)
        _hover(p, act, K.pad, y, p.W - 2 * K.pad, rh)
        a = 0.5 if c["negative"] else 0.7 if not c["effects"] else 0.9
        ew = effect_w(p, c, 10)
        pair(p, K.pad + 4, y, rh, c, 10, K.dim if c["negative"] else K.txt, a, maxw=p.W - 2 * K.pad - 8 - ew - 12)
        effect_cell(p, p.W - K.pad - 4, y, rh, c, 10, a)
        _row_region(p, act, y, rh, c)
        y += rh
    return y


def title_chefs(p: Painter, k: dict[str, Any] | None, x: float, rx: float, h: float) -> None:
    chefs = duty(k or {})
    if not chefs or rx - x < 40:
        return
    s = "   ".join(f"{c['name']} Lv{c['level']}" for c in chefs)
    if p.measure(s, 10.5) > rx - x - 4:
        s = f"{chefs[0]['name']} Lv{chefs[0]['level']}   +{len(chefs) - 1}"
    p.text(s, x, 0, h, 10.5, False, K.dim, w=rx - x - 4)
    act = ("food_chefs",)
    p.region(x, 0, min(rx, x + p.measure(s, 10.5) + 4), h, act)
    p.tip(act, "If a chef's skill triggers, the % is which one you get", kitchen.WHIM_NOTE)


def view_a(p: Painter, st: dict[str, Any], k: dict[str, Any], y: float) -> float:
    combos = k["combos"]
    top = [c for c in combos if c["effects"] and not c["negative"]][:TOP_N]
    rest = [c for c in combos if c not in top]
    y += 2
    for i, c in enumerate(top):
        rh = 38 if stacked(c) else 27
        act = ("food", i)
        _hover(p, act, K.pad, y, p.W - 2 * K.pad, rh - 2)
        ew = effect_w(p, c, 12)
        pair(p, K.pad + 4, y, rh - 2, c, 11.5, maxw=p.W - 2 * K.pad - 8 - ew - 14)
        effect_cell(p, p.W - K.pad - 4, y, rh - 2, c, 12)
        p.rect(K.pad, y + rh - 2, p.W - 2 * K.pad, 2, TRACK, 0.10, 0)
        p.rect(p.W - K.pad - ew - 10, y + rh - 2, ew + 10, 2, effect_color(c), 0.85, 0)
        _row_region(p, act, y, rh, c)
        y += rh + 2
    if rest:
        y = _more_link(p, st, y + 1, len(rest), "%d more combinations")
        if st.get("food_more"):
            y = _small_rows(p, rest, y, len(top))
    return y + 2


def view_b(p: Painter, st: dict[str, Any], k: dict[str, Any], y: float) -> float:
    combos = k["combos"]
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    for c in combos:
        if not c["effects"] or c["negative"]:
            continue
        if groups and groups[-1][0] == c["effect"]:
            groups[-1][1].append(c)
        else:
            groups.append((c["effect"], [c]))
    shown = groups[:B_GROUPS]
    in_groups = {id(c) for _e, cs in shown for c in cs}
    rest = [c for c in combos if id(c) not in in_groups]
    lh = 18
    vx = K.pad + 4
    nx = K.pad + 80
    y += 3
    idx = 0
    for gi, (_eff, cs) in enumerate(shown):
        e = kitchen.ordered_effects(cs[0])
        col = type_color(e[0][0])
        bh = max(46 if len(e) > 1 else 34, len(cs) * lh + 6)
        if gi:
            p.rect(K.pad, y, p.W - 2 * K.pad, 1, RULE, 0.10, 0)
        top = y + (bh - (42 if len(e) > 1 else 30)) / 2
        p.text(f"{e[0][1]:+d}", vx, top, 18, 16, True, col, role="num")
        p.text(kitchen.EFFECT_NAMES.get(e[0][0], "Effect"), vx, top + 17, 13, 9, False, K.dim, w=nx - vx - 4)
        if len(e) > 1:
            p.text(kitchen.one_effect(e[1]), vx, top + 29, 13, 9, True, type_color(e[1][0]), 0.85, w=nx - vx - 4)
        ly = y + (bh - len(cs) * lh) / 2
        for c in cs:
            act = ("food", idx)
            _hover(p, act, nx - 6, ly, p.W - K.pad - nx + 6, lh)
            pair(p, nx, ly, lh, c, 11, maxw=p.W - K.pad - 4 - nx)
            _row_region(p, act, ly, lh, c, nx - 6)
            ly += lh
            idx += 1
        y += bh
    if rest:
        p.rect(K.pad, y, p.W - 2 * K.pad, 1, RULE, 0.10, 0)
        n_bad = sum(1 for c in rest if not c["effects"] or c["negative"])
        label = "%d more" if n_bad < len(rest) else "%d more give nothing or lower a stat"
        y = _more_link(p, st, y + 2, len(rest), label)
        if st.get("food_more"):
            y = _small_rows(p, rest, y, idx)
    return y + 2


def avoid_lines(bad: list[dict[str, Any]]) -> list[tuple[str, Tip]]:
    def rep(c: dict[str, Any], side: str) -> str:
        return str(kitchen.pick(c)[0 if side == "l" else 2])

    def names(c: dict[str, Any], side: str) -> list[str]:
        return c["left"] if side == "l" else c["right"]

    count: dict[str, int] = {}
    for c in bad:
        for side in "l" if c["same"] else "lr":
            count[rep(c, side)] = count.get(rep(c, side), 0) + 1
    out: list[tuple[str, Tip]] = []
    used: set[int] = set()
    for key, n in sorted(count.items(), key=lambda kv: -kv[1]):
        if n < 2:
            break
        group = [c for c in bad if id(c) not in used and not c["same"] and key in (rep(c, "l"), rep(c, "r"))]
        if len(group) < 2:
            continue
        others = [(rep(c, "r"), names(c, "r")) if rep(c, "l") == key else (rep(c, "l"), names(c, "l")) for c in group]
        full = next(names(c, "l") if rep(c, "l") == key else names(c, "r") for c in group)
        used.update(id(c) for c in group)
        alts = list(full[1:]) + [n for o in others for n in o[1][1:]]
        out.append(("{} with {}".format(key, ", ".join(o[0] for o in others)), _avoid_tip(group, alts)))
    for c in bad:
        if id(c) not in used:
            l, _a, r, _b = kitchen.pick(c)
            out.append((f"{l} + {r}", kitchen.options_tip(c)))
    return out


def _avoid_tip(group: list[dict[str, Any]], alts: list[str]) -> Tip:
    stats: list[str] = []
    for c in group:
        for t, v in c["effects"]:
            n = kitchen.EFFECT_NAMES.get(t, "a stat")
            if v < 0 and n not in stats:
                stats.append(n)
    l1 = "Lowers " + (" and ".join(stats) if stats else "a stat")
    return (l1 + ", the same with:", ", ".join(alts)) if alts else (l1, "")


def view_c(p: Painter, st: dict[str, Any], k: dict[str, Any], y: float) -> float:
    combos = k["combos"]
    shown = [c for c in combos if not c["negative"]]
    bad = [c for c in combos if c["negative"]]
    size = 10.5
    x0 = K.pad + 4
    xr = p.W - K.pad - 4
    ew = max([effect_w(p, c, size) for c in shown] + [50])
    c1 = 0.0
    for c in shown:
        l, lm, _r, _rm = kitchen.pick(c)
        c1 = max(c1, p.measure(l, size) + tag_w(p, lm))
    c1 = min(c1 + 14, (xr - x0 - ew) * 0.5)
    chefs = duty(k)
    p.text(
        _cut(p, "   ".join(f"{c['name']} Lv{c['level']}" for c in chefs), 11, True, xr - x0),
        x0,
        y,
        20,
        11,
        True,
        K.txt,
    )
    y += 21
    p.label("Ingredients", x0, y, 13)
    p.label("Effect", xr, y, 13, w=80, align="r")
    y += 14
    p.rect(K.pad, y, p.W - 2 * K.pad, 1, RULE, 0.14, 0)
    y += 2
    prev_none = False
    for i, c in enumerate(shown):
        none = not c["effects"]
        rh = 31 if stacked(c) else 17 if none else 20
        if none and not prev_none and i:
            p.rect(x0, y + 1, xr - x0, 1, RULE, 0.07, 0)
            y += 3
        prev_none = none
        act = ("food", i)
        _hover(p, act, K.pad, y, p.W - 2 * K.pad, rh)
        a = 0.6 if none else 1.0
        size = 10 if none else 10.5
        l, lm, r, rm = kitchen.pick(c)
        lw = min(p.measure(l, size) + 1, c1 - 4 - tag_w(p, lm))
        p.text(l, x0, y, rh, size, False, K.txt, a, w=lw)
        _tag(p, x0 + lw, y, rh, lm, a)
        rx = x0 + c1
        rlw = min(p.measure(r, size) + 1, xr - ew - 10 - rx - tag_w(p, rm))
        p.text(r, rx, y, rh, size, False, K.txt, a, w=rlw)
        _tag(p, rx + rlw, y, rh, rm, a)
        effect_cell(p, xr, y, rh, c, size, a)
        _row_region(p, act, y, rh, c)
        y += rh
    size = 10.5
    if bad:
        y += 3
        aw = p.measure("Avoid", 9.5, True) + 14
        for j, (text, tip) in enumerate(avoid_lines(bad)):
            act = ("food_avoid", j)
            _hover(p, act, K.pad, y, p.W - 2 * K.pad, 17)
            if not j:
                p.text("Avoid", x0, y, 17, 9.5, True, K.dim, 0.8)
            p.text(text, x0 + aw, y, 17, 9.5, False, K.dim, 0.75, w=xr - x0 - aw)
            p.region(K.pad, y, p.W - K.pad, y + 17, act)
            p.tip(act, *tip)
            y += 17
    return y + 2


VIEWS: dict[str, Callable[[Painter, dict[str, Any], dict[str, Any], float], float]] = {
    "a": view_a,
    "b": view_b,
    "c": view_c,
}
