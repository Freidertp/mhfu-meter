import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from mhfu_meter.config import Config, load_config
from mhfu_meter.mem import same_file
from mhfu_meter.model import HunterS, NodeS, Sample
from mhfu_meter.store import Store
from mhfu_meter.tracker import Tracker
from tests.support.builders import PTR, VT, hunters, mon, smp, src
from tests.support.capture_adapter import samples
from tests.support.data import CAPTURES, HAVE_CAP, HITLOG_CAPTURE


@unittest.skipUnless(HAVE_CAP, "local capture data not present")
class Replay(unittest.TestCase):
    def test_cephadrome(self):
        tr = Tracker(Config())
        for s in samples(HITLOG_CAPTURE):
            tr.feed(s)
        snap = tr.snapshot()
        p0, p1 = src(snap, "h0"), src(snap, "h1")
        self.assertLessEqual(abs(p0["damage"] - 686), 5)
        self.assertLessEqual(abs(p1["damage"] - 979), 5)
        self.assertEqual((p0["hits"], p1["hits"]), (35, 48))
        self.assertEqual((p0["max_hit"], p1["max_hit"]), (51, 96))
        self.assertEqual(sum(s["damage"] for s in snap["sources"]), 1679)
        self.assertEqual(snap["quest"]["carts"], 1)
        self.assertTrue(snap["monsters"][0]["dead"])
        self.assertIsNone(src(snap, "other"))
        self.assertIsNone(src(snap, "poison"))
        self.assertGreater(src(snap, "monster")["damage"], 0)
        self.assertEqual(p0["label"], "You")


