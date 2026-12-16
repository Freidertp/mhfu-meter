import unittest

import cairo

from mhfu_meter import analysis as A
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as APP
from mhfu_meter.ui import paint, themes
from mhfu_meter.ui import uistate as U


def mon(status=None, events=None):
    d = {}
    if status is not None:
        d["status"] = {k: dict({"acc": 0, "thr": 0, "count": 0, "active": False}, **v) for k, v in status.items()}
    if events is not None:
        d["events"] = events
    return d


class StatusBars(unittest.TestCase):
    def test_buildup_shown_and_hidden(self):
        b = A.status_bars(mon({"ko": {"acc": 40, "thr": 80}, "s1": {"acc": 0, "thr": 60}}), 10)
        self.assertEqual([x["slot"] for x in b], ["ko"])
        self.assertEqual(
            (b[0]["name"], b[0]["acc"], b[0]["thr"], b[0]["frac"], b[0]["triggered"]), ("Stun", 40, 80, 0.5, False)
        )

    def test_immune_skipped(self):
        self.assertEqual(A.status_bars(mon({"s2": {"acc": 5, "thr": 0}}), 10), [])

    def test_triggered_by_active(self):
        b = A.status_bars(mon({"s2": {"acc": 0, "thr": 60, "active": True}}), 10)
        self.assertTrue(b[0]["triggered"])
        self.assertEqual((b[0]["frac"], b[0]["word"]), (1.0, "ASLEEP"))

    def test_tranq_buildup_clamped_and_proc_shown(self):
        m = mon({"s1": {"acc": 390, "thr": 100, "active": False}})
        b = A.status_bars(m, 6.0)
        self.assertEqual(
            (b[0]["name"], b[0]["acc"], b[0]["thr"], b[0]["frac"], b[0]["triggered"]), ("Tranq", 100, 100, 1.0, False)
        )
        m = mon({"s1": {"acc": 160, "thr": 100, "count": 1, "active": True}})
        b = A.status_bars(m, 6.0)
        self.assertEqual((b[0]["triggered"], b[0]["word"]), (True, "TRANQUILIZED"))
        st = A.statuses(
            {
                "monsters": {
                    "A": {"large": True, "status": {"s1": {"acc": 390, "thr": 100, "count": 1, "active": True}}}
                }
            },
            "quest",
            {},
        )["monster"]["s1"]
        self.assertEqual((st["name"], st["acc"], st["count"], st["active"]), ("Tranq", 100, 1, True))

    def test_sleep_and_paralysis_names(self):
        self.assertEqual((A.STATUS_NAMES["s2"], A.STATUS_NAMES["s4"]), ("Sleep", "Paralysis"))
        b = A.status_bars(mon({"s4": {"acc": 0, "thr": 150, "active": True}, "s2": {"acc": 10, "thr": 30}}), 1.0)
        self.assertEqual(
            [(x["name"], x["word"], x["triggered"]) for x in b],
            [("Sleep", "ASLEEP", False), ("Paralysis", "PARALYZED", True)],
        )

    def test_tranq_not_in_buildup_by_hunter(self):
        log = {
            "v": 1,
            "monsters": {"A": {"large": True, "name": "X", "status": {}}},
            "hits": [
                {"t": 1.0, "src": "h0", "m": "A", "dmg": 5, "raw": 5, "st": {"s1": 80}},
                {"t": 2.0, "src": "h1", "m": "A", "dmg": 5, "raw": 5, "st": {"s4": 25}},
            ],
        }
        rows = A.statuses(log, "quest", {})["rows"]
        self.assertEqual([r["id"] for r in rows], ["h1"])

    def test_triggered_by_recent_event_and_expiry(self):
        m = mon({"ko": {"acc": 0, "thr": 80}}, [[20.0, "stun", None, "h0"]])
        self.assertTrue(A.status_bars(m, 22.0)[0]["triggered"])
        self.assertEqual(A.status_bars(m, 22.0)[0]["word"], "STUNNED")
        self.assertEqual(A.status_bars(m, 24.0)[0]["triggered"], True)
        self.assertEqual(A.status_bars(m, 24.5), [])
        self.assertEqual(A.status_bars(m, 19.0), [])

    def test_ko_maps_to_stun_event(self):
        m = mon({"ko": {"acc": 3, "thr": 80}, "s1": {"acc": 3, "thr": 60}}, [[5.0, "stun", None, "h0"]])
        got = {x["slot"]: x["triggered"] for x in A.status_bars(m, 6.0)}
        self.assertEqual(got, {"ko": True, "s1": False})

    def test_order_and_other_word(self):
        st = {k: {"acc": 1, "thr": 10} for k in ("s4", "poison", "s2", "s1", "ko")}
        b = A.status_bars(mon(st, [[1.0, "s4", None, None]]), 2.0)
        self.assertEqual([x["slot"] for x in b], ["ko", "s1", "s2", "poison", "s4"])
        self.assertEqual([x["name"] for x in b], ["Stun", "Tranq", "Sleep", "Poison", "Paralysis"])
        self.assertEqual(b[-1]["word"], "PARALYZED")

    def test_empty_or_missing(self):
        for bad in (None, {}, {"status": {}}, {"status": None}, "x", {"status": {"ko": 5}}, {"status": {"ko": {}}}):
            self.assertEqual(A.status_bars(bad, 1.0), [])
        self.assertEqual(A.status_bars(mon({"ko": {"acc": 5, "thr": 80}}, "junk"), 1.0)[0]["slot"], "ko")


