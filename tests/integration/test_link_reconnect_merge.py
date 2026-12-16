import random
import unittest
from dataclasses import replace

from mhfu_meter.config import Config
from mhfu_meter.linksynth import Plan, truth, views
from mhfu_meter.merge import LinkMerger, check_record

QUIET = lambda m: None
BASE = {"duration": 40.0, "max_hp": 3000, "hz": 50.0}


def drive(plan, side="A", delay=0.1, drop=None, back=None, join=None, hunters_after=None):
    a, b, _per, _hits = views(plan)
    ta, tb = plan.t_a, plan.t_b
    if side == "B":
        a, b, ta, tb = b, a, tb, ta
    if join is not None:
        a = [s for s in a if s.monsters == [] or s.t - ta >= join]
        a = [s for s in a if s.overlay == "quest_task.ovl" or s.t - ta > 0]
        b = [s for s in b if s.t - tb >= join - 1.0]
    off = tb - ta
    ev = [(s.t, 0, s) for s in a]
    for s in b:
        tq = s.t - tb
        if drop is not None and drop <= tq < back:
            continue
        if hunters_after is not None and back is not None and back <= tq < back + hunters_after:
            s = replace(s, hunters=s.hunters[:1])
        ev.append((s.t - off + delay, 1, s))
    ev.sort(key=lambda e: (e[0], e[1]))
    mg = LinkMerger(Config(), log=QUIET)
    mg.tracker.detect_join = join is not None
    mg.set_connected(True, "x")
    for t, k, s in ev:
        if k == 0:
            mg.push_local(s.t, s)
            mg.pump(s.t)
        else:
            mg.add_peer(1 if back is not None and s.t - off - delay - tb + ta >= back else 0, s, t)
    mg.finish(ev[-1][0])
    return mg.tracker.pop_finished()[0], mg


class ReconnectMergeTests(unittest.TestCase):
    def test_peer_drop_with_unmatched_hits_does_not_double_count(self):
        rnd = random.Random(1)
        n = 0
        for _ in range(50):
            plan = Plan(
                **dict(
                    BASE,
                    owners=[(0.0, rnd.choice("AB"))],
                    seed=rnd.randrange(1000),
                    hit_every=rnd.choice((0.2, 0.55)),
                    latency=rnd.choice((0.15, 0.4, 0.8)),
                    sync_every=rnd.choice((0.0, 0.5, 1.0)),
                )
            )
            hits, _ = truth(plan)
            h = rnd.choice([x for x in hits if 5 < x[0] < 30])
            drop = h[0] + rnd.choice((-0.05, 0, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8))
            back = drop + rnd.choice((0.1, 0.5, 1, 2, 5, 10))
            side = rnd.choice("AB")
            with self.subTest(owner=plan.owners, seed=plan.seed, side=side, drop=drop, back=back):
                rec, _mg = drive(plan, side=side, delay=rnd.choice((0.05, 0.5)), drop=drop, back=back)
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)
                n += 1
        self.assertEqual(n, 50)

    def test_late_joined_merged_record_passes_the_check(self):
        for side in ("A", "B"):
            plan = Plan(**dict(BASE, owners=[(0.0, "B" if side == "A" else "A")]))
            with self.subTest(side=side):
                rec, _mg = drive(plan, side=side, join=12.0)
                self.assertEqual(rec.get("partial"), "start")
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)
                lost = next(iter(det["monsters"].values()))["lost"]
                self.assertGreater(lost, 0)
                self.assertLess(lost, plan.max_hp)

    def test_check_record_uses_the_first_hp_point_of_a_partial_start(self):
        def rec(partial):
            r = {
                "log": {
                    "monsters": {"m": {"large": True, "max_hp": 2000, "hp": [[1.0, 1200], [5.0, 1100], [9.0, 1000]]}},
                    "hits": [{"m": "m", "dmg": 150, "src": "h0"}, {"m": "m", "dmg": 50, "src": "h1"}],
                }
            }
            if partial:
                r["partial"] = partial
            return r

        for partial in ("start", "both"):
            ok, exact, det = check_record(rec(partial))
            self.assertTrue(ok, det)
            self.assertTrue(exact)
            self.assertEqual(det["lost"], 200)
        ok, _exact, det = check_record(rec(None))
        self.assertFalse(ok)
        self.assertEqual(det["lost"], 1000)
        ok, _exact, det = check_record(rec("end"))
        self.assertFalse(ok)

    def test_partial_hunter_list_after_reconnect_is_not_merged_and_not_double_counted(self):
        for side, owner in (("A", "B"), ("B", "A")):
            plan = Plan(**dict(BASE, owners=[(0.0, owner)]))
            with self.subTest(side=side):
                rec, mg = drive(plan, side=side, drop=14.0, back=14.5, hunters_after=1.0)
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)
                self.assertIn("the partner's stream is a different party or quest; not merged", mg.stats["reasons"])
                self.assertGreater(mg.stats["peer_src"], 0)
