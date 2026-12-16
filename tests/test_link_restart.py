import os
import tempfile
import threading
import time
import unittest

from mhfu_meter import addrs, questsync
from mhfu_meter import link as L
from mhfu_meter.config import Config, LinkConfig
from mhfu_meter.engine import Engine
from mhfu_meter.linksynth import Plan, views
from mhfu_meter.mem_replay import ReplayMemory
from mhfu_meter.model import HunterS, MonsterS, Sample
from mhfu_meter.ramsynth import synthesize
from mhfu_meter.store import Store
from mhfu_meter.tracker import Tracker, joined_mid_quest

QUIET = lambda m: None
FPS = addrs.FRAMES_PER_SEC


def _q(t, timer, hp=1000, wall=1.8e9):
    h = HunterS(
        index=0,
        ptr=0x09C80000,
        vtable=addrs.HUNTER_VTABLE,
        hp=100,
        state=0,
        section=92,
        weapon="gs",
        name="Hunter",
        drawn=1,
        max_hp=100,
    )
    m = MonsterS(
        ptr=0x09D00000,
        species=52,
        hp=hp,
        max_hp=1400,
        defmult=1.0,
        pending=[0] * 8,
        hit_flag=0,
        acc=[0, 0, 0, 0],
        node=None,
        owned=1,
        section=92,
    )
    return Sample(
        t=t,
        overlay=addrs.OVERLAY_QUEST,
        timer=timer,
        reward=2700,
        local=0,
        hunters=[h],
        monsters=[m],
        quest_state=1,
        penalty=900,
        wall=wall + t,
    )


def _lobby(t, wall=1.8e9):
    return Sample(t=t, overlay="lobby_task.ovl", wall=wall + t)


class TrackerPartialTests(unittest.TestCase):
    def _run(self, samples, detect=True, cut=False):
        tr = Tracker(Config())
        tr.detect_join = detect
        for s in samples:
            tr.feed(s)
        tr.set_offline("no_emulator", None, cut=cut)
        return tr.pop_finished()[0]

    def test_fresh_start_is_complete(self):
        rec = self._run([_lobby(0.0)] + [_q(1 + i, 90000 - i * FPS) for i in range(5)] + [_lobby(7.0)])
        self.assertNotIn("partial", rec)
        self.assertEqual(rec["span"]["timer0"], 90000)

    def test_joined_mid_quest(self):
        rec = self._run([_q(1 + i, 80000 - i * FPS, hp=900) for i in range(5)] + [_lobby(7.0)])
        self.assertEqual(rec["partial"], "start")
        rec = self._run([_q(1 + i, 90000 - i * FPS) for i in range(5)] + [_lobby(7.0)])
        self.assertNotIn("partial", rec)

    def test_plain_tracker_never_flags_a_join(self):
        rec = self._run([_q(1 + i, 80000 - i * FPS) for i in range(5)] + [_lobby(7.0)], detect=False)
        self.assertNotIn("partial", rec)

    def test_meter_closed_mid_quest(self):
        rec = self._run([_lobby(0.0)] + [_q(1 + i, 90000 - i * FPS) for i in range(5)], cut=True)
        self.assertEqual(rec["partial"], "end")
        self.assertEqual(rec["outcome"], "ended")
        rec = self._run([_q(1 + i, 70000 - i * FPS) for i in range(5)], cut=True)
        self.assertEqual(rec["partial"], "both")

    def test_emulator_closed_is_not_partial(self):
        rec = self._run([_lobby(0.0)] + [_q(1 + i, 90000 - i * FPS) for i in range(5)], cut=False)
        self.assertNotIn("partial", rec)

    def test_offline_then_back_mid_quest(self):
        tr = Tracker(Config())
        tr.detect_join = True
        tr.feed(_lobby(0.0))
        tr.set_offline("no_emulator", 0.5)
        for i in range(5):
            tr.feed(_q(1 + i, 80000 - i * FPS))
        tr.feed(_lobby(7.0))
        self.assertEqual(tr.pop_finished()[0]["partial"], "start")

    def test_join_heuristic(self):
        self.assertFalse(joined_mid_quest(90000))
        self.assertFalse(joined_mid_quest(90000 - 4 * FPS))
        self.assertFalse(joined_mid_quest(36000))
        self.assertTrue(joined_mid_quest(90000 - 6 * FPS))
        self.assertTrue(joined_mid_quest(88799))


