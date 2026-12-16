import shutil
import tempfile
import unittest

import cairo

from mhfu_meter import weapons
from mhfu_meter.config import Config
from mhfu_meter.demo import DemoEngine
from mhfu_meter.model import HunterS, Sample
from mhfu_meter.store import Store
from mhfu_meter.tracker import Tracker
from mhfu_meter.ui import app as A
from mhfu_meter.ui import icons
from tests.support.builders import hunters, mon, smp, src


def hs_with(weapons_by_idx):
    hs = hunters(2)
    for h in hs:
        h.weapon = weapons_by_idx.get(h.index)
    return hs


class WeaponKeys(unittest.TestCase):
    def test_basics(self):
        self.assertEqual(len(weapons.WEAPON_KEYS), 11)
        self.assertEqual(set(weapons.WEAPON_KEYS), set(weapons.WEAPON_NAMES))
        self.assertEqual(weapons.WEAPON_KEYS[0], "gs")
        self.assertTrue(weapons.valid("hbg"))
        self.assertFalse(weapons.valid("bogus"))
        self.assertFalse(weapons.valid(None))
        self.assertIsNone(weapons.decode(12345))
        self.assertIsNone(weapons.decode(None))

    def test_hunters_default_none(self):
        self.assertIsNone(HunterS(0, 0, 0, 1, 0).weapon)
        d = Sample(t=1, hunters=hunters(1)).to_dict()
        d["hunters"][0].pop("weapon")
        self.assertIsNone(Sample.from_dict(d).hunters[0].weapon)


class TrackerWeapons(unittest.TestCase):
    def seq(self):
        w = {0: "hammer", 1: "lbg"}
        return [
            smp(1, [mon()], hs=hs_with(w)),
            smp(2, [mon(acc=(100, 0, 0, 0), pend=[0, 100, 0, 0, 0, 0, 0, 0])], hs=hs_with(w)),
            smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0))], hs=hs_with(w)),
            smp(3, [mon(hp=905, acc=(100, 0, 0, 0))], hs=hs_with({0: None, 1: "lbg"})),
            smp(4, [mon(hp=905, acc=(100, 0, 0, 0))], hs=hs_with({0: None, 1: "lbg"}), overlay=""),
        ]

    def test_snapshot_and_record(self):
        tr = Tracker(Config())
        for s in self.seq()[:4]:
            tr.feed(s)
        snap = tr.snapshot()
        self.assertEqual(src(snap, "h0")["weapon"], "hammer")
        self.assertEqual(snap["hits"][0]["weapon"], "hammer")
        tr.feed(self.seq()[4])
        rec = tr.pop_finished()[0]
        self.assertEqual(rec["players"][0]["weapon"], "hammer")
        self.assertEqual(rec["hits"][0]["weapon"], "hammer")
        d = tempfile.mkdtemp()
        try:
            st = Store(d)
            st.save(rec)
            self.assertEqual(st.list()[0]["players"][0]["weapon"], "hammer")
        finally:
            shutil.rmtree(d)

    def test_non_hunters_and_unknown_are_none(self):
        tr = Tracker(Config())
        for s in [smp(1, [mon()]), smp(2, [mon(hp=900)])]:
            tr.feed(s)
        snap = tr.snapshot()
        self.assertTrue(snap["hits"])
        self.assertTrue(all(h["weapon"] is None for h in snap["hits"]))
        self.assertTrue(all(s["weapon"] is None for s in snap["sources"]))


def pngless_render(state, **kw):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 400, 600)
    cr = cairo.Context(surf)
    h = A.render(cr, state, 340, 0.8, draw=False)
    h2 = A.render(cr, state, 340, 0.8, draw=True)
    assert abs(h - h2) < 1e-6
    return h


class RenderTests(unittest.TestCase):
    def state(self, status, view, compact=False, weapon="keep"):
        e = DemoEngine(skip=120)
        e.force_status(status)
        e.start()
        snap = A.sanitize(e.snapshot())
        hist = e.history(8)
        e.stop()
        if weapon != "keep":
            for s in snap["sources"]:
                s["weapon"] = weapon
            for h in snap["hits"]:
                h["weapon"] = weapon
            for h in hist:
                for p in h["players"]:
                    if weapon is None:
                        p.pop("weapon", None)
                    else:
                        p["weapon"] = weapon
        return {"snap": snap, "view": view, "compact": compact, "history": hist, "local_label": "You", "hdr_bottom": 28}

    def test_all_views_all_weapon_cases(self):
        for weapon in ("keep", None, "bogus"):
            for status, view, compact in [
                ("quest", "damage", False),
                ("quest", "hits", False),
                ("ended", "damage", False),
                ("village", "history", False),
                ("village", "damage", False),
                ("quest", "damage", True),
            ]:
                with self.subTest(weapon=weapon, view=view, status=status, compact=compact):
                    self.assertGreater(pngless_render(self.state(status, view, compact, weapon)), 20)

    def test_few_rows_fit_content(self):
        st = self.state("quest", "hits")
        full = pngless_render(st)
        st["snap"]["hits"] = st["snap"]["hits"][:2]
        few = pngless_render(st)
        self.assertLess(few, full - 50)
        st = self.state("village", "history")
        full = pngless_render(st)
        st["history"] = st["history"][:1]
        self.assertLess(pngless_render(st), full - 100)

    def test_draw_weapon_never_raises(self):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 64)
        for key in [*list(weapons.WEAPON_KEYS), None, "bogus", 5]:
            cr = cairo.Context(surf)
            icons.draw_weapon(cr, key, 2, 2, 32, (0.3, 0.6, 1.0))
            icons.draw_weapon(cr, key, 2, 2, 14, (0.3, 0.6, 1.0), 0.5)
        s2 = cairo.ImageSurface(cairo.FORMAT_ARGB32, 16, 16)
        icons.draw_weapon(cairo.Context(s2), "gs", 0, 0, 16, (1, 1, 1))
        self.assertTrue(any(s2.get_data()))


if __name__ == "__main__":
    unittest.main()
