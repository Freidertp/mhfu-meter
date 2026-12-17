import random
import time
import unittest
from dataclasses import replace

from mhfu_meter.config import Config
from mhfu_meter.linksynth import Plan, views_n
from mhfu_meter.merge import LinkMerger, check_record
from mhfu_meter.model import Sample
from tests.support.slow import slow

QUIET = lambda m: None

NAMES = ("Hunter", "Partner", "Third", "Fourth")
SHORT = {"duration": 40.0, "max_hp": 3000, "hz": 50.0}


def mkplan(n=3, owners=None, **kw):
    owners = owners or [(0.0, "A"), (10.0, "B"), (20.0, "C"), (30.0, "A")]
    return Plan(**dict(SHORT, names=NAMES[:n], owners=owners, **kw))


def mrun(
    plan, local="A", delay=0.1, keep=None, bump=None, mod=None, skip=(), extra=(), qlog=None, probe=None, stall=None
):
    samples, per, _hits = views_n(plan)
    labels = "ABCD"[: len(samples)]
    tl = {"A": plan.t_a, "B": plan.t_b}.get(local) or plan.t_x["CD".index(local)]
    ev = [(s.t, 0, "", s) for s in samples[labels.index(local)]]
    for c, ss in zip(labels, samples, strict=True):
        if c == local or c in skip:
            continue
        tc = {"A": plan.t_a, "B": plan.t_b}.get(c) or plan.t_x["CD".index(c)]
        if mod and c in mod:
            ss = mod[c](ss)
        kc = (keep or {}).get(c)
        bc = (bump or {}).get(c)
        for s in ss:
            tq = s.t - tc
            if kc and not kc(tq):
                continue
            gen = 1 if bc is not None and tq >= bc else 0
            at = s.t - tc + tl + delay
            if stall is not None and stall[0] <= tq < stall[1]:
                at = max(at, stall[1] + tl + delay)
            ev.append((at, 1, c, (gen, s)))
    for sid, ss, off in extra:
        ev.extend((s.t - off + tl + delay, 1, sid, (0, s)) for s in ss)
    ev.sort(key=lambda e: (e[0], e[1]))
    mg = LinkMerger(Config(), log=QUIET)
    mg.set_connected(True, "x")
    mg.set_sources({e[2]: e[2] for e in ev if e[1] == 1})
    qmax = 0
    for t, k, sid, item in ev:
        if k == 0:
            mg.push_local(item.t, item)
            mg.pump(item.t)
            if 4.0 <= item.t - tl <= plan.duration - 1.5:
                qmax = max(qmax, len(mg.q))
            if probe is not None:
                probe(mg, item.t - tl)
        else:
            mg.add_peer(item[0], item[1], t, sid)
    mg.finish(ev[-1][0])
    if qlog is not None:
        qlog.append(qmax)
    rec = mg.tracker.pop_finished()[0]
    exp = {plan.names[i]: per[i] for i in range(len(per))}
    return exp, rec, mg


def by_name(rec):
    return {p["name"]: p["damage"] for p in rec["players"]}


class MultiBase(unittest.TestCase):
    def assertExact(self, exp, rec, msg=None):
        self.assertEqual(by_name(rec), exp, msg)
        ok, exact, det = check_record(rec)
        self.assertTrue(ok, (msg, det))
        self.assertTrue(exact, (msg, det))
        self.assertEqual(sum(exp.values()), det["lost"], msg)

    def assertAllConsoles(self, plan, **kw):
        recs = []
        for c in "ABCD"[: len(plan.names)]:
            exp, rec, _mg = mrun(plan, local=c, **kw)
            self.assertExact(exp, rec, f"console {c}")
            recs.append(by_name(rec))
        self.assertTrue(all(r == recs[0] for r in recs))


