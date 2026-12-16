import unittest

from mhfu_meter import addrs
from mhfu_meter import analysis as A
from mhfu_meter.areas import area_label, area_map
from mhfu_meter.engine import decode_ascii_name


class Areas(unittest.TestCase):
    def test_table(self):
        got = {i: area_label(i) for i in range(92, 101)}
        self.assertEqual(
            got,
            {
                92: "Area 4",
                93: "Area 5",
                94: "Area 3",
                95: "Area 2",
                96: "Area 7",
                97: "Area 8",
                98: "Camp",
                99: "Area 1",
                100: "Area 6",
            },
        )
        self.assertEqual(area_label(26), "Area 6")

    def test_unknown(self):
        for v in (0, 7, 127, 999, None, "x"):
            self.assertIsNone(area_label(v))

    def test_full_table(self):
        self.assertEqual(area_label(120), "Area 10")
        self.assertEqual(area_label(153), "Area 2")
        self.assertEqual(area_label(26), "Area 6")
        self.assertEqual(area_map(26), "Jungle (Night)")
        self.assertEqual(area_map(118), "Jungle (Day)")
        self.assertEqual(area_label(184), "Camp")
        self.assertEqual(area_label(57), "Camp")
        self.assertEqual(area_label(197), "Area 7")
        self.assertEqual(area_label(124), "Area 10")
        self.assertEqual(area_label(80), "Area 1")


class ComradeName(unittest.TestCase):
    def test_decode(self):
        self.assertEqual(decode_ascii_name(b"Palico\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0"), "Palico")
        self.assertIsNone(decode_ascii_name(b"\0" * 20))
        self.assertIsNone(decode_ascii_name(b"\xff\xfeab\0"))
        self.assertIsNone(decode_ascii_name(None))

    def test_labels(self):
        log = {"hunters": {"1": {"felyne": True, "name": "Palico"}, "2": {"felyne": True, "name": None}}}
        lab = A.labels_of({"log": log})
        self.assertEqual((lab["h1"]["label"], lab["h2"]["label"]), ("Palico", "Felyne"))
        self.assertEqual(addrs.COMRADE_NAME, 0x09A03FB0)


class Captured(unittest.TestCase):
    def test_word(self):
        self.assertEqual(A.outcome_word({"outcome": "clear", "captured": True}), ("clear", "CAPTURED"))
        self.assertEqual(A.outcome_word({"outcome": "clear"}), ("clear", "CLEAR"))
        self.assertEqual(A.outcome_word({"outcome": "fail", "captured": True}), ("fail", "FAIL"))

    def test_summary_head(self):
        txt = A.summary_text(
            {
                "outcome": "clear",
                "captured": True,
                "duration_s": 61,
                "targets": ["Bulldrome"],
                "sources": [],
                "log": {"v": 1},
            },
            "quest",
            "damage",
        )
        self.assertIn("(captured)", txt.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
