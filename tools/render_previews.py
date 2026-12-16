#!/usr/bin/env python3
import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cairo
import numpy as np

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as A
from mhfu_meter.ui import themes
from mhfu_meter.ui import uistate as U
from mhfu_meter.ui.icons import set_sprites

STATES = ("damage", "attacks", "timeline", "parts", "hits", "history", "ended", "compact", "menu", "stunned")
STATE_TITLES = {
    "damage": "Damage (in quest)",
    "attacks": "Attacks + hover",
    "timeline": "Timeline",
    "parts": "Parts",
    "hits": "Hits",
    "history": "History",
    "ended": "End of quest",
    "compact": "Compact",
    "menu": "Mode menu open",
    "stunned": "Stun triggered",
}
MARGIN = 28


class Cfg:
    numbers = "full"
    rank_numbers = False

    def __init__(self, theme):
        self.theme = theme


def _icons(style="tint"):
    try:
        from mhfu_meter import isoicons

        if isoicons.ensure_cache():
            set_sprites(isoicons.load_sprites(), style)
            return True
    except Exception as e:
        print(f"icons: vector fallback ({e!r})", file=sys.stderr)
    set_sprites({}, "vector")
    return False


def build_state(name, theme):
    status = {"ended": "ended", "history": "village"}.get(name, "quest")
    skip = 160
    if name == "stunned":
        skip = next(ev[0] for ev in DemoEngine()._quest(0)["events"] if ev[1] == "stun") + 1.0
    e = DemoEngine(skip=skip)
    e.force_status(status)
    e.start()
    snap = A.sanitize(e.snapshot())
    st = U.new_state(snap, Cfg(theme), {})
    st["history_all"] = e.history(30)
    st["history"] = st["history_all"][:8]
    st["session"] = e.session()
    st["now"] = 0
    if name == "attacks":
        local = next(s["id"] for s in snap["sources"] if s.get("local"))
        st["view"], st["drill"] = "damage", ("attacks", local)
    elif name in ("timeline", "parts", "hits", "history"):
        st["view"] = name
    elif name == "compact":
        st["compact"] = True
    elif name == "menu":
        st["menu"] = "mode"
    return st


def layout(st, width):
    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    return A.render(probe, st, width, 0.85, draw=False)


def render_panel(theme, name, scale):
    t = themes.get(theme)
    W = t.layout_width
    st = build_state(name, theme)
    h = layout(st, W)
    if name == "attacks":
        rows = [r for r in st["regions"] if r[4][0] == "row"]
        if rows:
            st["hover"] = rows[min(1, len(rows) - 1)][4]
            h = layout(st, W)
    k = scale * t.zoom
    sw, sh = math.ceil(W * k), math.ceil(h * k)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw, sh)
    cr = cairo.Context(surf)
    cr.scale(k, k)
    A.render(cr, st, W, 0.85, draw=True)
    return surf, sw, sh


