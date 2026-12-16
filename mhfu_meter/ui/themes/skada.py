from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import cairo

from ..paint import K, hp_color
from . import Theme

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB

BAR_BG = (0.3, 0.3, 0.3)
BAR_BG_A = 0.6
BAR_A = 0.85
WIN_A = 0.5
TITLE_A = 0.71


def _a(opacity: float) -> float:
    return min(1.0, WIN_A * opacity / 0.85)


def _panel(p: Painter, w: float, h: float, opacity: float) -> None:
    cr = p.cr
    th = K.title_h if h > K.compact_h else 1
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, _a(opacity))
    cr.rectangle(0, th - 1, w, h - th + 1)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    cr.rectangle(0.5, th - 0.5, w - 1, h - th)
    cr.set_source_rgba(0, 0, 0, 1)
    cr.set_line_width(1)
    cr.stroke()


def _titlebar(p: Painter, w: float, th: float) -> None:
    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, min(1.0, TITLE_A * p.opacity / 0.85))
    cr.rectangle(0, 0, w, th)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    cr.rectangle(0.5, 0.5, w - 1, th - 1)
    cr.set_source_rgba(0, 0, 0, 1)
    cr.set_line_width(1)
    cr.stroke()


def _bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    if has_bar:
        p.rect(x, y, w, h, BAR_BG, BAR_BG_A, 0)
        bw = max(w * frac, K.min_bar_w if frac > 0 else 0)
        p.rect(x, y, bw, h, color, BAR_A, 0)
    if hover:
        p.rect(x, y, w, h, (1, 1, 1), 0.14, 0)


def _hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    p.rect(x, y, w, h, BAR_BG, BAR_BG_A, 0)
    p.rect(x, y, w * pct / 100.0, h, color, BAR_A, 0)


def _chip(p: Painter, x: float, y: float, w: float, h: float, color: RGB) -> None:
    p.rect(x, y, w, h, color, 0.18, 0)


def _menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, (0, 0, 0), 1.0, 0)
    p.rect(x, y, w, h, (0.07, 0.07, 0.07), 0.97, 0)


def _menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, (1, 1, 1), 0.16, 0)


def _footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, (0, 0, 0), 0.7, 0)


def _dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    ty = y + h - 4
    p.rect(x, ty, w, 2, BAR_BG, BAR_BG_A, 0)
    if frac > 0:
        p.rect(x, ty, max(w * frac, 2), 2, K.amber, 0.9, 0)


def _gear(p: Painter, cx: float, cy: float, color: RGB, alpha: float) -> None:
    cr = p.cr
    cr.set_source_rgba(*color, alpha)
    cr.set_line_width(1.6)
    cr.arc(cx, cy, 2.6, 0, 2 * math.pi)
    cr.stroke()
    cr.set_line_width(1.8)
    for i in range(8):
        a = i * math.pi / 4
        cr.move_to(cx + 3.6 * math.cos(a), cy + 3.6 * math.sin(a))
        cr.line_to(cx + 5.3 * math.cos(a), cy + 5.3 * math.sin(a))
    cr.stroke()


def _merge(titles: Sequence[str], cells: Sequence[str]) -> str | None:
    t = list(titles)
    if "%" not in t or len(cells) != len(t) or (not cells[0] and any(cells)):
        return None
    i = t.index("%")
    first = next((k for k, n in enumerate(t) if n in ("Dmg", "Taken", "Stun")), None)
    if first is None:
        return None
    extra = [cells[k] for k, n in enumerate(t) if n == "DPS"]
    extra += [cells[i]]
    extra += [
        "{} hit{}".format(cells[k], "" if cells[k] == "1" else "s") if cells[k] not in ("", "-") else ""
        for k, n in enumerate(t)
        if n == "Hits" and k != first
    ]
    return "{} ({})".format(cells[first], ", ".join(e for e in extra if e))


