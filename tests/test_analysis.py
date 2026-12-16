import time
import unittest

from mhfu_meter import analysis as A


def hit(
    t,
    src="h0",
    m="A#1",
    dmg=100,
    mot=52,
    dt=1,
    crit=0,
    ko=0,
    pre=False,
    syn=False,
    est=False,
    part=1,
    sec=0,
    hpb=None,
    raw=None,
):
    return {
        "t": t,
        "src": src,
        "m": m,
        "part": part,
        "raw": dmg if raw is None else raw,
        "dmg": dmg,
        "mot": mot,
        "dt": dt,
        "crit": crit,
        "ko": ko,
        "pre": pre,
        "syn": syn,
        "est": est,
        "sec": sec,
        "hpb": hpb,
    }


def mon(name="Rathalos", species=1, max_hp=1000, large=True, first_t=None, death_t=None, rage=None, hp=None):
    return {
        "name": name,
        "species": species,
        "large": large,
        "max_hp": max_hp,
        "first_t": first_t,
        "death_t": death_t,
        "rage": rage or [],
        "hp": hp or [],
    }


def mk(hits=(), monsters=None, hunters=None, taken=(), faints=()):
    return {
        "v": 1,
        "hits": list(hits),
        "monsters": monsters if monsters is not None else {"A#1": mon()},
        "hunters": hunters or {},
        "taken": list(taken),
        "faints": list(faints),
    }


LAB = {
    "h0": {"label": "Hunter", "local": True, "kind": "player", "weapon": "hammer"},
    "h1": {"label": "Mel", "local": False, "kind": "player", "weapon": "lbg"},
    "poison": {"label": "Poison", "local": False, "kind": "poison", "weapon": None},
}


class Fmt(unittest.TestCase):
    def test_full(self):
        self.assertEqual(A.fmt_num(1234), "1,234")
        self.assertEqual(A.fmt_num(0), "0")
        self.assertEqual(A.fmt_num(None), "0")
        self.assertEqual(A.fmt_num("x"), "0")
        self.assertEqual(A.fmt_num(1234567), "1,234,567")

    def test_short(self):
        f = lambda n: A.fmt_num(n, "short")
        self.assertEqual(f(999), "999")
        self.assertEqual(f(1000), "1k")
        self.assertEqual(f(1234), "1.2k")
        self.assertEqual(f(12345), "12k")
        self.assertEqual(f(999600), "1M")
        self.assertEqual(f(1234567), "1.2M")
        self.assertEqual(f(12345678), "12M")
        self.assertEqual(f(-1500), "-1.5k")
        self.assertEqual(f(None), "0")


