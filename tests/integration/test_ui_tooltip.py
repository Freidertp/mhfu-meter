import unittest

import cairo

from mhfu_meter.ui import tooltip as T
from mhfu_meter.ui.paint import Painter


def painter(draw=False, w=300, h=200):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    return Painter(cairo.Context(surf), w, 1.0, draw), surf


def opaque_pixels(surf):
    data = bytes(surf.get_data())
    return sum(1 for i in range(3, len(data), 4) if data[i])


class ContentTests(unittest.TestCase):
    def test_none_without_action_or_with_menu(self):
        st = {"tips": {"a": ("Title", "note")}}
        self.assertIsNone(T.content(st, None))
        self.assertIsNone(T.content({**st, "menu": True}, "a"))
        self.assertIsNone(T.content(st, "missing"))
        self.assertIsNone(T.content({"tips": {"a": ("", "")}}, "a"))

    def test_title_note_and_rows(self):
        st = {"tips": {"a": ("Title", "a note")}, "tip_rows": {"a": [("Hits", "5")]}}
        self.assertEqual(T.content(st, "a"), ("Title", [("Hits", "5")], "a note"))

    def test_missing_note_and_title_only_rows(self):
        self.assertEqual(T.content({"tips": {"a": ("T",)}}, "a"), ("T", [], ""))
        st = {"tips": {"a": ("", "")}, "tip_rows": {"a": [("x", "1")]}}
        self.assertEqual(T.content(st, "a"), ("", [("x", "1")], ""))
        st = {"tips": {"a": ("", "only a note")}}
        self.assertEqual(T.content(st, "a"), ("", [], "only a note"))


class PlaceTests(unittest.TestCase):
    def test_default_offset_below_right(self):
        self.assertEqual(T.place(50, 20, 10, 10, 400, 300), (24, 26))

    def test_flips_at_right_and_bottom_edges(self):
        self.assertEqual(T.place(50, 20, 380, 290, 400, 300), (316, 254))

    def test_clamped_inside_bounds(self):
        x, y = T.place(500, 400, 10, 10, 300, 200)
        self.assertEqual((x, y), (0, 0))
        x, y = T.place(50, 20, -100, -100, 400, 300)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)


class LayoutTests(unittest.TestCase):
    def test_wrap_breaks_long_text_and_keeps_words(self):
        p, _ = painter()
        text = "one two three four five six seven eight nine ten eleven twelve"
        lines = T._wrap(p, text, T.NOTE_SIZE, 80)
        self.assertGreater(len(lines), 2)
        self.assertEqual(" ".join(lines), text)
        self.assertEqual(T._wrap(p, "", T.NOTE_SIZE, 80), [])
        self.assertEqual(T._wrap(p, "word", T.NOTE_SIZE, 1), ["word"])

    def test_layout_grows_with_rows_and_note(self):
        p, _ = painter()
        w0, h0, l0 = T.layout(p, ("Title", [], ""))
        w1, h1, _ = T.layout(p, ("Title", [("a", "1"), ("b", "2")], ""))
        w2, h2, l2 = T.layout(p, ("Title", [], "a fairly long note " * 6))
        self.assertEqual(l0, [])
        self.assertEqual(h1 - h0, 2 * T.LINE)
        self.assertGreater(len(l2), 1)
        self.assertEqual(h2 - h0, (T.LINE - 3) * len(l2))
        self.assertLessEqual(w2, T.MAXW + 1)
        self.assertGreaterEqual(w0, 110 + 2 * T.PADX)
        self.assertGreaterEqual(w1, w0)

    def test_layout_without_title_has_no_title_line(self):
        p, _ = painter()
        _, with_title, _ = T.layout(p, ("T", [("a", "1")], ""))
        _, without, _ = T.layout(p, ("", [("a", "1")], ""))
        self.assertEqual(with_title - without, T.TITLE_LINE)

    def test_row_and_note_gap(self):
        p, _ = painter()
        _, both, _ = T.layout(p, ("", [("a", "1")], "note"))
        _, rows, _ = T.layout(p, ("", [("a", "1")], ""))
        _, note, _ = T.layout(p, ("", [], "note"))
        self.assertEqual(both, rows + note - 2 * T.PADY + 2)


class PaintTests(unittest.TestCase):
    def test_paint_tip_returns_layout_size_and_draws_inside_it(self):
        p, surf = painter(True)
        tip = ("Title", [("Hits", "5")], "a note")
        w, h, _ = T.layout(p, tip)
        self.assertEqual(T.paint_tip(p, tip, 20, 10), (w, h))
        data = bytes(surf.get_data())
        stride = surf.get_stride()

        def alpha(x, y):
            return data[y * stride + x * 4 + 3]

        self.assertGreater(alpha(20, 10), 0)
        self.assertGreater(alpha(20 + w - 1, 10 + h - 1), 0)
        self.assertEqual(alpha(19, 9), 0)
        self.assertEqual(alpha(20 + w + 1, 10 + h + 1), 0)

    def test_draw_inpanel_needs_tip_and_pointer(self):
        st = {"tips": {"a": ("Title", "note")}, "hover": "a", "pointer": (50, 40)}
        for broken in ({**st, "pointer": None}, {**st, "hover": None}, {**st, "menu": True}):
            _, surf = painter()
            T.draw_inpanel(cairo.Context(surf), broken, 300, 200)
            self.assertEqual(opaque_pixels(surf), 0)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 200)
        T.draw_inpanel(cairo.Context(surf), st, 300, 200)
        self.assertGreater(opaque_pixels(surf), 100)


if __name__ == "__main__":
    unittest.main()
