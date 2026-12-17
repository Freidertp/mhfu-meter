import os
import random
import socket
import tempfile
import threading
import time
import unittest

from mhfu_meter import link as L
from mhfu_meter.config import Config, LinkConfig
from mhfu_meter.engine import Engine
from mhfu_meter.linksynth import LOBBY, Plan, views_n
from mhfu_meter.mem_replay import ReplayMemory
from mhfu_meter.merge import check_record
from mhfu_meter.model import Sample
from mhfu_meter.ramsynth import synthesize
from tests.support import link_v18 as OLD
from tests.support import link_v20 as V20

KEY = "multi-test"
BASE = {"duration": 27.0, "hz": 50.0, "max_hp": 3000, "defmult": 0.9375, "first_hit": 3.0}
SPEED = 10.0
SKEW_S = 0.3
GATE_S = 30.0


class OldMeterLink(OLD.Link):
    def drain(self):
        return [("old", gen, s, st) for gen, s, st in super().drain()]

    def sources(self):
        return {"old": self.peer_name} if self.connected() else {}


def synth_party(root, tag, plan):
    views, per, _hits = views_n(plan)
    dirs = []
    for i, v in enumerate(views):
        d = os.path.join(root, f"{tag}{i}")
        synthesize(v, d)
        dirs.append(d)
    return dirs, dict(zip(plan.names, per, strict=True))


def synth_lobby(root, tag, duration, hz=50.0, wall=1.8e9, t0=5000.0):
    n = int(duration * hz)
    d = os.path.join(root, tag)
    synthesize([Sample(t=t0 + k / hz, overlay=LOBBY, wall=wall + k / hz) for k in range(n)], d)
    return d


class SeenMixin:
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.seen = {}
        self.allow = threading.Event()
        self.allow.set()

    def _try_handshake(self, sock, role, addr):
        if role == b"D" and not self.allow.is_set():
            sock.close()
            self.allow.wait()
            sock = socket.create_connection(addr[:2], timeout=L.HANDSHAKE_S)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return super()._try_handshake(sock, role, addr)

    def _peer_sample(self, holder, s, status):
        if s is not None and self._owner.get(holder.sid) is holder:
            old = self.seen.get(holder.sid)
            self.seen[holder.sid] = (holder, s.t if old is None or old[0] is not holder else max(old[1], s.t))
        super()._peer_sample(holder, s, status)

    def seen_t(self, sid):
        e = self.seen.get(sid)
        return e[1] if e is not None and self._owner.get(sid) is e[0] else None


class SeenLink(SeenMixin, L.Link):
    pass


class V20SeenLink(SeenMixin, V20.Link):
    pass


class Meter:
    def __init__(self, rec_dir, data_dir, lc, old=False):
        cfg = Config()
        cfg.data_dir = data_dir
        self.link = {"v18": OldMeterLink, "v20": V20SeenLink}.get(str(old), OldMeterLink if old else SeenLink)(
            lc, log=self._log
        )
        self.logs = []
        self.link.flush_s = 0.01
        self.rm = ReplayMemory(rec_dir)
        self.eng = Engine(
            cfg,
            poller=L.wrap_poller(self.link, self.rm, time_fn=self.rm.clock, wall_fn=self.rm.wall_clock),
            link=self.link,
            clock=self.rm.now,
        )
        self.link.name_fn = self.eng.local_name
        self.snap = None
        self.end_t = None
        self.fault = None
        self.el = 0.0
        self.done = False

    def may_step(self, meters):
        el = self.el
        if any(o.el < el - SKEW_S for o in meters if o is not self and not o.done):
            return False
        mid = getattr(self.link, "mid", None)
        now = self.rm.now()
        for r in meters:
            if r is self or r.done or not isinstance(r.link, SeenLink):
                continue
            t = r.link.seen_t(mid)
            if t is not None and t < now - SKEW_S:
                return False
        return True

    def gate(self, meters):
        end = time.monotonic() + GATE_S
        while not self.may_step(meters):
            if time.monotonic() > end:
                raise AssertionError(f"meter stuck at {self.el:.2f} s: {[(o.el, o.done) for o in meters]}")
            time.sleep(0.002)

    def caught_up(self, meters):
        if not isinstance(self.link, SeenLink):
            return True
        ends = {getattr(m.link, "mid", None): m.end_t for m in meters if m is not self and m.end_t is not None}
        return all((self.link.seen_t(sid) or -1e9) >= ends[sid] - 0.01 for sid in self.link.sources() if sid in ends)

    def settle(self, meters, deadline):
        eng, mg = self.eng, self.eng.merger
        while True:
            done = self.caught_up(meters)
            with eng._lock:
                for src, gen, ps, _st in self.link.drain():
                    mg.add_peer(gen, ps, eng.clock(), src)
                mg.pump(eng.clock())
            if done:
                return
            if time.monotonic() > deadline:
                raise AssertionError(f"partner streams not delivered: {self.link.sources()}")
            time.sleep(0.01)

    def _log(self, m):
        self.logs.append(m)