class Attribution(unittest.TestCase):
    def run_tracker(self, seq, cfg=None):
        tr = Tracker(cfg or Config())
        for s in seq:
            tr.feed(s)
        return tr

    def test_basic_hit_and_hp_match(self):
        tr = self.run_tracker(
            [
                smp(1, [mon()]),
                smp(2, [mon(acc=(100, 0, 0, 0), pend=[0, 100, 0, 0, 0, 0, 0, 0])]),
                smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0))]),
            ]
        )
        s = tr.snapshot()
        self.assertEqual(src(s, "h0")["damage"], 95)
        self.assertEqual(s["totals"]["damage"], 95)
        self.assertEqual(s["hits"][0]["part"], 1)

    def test_slot_reuse_by_other_species(self):
        tr = self.run_tracker(
            [
                smp(1, [mon()]),
                smp(2, [mon(acc=(100, 0, 0, 0), pend=[100, 0, 0, 0, 0, 0, 0, 0])]),
                smp(2.03, [mon(hp=905, acc=(100, 0, 0, 0))]),
                smp(3, [mon(hp=50, max_hp=50, species=13, acc=(500, 0, 0, 0))]),
                smp(4, [mon(hp=2000, max_hp=2000, species=11)]),
                smp(5, [mon(hp=2000, max_hp=2000, species=11, acc=(40, 0, 0, 0), pend=[40, 0, 0, 0, 0, 0, 0, 0])]),
                smp(5.03, [mon(hp=1962, max_hp=2000, species=11, acc=(40, 0, 0, 0))]),
            ]
        )
        s = tr.snapshot()
        names = [m["name"] for m in s["monsters"]]
        self.assertEqual(names, ["Cephadrome", "Rathalos"])
        self.assertEqual(s["monsters"][1]["key"], PTR.__format__("08x") + "#3")
        self.assertEqual(src(s, "h0")["damage"], 95 + 38)

    def test_acc_wrap_and_reset(self):
        hit = lambda acc: mon(hp=1000, acc=acc, pend=[10, 0, 0, 0, 0, 0, 0, 0])
        tr = self.run_tracker(
            [
                smp(1, [mon(acc=(0xFFF0, 0, 0, 0))]),
                smp(2, [hit((0x0005, 0, 0, 0))]),
            ]
        )
        s = tr.snapshot()
        self.assertEqual(src(s, "h0")["hits"], 1)
        self.assertEqual(src(s, "h0")["damage"], 4)

    def test_acc_normal_increment_near_wrap(self):
        tr = self.run_tracker(
            [smp(1, [mon(acc=(0x7FF0, 0, 0, 0))]), smp(2, [mon(acc=(0x7FFA, 0, 0, 0), pend=[10, 0, 0, 0, 0, 0, 0, 0])])]
        )
        s = tr.snapshot()
        self.assertEqual(src(s, "h0")["hits"], 1)

    def test_overkill_cap(self):
        tr = self.run_tracker(
            [
                smp(1, [mon(hp=40, max_hp=1000)]),
                smp(2, [mon(hp=40, max_hp=1000, acc=(500, 0, 0, 0), pend=[500, 0, 0, 0, 0, 0, 0, 0])]),
                smp(2.03, [mon(hp=0, max_hp=1000, acc=(500, 0, 0, 0))]),
            ]
        )
        s = tr.snapshot()
        self.assertEqual(src(s, "h0")["damage"], 40)
        self.assertEqual(s["totals"]["damage"], 40)
        self.assertTrue(s["monsters"][0]["dead"])

    def test_poison_only_loss(self):
        tr = self.run_tracker(
            [smp(1, [mon(status=4)]), smp(2, [mon(hp=996, status=4)]), smp(3, [mon(hp=990, status=4)])]
        )
        s = tr.snapshot()
        self.assertEqual(src(s, "poison")["damage"], 10)
        self.assertIsNone(src(s, "other"))
        self.assertIsNone(src(s, "h0"))

    def test_unexplained_loss_is_other(self):
        tr = self.run_tracker([smp(1, [mon()], hs=hunters(1)), smp(2, [mon(hp=990)], hs=hunters(1))])
        self.assertEqual(src(tr.snapshot(), "other")["damage"], 10)

    def test_monster_hit(self):
        node = NodeS(owner_ptr=0x090D4840, owner_class=1, owner_hunter_index=2, motion=0, dtype=1, crit_bits=0, ko=0)
        tr = self.run_tracker(
            [smp(1, [mon()]), smp(2, [mon(pend=[5, 0, 0, 0, 0, 0, 0, 0], node=node)]), smp(2.03, [mon(hp=995)])]
        )
        self.assertEqual(src(tr.snapshot(), "monster")["damage"], 5)

    def test_small_monsters_ignored_unless_configured(self):
        seq = [
            smp(1, [mon(species=13, max_hp=50, hp=50)]),
            smp(2, [mon(species=13, max_hp=50, hp=50, acc=(30, 0, 0, 0), pend=[30, 0, 0, 0, 0, 0, 0, 0])]),
            smp(2.03, [mon(species=13, max_hp=50, hp=22, acc=(30, 0, 0, 0))]),
        ]
        self.assertEqual(self.run_tracker(seq).snapshot()["sources"], [])
        cfg = Config(include_small=True)
        s = self.run_tracker(seq, cfg).snapshot()
        self.assertEqual(src(s, "h0")["damage"], 28)
        self.assertEqual(s["monsters"][0]["name"], "Genprey")

    def test_start_mid_quest_seeds_pre_hits(self):
        tr = self.run_tracker([smp(1, [mon(hp=500, acc=(300, 200, 0, 0))])])
        s = tr.snapshot()
        self.assertEqual(s["status"], "quest")
        self.assertEqual(src(s, "h0")["damage"], 285)
        self.assertEqual(src(s, "h1")["damage"], 190)
        self.assertEqual(src(s, "h0")["hits"], 0)
        self.assertAlmostEqual(src(s, "h0")["pct"] + src(s, "h1")["pct"], 100, delta=0.2)
        self.assertEqual(s["hits"], [])

    def test_faint_carts_and_labels(self):
        hs = hunters()
        tr = Tracker(Config(names={"you": "Me", "p2": "Bob", "p3": "P3", "p4": "P4"}))
        tr.feed(smp(1, [mon()], hs=hs))
        hs2 = hunters()
        hs2[1].hp, hs2[1].state = 0, 3
        tr.feed(smp(2, [mon(acc=(0, 10, 0, 0), pend=[10, 0, 0, 0, 0, 0, 0, 0])], hs=hs2))
        tr.feed(smp(3, [mon(hp=990, acc=(0, 10, 0, 0))], hs=[]))
        s = tr.snapshot()
        self.assertEqual(s["status"], "quest")
        self.assertEqual(s["quest"]["carts"], 1)
        self.assertEqual(src(s, "h1")["label"], "Bob")


