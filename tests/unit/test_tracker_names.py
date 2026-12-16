import shutil
import tempfile
import unittest

from mhfu_meter.config import Config
from mhfu_meter.store import Store
from mhfu_meter.tracker import Tracker
from tests.support.builders import hunters, mon, smp, src


def hs_named(n0, n1):
    hs = hunters()
    hs[0].name, hs[1].name = n0, n1
    return hs


def run(seq, cfg=None):
    tr = Tracker(cfg or Config())
    for s in seq:
        tr.feed(s)
    return tr


def seq(n0, n1, later=None):
    later = later or (n0, n1)
    return [
        smp(1, [mon()], hs=hs_named(n0, n1)),
        smp(2, [mon(acc=(100, 100, 0, 0), pend=[100, 100, 0, 0, 0, 0, 0, 0])], hs=hs_named(n0, n1)),
        smp(2.03, [mon(hp=810, acc=(100, 100, 0, 0))], hs=hs_named(*later)),
    ]


class TrackerNames(unittest.TestCase):
    def test_in_game_name_is_label(self):
        s = run(seq("Hunter", "Partner")).snapshot()
        a, b = src(s, "h0"), src(s, "h1")
        self.assertEqual((a["label"], a["name"], a["local"]), ("Hunter", "Hunter", True))
        self.assertEqual((b["label"], b["name"], b["local"]), ("Partner", "Partner", False))
        self.assertEqual({h["label"] for h in s["hits"]}, {"Hunter", "Partner"})

    def test_config_override_then_default(self):
        cfg = Config(names={"you": "Me", "p2": "Bob", "p3": "P3", "p4": "P4"})
        s = run(seq(None, None), cfg).snapshot()
        self.assertEqual((src(s, "h0")["label"], src(s, "h1")["label"]), ("Me", "Bob"))
        self.assertIsNone(src(s, "h0")["name"])
        s = run(seq(None, None)).snapshot()
        self.assertEqual((src(s, "h0")["label"], src(s, "h1")["label"]), ("You", "P2"))
        s = run(seq("Hunter", None), cfg).snapshot()
        self.assertEqual((src(s, "h0")["label"], src(s, "h1")["label"]), ("Hunter", "Bob"))

    def test_name_persists(self):
        s = run(seq("Hunter", "Partner", later=(None, None))).snapshot()
        self.assertEqual(src(s, "h0")["label"], "Hunter")
        self.assertEqual(src(s, "h1")["label"], "Partner")

    def test_record_and_store(self):
        tr = run([*seq("Hunter", "Partner"), smp(4, [mon(hp=810, acc=(100, 100, 0, 0))], overlay="")])
        rec = tr.pop_finished()[0]
        pl = {p["label"]: p for p in rec["players"]}
        self.assertEqual((pl["Hunter"]["name"], pl["Hunter"]["local"]), ("Hunter", True))
        self.assertEqual((pl["Partner"]["name"], pl["Partner"]["local"]), ("Partner", False))
        d = tempfile.mkdtemp()
        try:
            st = Store(d)
            st.save(rec)
            got = {p["label"]: p for p in st.list()[0]["players"]}
            self.assertEqual((got["Hunter"]["name"], got["Hunter"]["local"]), ("Hunter", True))
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