def run_mesh(specs, speed=None, hooks=(), snap_at=15.0):
    if speed is None:
        speed = SPEED if len(specs) <= 3 else 7.0
    tmp = tempfile.TemporaryDirectory()
    meters = []
    port = 0
    for i, sp in enumerate(specs):
        lc = LinkConfig(
            listen=(i == 0),
            port=0,
            bind="127.0.0.1" if i == 0 else "",
            peer=f"127.0.0.1:{port}" if i else "",
            key=KEY,
            enabled=True,
            max_peers=sp.get("max_peers", 16),
            allow_legacy=True,
        )
        m = Meter(sp["dir"], os.path.join(tmp.name, f"m{i}"), lc, old=sp.get("old", False))
        meters.append(m)
        m.link.start()
        if i == 0:
            for _ in range(300):
                if m.link.bound_port:
                    break
                time.sleep(0.01)
            port = m.link.bound_port
        elif not sp.get("refused"):
            for _ in range(1000):
                if m.link.connected():
                    break
                time.sleep(0.01)
            else:
                raise AssertionError([x.link.error for x in meters])
    go = threading.Barrier(len(meters))
    ended = threading.Barrier(len(meters))

    def drive(idx, m):
        try:
            run_one(idx, m)
        except BaseException as e:
            m.fault = m.fault or e
            m.done = True
            ended.abort()

    def run_one(idx, m):
        go.wait()
        base = None
        todo = [h for h in hooks if h[0] == idx]
        while not m.rm.exhausted:
            if base is not None:
                m.gate(meters)
            m.eng.step()
            t = m.rm.now()
            if base is None:
                base = (time.monotonic(), t)
            el = m.el = t - base[1]
            for h in list(todo):
                if el >= h[1]:
                    todo.remove(h)
                    h[2](meters)
            if m.snap is None and el >= snap_at:
                m.snap = m.eng.snapshot()
            d = base[0] + el / speed - time.monotonic()
            if d > 0:
                time.sleep(d)
        m.end_t = m.rm.now()
        m.done = True
        ended.wait()
        m.settle(meters, time.monotonic() + 60.0)
        m.eng.finish()

    ts = [threading.Thread(target=drive, args=(i, m)) for i, m in enumerate(meters)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(150)
    for m in meters:
        m.link.stop()
    tmp.cleanup()
    faults = [m.fault for m in meters if m.fault is not None]
    faults.sort(key=lambda e: isinstance(e, threading.BrokenBarrierError))
    if faults:
        raise faults[0]
    for m in meters:
        if m.eng.last_error is not None:
            raise AssertionError(repr(m.eng.last_error))
    return meters


def by_name(rec):
    return {p["name"]: p["damage"] for p in rec["players"]}


def recs(m):
    return m.eng.session()


class MultiBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def party(self, tag, **kw):
        plan = Plan(**dict(BASE, **kw))
        return synth_party(self.tmp.name, tag, plan)

    def assertSameExact(self, ms, exp, names=None):
        ids = set()
        for i, m in enumerate(ms):
            rs = recs(m)
            self.assertEqual(len(rs), 1, (i, m.logs[-8:]))
            rec = rs[0]
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, (i, det))
            self.assertTrue(rec["link"]["merged"], (i, rec["link"], m.logs))
            self.assertTrue(rec["link"]["exact"], (i, rec["link"], det))
            self.assertEqual(by_name(rec), exp, i)
            ids.add(tuple(sorted(by_name(rec).items())))
            if names is not None:
                self.assertEqual(sorted(rec["link"]["peers"]), sorted(names[i]), i)
        self.assertEqual(len(ids), 1)

    def assertValid(self, rec, exp, who):
        ok, _exact, det = check_record(rec)
        self.assertTrue(ok, (who, det))
        if rec["link"].get("exact"):
            self.assertEqual(by_name(rec), exp, who)