class Segments(unittest.TestCase):
    def test_empty(self):
        for bad in (None, {}, [], "x", {"hits": None, "monsters": 3}):
            self.assertEqual(A.segments(bad), [{"id": "quest", "label": "Quest"}])
            self.assertEqual(A.seg_hits(bad, "quest"), [])
            self.assertEqual(A.seg_window(bad, "quest"), (0.0, 0.0))
            self.assertEqual(A.damage_table(bad, "quest", {})["rows"], [])
            self.assertEqual(A.taken_table(bad, "quest", {}), [])
            self.assertEqual(A.attacks(bad, "quest", "h0"), [])
            self.assertEqual(A.parts(bad, "quest"), [])
            self.assertEqual(A.carts(bad, {}), [])
            self.assertIsNone(A.first_hit(bad))
            self.assertEqual(A.killing_blows(bad), [])
            self.assertEqual(A.areas(bad, "quest"), [])
            self.assertEqual(A.activity(bad, "quest", {}), [])
            self.assertEqual(A.ko_table(bad, "quest", {}), [])
            self.assertEqual(A.timeline(bad, "x", {})["hp"], [])
            self.assertEqual(A.rage_stats(bad, "x")["count"], 0)

    def test_junk_hits(self):
        lg = mk([None, 5, {"t": "x", "dmg": None, "src": None}, hit(1)])
        self.assertEqual(A.damage_table(lg, "quest", LAB)["total"]["damage"], 100)

    def test_phases_and_names(self):
        ms = {"A#1": mon("Rat", max_hp=1000), "B#1": mon("Rat", max_hp=1000), "C#1": mon("Kelbi", large=False)}
        hs = [
            hit(1, hpb=1000),
            hit(2, hpb=500),
            hit(3, hpb=499),
            hit(4, hpb=199),
            hit(5, hpb=199, m="B#1"),
            hit(6, m="C#1", hpb=10),
        ]
        s = A.segments(mk(hs, ms))
        ids = [x["id"] for x in s]
        self.assertEqual(ids, ["quest", "m:A#1", "p:A#1:0", "p:A#1:1", "p:A#1:2", "m:B#1", "p:B#1:2"])
        self.assertEqual([x["label"] for x in s][:3], ["Quest", "Rat", "Rat 100-50%"])
        self.assertEqual(s[5]["label"], "Rat 2")
        self.assertEqual(s[6]["label"], "Rat 2 <20%")
        lg = mk(hs, ms)
        self.assertEqual([h["t"] for h in A.seg_hits(lg, "p:A#1:0")], [1])
        self.assertEqual([h["t"] for h in A.seg_hits(lg, "p:A#1:1")], [2, 3])
        self.assertEqual([h["t"] for h in A.seg_hits(lg, "p:A#1:2")], [4])
        self.assertEqual(len(A.seg_hits(lg, "m:A#1")), 4)
        self.assertEqual(A.seg_hits(lg, "bogus"), [])
        self.assertEqual(A.seg_hits(lg, "p:A#1:9"), [])

    def test_no_hits_monster_skipped(self):
        s = A.segments(mk([], {"A#1": mon()}))
        self.assertEqual(len(s), 1)

    def test_key_with_colon(self):
        lg = mk([hit(1, m="a:b", hpb=900)], {"a:b": mon()})
        self.assertEqual(len(A.seg_hits(lg, "p:a:b:0")), 1)

    def test_window_quest(self):
        lg = mk(
            [hit(0, pre=True), hit(5), hit(9)],
            {"A#1": mon(death_t=12)},
            taken=[{"t": 20, "h": 0, "kind": "hit", "d": -5}],
        )
        self.assertEqual(A.seg_window(lg, "quest"), (5.0, 12.0))
        lg["monsters"]["A#1"]["death_t"] = None
        self.assertEqual(A.seg_window(lg, "quest"), (5.0, 20.0))
        lg["taken"] = []
        self.assertEqual(A.seg_window(lg, "quest"), (5.0, 9.0))

    def test_window_monster_phase(self):
        lg = mk([hit(5, hpb=900), hit(9, hpb=400), hit(10, hpb=300)], {"A#1": mon(first_t=4.0, death_t=11)})
        self.assertEqual(A.seg_window(lg, "m:A#1"), (4.0, 11.0))
        self.assertEqual(A.seg_window(lg, "p:A#1:1"), (9.0, 10.0))
        lg["monsters"]["A#1"].update(first_t=None, death_t=None)
        self.assertEqual(A.seg_window(lg, "m:A#1"), (5.0, 10.0))
        self.assertEqual(A.seg_window(lg, "p:A#1:2"), (0.0, 0.0))


def sample():
    hs = [
        hit(0, "h0", dmg=50, pre=True, hpb=1000),
        hit(10, "h0", dmg=100, crit=1, ko=5, hpb=1000, sec=2),
        hit(12, "h0", dmg=60, crit=-1, hpb=900, sec=2, mot=52),
        hit(14, "h0", dmg=30, syn=True, mot=0, dt=0, hpb=800, est=True),
        hit(20, "h1", dmg=200, mot=70, dt=2, ko=10, hpb=700, part=2, sec=3),
        hit(30, "poison", dmg=10, mot=0, dt=0, hpb=500, m="A#1"),
    ]
    return mk(
        hs,
        {"A#1": mon(max_hp=1000, first_t=10, death_t=30)},
        hunters={
            "0": {"weapon": "hammer", "name": "Hunter", "local": True, "drawn_s": 10.0},
            "1": {"weapon": "lbg", "name": None, "local": False, "drawn_s": None},
            "2": {"weapon": None, "name": None, "local": False, "drawn_s": None},
        },
        taken=[
            {"t": 15, "h": 0, "kind": "hit", "d": -30, "m": "A#1"},
            {"t": 16, "h": 0, "kind": "hit", "d": -50, "m": None},
            {"t": 17, "h": 0, "kind": "heal", "d": 40, "m": None},
            {"t": 25, "h": 1, "kind": "hit", "d": -20, "m": "A#1"},
            {"t": 50, "h": 1, "kind": "hit", "d": -99, "m": "A#1"},
        ],
        faints=[{"t": 18, "index": 0, "m": "A#1", "log": [1]}],
    )


