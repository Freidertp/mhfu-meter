import unittest

from mhfu_meter import addrs, ammo
from mhfu_meter import analysis as A
from mhfu_meter.config import Config
from mhfu_meter.engine import Poller
from mhfu_meter.model import HunterS, MonsterS, NodeS, Sample
from mhfu_meter.tracker import Tracker
from tests.test_poller_ids import H0, H1, build

VT = addrs.HUNTER_VTABLE
MP = 0x090C7AE0


class Names(unittest.TestCase):
    def test_names(self):
        self.assertEqual(
            [ammo.name(i) for i in (1, 6, 9, 20, 22, 24, 26)],
            ["Normal S Lv2", "Pellet S Lv1", "Crag S Lv1", "Recov S Lv1", "Poison S Lv1", "Para S Lv1", "Sleep S Lv1"],
        )
        self.assertEqual(ammo.name(40), "Ammo #40")
        self.assertEqual(ammo.short(1), "Normal 2")
        self.assertIsNone(ammo.name(None))

    def test_plausible(self):
        self.assertTrue(ammo.plausible(26, "s2"))
        self.assertFalse(ammo.plausible(1, "s1"))
        self.assertTrue(ammo.plausible(40, "s1"))
        self.assertFalse(ammo.plausible(None, "s2"))


class PollerAmmo(unittest.TestCase):
    def test_read_and_range(self):
        m = build()
        m.put(H0 + addrs.O_AMMO, bytes([22]))
        m.put(H1 + addrs.O_AMMO, bytes([5]))
        hs = Poller(mem=m)._read_hunters()
        self.assertEqual([h.ammo for h in hs], [22, None])
        m.put(H0 + addrs.O_AMMO, bytes([200]))
        self.assertIsNone(Poller(mem=m)._read_hunters()[0].ammo)

    def test_fast_refresh_keeps_old_samples(self):
        m = build()
        m.put(H0 + addrs.O_AMMO, bytes([1]))
        p = Poller(mem=m)
        p.hunters = p._read_hunters()
        before = p.hunters
        m.put(H0 + addrs.O_AMMO, bytes([26]))
        p._hunter_nodes()
        self.assertEqual(p.hunters[0].ammo, 26)
        self.assertEqual(before[0].ammo, 1)


def hun(ammo_id, weapon="hbg"):
    return [HunterS(index=0, ptr=H0, vtable=VT, hp=100, state=0, weapon=weapon, name="Hunter", ammo=ammo_id)]


def node(mot=12):
    return NodeS(
        owner_ptr=1, owner_class=0, owner_hunter_index=0, motion=mot, dtype=1, crit_bits=0, ko=0, ptr=0x09100000
    )


def mon(acc=0, hp=1000, pend=None, st_pend=None, nd=None, status=0):
    pend = pend or [0] * 8
    return MonsterS(
        ptr=MP,
        species=52,
        hp=hp,
        max_hp=1000,
        defmult=1.0,
        pending=pend,
        hit_flag=2 if any(pend) else 0,
        acc=[acc, 0, 0, 0],
        node=nd,
        owned=1,
        st_pend=st_pend or [0] * 5,
        status_flags=status,
    )


def smp(t, ammo_id, m, weapon="hbg"):
    return Sample(
        t=t,
        overlay=addrs.OVERLAY_QUEST,
        timer=90000,
        reward=2700,
        hunters=hun(ammo_id, weapon),
        monsters=[m],
        wall=1_800_000_000 + t,
    )


def run(steps, weapon="hbg"):
    tr = Tracker(Config())
    for t, am, acc, hp, stp, *rest in steps:
        tr.feed(smp(t, am, mon(acc, hp, st_pend=stp, nd=node(), status=rest[0] if rest else 0), weapon))
    return tr


Z = [0] * 5


class TrackerAmmo(unittest.TestCase):
    def test_hit_gets_loaded_ammo(self):
        tr = run([(0, 1, 0, 1000, Z), (1, 1, 0, 1000, Z), (2, 1, 20, 980, Z), (3, 1, 20, 980, Z)])
        hits = list(tr.snapshot()["log"]["hits"])
        self.assertEqual([(h["dmg"], h["ammo"]) for h in hits], [(20, 1)])

    def test_switch_right_after_firing_keeps_old_ammo(self):
        tr = run(
            [
                (0, 1, 0, 1000, Z),
                (1, 1, 0, 1000, Z),
                (2, 6, 0, 1000, Z),
                (2.2, 6, 20, 980, Z),
                (4, 6, 20, 980, Z),
                (5, 6, 20, 980, Z),
                (6, 6, 40, 960, Z),
            ]
        )
        ammos = [h["ammo"] for h in tr.snapshot()["log"]["hits"]]
        self.assertEqual(ammos, [1, 6])

    def test_melee_and_unknown_have_no_ammo(self):
        tr = run([(0, None, 0, 1000, Z), (1, None, 0, 1000, Z), (2, None, 20, 980, Z)], weapon="gs")
        snap = tr.snapshot()
        self.assertIsNone(snap["log"]["hits"][0].get("ammo"))
        self.assertIsNone(snap["hits"][0]["ammo"])

    def test_status_only_shot_is_not_a_hit(self):
        tr = run(
            [
                (0, 26, 0, 1000, Z),
                (1, 26, 0, 1000, Z),
                (2, 26, 0, 1000, [25, 0, 0, 0, 0]),
                (2.04, 26, 0, 1000, Z),
                (4, 1, 0, 1000, [0, 80, 0, 0, 0]),
                (4.04, 1, 0, 1000, Z),
            ]
        )
        snap = tr.snapshot()
        self.assertEqual(snap["log"]["hits"], [])
        self.assertEqual([(x["ammo"], x["st"]) for x in snap["log"]["shots"]], [(26, {"s2": 25})])
        self.assertEqual(snap["sources"], [])
        self.assertEqual(snap["totals"]["damage"], 0)
        rows = A.attacks(snap["log"], "quest", "h0")
        self.assertEqual(rows, [])

    def test_poison_hit_buildup_and_asleep_flag(self):
        tr = run(
            [
                (0, 22, 0, 1000, Z),
                (1, 22, 0, 1000, Z),
                (2, 22, 10, 990, [0, 0, 30, 0, 0], 0x02),
                (2.04, 22, 10, 990, Z, 0x02),
                (3, 24, 10, 990, Z, 0x02),
                (4, 24, 10, 990, Z, 0x02),
            ]
        )
        log = tr.snapshot()["log"]
        h = log["hits"][0]
        self.assertEqual((h["ammo"], h["st"], h["ms"]), (22, {"poison": 30}, 2))
        rows = A.attacks(log, "quest", "h0")
        self.assertEqual(
            [(r["name"], r["hits"], r["damage"], r["status"], r["asleep_hits"]) for r in rows],
            [("Poison S Lv1", 1, 10, {"poison": 30}, 1)],
        )


