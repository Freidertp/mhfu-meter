#!/usr/bin/env python3
import argparse
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

FAMILY = "Archivo Meter Condensed"
NOTE = (
    "Modified version of Archivo (github.com/Omnibus-Type/Archivo): static instance of the variable font, "
    f"renamed {FAMILY}."
)
STYLES = (("SemiBold", 600, {"wdth": 83.5, "wght": 675}), ("Bold", 700, {"wdth": 84.0, "wght": 750}))


def build(src, out):
    out.mkdir(parents=True, exist_ok=True)
    for style, weight, loc in STYLES:
        font = instancer.instantiateVariableFont(TTFont(src), dict(loc))
        names = font["name"]
        for nid in (1, 2, 3, 4, 6, 16, 17, 21, 22, 25):
            names.removeNames(nameID=nid)
        ps = FAMILY.replace(" ", "") + "-" + style
        for nid, val in (
            (1, FAMILY),
            (2, style),
            (3, ps),
            (4, FAMILY + " " + style),
            (6, ps),
            (16, FAMILY),
            (17, style),
        ):
            names.setName(val, nid, 3, 1, 0x409)
        names.removeNames(nameID=10)
        names.setName(NOTE, 10, 3, 1, 0x409)
        font["OS/2"].usWeightClass = weight
        font["OS/2"].usWidthClass = 5
        if "STAT" in font:
            del font["STAT"]
        path = out / (ps + ".ttf")
        font.save(path)
        print(path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("variable_font")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "mhfu_meter" / "assets" / "fonts"))
    a = ap.parse_args(argv)
    build(a.variable_font, Path(a.out))


if __name__ == "__main__":
    main()
