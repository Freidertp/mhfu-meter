from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import addrs
from .model import HunterS, MonsterS, NodeS, Sample

QUEST = addrs.OVERLAY_QUEST
LOBBY = "lobby_task.ovl"

Hit = tuple[float, int, int, int, int, str | None, int]


@dataclass
class Plan:
    duration: float = 100.0
    hz: float = 60.0
    species: int = 51
    max_hp: int = 7000
    defmult: float = 0.95
    names: tuple[str, ...] = ("Hunter", "Partner")
    weapons: tuple[str, ...] = ("hbg", "hammer")
    owners: list[tuple[float, str]] = field(default_factory=lambda: [(0.0, "A"), (25.0, "B"), (55.0, "A"), (70.0, "B")])
    hit_every: float = 0.55
    seed: int = 7
    latency: float = 0.15
    sync_every: float = 0.5
    node_seen: float = 0.6
    t_a: float = 1000.0
    t_b: float = 52000.25
    wall: float = 1.8e9
    wall_skew_b: float = 0.8
    timer_skew_b: int = 0
    lobby_s: float = 1.0
    swap_b_index: bool = False
    kill: bool = True


def truth(plan: Plan) -> tuple[list[Hit], list[int]]:
    rnd = random.Random(plan.seed)
    hits: list[Hit] = []
    hp = plan.max_hp
    per = [0, 0, 0, 0]
    t = 1.5
    while t < plan.duration - 2.0 and hp > 0:
        h = rnd.randrange(2)
        raw = rnd.randrange(18, 112)
        motion = rnd.choice((20, 45, 52, 100))
        owner = owner_at(plan, t)
        dmg = min(max(1, int(raw * plan.defmult)), hp)
        if owner is not None:
            hp -= dmg
            per[h] += dmg
        hits.append((t, h, raw, motion, 1, owner, dmg))
        t += plan.hit_every * (0.5 + rnd.random())
        t = round(t * plan.hz) / plan.hz + 0.25 / plan.hz
        if not plan.kill and hp < plan.max_hp * 0.2:
            break
    return hits, per


def owner_at(plan: Plan, t: float) -> str | None:
    cur: str | None = None
    for t0, o in plan.owners:
        if t >= t0:
            cur = o
    return cur


def _hidx(plan: Plan, console: str, h: int) -> int:
    return 1 - h if (console == "B" and plan.swap_b_index) else h


def views(plan: Plan) -> tuple[list[Sample], list[Sample], list[int], list[Hit]]:
    hits, per = truth(plan)
    return _view(plan, "A", hits), _view(plan, "B", hits), per, hits


def _view(plan: Plan, me: str, hits: list[Hit]) -> list[Sample]:
    dt = 1.0 / plan.hz
    t0 = plan.t_a if me == "A" else plan.t_b
    wall0 = plan.wall + (plan.wall_skew_b if me == "B" else 0.0)
    mptr = 0x09D00000 if me == "A" else 0x09D04440
    hptrs = [0x09C80000 + 0x2000 * i + (0 if me == "A" else 0x10000) for i in range(2)]
    local = 0 if me == "A" else 1
    if plan.swap_b_index and me == "B":
        local = 0
    out: list[Sample] = []
    n_lobby = int(plan.lobby_s * plan.hz)
    for k in range(n_lobby):
        tq = -plan.lobby_s + k * dt
        out.append(Sample(t=t0 + tq, overlay=LOBBY, wall=wall0 + tq))
    acc = [0, 0, 0, 0]
    hp_view = plan.max_hp
    applied: list[tuple[float, int, str | None]] = []
    hi = 0
    n = int(plan.duration * plan.hz)
    node_n = 0
    seen_rnd = random.Random(plan.seed * 31 + (1 if me == "B" else 2))
    for k in range(n):
        tq = k * dt
        pending = [0] * 8
        flag = 0
        node: NodeS | None = None
        while hi < len(hits) and hits[hi][0] <= tq:
            th, h, raw, motion, dtype, owner, dmg = hits[hi]
            hi += 1
            hh = _hidx(plan, me, h)
            node_n += 1
            if owner != me and seen_rnd.random() >= plan.node_seen:
                applied.append((th + dt, dmg, owner))
                continue
            node = NodeS(
                owner_ptr=hptrs[hh],
                owner_class=0,
                owner_hunter_index=hh,
                motion=motion,
                dtype=dtype,
                crit_bits=0,
                ko=0,
                ptr=0x09E20000 + 0x40 * (node_n % 64),
            )
            if owner == me:
                pending[h % 8] += raw
                acc[hh] += raw
                flag = 2
            applied.append((th + dt, dmg, owner))
        hp = plan.max_hp
        for ta, dmg, owner in applied:
            if owner is None:
                continue
            if owner == me:
                vis = ta
            else:
                vis = ta + plan.latency
                if plan.sync_every > 0:
                    vis = (int(vis / plan.sync_every) + 1) * plan.sync_every
            if vis <= tq:
                hp -= dmg
        hp_view = max(0, hp)
        own = 1 if owner_at(plan, tq) == me else 0
        timer = 90000 - int(tq * 30) + (plan.timer_skew_b if me == "B" else 0)
        hunters: list[HunterS] = []
        for i in range(2):
            gi = 1 - i if (me == "B" and plan.swap_b_index) else i
            hunters.append(
                HunterS(
                    index=i,
                    ptr=hptrs[i],
                    vtable=addrs.HUNTER_VTABLE,
                    hp=100,
                    state=0,
                    section=92,
                    weapon=plan.weapons[gi],
                    name=plan.names[gi],
                    drawn=1,
                    max_hp=100,
                )
            )
        mon = MonsterS(
            ptr=mptr,
            species=plan.species,
            hp=hp_view,
            max_hp=plan.max_hp,
            defmult=plan.defmult,
            pending=pending,
            hit_flag=flag,
            acc=list(acc),
            node=node,
            owned=own,
            section=92,
        )
        out.append(
            Sample(
                t=t0 + tq,
                overlay=QUEST,
                timer=timer,
                reward=2700,
                local=local,
                hunters=hunters,
                monsters=[mon],
                quest_state=1,
                penalty=900,
                wall=wall0 + tq,
            )
        )
    for k in range(n_lobby):
        tq = plan.duration + k * dt
        out.append(Sample(t=t0 + tq, overlay=LOBBY, wall=wall0 + tq))
    return out