class MultiMergeTests(MultiBase):
    def test_three_consoles_switching(self):
        self.assertAllConsoles(mkplan(3))

    def test_four_consoles_switching(self):
        owners = [(0.0, "A"), (7.0, "B"), (14.0, "C"), (21.0, "D"), (28.0, "B"), (34.0, "A")]
        self.assertAllConsoles(mkplan(4, owners=owners))

    def test_index_permutations_and_skews(self):
        plan = mkplan(
            4,
            owners=[(0.0, "D"), (9.0, "C"), (19.0, "A"), (29.0, "B")],
            perms={"B": (1, 0, 2, 3), "C": (2, 3, 0, 1), "D": (3, 2, 1, 0)},
            timer_skew_x=(1, -2),
            timer_skew_b=2,
            wall_skew_x=(-30.0, 40.0),
        )
        self.assertAllConsoles(plan, delay=0.3)

    def test_handover_gaps(self):
        owners = [
            (0.0, "A"),
            (10.0, None),
            (10.2, "C"),
            (20.0, None),
            (20.1, "B"),
            (25.0, "A"),
            (25.05, None),
            (26.0, "C"),
        ]
        self.assertAllConsoles(mkplan(3, owners=owners))

    def test_hit_in_the_frame_of_an_ownership_change(self):
        for first, second in (("B", "C"), ("C", "B"), ("A", "C"), ("C", "A")):
            for t in (13.0, 12.98, 13.005, 13.02, 13.28):
                plan = mkplan(3, owners=[(0.0, first), (t, second)], duration=17.0, max_hp=9000)
                for local in "ABC":
                    with self.subTest(first=first, second=second, t=t, local=local):
                        exp, rec, mg = mrun(plan, local=local)
                        self.assertExact(exp, rec)
                        self.assertEqual(mg.stats["acq_sync"], 0)

    def test_latency_and_sync_variants(self):
        for kw, delay in (({"latency": 0.4, "sync_every": 1.0}, 0.3), ({"sync_every": 0.0}, 1.0)):
            self.assertAllConsoles(mkplan(3, **kw), delay=delay)


class MultiDropTests(MultiBase):
    def test_peer_drop_while_not_owning_stays_exact(self):
        plan = mkplan(3, owners=[(0.0, "A"), (12.0, "B"), (30.0, "A")])
        exp, rec, _mg = mrun(plan, local="A", keep={"C": lambda tq: not 5 <= tq < 9}, bump={"C": 9})
        self.assertExact(exp, rec)

    def test_peer_drop_while_owning_passes_the_check(self):
        plan = mkplan(3, owners=[(0.0, "A"), (12.0, "C"), (25.0, "B"), (33.0, "A")])
        _exp, rec, _mg = mrun(plan, local="A", keep={"C": lambda tq: not 14 <= tq < 18}, bump={"C": 18})
        ok, exact, det = check_record(rec)
        self.assertTrue(ok, det)
        self.assertFalse(exact)

    def test_random_drops_pass_the_check(self):
        rnd = random.Random(17)
        for _ in range(12):
            owners = [(0.0, rnd.choice("ABC"))]
            owners.extend(
                (round(f, 3), rnd.choice("ABC")) for f in sorted(rnd.uniform(2, 36) for _ in range(rnd.randrange(1, 5)))
            )
            drop = rnd.uniform(3, 33)
            back = drop + rnd.uniform(0.05, 8)
            plan = mkplan(3, owners=owners, seed=rnd.randrange(1000), hit_every=rnd.choice((0.2, 0.55)))
            who, local = rnd.choice("BC"), rnd.choice("AB" if True else "A")
            if who == local:
                who = "C" if local == "B" else "B"
            with self.subTest(owners=owners, drop=drop, back=back, who=who, local=local):
                _exp, rec, _mg = mrun(
                    plan, local=local, keep={who: lambda tq, d=drop, b=back: not d <= tq < b}, bump={who: back}
                )
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)

    def test_never_received_owner_is_not_exact_but_passes(self):
        plan = mkplan(3, owners=[(0.0, "A"), (10.0, "C"), (20.0, "B"), (30.0, "A")])
        _exp, rec, mg = mrun(plan, local="A", skip=("C",))
        ok, exact, det = check_record(rec)
        self.assertTrue(ok, det)
        self.assertFalse(exact, det)
        self.assertGreater(det["est"], 0)
        self.assertGreater(mg.stats["peer_src"], 0)

    def test_never_received_non_owner_stays_exact(self):
        plan = mkplan(3, owners=[(0.0, "A"), (10.0, "B"), (30.0, "A")])
        exp, rec, _mg = mrun(plan, local="A", skip=("C",))
        self.assertExact(exp, rec)

    def test_only_one_of_three_streams_arrives(self):
        plan = mkplan(3)
        for skip in (("B",), ("C",)):
            _exp, rec, _mg = mrun(plan, local="A", skip=skip)
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, det)


