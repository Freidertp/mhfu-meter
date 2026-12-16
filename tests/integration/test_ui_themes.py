import itertools
import os
import shutil
import tempfile
import unittest

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as A
from mhfu_meter.ui import settings, themes
from mhfu_meter.ui import uistate as U
from tests.support.slow import slow


class Cfg:
    numbers = "full"
    rank_numbers = False

    def __init__(self, theme):
        self.theme = theme


def probe():
    return cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


def state(theme, status="quest", skip=160, **kw):
    e = DemoEngine(skip=skip)
    e.force_status(status)
    e.start()
    st = U.new_state(A.sanitize(e.snapshot()), Cfg(theme), {})
    st["history_all"] = e.history(30)
    st["history"] = st["history_all"][:8]
    st["session"] = e.session()
    st["now"] = 0
    st.update(kw)
    return st, e


def paint(st, t):
    W = t.layout_width
    h = A.render(probe(), st, W, 0.85, draw=False)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(W * t.zoom * 2), int(h * t.zoom * 2) + 2)
    cr = cairo.Context(surf)
    cr.scale(t.zoom * 2, t.zoom * 2)
    A.render(cr, st, W, 0.85, draw=True)
    return h


class Themes(unittest.TestCase):
    def assert_no_cut_numbers(self, st, what):
        bad = [s for s, role in st.get("_clipped", []) if role == "num"]
        self.assertFalse(bad, f"{what}: numbers ellipsized {bad!r}")

    def test_default_theme_is_skada(self):
        self.assertEqual(themes.DEFAULT, "skada")
        self.assertEqual(settings.UiSettings().theme, "skada")
        self.assertEqual(settings.load("/nonexistent/c.toml").theme, "skada")
        self.assertEqual(themes.get("nope").name, "skada")
        self.assertIn("current", themes.names())
        self.assertEqual(themes.get("current").name, "current")

    def test_registry(self):
        self.assertIn("glassmin_a", themes.names())
        self.assertEqual(themes.get("nope").name, "skada")
        for n in themes.names():
            t = themes.get(n)
            self.assertEqual(t.name, n)
            self.assertGreaterEqual(t.layout_width, 300, n)
            self.assertTrue(t.label and t.description, n)

    @slow
    def test_every_theme_every_mode(self):
        for n in themes.names():
            t = themes.get(n)
            for status in ("quest", "ended", "village", "no_emulator"):
                for mode in U.MODE_IDS:
                    for menu in (None, "mode", "seg", "main"):
                        st, _ = state(n, status, view=mode, menu=menu)
                        with self.subTest(theme=n, status=status, mode=mode, menu=menu):
                            h = paint(st, t)
                            self.assertGreater(h, 20)
                            self.assert_no_cut_numbers(st, (n, status, mode, menu))
                st, _ = state(n, status, compact=True)
                paint(st, t)
                self.assert_no_cut_numbers(st, (n, status, "compact"))

    def test_drilldowns_and_hover(self):
        for n in themes.names():
            t = themes.get(n)
            st, _e = state(n)
            paint(st, t)
            local = next(s["id"] for s in st["snap"]["sources"] if s.get("local"))
            for drill, view in (
                (("attacks", local), "damage"),
                (("koattacks", local), "ko"),
                (("taken", local), "taken"),
            ):
                st["view"], st["drill"] = view, drill
                paint(st, t)
                for r in [r for r in st["regions"] if r[4][0] in ("row", "drill")][:3]:
                    st["hover"] = r[4]
                    paint(st, t)
                    self.assert_no_cut_numbers(st, (n, drill))
                st["hover"] = None

    def test_title_regions_do_not_overlap(self):
        for n in themes.names():
            t = themes.get(n)
            st, _ = state(n)
            paint(st, t)
            regs = sorted(r for r in st["regions"] if r[1] < t.title_h)
            for a, b in itertools.pairwise(regs):
                self.assertLessEqual(a[2], b[0] + 0.5, (n, a, b))
            self.assertTrue(all(r[2] <= t.layout_width + 0.5 for r in regs), n)

    def test_config_selects_theme(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "c.toml")
            for n in themes.names():
                t = themes.get(n)
                with open(p, "w") as f:
                    f.write(f'[ui]\ntheme = "{n}"\n')
                s = settings.load(p)
                self.assertEqual((s.theme, s.width), (n, t.layout_width))
                self.assertAlmostEqual(s.scale, t.zoom)
            with open(p, "w") as f:
                f.write('[ui]\ntheme = "bogus"\nwidth = 400\nscale = 2.0\n')
            s = settings.load(p)
            self.assertEqual((s.theme, s.width), ("skada", 400))
            self.assertAlmostEqual(s.scale, 2.0 * themes.get("skada").zoom)
            self.assertEqual(settings.load(p, theme="current").theme, "current")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