def others(names, i):
    return [n for j, n in enumerate(names) if j != i]


class ThreeAndFourTests(MultiBase):
    def test_three_engines_ownership_switching(self):
        names = ("Hunter", "Partner", "Third")
        dirs, exp = self.party(
            "t3", names=names, owners=[(0.0, "A"), (7.0, "B"), (13.0, "C"), (19.0, "A"), (24.0, "C")]
        )
        ms = run_mesh([{"dir": d} for d in dirs])
        self.assertSameExact(ms, exp, [others(names, i) for i in range(3)])
        self.assertTrue(all(v > 0 for v in exp.values()))
        for i in range(3):
            self.assertEqual(ms[i].snap["link"]["count"], 2)

    def test_four_engines_full_party(self):
        names = ("Hunter", "Partner", "Third", "Fourth")
        dirs, exp = self.party(
            "t4", names=names, owners=[(0.0, "D"), (6.0, "B"), (11.0, "A"), (16.0, "C"), (21.0, "D"), (26.0, "B")]
        )
        ms = run_mesh([{"dir": d} for d in dirs])
        self.assertSameExact(ms, exp, [others(names, i) for i in range(4)])
        for i in range(4):
            self.assertEqual(ms[i].snap["link"]["count"], 3)


class PipelinePhaseTests(MultiBase):
    def test_mid_stream_start_reads_the_timer_like_a_full_stream(self):
        from mhfu_meter.ramrec import open_recording

        dirs, _exp = self.party("phase", names=("Hunter", "Partner"), owners=[(0.0, "A")], duration=12.0)
        frames = list(open_recording(dirs[0]).frames())
        full, late = L.PeerPipeline(), L.PeerPipeline()
        seen = []
        for k, fr in enumerate(frames):
            a = full.push(fr)
            b = late.push(fr) if k >= 237 else None
            if b is not None and b.t - frames[237].t > 1.2 and a is not None:
                seen.append((a.timer, b.timer))
        self.assertGreater(len(seen), 100)
        self.assertTrue(all(x == y for x, y in seen))


