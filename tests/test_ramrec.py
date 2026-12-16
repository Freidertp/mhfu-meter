import glob
import json
import os
import random
import struct
import tempfile
import unittest

from mhfu_meter import addrs
from mhfu_meter.config import Config
from mhfu_meter.engine import Engine, Poller
from mhfu_meter.mem_replay import ReplayMemory, replay
from mhfu_meter.model import Sample
from mhfu_meter.ramrec import Frame, RecordingMemory, RecordingWriter, SparseImage, open_recording
from mhfu_meter.ramsynth import SynthMemory, synthesize
from mhfu_meter.tracker import Tracker
from tests.capture_adapter import samples as hitlog_samples

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAVE_CAP = os.path.exists(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl"))
SKIP_CAP = unittest.skipUnless(HAVE_CAP, "local capture data not present")


class SparseImageTests(unittest.TestCase):
    def test_apply_read(self):
        im = SparseImage()
        im.apply(0x09000FFC, b"abcdefgh")
        self.assertEqual(im.read(0x09000FFC, 8), b"abcdefgh")
        self.assertEqual(im.read(0x09000FFE, 4), b"cdef")
        self.assertIsNone(im.read(0x09000FFB, 2))
        self.assertIsNone(im.read(0x09001004, 1))
        self.assertEqual(im.read(0x49000FFC & 0xFFFFFFFF | 0x40000000, 4), b"abcd")
        im.apply(0x09000FFE, b"XY")
        self.assertEqual(im.read(0x09000FFC, 8), b"abXYefgh")
        self.assertEqual(im.u32(0x09000FFC), struct.unpack("<I", b"abXY")[0])
        self.assertEqual(im.u8(0x09000FFC), ord("a"))
        self.assertIsNone(im.u32(0x09000010))


def rand_frames(n, seed=1):
    rnd = random.Random(seed)
    base = {
        a: bytes(rnd.randrange(256) for _ in range(sz))
        for a, sz in ((0x09000000, 4), (0x09000100, 0x220), (0x09000400, 40))
    }
    frames = []
    for i in range(n):
        ev = []
        if i == 0:
            ev += [("attach", "ok"), ("alive", True)]
        for a, v in list(base.items()):
            if rnd.random() < 0.3:
                v = bytearray(v)
                v[rnd.randrange(len(v))] ^= rnd.randrange(1, 256)
                base[a] = bytes(v)
            ev.append(("read", a, len(v), None if rnd.random() < 0.05 else base[a]))
        if i % 7 == 0:
            ev.append(("dump", 0x09000100, base[0x09000100]))
        if i == n - 1:
            ev.append(("close",))
        frames.append(Frame(1000.0 + i * 0.004, 1.8e9 + i * 0.004 + 0.000001, ev, [True] if i == 0 else []))
    return frames


class FormatTests(unittest.TestCase):
    def test_roundtrip_and_truncation(self):
        frames = rand_frames(300)
        with tempfile.TemporaryDirectory() as d:
            w = RecordingWriter(d, {"x": 1})
            for f in frames:
                w.write_frame(f)
            w.close({"k": "v"})
            r = open_recording(d)
            self.assertEqual(r.meta["format"], "mhfu-ramrec")
            self.assertEqual(r.meta["frames"], 300)
            self.assertEqual(r.meta["summary"], {"k": "v"})
            got = list(r.frames())
            self.assertEqual(len(got), 300)
            for a, b in zip(frames, got):
                self.assertEqual(a.t, b.t)
                self.assertAlmostEqual(a.wall, b.wall, places=6)
                self.assertEqual(a.events, b.events)
            self.assertEqual(got[0].attach_fd, [True])
            path = os.path.join(d, "frames.bin.gz")
            with open(path, "rb") as f:
                raw = f.read()
            with open(path, "wb") as f:
                f.write(raw[: len(raw) // 2])
            part = list(open_recording(d).frames())
            self.assertTrue(0 < len(part) < 300)
            for a, b in zip(frames, part):
                self.assertEqual(a.events, b.events)

    def test_buffered_commit_and_crash_file(self):
        frames = rand_frames(40)
        with tempfile.TemporaryDirectory() as d:
            w = RecordingWriter(None, {})
            for f in frames[:20]:
                w.write_frame(f)
            w.commit(os.path.join(d, "r"))
            for f in frames[20:]:
                w.write_frame(f)
            w._sync()
            got = list(open_recording(os.path.join(d, "r")).frames())
            self.assertEqual([f.events for f in got], [f.events for f in frames])
            self.assertFalse(open_recording(os.path.join(d, "r")).meta["complete"])
            w._f.close()


class Clock:
    def __init__(self):
        self.n = 0
        self.t = 1000.0

    def __call__(self):
        self.n += 1
        self.t += 0.004
        return self.t


class FakeBackend(SynthMemory):
    pass


@SKIP_CAP
class PollerClockTests(unittest.TestCase):
    def _poller(self, mem):
        c, w = Clock(), Clock()
        return Poller(mem=mem, clock=c, wall_clock=w), c, w

    def _quest_sample(self):
        s = list(hitlog_samples(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl")))
        return next(x for x in s if x.overlay == addrs.OVERLAY_QUEST and x.monsters and x.hunters)

    def test_every_branch(self):
        class Dead(SynthMemory):
            def attach(self):
                return "no_emulator"

        p, c, w = self._poller(Dead())
        self.assertIsNone(p.poll())
        self.assertEqual(c.n, 1)
        self.assertIsNone(p.poll())
        self.assertEqual(c.n, 2)
        self.assertEqual(w.n, 0)
        sm = SynthMemory()
        sm.set_sample(Sample(t=0, overlay="lobby_task.ovl"))
        p, c, w = self._poller(sm)
        self.assertIsNotNone(p.poll())
        self.assertEqual((c.n, w.n), (1, 1))
        sm._alive = False
        self.assertIsNone(p.poll())
        self.assertEqual((c.n, w.n), (2, 1))
        self.assertEqual(p.status, "no_emulator")
        sm = SynthMemory()
        sm.put(addrs.GAME_ID_ADDR, bytes(9))
        p, c, w = self._poller(sm)
        self.assertIsNone(p.poll())
        self.assertEqual((c.n, w.n), (1, 0))
        s = self._quest_sample()
        sm = SynthMemory()
        sm.set_sample(s)
        p, c, w = self._poller(sm)
        for k in range(1, 60):
            self.assertIsNotNone(p.poll())
            self.assertEqual((c.n, w.n), (k, k))

    def test_wall_clock_is_the_sample_wall(self):
        sm = SynthMemory()
        sm.set_sample(Sample(t=0, overlay="lobby_task.ovl"))
        p = Poller(mem=sm, clock=lambda: 5.0, wall_clock=lambda: 77.0)
        s = p.poll()
        self.assertEqual((s.t, s.wall), (5.0, 77.0))


@SKIP_CAP
class EngineStepTests(unittest.TestCase):
    def test_step_period_and_finish(self):
        s = next(
            x
            for x in list(hitlog_samples(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl")))
            if x.overlay == addrs.OVERLAY_QUEST and x.monsters and x.hunters
        )
        sm = SynthMemory()
        sm.set_sample(Sample(t=0, overlay="lobby_task.ovl"))
        with tempfile.TemporaryDirectory() as d:
            ticks = iter(range(10000))
            cfg = Config(data_dir=d, poll_hz=100)
            e = Engine(cfg, poller=Poller(mem=sm, clock=lambda: float(next(ticks))), clock=lambda: 42.0)
            self.assertEqual(e.step(), 0.125)
            sm.set_sample(s)
            self.assertEqual(e.step(), 0.01)
            self.assertEqual(e.snapshot()["status"], "quest")
            e.finish()
            self.assertEqual(e.snapshot()["status"], "no_emulator")


def decode_all(path):
    if os.path.basename(path).startswith("hitlog"):
        return list(hitlog_samples(path))
    with open(path) as f:
        return [Sample.from_dict(json.loads(l)) for l in f]


@SKIP_CAP
class SyntheticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.runs = {}
        for path in sorted(glob.glob(os.path.join(ROOT, "captures", "*.jsonl"))):
            name = os.path.basename(path)[:-6]
            sams = decode_all(path)
            rd = os.path.join(cls.tmp.name, name)
            out = synthesize(sams, rd, source=name)
            cls.runs[name] = (sams, out, rd)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_poller_decodes_the_input(self):
        for name, (sams, out, rd) in self.runs.items():
            with self.subTest(name):
                self.assertTrue(open_recording(rd).meta["synthetic"])
                nfast = nslow = 0
                for k, s in enumerate(sams):
                    d, _st, _t = out[k]
                    self.assertIsNotNone(d)
                    self.assertEqual(d.t, s.t)
                    self.assertAlmostEqual(d.wall, s.wall, delta=1e-6)
                    if s.overlay != addrs.OVERLAY_QUEST or d.overlay != addrs.OVERLAY_QUEST:
                        continue
                    byptr = {m.ptr: m for m in s.monsters}
                    known = set(byptr) | {h.ptr for h in s.hunters}
                    for m in d.monsters:
                        i = byptr.get(m.ptr)
                        if i is None:
                            continue
                        if m.species != i.species:
                            self.assertNotEqual(k % 10, 0, (k, "species"))
                            continue
                        nfast += 1
                        for f in ("species", "hp", "max_hp", "pending", "hit_flag", "acc", "owned"):
                            self.assertEqual(getattr(m, f), getattr(i, f), (k, f))
                        self.assertAlmostEqual(m.defmult, i.defmult, places=6)
                        self.assertEqual(m.node is None, i.node is None, k)
                        if i.node:
                            for f in (
                                "owner_ptr",
                                "owner_class",
                                "owner_hunter_index",
                                "motion",
                                "dtype",
                                "crit_bits",
                                "ko",
                            ):
                                if f in ("owner_class", "owner_hunter_index") and i.node.owner_ptr in known:
                                    continue
                                self.assertEqual(getattr(m.node, f), getattr(i.node, f), (k, f))
                    if k % 25 == 0:
                        nslow += 1
                        for f in ("timer", "reward", "quest_state", "penalty", "local"):
                            self.assertEqual(getattr(d, f), getattr(s, f), (k, f))
                        self.assertEqual(
                            [(h.index, h.ptr, h.vtable, h.hp, h.state, h.section) for h in d.hunters],
                            [(h.index, h.ptr, h.vtable, h.hp, h.state, h.section) for h in s.hunters],
                        )
                        for m in d.monsters:
                            i = byptr.get(m.ptr)
                            if i is not None and k % 10 != 0:
                                for f in ("status_flags", "rage", "flags", "section"):
                                    self.assertEqual(getattr(m, f), getattr(i, f), (k, f))
                self.assertGreater(nfast, 100)
                self.assertGreater(nslow, 10)

    def test_slow_fields_roundtrip(self):
        from mhfu_meter.model import HunterS, MonsterS, NodeS

        h = HunterS(
            index=1,
            ptr=0x090B3580,
            vtable=addrs.HUNTER_VTABLE,
            hp=77,
            state=0,
            section=5,
            weapon="hammer",
            name="Partner",
            drawn=1,
            max_hp=150,
        )
        m = MonsterS(
            ptr=0x090D0000,
            species=7,
            hp=900,
            max_hp=1000,
            defmult=0.5,
            pending=[1, 2, 3, 4, 5, 6, 7, 8],
            hit_flag=2,
            acc=[1, 2, 3, 4],
            node=NodeS(0x090B3580, 0, 1, 52, 2, 0x81, 9, 0),
            status_flags=5,
            rage=-3,
            flags=0x20,
            section=3,
            owned=0,
            st_pend=[1, 2, 3, 4, 5],
            status={"s1": [1, 2], "s2": [3, 4], "poison": [5, 6], "s4": [7, 8], "ko": [9, 80]},
            part_mode=8,
            parts=[[1, 100 + i, i] for i in range(8)],
            broken=0x21,
            limp_r=0.3,
            cap_byte=-2,
            target=1,
        )
        s = Sample(
            t=1.0,
            overlay=addrs.OVERLAY_QUEST,
            timer=500,
            reward=2700,
            quest_state=1,
            penalty=900,
            local=1,
            hunters=[h],
            monsters=[m],
            wall=1.8e9,
        )
        sm = SynthMemory()
        sm.set_sample(s)
        d = Poller(mem=sm, clock=lambda: 1.0, wall_clock=lambda: 1.8e9).poll()
        dm = d.monsters[0]
        for f in (
            "species",
            "hp",
            "max_hp",
            "pending",
            "hit_flag",
            "acc",
            "owned",
            "status_flags",
            "rage",
            "flags",
            "section",
            "st_pend",
            "status",
            "part_mode",
            "parts",
            "broken",
            "cap_byte",
            "target",
        ):
            self.assertEqual(getattr(dm, f), getattr(m, f), f)
        self.assertAlmostEqual(dm.limp_r, 0.3, places=6)
        self.assertEqual(d.hunters, [h])
        self.assertEqual((d.timer, d.reward, d.quest_state, d.penalty, d.local), (500, 2700, 1, 900, 1))

    def test_replay_equals_direct_tracker(self):
        for name, (sams, out, rd) in self.runs.items():
            with self.subTest(name):
                tr = Tracker(Config())
                tr.detect_join = True
                for d, st, t in out:
                    if d is None:
                        tr.set_offline(st, t)
                    else:
                        tr.feed(d)
                tr.set_offline(tr.offline or "no_emulator", None, cut=True)
                want = tr.pop_finished()
                res = replay(rd)
                self.assertGreaterEqual(len(want), 1)
                self.assertEqual(json.loads(json.dumps(res.records)), json.loads(json.dumps(want)))
                st = res.mem.stats
                self.assertEqual((st["fallback"], st["misses"]), (0, 0))
                self.assertGreater(st["exact"], 1000)
                self.assertEqual(res.frames, len(out))
                self.assertEqual(res.final_snapshot["status"], "no_emulator")

    def test_replay_snapshots_and_on_frame(self):
        name = sorted(self.runs)[0]
        seen = []
        res = replay(self.runs[name][2], snapshot_every_s=60, on_frame=lambda img, t, eng: seen.append(t))
        self.assertEqual(len(seen), res.frames)
        self.assertTrue(res.mem.exhausted)
        self.assertGreater(len(res.snapshots), 2)
        self.assertEqual(res.snapshots[-1][1], res.final_snapshot)
        self.assertEqual(res.mem.image.read(addrs.GAME_ID_ADDR, 9), addrs.GAME_ID)


class RecordingTapTests(unittest.TestCase):
    def test_record_synth_lobby_and_replay(self):
        sams = [Sample(t=100.0 + i * 0.125, wall=1.8e9 + i * 0.125, overlay="lobby_task.ovl") for i in range(12)]
        sm = SynthMemory()
        sm.set_sample(sams[0])
        with tempfile.TemporaryDirectory() as d:
            w = RecordingWriter(d, {})
            img = SparseImage()
            clk = {"t": 100.0}
            rec = RecordingMemory(sm, w, image=img, time_fn=lambda: clk["t"], wall_fn=lambda: 1.8e9 + clk["t"])
            p = Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)
            live = []
            for i in range(12):
                clk["t"] = 100.0 + i * 0.125
                live.append(p.poll())
            rec.end()
            w.close()
            self.assertEqual(rec.frames, 12)
            self.assertEqual(img.read(addrs.GAME_ID_ADDR, 9), addrs.GAME_ID)
            rm = ReplayMemory(d)
            p2 = Poller(mem=rm, clock=rm.clock, wall_clock=rm.wall_clock)
            again = [p2.poll() for _ in range(12)]
            self.assertEqual(again, live)
            self.assertEqual((rm.stats["fallback"], rm.stats["misses"]), (0, 0))
            rm.clock()
            self.assertTrue(rm.exhausted)

    @SKIP_CAP
    def test_dumps_in_quest(self):
        s = next(
            x
            for x in list(hitlog_samples(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl")))
            if x.overlay == addrs.OVERLAY_QUEST and len(x.monsters) > 1 and x.hunters
        )
        sm = SynthMemory()
        sm.set_sample(s)
        with tempfile.TemporaryDirectory() as d:
            w = RecordingWriter(d, {})
            rec = RecordingMemory(sm, w, dump_every_s=0.5, time_fn=iter([1.0, 1.1, 1.7]).__next__, wall_fn=lambda: 0.0)
            p = Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)
            for _ in range(3):
                p.poll()
            rec.end()
            w.close()
            fr = list(open_recording(d).frames())
            dumps = [[e for e in f.events if e[0] == "dump"] for f in fr]
            self.assertTrue(dumps[0] and not dumps[1] and dumps[2])
            addrs_dumped = {e[1] for e in dumps[0]}
            for m in s.monsters:
                self.assertIn(m.ptr, addrs_dumped)
            for h in s.hunters:
                self.assertIn(h.ptr, addrs_dumped)
            self.assertIn(addrs.PARTY_BASE, addrs_dumped)
            self.assertTrue(all(e[0] != "dump" or isinstance(e[2], bytes) for f in fr for e in f.events))


if __name__ == "__main__":
    unittest.main()
