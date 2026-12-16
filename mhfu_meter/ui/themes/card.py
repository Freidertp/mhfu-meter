from __future__ import annotations

from typing import TYPE_CHECKING

from ..paint import K, lerp, round_rect
from . import Theme
from ._shared import add_stop

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB


def _panel(p: Painter, w: float, h: float, opacity: float) -> None:
    import cairo

    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, K.radius)
    g = cairo.LinearGradient(0, 0, 0, h)
    add_stop(g, 0, K.bg, opacity)
    add_stop(g, 1, K.bg2, opacity)
    cr.set_source(g)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    round_rect(cr, 0.5, 0.5, w - 1, h - 1, K.radius - 0.5)
    cr.set_source_rgba(0.10, 0.11, 0.13, 0.45)
    cr.set_line_width(1)
    cr.stroke()


def _titlebar(p: Painter, w: float, th: float) -> None:
    p.rect(K.pad, th, w - 2 * K.pad, 1, K.ink, 0.10, 0.5)


def _clip_pill(p: Painter, x: float, y: float, w: float, h: float) -> None:
    cr = p.cr
    cr.save()
    round_rect(cr, x, y, w, h, h / 2)
    cr.clip()


def _bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    r = h / 2
    if has_bar:
        p.rect(x, y, w, h, K.ink, K.bar_track_alpha, r)
        fw = max(w * frac, K.min_bar_w if frac > 0 else 0)
        if p.draw and fw > 0:
            cr = p.cr
            _clip_pill(p, x, y, w, h)
            cr.rectangle(x, y, fw, h)
            cr.set_source_rgba(*color, K.bar_alpha_local if local else K.bar_alpha)
            cr.fill()
            cr.restore()
            if local:
                round_rect(cr, x + 0.6, y + 0.6, w - 1.2, h - 1.2, r - 0.6)
                cr.set_source_rgba(*lerp(color, K.ink, 0.25), 0.9)
                cr.set_line_width(1.2)
                cr.stroke()
    if hover:
        p.rect(x, y, w, h, K.ink, K.hover_alpha, r)


def _dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    if p.draw and frac > 0:
        cr = p.cr
        _clip_pill(p, x, y, w, h)
        cr.rectangle(x + 8, y + h - 3, (w - 16) * frac, 2)
        cr.set_source_rgba(*K.amber, 0.95)
        cr.fill()
        cr.restore()


def _hp(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    r = h / 2
    p.rect(x, y, w, h, K.ink, 0.10, r)
    fw = w * pct / 100.0
    if fw > 0:
        p.rect(x, y, max(fw, h), h, color, 0.95, r)


def _chip(p: Painter, x: float, y: float, w: float, h: float, color: RGB) -> None:
    p.rect(x, y, w, h, color, 0.16, h / 2)


def _menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, K.ink, 0.22, 11)
    p.rect(x, y, w, h, K.menu_bg, 0.99, 10)


def _menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, K.ink, 0.08, min(8, h / 2))


def _footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, K.ink, 0.10, 0.5)


THEME = Theme(
    name="card",
    label="Card",
    description="Light frosted card with pill rows and soft bars.",
    width=380,
    zoom=1.1,
    font="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_scale=1.05,
    weight=400,
    weight_bold=600,
    weight_title=600,
    tnum=True,
    header_size=8.5,
    header_alpha=0.9,
    bg=(0.965, 0.962, 0.945),
    bg2=(0.925, 0.925, 0.915),
    txt=(0.13, 0.14, 0.16),
    dim=(0.38, 0.40, 0.44),
    accent=(0.15, 0.40, 0.80),
    red=(0.76, 0.20, 0.22),
    amber=(0.80, 0.50, 0.05),
    green=(0.12, 0.55, 0.30),
    cyan=(0.05, 0.55, 0.62),
    ink=(0.10, 0.12, 0.16),
    local_edge=(0.10, 0.12, 0.16),
    local_icon=(0.10, 0.12, 0.16),
    src_colors={
        "h0": (0.28, 0.54, 0.92),
        "h1": (0.92, 0.58, 0.22),
        "h2": (0.25, 0.70, 0.46),
        "h3": (0.60, 0.45, 0.90),
        "poison": (0.62, 0.30, 0.72),
        "monster": (0.84, 0.36, 0.34),
        "remote": (0.68, 0.60, 0.28),
        "other": (0.50, 0.55, 0.62),
    },
    menu_bg=(0.975, 0.972, 0.958),
    radius=13,
    sep_alpha=0.1,
    pad=10,
    title_h=26,
    row_h=22,
    row_gap=3,
    hp_bar_h=7,
    icon=13,
    foot_h=38,
    compact_h=32,
    bar_radius=11,
    bar_track_alpha=0.06,
    bar_alpha=0.34,
    bar_alpha_local=0.62,
    local_edge_w=0,
    hover_alpha=0.07,
    min_bar_w=6,
    row_text_size=10.5,
    cell_text_size=10.5,
    title_size=11.5,
    monster_size=14,
    foot_size=10.5,
    draw_panel=_panel,
    draw_titlebar=_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp,
    draw_chip=_chip,
    draw_menu=_menu,
    draw_menu_hover=_menu_hover,
    draw_footer_sep=_footer_sep,
    draw_dur=_dur,
)
