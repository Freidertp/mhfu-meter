import json
import struct
import unittest

from mhfu_meter import addrs
from mhfu_meter import analysis as A
from mhfu_meter.config import Config
from mhfu_meter.engine import Poller
from mhfu_meter.model import MonsterS, Sample
from mhfu_meter.tracker import Tracker, capture_info
from tests.test_core import PTR, hunters, smp
from tests.test_poller_ids import H0, H1, MGR, FakeMem

M = 0x090C7AE0
M2 = 0x090D0000
NODE = 0x090E0000
VT = addrs.HUNTER_VTABLE


class Mem(FakeMem):
    def alive(self):
        return True

    def check_game(self):
        return "ok"

    def close(self):
        pass


def image(species=1):
    m = Mem()
    m.put(addrs.OVERLAY_ADDR, b"MWo3")
    m.put(addrs.OVERLAY_ADDR + addrs.OVERLAY_NAME_OFF, b"game_task.ovl\0")
    m.put(addrs.HUNTER_MGR_PTR, struct.pack("<I", MGR))
    m.put(MGR + addrs.HUNTER_LIST_OFF, struct.pack("<6I", H0, H1, 0, 0, 0, 0))
    for i, p in enumerate((H0, H1)):
        m.put(p, struct.pack("<I", VT))
        m.put(p + addrs.O_HIDX, struct.pack("<HBB", i, 1, 0))
        m.put(p + addrs.O_HP, struct.pack("<h", 80))
        m.put(p + addrs.O_HUNTER_REDHP, struct.pack("<hh", 90, 100))
    m.put(addrs.MONSTER_TABLE, struct.pack("<I", M))
    m.put(M, struct.pack("<I", VT))
    m.put(M + addrs.O_SPECIES, bytes([species, 1]))
    m.put(M + addrs.O_MAXHP, struct.pack("<h", 1000))
    m.put(M + addrs.O_HP, struct.pack("<h", 900))
    return m


def s16(m, a, v):
    m.put(a, struct.pack("<h", v))


class PollerParse(unittest.TestCase):
    def poll(self, m):
        p = Poller(mem=m)
        s = p.poll()
        return p, s

    def test_status_parts_broken(self):
        m = image(species=1)
        for slot, v in zip(("s2", "s1", "poison", "s4", "ko"), (1, 2, 3, 4, 5)):
            s16(m, M + {"s2": 0x38C, "s1": 0x38E, "poison": 0x390, "s4": 0x392, "ko": 0x394}[slot], v)
        for k, (ao, to, _b) in addrs.ST_PAIRS.items():
            s16(m, M + ao, 10 + ao % 7)
            if k != "ko":
                s16(m, M + to, 200 + to % 5)
        s16(m, M + addrs.O_KO_THR, 90)
        m.put(M + addrs.O_PART_MODE, bytes([8]))
        m.put(M + addrs.O_BROKEN, bytes([0b101]))
        m.put(M + addrs.O_STATUS, bytes([0x14]))
        for i in range(3):
            b = addrs.O_PART_BASE + 8 * i
            m.put(M + b, bytes([1]))
            s16(m, M + b + 4, 50 + i)
            m.put(M + b + 6, bytes([i]))
        _, s = self.poll(m)
        mo = s.monsters[0]
        self.assertEqual(mo.st_pend, [1, 2, 3, 4, 5])
        self.assertEqual(mo.status["ko"][1], 90)
        self.assertEqual(mo.status["poison"], [10 + 0x388 % 7, 200 + 0x450 % 5])
        self.assertEqual(mo.part_mode, 8)
        self.assertEqual(mo.parts[1], [1, 51, 1])
        self.assertEqual(mo.parts[5], [0, 0, 0])
        self.assertEqual(mo.broken, 5)
        self.assertEqual(mo.status_flags, 0x14)
        json.dumps(s.to_dict())
        self.assertEqual(Sample.from_dict(json.loads(json.dumps(s.to_dict()))).monsters[0].parts[1], [1, 51, 1])

    def test_hunter_max_hp_sanity(self):
        m = image()
        _, s = self.poll(m)
        self.assertEqual([h.max_hp for h in s.hunters], [100, 100])
        s16(m, H0 + addrs.O_HUNTER_MAXHP, 20)
        s16(m, H1 + addrs.O_HUNTER_MAXHP, 70)
        _, s = self.poll(m)
        self.assertEqual([h.max_hp for h in s.hunters], [None, None])
        s16(m, H0 + addrs.O_HUNTER_MAXHP, 900)
        _, s = self.poll(m)
        self.assertIsNone(s.hunters[0].max_hp)

    def latch(self, owner_cls, node=NODE, owner=M):
        m = image()
        p = Poller(mem=m)
        p.poll()
        m.put(NODE + addrs.N_OWNER, struct.pack("<I", owner))
        m.put(owner + addrs.O_CLASS, bytes([owner_cls]))
        m.put(H0 + addrs.O_NODE, struct.pack("<I", node))
        p.poll()
        m.put(H0 + addrs.O_NODE, struct.pack("<I", 0))
        p.poll()
        return p, m

    def test_hit_by_latch_delivered_at_slow_read_then_cleared(self):
        p, m = self.latch(1)
        self.assertEqual(p.hlatch, {H0: M})
        self.assertIsNone(p.hunters[0].hit_by)
        p._slow()
        self.assertEqual([h.hit_by for h in p.hunters], [M, None])
        p._slow()
        self.assertIsNone(p.hunters[0].hit_by)

    def test_non_monster_owner_ignored(self):
        p, m = self.latch(0, owner=H1)
        self.assertEqual(p.hlatch, {})
        p, m = self.latch(1, owner=0x1234)
        self.assertEqual(p.hlatch, {})
        p, m = self.latch(1, node=0x10)
        self.assertEqual(p.hlatch, {})

    def test_limp_ratio_read_once(self):
        m = image(species=1)
        m.put(addrs.SPECIES_TABLE + addrs.SPECIES_STRIDE + addrs.SPECIES_LIMP_OFF, struct.pack("<f", 0.3))
        m.put(M + addrs.O_CAP_BYTE, bytes([10]))
        _, s = self.poll(m)
        self.assertAlmostEqual(s.monsters[0].limp_r, 0.3, 5)
        self.assertEqual(s.monsters[0].cap_byte, 10)
        m.put(addrs.SPECIES_TABLE + addrs.SPECIES_STRIDE + addrs.SPECIES_LIMP_OFF, struct.pack("<f", 7.0))
        _, s = self.poll(m)
        self.assertIsNone(s.monsters[0].limp_r)


