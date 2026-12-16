from __future__ import annotations

import random
import threading
import time
from datetime import datetime, timedelta
from typing import Any

Quest = dict[str, Any]
Hit = dict[str, Any]
Snapshot = dict[str, Any]

ENDED_HOLD_S = 14.0
VILLAGE_S = 6.0
FORCEABLE = ("no_emulator", "no_game", "unsupported", "village", "quest", "ended")

_TARGETS = [
    [("Cephadrome", 8, 1679)],
    [("Rathalos", 11, 2210), ("Rathian", 1, 1850)],
    [("Diablos", 14, 2480)],
]
_WPN = [("hammer", "lbg"), ("gs", "bow"), ("ls", "hbg"), ("sns", "lance"), ("db", "gl"), ("hh", "hammer")]
_MOTIONS = {
    "hammer": ((52, 5), (20, 4), (100, 2), (10, 2), (40, 1), (76, 1)),
    "gs": ((48, 5), (36, 3), (65, 2), (80, 1), (110, 1)),
    "ls": ((33, 4), (28, 3), (20, 2), (23, 2), (35, 2), (36, 1), (40, 1)),
    "sns": ((14, 4), (12, 3), (8, 2), (27, 2), (18, 1), (15, 1)),
    "db": ((18, 3), (19, 2), (15, 2), (8, 3), (13, 2), (24, 1), (33, 1), (40, 1)),
    "hh": ((27, 4), (12, 2), (15, 1), (48, 3), (26, 1), (38, 1), (43, 1)),
    "lance": ((23, 4), (28, 3), (30, 2), (20, 2), (40, 1)),
    "gl": ((26, 4), (30, 3), (18, 2), (34, 1)),
    "lbg": ((43, 3), (29, 3), (23, 3), (11, 2), (13, 2), (6, 1), (9, 1)),
    "hbg": ((43, 3), (29, 3), (23, 3), (11, 2), (13, 2), (6, 1), (9, 1)),
    "bow": ((43, 3), (29, 3), (23, 3), (11, 2), (13, 2), (6, 1), (9, 1)),
}
_IMPACT = ("hammer", "hh")
_WEAPONS = {"h0": "hammer", "h1": "lbg"}
_CAPTURE = {8: (20.0, 50.0), 11: (20.0, 30.0), 1: (20.0, 30.0), 14: (20.0, 30.0)}
_NAMES = {"h0": "Hunter", "h1": "Partner"}
_SOURCES = {
    "h0": ("player", "Hunter", True),
    "h1": ("player", "Partner", False),
    "poison": ("poison", "Poison", False),
    "monster": ("monster", "Monster", False),
}


