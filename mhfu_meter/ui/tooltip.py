from __future__ import annotations

from collections.abc import Callable
from typing import Any

import cairo

from .paint import K, Painter

Tip = tuple[str, list[tuple[str, str]], str]

TITLE_SIZE, ROW_SIZE, NOTE_SIZE = 12.0, 11.0, 10.0
PADX, PADY, GAP, MAXW = 8, 5, 18, 300
LINE, TITLE_LINE = 16, 18


def content(state: dict[str, Any], act: Any) -> Tip | None:
    if act is None or state.get("menu"):
        return None
    tip = (state.get("tips") or {}).get(act)
    if not tip:
        return None
    title, note = tip[0], tip[1] if len(tip) > 1 else ""
    rows = list((state.get("tip_rows") or {}).get(act) or [])
    if not title and not rows and not note:
        return None
    return (str(title or ""), rows, str(note or ""))


def _wrap(p: Painter, s: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    cur = ""
    for word in s.split():
        t = (cur + " " + word).strip()
        if cur and p.measure(t, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = t
    return lines + ([cur] if cur else [])


def layout(p: Painter, tip: Tip) -> tuple[int, int, list[str]]:
    title, rows, note = tip
    lw = max([p.measure(a, ROW_SIZE) for a, _ in rows] + [0])
    vw = max([p.measure(b, ROW_SIZE, True) for _, b in rows] + [0])
    w = max(p.measure(title, TITLE_SIZE, True), lw + (GAP + vw if rows else 0), 110)
    w = min(w, MAXW - 2 * PADX)
    lines = _wrap(p, note, NOTE_SIZE, max(w, 190))
    if lines:
        w = max(w, min(max(p.measure(s, NOTE_SIZE) for s in lines), MAXW - 2 * PADX))
    h = (
        2 * PADY
        + (TITLE_LINE if title else 0)
        + LINE * len(rows)
        + (LINE - 3) * len(lines)
        + (2 if lines and rows else 0)
    )
    return int(w + 2 * PADX + 1), int(h), lines


def paint_tip(p: Painter, tip: Tip, x: float = 0, y: float = 0) -> tuple[int, int]:
    title, rows, _ = tip
    w, h, lines = layout(p, tip)
    cr = p.cr
    bg = K.tip_bg if K.tip_bg is not None else K.menu_bg
    cr.save()
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.rectangle(x, y, w, h)
    cr.set_source_rgba(*bg, K.tip_alpha)
    cr.fill()
    cr.restore()
    bc, ba = (K.tip_border, K.tip_border_alpha) if K.tip_border is not None else (K.ink, K.menu_border_alpha)
    cr.set_source_rgba(*bc, ba)
    cr.set_line_width(1)
    cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
    cr.stroke()
    ty = y + PADY
    if title:
        p.text(title, x + PADX, ty, TITLE_LINE, TITLE_SIZE, True, K.tip_title or K.accent, w=w - 2 * PADX)
        ty += TITLE_LINE
    for a, b in rows:
        p.text(a, x + PADX, ty, LINE, ROW_SIZE, False, K.dim)
        p.text(b, x + w - PADX, ty, LINE, ROW_SIZE, True, K.txt, align="r")
        ty += LINE
    if lines and rows:
        ty += 2
    for s in lines:
        p.text(s, x + PADX, ty, LINE - 3, NOTE_SIZE, False, K.dim, 0.9, w=w - 2 * PADX)
        ty += LINE - 3
    return w, h


def place(
    w: float, h: float, px: float, py: float, bw: float, bh: float, dx: float = 14, dy: float = 16
) -> tuple[float, float]:
    x = px + dx
    if x + w > bw:
        x = px - dx - w
    y = py + dy
    if y + h > bh:
        y = py - dy - h
    return max(0, min(x, bw - w)), max(0, min(y, bh - h))


def draw_inpanel(cr: Any, state: dict[str, Any], width: float, height: float) -> None:
    tip = content(state, state.get("hover"))
    pt = state.get("pointer")
    if tip is None or pt is None:
        return
    p = Painter(cr, width, 1.0, True)
    w, h, _ = layout(p, tip)
    x, y = place(w, h, pt[0], pt[1], width, height)
    paint_tip(p, tip, x, y)


class TipPopup:
    def __init__(
        self, app: Any, layer_shell: Any, mon: Any, scale: float, use_theme: Callable[[dict[str, Any]], None]
    ) -> None:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        self.L, self.mon, self.scale, self.use_theme = layer_shell, mon, scale, use_theme
        self.tip: Tip | None = None
        self.size = (1, 1)
        self.theme_state: dict[str, Any] = {}
        w = self.win = Gtk.Window(application=app)
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_focusable(False)
        w.set_can_target(False)
        self.area = Gtk.DrawingArea()
        self.area.set_can_target(False)
        self.area.set_draw_func(self._draw)
        w.set_child(self.area)
        L = layer_shell
        L.init_for_window(w)
        L.set_namespace(w, "mhfu-meter-tip")
        L.set_layer(w, L.Layer.OVERLAY)
        L.set_keyboard_mode(w, L.KeyboardMode.NONE)
        L.set_exclusive_zone(w, -1)
        for e in (L.Edge.TOP, L.Edge.LEFT):
            L.set_anchor(w, e, True)
        for e in (L.Edge.BOTTOM, L.Edge.RIGHT):
            L.set_anchor(w, e, False)
        if mon is not None:
            L.set_monitor(w, mon)
        w.connect("realize", self._no_input)
        self._measure = Painter(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), 300, 1.0, False)

    @staticmethod
    def _no_input(win: Any) -> None:
        surf = win.get_surface()
        if surf is not None:
            surf.set_input_region(cairo.Region())

    def set_monitor(self, mon: Any) -> None:
        self.mon = mon
        if mon is not None:
            self.L.set_monitor(self.win, mon)

    def show(self, tip: Tip, gx: float, gy: float, theme_state: dict[str, Any]) -> None:
        s = self.scale
        self.use_theme(theme_state)
        self.tip = tip
        w, h, _ = layout(self._measure, tip)
        sw, sh = int(w * s + 0.999), int(h * s + 0.999)
        g = self.mon.get_geometry() if self.mon is not None else None
        bw, bh = (g.width, g.height) if g else (1 << 14, 1 << 14)
        x, y = place(sw, sh, gx, gy, bw, bh)
        self.L.set_margin(self.win, self.L.Edge.LEFT, int(x))
        self.L.set_margin(self.win, self.L.Edge.TOP, int(y))
        if (sw, sh) != self.size:
            self.size = (sw, sh)
            self.area.set_content_width(sw)
            self.area.set_content_height(sh)
        self.theme_state = theme_state
        self.win.set_visible(True)
        self.area.queue_draw()

    def hide(self) -> None:
        if self.win.get_visible():
            self.win.set_visible(False)
        self.tip = None

    def _draw(self, area: Any, cr: Any, w: int, h: int) -> None:
        if self.tip is None:
            return
        self.use_theme(self.theme_state)
        cr.scale(self.scale, self.scale)
        paint_tip(Painter(cr, 300, 1.0, True), self.tip)
