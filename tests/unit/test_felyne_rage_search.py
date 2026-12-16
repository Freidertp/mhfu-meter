import unittest

from mhfu_meter import analysis as A
from mhfu_meter.config import Config
from mhfu_meter.model import HunterS
from mhfu_meter.tracker import Tracker
from tests.support.builders import VT, hunters, mon, smp, src


def party():
    return [*hunters(1), HunterS(index=1, ptr=151754112, vtable=VT + 256, hp=100, state=0, section=0)]


def run(felyne_hit=True):
    tr = Tracker(Config())
    tr.feed(smp(1, [mon()], hs=party()))
    pend = [0, 100, 0, 0, 0, 0, 0, 0]
    acc = (0, 100, 0, 0) if felyne_hit else (100, 0, 0, 0)
    tr.feed(smp(2, [mon(acc=acc, pend=pend)], hs=party()))
    tr.feed(smp(2.03, [mon(hp=900, acc=acc)], hs=party()))
    return tr


class Felyne(unittest.TestCase):
    def test_label_everywhere(self):
        tr = run()
        s = tr.snapshot()
        self.assertEqual((src(s, "h1")["label"], src(s, "h1")["kind"]), ("Felyne", "comrade"))
        self.assertEqual(s["hits"][0]["label"], "Felyne")
        self.assertEqual(A.labels_of(s)["h1"]["label"], "Felyne")
        self.assertEqual(
            A.labels_of(tr.snapshot()["log"] and {"sources": [], "log": s["log"]})["h1"]["label"], "Felyne"
        )

    def test_old_record_label_is_mapped(self):
        lab = A.labels_of({"sources": [{"id": "h1", "kind": "comrade", "label": "Comrade"}]})
        self.assertEqual(lab["h1"]["label"], "Felyne")

    def test_target_line(self):
        s = run().snapshot()
        self.assertIn(s["monsters"][0]["target_label"], (None, "Felyne"))
        tr = Tracker(Config())
        m = mon()
        m.target = 1
        tr.feed(smp(1, [m], hs=party()))
        self.assertEqual(tr.snapshot()["monsters"][0]["target_label"], "Felyne")


class Rage(unittest.TestCase):
    def test_rage_countdown_seconds(self):
        tr = Tracker(Config())
        m = mon()
        m.flags, m.rage = 0x20, 1794
        tr.feed(smp(1, [m], hs=party()))
        self.assertEqual(tr.snapshot()["monsters"][0]["rage_s"], 60)
        m2 = mon()
        m2.flags, m2.rage = 0x20, 1269
        tr.feed(smp(2, [m2], hs=party()))
        self.assertEqual(tr.snapshot()["monsters"][0]["rage_s"], 43)
        self.assertEqual(
            len(
                tr.snapshot()["log"]["monsters"][
                    m.key if hasattr(m, "key") else next(iter(tr.snapshot()["log"]["monsters"]))
                ]["rage"]
            ),
            1,
        )

    def test_not_enraged_has_no_countdown(self):
        tr = Tracker(Config())
        m = mon()
        m.rage = 500
        tr.feed(smp(1, [m], hs=party()))
        self.assertIsNone(tr.snapshot()["monsters"][0]["rage_s"])


class SearchVsFight(unittest.TestCase):
    def test_record_and_summary(self):
        tr = run()
        rec = tr.snapshot()["log"]
        qt = A.quest_times(rec)
        self.assertIsNotNone(qt)
        self.assertEqual(qt["search_s"], 1.0)
        self.assertEqual(A.quest_times({"hits": []}), None)
        obj = {"log": rec, "duration_s": 100, "outcome": "clear"}
        self.assertIn("Search 0:01, fight 0:00", A.summary_text(obj))
        old = {"duration_s": 100, "search_s": 382, "combat_s": 201, "targets": ["A"]}
        self.assertIn("Search 6:22, fight 3:21", A.summary_text(old))


if __name__ == "__main__":
    unittest.main()
