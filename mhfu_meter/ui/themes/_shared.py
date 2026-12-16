from __future__ import annotations

from typing import TYPE_CHECKING, Any

import cairo

from ..paint import K, lerp, round_rect

if TYPE_CHECKING:
    from ..paint import Painter
    from . import RGB


def add_stop(g: cairo.Gradient, offset: float, color: RGB, alpha: float) -> None:
    g.add_color_stop_rgba(offset, color[0], color[1], color[2], alpha)


def smoked_panel(p: Painter, w: float, h: float, opacity: float) -> None:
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


def smoked_titlebar(p: Painter, w: float, th: float) -> None:
    cr = p.cr
    g = cairo.LinearGradient(0, 0, 0, th)
    g.add_color_stop_rgba(0, 0.7, 0.9, 1, 0.12)
    g.add_color_stop_rgba(1, 0.7, 0.9, 1, 0.04)
    cr.set_source(g)
    cr.rectangle(2, 2, w - 4, th - 2)
    cr.fill()
    p.rect(2, th, w - 4, 1, (0.0, 0.0, 0.0), 0.40, 0)
    p.rect(2, th + 1, w - 4, 1, (0.75, 0.9, 1.0), 0.08, 0)


def glossy(
    cr: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    color: RGB,
    a: float,
    bright: float,
    clip_to: tuple[float, float, float, float, float] | None = None,
) -> None:
    cr.save()
    if clip_to:
        round_rect(cr, *clip_to)
        cr.clip()
    top = lerp(color, (1, 1, 1), 0.28)
    mid = lerp(color, (1, 1, 1), 0.06)
    bot = lerp(color, (0, 0, 0), 0.28)
    g = cairo.LinearGradient(0, y, 0, y + h)
    add_stop(g, 0, top, a)
    add_stop(g, 0.5, mid, a)
    add_stop(g, 0.52, color, a)
    add_stop(g, 1, bot, a)
    cr.set_source(g)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.set_source_rgba(*lerp(color, (1, 1, 1), 0.75), bright)
    cr.rectangle(x, y, w, 1)
    cr.fill()
    cr.restore()


def smoked_footer_sep(p: Painter, x: float, y: float, w: float) -> None:
    p.rect(x, y, w, 1, (0.75, 0.85, 1.0), 0.14, 0)


def smoked_menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, (0.55, 0.72, 1.0), 0.20, 0)


def no_chip(p: Painter, x: float, y: float, w: float, h: float, color: RGB) -> None:
    pass