class ComradeCarts(unittest.TestCase):
    def test_felyne_faint_is_not_a_cart(self):
        hs = [*hunters(1), HunterS(index=1, ptr=151754112, vtable=VT + 256, hp=100, state=0, section=0)]
        tr = Tracker(Config())
        tr.feed(smp(1, [mon()], hs=hs))
        hs2 = [*hunters(1), HunterS(index=1, ptr=151754112, vtable=VT + 256, hp=0, state=3, section=0)]
        tr.feed(smp(2, [mon()], hs=hs2))
        self.assertEqual(tr.snapshot()["quest"]["carts"], 0)
        hs3 = hunters(1, hp=0, state=3) + hs2[1:]
        tr.feed(smp(3, [mon()], hs=hs3))
        self.assertEqual(tr.snapshot()["quest"]["carts"], 1)


class RemoteAndRaces(unittest.TestCase):
    def drops(self, hs, msec, hp_to=900, owned=0):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon(owned=owned, section=msec)], hs=hs))
        tr.feed(smp(2, [mon(owned=owned, section=msec, hp=hp_to)], hs=hs))
        return tr.snapshot()

    def test_remote_drop_two_players_goes_to_partner_synced(self):
        s = self.drops(hunters(2, sections=[1, 2]), 2)
        h1 = src(s, "h1")
        self.assertEqual((h1["damage"], h1["hits"], h1["max_hit"]), (100, 1, 0))
        self.assertTrue(s["hits"][0]["synced"])
        self.assertIsNone(src(s, "other"))

    def test_remote_three_players_goes_to_others(self):
        s = self.drops(hunters(3, sections=[1, 2, 2]), 2)
        self.assertEqual(src(s, "remote")["label"], "Others")
        self.assertEqual(src(s, "remote")["kind"], "remote")

    def test_same_area_two_players_still_synced(self):
        self.assertEqual(src(self.drops(hunters(2, sections=[2, 2]), 2), "h1")["damage"], 100)
        self.assertEqual(src(self.drops(hunters(2), 0), "h1")["damage"], 100)

    def test_solo_other_and_poison(self):
        self.assertEqual(src(self.drops(hunters(1), 0), "other")["damage"], 100)
        self.assertEqual(src(self.drops(hunters(2), 0, owned=1), "other")["damage"], 100)
        tr = Tracker(Config())
        hs = hunters(2)
        tr.feed(smp(1, [mon(owned=0, status=4)], hs=hs))
        tr.feed(smp(2, [mon(owned=0, status=4, hp=990)], hs=hs))
        self.assertEqual(src(tr.snapshot(), "poison")["damage"], 10)

    @unittest.skipUnless(HAVE_CAP, "local capture data not present")
    def test_recorded_remote_sync(self):
        path = os.path.join(CAPTURES, "live-congalala-remote-sync.jsonl")
        tr = Tracker(Config())
        with open(path) as f:
            for l in f:
                if '"offline"' not in l:
                    smp_ = Sample.from_dict(json.loads(l))
                    for m in smp_.monsters:
                        if m.acc == [304, 182, 0, 0]:
                            m.owned = 0
                    tr.feed(smp_)
        snap = tr.snapshot()
        self.assertEqual(sum(h["dmg"] for h in snap["hits"] if h["synced"]), 214)
        self.assertIsNone(src(snap, "other"))
        self.assertFalse(any(h["est"] for h in snap["hits"]))

    @unittest.skipUnless(HAVE_CAP, "local capture data not present")
    def test_recorded_full_quest_fail(self):
        from mhfu_meter.__main__ import replay_file

        snap = replay_file(os.path.join(CAPTURES, "live-blangonga-2p-fail.jsonl"), Config())
        self.assertEqual(snap["status"], "ended")
        self.assertEqual((snap["quest"]["outcome"], snap["quest"]["carts"]), ("fail", 3))
        mon = snap["monsters"][0]
        self.assertEqual((mon["name"], mon["hp"], mon["max_hp"]), ("Blangonga", 1923, 3080))
        self.assertEqual({x["id"]: x["damage"] for x in snap["sources"]}, {"h0": 963, "h1": 184, "monster": 10})
        self.assertEqual(snap["totals"]["damage"], mon["max_hp"] - mon["hp"])
        self.assertEqual((src(snap, "h0")["hits"], src(snap, "h1")["hits"]), (82, 11))
        self.assertEqual(snap["totals"]["est_damage"], 0)

    def node(self, hidx, ptr, motion=52):
        return NodeS(
            owner_ptr=1, owner_class=0, owner_hunter_index=hidx, motion=motion, dtype=1, crit_bits=0, ko=0, ptr=ptr
        )

    def remote_run(self, nodes, x, exact_first=None, n_players=2):
        tr = Tracker(Config())
        hs = hunters(n_players)
        t = 1
        tr.feed(smp(t, [mon(owned=1)], hs=hs))
        if exact_first:
            acc = [0, 0, 0, 0]
            hp = 1000
            for hi, raw, mot in exact_first:
                acc[hi] += raw
                t += 1
                tr.feed(smp(t, [mon(acc=acc, pend=[raw, 0, 0, 0, 0, 0, 0, 0], node=self.node(hi, 7, mot))], hs=hs))
                hp -= int(raw * 0.95)
                t += 0.03
                tr.feed(smp(t, [mon(acc=acc, hp=hp)], hs=hs))
            base_acc, base_hp = acc, hp
        else:
            base_acc, base_hp = [0, 0, 0, 0], 1000
        t += 1
        tr.feed(smp(t, [mon(owned=0, acc=base_acc, hp=base_hp)], hs=hs))
        for hi, ptr, mot in nodes:
            t += 0.03
            tr.feed(smp(t, [mon(owned=0, acc=base_acc, hp=base_hp, node=self.node(hi, ptr, mot))], hs=hs))
            t += 0.03
            tr.feed(smp(t, [mon(owned=0, acc=base_acc, hp=base_hp)], hs=hs))
        t += 0.03
        tr.feed(smp(t, [mon(owned=0, acc=base_acc, hp=base_hp - x)], hs=hs))
        return tr.snapshot()

    def test_owned0_split_by_events(self):
        s = self.remote_run([(0, 10, 50), (1, 11, 25)], 90)
        self.assertEqual((src(s, "h0")["damage"], src(s, "h1")["damage"]), (60, 30))
        self.assertTrue(all(h["synced"] and h["est"] for h in s["hits"]))
        self.assertEqual(s["totals"]["est_damage"], 90)
        self.assertEqual(src(s, "h0")["est_damage"], 60)
        self.assertEqual(s["quest"]["owned"], False)

    def test_owned0_single_hunter_not_estimated(self):
        s = self.remote_run([(1, 10, 52), (1, 11, 52)], 81)
        self.assertEqual(src(s, "h1")["damage"], 81)
        self.assertIsNone(src(s, "h0"))
        self.assertFalse(s["hits"][-1]["est"])
        self.assertTrue(s["hits"][-1]["synced"])

    def test_owned0_no_events(self):
        self.assertEqual(src(self.remote_run([], 40), "h1")["damage"], 40)
        self.assertEqual(src(self.remote_run([], 40, n_players=3), "remote")["damage"], 40)

    def test_same_node_pointer_is_one_event_and_events_consumed(self):
        s = self.remote_run([(0, 10, 50), (0, 10, 50)], 40)
        self.assertEqual(src(s, "h0")["damage"], 40)

    def test_calibration_changes_split(self):
        s = self.remote_run([(0, 10, 50), (1, 11, 50)], 100, exact_first=[(0, 100, 50), (1, 25, 50)])
        self.assertEqual((src(s, "h0")["damage"] - 95, src(s, "h1")["damage"] - 23), (80, 20))

    def test_pending_before_acc_cancels(self):
        pend = [10, 0, 0, 0, 0, 0, 0, 0]
        tr = Tracker(Config())
        tr.feed(smp(1, [mon()]))
        tr.feed(smp(2, [mon(pend=pend)]))
        tr.feed(smp(2.004, [mon(pend=pend, acc=(10, 0, 0, 0))]))
        tr.feed(smp(2.03, [mon(hp=991, acc=(10, 0, 0, 0))]))
        tr.feed(smp(3, [mon(hp=990, acc=(10, 0, 0, 0))]))
        s = tr.snapshot()
        self.assertEqual(src(s, "h0")["damage"], 9)
        self.assertIsNone(src(s, "monster"))
        self.assertEqual(src(s, "other")["damage"], 1)

    def test_carts_seed_from_penalty(self):
        tr = Tracker(Config())
        tr.feed(
            smp(1, [mon()], penalty=1400).__class__(**{**smp(1, [mon()]).__dict__, "penalty": 1400, "reward": 2800})
        )
        self.assertEqual(tr.snapshot()["quest"]["carts"], 1)
        hs = hunters()
        hs[1].hp = 0
        tr.feed(smp(2, [mon()], hs=hs))
        self.assertEqual(tr.snapshot()["quest"]["carts"], 2)
        tr2 = Tracker(Config())
        tr2.feed(smp(1, [mon()]))
        self.assertEqual(tr2.snapshot()["quest"]["carts"], 0)

    def test_outcome_order_fail_beats_clear(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon(hp=0)]))
        for t in (2, 3, 4):
            h = hunters()
            h[0].hp = 0
            tr.feed(smp(t, [mon(hp=0)], hs=h))
            tr.feed(smp(t + 0.5, [mon(hp=0)], hs=hunters()))
        tr.feed(smp(9, [], overlay="lobby_task.ovl", hs=[]))
        self.assertEqual(tr.snapshot()["quest"]["outcome"], "fail")

    def test_same_file_detects_replaced_ram_file(self):
        d = tempfile.mkdtemp()
        try:
            a, b = os.path.join(d, "a"), os.path.join(d, "b")
            for n in (a, b):
                with open(n, "w") as f:
                    f.write("x")
            fd = os.open(a, os.O_RDONLY)
            try:
                self.assertTrue(same_file(a, fd))
                self.assertFalse(same_file(b, fd))
                self.assertFalse(same_file(os.path.join(d, "missing"), fd))
            finally:
                os.close(fd)
        finally:
            shutil.rmtree(d)


