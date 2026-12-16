import unittest

from mhfu_meter import analysis as A
from mhfu_meter import attacks as K
from tests.test_analysis import hit, mk


def lg(hits, weapon="hammer"):
    return mk(hits, hunters={"0": {"weapon": weapon, "name": None, "local": True, "drawn_s": None}})


class Names(unittest.TestCase):
    def test_unknown_blademaster(self):
        self.assertEqual(K.attack_name("hammer", 37), "Unknown attack (power 37)")
        self.assertEqual(K.attack_name(None, 37), "Unknown attack (power 37)")
        self.assertFalse(K.is_known("hammer", 37))

    def test_gunner_fallback(self):
        for w in K.GUNNERS:
            self.assertEqual(K.attack_name(w, 12), "Shot (power 12)")

    def test_motion_zero(self):
        self.assertEqual(K.attack_name("hammer", 0), "Item / other (no power)")
        self.assertEqual(K.attack_name("lbg", 0), "Item / other (no power)")
        self.assertTrue(K.is_known("hammer", 0))

    def test_known_and_dtype_precedence(self):
        self.assertEqual(K.attack_name("hammer", 52), "Overhead Smash")
        self.assertTrue(K.is_known("hammer", 52, 1))
        K.TABLE["hammer"][(52, 9)] = "Special"
        try:
            self.assertEqual(K.attack_name("hammer", 52, 9), "Special")
            self.assertEqual(K.attack_name("hammer", 52, 1), "Overhead Smash")
        finally:
            del K.TABLE["hammer"][(52, 9)]

    def test_damage_kind(self):
        self.assertEqual(K.damage_kind("hammer"), "Impact")
        self.assertEqual(K.damage_kind("hh"), "Impact")
        self.assertEqual(K.damage_kind("bow"), "Shot")
        self.assertEqual(K.damage_kind("gs"), "Cut")
        self.assertIsNone(K.damage_kind(None))


class Names2(unittest.TestCase):
    def test_table_samples(self):
        self.assertEqual(K.attack_name("hammer", 52), "Overhead Smash")
        self.assertEqual(K.attack_name("hammer", 100), "Upswing (combo finisher)")
        self.assertIn(" / ", K.attack_name("hammer", 20))
        self.assertEqual(K.attack_name("hammer", 76), "Superpound")
        self.assertEqual(K.attack_name("gs", 110), "Charged Slash Lv3")
        self.assertEqual(K.attack_name("gs", 37), "Unknown attack (power 37)")
        self.assertEqual(K.attack_name("hbg", 43), "Shot (power 43)")
        self.assertEqual(K.attack_name("hbg", 0), K.NO_POWER)

    def test_names_fit(self):
        for weapon, table in K.TABLE.items():
            for key in table:
                m = key[0] if isinstance(key, tuple) else key
                self.assertLessEqual(len(K.attack_name(weapon, m)), 40, (weapon, m))


class Rows(unittest.TestCase):
    def test_rows_carry_name_and_group(self):
        K.TABLE["hammer"][53] = "Overhead Smash"
        try:
            rows = A.attacks(
                lg(
                    [
                        hit(1, mot=52, dt=1),
                        hit(2, mot=53, dt=2),
                        hit(3, mot=53, dt=3),
                        hit(4, mot=37, dt=1),
                        hit(5, mot=38, dt=1),
                    ]
                ),
                "quest",
                "h0",
            )
        finally:
            del K.TABLE["hammer"][53]
        by = {r["name"]: r for r in rows}
        self.assertEqual(len(rows), 3)
        smash = by["Overhead Smash"]
        self.assertTrue(smash["known"])
        self.assertEqual(smash["hits"], 3)
        self.assertEqual(smash["mots"], [52, 53])
        self.assertEqual(smash["mot"], 53)
        self.assertEqual(smash["weapon"], "hammer")
        self.assertFalse(by["Unknown attack (power 37)"]["known"])
        self.assertEqual(len({r["key"] for r in rows}), 3)

    def test_gunner_rows(self):
        rows = A.attacks(lg([hit(1, mot=12, dt=1)], "lbg"), "quest", "h0")
        self.assertEqual(rows[0]["name"], "Shot (power 12)")

    def test_pre_and_sync_names(self):
        rows = A.attacks(lg([hit(1, pre=True), hit(2, syn=True, mot=0)]), "quest", "h0")
        self.assertEqual({r["key"] for r in rows}, {"pre", "sync"})
        self.assertEqual({r["name"] for r in rows}, {"Before meter started", "Estimated (partner's console)"})


class NoJargon(unittest.TestCase):
    def test_views_source(self):
        import re

        src = open(__file__.replace("tests/test_attacks.py", "mhfu_meter/ui/views.py")).read()
        self.assertNotIn('"MV ', src)
        self.assertIsNone(re.search(r'"t%d"', src))

    def test_no_middle_dot(self):
        import os

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in ("ui/views.py", "ui/uistate.py", "analysis.py", "textui.py", "__main__.py", "demo.py"):
            with open(os.path.join(root, "mhfu_meter", rel), encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn("\u00b7", src, rel)
            self.assertNotIn("&middot;", src, rel)

    def test_demo_summary_has_no_dot(self):
        from mhfu_meter.demo import DemoEngine

        e = DemoEngine(skip=160)
        e.force_status("quest")
        e.start()
        snap = A.sanitize(e.snapshot()) if hasattr(A, "sanitize") else e.snapshot()
        for mode in ("damage", "taken", "ko", "parts", "attacks:h0"):
            self.assertNotIn("\u00b7", A.summary_text(snap, "quest", mode), mode)
        rec = e.load_quest(e.history()[0]["id"])
        self.assertNotIn("\u00b7", A.summary_text(rec, "quest", "damage"))


if __name__ == "__main__":
    unittest.main()