class Tables(unittest.TestCase):
    def test_damage_table(self):
        t = A.damage_table(sample(), "quest", LAB)
        self.assertEqual(t["combat_s"], 20.0)
        r = {x["id"]: x for x in t["rows"]}
        k = r["h0"]
        self.assertEqual(k["damage"], 240)
        self.assertEqual(k["hits"], 3)
        self.assertEqual(k["max_hit"], 100)
        self.assertEqual(k["avg_hit"], 80.0)
        self.assertEqual(k["dps"], 9.5)
        self.assertEqual(k["crit_pct"], 33.3)
        self.assertEqual(k["neg_pct"], 33.3)
        self.assertEqual(k["ko"], 5)
        self.assertTrue(k["est"])
        self.assertTrue(k["local"])
        self.assertEqual(k["weapon"], "hammer")
        self.assertEqual(k["rank"], 1)
        self.assertEqual(r["h1"]["rank"], 2)
        self.assertFalse(r["h1"]["est"])
        self.assertEqual(r["poison"]["kind"], "poison")
        self.assertEqual(t["total"]["damage"], 450)
        self.assertEqual(t["total"]["hits"], 5)
        self.assertAlmostEqual(sum(x["pct"] for x in t["rows"]), 100, delta=0.2)
        self.assertEqual(k["pct"], round(100 * 240 / 450, 1))

    def test_pre_only_row_no_dps(self):
        lg = mk([hit(0, dmg=50, pre=True), hit(5, "h1", dmg=10)])
        t = A.damage_table(lg, "quest", {})
        r = {x["id"]: x for x in t["rows"]}
        self.assertEqual(r["h0"]["hits"], 0)
        self.assertEqual(r["h0"]["dps"], 0.0)
        self.assertEqual(r["h0"]["damage"], 50)
        self.assertEqual(r["h0"]["label"], "P1")
        self.assertEqual(r["h0"]["avg_hit"], 0.0)

    def test_single_hit_dps_floor(self):
        lg = mk([hit(5, dmg=100)])
        t = A.damage_table(lg, "quest", {})
        self.assertEqual(t["combat_s"], 0.0)
        self.assertEqual(t["rows"][0]["dps"], 0.0)
        lg = mk([hit(5), hit(5.5)])
        self.assertEqual(A.damage_table(lg, "quest", {})["rows"][0]["dps"], 200.0)

    def test_segment_tables(self):
        lg = sample()
        t = A.damage_table(lg, "m:A#1", LAB)
        self.assertEqual(t["combat_s"], 20.0)
        t = A.damage_table(lg, "p:A#1:1", LAB)
        self.assertEqual([r["id"] for r in t["rows"]], ["poison"])
        t = A.damage_table(lg, "p:A#1:0", LAB)
        self.assertEqual(t["total"]["damage"], 440)
        self.assertEqual(t["combat_s"], 10.0)

    def test_attacks(self):
        rows = A.attacks(sample(), "quest", "h0")
        by = {r["key"]: r for r in rows}
        self.assertEqual(set(by), {"pre", "n:Overhead Smash", "sync"})
        self.assertTrue(by["sync"]["est"])
        self.assertEqual(by["sync"]["damage"], 30)
        self.assertEqual(by["pre"]["damage"], 50)
        self.assertEqual(by["n:Overhead Smash"]["hits"], 2)
        self.assertEqual(by["n:Overhead Smash"]["min"], 60)
        self.assertEqual(by["n:Overhead Smash"]["max"], 100)
        self.assertEqual(by["n:Overhead Smash"]["avg"], 80.0)
        self.assertEqual(by["n:Overhead Smash"]["crit_pct"], 50.0)
        self.assertEqual(by["n:Overhead Smash"]["neg_pct"], 50.0)
        self.assertEqual(by["n:Overhead Smash"]["ko"], 5)
        self.assertEqual(rows[0]["key"], "n:Overhead Smash")
        self.assertEqual(by["n:Overhead Smash"]["pct"], round(100 * 160 / 240, 1))
        self.assertEqual(A.attacks(sample(), "quest", "nobody"), [])

    def test_attacks_syn_with_motion(self):
        lg = mk([hit(1, syn=True, mot=7, dt=1)])
        self.assertEqual(A.attacks(lg, "quest", "h0")[0]["key"], "u:7")

    def test_parts(self):
        ms = {"A#1": mon("Rat", species=1), "B#1": mon("Rat", species=1), "C#1": mon("Cepha", species=8)}
        hs = [
            hit(1, part=3, dmg=100),
            hit(2, "h1", m="B#1", part=3, dmg=50),
            hit(3, m="C#1", part=3, dmg=25),
            hit(4, part=4, dmg=25, pre=True),
            hit(5, m="zzz", dmg=999),
        ]
        rows = A.parts(mk(hs, ms), "quest")
        by = {r["key"]: r for r in rows}
        self.assertEqual(set(by), {"1:3", "8:3", "1:4"})
        self.assertEqual(by["1:3"]["damage"], 150)
        self.assertEqual(by["1:3"]["hits"], 2)
        self.assertEqual(by["1:3"]["avg"], 75.0)
        self.assertEqual(by["1:3"]["monster"], "Rat")
        self.assertEqual(by["8:3"]["monster"], "Cepha")
        self.assertEqual(by["1:4"]["hits"], 0)
        self.assertEqual(by["1:3"]["pct"], 75.0)
        self.assertEqual(A.parts(mk(hs, ms), "quest", "h1")[0]["damage"], 50)

    def test_ko_table(self):
        rows = A.ko_table(sample(), "quest", LAB)
        self.assertEqual([r["id"] for r in rows], ["h1", "h0"])
        self.assertEqual(rows[0]["pct"], 66.7)

    def test_areas(self):
        rows = A.areas(sample(), "quest")
        by = {r["sec"]: r for r in rows}
        self.assertEqual(by[2]["damage"], 160)
        self.assertEqual(by[3]["damage"], 200)
        self.assertEqual(by[0]["hits"], 2)
        self.assertEqual(rows[0]["sec"], 3)

    def test_first_hit_and_kills(self):
        lg = sample()
        self.assertEqual(A.first_hit(lg), {"t": 10, "src": "h0"})
        self.assertEqual(A.first_hit(lg, "A#1")["t"], 10)
        self.assertIsNone(A.first_hit(lg, "nope"))
        kb = A.killing_blows(lg)
        self.assertEqual(kb, [{"m": "A#1", "name": "Rathalos", "src": "poison", "t": 30}])
        lg["monsters"]["A#1"]["death_t"] = None
        self.assertEqual(A.killing_blows(lg), [])


