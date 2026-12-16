import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError as e:
    raise unittest.SkipTest(f"PySide6 not available: {e}") from None

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import frame, paint, textengine, themes
from mhfu_meter.ui.paint import Painter

APP = QApplication.instance() or QApplication(["test"])

try:
    textengine.PangoText()
    HAVE_PANGO = True
except Exception:
    HAVE_PANGO = False


def plain_theme(**kw):
    base = {"text_shadow": 0.0, "text_halo": 0.0, "text_condense": 1.0, "font_scale": 1.0}
    base.update(kw)
    return themes.get("skada").variant(**base)


def alpha_bbox(surf):
    surf.flush()
    w, h, stride, data = surf.get_width(), surf.get_height(), surf.get_stride(), bytes(surf.get_data())
    xs, ys = [], []
    for y in range(h):
        row = data[y * stride : y * stride + w * 4]
        a = row[3::4]
        for x, v in enumerate(a):
            if v:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


class QtEngineCase(unittest.TestCase):
    def setUp(self):
        self._saved_engine = textengine._ENGINE[:]
        self._saved_theme = paint.K._t
        textengine.use("qt")
        paint.use(plain_theme())

    def tearDown(self):
        textengine._ENGINE[:] = self._saved_engine
        object.__setattr__(paint.K, "_t", self._saved_theme)

    def painter(self, w=200, h=60, draw=True):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        return surf, cr, Painter(cr, w, 1.0, draw)


class Metrics(QtEngineCase):
    def test_measure_positive_and_grows_with_length(self):
        _, _, p = self.painter()
        a, b, c = p.measure("a"), p.measure("abcd"), p.measure("abcdefghij")
        self.assertGreater(a, 0)
        self.assertLess(a, b)
        self.assertLess(b, c)

    def test_measure_grows_with_size_and_bold(self):
        _, _, p = self.painter()
        self.assertLess(p.measure("Damage", size=9), p.measure("Damage", size=14))
        self.assertLessEqual(p.measure("Damage", size=11), p.measure("Damage", size=11, bold=True) + 0.01)

    def test_layout_size_is_int_pair(self):
        _, cr, _ = self.painter()
        w, h = textengine.get().layout(cr, "Hello", "sans", 400, 12, False, 0.0).size()
        self.assertIsInstance(w, int)
        self.assertGreater(h, 8)

    def test_has_family_bundled_font(self):
        self.assertTrue(textengine.get().has_family("Archivo Meter Condensed"))
        self.assertTrue(textengine.has_family("Archivo Meter Condensed"))
        self.assertFalse(textengine.has_family("No Such Family 12345"))


class Ellipsis(QtEngineCase):
    def test_long_text_clipped_short_not(self):
        _, _, p = self.painter()
        p.text("An extremely long string that cannot fit", 0, 0, 20, w=40)
        self.assertEqual(len(p.clipped), 1)
        self.assertTrue(p.clipped[0][0].startswith("An extremely"))
        p.clipped.clear()
        p.text("ok", 0, 0, 20, w=40)
        self.assertEqual(p.clipped, [])

    def test_ellipsized_text_stays_inside_box(self):
        surf, _, p = self.painter()
        p.text("An extremely long string that cannot fit", 10, 10, 20, w=40)
        bb = alpha_bbox(surf)
        self.assertIsNotNone(bb)
        self.assertGreaterEqual(bb[0], 9)
        self.assertLessEqual(bb[2], 10 + 40 + 1)

    def test_right_align_within_box(self):
        surf, _, p = self.painter()
        p.text("42", 100, 10, 20, align="r", w=60)
        bb = alpha_bbox(surf)
        self.assertLessEqual(bb[2], 101)
        self.assertGreaterEqual(bb[0], 100 - 60 - 1)