class DropTests(MultiBase):
    NAMES = ("Hunter", "Partner", "Third")

    def _drop(self, how, victim, owners, expect_exact):
        dirs, exp = self.party(f"d{how}{victim}", names=self.NAMES, owners=owners)

        def cut(ms):
            ms[victim].link.allow.clear()
            if how == "dialer":
                c = ms[victim].link._conn
            else:
                c = next(x for x in ms[0].link._live() if x.mid == ms[victim].link.mid)
            if c is not None:
                c.close("test cut")

        def back(ms):
            ms[victim].link.allow.set()
            end = time.monotonic() + 20.0
            while not any(x.mid == ms[victim].link.mid for x in ms[0].link._live()):
                if time.monotonic() > end:
                    raise AssertionError(ms[victim].logs[-6:])
                time.sleep(0.005)

        who = 0 if how == "hub" else victim
        ms = run_mesh([{"dir": d} for d in dirs], hooks=[(who, 12.0, cut), (who, 21.0, back)])
        self.assertGreaterEqual(ms[victim].link.connects, 2 if victim else 1)
        self.assertGreaterEqual(ms[0].link.connects, 3 if how == "hub" and victim else 2)
        for i, m in enumerate(ms):
            self.assertEqual(len(recs(m)), 1, (i, m.logs[-6:]))
            self.assertValid(recs(m)[0], exp, i)
        rs = [recs(m)[0] for m in ms]
        if expect_exact:
            for i, rec in enumerate(rs):
                if i != victim:
                    self.assertTrue(rec["link"]["exact"], (i, rec["link"]))
                    self.assertEqual(by_name(rec), exp, i)
            self.assertEqual(len({tuple(sorted(by_name(r).items())) for i, r in enumerate(rs) if i != victim}), 1)
            self.assertFalse(rs[victim]["link"]["exact"], rs[victim]["link"])
            self.assertGreater(rs[victim]["link"]["est_damage"], 0)
        else:
            for i, rec in enumerate(rs):
                self.assertTrue(rec["link"]["merged"], (i, rec["link"]))
                self.assertFalse(rec["link"]["exact"], (i, rec["link"]))
                self.assertGreater(rec["link"]["est_damage"], 0, i)
        return ms, exp

    def test_dialer_drops_while_not_owner(self):
        self._drop("dialer", 2, [(0.0, "A"), (9.0, "B"), (20.0, "A")], True)

    def test_hub_side_connection_drops_while_not_owner(self):
        self._drop("hub", 2, [(0.0, "A"), (9.0, "B"), (20.0, "A")], True)

    def test_dialer_drops_while_owner(self):
        self._drop("dialer", 1, [(0.0, "A"), (8.0, "B"), (19.0, "A")], False)

    def test_hub_side_connection_drops_while_owner(self):
        self._drop("hub", 1, [(0.0, "A"), (8.0, "B"), (19.0, "A")], False)


class OldPartnerTests(MultiBase):
    def test_old_meter_mixed_in(self):
        names = ("Hunter", "Partner", "Third")
        dirs, exp = self.party("old", names=names, owners=[(0.0, "A"), (8.0, "B"), (16.0, "A"), (24.0, "B")])
        ms = run_mesh([{"dir": dirs[0]}, {"dir": dirs[1]}, {"dir": dirs[2], "old": True}])
        for i in (0, 1):
            rec = recs(ms[i])[0]
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, det)
            self.assertTrue(rec["link"]["merged"] and rec["link"]["exact"], rec["link"])
            self.assertEqual(by_name(rec), exp)
            self.assertEqual(sorted(rec["link"]["peers"]), sorted(others(names, i)))
        old = recs(ms[2])
        self.assertEqual(len(old), 1)
        ok, exact, det = check_record(old[0])
        self.assertTrue(ok, det)
        self.assertEqual(old[0]["link"]["peers"], ["Hunter"])
        self.assertTrue(not exact or by_name(old[0]) == exp)

    def test_v20_meter_mixed_in(self):
        names = ("Hunter", "Partner", "Third")
        dirs, exp = self.party("v20", names=names, owners=[(0.0, "A"), (8.0, "B"), (16.0, "C"), (24.0, "A")])
        ms = run_mesh([{"dir": dirs[0]}, {"dir": dirs[1]}, {"dir": dirs[2], "old": "v20"}])
        for i in (0, 1, 2):
            rec = recs(ms[i])[0]
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, det)
            self.assertTrue(rec["link"]["merged"] and rec["link"]["exact"], (rec["link"], ms[i].logs))
            self.assertEqual(by_name(rec), exp)
            self.assertEqual(sorted(rec["link"]["peers"]), sorted(others(names, i)))

    def test_old_meter_exact_when_third_never_owns(self):
        names = ("Hunter", "Partner", "Third")
        dirs, exp = self.party("old2", names=names, owners=[(0.0, "A"), (9.0, "C"), (19.0, "A")])
        ms = run_mesh([{"dir": dirs[0]}, {"dir": dirs[1]}, {"dir": dirs[2], "old": True}])
        for i in (0, 1):
            rec = recs(ms[i])[0]
            self.assertTrue(rec["link"].get("exact"), (rec["link"], ms[i].logs))
            self.assertEqual(by_name(rec), exp)
        ok, _e, det = check_record(recs(ms[2])[0])
        self.assertTrue(ok, det)


