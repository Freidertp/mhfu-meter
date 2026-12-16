#!/usr/bin/env python3
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, ROOT.as_posix())
sys.path.insert(0, (ROOT / "tools").as_posix())

import cairo

import render_previews as RP
from mhfu_meter import mem_replay
from mhfu_meter.ui import app as A
from mhfu_meter.ui import themes
from mhfu_meter.ui import uistate as U

REC = ROOT / "recordings"
MAIN = "20261212-103050"
POISON = "20261212-093448"
PARTNER = "20261212-114352"


class Cfg:
    numbers = "full"
    rank_numbers = False

    def __init__(self, theme, **opts):
        self.theme = theme
        for k, v in opts.items():
            setattr(self, k, v)


_CACHE = {}


def snapshot_of(name):
    if name not in _CACHE:
        res = mem_replay.replay(str(REC / name))
        _CACHE[name] = json.loads(json.dumps(res.records[0]))
    return _CACHE[name]


def state_for(name, theme, view="damage", drill=None, **opts):
    st = U.new_state(A.sanitize({"status": "village"}), Cfg(theme, **opts), {})
    st["saved"], st["view"], st["segment"], st["drill"], st["now"] = snapshot_of(name), view, "quest", drill, 0
    return st


def find_region(st, width, pred):
    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    A.render(probe, st, width, 0.85, draw=False)
    for r in st["regions"]:
        if pred(r[4]):
            return r[4]
    return None


def panel(st, theme, scale, hover=None):
    t = themes.get(theme)
    W = t.layout_width
    if hover is not None:
        st["hover"] = find_region(st, W, hover)
    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    h = A.render(probe, st, W, 0.85, draw=False)
    k = scale * t.zoom
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(math.ceil(W * k)), int(math.ceil(h * k)))
    cr = cairo.Context(surf)
    cr.scale(k, k)
    A.render(cr, st, W, 0.85, draw=True)
    return RP.composite(surf, surf.get_width(), surf.get_height(), scale, 0.5, 0.4)


def drill_hover(label_key=None):
    return lambda a: a[0] == "row" and (label_key is None or label_key in a[1])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "previews" / "skada"))
    ap.add_argument("--theme", default="skada")
    ap.add_argument("--scale", type=int, default=2)
    a = ap.parse_args(argv)
    RP._icons()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    th, sc = a.theme, a.scale

    def save(name, st, hover=None):
        img = panel(st, th, sc, hover)
        img.write_to_png(str(out / (name + ".png")))
        print(out / (name + ".png"))

    k = ("attacks", "h0")
    for tag, v in (("actual", "full"), ("prop", "short")):
        save("q4_" + tag, state_for(MAIN, th, drill=k, drill_cols=v), hover=drill_hover("a:22"))
    for tag, v in (("actual", True), ("prop", False)):
        save("q5_" + tag, state_for(MAIN, th, drill=k, status_inline=v), hover=drill_hover("a:22"))
    for tag, v in (("actual", True), ("prop", False)):
        save("q9_" + tag, state_for(MAIN, th, show_total=v), hover=(lambda a: a == ("mode_menu",)) if not v else None)
    save("applied_hunter_poison", state_for(POISON, th, drill=k), hover=lambda a: a[0] == "row" and a[1] == "dot")
    save("applied_damage_poison", state_for(POISON, th))
    save("applied_partner", state_for(PARTNER, th, drill=("attacks", "h1")), hover=drill_hover())
    save("applied_partner_busy", state_for(MAIN, th, drill=("attacks", "h1")), hover=drill_hover())
    return 0


if __name__ == "__main__":
    sys.exit(main())