def _foreign(plan, names):
    fp = replace(plan, names=names, seed=plan.seed + 91, t_a=5000.0, t_b=6000.5, t_x=(7000.25, 8000.75))
    ss, _per, _h = views_n(fp)
    return [(f"f{i}", s, t) for i, (s, t) in enumerate(zip(ss, (5000.0, 6000.5, 7000.25), strict=False))]


def _lobby(plan, start, end):
    return [
        Sample(t=plan.t_a + start + k * 0.1, overlay="lobby_task.ovl", wall=plan.wall + start + k * 0.1)
        for k in range(int((end - start) / 0.1))
    ]


class MultiPartyTests(MultiBase):
    def test_other_party_ignored_while_others_merge(self):
        plan = mkplan(3)

        def other(ss):
            return [replace(s, hunters=[replace(h, name=h.name.upper()) for h in s.hunters]) for s in ss]

        _exp, rec, mg = mrun(plan, local="A", mod={"C": other})
        ok, _exact, det = check_record(rec)
        self.assertTrue(ok, det)
        self.assertGreater(mg.stats["peer_src"], 0)

    def test_only_foreign_streams_degrade_to_local(self):
        plan = mkplan(3)

        def other(ss):
            return [replace(s, hunters=[replace(h, name=h.name.upper()) for h in s.hunters]) for s in ss]

        _exp, rec, mg = mrun(plan, local="A", mod={"B": other, "C": other})
        self.assertEqual(mg.stats["peer_src"], 0)
        self.assertTrue(check_record(rec)[0])

    def test_six_sources_one_party(self):
        plan = mkplan(3, owners=[(0.0, "A"), (9.0, "C"), (18.0, "B"), (27.0, "A"), (34.0, "C")])
        foreign = _foreign(plan, ("Foe1", "Foe2", "Foe3"))
        idle = [("idle", _lobby(plan, -12.0, plan.duration + 3.0), plan.t_a)]
        for local in "ABC":
            ql = []
            exp, rec, mg = mrun(plan, local=local, extra=foreign + idle, qlog=ql)
            self.assertExact(exp, rec, local)
            self.assertLess(ql[0], 0.5 * plan.hz, ql)
            info = mg.done_info[rec["id"]]
            expected = (
                {"Partner", "Third"}
                if local == "A"
                else ({"Hunter", "Third"} if local == "B" else {"Hunter", "Partner"})
            )
            self.assertEqual(set(info["peer_names"]), expected)
            self.assertEqual(info["sources"], 6)

    def test_live_names_drop_a_partner_that_left(self):
        seen = {}

        def probe(mg, tq):
            for at in (15.0, 32.0):
                if at <= tq and at not in seen:
                    seen[at] = mg.live_names()

        mrun(mkplan(3), keep={"C": lambda tq: tq < 20.0}, probe=probe)
        self.assertEqual(seen[15.0], ["Partner", "Third"])
        self.assertEqual(seen[32.0], ["Partner"])

    def test_many_foreign_sources_stay_cheap(self):
        plan = mkplan(3)
        foreign = []
        for j in range(5):
            foreign += [
                (f"{sid}{j}", s, t)
                for sid, s, t in _foreign(replace(plan, seed=plan.seed + j), (f"X{j}a", f"X{j}b", f"X{j}c"))
            ]
        t0 = time.time()
        exp, rec, _mg = mrun(plan, local="A", extra=foreign)
        self.assertExact(exp, rec)
        self.assertLess(time.time() - t0, 20.0)