def _noise(h, w, cells, rng):
    g = rng.random((cells + 1, cells + 1))
    ys = np.linspace(0, cells, h, endpoint=False)
    xs = np.linspace(0, cells, w, endpoint=False)
    y0, x0 = ys.astype(int), xs.astype(int)
    fy, fx = (ys - y0)[:, None], (xs - x0)[None, :]
    fy, fx = fy * fy * (3 - 2 * fy), fx * fx * (3 - 2 * fx)
    a = g[y0][:, x0]
    b = g[y0][:, x0 + 1]
    c = g[y0 + 1][:, x0]
    d = g[y0 + 1][:, x0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def background(w, h, seed=7):
    rng = np.random.default_rng(seed)
    n = _noise(h, w, 3, rng) * 0.5 + _noise(h, w, 7, rng) * 0.3 + _noise(h, w, 19, rng) * 0.2
    yy = np.linspace(0, 1, h)[:, None] * np.ones((1, w))
    sky = np.array([0.80, 0.78, 0.62])
    grass = np.array([0.36, 0.46, 0.22])
    earth = np.array([0.30, 0.22, 0.13])
    dark = np.array([0.08, 0.10, 0.06])
    t1 = np.clip((yy - 0.15 + (n - 0.5) * 0.5) / 0.35, 0, 1)[..., None]
    t2 = np.clip((yy - 0.45 + (n - 0.5) * 0.6) / 0.3, 0, 1)[..., None]
    t3 = np.clip((yy - 0.70 + (n - 0.5) * 0.5) / 0.3, 0, 1)[..., None]
    img = sky * (1 - t1) + grass * t1
    img = img * (1 - t2) + earth * t2
    img = img * (1 - t3) + dark * t3
    blobs = _noise(h, w, 5, rng)
    img = img * (0.75 + 0.5 * blobs[..., None])
    img += (rng.random((h, w, 1)) - 0.5) * 0.03
    img = np.clip(img, 0, 1)
    a = np.empty((h, w, 4), np.uint8)
    a[..., 0] = (img[..., 2] * 255).astype(np.uint8)
    a[..., 1] = (img[..., 1] * 255).astype(np.uint8)
    a[..., 2] = (img[..., 0] * 255).astype(np.uint8)
    a[..., 3] = 255
    surf = cairo.ImageSurface.create_for_data(memoryview(a).cast("B"), cairo.FORMAT_ARGB32, w, h, w * 4)
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(out)
    cr.set_source_surface(surf, 0, 0)
    cr.paint()
    return out


_BG = {}


def big_bg(scale):
    if scale not in _BG:
        _BG[scale] = background(int(900 * scale), int(900 * scale))
    return _BG[scale]


def composite(panel, pw, ph, scale, ox=0.62, oy=0.1):
    m = int(MARGIN * scale)
    w, h = pw + 2 * m, ph + 2 * m
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(out)
    bg = big_bg(scale)
    cr.set_source_surface(bg, -int((bg.get_width() - w) * ox), -int(max(0, bg.get_height() - h) * oy))
    cr.paint()
    cr.set_source_surface(panel, m, m)
    cr.paint()
    return out


def _label(cr, s, x, y, size, color=(1, 1, 1)):
    import gi

    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo

    lay = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string("Adwaita Sans Bold")
    fd.set_absolute_size(size * Pango.SCALE)
    lay.set_font_description(fd)
    lay.set_text(s, -1)
    cr.set_source_rgb(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, lay)


def sheet(items, path, title, scale, cols=None):
    gap = int(16 * scale)
    cap = int(22 * scale)
    cols = min(cols or len(items), len(items))
    rows = [items[i : i + cols] for i in range(0, len(items), cols)]
    colw = [max(it[1].get_width() for it in (r[c] for r in rows if c < len(r))) for c in range(cols)]
    rowh = [max(it[1].get_height() for it in r) + cap for r in rows]
    W = sum(colw) + gap * (cols + 1)
    H = sum(rowh) + gap * (len(rows) + 1) + cap
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(out)
    cr.set_source_rgb(0.12, 0.12, 0.13)
    cr.paint()
    _label(cr, title, gap, gap * 0.4, 14 * scale)
    y = cap + gap
    for r, rh in zip(rows, rowh):
        x = gap
        for c, (caption, s) in enumerate(r):
            _label(cr, caption, x, y, 10.5 * scale, (0.8, 0.8, 0.82))
            cr.set_source_surface(s, x, y + cap)
            cr.paint()
            x += colw[c] + gap
        y += rh + gap
    out.write_to_png(str(path))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--themes", default="")
    ap.add_argument("--states", default="")
    ap.add_argument("--out", default=str(ROOT / "previews"))
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--no-sheets", action="store_true")
    args = ap.parse_args(argv)
    _icons()
    names = [n for n in args.themes.split(",") if n] or themes.names()
    states = [s for s in args.states.split(",") if s] or list(STATES)
    out = Path(args.out)
    shots = {}
    for i, st in enumerate(states):
        for tn in names:
            panel, pw, ph = render_panel(tn, st, args.scale)
            img = composite(panel, pw, ph, args.scale, ox=0.25 + 0.5 * (i % 2), oy=(0.05, 0.6, 0.95, 0.35)[i % 4])
            d = out / tn
            d.mkdir(parents=True, exist_ok=True)
            img.write_to_png(str(d / f"{st}.png"))
            shots[(tn, st)] = img
            print(d / f"{st}.png")
    if args.no_sheets:
        return 0
    for st in states:
        items = [("%s (%d px)" % (themes.get(tn).label, themes.get(tn).width), shots[(tn, st)]) for tn in names]
        sheet(items, out / f"compare_{st}.png", STATE_TITLES.get(st, st), args.scale)
    for tn in names:
        t = themes.get(tn)
        items = [(STATE_TITLES.get(st, st), shots[(tn, st)]) for st in states]
        sheet(
            items,
            out / tn / "overview.png",
            "%s  |  %d px  |  %s" % (t.label, t.width, t.description),
            args.scale,
            cols=4,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