class Lifecycle(unittest.TestCase):
    def test_quest_end_saves_record(self):
        d = tempfile.mkdtemp()
        try:
            tr = Tracker(Config())
            tr.feed(smp(1, [mon(hp=30, max_hp=30)], timer=90000))
            tr.feed(smp(2, [mon(hp=30, max_hp=30, acc=(40, 0, 0, 0), pend=[40, 0, 0, 0, 0, 0, 0, 0])], timer=89900))
            tr.feed(smp(2.03, [mon(hp=0, max_hp=30, acc=(40, 0, 0, 0))], timer=89899))
            self.assertEqual(tr.pop_finished(), [])
            tr.feed(smp(10, [], overlay="lobby_task.ovl", timer=0, hs=[]))
            snap = tr.snapshot()
            self.assertEqual(snap["status"], "ended")
            self.assertEqual(snap["quest"]["outcome"], "clear")
            recs = tr.pop_finished()
            self.assertEqual(len(recs), 1)
            store = Store(d)
            rid = store.save(recs[0])
            self.assertEqual(store.load(rid)["total_damage"], 30)
            self.assertEqual(store.list()[0]["targets"], ["Cephadrome"])
            tr.set_history(store.list())
            tr.feed(smp(20, [mon()], timer=90000))
            self.assertIsNone(tr.snapshot()["quest"]["outcome"])
            self.assertEqual(tr.snapshot()["compare"]["runs"], 1)
        finally:
            shutil.rmtree(d)

    def test_compare_ignores_partial_records(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon(hp=30, max_hp=30)], timer=90000))
        species = tr._targets(tr._cur())[0].species
        full = {"outcome": "clear", "target_species": [species], "duration_s": 300.0}
        quick = {"outcome": "clear", "target_species": [species], "duration_s": 5.0, "partial": "end"}
        tr.set_history([quick, full])
        self.assertEqual(tr.snapshot()["compare"], {"best_time_s": 300.0, "last_time_s": 300.0, "runs": 1})
        tr.set_history([quick])
        self.assertIsNone(tr.snapshot()["compare"])

    def test_emulator_loss_ends_quest(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon()]))
        tr.set_offline("no_emulator", 2)
        self.assertEqual(tr.snapshot()["status"], "no_emulator")
        self.assertEqual(len(tr.pop_finished()), 1)

    def test_outcome_fail_and_state_clear(self):
        tr = Tracker(Config())
        hs = hunters()
        tr.feed(smp(1, [mon()], hs=hs))
        for _i, t in enumerate((2, 3, 4)):
            h = hunters()
            h[0].hp = 0
            tr.feed(smp(t, [mon()], hs=h))
            tr.feed(smp(t + 0.5, [mon()], hs=hunters()))
        tr.feed(smp(9, [], overlay="lobby_task.ovl", hs=[]))
        self.assertEqual(tr.snapshot()["quest"]["outcome"], "fail")
        tr2 = Tracker(Config())
        tr2.feed(smp(1, [mon()], quest_state=1))
        tr2.feed(smp(2, [mon()], quest_state=2))
        tr2.feed(smp(3, [], overlay="lobby_task.ovl"))
        self.assertEqual(tr2.snapshot()["quest"]["outcome"], "clear")

    def test_three_carts_fail_even_with_abandon_byte(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [mon()], hs=hunters()))
        for t in (2, 3, 4):
            h = hunters()
            h[0].hp = 0
            tr.feed(smp(t, [mon()], hs=h, quest_end=7))
            tr.feed(smp(t + 0.5, [mon()], hs=hunters(), quest_end=7))
        tr.feed(smp(9, [], overlay="lobby_task.ovl", hs=[], quest_end=7))
        self.assertEqual(tr.snapshot()["quest"]["outcome"], "fail")
        tr2 = Tracker(Config())
        tr2.feed(smp(1, [mon()], hs=hunters()))
        tr2.feed(smp(2, [mon()], hs=hunters(), quest_end=7))
        tr2.feed(smp(3, [], overlay="lobby_task.ovl", hs=[], quest_end=7))
        self.assertEqual(tr2.snapshot()["quest"]["outcome"], "abandoned")

    def test_old_recording_defaults_to_owned(self):
        d = smp(1, [mon()]).to_dict()
        for m in d["monsters"]:
            m.pop("owned")
            m.pop("section")
        self.assertEqual(Sample.from_dict(d).monsters[0].owned, 1)

    def test_sample_roundtrip(self):
        node = NodeS(1, 0, 1, 52, 1, 0x80, 10)
        s = smp(1.5, [mon(node=node)], quest_state=1)
        s2 = Sample.from_dict(json.loads(json.dumps(s.to_dict())))
        self.assertEqual(s2, s)


