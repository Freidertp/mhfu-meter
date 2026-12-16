from __future__ import annotations

from typing import TYPE_CHECKING

import cairo

from ..paint import K, lerp, round_rect
from . import Theme
from ._shared import add_stop

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB

GOLD = (0.83, 0.66, 0.29)
GOLD_DK = (0.52, 0.40, 0.17)
WOOD_TOP = (0.20, 0.14, 0.095)
WOOD_BOT = (0.125, 0.085, 0.06)
PARCH = (0.93, 0.87, 0.73)


def draw_panel(p: Painter, w: float, h: float, opacity: float) -> None:
    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, K.radius)
    g = cairo.LinearGradient(0, 0, 0, h)
    add_stop(g, 0, WOOD_TOP, opacity)
    add_stop(g, 1, WOOD_BOT, opacity)
    cr.set_source(g)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    cr.save()
    round_rect(cr, 1, 1, w - 2, h - 2, K.radius)
    cr.clip()
    cr.set_line_width(1.0)
    y, i = 3.0, 0
    while y < h:
        a = 0.035 if i % 3 else 0.06
        cr.set_source_rgba(0.0, 0.0, 0.0, a * min(1.0, opacity + 0.2))
        cr.move_to(0, y + (i % 5) * 0.2)
        cr.line_to(w, y + ((i * 7) % 5) * 0.2)
        cr.stroke()
        y += 3 + (i * 5) % 4
        i += 1
    cr.restore()
    round_rect(cr, 0.75, 0.75, w - 1.5, h - 1.5, K.radius - 0.75)
    cr.set_source_rgba(*GOLD, 0.85)
    cr.set_line_width(1.5)
    cr.stroke()
    round_rect(cr, 3.5, 3.5, w - 7, h - 7, max(1, K.radius - 3.5))
    cr.set_source_rgba(*GOLD_DK, 0.55)
    cr.set_line_width(0.75)
    cr.stroke()


def draw_titlebar(p: Painter, w: float, th: float) -> None:
    cr = p.cr
    x, y, bw = 5, 5, w - 10
    h = th - 5
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, 0.36, 0.26, 0.15, 0.55)
    g.add_color_stop_rgba(1, 0.22, 0.15, 0.09, 0.55)
    round_rect(cr, x, y, bw, h, 3)
    cr.set_source(g)
    cr.fill()
    p.rect(x + 3, th, bw - 6, 1, GOLD, 0.7, 0)
    p.rect(x + 3, th + 1, bw - 6, 1, (0, 0, 0), 0.25, 0)


def draw_bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    cr = p.cr
    if has_bar:
        p.rect(x, y, w, h, (0, 0, 0), 0.22, K.bar_radius)
        bw = max(w * frac, 3 if frac > 0 else 0)
        if bw > 0:
            top = lerp(color, (1, 1, 1), 0.10)
            bot = lerp(color, (0, 0, 0), 0.18)
            g = cairo.LinearGradient(0, y, 0, y + h)
            a = K.bar_alpha_local if local else K.bar_alpha
            add_stop(g, 0, top, a)
            add_stop(g, 1, bot, a)
            cr.save()
            round_rect(cr, x, y, w, h, K.bar_radius)
            cr.clip()
            cr.rectangle(x, y, bw, h)
            cr.set_source(g)
            cr.fill()
            cr.rectangle(x, y, bw, 1)
            cr.set_source_rgba(1, 1, 1, 0.10)
            cr.fill()
            cr.restore()
        if local:
            p.rect(x, y, K.local_edge_w, h, GOLD, 1.0, 1)
            round_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, K.bar_radius)
            cr.set_source_rgba(*GOLD, 0.35)
            cr.set_line_width(1)
            cr.stroke()
    if hover:
        p.rect(x, y, w, h, PARCH, K.hover_alpha, K.bar_radius)


