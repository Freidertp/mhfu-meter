import os
import unittest

from mhfu_meter import analysis as A
from mhfu_meter.mem_replay import replay
from tests.support.data import RECORDINGS
from tests.support.slow import slow


@slow
class RealRecording(unittest.TestCase):
    def test_breakdown(self):
        d = os.path.join(RECORDINGS, "20261212-103050")
        if not os.path.isdir(d):
            self.skipTest("recording not present")
        rec = replay(d).records[-1]
        rows = A.attacks(rec["log"], "quest", "h0")
        got = {r["name"]: (r["hits"], r["damage"]) for r in rows}
        self.assertEqual(
            got,
            {
                "Normal S Lv2": (22, 398),
                "Pellet S Lv1": (45, 146),
                "Poison S Lv1": (9, 82),
                "Para S Lv1": (8, 73),
                "Crag S Lv1": (4, 52),
                "Sleep S Lv1": (0, 0),
            },
        )
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Poison S Lv1"]["status"], {"poison": 225})
        self.assertEqual(by["Para S Lv1"]["status"], {"s4": 200})
        self.assertEqual(by["Sleep S Lv1"]["status"], {"s2": 175})
        self.assertEqual(by["Sleep S Lv1"]["shots"], 7)
        self.assertEqual(sum(r["damage"] for r in rows), 751)
        self.assertEqual(sum(h["dmg"] for h in rec["log"]["hits"] if h["src"] == "h0"), 751)


if __name__ == "__main__":
    unittest.main()