class StoreTests(unittest.TestCase):
    def test_history_skips_corrupt(self):
        d = tempfile.mkdtemp()
        try:
            st = Store(d)
            st.save({"id": "20260101-000001", "outcome": "clear", "total_damage": 1})
            st.save({"id": "20260101-000003", "outcome": "ended", "total_damage": 3})
            q = os.path.join(d, "quests")
            Path(os.path.join(q, "20260101-000002.json")).write_text("{not json")
            Path(os.path.join(q, "20260101-000004.json")).write_bytes(b"\xff\xfe\x00")
            Path(os.path.join(q, "20260101-000005.json")).write_text("[1,2]")
            Path(os.path.join(q, "junk.txt")).write_text("x")
            ids = [r["id"] for r in st.list()]
            self.assertEqual(ids, ["20260101-000003", "20260101-000001"])
            self.assertIsNone(st.load("../etc/passwd"))
            self.assertIsNone(st.load("nope"))
        finally:
            shutil.rmtree(d)

    def test_missing_dir_and_duplicate_ids(self):
        d = tempfile.mkdtemp()
        try:
            st = Store(os.path.join(d, "none"))
            self.assertEqual(st.list(), [])
            a = st.save({"id": "x1"})
            b = st.save({"id": "x1"})
            self.assertNotEqual(a, b)
            self.assertFalse([n for n in os.listdir(st.dir) if n.startswith(".tmp")])
        finally:
            shutil.rmtree(d)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_bad_values(self):
        d = tempfile.mkdtemp()
        try:
            self.assertEqual(load_config(os.path.join(d, "missing.toml")).poll_hz, 250)
            p = os.path.join(d, "c.toml")
            Path(p).write_text(
                '[meter]\npoll_hz = "fast"\ninclude_small = true\nmax_hits = 10\n'
                '[names]\nyou = "Hunter"\np2 = 5\n[ui]\nx = 1\n'
            )
            c = load_config(p)
            self.assertEqual((c.poll_hz, c.include_small, c.max_hits), (250, True, 10))
            self.assertEqual((c.names["you"], c.names["p2"]), ("Hunter", "P2"))
            Path(p).write_text("[[[broken")
            self.assertEqual(load_config(p).max_hits, 50)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()


