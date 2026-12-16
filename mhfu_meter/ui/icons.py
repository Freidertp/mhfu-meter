from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, cast

import cairo

if TYPE_CHECKING:
    from .themes import RGB

Build = Callable[[Any], object]

_GAP = 1.5


class _Ctx:
    def __init__(self, cr: Any, rgb: RGB) -> None:
        self.cr, self.rgb = cr, rgb

    def fill(self, build: Build, gap: bool = False) -> None:
        cr = self.cr
        build(cr)
        if gap:
            cr.set_operator(cairo.OPERATOR_CLEAR)
            cr.set_line_width(_GAP)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.stroke_preserve()
            cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgb(*self.rgb)
        cr.fill()

    def line(self, build: Build, width: float, cap: int = cairo.LINE_CAP_BUTT) -> None:
        cr = self.cr
        build(cr)
        cr.set_source_rgb(*self.rgb)
        cr.set_line_width(width)
        cr.set_line_cap(cap)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()

    def along(self, cx: float, cy: float, deg: float, fn: Callable[[], None], k: float = 1.0) -> None:
        cr = self.cr
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(deg))
        cr.scale(k, k)
        fn()
        cr.restore()


def _poly(cr: Any, pts: list[tuple[float, float]]) -> None:
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()


def _rect(cr: Any, x0: float, y0: float, x1: float, y1: float) -> None:
    cr.rectangle(x0, y0, x1 - x0, y1 - y0)


def _gs(c: _Ctx) -> None:
    def w() -> None:
        c.fill(lambda cr: _poly(cr, [(-2, -2.6), (6.2, -2.6), (8.4, 0), (6.2, 2.6), (-2, 2.6)]))
        c.fill(lambda cr: _rect(cr, -3.4, -3.8, -2.2, 3.8))
        c.fill(lambda cr: _rect(cr, -7.2, -0.8, -3.4, 0.8))

    c.along(8, 8, -45, w, 1.2)


def _ls(c: _Ctx) -> None:
    def w() -> None:
        def blade(cr: Any) -> None:
            cr.move_to(-2, -0.9)
            cr.curve_to(3, -1.5, 7, -1.4, 9.2, -0.2)
            cr.curve_to(6.5, 0.9, 3, 1.2, -2, 0.9)
            cr.close_path()

        c.fill(blade)
        c.fill(lambda cr: (cr.arc(-2.7, 0, 1.9, 0, 6.2832), cr.close_path()))
        c.fill(lambda cr: _rect(cr, -8, -0.7, -3.5, 0.7))

    c.along(8, 8, -45, w, 1.28)


def _sns(c: _Ctx) -> None:
    def shield(cr: Any) -> None:
        cr.move_to(1.5, 6.0)
        cr.line_to(9.0, 6.0)
        cr.line_to(9.0, 10.5)
        cr.curve_to(9.0, 13.5, 6.5, 15.0, 5.25, 15.6)
        cr.curve_to(4.0, 15.0, 1.5, 13.5, 1.5, 10.5)
        cr.close_path()

    c.fill(shield)

    def w() -> None:
        c.fill(lambda cr: _poly(cr, [(-1, -1.5), (5.0, -1.5), (7.6, 0), (5.0, 1.5), (-1, 1.5)]), gap=True)
        c.fill(lambda cr: _rect(cr, -2.4, -2.8, -1.2, 2.8), gap=True)
        c.fill(lambda cr: _rect(cr, -5.2, -0.7, -2.4, 0.7), gap=True)

    c.along(9.4, 6.6, -45, w)


def _db(c: _Ctx) -> None:
    def blade() -> None:
        c.fill(lambda cr: _poly(cr, [(-1.5, -1.1), (6.0, -1.1), (8.0, 0), (6.0, 1.1), (-1.5, 1.1)]))
        c.fill(lambda cr: _rect(cr, -2.8, -2.2, -1.7, 2.2))
        c.fill(lambda cr: _rect(cr, -5.0, -0.7, -2.8, 0.7))

    c.along(8.0, 8.0, -45, blade, 1.2)
    c.along(8.0, 8.0, -135, blade, 1.2)


def _hammer(c: _Ctx) -> None:
    def w() -> None:
        c.fill(lambda cr: _rect(cr, -8, -0.9, 3.8, 0.9))
        c.fill(lambda cr: _rect(cr, 2.6, -4.2, 7.8, 4.2))

    c.along(7.4, 8.6, -45, w, 0.95)


