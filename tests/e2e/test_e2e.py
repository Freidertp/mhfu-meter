import glob
import importlib
import json
import os
import shutil
import tempfile
import time
import unittest

from mhfu_meter import analysis, oracle
from tests.e2e import harness as H
from tests.e2e import scenario as SC
from tests.e2e import ui_probe as P
from tests.e2e import uicheck as UC
from tests.support.slow import slow

ROOT = H.ROOT
VERBOSE = bool(os.environ.get("MHFU_E2E_VERBOSE"))
THEMES = ("glassmin_a", "skada")


def _jr(x):
    return json.loads(json.dumps(x))


class E2EBase(unittest.TestCase):
    png_root = None
    png_always = False
    all_png = bool(os.environ.get("MHFU_E2E_PNG_DIR"))

    @classmethod
    def setUpClass(cls):
        env = os.environ.get("MHFU_E2E_PNG_DIR")
        cls._tmp = None
        if env:
            cls.png_root = env
        else:
            cls._tmp = tempfile.mkdtemp(prefix="mhfu-e2e-png-")
            cls.png_root = cls._tmp

    @classmethod
    def tearDownClass(cls):
        if cls._tmp:
            shutil.rmtree(cls._tmp, ignore_errors=True)

    def png(self, *parts):
        return os.path.join(self.png_root, *parts)

    def assertClean(self, res, label):
        if VERBOSE:
            print(f"\n== {label}: {len(res.passed)} passed, {len(res.skipped)} skipped")
            print("   passed:", ", ".join(res.passed))
            for k, v in sorted(res.skipped.items()):
                print(f"   skipped {k}: {v}")
        if res.mismatches:
            lines = [str(m) for m in res.mismatches[:25]]
            more = len(res.mismatches) - len(lines)
            self.fail(
                "{}: {} mismatches\n  {}{}".format(
                    label, len(res.mismatches), "\n  ".join(lines), f"\n  ... {more} more" if more > 0 else ""
                )
            )

    def verify(self, name, truth, record, ended, live, session, png_dir):
        results = {}
        res = oracle.compare(truth, record, ended)
        self.assertClean(res, f"{name}: pipeline vs oracle")
        results["pipeline"] = res
        if live:
            res = oracle.compare(live[1], None, live[0])
            self.assertClean(res, f"{name}: live snapshot vs oracle")
            results["live"] = res
        for theme in THEMES:
            with P.use_theme(theme):
                self.verify_ui(name, theme, truth, record, ended, live, session, png_dir, results)
        return results

    def verify_ui(self, name, theme, truth, record, ended, live, session, png_dir, results):
        suffix = "" if theme == THEMES[0] else "-" + theme
        name = name + suffix
        if suffix:
            png_dir = None
        if live:
            views = P.render_views(
                lambda: P.make_state(live[0]),
                os.path.join(png_dir, "live") if png_dir and (self.all_png or self.png_always) else None,
            )
            res = UC.check_ui(views, live[1], live[0], "live")
            self.assertClean(res, f"{name}: UI of the running quest")
            results["ui-quest" + suffix] = res
            if live[1]["monsters"]:
                best = max(10.0, round(live[1]["elapsed_s"], 1) - 37.3)
                res = UC.check_record_chip(
                    lambda h: P.render_views(lambda: P.make_state(live[0], history=h), modes=["damage"], drills=False),
                    live[1],
                    best,
                )
                self.assertClean(res, f"{name}: Record chip")
        if ended is not None:
            views = P.render_views(
                lambda: P.make_state(ended, session=[record]), os.path.join(png_dir, "ended") if png_dir else None
            )
            res = UC.check_ui(views, truth, ended, "live")
            self.assertClean(res, f"{name}: UI after the quest")
            results["ui-ended" + suffix] = res
            views = P.render_views(lambda: P.make_state(ended, numbers="short"), modes=["damage"], drills=False)
            res = UC.check_ui(views, truth, ended, "live", numbers="short")
            self.assertClean(res, f"{name}: UI numbers 1.2k")
        views = P.render_views(lambda: P.make_state(saved=record), os.path.join(png_dir, "saved") if png_dir else None)
        res = UC.check_ui(views, truth, record, "saved")
        self.assertClean(res, f"{name}: UI of the saved record")
        results["ui-saved" + suffix] = res