class FullHubTests(MultiBase):
    def test_third_dialer_refused(self):
        names = ("Hunter", "Partner", "Third", "Fourth")
        dirs, exp = self.party("full", names=names, owners=[(0.0, "A"), (9.0, "B"), (19.0, "A")])
        specs = [
            {"dir": dirs[0], "max_peers": 2},
            {"dir": dirs[1]},
            {"dir": dirs[2]},
            {"dir": dirs[3], "refused": True},
        ]
        ms = run_mesh(specs, snap_at=20.0)
        self.assertFalse(ms[3].link.connected())
        self.assertTrue(any("link full" in x for x in [*ms[3].logs, ms[3].link.error]), ms[3].logs)
        self.assertEqual(ms[3].snap["link"]["label"], "Link: full")
        self.assertSameExact(ms[:3], exp, [others(names[:3], i) for i in range(3)])
        loc = recs(ms[3])
        self.assertEqual(len(loc), 1)
        self.assertFalse((loc[0].get("link") or {}).get("merged"))
        ok, _e, det = check_record(loc[0])
        self.assertTrue(ok, det)


class TwoPartiesTests(MultiBase):
    def test_two_parties_of_three_and_an_idle_meter(self):
        n1 = ("Hunter", "Partner", "Third")
        n2 = ("Fifth", "Sixth", "Seventh")
        d1, e1 = self.party("p1", names=n1, owners=[(0.0, "A"), (8.0, "B"), (15.0, "C"), (22.0, "A")])
        d2, e2 = self.party(
            "p2",
            names=n2,
            species=52,
            seed=19,
            hit_every=0.45,
            wall=1.8e9 + 3.0,
            t_a=2000.0,
            t_b=61000.5,
            t_x=(8000.25, 90000.5),
            owners=[(0.0, "C"), (6.0, "A"), (13.0, "B"), (21.0, "C")],
        )
        idle = synth_lobby(self.tmp.name, "idle", 29.0)
        specs = [{"dir": x} for x in (d1[0], d1[1], d1[2], d2[0], d2[1], d2[2], idle)]
        ms = run_mesh(specs, speed=5.0, snap_at=18.0)
        for group, exp, names in ((ms[0:3], e1, n1), (ms[3:6], e2, n2)):
            self.assertSameExact(group, exp, [others(names, i) for i in range(3)])
        self.assertNotEqual(e1, e2)
        self.assertEqual(recs(ms[6]), [])
        self.assertEqual(ms[6].snap["link"]["label"], "Link: Hunter")
        self.assertFalse(ms[6].snap["link"]["merged"])


class FuzzTests(MultiBase):
    def _fuzz(self, seed):
        rnd = random.Random(seed)
        n = rnd.choice((3, 4))
        names = ("Hunter", "Partner", "Third", "Fourth")[:n]
        letters = "ABCD"[:n]
        owners = []
        t = 0.0
        prev = None
        while t < 22.0:
            who = rnd.choice([c for c in letters if c != prev])
            owners.append((round(t, 3), who))
            prev = who
            t += rnd.uniform(3.0, 9.0)
        dirs, exp = self.party(
            f"f{seed}",
            names=names,
            owners=owners,
            seed=rnd.randrange(1000),
            hit_every=rnd.choice((0.3, 0.55)),
            latency=rnd.choice((0.05, 0.15, 0.4)),
            sync_every=rnd.choice((0.0, 0.5, 1.0)),
        )
        ms = run_mesh([{"dir": d} for d in dirs])
        self.assertSameExact(ms, exp, [others(names, i) for i in range(n)])

    def test_random_plans(self):
        seeds = range(25) if os.environ.get("MHFU_SLOW") else (1, 2, 3)
        for seed in seeds:
            with self.subTest(seed=seed):
                self._fuzz(seed)


if __name__ == "__main__":
    unittest.main()