def _hp_block(p: Painter, m: dict[str, Any], y: float, bars: list[dict[str, Any]]) -> float:
    from ..paint import fmt_int, fnum

    pad, W, rh = K.pad, p.W, K.row_h
    pct = max(0.0, min(100.0, fnum(m.get("pct"))))
    dead = bool(m.get("dead")) or fnum(m.get("hp")) <= 0
    bw = W - 2 * pad
    p.call("draw_hp_bar", pad, y, bw, rh, pct, hp_color(pct), dead)
    for key, alpha in (("capture_pct", 0.9), ("limp_pct", 0.45)):
        v = m.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 100 and not dead:
            p.rect(pad + bw * v / 100.0 - 0.5, y, 1, rh, K.green if key == "capture_pct" else (1, 1, 1), alpha, 0)
    hp = "{} / {} ({:.1f}%)".format(fmt_int(max(0, fnum(m.get("hp")))), fmt_int(m.get("max_hp")), pct)
    if dead:
        hp = "Dead"
    hw = p.measure(hp, K.cell_text_size, True, role="num") + 2
    p.text(hp, W - pad - 4, y, rh, K.cell_text_size, True, K.dim if dead else K.txt, align="r", role="num")
    p.text(
        str(m.get("name") or "?"),
        pad + 4,
        y,
        rh,
        K.row_text_size,
        True,
        K.dim if dead else K.txt,
        w=W - 2 * pad - hw - 14,
    )
    used = rh + K.row_gap
    pois_bar = any(b["slot"] == "poison" and b["triggered"] for b in bars)
    chips = []
    if not dead:
        if m.get("capturable"):
            chips.append(("Capture", K.green))
        if m.get("poisoned") and not pois_bar:
            chips.append(("Poison", K.src_colors["poison"]))
        if m.get("enraged"):
            chips.append(("Enraged", K.red))
            if isinstance(m.get("rage_s"), (int, float)) and m["rage_s"] > 0:
                r = int(m["rage_s"])
                chips.append((f"Rage {r // 60}:{r % 60:02d}", K.dim))
    left = []
    if not dead and m.get("area"):
        left.append(str(m["area"]))
    if not dead and m.get("target_label"):
        left.append("→ " + str(m["target_label"]))
    if chips or left:
        lh, ts = 14, 10.5
        x = W - pad - 4
        for s, c in chips:
            p.text(s, x, y + used, lh, ts, True, c, align="r")
            x -= p.measure(s, ts, True) + 9
        if left:
            p.text("   ".join(left), pad + 4, y + used, lh, ts, False, K.dim, w=max(20, x - pad - 12))
        used += lh + 1
    return used + p.status_bars(bars, y + used + 1)


BUNDLED = "Archivo Meter Condensed"


def _has_bundled() -> bool:
    try:
        from .. import textengine

        return textengine.has_family(BUNDLED)
    except Exception:
        return False


_FREE = "Adwaita Sans, Noto Sans, Liberation Sans, Sans"
_FONT = BUNDLED + ", " + _FREE if _has_bundled() else _FREE

THEME = Theme(
    name="skada",
    label="Skada",
    description="WoW Skada (ElvUI): flat class-colour bars, black translucent window, 1 px borders.",
    width=345,
    zoom=1.15,
    font=_FONT,
    font_num=_FONT,
    font_title=_FONT,
    text_condense=1.0 if _FONT.startswith(BUNDLED) else 0.88,
    tnum=False,
    weight=600,
    weight_bold=600,
    weight_title=600,
    title_size=13,
    monster_size=13,
    foot_size=11.5,
    row_text_size=13,
    cell_text_size=13,
    header_size=11,
    header_alpha=0.8,
    bg=(0, 0, 0),
    txt=(1.0, 1.0, 1.0),
    dim=(0.78, 0.78, 0.78),
    accent=(1.0, 0.82, 0.0),
    red=(0.95, 0.35, 0.35),
    amber=(1.0, 0.78, 0.25),
    green=(0.35, 0.85, 0.45),
    cyan=(0.40, 0.86, 0.88),
    ink=(1, 1, 1),
    local_edge=(1, 1, 1),
    local_icon=None,
    icon_mix=0.8,
    src_colors={
        "h0": (0.25, 0.78, 0.33),
        "h1": (0.00, 0.44, 0.87),
        "h2": (1.00, 0.49, 0.04),
        "h3": (0.64, 0.19, 0.79),
        "poison": (0.69, 0.42, 0.90),
        "monster": (0.78, 0.61, 0.43),
        "remote": (0.00, 0.80, 0.80),
        "other": (0.60, 0.60, 0.60),
    },
    tip_bg=(0, 0, 0),
    tip_alpha=0.85,
    tip_border=(0, 0, 0),
    tip_border_alpha=1.0,
    menu_bg=(0.07, 0.07, 0.07),
    radius=0.0,
    sep_alpha=0.0,
    track=BAR_BG,
    track_alpha=BAR_BG_A,
    part_color=(0.66, 0.47, 0.13),
    pad=3,
    title_h=19,
    row_h=21,
    row_gap=1,
    hp_bar_h=21,
    icon=15,
    foot_h=34,
    compact_h=26,
    bar_radius=0,
    hover_alpha=0.14,
    chip_alpha=0.18,
    min_bar_w=2,
    local_edge_w=0,
    bar_alpha=BAR_A,
    bar_alpha_local=BAR_A,
    rank_inline=True,
    force_ranks=True,
    merge_cells=_merge,
    draw_panel=_panel,
    draw_titlebar=_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp_bar,
    draw_chip=_chip,
    draw_menu=_menu,
    draw_menu_hover=_menu_hover,
    draw_footer_sep=_footer_sep,
    draw_dur=_dur,
    draw_hp_block=_hp_block,
    draw_menu_glyph=_gear,
)
