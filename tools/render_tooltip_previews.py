#!/usr/bin/env python3
import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import cairo
import render_previews as RP

from mhfu_meter.ui import app as A
from mhfu_meter.ui import themes, tooltip
from mhfu_meter.ui.paint import Painter


def render(theme, drill, out, scale=2):
    t = themes.get(theme)
    W = t.layout_width
    st = RP.build_state("damage", theme)
    if drill:
        local = next(s["id"] for s in st["snap"]["sources"] if s.get("local"))
        st["drill"] = ("attacks", local)
    h = RP.layout(st, W)
    rows = [r for r in st["regions"] if r[4] in st["tips"] and st["tips"][r[4]] and r[4][0] in ("drill", "row")]
    r = rows[0]
    st["hover"] = r[4]
    k = scale * t.zoom
    m = int(RP.MARGIN * scale) + 120
    pw, ph = math.ceil(W * k), math.ceil(h * k)
    img = cairo.ImageSurface(cairo.FORMAT_ARGB32, pw + 2 * m, ph + 2 * m)
    cr = cairo.Context(img)
    bg = RP.big_bg(scale)
    cr.set_source_surface(bg, -int((bg.get_width() - img.get_width()) * 0.62), 0)
    cr.paint()
    cr.save()
    cr.translate(m, m)
    cr.scale(k, k)
    A.render(cr, st, W, 0.85, draw=True)
    cr.restore()
    tip = tooltip.content(st, r[4])
    px, py = (r[0] + r[2]) / 2 - 20, (r[1] + r[3]) / 2
    cr.save()
    cr.translate(m, m)
    cr.scale(k, k)
    A.use_state_theme(st)
    p = Painter(cr, 300, 1.0, True)
    w, hh, _ = tooltip.layout(p, tip)
    cr.restore()
    gx, gy = m + px * k, m + py * k
    x, y = tooltip.place(
        int(w * k), int(hh * k), gx, gy, img.get_width(), img.get_height(), int(14 * scale), int(16 * scale)
    )
    cr.save()
    cr.translate(x, y)
    cr.scale(k, k)
    tooltip.paint_tip(Painter(cr, 300, 1.0, True), tip)
    cr.restore()
    img.write_to_png(str(out))
    print(out, tip)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--themes", default="skada,glassmin_a")
    ap.add_argument("--out", default=str(ROOT / "previews" / "tooltip"))
    args = ap.parse_args(argv)
    RP._icons()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for th in args.themes.split(","):
        render(th, False, out / (f"{th}_damage_tooltip.png"))
        render(th, True, out / (f"{th}_drilldown_tooltip.png"))


if __name__ == "__main__":
    main()