def _key(wall0, wall1, timer0, timer1, names=("Hunter", "Partner"), mons=((52, 1400),)):
    return {
        "span": {"wall0": wall0, "wall1": wall1, "timer0": timer0, "timer1": timer1},
        "mons": [list(m) for m in mons],
        "names": list(names),
    }


class SameQuestTests(unittest.TestCase):
    W = 1.8e9

    def setUp(self):
        self.full = _key(self.W, self.W + 309, 90000, 90000 - 309 * FPS)

    def test_both_halves_match(self):
        head = _key(self.W + 2, self.W + 229, 90000, 90000 - 227 * FPS, names=("Partner", "Hunter"))
        tail = _key(self.W + 259, self.W + 309, 90000 - 259 * FPS, 90000 - 309 * FPS)
        for p in (head, tail):
            self.assertTrue(questsync.same_quest(p, self.full))
            self.assertTrue(questsync.same_quest(p, self.full, off=0.0))

    def test_clock_offset_between_pcs(self):
        tail = _key(self.W + 400, self.W + 480, 90000 - 220 * FPS, 90000 - 300 * FPS)
        self.assertFalse(questsync.same_quest(tail, self.full))
        self.assertTrue(questsync.same_quest(tail, self.full, off=180.0))

    def test_next_run_of_the_same_quest_is_another_quest(self):
        nxt = _key(self.W + 420, self.W + 500, 90000 - 30 * FPS, 90000 - 110 * FPS)
        self.assertFalse(questsync.same_quest(nxt, self.full))

    def test_other_party_or_monster(self):
        tail = _key(self.W + 300, self.W + 309, 90000 - 300 * FPS, 90000 - 309 * FPS)
        self.assertTrue(questsync.same_quest(tail, self.full))
        self.assertFalse(questsync.same_quest(dict(tail, names=["Someone"]), self.full))
        self.assertFalse(questsync.same_quest(dict(tail, mons=[[51, 7000]]), self.full))
        self.assertTrue(questsync.same_quest(dict(tail, mons=[]), self.full))

    def test_partial_range_outside(self):
        longer = _key(self.W, self.W + 400, 90000, 90000 - 400 * FPS)
        self.assertFalse(questsync.same_quest(longer, self.full))

    def test_clean_key_rejects_junk(self):
        self.assertIsNone(questsync.clean_key({"span": {"wall0": "x"}}))
        self.assertIsNone(questsync.clean_key([1, 2]))
        k = questsync.clean_key(dict(self.full, mons=[[52, 1400], "bad"], names=["Hunter", 3]))
        self.assertEqual(k["mons"], [[52, 1400]])
        self.assertEqual(k["names"], ["Hunter"])


class AdoptTests(unittest.TestCase):
    def test_local_flag_follows_this_meter(self):
        peer = {
            "id": "20261215-213850",
            "started": "2026-12-15T21:38:50",
            "partial": None,
            "meal": {"x": 1},
            "players": [{"name": "Hunter", "local": True}, {"name": "Partner", "local": False}],
            "sources": [{"id": "h1", "name": "Hunter", "local": True}, {"id": "h0", "name": "Partner", "local": False}],
            "log": {"hunters": {"1": {"name": "Hunter", "local": True}, "0": {"name": "Partner", "local": False}}},
            "link": {"merged": True, "exact": True, "peer": "Partner"},
        }
        parts = [{"id": "20261215-214455", "players": [{"name": "Partner", "local": True}], "meal": {"y": 2}}]
        rec = questsync.adopt(peer, parts, "", "Hunter")
        self.assertEqual([p["local"] for p in rec["players"]], [False, True])
        self.assertEqual([p["local"] for p in rec["sources"]], [False, True])
        self.assertTrue(rec["log"]["hunters"]["0"]["local"])
        self.assertEqual(rec["meal"], {"y": 2})
        self.assertEqual(rec["link"]["peer"], "Hunter")
        self.assertTrue(rec["link"]["from_peer"])
        self.assertEqual(rec["supersedes"], ["20261215-214455"])
        self.assertNotIn("partial", rec)
        self.assertEqual(rec["id"], "20261215-213850")
        self.assertTrue(peer["players"][0]["local"])
        rec = questsync.adopt(dict(peer, id="../../evil"), parts, "Partner", "Hunter")
        self.assertEqual(rec["id"], "20261215-214455")