def _log(hits, shots=(), weapon="hbg"):
    return {
        "v": 1,
        "hits": hits,
        "shots": list(shots),
        "monsters": {"m": {"name": "M", "large": True, "max_hp": 1000}},
        "hunters": {"0": {"weapon": weapon, "name": "K", "local": True}},
        "taken": [],
        "faints": [],
    }


def hit(t, dmg, am, mot=12, **kw):
    d = {
        "t": t,
        "src": "h0",
        "m": "m",
        "part": 0,
        "raw": dmg,
        "dmg": dmg,
        "mot": mot,
        "dt": 1,
        "crit": 0,
        "ko": 0,
        "pre": False,
        "syn": False,
        "est": False,
        "sec": 0,
        "hpb": 900,
    }
    if am is not None:
        d["ammo"] = am
    d.update(kw)
    return d


class AttackRows(unittest.TestCase):
    def test_grouped_by_ammo_with_sub_hits_and_zero_row(self):
        hits = [
            hit(1, 18, 1),
            hit(2, 20, 1, crit=1),
            hit(3, 3, 6),
            hit(4, 20, 9, mot=20, ko=5),
            hit(4.5, 4, 9, mot=6),
            hit(5, 9, 22, st={"poison": 25}, ms=8),
        ]
        shots = [
            {"t": 6, "src": "h0", "m": "m", "ammo": 26, "st": {"s2": 25}},
            {"t": 7, "src": "h0", "m": "m", "ammo": 26, "st": {"s2": 25}},
        ]
        rows = A.attacks(_log(hits, shots), "quest", "h0")
        by = {r["ammo"]: r for r in rows}
        self.assertEqual(
            (by[1]["hits"], by[1]["damage"], by[1]["min"], by[1]["max"], by[1]["avg"]), (2, 38, 18, 20, 19.0)
        )
        self.assertEqual(by[1]["crit_pct"], 50.0)
        self.assertEqual((by[9]["hits"], by[9]["damage"], by[9]["ko"]), (2, 24, 5))
        self.assertEqual(by[22]["status"], {"poison": 25})
        self.assertEqual(by[22]["para_hits"], 1)
        self.assertEqual((by[26]["hits"], by[26]["damage"], by[26]["avg"], by[26]["status"]), (0, 0, None, {"s2": 50}))
        self.assertAlmostEqual(sum(r["pct"] for r in rows), 100.0, delta=0.3)
        self.assertEqual([r["name"] for r in rows][:1], ["Normal S Lv2"])
        self.assertEqual(rows[-1]["name"], "Sleep S Lv1")
        self.assertEqual(A.attacks(_log(hits, shots), "m:other", "h0"), [])

    def test_hits_without_ammo_keep_shot_rows(self):
        hits = [hit(1, 18, None, mot=22), hit(2, 20, 1)]
        rows = A.attacks(_log(hits), "quest", "h0")
        self.assertEqual({r["name"] for r in rows}, {"Normal S Lv2", "Shot (power 22)"})

    def test_old_record_and_melee_unchanged(self):
        rows = A.attacks(_log([hit(1, 18, None, mot=22)]), "quest", "h0")
        self.assertEqual([r["name"] for r in rows], ["Shot (power 22)"])
        rows = A.attacks(_log([hit(1, 18, None, mot=52)], weapon="hammer"), "quest", "h0")
        self.assertEqual([r["name"] for r in rows], ["Overhead Smash"])
        rows = A.attacks(_log([hit(1, 18, 1, mot=52)], weapon="hammer"), "quest", "h0")
        self.assertEqual([r["name"] for r in rows], ["Overhead Smash"])


class RealRecording(unittest.TestCase):
    def test_breakdown(self):
        import os

        from mhfu_meter.mem_replay import replay

        d = os.path.join(os.path.dirname(__file__), "..", "recordings", "20261212-103050")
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