class VisibilityTests(unittest.TestCase):
    def snap(self, status, large=True):
        return {"status": status, "monsters": [{"large": large}] if large is not None else []}

    def test_state_machine(self):
        from mhfu_meter.visibility import Visibility

        v = Visibility(30)
        self.assertFalse(v.update(self.snap("village", None), 0))
        self.assertFalse(v.update(self.snap("quest", None), 1))
        self.assertFalse(v.update(self.snap("quest", False), 2))
        self.assertTrue(v.update(self.snap("quest", True), 3))
        self.assertTrue(v.update(self.snap("quest", None), 4))
        self.assertTrue(v.update(self.snap("ended", True), 10))
        self.assertTrue(v.update(self.snap("village", None), 39.9))
        self.assertFalse(v.update(self.snap("village", None), 40))
        self.assertTrue(v.update(self.snap("quest", True), 50))
        self.assertFalse(v.update(self.snap("no_emulator", None), 60))
        self.assertTrue(v.update(self.snap("quest", True), 80))
        self.assertTrue(v.update(self.snap("ended", None), 81))
        self.assertTrue(v.update(self.snap("quest", True), 90))


class IdleHistoryVisibilityTests(unittest.TestCase):
    def test_idle_history(self):
        from mhfu_meter.visibility import Visibility

        has = [True]
        v = Visibility(30, True, lambda: has[0])
        boss = {"status": "quest", "monsters": [{"large": True}]}
        self.assertTrue(v.update({"status": "village"}, 0))
        self.assertEqual(v.mode, "history")
        self.assertFalse(v.update({"status": "quest", "monsters": []}, 1))
        self.assertTrue(v.update(boss, 2))
        self.assertEqual(v.mode, "live")
        self.assertEqual(v.update({"status": "village"}, 10), True)
        self.assertEqual(v.mode, "live")
        v.update({"status": "village"}, 41)
        self.assertEqual(v.mode, "history")
        self.assertFalse(v.update({"status": "no_emulator"}, 50))
        has[0] = False
        self.assertFalse(Visibility(30, True, lambda: has[0]).update({"status": "village"}, 0))
        self.assertFalse(Visibility(30).update({"status": "village"}, 0))

    def test_count_ignores_sidecar(self):
        import tempfile

        from mhfu_meter.store import Store

        d = tempfile.mkdtemp()
        s = Store(d)
        Path(d, "quest-meta.json").write_text("{}")
        self.assertEqual(s.count(), 0)