def pm(
    hp=1000,
    owned=1,
    pend=None,
    st_pend=None,
    acc=(0, 0, 0, 0),
    status=None,
    flags=0,
    mode=0,
    parts=None,
    broken=0,
    node=None,
    **kw,
):
    m = MonsterS(
        ptr=PTR,
        species=8,
        hp=hp,
        max_hp=1000,
        defmult=0.95,
        pending=pend or [0] * 8,
        hit_flag=2 if pend and any(pend) else 0,
        acc=list(acc),
        node=node,
        status_flags=flags,
        owned=owned,
        st_pend=st_pend or [0] * 5,
        status=status or {},
        part_mode=mode,
        parts=parts or [],
        broken=broken,
        **kw,
    )
    return m


def nd(hunter, ko=0, mot=10):
    from mhfu_meter.model import NodeS

    return NodeS(
        owner_ptr=1, owner_class=0, owner_hunter_index=hunter, motion=mot, dtype=1, crit_bits=0, ko=ko, ptr=NODE
    )


PEND = [100, 0, 0, 0, 0, 0, 0, 0]


def run(tr, seq):
    for s in seq:
        tr.feed(s)
    return tr.snapshot()["log"]


class Attribution(unittest.TestCase):
    def test_kov_and_st_single_hit(self):
        tr = Tracker(Config())
        log = run(
            tr,
            [
                smp(1, [pm()]),
                smp(2, [pm(acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 7, 0, 12], node=nd(0, ko=12))]),
                smp(2.03, [pm(hp=905, acc=(100, 0, 0, 0))]),
            ],
        )
        h = log["hits"][0]
        self.assertEqual(h["kov"], 12)
        self.assertEqual(h["st"], {"poison": 7})

    def test_kov_zero_when_no_growth_and_pending_apply_not_double_counted(self):
        tr = Tracker(Config())
        log = run(
            tr,
            [
                smp(1, [pm()]),
                smp(2, [pm(acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 0, 0, 12], node=nd(0, ko=12))]),
                smp(2.004, [pm(acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 0, 0, 12])]),
                smp(2.03, [pm(hp=905, acc=(100, 0, 0, 0))]),
                smp(3, [pm(hp=905, acc=(200, 0, 0, 0), pend=PEND, node=nd(0))]),
            ],
        )
        self.assertEqual([h.get("kov") for h in log["hits"]], [12, 0])
        self.assertNotIn("st", log["hits"][1])

    def test_two_hunters_split_by_node_ko(self):
        tr = Tracker(Config())
        log = run(
            tr,
            [smp(1, [pm()]), smp(2, [pm(acc=(50, 60, 0, 0), pend=PEND, st_pend=[0, 0, 0, 0, 10], node=nd(1, ko=6))])],
        )
        kov = {h["src"]: h["kov"] for h in log["hits"]}
        self.assertEqual(kov, {"h0": 0, "h1": 10})

    def test_split_proportional(self):
        self.assertEqual(Tracker._split_int(10, [3, 1]), [8, 2])
        self.assertEqual(sum(Tracker._split_int(7, [1, 1, 1])), 7)

    def test_remote_owned_has_no_kov(self):
        tr = Tracker(Config())
        log = run(
            tr,
            [
                smp(1, [pm(owned=0)]),
                smp(2, [pm(owned=0, acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 0, 0, 12], node=nd(0, ko=12))]),
            ],
        )
        self.assertTrue(log["hits"])
        for h in log["hits"]:
            self.assertNotIn("kov", h)
            self.assertNotIn("st", h)

    def test_snapshot_dicts_not_mutated(self):
        tr = Tracker(Config())
        run(tr, [smp(1, [pm()])])
        before = tr.snapshot()["log"]
        h0 = list(before["hits"])
        run(tr, [smp(2, [pm(acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 0, 0, 5], node=nd(0, ko=5))])])
        self.assertEqual(before["hits"], h0)


