from __future__ import annotations

from typing import TYPE_CHECKING, Any

import cairo

from ..paint import K, lerp
from . import Theme

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB

CH = 7.0


def _chamfer(cr: Any, x: float, y: float, w: float, h: float, c: float = CH) -> None:
    cr.move_to(x, y)
    cr.line_to(x + w - c, y)
    cr.line_to(x + w, y + c)
    cr.line_to(x + w, y + h)
    cr.line_to(x, y + h)
    cr.close_path()


def draw_panel(p: Painter, w: float, h: float, opacity: float) -> None:
    cr = p.cr
    a = min(1.0, opacity * 1.1 + 0.05)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    _chamfer(cr, 0, 0, w, h)
    cr.set_source_rgba(*K.bg, a)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    _chamfer(cr, 0.5, 0.5, w - 1, h - 1)
    cr.set_source_rgba(*K.accent, 0.28)
    cr.set_line_width(1)
    cr.stroke()
    cr.move_to(0, 1)
    cr.line_to(w - CH, 1)
    cr.line_to(w - 0.5, CH + 0.5)
    cr.set_source_rgba(*K.accent, 0.95)
    cr.set_line_width(2)
    cr.stroke()


def draw_titlebar(p: Painter, w: float, th: float) -> None:
    p.rect(K.pad, th, w - 2 * K.pad, 1, K.accent, 0.35, 0)
    p.rect(K.pad, th, 18, 1, K.accent, 1.0, 0)


def draw_bar(
    p: Painter, x: float, y: float, w: float, h: float, frac: float, color: RGB, local: bool, hover: bool, has_bar: bool
) -> None:
    if has_bar:
        p.rect(x, y, w, h, K.ink, 0.07, 0)
        bw = max(w * frac, 3 if frac > 0 else 0)
        if bw > 0:
            p.rect(x, y, bw, h, color, 0.55 if local else 0.40, 0)
            p.rect(x + max(0, bw - 2), y, min(2, bw), h, lerp(color, (1, 1, 1), 0.35), 1.0, 0)
        if local:
            p.rect(x, y, 3, h, K.local_edge, 1.0, 0)
    if hover:
        p.rect(x, y, w, h, K.ink, K.hover_alpha, 0)


def draw_hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: RGB, dead: bool) -> None:
    n, gap = 20, 1.5
    sw = (w - gap * (n - 1)) / n
    fill = pct / 100.0 * n
    for i in range(n):
        sx = x + i * (sw + gap)
        p.rect(sx, y, sw, h, K.ink, 0.12, 0)
        f = max(0.0, min(1.0, fill - i))
        if f > 0 and not dead:
            p.rect(sx, y, sw * f, h, color, 1.0, 0)


def draw_chip(p: Painter, x: float, y: float, w: float, h: float, color: RGB) -> None:
    p.rect(x, y, w, h, color, 0.14, 0)
    p.rect(x, y, w, 1, color, 0.9, 0)
    p.rect(x, y + h - 1, w, 1, color, 0.9, 0)
    p.rect(x, y, 1, h, color, 0.9, 0)
    p.rect(x + w - 1, y, 1, h, color, 0.9, 0)


def draw_menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, K.accent, 0.8, 0)
    p.rect(x, y, w, h, K.menu_bg, 1.0, 0)


def draw_menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, K.accent, 0.18, 0)
    p.rect(x, y, 2, h, K.accent, 1.0, 0)


def draw_footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, K.accent, 0.3, 0)


THEME = Theme(
    name="hud",
    label="HUD",
    description="High-contrast tactical HUD: black panel, sharp edges, monospace numbers.",
    width=400,
    zoom=1.15,
    font="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, DejaVu Sans, Sans",
    font_num="JetBrainsMono Nerd Font, Adwaita Mono, DejaVu Sans Mono, monospace",
    font_title="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    weight=500,
    weight_bold=700,
    weight_title=700,
    header_upper=True,
    header_spacing=1.0,
    header_size=8.0,
    header_alpha=0.9,
    title_upper=True,
    title_spacing=1.5,
    text_shadow=0.85,
    text_halo=0.4,
    bg=(0.02, 0.025, 0.03),
    txt=(0.96, 0.98, 1.0),
    dim=(0.62, 0.68, 0.72),
    accent=(0.0, 0.9, 1.0),
    red=(1.0, 0.27, 0.32),
    amber=(1.0, 0.72, 0.1),
    green=(0.45, 1.0, 0.2),
    cyan=(0.0, 0.9, 1.0),
    ink=(1.0, 1.0, 1.0),
    local_edge=(1.0, 1.0, 1.0),
    src_colors={
        "h0": (0.0, 0.88, 1.0),
        "h1": (1.0, 0.70, 0.0),
        "h2": (0.55, 1.0, 0.15),
        "h3": (1.0, 0.2, 0.75),
        "poison": (0.72, 0.35, 1.0),
        "monster": (1.0, 0.3, 0.3),
        "remote": (0.85, 0.8, 0.5),
        "other": (0.6, 0.66, 0.7),
    },
    menu_bg=(0.02, 0.025, 0.03),
    sep_alpha=0.3,
    radius=0,
    pad=8,
    title_h=24,
    row_h=19,
    row_gap=2,
    hp_bar_h=6,
    bar_alpha=0.4,
    bar_alpha_local=0.55,
    bar_radius=0,
    local_edge_w=3,
    hover_alpha=0.14,
    chip_alpha=0.14,
    row_text_size=11.0,
    cell_text_size=10.0,
    draw_panel=draw_panel,
    draw_titlebar=draw_titlebar,
    draw_bar=draw_bar,
    draw_hp_bar=draw_hp_bar,
    draw_chip=draw_chip,
    draw_menu=draw_menu,
    draw_menu_hover=draw_menu_hover,
    draw_footer_sep=draw_footer_sep,
)
