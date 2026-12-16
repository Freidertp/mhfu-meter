#!/usr/bin/env python3
import argparse
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, ROOT.as_posix())
sys.path.insert(0, (ROOT / "tools").as_posix())

import cairo
import render_previews as RP

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as A
from mhfu_meter.ui import fonts, themes
from mhfu_meter.ui import uistate as U
from mhfu_meter.ui.icons import set_sprites

SHOTS = (
    ("damage", "damage"),
    ("attacks", "attacks"),
    ("timeline", "timeline"),
    ("parts", "parts"),
    ("history", "history"),
    ("ended", "ended"),
)
BG = (0.11, 0.115, 0.13)
GIF_FPS = 10
GIF_SCALE = 2.0
GIF_QUEST = 0
GIF_PLAN = (
    ("damage", 3.0, 27.0, 40),
    ("attacks", 27.0, 36.0, 14),
    ("ended", 0.0, 0.0, 16),
)
SOCIAL_SIZE = (1280, 640)
SOCIAL_BG = (0.075, 0.08, 0.095)
TITLE = "MHFU Meter"
TAGLINE = "Live damage meter for Monster Hunter Freedom Unite on PPSSPP"


def framed(panel, w, h, scale):
    m = int(28 * scale)
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, w + 2 * m, h + 2 * m)
    cr = cairo.Context(out)
    cr.set_source_rgb(*BG)
    cr.paint()
    cr.set_source_surface(panel, m, m)
    cr.paint()
    return out


def demo_state(theme, view, demo_t, forced=None):
    e = DemoEngine()
    e._t0 = time.monotonic() - demo_t
    if forced:
        e.force_status(forced)
    snap = A.sanitize(e.snapshot())
    st = U.new_state(snap, RP.Cfg(theme), {})
    st["history_all"] = e.history(30)
    st["history"] = st["history_all"][:8]
    st["session"] = e.session()
    st["now"] = 0
    if view == "attacks":
        local = next(s["id"] for s in snap["sources"] if s.get("local"))
        st["view"], st["drill"] = "damage", ("attacks", local)
    return st


def panel_of(st, theme, scale, hover=False):
    t = themes.get(theme)
    w = t.layout_width
    h = RP.layout(st, w)
    if hover:
        rows = [r for r in st["regions"] if r[4][0] == "row"]
        if rows:
            st["hover"] = rows[min(1, len(rows) - 1)][4]
            h = RP.layout(st, w)
    k = scale * t.zoom
    sw, sh = math.ceil(w * k), math.ceil(h * k)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw, sh)
    cr = cairo.Context(surf)
    cr.scale(k, k)
    A.render(cr, st, w, 0.85, draw=True)
    return surf


def gif_frames(theme, scale):
    quest_len = DemoEngine()._quest(GIF_QUEST)["duration"]
    frames = []
    for view, t0, t1, n in GIF_PLAN:
        for i in range(n):
            if view == "ended":
                st = demo_state(theme, "damage", 0.0, "ended")
            else:
                t = t0 + (t1 - t0) * i / n
                st = demo_state(theme, view, min(t, quest_len - 0.5))
            frames.append(panel_of(st, theme, scale))
    return frames


def write_gif(frames, path):
    ff = shutil.which("ffmpeg")
    if not ff:
        raise SystemExit("ffmpeg is required for --gif but was not found on PATH")
    pw = max(f.get_width() for f in frames)
    ph = max(f.get_height() for f in frames)
    m = int(28 * GIF_SCALE)
    with tempfile.TemporaryDirectory() as tmp:
        for i, f in enumerate(frames):
            out = cairo.ImageSurface(cairo.FORMAT_RGB24, pw + 2 * m, ph + 2 * m)
            cr = cairo.Context(out)
            cr.set_source_rgb(*BG)
            cr.paint()
            cr.set_source_surface(f, m + (pw - f.get_width()) // 2, m)
            cr.paint()
            out.write_to_png(f"{tmp}/f{i:04d}.png")
        vf = (
            "split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];"
            "[b][p]paletteuse=dither=none:diff_mode=rectangle"
        )
        cmd = [ff, "-v", "error", "-y", "-framerate", str(GIF_FPS), "-i", f"{tmp}/f%04d.png"]
        cmd += ["-vf", vf, "-loop", "0", str(path)]
        subprocess.run(cmd, check=True)


def text(cr, s, x, y, family, size, color, bold=True):
    import gi

    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo

    lay = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription()
    fd.set_family(family)
    fd.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.SEMIBOLD)
    fd.set_absolute_size(size * Pango.SCALE)
    lay.set_font_description(fd)
    lay.set_text(s, -1)
    cr.set_source_rgb(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, lay)
    return lay.get_pixel_size()


def shadowed(cr, panel, x, y):
    w, h = panel.get_width(), panel.get_height()
    for i in range(12, 0, -1):
        cr.set_source_rgba(0, 0, 0, 0.035)
        r = i * 2.2
        cr.rectangle(x - r, y - r + 10, w + 2 * r, h + 2 * r)
        cr.fill()
    cr.set_source_rgb(*SOCIAL_BG)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.set_source_surface(panel, x, y)
    cr.paint()


def social_image(theme):
    w, h = SOCIAL_SIZE
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    cr = cairo.Context(out)
    cr.set_source_rgb(*SOCIAL_BG)
    cr.paint()
    glow = cairo.RadialGradient(940, 330, 20, 930, 330, 520)
    glow.add_color_stop_rgba(0, 0.2, 0.28, 0.36, 0.55)
    glow.add_color_stop_rgba(1, 0.2, 0.28, 0.36, 0)
    cr.set_source(glow)
    cr.paint()
    back = panel_of(demo_state(theme, "attacks", 30.0), theme, 1.35, hover=True)
    front = panel_of(demo_state(theme, "damage", 30.0), theme, 1.35)
    shadowed(cr, back, 760, 336)
    shadowed(cr, front, 690, 62)
    font = "Archivo Meter Condensed"
    text(cr, TITLE, 100, 200, font, 96, (0.95, 0.96, 0.97))
    cr.set_source_rgb(0.36, 0.72, 0.62)
    cr.rectangle(104, 322, 72, 5)
    cr.fill()
    y = 352
    for line in ("Live damage meter for", "Monster Hunter Freedom Unite", "on PPSSPP"):
        _, lh = text(cr, line, 102, y, font, 28, (0.68, 0.71, 0.76), bold=False)
        y += lh + 4
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "images"))
    ap.add_argument("--theme", default="skada")
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--gif", action="store_true")
    ap.add_argument("--social", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args(argv)
    fonts.register()
    set_sprites({}, "vector")
    themes.get(a.theme)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.gif or a.social or a.all:
        if a.gif or a.all:
            path = out / "hero.gif"
            write_gif(gif_frames(a.theme, GIF_SCALE), path)
            print(path)
        if a.social or a.all:
            path = out / "social-preview.png"
            social_image(a.theme).write_to_png(str(path))
            print(path)
        if not a.all:
            return 0
    for name, state in SHOTS:
        panel, w, h = RP.render_panel(a.theme, state, a.scale)
        path = out / (name + ".png")
        framed(panel, w, h, a.scale).write_to_png(str(path))
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
