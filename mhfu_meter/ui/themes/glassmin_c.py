from __future__ import annotations

from typing import TYPE_CHECKING

import cairo

from ..paint import K, lerp
from . import Theme
from ._shared import no_chip, smoked_menu_hover

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB


def _panel(p: Painter, w: float, h: float, opacity: float) -> None:
    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgba(0, 0.060, 0.110, 0.170, opacity)
    g.add_color_stop_rgba(0.5, 0.035, 0.070, 0.115, opacity)
    g.add_color_stop_rgba(1, 0.020, 0.040, 0.070, min(1.0, opacity + 0.05))
    cr.set_source(g)
    cr.rectangle(0, 0, w, h)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    bg = cairo.LinearGradient(0, 0, 0, h)
    bg.add_color_stop_rgba(0, 0.75, 0.88, 1.0, 0.30)
    bg.add_color_stop_rgba(1, 0.75, 0.88, 1.0, 0.10)
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    cr.set_source(bg)
    cr.set_line_width(1)
    cr.stroke()


def _titlebar(p: Painter, w: float, th: float) -> None:
    p.rect(K.pad, th, w - 2 * K.pad, 1, (0.75, 0.88, 1.0), 0.16, 0)


def _bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    if hover:
        p.rect(x - 2, y, w + 4, h, (0.75, 0.88, 1.0), 0.06, 0)
    if has_bar:
        by = y + h - 2
        p.rect(x, by, w, 2, (0.75, 0.88, 1.0), 0.09, 0)
        bw = max(w * frac, 2 if frac > 0 else 0)
        p.rect(x, by, bw, 2, color, 1.0 if local else 0.70, 0)
    if local:
        p.rect(x - 1, y + 3, 2, h - 9, lerp(K.accent, (1, 1, 1), 0.4), 1.0, 0)


def _dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    p.rect(x, y + h - 4, w, 1, (0.75, 0.88, 1.0), 0.07, 0)
    p.rect(x, y + h - 4, w * frac, 1, K.amber, 0.95, 0)


def _hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    mid = y + h / 2 - 1
    p.rect(x, mid, w, 2, (0.75, 0.88, 1.0), 0.12, 0)
    p.rect(x, mid, w * pct / 100.0, 2, K.dim if dead else color, 0.95, 0)


def _menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, (0.75, 0.88, 1.0), 0.28, 0)
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, 0.095, 0.115, 0.17, 0.99)
    g.add_color_stop_rgba(1, 0.050, 0.060, 0.095, 0.99)
    cr = p.cr
    cr.rectangle(x, y, w, h)
    cr.set_source(g)
    cr.fill()


def _footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, (0.75, 0.88, 1.0), 0.14, 0)


THEME = Theme(
    name="glassmin_c",
    label="Glass Min C",
    description="Smoked navy glass, square, hairlines and thin underlines only, 376 px.",
    width=376,
    zoom=1.1,
    font="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_num="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_title="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    title_size=12,
    monster_size=14,
    foot_size=11,
    min_bar_w=2,
    weight=380,
    weight_bold=700,
    weight_title=650,
    tnum=True,
    header_size=8.5,
    header_alpha=0.75,
    header_upper=False,
    text_shadow=0.65,
    bg=(0.06, 0.11, 0.17),
    bg2=(0.02, 0.04, 0.07),
    txt=(0.94, 0.96, 0.99),
    dim=(0.62, 0.68, 0.77),
    accent=(0.45, 0.72, 1.0),
    red=(0.95, 0.40, 0.42),
    amber=(0.97, 0.74, 0.30),
    green=(0.38, 0.84, 0.55),
    cyan=(0.40, 0.86, 0.88),
    local_edge=(0.45, 0.72, 1.0),
    local_icon=(0.80, 0.90, 1.0),
    src_colors={
        "h0": (0.31, 0.62, 0.98),
        "h1": (0.98, 0.60, 0.28),
        "h2": (0.38, 0.80, 0.52),
        "h3": (0.68, 0.55, 0.97),
        "poison": (0.76, 0.42, 0.86),
        "monster": (0.88, 0.40, 0.38),
        "remote": (0.82, 0.74, 0.48),
        "other": (0.55, 0.62, 0.70),
    },
    menu_bg=(0.05, 0.09, 0.14),
    radius=0.0,
    sep_alpha=0.16,
    icon_mix=0.3,
    pad=11,
    title_h=26,
    row_h=22,
    row_gap=2,
    hp_bar_h=3,
    icon=13,
    foot_h=36,
    bar_radius=0,
    hover_alpha=0.08,
    chip_alpha=0.0,
    row_text_size=11.5,
    cell_text_size=11.5,
    draw_panel=_panel,
    draw_dur=_dur,
    draw_titlebar=_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp_bar,
    draw_chip=no_chip,
    draw_menu=_menu,
    draw_menu_hover=smoked_menu_hover,
    draw_footer_sep=_footer_sep,
)