class WireTests(unittest.TestCase):
    def test_record_messages_are_new_types_and_safe(self):
        self.assertEqual(L.PROTO, 1)
        self.assertGreater(min(L.T_RECORD, L.T_WANT), L.T_INFO)
        obj = {"wall": 1.0, "record": {"id": "x", "players": []}}
        self.assertEqual(L.unpack_json_z(L.pack_json_z(obj)), obj)
        self.assertIsNone(L.unpack_json_z(b"not deflate"))
        import zlib

        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        bomb = z.compress(b"[" + b" " * (L.MAX_RECORD_INFLATE + 10) + b"]") + z.flush()
        self.assertIsNone(L.unpack_json_z(bomb))
        self.assertFalse(questsync.valid_record({"id": "x", "players": [], "started": "s"}))


class _StubLink:
    connects = 1

    def __init__(self):
        self.sent = []

    def connected(self):
        return True

    def log(self, m):
        pass

    def status(self):
        return {"state": "on", "peer": "Hunter"}

    def send_want(self, keys, wall):
        self.sent.append(("want", keys))
        return True

    def send_record(self, rec, wall):
        self.sent.append(("record", rec["id"]))
        return True


class _Poller:
    status = "ok"

    def close(self):
        pass


def _rec(rid, wall0, wall1, timer0, timer1, partial=None, local="Partner"):
    r = {
        "id": rid,
        "started": "2026-12-15T21:38:50",
        "outcome": "clear",
        "captured": True,
        "duration_s": 1.0,
        "players": [{"name": n, "label": n, "local": n == local, "damage": 1} for n in ("Hunter", "Partner")],
        "monsters": [{"large": True, "species": 52, "max_hp": 1400}],
        "span": {"wall0": wall0, "wall1": wall1, "timer0": timer0, "timer1": timer1},
    }
    if partial:
        r["partial"] = partial
    return r


class EngineAdoptTests(unittest.TestCase):
    def test_partials_saved_before_and_after_the_complete_record_arrives(self):
        W = 1.8e9
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            cfg = Config()
            cfg.data_dir = d
            lk = _StubLink()
            eng = Engine(cfg, poller=_Poller(), link=lk, clock=lambda: 100.0)
            eng._wall_ref = (100.0, W + 400)
            eng.store.save(_rec("20261215-213852", W + 2, W + 230, 90000, 90000 - 228 * FPS, "end"))
            eng.store.pin("20261215-213852")
            eng.store.save(_rec("20261215-200000", W - 5000, W - 4800, 90000, 80000, "start"))
            full = _rec("20261215-213850", W, W + 309, 90000, 90000 - 309 * FPS, local="Hunter")
            eng._on_record({"wall": W + 398, "record": full})
            rows = eng.store.list(0)
            self.assertEqual(sorted(r["id"] for r in rows), ["20261215-200000", "20261215-213850"])
            tail = _rec("20261215-214410", W + 252, W + 311, 90000 - 250 * FPS, 90000 - 309 * FPS, "start")
            eng.tracker._finished.append(tail)
            eng._save_finished(force=True)
            rows = eng.store.list(0)
            self.assertEqual(sorted(r["id"] for r in rows), ["20261215-200000", "20261215-213850"])
            rec = eng.store.load("20261215-213850")
            self.assertEqual(rec["supersedes"], ["20261215-213852", "20261215-214410"])
            self.assertEqual({p["name"]: p["local"] for p in rec["players"]}, {"Hunter": False, "Partner": True})
            self.assertTrue(eng.store.is_pinned("20261215-213850"))
            self.assertEqual([r["id"] for r in eng.session()], ["20261215-213850"])
            lk.sent.clear()
            own = _rec("20261215-220000", W + 1000, W + 1300, 90000, 81000)
            eng.tracker._finished.append(own)
            eng._save_finished(force=True)
            self.assertEqual(lk.sent, [("record", "20261215-220000")])
            lk.sent.clear()
            k = questsync.quest_key(_rec("x", W + 1100, W + 1300, 87000, 81000, "start"))
            lk.connects = 2
            eng._on_want({"wall": W + 400, "keys": [k, "junk"]})
            self.assertEqual(lk.sent, [("record", "20261215-220000")])