def _hh(c: _Ctx) -> None:
    def w() -> None:
        c.fill(lambda cr: _rect(cr, -8, -0.8, 2.6, 0.8))

        def bell(cr: Any) -> None:
            cr.move_to(2.0, -1.4)
            cr.curve_to(5.0, -1.6, 6.2, -3.2, 7.2, -5.2)
            cr.curve_to(9.2, -3.0, 9.2, 3.0, 7.2, 5.2)
            cr.curve_to(6.2, 3.2, 5.0, 1.6, 2.0, 1.4)
            cr.close_path()

        c.fill(bell)

    c.along(7.4, 8.6, -45, w, 0.95)


def _lance(c: _Ctx) -> None:
    def shield(cr: Any) -> None:
        cr.move_to(0.4, 7.2)
        cr.line_to(7.0, 7.2)
        cr.line_to(7.0, 12.2)
        cr.line_to(3.7, 15.8)
        cr.line_to(0.4, 12.2)
        cr.close_path()

    c.fill(shield)

    def w() -> None:
        c.fill(
            lambda cr: _poly(cr, [(-9, -0.8), (-1, -0.8), (-1, -1.6), (9.6, 0), (-1, 1.6), (-1, 0.8), (-9, 0.8)]),
            gap=True,
        )

    c.along(9.2, 6.8, -45, w)


def _gl(c: _Ctx) -> None:
    def w() -> None:
        c.fill(lambda cr: _poly(cr, [(0.5, -1.7), (9.4, 0), (0.5, 1.7)]))

        def barrel(cr: Any) -> None:
            _rect(cr, -4.6, -2.8, 0.5, 2.8)

        c.fill(barrel)
        cr = c.cr
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.arc(-3.0, 0, 1.0, 0, 6.2832)
        cr.fill()
        cr.set_operator(cairo.OPERATOR_OVER)
        c.fill(lambda cr: _rect(cr, -8.4, -0.8, -4.6, 0.8))

    c.along(8, 8, -45, w, 1.2)


def _lbg(c: _Ctx) -> None:
    c.fill(lambda cr: _rect(cr, 2.6, 5.0, 9.2, 9.0))
    c.fill(lambda cr: _rect(cr, 9.2, 5.8, 15.0, 7.4))
    c.fill(lambda cr: _poly(cr, [(0.8, 5.2), (2.6, 5.2), (2.6, 10.0), (0.8, 11.2)]))
    c.fill(lambda cr: _poly(cr, [(5.0, 9.0), (7.2, 9.0), (6.6, 13.0), (4.6, 13.0)]))


def _hbg(c: _Ctx) -> None:
    c.fill(lambda cr: _rect(cr, 1.8, 4.8, 8.4, 10.2))
    c.fill(lambda cr: _rect(cr, 8.4, 5.2, 15.4, 8.6))
    c.fill(lambda cr: _rect(cr, 9.2, 2.2, 14.0, 3.6))
    c.fill(lambda cr: _rect(cr, 10.8, 3.6, 12.0, 5.2))
    c.fill(lambda cr: _poly(cr, [(0.2, 4.6), (1.8, 4.6), (1.8, 10.8), (0.2, 12.2)]))
    c.fill(lambda cr: _poly(cr, [(4.2, 10.2), (6.6, 10.2), (6.0, 14.2), (3.8, 14.2)]))
    c.line(lambda cr: (cr.move_to(13.4, 8.6), cr.line_to(12.0, 12.6)), 1.4)
    c.line(lambda cr: (cr.move_to(13.8, 8.6), cr.line_to(15.2, 12.6)), 1.4)


def _bow(c: _Ctx) -> None:
    def limb(cr: Any) -> None:
        cr.move_to(7.6, 0.8)
        cr.curve_to(0.4, 4.0, 0.4, 12.0, 7.6, 15.2)

    c.line(limb, 1.9, cairo.LINE_CAP_ROUND)
    c.line(lambda cr: (cr.move_to(7.6, 0.8), cr.line_to(7.6, 15.2)), 0.9)
    c.line(lambda cr: (cr.move_to(3.0, 8.0), cr.line_to(13.4, 8.0)), 1.1)
    c.fill(lambda cr: _poly(cr, [(15.4, 8.0), (12.2, 5.8), (12.2, 10.2)]))
    c.fill(lambda cr: _poly(cr, [(3.0, 8.0), (1.4, 6.4), (2.4, 6.4), (4.4, 8.0), (2.4, 9.6), (1.4, 9.6)]))


def _monster(c: _Ctx) -> None:
    for dx in (-3.6, 0, 3.6):

        def b(cr: Any, dx: float = dx) -> None:
            cr.move_to(8 + dx + 2.2, 2.5)
            cr.curve_to(8 + dx + 0.6, 6, 8 + dx - 0.2, 10, 8 + dx - 1.6, 13.5)

        c.line(b, 1.9, cairo.LINE_CAP_ROUND)