ST = {"s1": [0, 100], "s2": [0, 100], "poison": [0, 100], "s4": [0, 100], "ko": [0, 100]}


def part(act, dur, cnt):
    return [act, dur, cnt]


def parts8(*ps):
    return list(ps) + [[0, 0, 0]] * (8 - len(ps))


class Events(unittest.TestCase):
    def test_break_src_is_last_hitter_of_that_part(self):
        tr = Tracker(Config())
        pend1 = [0, 100, 0, 0, 0, 0, 0, 0]
        ps = parts8(part(1, 50, 0), part(1, 60, 0))
        log = run(
            tr,
            [
                smp(1, [pm(mode=8, parts=ps)]),
                smp(2, [pm(mode=8, parts=ps, acc=(0, 100, 0, 0), pend=pend1)]),
                smp(2.03, [pm(hp=905, mode=8, parts=ps, acc=(0, 100, 0, 0))]),
                smp(
                    3, [pm(hp=905, mode=8, acc=(0, 100, 0, 0), broken=2, parts=parts8(part(1, 50, 0), part(1, 70, 1)))]
                ),
            ],
        )
        m = log["monsters"][log["hits"][0]["m"]]
        self.assertEqual([e for e in m["events"] if e[1] == "break"], [[2.0, "break", 1, "h1"]])
        self.assertEqual({e["i"]: e["src"] for e in m["parts"]}[1], "h1")
        self.assertEqual(
            A.breaks(log), [{"m": log["hits"][0]["m"], "monster": "Cephadrome", "part": 1, "t": 2.0, "src": "h1"}]
        )

    def test_already_broken_at_start_no_event(self):
        tr = Tracker(Config())
        log = run(
            tr,
            [
                smp(1, [pm(mode=8, broken=1, parts=parts8(part(1, 50, 2)))]),
                smp(2, [pm(mode=8, broken=1, parts=parts8(part(1, 40, 2)))]),
            ],
        )
        m = next(iter(log["monsters"].values()))
        self.assertNotIn("events", m)
        self.assertTrue(m["parts"][0]["broken"] and m["parts"][0]["t"] is None)

    def test_flinch_mode(self):
        tr = Tracker(Config())
        log = run(
            tr, [smp(1, [pm(mode=1, parts=parts8(part(1, 30, 0)))]), smp(2, [pm(mode=1, parts=parts8(part(1, 80, 1)))])]
        )
        m = next(iter(log["monsters"].values()))
        self.assertEqual([(e["i"], e["count"], e["broken"], e["t"]) for e in m["parts"]], [(-1, 1, False, 1.0)])
        self.assertNotIn("events", m)

    def test_stun_and_poison_events_with_src(self):
        tr = Tracker(Config())
        st = dict(ST)
        log = run(
            tr,
            [
                smp(1, [pm(status=st)]),
                smp(2, [pm(status=st, acc=(100, 0, 0, 0), pend=PEND, st_pend=[0, 0, 5, 0, 9], node=nd(0, ko=9))]),
                smp(2.03, [pm(hp=905, status=st, acc=(100, 0, 0, 0))]),
                smp(3, [pm(hp=905, status=st, flags=0x14, acc=(100, 0, 0, 0))]),
                smp(4, [pm(hp=905, status=st, flags=0x04, acc=(100, 0, 0, 0))]),
                smp(5, [pm(hp=905, status=st, flags=0x14, acc=(100, 0, 0, 0))]),
            ],
        )
        m = next(iter(log["monsters"].values()))
        ev = [(e[0], e[1], e[3]) for e in m["events"]]
        self.assertEqual(ev, [(2.0, "poison", "h0"), (2.0, "stun", "h0"), (4.0, "stun", None)])
        self.assertEqual(m["status"]["ko"]["count"], 2)
        self.assertTrue(m["status"]["poison"]["active"] and not m["status"]["s1"]["active"])
        self.assertEqual(len(A.stuns(log)), 2)
        self.assertEqual(A.stuns(log, "nope"), [])

    def test_no_phase2_data_no_keys(self):
        tr = Tracker(Config())
        log = run(tr, [smp(1, [pm()]), smp(2, [pm(hp=900)])])
        m = next(iter(log["monsters"].values()))
        for k in ("status", "parts", "events"):
            self.assertNotIn(k, m)

    def test_old_recording_loads(self):
        d = Sample(t=1, overlay="game_task.ovl", hunters=hunters(), monsters=[pm()]).to_dict()
        for mm in d["monsters"]:
            for k in ("st_pend", "status", "part_mode", "parts", "broken", "limp_r", "cap_byte"):
                mm.pop(k)
        s = Sample.from_dict(d)
        self.assertEqual(s.monsters[0].st_pend, [0] * 5)
        Tracker(Config()).feed(s)


