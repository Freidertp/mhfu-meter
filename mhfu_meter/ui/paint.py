from __future__ import annotations

import math

import cairo

from . import textengine
from . import themes as _themes
from .icons import draw_weapon


class _Active:
    def __init__(self):
        object.__setattr__(self, "_t", None)

    def __getattr__(self, name):
        t = object.__getattribute__(self, "_t")
        if t is None:
            t = _themes.get()
            object.__setattr__(self, "_t", t)
        return getattr(t, name)


K = _Active()


def use(theme):
    t = theme if isinstance(theme, _themes.Theme) else _themes.get(theme)
    object.__setattr__(K, "_t", t)
    return t


_D = _themes.Theme(name="_", label="_")
FONT = _D.font
BG, TXT, DIM, ACCENT = _D.bg, _D.txt, _D.dim, _D.accent
RED, AMBER, GREEN, CYAN = _D.red, _D.amber, _D.green, _D.cyan
SRC_COLORS = _D.src_colors
OUTCOME_COLORS = _D.outcome_colors
PAD = _D.pad
ICON = _D.icon
ICON_W = _D.icon_w
TITLE_H = _D.title_h


def fmt_time(s):
    s = max(0, int(s or 0))
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_int(n):
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "0"


def fnum(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def hp_color(pct):
    stops = [(15, K.red), (35, K.amber), (60, K.green)]
    if pct <= stops[0][0]:
        return K.red
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if pct <= p1:
            return lerp(c0, c1, (pct - p0) / (p1 - p0))
    return K.green


def src_color(sid):
    sc = K.src_colors
    return sc.get(sid, sc["other"])


def round_rect(cr, x, y, w, h, r):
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


def default_panel(p, w, h, opacity):
    cr = p.cr
    cr.set_operator(cairo.OPERATOR_SOURCE)
    round_rect(cr, 0, 0, w, h, K.radius)
    if K.bg2 is not None:
        g = cairo.LinearGradient(0, 0, 0, h)
        g.add_color_stop_rgba(0, *K.bg, opacity)
        g.add_color_stop_rgba(1, *K.bg2, opacity)
        cr.set_source(g)
    else:
        cr.set_source_rgba(*K.bg, opacity)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    if K.border is not None and K.border_alpha > 0:
        bw = K.border_w
        round_rect(cr, bw / 2, bw / 2, w - bw, h - bw, max(0, K.radius - bw / 2))
        cr.set_source_rgba(*K.border, K.border_alpha)
        cr.set_line_width(bw)
        cr.stroke()


def default_titlebar(p, w, th):
    p.rect(K.pad, th, w - 2 * K.pad, 1, K.dim, K.sep_alpha, 0)


def default_bar(p, x, y, w, h, frac, color, local, hover, has_bar):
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


def default_hp_bar(p, x, y, w, h, pct, color, dead):
    r = 1 if h <= 3 else 2
    p.rect(x, y, w, h, K.ink, 0.12, r)
    p.rect(x, y, w * pct / 100.0, h, color, 0.95, r)


def default_chip(p, x, y, w, h, color):
    p.rect(x, y, w, h, color, K.chip_alpha, 3)


def default_menu(p, x, y, w, h):
    p.rect(x - 1, y - 1, w + 2, h + 2, K.ink, K.menu_border_alpha, 5)
    p.rect(x, y, w, h, K.menu_bg, 0.99, 4)


def default_menu_hover(p, x, y, w, h):
    p.rect(x, y, w, h, K.ink, 0.12, 3)


def default_dur(p, x, y, w, h, frac):
    p.rect(x + 3, y + h - 3, (w - 6) * frac, 2, K.amber, 0.9, 1)


def default_footer_sep(p, x, y, w):
    p.rect(x, y, w, 1, K.dim, 0.2, 0)


def hook(name):
    return getattr(K, name, None) or globals()["default_" + name[5:]]


class Painter:
    def __init__(self, cr, width, opacity, draw):
        self.cr, self.W, self.opacity, self.draw = cr, width, opacity, draw
        self.regions = []
        self.menu_regions = []
        self.tips = {}
        self.tip_rows = {}
        self.hover = None
        self.ranks = False
        self.sub_regions = self.regions
        self.clipped = []

    def call(self, name, *args):
        if self.draw:
            hook(name)(self, *args)

    def _layout(self, s, size, bold, w=None, align=None, role=None, spacing=0.0):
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

    def measure(self, s, size=11, bold=False, role=None, spacing=0.0):
        return self._layout(s, size, bold, role=role, spacing=spacing).size()[0] * K.text_condense

    def text(self, s, x, y, h, size=11, bold=False, color=None, alpha=1.0, w=None, align="l", role=None, spacing=0.0):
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
                cr.set_source_rgba(*K.shadow_color, K.text_shadow * alpha)
                lay.show(cr)
            cr.move_to(x, ty)
            cr.set_source_rgba(*color, alpha)
            lay.show(cr)
            if cond != 1.0:
                cr.restore()

    def fit(self, s, size, bold, maxw, role=None):
        return min(maxw, self.measure(s, size, bold, role) + 2)

    def name(self, label, x, y, h, size, local, maxw, color=None, you_alpha=0.6):
        self.text(label, x, y, h, size, bool(local), color, w=maxw)

    def rect(self, x, y, w, h, color, alpha=1.0, r=2):
        if self.draw and w > 0:
            round_rect(self.cr, x, y, w, h, r)
            self.cr.set_source_rgba(*color, alpha)
            self.cr.fill()

    def icon(self, key, x, y, h, color, alpha=0.95, size=None):
        size = K.icon if size is None else size
        if self.draw and key:
            draw_weapon(self.cr, key, x, y + (h - size) / 2, size, color, alpha)

    def line(self, x0, y0, x1, y1, color, alpha=1.0, w=1.0):
        if self.draw:
            cr = self.cr
            cr.set_source_rgba(*color, alpha)
            cr.set_line_width(w)
            cr.move_to(x0, y0)
            cr.line_to(x1, y1)
            cr.stroke()

    def tri(self, cx, cy, color, alpha=0.9, s=3.0):
        if self.draw:
            cr = self.cr
            cr.move_to(cx - s, cy - s * 0.5)
            cr.line_to(cx + s, cy - s * 0.5)
            cr.line_to(cx, cy + s * 0.7)
            cr.close_path()
            cr.set_source_rgba(*color, alpha)
            cr.fill()

    def menu_glyph(self, cx, cy, color=None, alpha=0.85):
        color = K.txt if color is None else color
        if K.draw_menu_glyph:
            if self.draw:
                K.draw_menu_glyph(self, cx, cy, color, alpha)
            return
        for dy in (-4, 0, 4):
            self.rect(cx - 6, cy + dy - 0.75, 12, 1.5, color, alpha, 0.7)

    def lock_glyph(self, cx, cy, color=None):
        if self.draw:
            color = K.amber if color is None else color
            cr = self.cr
            cr.set_source_rgba(*color, 0.95)
            cr.set_line_width(1.4)
            cr.arc(cx, cy - 2, 2.6, math.pi, 0)
            cr.line_to(cx + 2.6, cy)
            cr.move_to(cx - 2.6, cy - 2)
            cr.line_to(cx - 2.6, cy)
            cr.stroke()
            round_rect(cr, cx - 4, cy - 0.5, 8, 6, 1.2)
            cr.fill()

    def chip(self, x, y, h, s, color, bold=True, size=9.5, alpha=None):
        w = self.measure(s, size, bold) + 10
        self.call("draw_chip", x, y + 2, w, h - 4, color)
        self.text(s, x + 5, y, h, size, bold, color)
        return w

    def region(self, x0, y0, x1, y1, action):
        self.sub_regions.append((x0, y0, x1, y1, action))

    def tip(self, action, l1, l2="", rows=None):
        self.tips[action] = (l1, l2)
        if rows:
            self.tip_rows[action] = [(str(a), str(b)) for a, b in rows if b is not None]

    def label(self, s, x, y, h, w=None, align="l", color=None, alpha=None):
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

    def header(self, y, titles, cols, h=14, tips=None):
        self._hdr = list(titles)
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

    def row(self, y, spec, cols=(), rh=None, any_icon=False):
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
        if K.merge_cells and cells and getattr(self, "_hdr", None) and len(self._hdr) == len(cells):
            m = K.merge_cells(self._hdr, cells)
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

    def message(self, s, y, h=26):
        self.text(s, K.pad, y, h, 11, False, K.dim, w=self.W - 2 * K.pad)
        return h

    def kv(self, y, k, v, h=16, vcolor=None):
        self.text(k, K.pad + 4, y, h, 10, False, K.dim)
        kw = self.measure(k, 10) + 12
        self.text(v, self.W - K.pad - 4, y, h, 10, False, vcolor, w=self.W - 2 * K.pad - 8 - kw, align="r", role="num")
        return h

    def hp_block(self, m, y, bars=None):
        if K.draw_hp_block:
            return K.draw_hp_block(self, m, y, list(bars or []))
        PAD = K.pad
        bars = list(bars or [])
        pois_bar = any(b["slot"] == "poison" and b["triggered"] for b in bars)
        pct = max(0.0, min(100.0, fnum(m.get("pct"))))
        dead = bool(m.get("dead")) or fnum(m.get("hp")) <= 0
        name = str(m.get("name") or "?")
        tgt = None if dead else m.get("target_label")
        tw = min(100, self.measure("\u2192 " + str(tgt), 9.5) + 8) if tgt else 0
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
        elif m.get("target_label"):
            self.text("\u2192 " + str(m["target_label"]), rx, y, 18, 9.5, False, K.dim, w=100, align="r")
        chips = []
        if not dead:
            if m.get("capturable"):
                chips.append(("CAPTURE", K.green))
            if m.get("poisoned") and not pois_bar:
                chips.append(("POISON", K.src_colors["poison"]))
            if m.get("enraged"):
                chips.append(("ENRAGED", K.red))
                if isinstance(m.get("rage_s"), (int, float)) and m["rage_s"] > 0:
                    r = int(m["rage_s"])
                    chips.append(("Rage %d:%02d" % (r // 60, r % 60), K.dim))
        used = 0
        for s, c in chips:
            w = self.measure(s, 9.5, True) + 8
            self.text(s, rx - used, y + 18, 14, 9.5, True, c, align="r")
            used += w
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

    def status_bars(self, bars, y):
        if not bars:
            return 0
        PAD, gap, lh = K.pad, 12, 15
        cw = (self.W - 2 * PAD - gap) / 2.0
        for i, b in enumerate(bars):
            x = PAD + (i % 2) * (cw + gap)
            ry = y + (i // 2) * lh
            col = K.status_colors.get(b["slot"], K.accent)
            trig = b["triggered"]
            self.text(b["name"], x, ry, 11, 9.5, False, col if trig else K.dim, w=cw * 0.5)
            if trig:
                self.text(b["word"], x + cw, ry, 11, 9.5, True, col, w=cw * 0.6, align="r")
            else:
                self.text(
                    "{} / {}".format(fmt_int(int(b["acc"])), fmt_int(int(b["thr"]))),
                    x + cw,
                    ry,
                    11,
                    9.5,
                    False,
                    K.txt,
                    w=cw * 0.62,
                    align="r",
                    role="num",
                )
            self.rect(x, ry + 12, cw, 2, K.ink, 0.14, 0)
            if b["frac"] > 0:
                self.rect(x, ry + 12, max(1.0, cw * b["frac"]), 2, col, 0.95 if trig else 0.8, 0)
        return 4 + lh * ((len(bars) + 1) // 2)

    def cumulative_line(self, pts, color, alpha=1.0, w=1.2):
        if not self.draw or len(pts) < 2:
            return
        cr = self.cr
        cr.set_source_rgba(*color, alpha)
        cr.set_line_width(w)
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        cr.stroke()