def _snap(status=None, events=None, poisoned=False):
    e = DemoEngine(skip=160)
    e.force_status("quest")
    e.start()
    snap = APP.sanitize(e.snapshot())
    key = snap["monsters"][0]["key"]
    snap["log"]["monsters"][key].pop("status", None)
    snap["log"]["monsters"][key].pop("events", None)
    if status is not None:
        snap["log"]["monsters"][key]["status"] = status
    if events is not None:
        snap["log"]["monsters"][key]["events"] = events
    snap["monsters"][0]["poisoned"] = poisoned
    return snap


def height(snap, theme="glassmin_a"):
    class Cfg:
        numbers, rank_numbers = "full", False

        def __init__(self, t):
            self.theme = t

    st = U.new_state(snap, Cfg(theme), {})
    st["now"] = 0
    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    return APP.render(probe, st, themes.get(theme).layout_width, 0.85, draw=False)


class Render(unittest.TestCase):
    def test_height_grows_only_with_buildup(self):
        none = height(_snap())
        one = height(_snap({"ko": {"acc": 30, "thr": 80, "count": 0, "active": False}}))
        two = height(
            _snap(
                {
                    "ko": {"acc": 30, "thr": 80, "count": 0, "active": False},
                    "s1": {"acc": 10, "thr": 60, "count": 0, "active": False},
                }
            )
        )
        three = height(_snap({k: {"acc": 10, "thr": 60, "count": 0, "active": False} for k in ("ko", "s1", "s2")}))
        self.assertEqual(height(_snap({"ko": {"acc": 0, "thr": 80, "count": 0, "active": False}})), none)
        self.assertGreater(one, none)
        self.assertEqual(one, two)
        self.assertEqual(three, two)
        four = height(_snap({k: {"acc": 10, "thr": 60, "count": 0, "active": False} for k in ("ko", "s1", "s2", "s4")}))
        self.assertGreater(four, three)

    def test_poison_chip_dropped_when_bar_shows_poisoned(self):
        texts = []
        orig = paint.Painter.text

        def spy(self, s, *a, **k):
            texts.append(s)
            return orig(self, s, *a, **k)

        paint.Painter.text = spy
        try:
            pois = {"poison": {"acc": 0, "thr": 100, "count": 1, "active": True}}
            counts = []
            for snap, expect in ((_snap(pois, poisoned=True), False), (_snap(poisoned=True), True)):
                texts.clear()
                probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))

                class Cfg:
                    numbers, rank_numbers, theme = "full", False, "glassmin_a"

                st = U.new_state(snap, Cfg(), {})
                st["now"] = 0
                APP.render(probe, st, 340, 0.85, draw=True)
                counts.append(texts.count("Poison"))
                self.assertEqual("Poisoned" in texts, not expect)
            self.assertGreater(counts[1], counts[0])
        finally:
            paint.Painter.text = orig


if __name__ == "__main__":
    unittest.main()