class CapturesTier(E2EBase):
    def test_captures(self):
        paths = sorted(glob.glob(os.path.join(ROOT, "captures", "*.jsonl")))
        if not paths:
            self.skipTest("local capture data not present")
        for path in paths:
            name = os.path.basename(path)[:-6]
            with self.subTest(capture=name):
                run = H.run_samples(H.capture_samples(path), name)
                self.assertEqual(run.record["outcome"], run.truth["outcome"])
                self.verify(
                    name,
                    run.truth,
                    run.record,
                    run.ended_snapshot,
                    (run.live_snapshot, run.live_truth),
                    [run.record],
                    self.png("captures", name),
                )


class ScenarioTier(E2EBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.samples = SC.build()
        cls.sc = H.run_samples(cls.samples, "scenario")

    def test_scenario(self):
        r = self.sc
        results = self.verify(
            "scenario",
            r.truth,
            r.record,
            r.ended_snapshot,
            (r.live_snapshot, r.live_truth),
            [r.record],
            self.png("scenario"),
        )
        for cid in (
            "status.values",
            "status.procs",
            "status.events",
            "status.stun",
            "parts.state",
            "parts.break",
            "rage.intervals",
            "capture",
            "target",
            "hunter.name",
            "hunter.weapon",
            "carts.faints",
        ):
            self.assertIn(cid, results["pipeline"].passed)
        for cid in (
            "ui.hp.bars",
            "ui.parts.broken",
            "ui.stun.procs",
            "ui.status.rows",
            "ui.hp.target",
            "ui.hp.capture",
            "ui.timeline.rage",
        ):
            self.assertIn("ui-live:" + cid, results["ui-ended"].passed)

    def test_raw_decoding_matches_samples(self):
        ram, o = SC.Ram(), oracle.Oracle()
        for s in self.samples:
            SC.to_ram(ram, s)
            o.observe(ram, s.t)
        o.close()
        a, b = o.quests()[0], self.sc.truth
        self.assertEqual(self._round(a), self._round(b))

    @staticmethod
    def _round(x):
        if isinstance(x, float):
            return round(x, 4)
        if isinstance(x, dict):
            return {k: ScenarioTier._round(v) for k, v in x.items() if k not in ("qs6", "_key")}
        if isinstance(x, (list, tuple)):
            return [ScenarioTier._round(v) for v in x]
        return x


class MutationTier(E2EBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sc = H.run_samples(SC.build(), "scenario")

    def rec(self):
        return _jr(self.sc.record)

    def expect(self, rec, cid, snap=None):
        res = oracle.compare(self.sc.truth, rec, snap)
        self.assertIn(cid, {m.id for m in res.mismatches}, f"{cid} not flagged: {res.report()[:500]}")

    def test_record_mutations(self):
        r = self.rec()
        self.assertEqual(oracle.compare(self.sc.truth, r).mismatches, [])
        hit = next(h for h in r["log"]["hits"] if h["src"] == "h0" and not h["pre"])
        hit["dmg"] += 25
        self.expect(r, "dmg.total")
        self.expect(r, "src.sum")
        r = self.rec()
        next(h for h in r["log"]["hits"] if h["src"] == "h0" and not h["pre"])["raw"] += 3
        self.expect(r, "dmg.hunter_raw")
        r = self.rec()
        r["log"]["hits"] = [h for h in r["log"]["hits"] if h["src"] != "h1"][:-1] + [
            h for h in r["log"]["hits"] if h["src"] == "h1"
        ][1:]
        self.expect(r, "dmg.hits")
        r = self.rec()
        gun = next(
            h
            for h in r["log"]["hits"]
            if h["src"] == "h1" and not h["pre"] and not h["syn"] and h.get("ammo") is not None
        )
        gun["ammo"] = 20
        self.expect(r, "ammo.hits")
        r = self.rec()
        r["carts"] += 1
        self.expect(r, "carts.count")
        r = self.rec()
        r["outcome"] = "fail"
        self.expect(r, "outcome")
        r = self.rec()
        r["log"]["faints"] = []
        self.expect(r, "carts.faints")
        r = self.rec()
        r["duration_s"] += 2
        self.expect(r, "time.elapsed")
        r = self.rec()
        r["monsters"][0]["hp"] = 5
        self.expect(r, "mon.final")

    def test_log_mutations(self):
        def mut(fn, cid):
            r = self.rec()
            fn(r["log"])
            self.expect(r, cid)

        k = next(iter(self.sc.record["log"]["monsters"]))
        mut(lambda lg: lg["monsters"][k]["status"]["ko"].update(acc=3), "status.values")
        mut(lambda lg: lg["monsters"][k]["status"]["poison"].update(count=7), "status.procs")
        mut(
            lambda lg: lg["monsters"][k].update(events=[e for e in lg["monsters"][k]["events"] if e[1] != "stun"]),
            "status.events",
        )
        mut(lambda lg: lg["monsters"][k]["parts"][0].update(count=9), "parts.state")
        mut(
            lambda lg: lg["monsters"][k].update(events=[e for e in lg["monsters"][k]["events"] if e[1] != "break"]),
            "parts.break",
        )
        mut(
            lambda lg: lg["monsters"][k]["rage"].__setitem__(0, [lg["monsters"][k]["rage"][0][0] + 5, 60.0]),
            "rage.intervals",
        )
        mut(lambda lg: lg["monsters"][k].update(capture_pct=99.0), "capture.log")
        mut(lambda lg: lg["hunters"]["1"].update(name="Nobody"), "hunter.name")
        mut(lambda lg: lg["hunters"]["0"].update(weapon="hh"), "hunter.weapon")
        mut(lambda lg: lg["hunters"]["0"].update(local=False), "hunter.local")
        mut(lambda lg: lg["taken"].__delitem__(0), "taken.total")

    def test_ui_catches_wrong_numbers(self):
        for theme in THEMES:
            with self.subTest(theme=theme), P.use_theme(theme):
                self.ui_catches_wrong_numbers()

    def ui_catches_wrong_numbers(self):
        def ui(snap, cid, kind="live", mutate_truth=None):
            st = (lambda: P.make_state(snap)) if kind == "live" else (lambda: P.make_state(saved=snap))
            views = P.render_views(st, modes=["damage", "parts", "carts", "ko", "status", "timeline", "taken"])
            res = UC.check_ui(views, self.sc.truth, snap, kind)
            self.assertIn(
                f"ui-{kind}:{cid}" if False else cid,
                {m.id for m in res.mismatches},
                f"{cid} not flagged; {res.report()[:400]}",
            )

        s = _jr(self.sc.ended_snapshot)
        self.assertEqual(
            UC.check_ui(P.render_views(lambda: P.make_state(s), modes=["damage"]), self.sc.truth, s, "live").mismatches,
            [],
        )
        m = _jr(s)
        m["quest"]["carts"] = 2
        ui(m, "ui.chip.carts")
        m = _jr(s)
        m["monsters"][0].update(hp=40, pct=1.1, dead=False)
        ui(m, "ui.hp.line")
        m = _jr(s)
        m["monsters"][0].update(enraged=True, dead=False, hp=40, pct=1.1)
        ui(m, "ui.hp.enraged")
        m = _jr(s)
        m["quest"]["elapsed_s"] += 61
        ui(m, "ui.title.time")
        m = _jr(s)
        for h in m["log"]["hits"]:
            if h["src"] == "h0":
                h["dmg"] += 9
        for x in m["sources"]:
            if x["id"] == "h0":
                x["damage"] += 9 * sum(1 for h in m["log"]["hits"] if h["src"] == "h0")
        ui(m, "ui.damage.value")
        m = _jr(s)
        m["log"]["faints"][0]["t"] += 70
        ui(m, "ui.carts.rows")
        m = _jr(s)
        k = next(iter(m["log"]["monsters"]))
        m["log"]["monsters"][k]["status"]["ko"]["thr"] = 999
        ui(m, "ui.status.rows")
        m = _jr(s)
        m["log"]["monsters"][k]["parts"][0]["broken"] = False
        ui(m, "ui.parts.broken")
        m = _jr(s)
        m["log"]["monsters"][k]["rage"] = []
        ui(m, "ui.timeline.rage")
        m = _jr(s)
        for e in m["log"]["monsters"][k]["events"]:
            if e[1] == "stun":
                e[0] += 40
        ui(m, "ui.stun.procs")
        m = _jr(s)
        for x in m["log"]["hunters"].values():
            x["name"] = "Zed"
        for x in m["sources"]:
            x["label"] = "Zed"
        ui(m, "ui.damage.names")
        r = self.rec()
        r["carts"] = 0
        ui(r, "ui.chip.carts", "saved")

    def test_clipped_numbers_are_flagged(self):
        for theme in THEMES:
            with self.subTest(theme=theme), P.use_theme(theme):
                self.clipped_numbers_are_flagged()

    def clipped_numbers_are_flagged(self):
        s = _jr(self.sc.ended_snapshot)
        for x in s["sources"]:
            x["damage"] = 123456789012
        views = P.render_views(lambda: P.make_state(s), modes=["damage"], drills=False, width=P.WIDTH)
        res = UC.check_ui(views, self.sc.truth, s, "live")
        self.assertTrue(
            any(i.endswith("ui.clipped") for i in res.passed) or any(m.id == "ui.clipped" for m in res.mismatches)
        )


def _being_written(rec_dir, quiet_s=120):
    try:
        return time.time() - os.path.getmtime(os.path.join(rec_dir, "frames.bin.gz")) < quiet_s
    except OSError:
        return False


def _recordings():
    out = [
        ("synthetic", os.path.dirname(d))
        for d in sorted(glob.glob(os.path.join(ROOT, "recordings", "synthetic", "*", "meta.json")))
    ]
    for d in sorted(glob.glob(os.path.join(ROOT, "recordings", "*", "meta.json"))):
        if os.path.basename(os.path.dirname(d)) != "synthetic":
            try:
                with open(d) as f:
                    if json.load(f).get("complete") is False and _being_written(os.path.dirname(d)):
                        continue
            except (OSError, ValueError):
                pass
            out.append(("real", os.path.dirname(d)))
    return out


def replay_with_oracle(rec_dir, every_s=10.0):
    from mhfu_meter import mem_replay
    from mhfu_meter.ramrec import SparseImage

    o = oracle.Oracle()
    shadow = SparseImage()
    state = {"last": None, "t": -1e9, "pairs": {}, "nq": 0, "was": False}
    orig = mem_replay.ReplayMemory.read

    def read(self, addr, n):
        b = orig(self, addr, n)
        if b is not None:
            shadow.apply(addr, b)
        return b

    def on_frame(image, t, eng):
        o.observe(oracle.MixedImage(shadow, image), t)
        inq = eng.tracker.q is not None
        if inq and t - state["t"] >= every_s:
            state["t"] = t
            state["last"] = (_jr(eng.snapshot()), o.quests()[-1])
        if state["was"] and not inq:
            state["pairs"][state["nq"]] = state["last"]
            state["nq"] += 1
            state["last"], state["t"] = None, -1e9
        state["was"] = inq

    mem_replay.ReplayMemory.read = read
    try:
        res = mem_replay.replay(rec_dir, on_frame=on_frame)
    finally:
        mem_replay.ReplayMemory.read = orig
    if state["was"] or eng_in_quest(res):
        state["pairs"][state["nq"]] = state["last"]
    o.close()
    truths = [q for q in o.quests() if q["monsters"] or q["faints"]]
    return res, truths, state["pairs"]


def eng_in_quest(res):
    return res.engine.tracker.q is not None


@slow
class RecordingTiers(E2EBase):
    png_always = True

    def _run_tier(self, tier):
        recs = [d for t, d in _recordings() if t == tier]
        if not recs:
            self.skipTest(
                "no RAM recordings in recordings/{}; record one with python3 tools/record_ram.py".format(
                    "synthetic" if tier == "synthetic" else ""
                )
            )
        try:
            importlib.import_module("mhfu_meter.mem_replay")
        except ImportError as e:
            self.skipTest(f"mhfu_meter.mem_replay is not importable yet: {e}")
        for d in recs:
            name = os.path.basename(d)
            with self.subTest(recording=name):
                res, truths, pairs = replay_with_oracle(d)
                self.assertEqual(
                    len(res.records), len(truths), f"records {len(res.records)} vs oracle quests {len(truths)}"
                )
                self.assertTrue(truths, "no quest in the recording")
                for i, (truth, rec) in enumerate(zip(truths, res.records)):
                    ended = None
                    fs = res.final_snapshot
                    if (
                        i == len(truths) - 1
                        and fs.get("status") == "ended"
                        and (fs.get("quest") or {}).get("id") == rec["id"]
                    ):
                        ended = _jr(fs)
                    srcs = {x["id"]: x for x in rec["sources"]}
                    if name == "20261212-091804":
                        self.assertLessEqual(
                            srcs.get("monster", {}).get("damage", 0), 6, "Felyne hits must not be Monster damage"
                        )
                        self.assertEqual(srcs["h1"]["kind"], "comrade")
                    if name == "20261212-093448":
                        self.assertNotIn("poison", srcs)
                        dots = [h for h in rec["log"]["hits"] if h.get("dot")]
                        self.assertTrue(dots and all(h["src"] == "h0" and not h["est"] for h in dots))
                        rows = analysis.attacks(rec["log"], "quest", "h0")
                        self.assertIn("Poison", [r["name"] for r in rows])
                    if name in ("20261212-091804", "20261212-103050", "20261212-114352"):
                        names = [r["name"] for r in analysis.attacks(rec["log"], "quest", "h1")]
                        self.assertEqual(sorted(names), ["Attack (power 10)", "Attack (power 12)"])
                    if name == "20261212-145047":
                        hs = rec["log"]["hits"]
                        drops = sum(m["remote_drops"] for m in truth["monsters"])
                        for i in (0, 1):
                            mine = [h for h in hs if h["src"] == f"h{i}" and not h.get("pre") and not h.get("dot")]
                            syn = [h for h in mine if h.get("syn")]
                            self.assertLessEqual(len(syn), drops)
                            self.assertEqual(len(mine) - len(syn), sum(m["acc"][i]["hits"] for m in truth["monsters"]))
                            self.assertTrue(syn and all(140.9 <= h["t"] <= 317.5 for h in syn), f"h{i} synced hits")
                            rows = analysis.attacks(rec["log"], "quest", f"h{i}")
                            self.assertEqual(sum(r["hits"] for r in rows if r["key"] != "pre"), len(mine))
                        self.assertEqual(
                            sum(x["damage"] for x in rec["sources"]), sum(m["hp_lost"] for m in truth["monsters"])
                        )
                    if name == "20261212-093448":
                        self.assertTrue(rec.get("captured"))
                    pd = (
                        os.path.join(d, "e2e", f"quest{i}")
                        if tier == "real"
                        else self.png("recordings", name, f"quest{i}")
                    )
                    self.verify(f"{name}#{i}", truth, _jr(rec), ended, pairs.get(i), [_jr(r) for r in res.records], pd)

    def test_synthetic_raw_recordings(self):
        self._run_tier("synthetic")

    def test_real_recordings(self):
        self._run_tier("real")


if __name__ == "__main__":
    unittest.main()
