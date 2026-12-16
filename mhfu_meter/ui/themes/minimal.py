from __future__ import annotations

from typing import TYPE_CHECKING

from ..paint import K, round_rect, set_rgba
from . import Theme
from ._shared import no_chip

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB


def _panel(p: Painter, w: float, h: float, opacity: float) -> None:
    import cairo

    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, K.radius)
    set_rgba(cr, K.bg, opacity)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    round_rect(cr, 0.5, 0.5, w - 1, h - 1, K.radius - 0.5)
    cr.set_source_rgba(1, 1, 1, 0.07)
    cr.set_line_width(1)
    cr.stroke()


def _titlebar(p: Painter, w: float, th: float) -> None:
    p.rect(K.pad, th, w - 2 * K.pad, 1, K.ink, 0.12, 0)


def _bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    if hover:
        p.rect(x - 2, y, w + 4, h, K.ink, 0.07, 2)
    if has_bar:
        by = y + h - 2
        p.rect(x, by, w, 2, K.ink, 0.08, 0)
        p.rect(x, by, max(w * frac, 2 if frac > 0 else 0), 2, color, 1.0 if local else 0.75, 0)
    if local:
        p.rect(x, y + 4, 2, h - 10, K.accent, 1.0, 0)


def _dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    p.rect(x, y + h - 4, w * frac, 1, K.amber, 0.9, 0)


def _hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    mid = y + h / 2 - 1
    p.rect(x, mid, w, 2, K.ink, 0.12, 0)
    p.rect(x, mid, w * pct / 100.0, 2, K.dim if dead else color, 0.95, 0)


def _menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, K.ink, 0.14, 3)
    p.rect(x, y, w, h, K.menu_bg, 0.99, 2)


def _menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, K.ink, 0.08, 2)


def _footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, K.ink, 0.12, 0)


THEME = Theme(
    name="minimal",
    label="Minimal",
    description="Flat near-black, hairlines, thin bars, typographic.",
    width=360,
    zoom=1.07,
    font="Adwaita Sans, Noto Sans, Archivo Meter Condensed, Sans",
    font_num="Adwaita Sans, Noto Sans, Archivo Meter Condensed, Sans",
    font_title="Adwaita Sans, Noto Sans, Archivo Meter Condensed, Sans",
    weight=350,
    weight_bold=700,
    weight_title=700,
    tnum=True,
    header_upper=False,
    header_size=8.5,
    header_alpha=0.75,
    text_shadow=0.55,
    bg=(0.055, 0.057, 0.06),
    txt=(0.92, 0.92, 0.91),
    dim=(0.60, 0.60, 0.58),
    accent=(0.60, 0.82, 0.72),
    red=(0.88, 0.45, 0.40),
    amber=(0.92, 0.70, 0.30),
    green=(0.52, 0.76, 0.52),
    cyan=(0.50, 0.78, 0.80),
    ink=(1, 1, 1),
    local_edge=(0.60, 0.82, 0.72),
    local_icon=(0.97, 0.94, 0.86),
    menu_bg=(0.08, 0.082, 0.085),
    radius=5,
    sep_alpha=0.12,
    pad=12,
    title_h=26,
    row_h=22,
    row_gap=2,
    hp_bar_h=3,
    icon=12,
    foot_h=38,
    bar_radius=0,
    hover_alpha=0.07,
    chip_alpha=0.0,
    row_text_size=11.0,
    monster_size=13.5,
    cell_text_size=10.5,
    draw_panel=_panel,
    draw_titlebar=_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp_bar,
    draw_chip=no_chip,
    draw_dur=_dur,
    draw_menu=_menu,
    draw_menu_hover=_menu_hover,
    draw_footer_sep=_footer_sep,
)