class Pixels(QtEngineCase):
    def test_text_changes_pixels_only_inside_expected_box(self):
        surf, _, p = self.painter()
        p.text("Hello", 30, 15, 20, color=(1, 1, 1))
        bb = alpha_bbox(surf)
        self.assertIsNotNone(bb)
        tw = p.measure("Hello")
        self.assertGreaterEqual(bb[0], 29)
        self.assertLessEqual(bb[2], 30 + tw + 2)
        self.assertGreaterEqual(bb[1], 14)
        self.assertLessEqual(bb[3], 15 + 20 + 1)

    def test_draw_false_leaves_surface_blank(self):
        surf, _, p = self.painter(draw=False)
        p.text("Hello", 30, 15, 20)
        self.assertIsNone(alpha_bbox(surf))

    def test_color_and_alpha_applied(self):
        surf, _, p = self.painter()
        p.text("MMMM", 10, 10, 20, size=14, bold=True, color=(1, 0, 0), alpha=1.0)
        surf.flush()
        data = bytes(surf.get_data())
        stride = surf.get_stride()
        best = max(
            (data[y * stride + x * 4 + 2], data[y * stride + x * 4 + 1], data[y * stride + x * 4 + 3])
            for y in range(60)
            for x in range(200)
        )
        self.assertGreater(best[0], 200)
        self.assertEqual(best[1], 0)

    def test_transform_scales_coordinates(self):
        s1, _c1, p1 = self.painter(200, 80)
        p1.text("Hi", 20, 5, 20)
        b1 = alpha_bbox(s1)
        s2, c2, p2 = self.painter(200, 80)
        c2.scale(2, 2)
        p2.text("Hi", 20, 5, 20)
        b2 = alpha_bbox(s2)
        self.assertGreaterEqual(b2[0], 2 * 20 - 3)
        self.assertGreater(b2[0], b1[0] + 15)
        self.assertGreater(b2[1], b1[1] + 5)
        self.assertGreater(b2[2] - b2[0], (b1[2] - b1[0]) * 1.5)

    def test_clip_rectangle_keeps_text_out(self):
        s0, _, p0 = self.painter()
        p0.text("ClipClipClip", 10, 10, 20, size=14, bold=True)
        full = alpha_bbox(s0)
        cut = full[0] + (full[2] - full[0]) // 2
        s1, c1, p1 = self.painter()
        c1.rectangle(0, 0, cut, 60)
        c1.clip()
        p1.text("ClipClipClip", 10, 10, 20, size=14, bold=True)
        bb = alpha_bbox(s1)
        self.assertIsNotNone(bb)
        self.assertLessEqual(bb[2], cut)
        self.assertLess(bb[2], full[2])

    def test_fully_clipped_draws_nothing(self):
        surf, cr, p = self.painter()
        cr.rectangle(150, 40, 10, 10)
        cr.clip()
        p.text("Hello", 10, 10, 20)
        self.assertIsNone(alpha_bbox(surf))

    def test_halo_adds_pixels_around_glyphs(self):
        s0, _, p0 = self.painter()
        p0.text("Halo", 30, 15, 20, size=14, bold=True, color=(1, 1, 1))
        base = alpha_bbox(s0)
        paint.use(plain_theme(text_halo=0.8))
        s1, _, p1 = self.painter()
        p1.text("Halo", 30, 15, 20, size=14, bold=True, color=(1, 1, 1))
        bb = alpha_bbox(s1)
        self.assertLessEqual(bb[0], base[0])
        self.assertLessEqual(bb[1], base[1])
        self.assertGreaterEqual(bb[2], base[2])
        self.assertGreater((bb[2] - bb[0]) * (bb[3] - bb[1]), (base[2] - base[0]) * (base[3] - base[1]))

    def test_shadow_theme_draws(self):
        paint.use(plain_theme().variant(text_shadow=0.6))
        surf, _, p = self.painter()
        p.text("Hello", 30, 15, 20)
        self.assertIsNotNone(alpha_bbox(surf))

    def test_non_image_surface_does_not_raise(self):
        import io

        surf = cairo.SVGSurface(io.BytesIO(), 100, 40)
        cr = cairo.Context(surf)
        Painter(cr, 100, 1.0, True).text("Hello", 5, 5, 20)

    def test_device_scale_surface(self):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 80)
        surf.set_device_scale(2, 2)
        cr = cairo.Context(surf)
        Painter(cr, 100, 1.0, True).text("Hi", 10, 5, 20)
        bb = alpha_bbox(surf)
        self.assertGreaterEqual(bb[0], 2 * 10 - 3)


class PanelHeightParity(QtEngineCase):
    @unittest.skipUnless(HAVE_PANGO, "Pango not available")
    def test_qt_and_pango_panel_heights_agree(self):
        probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        for name in themes.names():
            th = themes.get(name)
            for status in ("quest", "village", "no_emulator"):
                eng = DemoEngine(skip=100)
                eng.force_status(status)
                snap = frame.sanitize(eng.snapshot())

                class Cfg:
                    numbers, rank_numbers, theme = "full", False, name

                heights = {}
                for backend in ("qt", "pango"):
                    textengine.use(backend)
                    from mhfu_meter.ui import uistate

                    st = uistate.new_state(snap, Cfg(), {})
                    heights[backend] = frame.render(probe, st, th.layout_width, 0.85, draw=False)
                with self.subTest(theme=name, status=status):
                    self.assertAlmostEqual(heights["qt"], heights["pango"], delta=2)

    def test_qt_render_draws_every_theme(self):
        for name in themes.names():
            eng = DemoEngine(skip=100)
            eng.force_status("quest")
            snap = frame.sanitize(eng.snapshot())
            from mhfu_meter.ui import uistate

            class Cfg:
                numbers, rank_numbers, theme = "full", False, name

            st = uistate.new_state(snap, Cfg(), {})
            w = themes.get(name).layout_width
            h = frame.render(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), st, w, 0.85, draw=False)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, int(h) + 2)
            frame.render(cairo.Context(surf), st, w, 0.85, draw=True)
            with self.subTest(theme=name):
                self.assertIsNotNone(alpha_bbox(surf))


class EngineSelection(unittest.TestCase):
    def setUp(self):
        self._saved = textengine._ENGINE[:]
        self._env = os.environ.get("MHFU_TEXT")

    def tearDown(self):
        textengine._ENGINE[:] = self._saved
        if self._env is None:
            os.environ.pop("MHFU_TEXT", None)
        else:
            os.environ["MHFU_TEXT"] = self._env

    def test_use_qt_sets_engine(self):
        self.assertEqual(textengine.use("qt").name, "qt")
        self.assertIs(textengine.get(), textengine._ENGINE[0])

    def test_env_forces_qt(self):
        textengine._ENGINE[:] = []
        os.environ["MHFU_TEXT"] = "qt"
        self.assertEqual(textengine.get().name, "qt")

    def test_split_families(self):
        self.assertEqual(textengine.split_families(" A , B,, "), ["A", "B"])
        self.assertEqual(textengine.split_families(None), [])


if __name__ == "__main__":
    unittest.main()