def _gen_quest(n: int) -> Quest:
    rnd = random.Random(1000 + n)
    targets = _TARGETS[n % len(_TARGETS)]
    pools: list[list[Any]] = [[name, sp, mhp] for name, sp, mhp in targets]
    wp = _WPN[n % len(_WPN)]
    wpn = {"h0": wp[0], "h1": wp[1]}
    hits: list[Hit] = []
    nxt = {"h0": 1.0, "h1": 2.0}
    mean = {"h0": 2.0, "h1": 2.8}
    faint_t = 14.0 + rnd.random() * 8
    poison_from, poison_to = 18.0, 40.0
    next_poison = poison_from
    next_mon = 25.0
    pi = 0
    t = 0.0
    pre = 120 if n % 3 == 0 else 0
    left = pools[0][2] - pre
    while pi < len(pools):
        cand = [(nxt["h0"], "h0"), (nxt["h1"], "h1"), (next_poison, "poison"), (next_mon, "monster")]
        t, src = min(cand)
        if src in ("h0", "h1"):
            nxt[src] = t + mean[src] * (0.6 + 0.8 * rnd.random())
            if src == "h1" and faint_t <= t < faint_t + 6:
                continue
            motion = rnd.choices([m for m, _ in _MOTIONS[wpn[src]]], [w for _, w in _MOTIONS[wpn[src]]])[0]
            raw = int(motion * (1.0 + 0.3 * rnd.random())) + rnd.randint(0, 4)
            crit = 1 if rnd.random() < 0.12 else (-1 if rnd.random() < 0.06 else 0)
            if crit == 1:
                raw = int(raw * 1.25)
            elif crit == -1:
                raw = int(raw * 0.8)
            dmg = max(1, int(raw * 0.95))
            part = rnd.randint(0, 7)
            impact = wpn[src] in _IMPACT
            dtype = 1 if impact else 3
            ko = int(raw * 0.25) if impact else 0
        elif src == "poison":
            next_poison = t + 3.0 if t < poison_to else 1e9
            raw, dmg, part, motion, dtype, crit, ko = 0, rnd.randint(8, 14), -1, 0, 0, 0, 0
        else:
            next_mon = t + 14.0 + rnd.random() * 8
            raw, dmg, part, motion, dtype, crit, ko = 0, rnd.randint(40, 90), 2, 0, 0, 0, 0
        dmg = min(dmg, left)
        if dmg <= 0:
            continue
        syn = n % 3 == 1 and src == "h1" and t < 25.0
        if syn:
            motion, dtype, crit, ko = 0, 0, 0, 0
        hits.append(
            {
                "t": round(t, 1),
                "source": src,
                "syn": syn,
                "sec": 1 + int(t // 40) % 6,
                "ps": rnd.randint(2, 8) if src in ("h0", "h1") and rnd.random() < 0.3 else 0,
                "label": _SOURCES[src][1],
                "weapon": _WEAPONS.get(src),
                "monster": pools[pi][0],
                "part": part,
                "raw": raw,
                "dmg": dmg,
                "motion": motion,
                "dtype": dtype,
                "crit": crit,
                "ko": ko,
                "_pi": pi,
            }
        )
        left -= dmg
        if left <= 0:
            pools[pi].append(t)
            pi += 1
            if pi < len(pools):
                left = pools[pi][2]
    if pre:
        hits.insert(
            0,
            {
                "t": 0.0,
                "source": "h1",
                "syn": False,
                "sec": 0,
                "ps": 0,
                "label": "Partner",
                "weapon": None,
                "monster": pools[0][0],
                "part": 3,
                "raw": 0,
                "dmg": pre,
                "motion": 0,
                "dtype": 0,
                "crit": 0,
                "ko": 0,
                "_pi": 0,
                "pre": True,
            },
        )
    for h in hits:
        h["weapon"] = {"h0": wp[0], "h1": wp[1]}.get(h["source"])
    q = {
        "n": n,
        "pools": pools,
        "hits": hits,
        "faint_t": faint_t,
        "weapons": {"h0": wp[0], "h1": wp[1]},
        "duration": t,
        "enraged": [(30.0, 52.0), (60.0, 80.0)],
    }
    _gen_taken(q, random.Random(2000 + n))
    return q


def _gen_taken(q: Quest, rnd: random.Random) -> None:
    pools, ft = q["pools"], q["faint_t"]
    evs: list[dict[str, Any]] = []
    for h in (0, 1):
        t, hp = 9.0 + 3 * h + rnd.random() * 4, 100
        fainted = False
        while t < q["duration"]:
            if h == 1 and not fainted and t >= ft - 14:
                break
            pi = min(len(pools) - 1, sum(1 for p in pools if len(p) > 3 and p[3] < t))
            d = -rnd.choice([18, 22, 26, 35, 42, 55])
            hp = max(5, hp + d)
            evs.append(
                {
                    "t": round(t, 1),
                    "h": h,
                    "kind": "hit",
                    "d": d,
                    "hp": hp,
                    "sec": 1 + int(t // 40) % 6,
                    "m": None,
                    "_pi": pi,
                    "src": "infer",
                }
            )
            if hp < 60 and rnd.random() < 0.7:
                gain = min(100 - hp, rnd.choice([20, 30]))
                hp += gain
                evs.append(
                    {
                        "t": round(t + 3.0, 1),
                        "h": h,
                        "kind": "heal",
                        "d": gain,
                        "hp": hp,
                        "sec": 0,
                        "m": None,
                        "_pi": pi,
                        "src": "infer",
                    }
                )
            t += 7 + rnd.random() * 9
        if h == 1:
            hp = max(30, min(hp, 70))
            pi = min(len(pools) - 1, sum(1 for p in pools if len(p) > 3 and p[3] < ft))
            for dt_, d in ((-6.0, -(hp - 12)), (-2.1, -25), (0.0, -40)):
                hp = max(0, hp + d)
                evs.append(
                    {
                        "t": round(ft + dt_, 1),
                        "h": 1,
                        "kind": "hit",
                        "d": d,
                        "hp": hp,
                        "sec": 3,
                        "m": None,
                        "_pi": pi,
                        "src": "infer",
                    }
                )
    evs.sort(key=lambda e: e["t"])
    q["taken"] = evs
    fe = [e for e in evs if e["h"] == 1 and e["t"] <= ft]
    q["faint_log"] = fe[-8:]


def _mkey(i: int) -> str:
    return f"{0x090C7AE0 + i * 0x4000:08x}#{i + 1}"


def _log_hit(h: Hit) -> dict[str, Any]:
    pi = h["_pi"]
    src = h["source"]
    out = {
        "t": h["t"],
        "src": src,
        "m": _mkey(pi),
        "part": h["part"],
        "raw": h["raw"],
        "dmg": h["dmg"],
        "mot": h["motion"],
        "dt": h["dtype"],
        "crit": h["crit"],
        "ko": h["ko"],
        "pre": bool(h.get("pre")),
        "syn": h["syn"],
        "est": h["syn"],
        "sec": h["sec"],
        "hpb": h["hpb"],
    }
    if h.get("ps") and not h.get("pre"):
        out["st"] = {"s1": h["ps"]}
        out["kov"] = h["ko"]
    return out


def _prep(q: Quest) -> Quest:
    if "loghits" in q:
        return q
    pools = q["pools"]
    left = [p[2] for p in pools]
    for h in q["hits"]:
        h["hpb"] = left[h["_pi"]]
        left[h["_pi"]] -= h["dmg"]
    q["loghits"] = [_log_hit(h) for h in q["hits"]]
    curves: list[list[list[float]]] = []
    for i, p in enumerate(pools):
        hp, pts, last = p[2], [[0.0, p[2]]], -1.0
        for h in q["hits"]:
            if h["_pi"] != i:
                continue
            hp -= h["dmg"]
            if h["t"] - last >= 0.5 or hp <= 0:
                pts.append([h["t"], max(hp, 0)])
                last = h["t"]
        curves.append(pts)
    q["curves"] = curves
    t_end = q["duration"]
    ev: list[list[Any]] = []
    pool0 = pools[0]
    mid = (pool0[3] if len(pool0) > 3 else t_end) * 0.5
    for t, kind, detail, src in (
        (mid * 0.5, "break", 1, "h0"),
        (mid, "stun", None, "h0"),
        (mid * 1.4, "break", 3, "h1"),
        (mid * 1.7, "stun", None, "h1"),
        (mid * 0.8, "poison", None, "h1"),
    ):
        ev.append([round(t, 1), kind, detail, src])
    ev.sort()
    q["events"] = ev
    return q


class DemoEngine:
    def __init__(self, fast: float = 1.0, skip: float = 0.0) -> None:
        self._skip = skip
        self._t0 = time.monotonic() - skip
        self._fast = fast
        self._forced: str | None = None
        self._lock = threading.Lock()
        self._cache: dict[int, Quest] = {}
        self._recs: dict[tuple[str, bool], dict[str, Any]] = {}
        self._wall0 = datetime.now()

    def start(self) -> None:
        self._t0 = time.monotonic() - self._skip
        self._wall0 = datetime.now()

    def stop(self) -> None:
        pass

    def force_status(self, status: str | None) -> None:
        if status is not None and status not in FORCEABLE:
            raise ValueError(status)
        with self._lock:
            self._forced = status

    def snapshot(self) -> Snapshot:
        with self._lock:
            forced = self._forced
        now = (time.monotonic() - self._t0) * self._fast
        if forced in ("no_emulator", "no_game", "unsupported", "village"):
            return self._empty(forced)
        n, phase, t = self._locate(now, forced)
        if phase == "village":
            return self._empty("village")
        return self._quest_snapshot(n, t, ended=(phase == "ended"))

    def _done(self) -> int:
        now = (time.monotonic() - self._t0) * self._fast
        n, phase, _ = self._locate(now, self._forced)
        done = n + (1 if phase in ("ended", "village") else 0)
        if self._forced in ("village", "no_emulator", "no_game", "unsupported"):
            done = max(done, 1)
        return done

    _PAST: tuple[tuple[int, str], ...] = ((60, "clear"), (61, "clear"), (62, "fail"), (63, "clear"))

    def _catalog(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for n in range(self._done() - 1, -1, -1):
            q = self._quest(n)
            out.append(
                {
                    "id": self._qid(n),
                    "n": n,
                    "t_end": q["duration"] + 2.0,
                    "outcome": "clear",
                    "when": self._wall0 + timedelta(minutes=n),
                    "old": False,
                }
            )
        for k in range(3, -1, -1):
            n, outcome = self._PAST[k]
            rnd = random.Random(k)
            when = self._wall0 - timedelta(hours=3 * (k + 1), minutes=rnd.randint(0, 50))
            q = self._quest(n)
            out.append(
                {
                    "id": when.strftime("%Y%m%d-%H%M%S"),
                    "n": n,
                    "outcome": outcome,
                    "when": when,
                    "t_end": q["duration"] * (0.55 if outcome == "fail" else 1.0) + 2.0,
                    "old": k == 2,
                }
            )
        return out

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        return [self._summary(e) for e in self._catalog()][:limit]

    def load_quest(self, quest_id: str) -> dict[str, Any]:
        for e in self._catalog():
            if e["id"] == quest_id:
                return self._record(e)
        raise KeyError(quest_id)

    def session(self) -> list[dict[str, Any]]:
        return [
            self._record(e)
            for e in reversed(self._catalog())
            if not e["old"] and e["id"] == self._qid(e["n"]) and e["when"] >= self._wall0
        ]

    def _quest(self, n: int) -> Quest:
        if n not in self._cache:
            self._cache[n] = _prep(_gen_quest(n))
        return self._cache[n]

    def _locate(self, now: float, forced: str | None) -> tuple[int, str, float]:
        n, start = 0, 0.0
        while True:
            q = self._quest(n)
            dur = q["duration"] + 2.0
            if forced == "quest":
                return n, "quest", (now - start) % dur if now >= start else 0.0
            if forced == "ended":
                return n, "ended", dur
            if now < start + dur:
                return n, "quest", now - start
            if now < start + dur + ENDED_HOLD_S:
                return n, "ended", dur
            if now < start + dur + ENDED_HOLD_S + VILLAGE_S:
                return n, "village", 0.0
            start += dur + ENDED_HOLD_S + VILLAGE_S
            n += 1

    @staticmethod
    def _empty(status: str) -> Snapshot:
        return {
            "status": status,
            "quest": None,
            "monsters": [],
            "sources": [],
            "totals": {"damage": 0, "dps": 0.0, "combat_s": 0.0},
            "hits": [],
            "compare": None,
            "log": None,
        }

    def _log(self, q: Quest, t: float, outcome_dead: bool) -> dict[str, Any]:
        pools = q["pools"]
        hits = [h for h, raw in zip(q["loghits"], q["hits"]) if raw["t"] <= t]
        mons: dict[str, dict[str, Any]] = {}
        active = next((i for i, p in enumerate(pools) if len(p) < 4 or p[3] > t), len(pools) - 1)
        for i, p in enumerate(pools):
            mine = [h for h in hits if h["m"] == _mkey(i) and not h["pre"]]
            dead = len(p) > 3 and p[3] <= t
            rage: list[list[Any]] = []
            if i == 0:
                for a, b in q["enraged"]:
                    if a <= t:
                        rage.append([a, b if b <= t else None])
            pts = [pt for pt in q["curves"][i] if pt[0] <= t]
            hp_now = pts[-1][1] if pts else p[2]
            if not dead and (not pts or pts[-1][0] < t):
                pts = [*pts, [round(t, 1), hp_now]]
            cap, limp = _CAPTURE.get(p[1], (20.0, 30.0))
            m = {
                "name": p[0],
                "species": p[1],
                "large": True,
                "max_hp": p[2],
                "first_t": mine[0]["t"] if mine else None,
                "death_t": p[3] if dead else None,
                "rage": rage,
                "hp": pts,
                "capture_pct": cap,
                "limp_pct": limp,
                "capturable": (not dead) and 100.0 * hp_now / p[2] <= cap,
            }
            if i == active or dead:
                stuns = [e[0] for e in q["events"] if e[1] == "stun"]
                prev = max([x for x in stuns if x <= t] or [0.0])
                nxt = min([x for x in stuns if x > t] or [q["duration"]])
                kf = 0.95 * (t - prev) / max(nxt - prev, 1.0)
                pf = 0.9 * ((t + 8.0) % 25.0) / 25.0
                qf = (t % 60) / 60.0
                m["status"] = {
                    "poison": {
                        "acc": int(70 * qf),
                        "thr": 100,
                        "count": 1 if t > q["events"][-1][0] else 0,
                        "active": False,
                    },
                    "ko": {
                        "acc": int(80 * kf),
                        "thr": 80,
                        "count": len(stuns) - len([x for x in stuns if x > t]),
                        "active": False,
                    },
                    "s1": {"acc": int(60 * pf), "thr": 60, "count": 0, "active": False},
                    "s2": {"acc": 0, "thr": 0, "count": 0, "active": False},
                }
                brk = [e for e in q["events"] if e[1] == "break" and e[0] <= t]
                m["parts"] = [
                    {
                        "i": 1,
                        "dur": 40,
                        "max": 120,
                        "count": 1 if any(e[2] == 1 for e in brk) else 0,
                        "broken": any(e[2] == 1 for e in brk),
                        "t": next((e[0] for e in brk if e[2] == 1), None),
                        "src": "h0",
                    },
                    {
                        "i": 3,
                        "dur": 90,
                        "max": 100,
                        "count": 2 if any(e[2] == 3 for e in brk) else 0,
                        "broken": any(e[2] == 3 for e in brk),
                        "t": next((e[0] for e in brk if e[2] == 3), None),
                        "src": "h1",
                    },
                    {"i": 5, "dur": 70, "max": 100, "count": 0, "broken": False, "t": None, "src": None},
                ]
                m["events"] = [e for e in q["events"] if e[0] <= t]
            mons[_mkey(i)] = m
        first = hits[0]["t"] if hits else 0.0

        def drawn(f: float) -> float:
            return round(max(0.0, min(t, q["duration"]) - first) * f, 1) if hits else 0.0

        hunters = {
            "0": {"weapon": q["weapons"]["h0"], "name": "Hunter", "local": True, "hp_max": 100, "drawn_s": drawn(0.72)},
            "1": {
                "weapon": q["weapons"]["h1"],
                "name": "Partner",
                "local": False,
                "hp_max": 100,
                "drawn_s": drawn(0.55) if q["n"] % 3 != 2 else None,
            },
        }
        taken: list[dict[str, Any]] = []
        for e in q["taken"]:
            if e["t"] <= t:
                d = {k: v for k, v in e.items() if k != "_pi"}
                d["m"] = _mkey(e["_pi"])
                taken.append(d)
        faints: list[dict[str, Any]] = []
        if t >= q["faint_t"]:
            fl = [{k: v for k, v in e.items() if k != "_pi"} | {"m": _mkey(e["_pi"])} for e in q["faint_log"]]
            faints.append(
                {"t": round(q["faint_t"], 1), "index": 1, "m": _mkey(active if not outcome_dead else 0), "log": fl}
            )
        return {"v": 1, "hits": hits, "monsters": mons, "hunters": hunters, "taken": taken, "faints": faints}

    def _quest_snapshot(self, n: int, t: float, ended: bool) -> Snapshot:
        q = self._quest(n)
        hits = [h for h in q["hits"] if h["t"] <= t]
        dmg_by_pool: dict[int, int] = {}
        stats: dict[str, dict[str, int]] = {}
        live_hits = [h for h in hits if not h.get("pre")]
        first = live_hits[0]["t"] if live_hits else 0.0
        end_t = min(t, q["duration"])
        combat = max(end_t - first, 1.0) if live_hits else 0.0
        for h in hits:
            dmg_by_pool[h["_pi"]] = dmg_by_pool.get(h["_pi"], 0) + h["dmg"]
            s = stats.setdefault(h["source"], {"damage": 0, "hits": 0, "max_hit": 0, "crits": 0, "live": 0, "est": 0})
            s["damage"] += h["dmg"]
            if h.get("syn"):
                s["est"] += h["dmg"]
            if not h.get("pre"):
                s["live"] += h["dmg"]
                s["hits"] += 1
                if not h.get("syn"):
                    s["max_hit"] = max(s["max_hit"], h["dmg"])
                s["crits"] += 1 if h["crit"] == 1 else 0
        total = sum(s["damage"] for s in stats.values())
        sources: list[dict[str, Any]] = []
        for sid, s in sorted(stats.items(), key=lambda kv: -kv[1]["damage"]):
            kind, label, local = _SOURCES[sid]
            sources.append(
                {
                    "id": sid,
                    "kind": kind,
                    "label": label,
                    "local": local,
                    "damage": s["damage"],
                    "pct": round(100.0 * s["damage"] / total, 1),
                    "dps": round(s["live"] / combat, 1) if combat else 0.0,
                    "hits": s["hits"],
                    "max_hit": s["max_hit"],
                    "avg_hit": round(s["live"] / s["hits"], 1) if s["hits"] else 0.0,
                    "crits": s["crits"],
                    "est_damage": s["est"],
                    "weapon": q["weapons"].get(sid),
                    "name": _NAMES.get(sid),
                }
            )
        monsters: list[dict[str, Any]] = []
        enraged = any(a <= t < b for a, b in q["enraged"])
        left = next((int(b - t) + 1 for a, b in q["enraged"] if a <= t < b), None)
        poisoned = any(h["source"] == "poison" and 0 <= t - h["t"] < 4 for h in q["hits"])
        active = next((i for i, p in enumerate(q["pools"]) if p[2] - dmg_by_pool.get(i, 0) > 0), -1)
        for i, p in enumerate(q["pools"]):
            hp = p[2] - dmg_by_pool.get(i, 0)
            pct = round(100.0 * hp / p[2], 1)
            cap, limp = _CAPTURE.get(p[1], (20.0, 30.0))
            monsters.append(
                {
                    "key": _mkey(i),
                    "species": p[1],
                    "name": p[0],
                    "large": True,
                    "hp": hp,
                    "max_hp": p[2],
                    "pct": pct,
                    "enraged": enraged and i == active and not ended,
                    "rage_s": left if enraged and i == active and not ended else None,
                    "poisoned": poisoned and i == active and not ended,
                    "dead": hp <= 0,
                    "capture_pct": cap,
                    "limp_pct": limp,
                    "capturable": hp > 0 and pct <= cap,
                    "area": ("Area 7", "Area 8", "Camp")[int(t / 20) % 3]
                    if hp > 0 and i == active and not ended
                    else None,
                    "target": (int(t / 7) % 2) if hp > 0 and i == active and not ended else None,
                    "target_label": (
                        ("Hunter", "Partner")[int(t / 7) % 2] if hp > 0 and i == active and not ended else None
                    ),
                }
            )
        carts = 1 if t >= q["faint_t"] else 0
        outcome = "clear" if ended else None
        quest = {
            "id": self._qid(n),
            "elapsed_s": round(min(t, q["duration"] + 2.0), 1),
            "timer_left_s": round(3000 - t, 1),
            "carts": carts,
            "outcome": outcome,
            "players": 2,
            "owned": n % 3 != 1,
        }
        compare = {"best_time_s": 402.0 if n == 0 else 255.0, "last_time_s": 455.0, "runs": 3 + n}
        return {
            "status": "ended" if ended else "quest",
            "quest": quest,
            "monsters": monsters,
            "sources": sources,
            "totals": {
                "damage": total,
                "dps": round(sum(s["live"] for s in stats.values()) / combat, 1) if combat else 0.0,
                "combat_s": round(combat, 1),
            },
            "hits": [{k: v for k, v in h.items() if k not in ("_pi", "ps")} for h in live_hits[-50:]],
            "compare": compare,
            "log": self._log(q, t, ended),
            "link": {
                "configured": True,
                "state": "on",
                "peer": "Partner",
                "peers": ["Partner"],
                "count": 1,
                "full": False,
                "merged": True,
                "label": "Link: Partner",
                "error": None,
                "rtt_ms": 40,
            },
        }

    def _qid(self, n: int) -> str:
        return (self._wall0 + timedelta(minutes=n)).strftime("%Y%m%d-%H%M%S")

    def _summary(self, e: dict[str, Any]) -> dict[str, Any]:
        rec = self._record(e)
        return {
            k: rec[k]
            for k in (
                "id",
                "started",
                "duration_s",
                "outcome",
                "carts",
                "targets",
                "target_species",
                "players",
                "total_damage",
            )
        }

    def _record(self, e: dict[str, Any]) -> dict[str, Any]:
        key = (e["id"], e["old"])
        if key in self._recs:
            return self._recs[key]
        n, q = e["n"], self._quest(e["n"])
        snap = self._quest_snapshot(n, e["t_end"], ended=True)
        if e["outcome"] == "fail":
            for m in snap["monsters"]:
                m["dead"] = False
        players = [
            {
                "label": s["label"],
                "name": s.get("name"),
                "local": s["local"],
                "damage": s["damage"],
                "pct": s["pct"],
                "dps": s["dps"],
                "hits": s["hits"],
                "max_hit": s["max_hit"],
                "weapon": s.get("weapon"),
            }
            for s in snap["sources"]
            if s["kind"] == "player"
        ]
        rec = {
            "id": e["id"],
            "started": e["when"].isoformat(timespec="seconds"),
            "duration_s": round(e["t_end"] - 2.0, 1),
            "outcome": e["outcome"],
            "carts": snap["quest"]["carts"],
            "targets": [p[0] for p in q["pools"]],
            "target_species": [p[1] for p in q["pools"]],
            "players": players,
            "total_damage": snap["totals"]["damage"],
            "sources": snap["sources"],
            "monsters": snap["monsters"],
            "hits": [
                {
                    "t": h["t"],
                    "source": h["source"],
                    "label": h["label"],
                    "weapon": h["weapon"],
                    "monster": h["monster"],
                    "part": h["part"],
                    "raw": h["raw"],
                    "dmg": h["dmg"],
                    "motion": h["motion"],
                    "dtype": h["dtype"],
                    "crit": h["crit"],
                    "ko": h["ko"],
                    "pre": bool(h.get("pre")),
                    "synced": h["syn"],
                    "est": h["syn"],
                }
                for h in q["hits"]
                if h["t"] <= e["t_end"]
            ],
            "faints": [{"t": f["t"], "index": f["index"]} for f in snap["log"]["faints"]],
            "log": snap["log"],
        }
        if e["old"]:
            rec.pop("log")
            for pl, lab in zip(rec["players"], ("You", "P2")):
                pl.pop("name"), pl.pop("local")
                pl["label"] = lab
            for sr, lab in zip([x for x in rec["sources"] if x["kind"] == "player"], ("You", "P2")):
                sr["label"] = lab
                sr["name"] = None
            for h in rec["hits"]:
                h["label"] = {"h0": "You", "h1": "P2"}.get(h["source"], h["label"])
        self._recs[key] = rec
        return rec