def _poison(c: _Ctx) -> None:
    def b(cr: Any) -> None:
        cr.move_to(8, 1.8)
        cr.curve_to(9.5, 5, 12.6, 7.4, 12.6, 10.4)
        cr.arc(8, 10.4, 4.6, 0, math.pi)
        cr.curve_to(3.4, 7.4, 6.5, 5, 8, 1.8)
        cr.close_path()

    c.fill(b)


def _remote(c: _Ctx) -> None:
    for cx in (4.8, 11.2):

        def ring(cr: Any, cx: float = cx) -> None:
            cr.new_sub_path()
            cr.arc(cx, 8, 2.8, 0, 6.2832)

        c.line(ring, 1.6)
    c.line(lambda cr: (cr.move_to(7.4, 8), cr.line_to(8.6, 8)), 1.6)


def _other(c: _Ctx) -> None:
    c.fill(lambda cr: _poly(cr, [(8, 4), (12, 8), (8, 12), (4, 8)]))


_DRAW: dict[str, Callable[[_Ctx], None]] = {
    "_monster": _monster,
    "_poison": _poison,
    "_remote": _remote,
    "_other": _other,
    "gs": _gs,
    "ls": _ls,
    "sns": _sns,
    "db": _db,
    "hammer": _hammer,
    "hh": _hh,
    "lance": _lance,
    "gl": _gl,
    "lbg": _lbg,
    "hbg": _hbg,
    "bow": _bow,
}


_SPRITES: dict[str, Any] = {}
_STATE = {"style": "tint"}
_TINTED: dict[tuple[str, tuple[float, ...]], Any] = {}
_CELL = 12


def set_sprites(sprites: dict[str, Any] | None, style: str = "tint") -> None:
    _SPRITES.clear()
    _SPRITES.update(sprites or {})
    _STATE["style"] = style if style in ("tint", "original", "vector") else "tint"
    _TINTED.clear()


def _tinted(key: str, rgb: RGB) -> Any:
    ck = (key, tuple(round(c, 3) for c in rgb))
    s = _TINTED.get(ck)
    if s is None:
        src = _SPRITES[key]
        src.flush()
        data = bytearray(bytes(src.get_data()))
        stride = src.get_stride()
        r, g, b = (min(max(c, 0.0), 1.0) for c in rgb)
        for yy in range(src.get_height()):
            for xx in range(src.get_width()):
                o = yy * stride + xx * 4
                a, lum = data[o + 3], data[o + 1]
                data[o] = int(b * lum + 0.5)
                data[o + 1] = int(g * lum + 0.5)
                data[o + 2] = int(r * lum + 0.5)
                data[o + 3] = a
        s = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, src.get_width(), src.get_height(), stride)
        if len(_TINTED) > 64:
            _TINTED.clear()
        _TINTED[ck] = s
    return s


def _draw_sprite(cr: Any, key: str, x: float, y: float, size: float, rgb: RGB, alpha: float) -> None:
    surf = _tinted(key, rgb) if _STATE["style"] == "tint" else _SPRITES[key]
    dev = abs(cr.user_to_device_distance(size, 0)[0])
    n = int(dev // _CELL)
    cr.save()
    try:
        if n < 1:
            cr.translate(x, y)
            k = size / _CELL
            cr.scale(k, k)
            cr.set_source_surface(surf, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
        else:
            cx, cy = cr.user_to_device(x + size / 2, y + size / 2)
            dx = round(cx - n * _CELL / 2)
            dy = round(cy - n * _CELL / 2)
            inv = 1.0 / abs(cr.user_to_device_distance(1, 0)[0]) if dev else 1.0
            ux, uy = cr.device_to_user(dx, dy)
            cr.translate(ux, uy)
            cr.scale(n * inv, n * inv)
            cr.set_source_surface(surf, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint_with_alpha(alpha)
    finally:
        cr.restore()


def draw_weapon(
    cr: Any, key: object, x: float, y: float, size: float, rgb: Sequence[float], alpha: float = 1.0
) -> None:
    try:
        if _STATE["style"] != "vector" and isinstance(key, str) and key in _SPRITES:
            _draw_sprite(cr, key, x, y, size, cast("RGB", tuple(rgb)[:3]), alpha)
            return
    except Exception:
        pass
    try:
        cr.save()
        try:
            cr.translate(x, y)
            cr.scale(size / 16.0, size / 16.0)
            fn = _DRAW.get(key) if isinstance(key, str) else None
            if fn is None:
                cr.arc(8, 8, 2.2, 0, 6.2832)
                cr.set_source_rgba(0.6, 0.62, 0.66, 0.6 * alpha)
                cr.fill()
                return
            cr.push_group()
            try:
                fn(_Ctx(cr, cast("RGB", tuple(rgb)[:3])))
            finally:
                cr.pop_group_to_source()
            cr.paint_with_alpha(alpha)
        finally:
            cr.restore()
    except Exception:
        pass
