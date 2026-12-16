import unittest
from unittest import mock

import cairo

from mhfu_meter import analysis as A
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as APP
from mhfu_meter.ui import paint
from mhfu_meter.ui import uistate as U


def _rec(i, dur, outcome="clear", partial=None, sp="rathalos"):
    r = {
        "id": i,
        "started": "2026-01-0%dT10:00:00" % i,
        "duration_s": dur,
        "outcome": outcome,
        "target_species": [sp],
        "players": [],
        "carts": 0,
    }
    if partial:
        r["partial"] = partial
    return r


class PartialAnalysis(unittest.TestCase):
    def test_outcome_word(self):
        self.assertEqual(
            A.outcome_word({"outcome": "clear", "captured": True, "partial": "start"}), ("partial", "PARTIAL")
        )
        self.assertEqual(A.outcome_word({"outcome": "ended", "partial": "both"}), ("partial", "PARTIAL"))
        self.assertEqual(A.outcome_word({"outcome": "clear", "partial": None}), ("clear", "CLEAR"))
        self.assertEqual(A.outcome_word({"outcome": "clear", "captured": True}), ("clear", "CAPTURED"))

    def test_best_delta_and_runs_skip_partial(self):
        h = [_rec(1, 600), _rec(2, 100, partial="end"), _rec(3, 500, partial="start")]
        self.assertEqual(A.best_delta(650, h, "rathalos")["best_s"], 600)
        self.assertEqual([r["id"] for r in A.species_runs(h, "rathalos")], [1])
        self.assertIsNone(A.best_delta(10, [_rec(2, 100, partial="end")], "rathalos"))

    def test_session_table_skips_partial(self):
        e = DemoEngine(skip=0)
        e.force_status("village")
        e.start()
        rec = e.load_quest(e.history(1)[0]["id"])
        one = A.session_table([rec])
        both = A.session_table([rec, dict(rec, partial="start")])
        self.assertEqual(one, both)
        self.assertEqual(A.session_table([dict(rec, partial="end")]), A.session_table([]))


class PartialRender(unittest.TestCase):
    def test_history_row_shows_partial(self):
        class Cfg:
            numbers = "full"
            rank_numbers = False
            theme = "glassmin_a"

        e = DemoEngine(skip=0)
        e.force_status("village")
        e.start()
        hist = [dict(h) for h in e.history(5)]
        hist[0]["partial"] = "end"
        st = U.new_state(APP.sanitize(e.snapshot()), Cfg(), {})
        st["history_all"] = hist
        st["history"] = hist
        st["view"] = "history"
        seen = []
        orig = paint.Painter.text

        def spy(self, s, *a, **k):
            seen.append(str(s))
            return orig(self, s, *a, **k)

        with mock.patch.object(paint.Painter, "text", spy):
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 320, 600)
            APP.render(cairo.Context(surf), st, 320, 0.85, draw=True)
        self.assertGreaterEqual(seen.count("PARTIAL"), 1)


if __name__ == "__main__":
    unittest.main()
