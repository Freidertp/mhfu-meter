#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, ROOT.as_posix())
sys.path.insert(0, (ROOT / "tools").as_posix())

import cairo

import render_previews as RP
from mhfu_meter.ui import fonts
from mhfu_meter.ui import themes
from mhfu_meter.ui.icons import set_sprites

SHOTS = (("damage", "damage"), ("attacks", "attacks"), ("timeline", "timeline"), ("parts", "parts"),
         ("history", "history"), ("ended", "ended"))
BG = (0.11, 0.115, 0.13)


def framed(panel, w, h, scale):
    m = int(28 * scale)
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, w + 2 * m, h + 2 * m)
    cr = cairo.Context(out)
    cr.set_source_rgb(*BG)
    cr.paint()
    cr.set_source_surface(panel, m, m)
    cr.paint()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "images"))
    ap.add_argument("--theme", default="skada")
    ap.add_argument("--scale", type=int, default=2)
    a = ap.parse_args(argv)
    fonts.register()
    set_sprites({}, "vector")
    themes.get(a.theme)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, state in SHOTS:
        panel, w, h = RP.render_panel(a.theme, state, a.scale)
        path = out / (name + ".png")
        framed(panel, w, h, a.scale).write_to_png(str(path))
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
