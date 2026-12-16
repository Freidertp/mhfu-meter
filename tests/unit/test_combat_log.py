import glob
import itertools
import json
import os
import shutil
import tempfile
import time
import unittest

from mhfu_meter.config import Config
from mhfu_meter.model import Sample
from mhfu_meter.store import Store
from mhfu_meter.tracker import Tracker
from tests.support.builders import PTR, VT, hunters, mon, smp
from tests.support.capture_adapter import samples
from tests.support.data import CAPTURES

PEND = [100, 0, 0, 0, 0, 0, 0, 0]
ENR = 0x20


def feed(tr, seq):
    for s in seq:
        tr.feed(s)
    return tr


def mk(hp=1000, flags=0, **kw):
    m = mon(hp=hp, **kw)
    m.flags = flags
    return m


class Hits(unittest.TestCase):
    def two_hits(self):
        tr = Tracker(Config())
        feed(
            tr,
            [
                smp(1, [mon()]),
                smp(2, [mon(acc=(100, 0, 0, 0), pend=PEND, section=4)]),
                smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0), section=4)]),
                smp(3, [mon(hp=905, acc=(200, 0, 0, 0), pend=PEND, section=4)]),
                smp(3.03, [mon(hp=810, acc=(200, 0, 0, 0), section=4)]),
            ],
        )
        return tr

    def test_hits_carry_sec_hpb(self):
        log = self.two_hits().snapshot()["log"]
        self.assertEqual(log["v"], 1)
        h = log["hits"]
        self.assertEqual([x["dmg"] for x in h], [95, 95])
        self.assertEqual([x["hpb"] for x in h], [1000, 905])
        self.assertEqual([x["sec"] for x in h], [4, 4])
        self.assertEqual(h[0]["src"], "h0")
        self.assertFalse(h[0]["pre"])
        self.assertEqual(h[0]["t"], 1.0)
        self.assertEqual(log["monsters"][h[0]["m"]]["first_t"], 1.0)

    def test_pre_hits_included(self):
        tr = Tracker(Config())
        feed(tr, [smp(1, [mon(hp=900, acc=(100, 0, 0, 0), section=2)])])
        h = tr.snapshot()["log"]["hits"]
        self.assertEqual(len(h), 1)
        self.assertTrue(h[0]["pre"])
        self.assertEqual((h[0]["hpb"], h[0]["sec"]), (1000, 2))

    def test_cache_reflects_rounding_mutation(self):
        tr = Tracker(Config())
        feed(tr, [smp(1, [mon()]), smp(2, [mon(acc=(100, 0, 0, 0), pend=PEND)])])
        self.assertEqual(tr.snapshot()["log"]["hits"][0]["dmg"], 95)
        feed(tr, [smp(2.03, [mon(hp=904, acc=(100, 0, 0, 0))])])
        snap2 = tr.snapshot()
        self.assertEqual(snap2["log"]["hits"][0]["dmg"], 96)
        self.assertEqual(snap2["hits"][0]["dmg"], 96)

    def test_handed_out_dicts_never_mutated(self):
        tr = Tracker(Config())
        feed(tr, [smp(1, [mon()]), smp(2, [mon(acc=(100, 0, 0, 0), pend=PEND)])])
        before = tr.snapshot()["log"]
        d = before["hits"][0]
        self.assertEqual(d["dmg"], 95)
        feed(tr, [smp(2.03, [mon(hp=904, acc=(100, 0, 0, 0))])])
        after = tr.snapshot()["log"]
        self.assertEqual(d["dmg"], 95)
        self.assertEqual(after["hits"][0]["dmg"], 96)
        self.assertEqual(len(before["hits"]), 1)

    def test_snapshot_speed_3000_hits(self):
        tr = Tracker(Config())
        hp = 10**6
        mm = lambda **k: mon(hp=hp, max_hp=10**6, **k)
        tr.feed(smp(1, [mm()]))
        acc, t = 0, 2.0
        for _i in range(3000):
            acc = (acc + 100) & 0xFFFF
            tr.feed(smp(t, [mm(acc=(acc, 0, 0, 0), pend=PEND)]))
            hp -= 95
            tr.feed(smp(t + 0.03, [mm(acc=(acc, 0, 0, 0))]))
            t += 0.5
        n = 50
        t0 = time.perf_counter()
        for _ in range(n):
            snap = tr.snapshot()
        dt = (time.perf_counter() - t0) / n
        self.assertEqual(len(snap["log"]["hits"]), 3000)
        self.assertLess(dt, 0.02)