PLAN = {"duration": 40.0, "owners": [(0.0, "A"), (8.0, "B"), (14.0, "A"), (30.0, "B")], "max_hp": 3000, "hz": 50.0}
CUT_S, GAP_S = 15.0, 9.0


def _engine(rec_dir, lc, data_dir):
    cfg = Config()
    cfg.data_dir = data_dir
    if lc is None:
        rm = ReplayMemory(rec_dir)
        from mhfu_meter.engine import Poller

        return Engine(cfg, poller=Poller(mem=rm, clock=rm.clock, wall_clock=rm.wall_clock), clock=rm.now), None, rm
    lnk = L.Link(lc, log=QUIET)
    lnk.flush_s = 0.01
    rm = ReplayMemory(rec_dir)
    eng = Engine(cfg, poller=L.wrap_poller(lnk, rm, time_fn=rm.clock, wall_fn=rm.wall_clock), link=lnk, clock=rm.now)
    lnk.name_fn = eng.local_name
    return eng, lnk, rm


def _drive(eng, rm, speed, start, until=None):
    while not rm.exhausted:
        eng.step()
        el = rm.now() - start[1]
        if until is not None and el >= until:
            return
        d = start[0] + el / speed - time.monotonic()
        if d > 0:
            time.sleep(d)


class RestartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mhfu_meter import merge

        cls._saved = (merge.MAX_WAIT_S, merge.PEER_LIVE_S)
        merge.MAX_WAIT_S = merge.PEER_LIVE_S = 12.0
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        d = cls.tmp.name
        plan = Plan(**PLAN)
        a, b, per, _hits = views(plan)
        cls.exp = {plan.names[i]: per[i] for i in range(2)}
        cls.plan = plan
        synthesize(a, os.path.join(d, "A"))
        synthesize(b, os.path.join(d, "B"))
        synthesize([s for s in b if s.t >= plan.t_b + CUT_S + GAP_S], os.path.join(d, "B2"))

    @classmethod
    def tearDownClass(cls):
        from mhfu_meter import merge

        merge.MAX_WAIT_S, merge.PEER_LIVE_S = cls._saved
        cls.tmp.cleanup()

    def _wait_connected(self, *links):
        for _ in range(500):
            if all(lk.connected() for lk in links):
                return
            time.sleep(0.01)
        self.fail("link did not connect: %s" % [lk.error for lk in links])

    def test_restart_mid_quest_ends_with_one_complete_record_on_both(self):
        d = tempfile.mkdtemp(dir=self.tmp.name)
        speed = 5.0
        la = LinkConfig(listen=True, port=0, bind="127.0.0.1", key="test", enabled=True)
        ea, lka, rma = _engine(os.path.join(self.tmp.name, "A"), la, os.path.join(d, "a"))
        lka.start()
        for _ in range(200):
            if lka.bound_port:
                break
            time.sleep(0.01)
        lb = LinkConfig(peer="127.0.0.1:%d" % lka.bound_port, key="test", enabled=True)
        eb, lkb, rmb = _engine(os.path.join(self.tmp.name, "B"), lb, os.path.join(d, "b"))
        lkb.start()
        self._wait_connected(lka, lkb)
        errors = []
        go = time.monotonic() + 0.2
        box = {}

        def run_a():
            try:
                _drive(ea, rma, speed, (go, self.plan.t_a))
                ea.finish()
            except Exception as e:
                errors.append(e)

        def run_b():
            try:
                _drive(eb, rmb, speed, (go, self.plan.t_b), until=CUT_S)
                eb.stop()
                eb2, lkb2, rmb2 = _engine(os.path.join(self.tmp.name, "B2"), lb, os.path.join(d, "b"))
                box["eb2"], box["lkb2"] = eb2, lkb2
                time.sleep(max(0.0, go + (CUT_S + GAP_S) / speed - time.monotonic()))
                lkb2.start()
                _drive(eb2, rmb2, speed, (go, self.plan.t_b))
                eb2.finish()
            except Exception as e:
                errors.append(e)

        ts = [threading.Thread(target=run_a), threading.Thread(target=run_b)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(120)
        eb2 = box.get("eb2")
        for _ in range(500):
            for e in (ea, eb2):
                with e._lock:
                    e._sync_step()
            rows = eb2.store.list(0)
            if len(rows) == 1 and not rows[0].get("partial"):
                break
            time.sleep(0.02)
        lka.stop()
        box["lkb2"].stop()
        self.assertEqual(errors, [])
        sa, sb = Store(os.path.join(d, "a")), Store(os.path.join(d, "b"))
        ra, rb = sa.list(0), sb.list(0)
        self.assertEqual(len(ra), 1, ra)
        self.assertEqual(len(rb), 1, rb)
        full_a, full_b = sa.load(ra[0]["id"]), sb.load(rb[0]["id"])
        self.assertNotIn("partial", full_a)
        self.assertNotIn("partial", full_b)
        self.assertTrue(full_a["link"]["merged"], full_a["link"])
        if full_a["link"]["exact"]:
            self.assertEqual({p["name"]: p["damage"] for p in full_a["players"]}, self.exp)
        self.assertEqual(full_b["id"], full_a["id"])
        self.assertTrue(full_b["link"]["from_peer"])
        self.assertEqual(len(full_b["supersedes"]), 2)
        for k in ("players", "sources"):
            self.assertEqual([{**x, "local": None} for x in full_a[k]], [{**x, "local": None} for x in full_b[k]])
        self.assertEqual(full_a["log"]["hits"], full_b["log"]["hits"])
        self.assertEqual(full_a["duration_s"], full_b["duration_s"])
        self.assertEqual({p["name"]: p["local"] for p in full_b["players"]}, {"Hunter": False, "Partner": True})
        self.assertEqual(len(os.listdir(os.path.join(d, "b", "trash"))), 2)
        sess = eb2.session()
        self.assertEqual([r["id"] for r in sess], [full_a["id"]])

    def test_without_link_the_reopened_meter_keeps_a_partial_record(self):
        d = tempfile.mkdtemp(dir=self.tmp.name)
        eb, _lk, rmb = _engine(os.path.join(self.tmp.name, "B2"), None, d)
        while not rmb.exhausted:
            eb.step()
        eb.finish()
        rows = eb.store.list(0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["partial"], "start")
        self.assertEqual([r.get("partial") for r in eb.session()], ["start"])
        try:
            from mhfu_meter.ui.core import MeterCore as Core
        except ImportError:
            return
        core = Core.__new__(Core)
        core.engine, core.state = eb, {}
        core.refresh_session()
        self.assertEqual(core.state["session"], [])
        from mhfu_meter import analysis as A

        self.assertEqual(A.outcome_word(rows[0]), ("partial", "PARTIAL"))


if __name__ == "__main__":
    unittest.main()