class Capture(unittest.TestCase):
    def test_rathalos_example(self):
        self.assertEqual(capture_info(1, 0.3, 10, 100, 1000)[:2], (15.0, 20.0))
        self.assertEqual(capture_info(1, 0.3, 10, 200, 1000)[2], True)
        self.assertEqual(capture_info(1, 0.3, 10, 201, 1000)[2], False)
        self.assertEqual(capture_info(1, 0.3, -5, 1, 1000)[:2], (30.0, 40.0))
        self.assertEqual(capture_info(1, 0.3, 20, 1, 1000)[:2], (18.0, 24.0))
        self.assertEqual(capture_info(1, 0.3, 30, 1, 1000)[:2], (15.0, 20.0))

    def test_excluded(self):
        self.assertEqual(capture_info(54, 0.3, 0, 1, 1000), (30.0, None, False))
        self.assertEqual(capture_info(1, 0.0, 0, 1, 1000), (None, None, False))
        self.assertEqual(capture_info(1, None, 0, 1, 1000), (None, None, False))

    def test_snapshot_keys(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [pm(limp_r=0.3, cap_byte=10, hp=150)]))
        snap = tr.snapshot()
        m = snap["monsters"][0]
        self.assertEqual((m["limp_pct"], m["capture_pct"], m["capturable"]), (15.0, 20.0, True))
        lm = next(iter(snap["log"]["monsters"].values()))
        self.assertEqual((lm["limp_pct"], lm["capture_pct"], lm["capturable"]), (15.0, 20.0, True))


def mlog(**mon):
    base = {
        "name": "Rathalos",
        "species": 1,
        "large": True,
        "max_hp": 1000,
        "first_t": 1.0,
        "death_t": None,
        "rage": [],
        "hp": [],
    }
    base.update(mon)
    return {"v": 1, "hits": [], "monsters": {"A#1": base}, "hunters": {}, "taken": [], "faints": []}


def hit(src, dmg=100, part=1, **kw):
    d = {
        "t": 1.0,
        "src": src,
        "m": "A#1",
        "part": part,
        "raw": dmg,
        "dmg": dmg,
        "mot": 10,
        "dt": 1,
        "crit": 0,
        "ko": 4,
        "pre": False,
        "syn": False,
        "est": False,
        "sec": 0,
        "hpb": 900,
    }
    d.update(kw)
    return d