class Monsters(unittest.TestCase):
    def test_rage_intervals(self):
        tr = Tracker(Config())
        feed(tr, [smp(1, [mk()]), smp(2, [mk(flags=ENR)]), smp(3, [mk(flags=ENR)])])
        m = tr.snapshot()["log"]["monsters"][f"{PTR:08x}#1"]
        self.assertEqual(m["rage"], [[1.0, None]])
        feed(tr, [smp(5, [mk()])])
        m2 = tr.snapshot()["log"]["monsters"][f"{PTR:08x}#1"]
        self.assertEqual(m2["rage"], [[1.0, 4.0]])
        self.assertEqual(m["rage"], [[1.0, None]])
        feed(tr, [smp(6, [mk(flags=ENR)])])
        self.assertEqual(tr.snapshot()["log"]["monsters"][f"{PTR:08x}#1"]["rage"], [[1.0, 4.0], [5.0, None]])

    def test_hp_curve_spacing_and_death(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mk()]))
        for i in range(1, 400):
            tr.feed(smp(1 + i * 0.1, [mk(hp=1000 - i)]))
        tr.feed(smp(50, [mk(hp=0)]))
        m = tr.snapshot()["log"]["monsters"][f"{PTR:08x}#1"]
        pts = m["hp"]
        self.assertEqual(pts[0], [0.0, 1000])
        gaps = [b[0] - a[0] for a, b in itertools.pairwise(pts)]
        self.assertTrue(all(g >= 0.49 for g in gaps))
        self.assertLess(len(pts), 100)
        self.assertEqual(pts[-1], [49.0, 0])
        self.assertEqual(m["death_t"], 49.0)
        self.assertEqual(pts[-1][1], 0)

    def test_hp_curve_decimated(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon(hp=30000, max_hp=30000)]))
        for i in range(1, 6000):
            tr.feed(smp(1 + i, [mon(hp=30000 - i, max_hp=30000)]))
        pts = tr.snapshot()["log"]["monsters"][f"{PTR:08x}#1"]["hp"]
        self.assertLessEqual(len(pts), 1502)
        self.assertEqual(pts[0][1], 30000)
        self.assertEqual(pts[-1][1], 30000 - 5999)


class Taken(unittest.TestCase):
    def hs(self, hp0=100, hp1=100, sec=(4, 0), state=0):
        out = hunters(2, sections=list(sec))
        out[0].hp, out[1].hp = hp0, hp1
        out[0].state = state
        return out

    def run_seq(self, hps, mons=None, sec=(4, 0)):
        tr = Tracker(Config())
        t = 1.0
        for hp in hps:
            tr.feed(smp(t, mons if mons is not None else [mon(section=4)], hs=self.hs(hp0=hp, sec=sec)))
            t += 0.1
        return tr

    def test_hit_with_single_section_monster(self):
        tr = self.run_seq([100, 100, 65])
        tk = tr.snapshot()["log"]["taken"]
        self.assertEqual(len(tk), 1)
        e = tk[0]
        self.assertEqual((e["kind"], e["d"], e["hp"], e["h"], e["sec"]), ("hit", -35, 65, 0, 4))
        self.assertEqual((e["m"], e["src"]), (f"{PTR:08x}#1", "infer"))

    def test_ambiguous_section_gives_none(self):
        ms = [mon(section=4), mon(section=4, ptr=PTR + 0x10000)]
        tk = self.run_seq([100, 100, 65], ms).snapshot()["log"]["taken"]
        self.assertIsNone(tk[0]["m"])

    def test_unknown_section_gives_none(self):
        tk = self.run_seq([100, 80], sec=(0, 0)).snapshot()["log"]["taken"]
        self.assertIsNone(tk[0]["m"])

    def test_hit_by_node(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon(section=4), mon(section=4, ptr=PTR + 0x10000)], hs=self.hs()))
        h = self.hs(hp0=70)
        h[0].hit_by = PTR + 0x10000
        tr.feed(smp(1.1, [mon(section=4), mon(section=4, ptr=PTR + 0x10000)], hs=h))
        e = tr.snapshot()["log"]["taken"][0]
        self.assertEqual((e["m"], e["src"]), (f"{PTR + 0x10000:08x}#1", "node"))

    def test_heal_merge(self):
        tr = self.run_seq([50, 50, 55, 60, 65])
        tk = tr.snapshot()["log"]["taken"]
        self.assertEqual([e["kind"] for e in tk], ["heal"])
        self.assertEqual((tk[0]["d"], tk[0]["hp"]), (15, 65))
        first = tr.snapshot()["log"]["taken"][0]
        tr.feed(smp(1.5, [mon(section=4)], hs=self.hs(hp0=70)))
        self.assertEqual(first["d"], 15)
        self.assertEqual(tr.snapshot()["log"]["taken"][0]["d"], 20)
        tr.feed(smp(5.0, [mon(section=4)], hs=self.hs(hp0=80)))
        self.assertEqual(len(tr.snapshot()["log"]["taken"]), 2)

    def test_faint_log_and_respawn_not_heal(self):
        tr = Tracker(Config())
        hps = [100, 100, 80, 60, 40, 20, 0, 0, 100, 100]
        for i, hp in enumerate(hps):
            tr.feed(smp(1 + i * 0.5, [mon(section=4)], hs=self.hs(hp0=hp, state=3 if hp == 0 else 0)))
        log = tr.snapshot()["log"]
        self.assertEqual([e["kind"] for e in log["taken"]], ["hit"] * 5)
        self.assertEqual(len(log["faints"]), 1)
        f = log["faints"][0]
        self.assertEqual((f["index"], f["t"]), (0, 3.0))
        self.assertEqual(f["m"], f"{PTR:08x}#1")
        self.assertLessEqual(len(f["log"]), 8)
        self.assertEqual(f["log"][-1]["hp"], 0)
        self.assertEqual(f["log"][-1]["d"], -20)
        self.assertEqual(tr.q.faints[0]["index"], 0)

    def test_faint_log_capped_at_8(self):
        hps = [100, *list(range(99, 80, -1)), 0]
        tr = self.run_seq(hps)
        f = tr.snapshot()["log"]["faints"][0]
        self.assertEqual(len(f["log"]), 8)
        self.assertEqual(f["log"][-1]["hp"], 0)

    def test_hp_max_observed(self):
        tr = self.run_seq([80, 100, 60])
        self.assertEqual(tr.snapshot()["log"]["hunters"]["0"]["hp_max"], 100)


