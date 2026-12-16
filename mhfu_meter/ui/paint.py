from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any

import cairo

from . import textengine
from . import themes as _themes
from .icons import draw_weapon

if TYPE_CHECKING:
    from .themes import RGB, Theme

Color = Sequence[float]
Region = tuple[float, float, float, float, Any]


class _Active:
    def __init__(self) -> None:
        object.__setattr__(self, "_t", None)

    def __getattr__(self, name: str) -> Any:
        t = object.__getattribute__(self, "_t")
        if t is None:
            t = _themes.get()
            object.__setattr__(self, "_t", t)
        return getattr(t, name)


K = _Active()

WHITE: RGB = (1.0, 1.0, 1.0)
BLACK: RGB = (0.0, 0.0, 0.0)
TAG_H = 13
TAG_TEXT = 10.5
TARGET_NAME_W = 96
STATUS_WORDS = {"ko": "Stunned", "s1": "Tranquilized", "s2": "Asleep", "s4": "Paralyzed", "poison": "Poisoned"}


def use(theme: str | Theme | None) -> Theme:
    t = theme if isinstance(theme, _themes.Theme) else _themes.get(theme)
    object.__setattr__(K, "_t", t)
    return t


def fmt_time(s: Any) -> str:
    s = max(0, int(s or 0))
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_int(n: Any) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "0"


def fnum(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def lerp(a: Color, b: Color, t: float) -> RGB:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def hp_color(pct: float) -> RGB:
    stops = [(15, K.red), (35, K.amber), (60, K.green)]
    if pct <= stops[0][0]:
        return K.red
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if pct <= p1:
            return lerp(c0, c1, (pct - p0) / (p1 - p0))
    return K.green


def src_color(sid: str | None) -> Color:
    sc = K.src_colors
    return sc.get(sid, sc["other"])


def set_rgba(cr: cairo.Context, color: Color, alpha: float) -> None:
    cr.set_source_rgba(color[0], color[1], color[2], alpha)


def round_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2, h / 2))
    if r <= 0:
        cr.rectangle(x, y, max(0.0, w), max(0.0, h))
        return
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -1.5708, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
    cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
    cr.arc(x + r, y + r, r, 3.1416, 4.7124)
    cr.close_path()


def default_panel(p: Painter, w: float, h: float, opacity: float) -> None:
    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, K.radius)
    if K.bg2 is not None:
        g = cairo.LinearGradient(0, 0, 0, h)
        g.add_color_stop_rgba(0, K.bg[0], K.bg[1], K.bg[2], opacity)
        g.add_color_stop_rgba(1, K.bg2[0], K.bg2[1], K.bg2[2], opacity)
        cr.set_source(g)
    else:
        set_rgba(cr, K.bg, opacity)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    if K.border is not None and K.border_alpha > 0:
        bw = K.border_w
        round_rect(cr, bw / 2, bw / 2, w - bw, h - bw, max(0, K.radius - bw / 2))
        set_rgba(cr, K.border, K.border_alpha)
        cr.set_line_width(bw)
        cr.stroke()


def default_titlebar(p: Painter, w: float, th: float) -> None:
    p.rect(K.pad, th, w - 2 * K.pad, 1, K.dim, K.sep_alpha, 0)


def default_bar(
    p: Painter,
    x: float,
    y: float,
    w: float,
    h: float,
    frac: float,
    color: Color,
    local: bool,
    hover: bool,
    has_bar: bool,
) -> None:
    if has_bar:
        p.rect(x, y, w, h, K.ink, K.bar_track_alpha, K.bar_radius)
        p.rect(
            x,
            y,
            max(w * frac, K.min_bar_w if frac > 0 else 0),
            h,
            color,
            K.bar_alpha_local if local else K.bar_alpha,
            K.bar_radius,
        )
        if local and K.local_edge_w > 0:
            p.rect(x, y, K.local_edge_w, h, K.local_edge, 0.95, 1)
    if hover:
        p.rect(x, y, w, h, K.ink, K.hover_alpha, K.bar_radius)


def default_hp_bar(p: Painter, x: float, y: float, w: float, h: float, pct: float, color: Color, dead: bool) -> None:
    r = 1 if h <= 3 else 2
    p.rect(x, y, w, h, K.ink, 0.12, r)
    p.rect(x, y, w * pct / 100.0, h, color, 0.95, r)