class Taken(unittest.TestCase):
    def test_quest(self):
        rows = {r["id"]: r for r in A.taken_table(sample(), "quest", LAB)}
        self.assertEqual(set(rows), {"h0", "h1", "h2"})
        r = rows["h0"]
        self.assertEqual((r["taken"], r["hits"], r["max_hit"], r["heal"], r["faints"]), (80, 2, 50, 40, 1))
        self.assertEqual(r["dtps"], 4.0)
        self.assertEqual(r["label"], "Hunter")
        self.assertEqual(rows["h1"]["taken"], 20)
        self.assertEqual(rows["h2"]["label"], "P3")
        self.assertEqual(rows["h2"]["taken"], 0)

    def test_monster_filter(self):
        rows = {r["id"]: r for r in A.taken_table(sample(), "m:A#1", LAB)}
        self.assertEqual(rows["h0"]["taken"], 30)
        self.assertEqual(rows["h0"]["heal"], 0)
        self.assertEqual(rows["h0"]["faints"], 1)

    def test_bad_events(self):
        lg = mk([hit(1)], taken=[None, {"t": 1, "h": "x", "d": -3}, {"t": 1, "h": 0}], faints=[None, {"t": 1}])
        A.taken_table(lg, "quest", {})
        A.carts(lg, {})

    def test_carts(self):
        c = A.carts(sample(), LAB)
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["label"], "Hunter")
        self.assertEqual(c[0]["monster"], "Rathalos")
        self.assertEqual(c[0]["t"], 18)
        self.assertEqual(c[0]["log"], [1])

    def test_activity(self):
        rows = {r["id"]: r for r in A.activity(sample(), "quest", LAB)}
        self.assertEqual(rows["h0"]["active_s"], 7.0)
        self.assertEqual(rows["h0"]["active_pct"], 35.0)
        self.assertEqual(rows["h0"]["drawn_pct"], 50.0)
        self.assertIsNone(rows["h1"]["drawn_pct"])
        self.assertEqual(rows["h2"]["active_s"], 0.0)

    def test_activity_gap_cap(self):
        lg = mk([hit(10), hit(100)])
        r = A.activity(lg, "quest", {})[0]
        self.assertEqual(r["active_s"], 7.0)


