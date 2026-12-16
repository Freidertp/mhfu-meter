#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import cairo
import render_previews as RP

from mhfu_meter import kitchen
from mhfu_meter.ui import app as A
from mhfu_meter.ui import themes
from mhfu_meter.ui import uistate as U


def main(argv):
    ap = argparse.ArgumentParser(description="Render the food menu preview to a PNG.")
    ap.add_argument("snapshot", nargs="?", help="kitchen snapshot (default: captures/kitchen/menu3.bin)")
    ap.add_argument("output", nargs="?", help="output PNG (default: previews/food_menu3.png)")
    ap.add_argument("--hover", metavar="[KIND:]INDEX", help="hover a row, e.g. 3 or food:3")
    ap.add_argument("--style", default="list", help="food style (default: list)")
    ap.add_argument("--more", action="store_true", help="show the extended list")
    ap.add_argument("-v", action="store_true", help="also print the combos")
    ap.parse_args(argv)
    hover = None
    if "--hover" in argv:
        i = argv.index("--hover")
        h = argv[i + 1]
        hover = (h.split(":")[0], int(h.split(":")[1])) if ":" in h else ("food", int(h))
        del argv[i : i + 2]
    style = "list"
    if "--style" in argv:
        i = argv.index("--style")
        style = argv[i + 1]
        del argv[i : i + 2]
    argv = [a for a in argv if a not in ("--more", "-v")]
    src = argv[0] if argv else str(ROOT / "captures/kitchen/menu3.bin")
    out = argv[1] if len(argv) > 1 else str(ROOT / "previews/food_menu3.png")
    k = kitchen.Decoder().read(kitchen.SnapshotReader(src))
    snap = A.sanitize({"status": "village", "kitchen": k})
    theme = "glassmin_a"
    st = U.new_state(snap, RP.Cfg(theme), {"mode": "food"})
    st["now"] = 0
    st["food_style"] = style
    if "--more" in sys.argv:
        st["food_more"] = True
    t = themes.get(theme)
    W = t.layout_width
    h = RP.layout(st, W)
    if hover:
        st["hover"] = hover
        h = RP.layout(st, W)
    scale = 2
    kz = scale * t.zoom
    import math

    sw, sh = math.ceil(W * kz), math.ceil(h * kz)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw, sh)
    cr = cairo.Context(surf)
    cr.scale(kz, kz)
    A.render(cr, st, W, 0.85, draw=True)
    img = RP.composite(surf, sw, sh, scale)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.write_to_png(out)
    print("wrote", out, "clipped:", st.get("_clipped"))
    if "-v" in sys.argv:
        for c in (k or {}).get("combos", []):
            print("{:<70} {}".format(kitchen.combo_names(c), c["effect"]))


if __name__ == "__main__":
    main(sys.argv[1:])
