import unittest
from unittest import mock

import cairo

from mhfu_meter import analysis
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import frame, paint, uistate, views
from mhfu_meter.ui.paint import Painter


class Cfg:
    numbers = "full"
    rank_numbers = False
    theme = "skada"


def make_state(compact):
    e = DemoEngine(skip=160)
    e.force_status("quest")
    e.start()
    st = uistate.new_state(frame.sanitize(e.snapshot()), Cfg(), {})
    st["compact"] = compact
    return st


def painted(st, width=320):
    texts = []
    orig = Painter.text

    def spy(self, s, *a, **k):
        texts.append(str(s))
        return orig(self, s, *a, **k)

    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, width, 80))
    with mock.patch.object(Painter, "text", spy):
        h = frame.render(cr, st, width, 0.85)
    return h, texts


class CompactTest(unittest.TestCase):
    def test_numbers_equal_damage_table_local_row(self):
        for compact in (False, True):
            st = make_state(compact)
            _, texts = painted(st)
            st["compact"] = False
            cx = views.Ctx(st)
            tbl = analysis.damage_table(cx.log, "quest", cx.labels)
            row = next(r for r in tbl["rows"] if r["id"] == cx.local)
            want = "{} ({:.1f})".format(cx.n(row["damage"]), row["dps"])
            if compact:
                self.assertIn(want, texts)
            self.assertNotIn("/s", "".join(texts))

    def test_compact_height_and_single_tag(self):
        st = make_state(True)
        h, texts = painted(st)
        self.assertEqual(h, paint.K.compact_h)
        self.assertEqual(texts.count("Hunter"), 2)

    def test_every_theme_renders(self):
        from mhfu_meter.ui import themes

        for name in themes.names():
            st = make_state(True)
            st["theme"] = name
            _h, texts = painted(st)
            self.assertTrue(any("(" in t for t in texts), name)
            self.assertFalse(st["_clipped"], name)


if __name__ == "__main__":
    unittest.main()