class MultiFuzzTests(MultiBase):
    def _random_plan(self, seed):
        rnd = random.Random(seed)
        n = rnd.choice((3, 4))
        labels = "ABCD"[:n]
        owners = [(0.0, rnd.choice(labels))]
        t = 0.0
        for _ in range(rnd.randrange(2, 7)):
            t += rnd.uniform(1.5, 8.0)
            if t > 36:
                break
            if rnd.random() < 0.25:
                owners.append((round(t, 3), None))
                t += rnd.uniform(0.02, 0.5)
            owners.append((round(t, 3), rnd.choice(labels)))
        perms = {}
        for c in labels[1:]:
            if rnd.random() < 0.5:
                p = list(range(n))
                rnd.shuffle(p)
                perms[c] = tuple(p) + tuple(range(n, 4))
        plan = Plan(
            **dict(
                SHORT,
                duration=rnd.choice((30.0, 40.0)),
                hz=rnd.choice((50.0, 60.0)),
                names=NAMES[:n],
                owners=owners,
                seed=rnd.randrange(10000),
                latency=rnd.choice((0.05, 0.15, 0.4)),
                sync_every=rnd.choice((0.0, 0.5, 1.0)),
                hit_every=rnd.choice((0.2, 0.55)),
                perms=perms,
                timer_skew_x=(rnd.choice((0, 1)), rnd.choice((0, -1))),
                node_seen=rnd.choice((0.0, 0.6)),
            )
        )
        return plan, rnd.choice(labels), rnd.choice((0.05, 0.1, 0.5, 1.0))

    def _fuzz(self, seeds):
        for seed in seeds:
            plan, local, delay = self._random_plan(seed)
            with self.subTest(seed=seed, local=local, delay=delay, owners=plan.owners):
                exp, rec, _mg = mrun(plan, local=local, delay=delay)
                self.assertExact(exp, rec)

    def test_random_ownership_plans(self):
        self._fuzz(range(20))

    @slow
    def test_random_ownership_plans_many(self):
        self._fuzz(range(20, 340))


LATE_OWNERS = ((0.0, "A"), (10.0, "B"), (20.0, "C"))


class LateDataTests(MultiBase):
    def test_partners_stalled_at_quest_start_after_a_long_idle_stay_exact(self):
        plan = mkplan(3, owners=list(LATE_OWNERS), duration=30.0, lobby_s=12.0, first_hit=0.3)
        for local in "ABC":
            with self.subTest(local=local):
                exp, rec, _mg = mrun(plan, local=local, stall=(-0.5, 1.8))
                self.assertExact(exp, rec)

    def test_partners_stalled_mid_quest_stay_exact(self):
        plan = mkplan(3, owners=list(LATE_OWNERS), duration=30.0)
        for local in "ABC":
            for stall in ((9.0, 11.5), (19.5, 22.2)):
                with self.subTest(local=local, stall=stall):
                    exp, rec, _mg = mrun(plan, local=local, stall=stall)
                    self.assertExact(exp, rec)

    def _quest(self, t0, n, acc0=0):
        plan = mkplan(2, duration=n / 50.0 + 1.0)
        qs = [s for s in views_n(plan)[0][1] if s.overlay == "game_task.ovl"][:n]
        out = []
        for k, s in enumerate(qs):
            m = replace(s.monsters[0], acc=[acc0 + k, 0, 0, 0])
            out.append(replace(s, t=t0 + k / 50.0, monsters=[m]))
        return out

    def test_buffered_quest_data_survives_a_later_idle_sample(self):
        mg = LinkMerger(Config(), log=QUIET)
        qs = self._quest(100.0, 20)
        for s in qs:
            mg.add_peer(0, s, s.t, "p")
        mg.add_peer(0, Sample(t=qs[-1].t + 0.02, overlay="lobby_task.ovl"), qs[-1].t + 0.02, "p")
        sc = mg.srcs["p"]
        sc.al.offset, sc.al.spread = 0.0, 0.0
        self.assertIs(mg._peer_at(sc, qs[10].t + 0.001), qs[10])
        self.assertIsNone(mg._peer_at(sc, qs[-1].t + 0.05))

    def test_pairing_never_goes_back_when_the_offset_moves(self):
        mg = LinkMerger(Config(), log=QUIET)
        qs = self._quest(100.0, 20)
        for s in qs:
            mg.add_peer(0, s, s.t, "p")
        sc = mg.srcs["p"]
        sc.al.offset, sc.al.spread = 0.0, 0.0
        self.assertIs(mg._peer_at(sc, qs[10].t + 0.001), qs[10])
        sc.al.offset = 0.03
        self.assertIs(mg._peer_at(sc, qs[10].t + 0.021), qs[10])
        self.assertIs(mg._peer_at(sc, qs[12].t + 0.031), qs[12])


if __name__ == "__main__":
    unittest.main()
