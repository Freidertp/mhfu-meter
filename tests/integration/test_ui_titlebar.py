import unittest

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as UA
from mhfu_meter.ui import tooltip
from mhfu_meter.ui import uistate as U
from tests.e2e import ui_probe as P
from tests.support.builders import Cfg


def render(status="quest", view="damage", history=None, chips=None, mutate=None, width=380):
    e = DemoEngine(skip=160)
    e.force_status(status)
    e.start()
    snap = UA.sanitize(e.snapshot())
    if mutate:
        mutate(snap)
    st = U.new_state(snap, Cfg(), {})
    st["view"] = view
    st["now"] = 100.0
    if history is not None:
        st["history_all"] = history
        st["history"] = history
    for text, exp in (chips or {}).items():
        st["chips"][text] = exp
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    h = UA.render(cr, st, width, 0.85, draw=False)
    with P.capturing() as cap:
        cap.on = True
        UA.render(cr, st, width, 0.85, draw=True)
        cap.on = False
    return st, [i.text for i in cap.items if i.kind == "text"], h


def hist(st_snap):
    mon = next(m for m in st_snap["monsters"] if m.get("large", True))
    return [
        {
            "id": "old",
            "outcome": "clear",
            "duration_s": 46.0,
            "target_species": [mon.get("species")],
            "targets": ["x"],
            "started": "2026-01-01T00:00:00",
            "players": [],
        }
    ]


def with_carts(n):
    def f(snap):
        snap["quest"]["carts"] = n

    return f


class TitleBar(unittest.TestCase):
    def test_carts_in_title_and_no_row(self):
        _st, txt, h = render(mutate=with_carts(1))
        self.assertIn("Carts 1", txt)
        _st, _txt, h0 = render(mutate=with_carts(0))
        self.assertEqual(h, h0)

    def test_no_carts_when_zero(self):
        _st, txt, _h = render(mutate=with_carts(0))
        self.assertFalse([t for t in txt if t.startswith("Carts")])

    def test_best_only_with_history(self):
        e = DemoEngine(skip=160)
        e.force_status("quest")
        e.start()
        h = hist(UA.sanitize(e.snapshot()))
        st, txt, _ = render(history=h)
        self.assertIn("best 00:46", txt)
        tip = tooltip.content(st, ("best",))
        self.assertIsNotNone(tip)
        self.assertIn("fastest clear", tip[2])
        _st, txt, _ = render(history=[])
        self.assertFalse([t for t in txt if t.startswith("best")])
        self.assertFalse([t for t in txt if t.startswith("Record")])

    def test_best_dropped_when_narrow(self):
        e = DemoEngine(skip=160)
        e.force_status("quest")
        e.start()
        h = hist(UA.sanitize(e.snapshot()))
        _st, txt, _ = render(history=h, width=250)
        self.assertFalse([t for t in txt if t.startswith("best")])
        self.assertIn("Damage", txt)

    def test_outcome_in_title_only_off_damage_view(self):
        _st, txt, _ = render("ended", "damage")
        self.assertFalse([t for t in txt if t in ("CLEAR", "FAIL", "ENDED", "CAPTURED", "ABANDONED")])
        _st, txt, _ = render("ended", "parts")
        self.assertTrue([t for t in txt if t in ("CLEAR", "FAIL", "ENDED", "CAPTURED", "ABANDONED")])

    def test_notice_replaces_segment(self):
        _st, txt, h = render(chips={"Copied": 101.0})
        self.assertIn("Copied", txt)
        self.assertNotIn("Quest", txt)
        _st, txt, h0 = render()
        self.assertIn("Quest", txt)
        self.assertEqual(h, h0)

    def test_notice_expires(self):
        st, txt, _ = render(chips={"Copied": 99.0})
        self.assertNotIn("Copied", txt)
        self.assertEqual(st["chips"], {})

    def test_notice_duration(self):
        self.assertEqual(U.CHIP_S, 1.5)


if __name__ == "__main__":
    unittest.main()