class Drawn(unittest.TestCase):
    def hs(self, drawn):
        out = hunters(2)
        for h in out:
            h.drawn = drawn
        return out

    def test_only_in_combat_window(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon()], hs=self.hs(1)))
        tr.feed(smp(2, [mon()], hs=self.hs(1)))
        tr.feed(smp(3, [mon(acc=(100, 0, 0, 0), pend=PEND)], hs=self.hs(1)))
        tr.feed(smp(3.03, [mon(hp=905, acc=(100, 0, 0, 0))], hs=self.hs(1)))
        tr.feed(smp(4.03, [mon(hp=905, acc=(100, 0, 0, 0))], hs=self.hs(1)))
        tr.feed(smp(5.03, [mon(hp=905, acc=(100, 0, 0, 0))], hs=self.hs(0)))
        tr.feed(smp(5.53, [mon(hp=905, acc=(100, 0, 0, 0))], hs=self.hs(1)))
        d = tr.snapshot()["log"]["hunters"]["0"]["drawn_s"]
        self.assertAlmostEqual(d, 1.5, delta=0.11)

    def test_none_when_never_read(self):
        tr = Tracker(Config())
        feed(
            tr,
            [
                smp(1, [mon()]),
                smp(2, [mon(acc=(100, 0, 0, 0), pend=PEND)]),
                smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0))]),
                smp(3, [mon(hp=905, acc=(100, 0, 0, 0))]),
            ],
        )
        self.assertIsNone(tr.snapshot()["log"]["hunters"]["0"]["drawn_s"])


class Records(unittest.TestCase):
    def test_record_log_json_and_store(self):
        tr = Tracker(Config())
        feed(
            tr,
            [
                smp(1, [mon()]),
                smp(2, [mon(acc=(100, 0, 0, 0), pend=PEND)]),
                smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0))]),
                smp(10, [mon(hp=905)], overlay=""),
            ],
        )
        rec = tr.pop_finished()[0]
        self.assertEqual(rec["log"]["hits"][0]["dmg"], 95)
        d = tempfile.mkdtemp()
        try:
            st = Store(d)
            rid = st.save(rec)
            back = st.load(rid)
        finally:
            shutil.rmtree(d)
        self.assertEqual(json.loads(json.dumps(rec))["log"], back["log"])
        json.dumps(tr.snapshot()["log"])

    def test_old_captures_replay(self):
        files = sorted(glob.glob(os.path.join(CAPTURES, "*.jsonl")))
        if not files:
            self.skipTest("local capture data not present")
        for p in files:
            tr = Tracker(Config())
            try:
                for s in samples(p):
                    tr.feed(s)
            except KeyError:
                continue
            log = tr.snapshot()["log"]
            if log is None:
                continue
            json.dumps(log)
            self.assertEqual(len(log["hits"]), len(tr.q.hits) if tr.q else len(tr.last.hits))

    def test_sample_from_old_dict(self):
        d = {"t": 1.0, "hunters": [{"index": 0, "ptr": 1, "vtable": VT, "hp": 5, "state": 0}], "monsters": []}
        s = Sample.from_dict(d)
        self.assertIsNone(s.hunters[0].drawn)
        self.assertIsNone(s.hunters[0].max_hp)
        self.assertIsNone(s.hunters[0].hit_by)


if __name__ == "__main__":
    unittest.main()