LAB = {
    "h0": {"label": "Hunter", "local": True, "kind": "player", "weapon": None},
    "h1": {"label": "Mel", "local": False, "kind": "player", "weapon": None},
}


class AnalysisP2(unittest.TestCase):
    def test_statuses(self):
        log = mlog(
            status={
                "ko": {"acc": 5, "thr": 80, "count": 2, "active": True},
                "poison": {"acc": 0, "thr": 0, "count": 0, "active": False},
            }
        )
        log["hits"] = [hit("h0", kov=9, st={"poison": 3}), hit("h0", st={"poison": 2, "s1": 1}), hit("h1")]
        r = A.statuses(log, "quest", LAB)
        self.assertEqual(r["monster"]["ko"], {"name": "Stun", "acc": 5, "thr": 80, "count": 2, "active": True})
        rows = {x["id"]: x for x in r["rows"]}
        self.assertEqual((rows["h0"]["poison"], rows["h0"].get("s1", 0), rows["h0"]["ko"]), (5, 0, 13))
        self.assertEqual(rows["h1"]["ko"], 4)
        self.assertEqual(A.statuses(log, "m:A#1", LAB)["monster"].keys(), r["monster"].keys())

    def test_without_keys(self):
        for bad in (None, {}, mlog(), {"hits": 3}):
            r = A.statuses(bad, "quest", {})
            self.assertEqual(r["monster"], {})
        self.assertEqual(A.breaks(None), [])
        self.assertEqual(A.stuns({}), [])
        log = mlog()
        log["hits"] = [hit("h0")]
        self.assertEqual(A.parts(log, "quest")[0].keys() & {"broken", "dur"}, set())

    def test_parts_extended(self):
        log = mlog(
            parts=[
                {"i": 1, "dur": 10, "max": 60, "count": 2, "broken": True, "t": 5.0, "src": "h0"},
                {"i": -1, "dur": 1, "max": 1, "count": 0, "broken": False, "t": None, "src": None},
            ]
        )
        log["hits"] = [hit("h0", part=1), hit("h0", part=-1, dmg=5)]
        rows = {r["part"]: r for r in A.parts(log, "quest")}
        self.assertEqual((rows[1]["broken"], rows[1]["count"], rows[1]["dur"], rows[1]["max"]), (True, 2, 10, 60))
        self.assertNotIn("broken", rows[-1])
        self.assertIn("damage", rows[1])

    def test_ko_table_prefers_kov(self):
        log = mlog()
        log["hits"] = [hit("h0", kov=20), hit("h1", ko=3)]
        t = {r["id"]: r["ko"] for r in A.ko_table(log, "quest", LAB)}
        self.assertEqual(t, {"h0": 20, "h1": 3})

    def test_breaks_fallback_and_summary(self):
        log = mlog(
            parts=[{"i": 2, "dur": 10, "max": 60, "count": 1, "broken": True, "t": 65.0, "src": "h1"}],
            events=[[70.0, "stun", None, "h0"]],
        )
        log["hits"] = [hit("h0")]
        self.assertEqual(A.breaks(log)[0]["part"], 2)
        txt = A.summary_text(
            {
                "log": log,
                "sources": [
                    {"id": "h0", "label": "Hunter", "local": True, "kind": "player"},
                    {"id": "h1", "label": "Mel", "kind": "player"},
                ],
            }
        )
        self.assertIn("Breaks: Rathalos part 2 @ 1:05 (Mel)", txt)
        self.assertIn("Stuns: 1", txt)
        self.assertEqual(A.STATUS_NAMES["ko"], "Stun")


if __name__ == "__main__":
    unittest.main()


class Target(unittest.TestCase):
    def test_poller_target_and_snapshot_label(self):
        m = image()
        m.put(M + addrs.O_TARGET, bytes([1]))
        p = Poller(mem=m)
        s = p.poll()
        self.assertEqual(s.monsters[0].target, 1)
        tr = Tracker(Config())
        tr.feed(s)
        mon = tr.snapshot()["monsters"][0]
        self.assertEqual(mon["target"], 1)
        self.assertEqual(mon["target_label"], "P2")

    def test_no_target(self):
        m = image()
        m.put(M + addrs.O_TARGET, bytes([255]))
        s = Poller(mem=m).poll()
        self.assertIsNone(s.monsters[0].target)
        tr = Tracker(Config())
        tr.feed(s)
        self.assertIsNone(tr.snapshot()["monsters"][0]["target_label"])