class Timeline(unittest.TestCase):
    def test_rage(self):
        m = mon(first_t=10, death_t=110, rage=[[20, 30], [50, 70], [100, None]])
        lg = mk([hit(10), hit(110)], {"A#1": m})
        r = A.rage_stats(lg, "A#1")
        self.assertEqual(r["count"], 3)
        self.assertEqual(r["durations"], [10.0, 20.0, 10.0])
        self.assertEqual(r["uptime_pct"], 40.0)
        self.assertEqual(r["mean_s"], 13.3)
        self.assertFalse(r["enraged_now"])
        m["death_t"] = None
        self.assertTrue(A.rage_stats(lg, "A#1")["enraged_now"])
        self.assertEqual(A.rage_stats(lg, "none")["uptime_pct"], 0.0)

    def test_rage_open_interval_closes_at_quest_end(self):
        m = mon(first_t=10, death_t=None, rage=[[20, 30], [50, None]])
        lg = mk([hit(10), hit(60)], {"A#1": m})
        lg["end"] = 110.0
        r = A.rage_stats(lg, "A#1")
        self.assertEqual(r["durations"], [10.0, 60.0])
        self.assertEqual(r["uptime_pct"], 70.0)

    def test_quest_dps_uses_tracker_combat_window(self):
        lg = mk([hit(10, dmg=100), hit(20, dmg=100)], {"A#1": mon(first_t=10, death_t=None)})
        self.assertEqual(A.damage_table(lg, "quest", {})["total"]["dps"], 20.0)
        lg["combat"] = [8.0, 28.0]
        t = A.damage_table(lg, "quest", {})
        self.assertEqual((t["total"]["dps"], t["combat_s"], t["rows"][0]["dps"]), (10.0, 20.0, 10.0))

    def test_timeline(self):
        m = mon(max_hp=200, first_t=1, death_t=9, rage=[[2, 4], [6, None]], hp=[[1, 200], [5, 100], [9, 0]])
        lg = mk(
            [
                hit(1, dmg=50),
                hit(2, "h1", dmg=30),
                hit(3, dmg=0),
                hit(5, dmg=20),
                hit(6, "poison", dmg=5),
                hit(7, m="other", dmg=77),
            ],
            {"A#1": m},
            faints=[{"t": 4, "index": 0}],
        )
        tl = A.timeline(lg, "A#1", LAB)
        self.assertEqual(tl["hp"], [[1, 100.0], [5, 50.0], [9, 0.0]])
        self.assertEqual(tl["rage"], [[2, 4], [6, 9]])
        self.assertEqual((tl["t0"], tl["t1"], tl["death_t"]), (1, 9, 9))
        self.assertEqual(tl["faints"], [4])
        self.assertEqual(tl["cum"]["h0"], [[1, 50], [5, 70]])
        self.assertEqual(tl["cum"]["h1"], [[2, 30]])
        self.assertEqual(tl["cum"]["poison"], [[6, 5]])

    def test_timeline_unknown(self):
        tl = A.timeline(mk([]), "zz", {})
        self.assertEqual(tl["cum"], {})
        self.assertIsNone(tl["death_t"])


class Compare(unittest.TestCase):
    def test_rows(self):
        rows = A.compare(sample(), "quest", "h0", "h1", LAB)
        d = {r[0]: r for r in rows}
        self.assertEqual(d["Damage"], ("Damage", 240, 200))
        self.assertEqual(d["Hits"], ("Hits", 3, 1))
        self.assertEqual(d["Max hit"], ("Max hit", 100, 200))
        self.assertEqual(d["Stun"], ("Stun", 5, 10))
        self.assertEqual(d["Taken"], ("Taken", 80, 20))
        self.assertEqual(d["Carts"], ("Carts", 1, 0))
        self.assertEqual(len(rows), 10)
        rows = A.compare(sample(), "quest", "h0", "ghost", LAB)
        self.assertEqual(rows[0][2], 0)


