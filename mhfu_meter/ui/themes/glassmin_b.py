from __future__ import annotations

from typing import TYPE_CHECKING

import cairo

from ..paint import K, lerp
from . import Theme
from ._shared import no_chip, smoked_footer_sep, smoked_menu_hover, smoked_titlebar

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
    sg = cairo.LinearGradient(0, 0, w * 0.55, h * 0.45)
    sg.add_color_stop_rgba(0, 0.60, 0.85, 1.0, 0.09)
    sg.add_color_stop_rgba(0.6, 0.60, 0.85, 1.0, 0.025)
    sg.add_color_stop_rgba(1, 0.60, 0.85, 1.0, 0.0)
    cr.set_source(sg)
    cr.rectangle(0, 0, w, h)
    cr.fill()
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    cr.set_source_rgba(0, 0, 0, 0.55)
    cr.set_line_width(1)
    cr.stroke()
    rg = cairo.LinearGradient(0, 0, 0, h)
    rg.add_color_stop_rgba(0, 0.80, 0.92, 1.0, 0.40)
    rg.add_color_stop_rgba(0.25, 0.70, 0.85, 1.0, 0.14)
    rg.add_color_stop_rgba(1, 0.70, 0.85, 1.0, 0.04)
    cr.rectangle(1.5, 1.5, w - 3, h - 3)
    cr.set_source(rg)
    cr.stroke()


def _bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    if has_bar:
        bw = max(w * frac, K.min_bar_w if frac > 0 else 0)
        if bw > 0:
            if not local:
                color = lerp(color, (0.55, 0.60, 0.68), 0.08)
            line = lerp(color, (1, 1, 1), 0.25) if local else color
            p.rect(x, y, bw, h, color, 0.22 if local else 0.10, 0)
            p.rect(x, y + h - 2, bw, 2, line, 1.0 if local else 0.78, 0)
        p.rect(x, y + h - 2, w, 2, (0.5, 0.75, 1.0), 0.06, 0)
    if hover:
        p.rect(x, y, w, h, (1, 1, 1), K.hover_alpha, 0)


def _dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    ty = y + h - 4
    p.rect(x, ty, w, 1, (0, 0, 0), 0.30, 0)
    if frac > 0:
        p.rect(x, ty, max(w * frac, 2), 1, K.amber, 0.95, 0)


def _hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    cr = p.cr
    p.rect(x, y, w, h, (0, 0, 0), 0.55, 0)
    p.rect(x, y, w, h, (0.5, 0.75, 1.0), 0.07, 0)
    fw = w * pct / 100.0
    if fw > 0:
        c = lerp(K.dim, (0, 0, 0), 0.2) if dead else color
        p.rect(x, y, max(fw, 2), h, c, 0.95, 0)
    cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
    cr.set_source_rgba(1, 1, 1, 0.12)
    cr.set_line_width(1)
    cr.stroke()


def _menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    cr = p.cr
    p.rect(x - 1, y - 1, w + 2, h + 2, (0.75, 0.85, 1.0), 0.30, 0)
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, 0.095, 0.115, 0.17, 0.99)
    g.add_color_stop_rgba(1, 0.050, 0.060, 0.095, 0.99)
    cr.rectangle(x, y, w, h)
    cr.set_source(g)
    cr.fill()


THEME = Theme(
    name="glassmin_b",
    label="Glass Min B",
    description="Square smoked glass, faint fill with a coloured underline, plain-text status.",
    width=380,
    zoom=1.13,
    font="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_num="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_title="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    title_size=12,
    monster_size=14,
    foot_size=11,
    min_bar_w=4,
    weight=500,
    weight_bold=600,
    weight_title=600,
    header_size=8.5,
    header_alpha=0.75,
    header_upper=False,
    text_shadow=0.55,
    bg=(0.06, 0.11, 0.17),
    bg2=(0.02, 0.04, 0.07),
    txt=(0.93, 0.95, 0.98),
    dim=(0.60, 0.66, 0.75),
    accent=(0.45, 0.72, 1.0),
    red=(0.95, 0.40, 0.42),
    amber=(0.97, 0.74, 0.30),
    green=(0.38, 0.84, 0.55),
    cyan=(0.40, 0.86, 0.88),
    local_edge=(1.0, 1.0, 1.0),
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
    sep_alpha=0.0,
    pad=9,
    title_h=26,
    row_h=21,
    row_gap=2,
    hp_bar_h=8,
    icon=14,
    foot_h=36,
    bar_radius=0,
    hover_alpha=0.10,
    chip_alpha=0.0,
    icon_mix=0.3,
    row_text_size=11.5,
    cell_text_size=11.5,
    draw_panel=_panel,
    draw_dur=_dur,
    draw_titlebar=smoked_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp_bar,
    draw_chip=no_chip,
    draw_menu=_menu,
    draw_menu_hover=smoked_menu_hover,
    draw_footer_sep=smoked_footer_sep,
)
