from __future__ import annotations

import cairo

from ..paint import K, lerp, round_rect
from . import Theme


def _panel(p, w, h, opacity):
    cr = p.cr
    r = K.radius
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, r)
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgba(0, 0.060, 0.110, 0.170, opacity)
    g.add_color_stop_rgba(0.5, 0.035, 0.070, 0.115, opacity)
    g.add_color_stop_rgba(1, 0.020, 0.040, 0.070, min(1.0, opacity + 0.05))
    cr.set_source(g)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    round_rect(cr, 0, 0, w, h, r)
    cr.clip()
    sg = cairo.LinearGradient(0, 0, w * 0.55, h * 0.45)
    sg.add_color_stop_rgba(0, 0.60, 0.85, 1.0, 0.11)
    sg.add_color_stop_rgba(0.6, 0.60, 0.85, 1.0, 0.03)
    sg.add_color_stop_rgba(1, 0.60, 0.85, 1.0, 0.0)
    cr.set_source(sg)
    cr.rectangle(0, 0, w, h)
    cr.fill()
    cr.reset_clip()
    round_rect(cr, 0.5, 0.5, w - 1, h - 1, r - 0.5)
    cr.set_source_rgba(0, 0, 0, 0.55)
    cr.set_line_width(1)
    cr.stroke()
    rg = cairo.LinearGradient(0, 0, 0, h)
    rg.add_color_stop_rgba(0, 0.80, 0.92, 1.0, 0.55)
    rg.add_color_stop_rgba(0.25, 0.70, 0.85, 1.0, 0.20)
    rg.add_color_stop_rgba(1, 0.70, 0.85, 1.0, 0.04)
    round_rect(cr, 1.5, 1.5, w - 3, h - 3, r - 1.5)
    cr.set_source(rg)
    cr.set_line_width(1)
    cr.stroke()


def _titlebar(p, w, th):
    cr = p.cr
    g = cairo.LinearGradient(0, 0, 0, th)
    g.add_color_stop_rgba(0, 0.7, 0.9, 1, 0.12)
    g.add_color_stop_rgba(1, 0.7, 0.9, 1, 0.04)
    cr.set_source(g)
    cr.rectangle(2, 2, w - 4, th - 2)
    cr.fill()
    p.rect(2, th, w - 4, 1, (0.0, 0.0, 0.0), 0.40, 0)
    p.rect(2, th + 1, w - 4, 1, (0.75, 0.9, 1.0), 0.08, 0)


def _glossy(cr, x, y, w, h, color, a, bright, clip_to=None):
    cr.save()
    if clip_to:
        round_rect(cr, *clip_to)
        cr.clip()
    top = lerp(color, (1, 1, 1), 0.28)
    mid = lerp(color, (1, 1, 1), 0.06)
    bot = lerp(color, (0, 0, 0), 0.28)
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, *top, a)
    g.add_color_stop_rgba(0.5, *mid, a)
    g.add_color_stop_rgba(0.52, *color, a)
    g.add_color_stop_rgba(1, *bot, a)
    cr.set_source(g)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.set_source_rgba(*lerp(color, (1, 1, 1), 0.75), bright)
    cr.rectangle(x, y, w, 1)
    cr.fill()
    cr.restore()


def _bar(p, x, y, w, h, frac, color, local, hover, has_bar):
    cr = p.cr
    if hover:
        p.rect(x, y, w, h, (0.75, 0.88, 1.0), 0.09, 0)
    if local:
        g = cairo.LinearGradient(x, 0, x + w, 0)
        g.add_color_stop_rgba(0, *K.accent, 0.24)
        g.add_color_stop_rgba(0.7, *K.accent, 0.05)
        g.add_color_stop_rgba(1, *K.accent, 0.0)
        cr.set_source(g)
        cr.rectangle(x, y, w, h)
        cr.fill()
        p.rect(x, y + 2, 2, h - 4, lerp(K.accent, (1, 1, 1), 0.35), 1.0, 0)
    if has_bar:
        lh = 3 if local else 2
        by = y + h - lh
        p.rect(x, by, w, lh, (0.6, 0.8, 1.0), 0.10, 0)
        bw = max(w * frac, K.min_bar_w if frac > 0 else 0)
        if bw > 0:
            c = lerp(color, (1, 1, 1), 0.18) if local else color
            p.rect(x, by, bw, lh, c, 1.0 if local else 0.78, 0)


def _dur(p, x, y, w, h, frac):
    ty = y + h - 4.5
    p.rect(x, ty, w, 2, (0.6, 0.8, 1.0), 0.22, 0)
    if frac > 0:
        p.rect(x, ty, max(w * frac, 2), 2, K.amber, 1.0, 0)


def _hp_bar(p, x, y, w, h, pct, color, dead):
    cr = p.cr
    r = 0
    if pct > 0 and not dead:
        for i, al in enumerate((0.10, 0.06, 0.03)):
            d = i + 1
            round_rect(cr, x - d, y - d, min(w, w * pct / 100.0 + 2) + 2 * d - 2, h + 2 * d, r + d)
            cr.set_source_rgba(*color, al)
            cr.fill()
    p.rect(x, y, w, h, (0, 0, 0), 0.55, r)
    p.rect(x, y, w, h, (0.5, 0.75, 1.0), 0.07, r)
    fw = w * pct / 100.0
    if fw > 0:
        _glossy(cr, x, y, max(fw, h), h, color, 0.98, 0.7, clip_to=(x, y, w, h, r))
    round_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, r)
    cr.set_source_rgba(1, 1, 1, 0.12)
    cr.set_line_width(1)
    cr.stroke()


def _chip(p, x, y, w, h, color):
    cr = p.cr
    p.rect(x, y, w, h, color, 0.16, 0)
    cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
    cr.set_source_rgba(*color, 0.55)
    cr.set_line_width(1)
    cr.stroke()


def _menu(p, x, y, w, h):
    cr = p.cr
    p.rect(x - 1, y - 1, w + 2, h + 2, (0.75, 0.85, 1.0), 0.30, 0)
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, 0.095, 0.115, 0.17, 0.99)
    g.add_color_stop_rgba(1, 0.050, 0.060, 0.095, 0.99)
    round_rect(cr, x, y, w, h, 0)
    cr.set_source(g)
    cr.fill()


def _menu_hover(p, x, y, w, h):
    p.rect(x, y, w, h, (0.55, 0.72, 1.0), 0.20, 0)


def _footer_sep(p, x, y, w):
    p.rect(x, y, w, 1, (0.75, 0.85, 1.0), 0.14, 0)


THEME = Theme(
    dur_legend="Yellow line = durability left",
    name="glassmin_a",
    label="Glass Min A",
    description="Square smoked glass, thin underline bars, 380 px.",
    width=380,
    zoom=1.13,
    font="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_num="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    font_title="Adwaita Sans, Inter, Noto Sans, Archivo Meter Condensed, Sans",
    title_size=12,
    monster_size=14,
    foot_size=11,
    min_bar_w=5,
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
    icon_mix=0.3,
    local_edge=(0.80, 0.90, 1.0),
    local_icon=(0.90, 0.96, 1.0),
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
    hover_alpha=0.09,
    chip_alpha=0.16,
    row_text_size=11.5,
    cell_text_size=11.5,
    draw_panel=_panel,
    draw_dur=_dur,
    draw_titlebar=_titlebar,
    draw_bar=_bar,
    draw_hp_bar=_hp_bar,
    draw_chip=_chip,
    draw_menu=_menu,
    draw_menu_hover=_menu_hover,
    draw_footer_sep=_footer_sep,
)