def rec(name, dmg, carts=0, label="You", local=True):
    hs = [hit(10, "h0", dmg=dmg), hit(30, "h0", dmg=0), hit(40, "h1", dmg=dmg // 2)]
    return {
        "log": mk(hs, {"A#1": mon(death_t=50)}, faints=[{"t": 20, "index": 0}] * carts),
        "sources": [
            {"id": "h0", "kind": "player", "label": label, "local": local, "name": name},
            {"id": "h1", "kind": "player", "label": "P2", "local": False, "name": None},
            {"id": "poison", "kind": "poison", "label": "Poison", "local": False},
        ],
    }


class Session(unittest.TestCase):
    def test_table(self):
        t = A.session_table(
            [rec("Hunter", 400, 1), rec("Hunter", 200), rec(None, 100, label="Bob", local=False), None, 5]
        )
        self.assertEqual(t["quests"], 3)
        rows = {r["label"]: r for r in t["rows"]}
        self.assertEqual(rows["Hunter"]["damage"], 600)
        self.assertEqual(rows["Hunter"]["quests"], 2)
        self.assertEqual(rows["Hunter"]["carts"], 1)
        self.assertTrue(rows["Hunter"]["local"])
        self.assertEqual(rows["Hunter"]["dps"], round((600 - 0) / 80.0, 2))
        self.assertEqual(rows["P2"]["quests"], 3)
        self.assertEqual(rows["Bob"]["damage"], 100)
        self.assertEqual(t["total"], sum(r["damage"] for r in t["rows"]))
        self.assertNotIn("Poison", rows)
        self.assertEqual(t["rows"][0]["label"], "Hunter")

    def test_empty(self):
        self.assertEqual(A.session_table([]), {"rows": [], "quests": 0, "total": 0})
        self.assertEqual(A.session_table(None)["quests"], 0)


def hist(i, dur, outcome="clear", sp=(1,), players=None, started=None):
    if players is None:
        players = [
            {"label": "P2", "local": False, "dps": 9, "pct": 50, "damage": 1},
            {"label": "Me", "local": True, "dps": 5.5, "pct": 40.0, "damage": 1},
        ]
    return {
        "id": i,
        "started": started or "2026-01-%02dT00:00:00" % i,
        "duration_s": dur,
        "outcome": outcome,
        "target_species": list(sp),
        "carts": 1,
        "players": players,
    }


class History(unittest.TestCase):
    def test_runs(self):
        h = [hist(3, 300), hist(1, 500), hist(2, 100, "fail"), hist(4, 50, sp=(9,)), "junk", None]
        r = A.species_runs(h, 1)
        self.assertEqual([x["id"] for x in r], [1, 2, 3])
        self.assertEqual(r[0]["my_dps"], 5.5)
        self.assertEqual(r[0]["my_pct"], 40.0)
        self.assertEqual(r[0]["carts"], 1)
        self.assertEqual(A.species_runs(None, 1), [])

    def test_my_fallbacks(self):
        ps = [{"label": "A", "dps": 1}, {"label": "You", "dps": 2}]
        h = [hist(1, 10, players=ps)]
        self.assertEqual(A.species_runs(h, 1)[0]["my_dps"], 2)
        h = [hist(1, 10, players=[{"label": "A", "dps": 1}])]
        self.assertEqual(A.species_runs(h, 1)[0]["my_dps"], 1)
        self.assertEqual(A.species_runs([hist(1, 10, players=[])], 1)[0]["my_dps"], 0)

    def test_best_delta(self):
        h = [hist(1, 500), hist(2, 100, "fail"), hist(3, 300)]
        self.assertEqual(A.best_delta(350, h, 1), {"best_s": 300, "delta_s": 50})
        self.assertEqual(A.best_delta(250, h, 1)["delta_s"], -50)
        self.assertIsNone(A.best_delta(10, h, 2))
        self.assertIsNone(A.best_delta(10, [hist(1, 5, "fail")], 1))
        self.assertIsNone(A.best_delta(None, None, 1))


def old_record():
    return {
        "id": "x",
        "outcome": "clear",
        "duration_s": 754.0,
        "carts": 1,
        "targets": ["Rathalos"],
        "sources": [
            {
                "id": "h0",
                "kind": "player",
                "label": "Hunter",
                "local": True,
                "weapon": "hammer",
                "name": "Hunter",
                "damage": 100,
            },
            {"id": "h1", "kind": "player", "label": "P2", "local": False, "weapon": None, "name": None},
        ],
        "monsters": [
            {"key": "k1", "species": 1, "name": "Rathalos", "large": True, "max_hp": 1000, "dead": True},
            {"key": "k2", "species": 2, "name": "Kelbi", "large": False, "max_hp": 50, "dead": False},
        ],
        "faints": [{"t": 33.0, "index": 1}],
        "hits": [
            {
                "t": 0.0,
                "source": "h0",
                "label": "Hunter",
                "monster": "Rathalos",
                "part": 1,
                "raw": 100,
                "dmg": 100,
                "motion": 0,
                "dtype": 0,
                "crit": 0,
                "ko": 0,
                "synced": False,
                "est": False,
                "weapon": "hammer",
                "pre": True,
            },
            {
                "t": 10.0,
                "source": "h0",
                "label": "Hunter",
                "monster": "Rathalos",
                "part": 2,
                "raw": 300,
                "dmg": 300,
                "motion": 52,
                "dtype": 1,
                "crit": 1,
                "ko": 4,
                "synced": False,
                "est": False,
                "weapon": "hammer",
                "pre": False,
            },
            {
                "t": 20.0,
                "source": "h1",
                "label": "P2",
                "monster": "Rathalos",
                "part": 2,
                "raw": 600,
                "dmg": 600,
                "motion": 7,
                "dtype": 1,
                "crit": 0,
                "ko": 0,
                "synced": True,
                "est": True,
                "weapon": None,
                "pre": False,
            },
            {
                "t": 21.0,
                "source": "poison",
                "label": "Poison",
                "monster": "",
                "part": 0,
                "raw": 1,
                "dmg": 1,
                "motion": 0,
                "dtype": 0,
                "crit": 0,
                "ko": 0,
                "synced": False,
                "est": False,
                "weapon": None,
                "pre": False,
            },
        ],
    }


class OldRecord(unittest.TestCase):
    def test_convert(self):
        r = old_record()
        lg = A.log_of(r)
        self.assertEqual(len(lg["hits"]), 4)
        h = lg["hits"][1]
        self.assertEqual(
            (h["src"], h["m"], h["mot"], h["dt"], h["syn"], h["pre"]), ("h0", "Rathalos", 52, 1, False, False)
        )
        self.assertEqual(lg["hits"][2]["syn"], True)
        self.assertIsNone(lg["hits"][3]["m"])
        self.assertEqual(lg["hits"][1]["hpb"], 900)
        self.assertEqual(lg["hits"][2]["hpb"], 600)
        m = lg["monsters"]["Rathalos"]
        self.assertEqual((m["first_t"], m["death_t"], m["max_hp"]), (10.0, 20.0, 1000))
        self.assertEqual(lg["faints"], [{"t": 33.0, "index": 1, "m": None, "log": []}])
        self.assertEqual(lg["hunters"]["0"]["weapon"], "hammer")
        self.assertEqual(lg["hunters"]["0"]["name"], "Hunter")
        self.assertIn("1", lg["hunters"])
        self.assertEqual(lg["taken"], [])
        self.assertNotIn("hits", {}.keys())

    def test_analyse_old(self):
        r = old_record()
        lg, lb = A.log_of(r), A.labels_of(r)
        t = A.damage_table(lg, "quest", lb)
        self.assertEqual(t["total"]["damage"], 1001)
        self.assertEqual(t["rows"][0]["label"], "P2")
        segs = [s["id"] for s in A.segments(lg)]
        self.assertIn("m:Rathalos", segs)
        self.assertIn("p:Rathalos:0", segs)
        self.assertEqual(len(A.carts(lg, lb)), 1)
        self.assertEqual(A.carts(lg, lb)[0]["label"], "P2")

    def test_new_passthrough(self):
        lg = mk([hit(1)])
        self.assertIs(A.log_of({"log": lg}), lg)
        self.assertEqual(A.log_of(None)["hits"], [])
        self.assertEqual(A.log_of({"hits": "bad", "monsters": 3, "faints": None})["hits"], [])

    def test_dup_names_merge(self):
        r = {
            "monsters": [{"name": "Rat", "max_hp": 100, "large": True}, {"name": "Rat", "max_hp": 100, "large": True}],
            "hits": [{"t": 1, "source": "h0", "monster": "Rat", "dmg": 150}],
        }
        lg = A.log_of(r)
        self.assertEqual(lg["monsters"]["Rat"]["max_hp"], 200)

    def test_labels(self):
        lb = A.labels_of(old_record())
        self.assertEqual(
            lb["h0"], {"label": "Hunter", "local": True, "kind": "player", "weapon": "hammer", "name": "Hunter"}
        )
        self.assertEqual(A.labels_of(None), {})
        lg = mk([], hunters={"0": {"name": "A", "local": True, "weapon": "gs"}, "3": {"name": None}})
        lb = A.labels_of({"sources": [{"id": "h1", "label": "Mel", "kind": "player"}, {"id": 5}, "x"], "log": lg})
        self.assertEqual(lb["h0"]["label"], "A")
        self.assertEqual(lb["h3"]["label"], "P4")
        self.assertEqual(lb["h1"]["label"], "Mel")
        self.assertNotIn(5, lb)

    def test_labels_weapon_from_log(self):
        lg = mk([], hunters={"0": {"weapon": "bow"}})
        lb = A.labels_of({"sources": [{"id": "h0", "label": "Me", "kind": "player", "local": True}], "log": lg})
        self.assertEqual(lb["h0"]["weapon"], "bow")


class Summary(unittest.TestCase):
    def snap(self):
        lg = sample()
        return {
            "quest": {"elapsed_s": 754, "carts": 1, "outcome": "clear"},
            "monsters": [{"name": "Rathalos", "large": True}],
            "sources": [
                {"id": "h0", "kind": "player", "label": "Hunter", "local": True, "weapon": "hammer"},
                {"id": "h1", "kind": "player", "label": "Mel", "local": False, "weapon": "lbg"},
                {"id": "poison", "kind": "poison", "label": "Poison"},
            ],
            "log": lg,
        }

    def test_damage(self):
        s = A.summary_text(self.snap())
        lines = s.split("\n")
        self.assertEqual(lines[0], "MHFU Rathalos (clear) 12:34, 1 cart")
        self.assertEqual(lines[1], "Search 0:10, fight 0:20")
        self.assertTrue(lines[2].startswith("1. Hunter [Hammer] ~240 (53.3%) ~9.5 DPS"), lines[2])
        self.assertTrue(lines[3].startswith("2. Mel [Light Bowgun] 200 (44.4%)"), lines[3])
        self.assertEqual(len(lines), 5)

    def test_other_modes(self):
        sn = self.snap()
        self.assertIn("taken", A.summary_text(sn, "quest", "taken"))
        self.assertIn("stun", A.summary_text(sn, "quest", "ko"))
        self.assertIn("part 1", A.summary_text(sn, "quest", "parts"))
        a = A.summary_text(sn, "quest", "attacks:h0")
        self.assertIn("Hunter attacks", a)
        self.assertIn("Overhead Smash", a)
        self.assertIn("~30", a)
        self.assertIn("Rathalos", A.summary_text(sn, "m:A#1", "damage").split("\n")[0])

    def test_record_and_old(self):
        s = A.summary_text(old_record())
        self.assertTrue(s.startswith("MHFU Rathalos (clear) 12:34, 1 cart"), s)
        self.assertIn("P2", s)

    def test_players_fallback_and_junk(self):
        s = A.summary_text(
            {
                "outcome": "fail",
                "duration_s": 3700,
                "targets": ["A", "B"],
                "players": [{"label": "X", "damage": 1500, "pct": 100, "dps": 2.5, "weapon": "gs"}],
            }
        )
        self.assertIn("A, B (fail) 1:01:40", s)
        self.assertIn("1. X [Great Sword] 1,500 (100.0%) 2.5 DPS", s)
        for bad in (None, {}, 5, {"log": 3}):
            self.assertTrue(A.summary_text(bad).startswith("MHFU"))
        self.assertTrue(A.summary_text(self.snap(), "zzz", "wat").startswith("MHFU"))


class Bench(unittest.TestCase):
    def test_fast(self):
        hs = [
            hit(
                i * 0.1,
                "h%d" % (i % 4),
                dmg=10 + i % 50,
                mot=i % 30,
                dt=i % 3,
                hpb=3000 - i,
                sec=i % 7,
                part=i % 12,
                ko=i % 3,
            )
            for i in range(3000)
        ]
        lg = mk(
            hs,
            {"A#1": mon(max_hp=3000, first_t=0, death_t=299, rage=[[1, 5]], hp=[[i, 3000 - i] for i in range(300)])},
            hunters={str(i): {} for i in range(4)},
            taken=[{"t": i, "h": i % 4, "kind": "hit", "d": -3, "m": "A#1"} for i in range(300)],
        )
        lb = {"h%d" % i: {"label": "P%d" % i} for i in range(4)}
        t = time.perf_counter()
        for _ in range(3):
            A.segments(lg)
            for sid in ("quest", "m:A#1", "p:A#1:1"):
                A.damage_table(lg, sid, lb)
                A.taken_table(lg, sid, lb)
                A.activity(lg, sid, lb)
                A.areas(lg, sid)
                A.parts(lg, sid)
                A.ko_table(lg, sid, lb)
            A.attacks(lg, "quest", "h0")
            A.timeline(lg, "A#1", lb)
            A.compare(lg, "quest", "h0", "h1", lb)
            A.killing_blows(lg)
            A.first_hit(lg)
        self.assertLess(time.perf_counter() - t, 3.0)


if __name__ == "__main__":
    unittest.main()
