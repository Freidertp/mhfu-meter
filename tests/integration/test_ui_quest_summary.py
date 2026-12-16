import unittest
from unittest import mock

import cairo

from mhfu_meter import analysis as A
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as APP
from mhfu_meter.ui import paint
from mhfu_meter.ui import uistate as U


class Cfg:
    numbers = "full"
    rank_numbers = True
    theme = "skada"


def build(status):
    e = DemoEngine(skip=160)
    e.force_status(status)
    e.start()
    snap = APP.sanitize(e.snapshot())
    st = U.new_state(snap, Cfg(), {})
    st["history_all"] = e.history(30)
    st["history"] = st["history_all"][:8]
    st["now"] = 0
    return st


def run(st):
    texts, hp = [], []
    real_text, real_hp = paint.Painter.text, paint.Painter.hp_block

    def text(self, s, *a, **k):
        texts.append(str(s))
        return real_text(self, s, *a, **k)

    def hp_block(self, m, y, bars=None):
        hp.append((m.get("name"), list(bars or [])))
        return real_hp(self, m, y, bars)

    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    with mock.patch.object(paint.Painter, "text", text), mock.patch.object(paint.Painter, "hp_block", hp_block):
        APP.render(probe, st, 320, 0.85, draw=False)
    return texts, hp


class Ended(unittest.TestCase):
    def test_summary_has_banner_and_no_hp_block(self):
        st = build("ended")
        st["snap"]["quest"]["outcome"] = "clear"
        texts, hp = run(st)
        self.assertEqual(hp, [])
        self.assertIn("Quest clear", texts)
        self.assertIn("Total", texts)
        self.assertTrue(any(t.startswith("Biggest hit") for t in texts))

    def test_banner_words(self):
        for outcome, captured, word in (
            ("fail", False, "Quest failed"),
            ("clear", True, "Captured"),
            (None, False, "Quest ended"),
        ):
            st = build("ended")
            st["snap"]["quest"].update(outcome=outcome, captured=captured)
            self.assertIn(word, run(st)[0])

    def test_drill_in_ended_keeps_old_layout(self):
        st = build("ended")
        st["drill"] = ("attacks", st["snap"]["sources"][0]["id"])
        texts, _hp = run(st)
        self.assertNotIn("Total", texts)

    def test_session_and_saved_not_summary(self):
        st = build("ended")
        st["segment"] = "session"
        st["session"] = [st["history_all"][0]]
        self.assertNotIn("Quest clear", run(st)[0])


class Live(unittest.TestCase):
    def test_drill_keeps_hp_block_without_status_bars(self):
        st = build("quest")
        st["view"], st["drill"] = "damage", ("attacks", next(s["id"] for s in st["snap"]["sources"] if s.get("local")))
        _texts, hp = run(st)
        self.assertEqual(len(hp), 1)
        self.assertEqual(hp[0][1], [])

    def test_no_drill_shows_status_bars_arg(self):
        st = build("quest")
        _, hp = run(st)
        self.assertTrue(hp)

    def test_hunters_first_ranks(self):
        st = build("quest")
        texts, _ = run(st)
        self.assertIn("1. Hunter", texts)
        self.assertFalse([t for t in texts if t.startswith("3. ")])


class Analysis(unittest.TestCase):
    def test_hunters_first_orders_and_ranks(self):
        rows = [
            {"id": "monster", "kind": "monster", "damage": 900},
            {"id": "h1", "kind": "comrade", "damage": 50},
            {"id": "h0", "kind": "player", "damage": 100},
            {"id": "poison", "kind": "poison", "damage": 70},
        ]
        out = A.hunters_first(sorted(rows, key=lambda r: -r["damage"]))
        self.assertEqual([r["id"] for r in out], ["h0", "h1", "monster", "poison"])
        self.assertEqual([r["rank"] for r in out], [1, 2, None, None])

    def test_hunters_first_uses_labels_when_row_has_no_kind(self):
        out = A.hunters_first([{"id": "x", "damage": 5}, {"id": "h0", "damage": 1}], {"h0": {"kind": "player"}})
        self.assertEqual([r["id"] for r in out], ["h0", "x"])
        self.assertEqual([r["rank"] for r in out], [1, None])

    def test_highlights_skip_zero(self):
        rows = [
            {"id": "h0", "kind": "player", "label": "Hunter", "max_hit": 98},
            {"id": "m", "kind": "monster", "max_hit": 500},
        ]
        self.assertEqual(
            A.quest_highlights(rows, {}, 0, 2), [("Biggest hit", 98.0, "Hunter"), ("Parts broken", 2.0, None)]
        )
        self.assertEqual(A.quest_highlights([], {}, 0, 0), [])


HIST = [
    {"id": "A", "started": "t1", "duration_s": 100.0, "outcome": "clear", "target_species": [5]},
    {"id": "B", "started": "t2", "duration_s": 46.0, "outcome": "clear", "target_species": [5]},
    {"id": "NEW", "started": "t3", "duration_s": 43.0, "outcome": "clear", "target_species": [5]},
]


class BestDelta(unittest.TestCase):
    def test_just_finished_run_is_excluded_by_id(self):
        d = A.best_delta_excluding(43.0, HIST, 5, "NEW")
        self.assertEqual(d, {"best_s": 46.0, "delta_s": -3.0})
        self.assertEqual(A.best_delta(43.0, HIST, 5)["delta_s"], 0.0)

    def test_excluded_by_start_time_without_id(self):
        d = A.best_delta_excluding(43.0, HIST, 5, None, "t3")
        self.assertEqual(d, {"best_s": 46.0, "delta_s": -3.0})

    def test_slower(self):
        d = A.best_delta_excluding(58.0, HIST, 5, "NEW")
        self.assertEqual(d, {"best_s": 46.0, "delta_s": 12.0})

    def test_no_earlier_clear(self):
        self.assertIsNone(A.best_delta_excluding(43.0, HIST[2:], 5, "NEW"))
        self.assertIsNone(A.best_delta_excluding(43.0, [], 5, "NEW"))


if __name__ == "__main__":
    unittest.main()