def default_chip(p: Painter, x: float, y: float, w: float, h: float, color: Color) -> None:
    p.rect(x, y, w, h, color, K.chip_alpha, 3)


def default_menu(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x - 1, y - 1, w + 2, h + 2, K.ink, K.menu_border_alpha, 5)
    p.rect(x, y, w, h, K.menu_bg, 0.99, 4)


def default_menu_hover(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, K.ink, 0.12, 3)


def default_dur(p: Painter, x: float, y: float, w: float, h: float, frac: float) -> None:
    p.rect(x + 3, y + h - 3, (w - 6) * frac, 2, K.amber, 0.9, 1)


def hook(name: str) -> Callable[..., Any]:
    fn: Callable[..., Any] = getattr(K, name, None) or globals()["default_" + name[5:]]
    return fn


class Painter:
    def __init__(self, cr: cairo.Context, width: float, opacity: float, draw: bool) -> None:
        self.cr, self.W, self.opacity, self.draw = cr, width, opacity, draw
        self.regions: list[Region] = []
        self.menu_regions: list[Region] = []
        self.tips: dict[Any, tuple[str, str]] = {}
        self.tip_rows: dict[Any, list[tuple[str, str]]] = {}
        self.hover: Any = None
        self.ranks = False
        self.sub_regions = self.regions
        self.clipped: list[tuple[str, str | None]] = []
        self._header_titles: list[str] = []
        self.sources: list[dict[str, Any]] = []

    def call(self, name: str, *args: Any) -> None:
        if self.draw:
            hook(name)(self, *args)

    def _layout(
        self,
        s: object,
        size: float,
        bold: bool,
        w: float | None = None,
        align: str | None = None,
        role: str | None = None,
        spacing: float = 0.0,
    ) -> textengine.TextLayout:
        fam = K.font
        weight = K.weight_bold if bold else K.weight
        if role == "num":
            fam = K.font_num or K.font
        elif role == "title":
            fam = K.font_title or K.font
            if bold and K.weight_title:
                weight = K.weight_title
        width = max(0, w) / K.text_condense if w is not None else None
        return textengine.get().layout(
            self.cr, s, fam, weight, size * K.font_scale, K.tnum, spacing, width, align if w is not None else None
        )

    def measure(
        self, s: object, size: float = 11, bold: bool = False, role: str | None = None, spacing: float = 0.0
    ) -> float:
        return self._layout(s, size, bold, role=role, spacing=spacing).size()[0] * K.text_condense

    def text(
        self,
        s: object,
        x: float,
        y: float,
        h: float,
        size: float = 11,
        bold: bool = False,
        color: Color | None = None,
        alpha: float = 1.0,
        w: float | None = None,
        align: str = "l",
        role: str | None = None,
        spacing: float = 0.0,
    ) -> None:
        if color is None:
            color = K.txt
        if align == "r":
            if w is None:
                w = self.measure(s, size, bold, role, spacing) + 2
            x = x - w
        lay = self._layout(s, size, bold, w, align if w is not None else None, role, spacing)
        if w is not None and lay.is_ellipsized():
            self.clipped.append((str(s), role))
        if self.draw:
            cr = self.cr
            ly = lay.size()[1]
            ty = y + (h - ly) / 2
            cond = K.text_condense
            if cond != 1.0:
                cr.save()
                cr.translate(x, 0)
                cr.scale(cond, 1.0)
                x = 0
            if K.text_halo > 0:
                cr.move_to(x, ty)
                lay.halo(cr, (*K.shadow_color, K.text_halo * alpha), 2.0)
            if K.text_shadow > 0:
                cr.move_to(x, ty + 1)
                set_rgba(cr, K.shadow_color, K.text_shadow * alpha)
                lay.show(cr)
            cr.move_to(x, ty)
            set_rgba(cr, color, alpha)
            lay.show(cr)
            if cond != 1.0:
                cr.restore()

    def fit(self, s: object, size: float, bold: bool, maxw: float, role: str | None = None) -> float:
        return min(maxw, self.measure(s, size, bold, role) + 2)

    def name(
        self,
        label: str,
        x: float,
        y: float,
        h: float,
        size: float,
        local: object,
        maxw: float,
        color: Color | None = None,
    ) -> None:
        self.text(label, x, y, h, size, bool(local), color, w=maxw)

    def rect(self, x: float, y: float, w: float, h: float, color: Color, alpha: float = 1.0, r: float = 2) -> None:
        if self.draw and w > 0:
            round_rect(self.cr, x, y, w, h, r)
            set_rgba(self.cr, color, alpha)
            self.cr.fill()

    def icon(
        self, key: str, x: float, y: float, h: float, color: Color, alpha: float = 0.95, size: float | None = None
    ) -> None:
        size = K.icon if size is None else size
        if self.draw and key:
            draw_weapon(self.cr, key, x, y + (h - size) / 2, size, color, alpha)

    def line(
        self, x0: float, y0: float, x1: float, y1: float, color: Color, alpha: float = 1.0, w: float = 1.0
    ) -> None:
        if self.draw:
            cr = self.cr
            set_rgba(cr, color, alpha)
            cr.set_line_width(w)
            cr.move_to(x0, y0)
            cr.line_to(x1, y1)
            cr.stroke()

    def tri(self, cx: float, cy: float, color: Color, alpha: float = 0.9, s: float = 3.0) -> None:
        if self.draw:
            cr = self.cr
            cr.move_to(cx - s, cy - s * 0.5)
            cr.line_to(cx + s, cy - s * 0.5)
            cr.line_to(cx, cy + s * 0.7)
            cr.close_path()
            set_rgba(cr, color, alpha)
            cr.fill()

    def menu_glyph(self, cx: float, cy: float, color: Color | None = None, alpha: float = 0.85) -> None:
        color = K.txt if color is None else color
        if K.draw_menu_glyph:
            if self.draw:
                K.draw_menu_glyph(self, cx, cy, color, alpha)
            return
        for dy in (-4, 0, 4):
            self.rect(cx - 6, cy + dy - 0.75, 12, 1.5, color, alpha, 0.7)

    def lock_glyph(self, cx: float, cy: float, color: Color | None = None) -> None:
        if self.draw:
            color = K.amber if color is None else color
            cr = self.cr
            set_rgba(cr, color, 0.95)
            cr.set_line_width(1.4)
            cr.arc(cx, cy - 2, 2.6, math.pi, 0)
            cr.line_to(cx + 2.6, cy)
            cr.move_to(cx - 2.6, cy - 2)
            cr.line_to(cx - 2.6, cy)
            cr.stroke()
            round_rect(cr, cx - 4, cy - 0.5, 8, 6, 1.2)
            cr.fill()

    def chip(self, x: float, y: float, h: float, s: str, color: Color, bold: bool = True, size: float = 9.5) -> float:
        w = self.measure(s, size, bold) + 10
        self.call("draw_chip", x, y + 2, w, h - 4, color)
        self.text(s, x + 5, y, h, size, bold, color)
        return w

    def border(self, x: float, y: float, w: float, h: float, t: float, color: Color, alpha: float = 1.0) -> None:
        self.rect(x, y, w, t, color, alpha, 0)
        self.rect(x, y + h - t, w, t, color, alpha, 0)
        self.rect(x, y + t, t, h - 2 * t, color, alpha, 0)
        self.rect(x + w - t, y + t, t, h - 2 * t, color, alpha, 0)

    def eye(self, cx: float, cy: float, color: Color, alpha: float = 1.0) -> None:
        if not self.draw:
            return
        cr = self.cr
        cr.new_path()
        set_rgba(cr, color, alpha)
        cr.set_line_width(1.2)
        cr.move_to(cx - 5.5, cy)
        cr.curve_to(cx - 2.5, cy - 4.2, cx + 2.5, cy - 4.2, cx + 5.5, cy)
        cr.curve_to(cx + 2.5, cy + 4.2, cx - 2.5, cy + 4.2, cx - 5.5, cy)
        cr.stroke()
        cr.arc(cx, cy, 1.9, 0, 2 * math.pi)
        cr.fill()

    def tag_w(self, s: object, size: float = TAG_TEXT) -> float:
        return 5 + self.measure(s, size, True) + 5

    def tag(
        self,
        x: float,
        cy: float,
        s: object,
        fill: Color,
        alpha: float = 0.95,
        size: float = TAG_TEXT,
        color: Color = WHITE,
        outline: Color | None = None,
    ) -> float:
        w = self.tag_w(s, size)
        y = cy - TAG_H / 2
        self.rect(x, y, w, TAG_H, fill, alpha, 0)
        if outline is not None:
            self.border(x, y, w, TAG_H, 1, outline, 1.0)
        self.text(s, x + 5, y, TAG_H, size, True, color)
        return w

    def target_of(self, m: dict[str, Any]) -> dict[str, Any] | None:
        t = m.get("target")
        lab = m.get("target_label")
        if not isinstance(t, int) or isinstance(t, bool) or not lab:
            return None
        if m.get("dead") or fnum(m.get("hp"), 1.0) <= 0:
            return None
        sid = f"h{t}"
        src = next((s for s in self.sources if isinstance(s, dict) and s.get("id") == sid), {})
        return {"sid": sid, "label": str(lab), "local": bool(src.get("local")), "color": src_color(sid)}

    def target_w(self, ti: dict[str, Any], size: float = TAG_TEXT) -> float:
        return 5 + 11 + 4 + min(TARGET_NAME_W, self.measure(ti["label"], size, True)) + 5

    def target_tag(self, x: float, cy: float, ti: dict[str, Any], size: float = TAG_TEXT) -> float:
        tw = min(TARGET_NAME_W, self.measure(ti["label"], size, True))
        w = 5 + 11 + 4 + tw + 5
        y = cy - TAG_H / 2
        if ti["local"]:
            self.rect(x, y, w, TAG_H, lerp(ti["color"], BLACK, 0.22), 0.95, 0)
            fg: Color = WHITE
        else:
            self.rect(x, y, w, TAG_H, BLACK, 0.55, 0)
            self.border(x, y, w, TAG_H, 1, ti["color"], 1.0)
            fg = lerp(ti["color"], WHITE, 0.45)
        self.eye(x + 5 + 5.5, cy, fg, 1.0)
        self.text(ti["label"], x + 5 + 11 + 4, y, TAG_H, size, True, fg, w=tw + 1)
        return w

    def region(self, x0: float, y0: float, x1: float, y1: float, action: Any) -> None:
        self.sub_regions.append((x0, y0, x1, y1, action))

    def tip(self, action: Any, l1: str, l2: str = "", rows: Iterable[tuple[Any, Any]] | None = None) -> None:
        self.tips[action] = (l1, l2)
        if rows:
            self.tip_rows[action] = [(str(a), str(b)) for a, b in rows if b is not None]

    def label(
        self,
        s: object,
        x: float,
        y: float,
        h: float,
        w: float | None = None,
        align: str = "l",
        color: Color | None = None,
        alpha: float | None = None,
    ) -> None:
        s = str(s).upper() if K.header_upper else s
        self.text(
            s,
            x,
            y,
            h,
            K.header_size,
            False,
            K.dim if color is None else color,
            K.header_alpha if alpha is None else alpha,
            w=w,
            align=align,
            spacing=K.header_spacing,
        )

    def header(
        self, y: float, titles: Sequence[str], cols: Sequence[float], h: float = 14, tips: dict[str, Any] | None = None
    ) -> float:
        self._header_titles = list(titles)
        if K.merge_cells and K.merge_cells(titles, [""] * len(titles)) is not None:
            return 0
        x = self.W - K.pad - 4
        cols = [c * K.col_scale for c in cols]
        for w, t in zip(reversed(cols), reversed(titles)):
            self.label(t, x, y, h, w=w, align="r")
            if tips and t in tips:
                act = ("hdr", t)
                self.region(x - w, y, x, y + h, act)
                self.tip(act, *tips[t])
            x -= w
        return h

    def row(
        self,
        y: float,
        spec: dict[str, Any],
        cols: Sequence[float] = (),
        rh: float | None = None,
        any_icon: bool = False,
    ) -> float:
        rh = K.row_h if rh is None else rh
        cols = [c * K.col_scale for c in cols]
        W = self.W
        PAD = K.pad
        bw = W - 2 * PAD
        local = bool(spec.get("local"))
        color = spec.get("color") or K.accent
        act = spec.get("act")
        frac = max(0.0, min(1.0, spec.get("frac") or 0))
        hover = act is not None and act == self.hover
        self.call("draw_bar", PAD, y, bw, rh, frac, color, local, hover, spec.get("bar", True))
        if act is not None:
            self.region(PAD, y, W - PAD, y + rh, act)
        dim = spec.get("dim")
        x = W - PAD - 4
        cells = list(spec.get("cells") or [])
        if K.merge_cells and cells and self._header_titles and len(self._header_titles) == len(cells):
            m = K.merge_cells(self._header_titles, cells)
            if m is not None:
                cells = [m]
                cols = [self.measure(m, K.cell_text_size, True, role="num") + 6]
        cs = K.cell_text_size
        for i in range(len(cols) - 1, -1, -1):
            w = cols[i]
            c = cells[i] if i < len(cells) else ""
            if c != "":
                self.text(
                    c, x, y, rh, cs, (i == 0 and not dim) or local, K.dim if dim else K.txt, w=w, align="r", role="num"
                )
            x -= w
        lx = PAD + 7
        label = str(spec.get("label", "?"))
        if K.rank_inline and self.ranks and spec.get("rank"):
            label = "{}. {}".format(spec["rank"], label)
        elif self.ranks and spec.get("rank"):
            self.text(f"{spec['rank']}.", lx - 2, y, rh, 9.5, False, K.dim, w=17, role="num")
            lx += 16
        if spec.get("weapon"):
            ic = (K.local_icon or K.local_edge) if local else lerp(color, K.ink, K.icon_mix)
            self.icon(spec["weapon"], lx, y, rh, ic, 1.0)
        if spec.get("weapon") or any_icon:
            lx += K.icon_w
        maxw = x - lx - 6
        sub = spec.get("sub")
        col = K.dim if dim else K.txt
        ts = K.row_text_size
        if sub:
            lw = self.measure(label, ts, local) + 2
            sw = self.measure(sub, 9) + 2
            if lw + 6 + sw <= maxw:
                self.text(label, lx, y, rh, ts, local, col)
                self.text(sub, lx + lw + 5, y, rh, 9, False, spec.get("sub_color") or K.dim)
                return rh + K.row_gap
        if dim:
            self.text(label, lx, y, rh, ts, False, K.dim, w=maxw)
        else:
            self.name(label, lx, y, rh, ts, local, maxw)
        return rh + K.row_gap

    def message(self, s: object, y: float, h: float = 26) -> float:
        self.text(s, K.pad, y, h, 11, False, K.dim, w=self.W - 2 * K.pad)
        return h

    def kv(self, y: float, k: str, v: object, h: float = 16, vcolor: Color | None = None) -> float:
        self.text(k, K.pad + 4, y, h, 10, False, K.dim)
        kw = self.measure(k, 10) + 12
        self.text(v, self.W - K.pad - 4, y, h, 10, False, vcolor, w=self.W - 2 * K.pad - 8 - kw, align="r", role="num")
        return h

    def hp_block(self, m: dict[str, Any], y: float, bars: Iterable[dict[str, Any]] | None = None) -> float:
        if K.draw_hp_block:
            return K.draw_hp_block(self, m, y, list(bars or []))
        PAD = K.pad
        bars = list(bars or [])
        pois_bar = any(b["slot"] == "poison" and b["triggered"] for b in bars)
        pct = max(0.0, min(100.0, fnum(m.get("pct"))))
        dead = bool(m.get("dead")) or fnum(m.get("hp")) <= 0
        name = str(m.get("name") or "?")
        ti = None if dead else self.target_of(m)
        tw = self.target_w(ti, 9.5) if ti else 0
        self.text(
            name,
            PAD,
            y,
            18,
            K.monster_size,
            True,
            K.dim if dead else K.txt,
            w=self.W - 2 * PAD - max(44, tw + 6),
            role="title",
        )
        rx = self.W - PAD
        area = None if dead else m.get("area")
        if area:
            ax = (
                PAD
                + min(self.measure(name, K.monster_size, True, role="title"), self.W - 2 * PAD - max(44, tw + 6) - 60)
                + 10
            )
            self.text(str(area), ax, y + 2, 16, 9.5, False, K.dim, w=max(20, rx - max(44, tw + 6) - ax))
        if dead:
            self.text("DEAD", rx, y, 18, 9.5, True, K.dim, align="r")
        elif ti:
            self.target_tag(rx - tw, y + 9, ti, 9.5)
        used = 0.0
        if not dead:
            cx, _ = self.info_cluster(m, y + 24.5, pois_bar)
            used = self.W - PAD - cx
        hp = f"{fmt_int(max(0, fnum(m.get('hp'))))} / {fmt_int(m.get('max_hp'))}  ({pct:.1f}%)"
        self.text(hp, PAD, y + 18, 14, 10.5, False, K.dim if dead else K.txt, w=self.W - 2 * PAD - used - 4, role="num")
        by = y + 34
        bw = self.W - 2 * PAD
        bh = K.hp_bar_h
        self.call("draw_hp_bar", PAD, by, bw, bh, pct, hp_color(pct), dead)
        for key, alpha in (("capture_pct", 0.95), ("limp_pct", 0.5)):
            v = m.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 100 and not dead:
                x = PAD + bw * v / 100.0
                self.rect(x - 0.75, by - 2, 1.5, bh + 4, K.green if key == "capture_pct" else K.txt, alpha, 0.5)
        return 39 + bh + self.status_bars(bars, by + bh + 5)

    def status_bars(self, bars: Sequence[dict[str, Any]], y: float) -> float:
        if not bars:
            return 0
        PAD, W = K.pad, self.W
        bh = max(12, K.row_h - 6)
        ts = TAG_TEXT
        cw = (W - 2 * PAD - 2) / 3
        for i, b in enumerate(bars):
            x = PAD + (i % 3) * (cw + 1)
            ry = y + (i // 3) * (bh + 1)
            col = K.status_colors.get(b["slot"], K.accent)
            self.rect(x, ry, cw, bh, K.track, K.track_alpha, 0)
            if b["triggered"]:
                self.rect(x, ry, cw, bh, col, 0.95, 0)
                word = STATUS_WORDS.get(b["slot"], str(b["word"]).capitalize())
                self.text(word, x + 4, ry, bh, ts, True, BLACK, 0.9, w=cw - 8)
            else:
                fw = max(cw * b["frac"], 2 if b["frac"] > 0 else 0)
                self.rect(x, ry, fw, bh, lerp(col, BLACK, 0.35), 0.9, 0)
                nums = "{} / {}".format(fmt_int(int(b["acc"])), fmt_int(int(b["thr"])))
                nw = self.measure(nums, ts, True, role="num") + 2
                self.text(nums, x + cw - 4, ry, bh, ts, True, WHITE, w=nw, align="r", role="num")
                self.text(b["name"], x + 4, ry, bh, ts, True, WHITE, w=cw - 8 - nw - 4)
        rows = (len(bars) + 2) // 3
        return 1 + (bh + 1) * rows + 2

    def info_cluster(self, m: dict[str, Any], cy: float, pois_bar: bool, size: float = TAG_TEXT) -> tuple[float, bool]:
        x = self.W - K.pad
        shown = False
        if m.get("enraged"):
            s = "Enraged"
            r = m.get("rage_s")
            if isinstance(r, (int, float)) and not isinstance(r, bool) and r > 0:
                s += f" {int(r) // 60}:{int(r) % 60:02d}"
            w = self.tag_w(s, size)
            self.tag(x - w, cy, s, K.tag_red, 0.95, size)
            x -= w + 8
            shown = True
        if m.get("capturable"):
            w = self.tag_w("Capture", size)
            self.tag(x - w, cy, "Capture", K.tag_green, 0.95, size)
            x -= w + 8
            shown = True
        if m.get("poisoned") and not pois_bar:
            if not shown:
                x -= 4
            self.text("Poison", x, cy - TAG_H / 2, TAG_H, size, True, K.src_colors["poison"], align="r")
            x -= self.measure("Poison", size, True) + 8
            shown = True
        return x, shown

    def cumulative_line(
        self, pts: Sequence[tuple[float, float]], color: Color, alpha: float = 1.0, w: float = 1.2
    ) -> None:
        if not self.draw or len(pts) < 2:
            return
        cr = self.cr
        set_rgba(cr, color, alpha)
        cr.set_line_width(w)
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        cr.stroke()