def draw_hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    cr = p.cr
    p.rect(x - 1, y - 1, w + 2, h + 2, GOLD_DK, 0.9, 2.5)
    p.rect(x, y, w, h, (0.06, 0.04, 0.03), 0.95, 1.5)
    fw = w * pct / 100.0
    if fw > 0:
        g = cairo.LinearGradient(0, y, 0, y + h)
        add_stop(g, 0, lerp(color, (1, 1, 1), 0.25), 0.95)
        add_stop(g, 1, lerp(color, (0, 0, 0), 0.15), 0.95)
        round_rect(cr, x, y, fw, h, 1.5)
        cr.set_source(g)
        cr.fill()


def draw_dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    p.rect(x + 3, y + h - 4, w - 6, 3, (0, 0, 0), 0.45, 1.5)
    p.rect(x + 3.5, y + h - 3.5, (w - 7) * frac, 2, PARCH, 0.95, 1)


def draw_chip(p: Painter, x: float, y: float, w: float, h: float, color: RGB) -> None:
    p.rect(x, y, w, h, (0, 0, 0), 0.30, 3)
    p.rect(x, y, w, h, color, 0.20, 3)


def draw_menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, GOLD, 0.8, 4)
    p.rect(x, y, w, h, K.menu_bg, 0.99, 3)


def draw_menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, GOLD, 0.22, 3)


def draw_footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, GOLD_DK, 0.8, 0)
    p.rect(x, y + 1, w, 1, (0, 0, 0), 0.25, 0)


THEME = Theme(
    name="hunter",
    label="Hunter",
    description="Dark stained wood with an aged-gold frame and parchment text.",
    width=400,
    zoom=1.15,
    font="Noto Sans, Adwaita Sans, Inter, Archivo Meter Condensed, DejaVu Sans, Sans",
    font_num="Adwaita Sans, Noto Sans, Inter, Archivo Meter Condensed, DejaVu Sans, Sans",
    font_title="Noto Serif, DejaVu Serif, Serif",
    weight=400,
    weight_bold=700,
    weight_title=600,
    title_size=12,
    monster_size=14,
    foot_size=10.5,
    min_bar_w=6,
    header_size=8.5,
    header_alpha=0.85,
    text_shadow=0.55,
    bg=WOOD_TOP,
    bg2=WOOD_BOT,
    txt=PARCH,
    dim=(0.72, 0.62, 0.46),
    accent=GOLD,
    red=(0.95, 0.45, 0.36),
    amber=(0.92, 0.68, 0.25),
    green=(0.55, 0.76, 0.38),
    cyan=(0.45, 0.78, 0.78),
    ink=(1.0, 0.95, 0.82),
    local_edge=GOLD,
    local_icon=(0.98, 0.90, 0.62),
    src_colors={
        "h0": (0.38, 0.66, 0.90),
        "h1": (0.90, 0.48, 0.22),
        "h2": (0.52, 0.72, 0.34),
        "h3": (0.72, 0.46, 0.72),
        "poison": (0.70, 0.40, 0.80),
        "monster": (0.80, 0.30, 0.26),
        "remote": (0.80, 0.70, 0.42),
        "other": (0.60, 0.55, 0.46),
    },
    menu_bg=(0.14, 0.095, 0.065),
    menu_border_alpha=0.4,
    border=GOLD,
    border_alpha=0.0,
    radius=7.0,
    sep_alpha=0.3,
    pad=10,
    title_h=26,
    row_h=20,
    row_gap=2,
    hp_bar_h=6,
    foot_h=36,
    bar_track_alpha=0.05,
    bar_alpha=0.68,
    bar_alpha_local=0.92,
    bar_radius=2.5,
    local_edge_w=2.5,
    hover_alpha=0.12,
    chip_alpha=0.2,
    draw_panel=draw_panel,
    draw_titlebar=draw_titlebar,
    draw_bar=draw_bar,
    draw_hp_bar=draw_hp_bar,
    draw_chip=draw_chip,
    draw_dur=draw_dur,
    draw_menu=draw_menu,
    draw_menu_hover=draw_menu_hover,
    draw_footer_sep=draw_footer_sep,
)
