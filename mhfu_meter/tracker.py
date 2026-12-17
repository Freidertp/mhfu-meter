from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict

from . import addrs
from . import ammo as ammo_mod
from .areas import area_label
from .config import Config
from .model import HunterS, MonsterS, NodeS, Sample
from .names import is_large, species_name

FPS = addrs.FRAMES_PER_SEC


QUEST_LIMIT_STEP = 5 * 60 * FPS
FRESH_FRAMES = 5 * FPS


def joined_mid_quest(timer: int) -> bool:
    return timer > 0 and (-timer) % QUEST_LIMIT_STEP > FRESH_FRAMES


def capture_info(
    species: int, r: float | None, cap_byte: int, hp: int, max_hp: int
) -> tuple[float | None, float | None, bool]:
    if r is None or not r > 0:
        return None, None, False
    v = max(0, cap_byte)
    mod = 1.0 if v < 8 else (0.5 if v < 16 else (0.6 if v < 24 else 0.5))
    limp = round(100 * r * mod, 1)
    if species in addrs.NOT_CAPTURABLE:
        return limp, None, False
    ratio = (r + 0.1) * mod
    return limp, round(100 * ratio, 1), 0 < hp <= int(max_hp * ratio)


def _crit_sign(crit_bits: int) -> int:
    return 1 if crit_bits & 0x80 else (-1 if crit_bits & 0x40 else 0)


class Hit:
    __slots__ = (
        "ammo",
        "crit",
        "dmg",
        "dot",
        "dtype",
        "est",
        "hpb",
        "i",
        "ko",
        "kov",
        "monster",
        "motion",
        "ms",
        "part",
        "pre",
        "raw",
        "sec",
        "source",
        "st",
        "synced",
        "t",
    )

    t: float
    source: str
    monster: str
    part: int
    raw: int
    dmg: int
    motion: int
    dtype: int
    crit: int
    ko: int
    pre: bool
    synced: bool
    sec: int
    hpb: int
    est: bool
    i: int
    kov: int | None
    st: dict[str, int] | None
    ms: int
    ammo: int | None
    dot: bool

    def __init__(
        self,
        t: float,
        source: str,
        monster: str,
        part: int = -1,
        raw: int = 0,
        dmg: int = 0,
        motion: int = 0,
        dtype: int = 0,
        crit: int = 0,
        ko: int = 0,
        pre: bool = False,
        synced: bool = False,
        sec: int = 0,
        hpb: int = 0,
    ) -> None:
        self.t = t
        self.source = source
        self.monster = monster
        self.part = part
        self.raw = raw
        self.dmg = dmg
        self.motion = motion
        self.dtype = dtype
        self.crit = crit
        self.ko = ko
        self.pre = pre
        self.synced = synced
        self.est = False
        self.sec = sec
        self.hpb = hpb
        self.i = -1
        self.kov = None
        self.st = None
        self.ms = 0
        self.ammo = None
        self.dot = False


HP_GAP = 0.5
HP_MAX_PTS = 1500
HEAL_MERGE_S = 1.5
FAINT_LOG_N, FAINT_LOG_S = 8, 60.0


class HunterState(TypedDict):
    vtable: int
    fainted: bool
    pending: bool
    weapon: str | None
    name: str | None
    hp: int | None
    hpmax: int
    drawn_s: float
    drawn_seen: bool
    drawn: int | None
    last_ev: int | None
    ammo: int | None
    ammo_t: float | None
    ammo_prev: int | None


class Track:
    def __init__(self, s: MonsterS, seq: int, gen: int, slot: int) -> None:
        self.ptr, self.species, self.max_hp = s.ptr, s.species, s.max_hp
        self.key = f"{s.ptr:08x}#{gen}"
        self.seq, self.slot = seq, slot
        self.large = is_large(s.species)
        self.name = species_name(s.species)
        self.hp = self.hp_last = s.hp
        self.acc = [0] * 4
        self.pend = [0] * 8
        self.credit = 0
        self.unexplained = 0
        self.nonhunter_node = False
        self.unexpl_owner: int | None = None
        self.unexpl_node: tuple[int, int] | None = None
        self.last_hunter_hit: Hit | None = None
        self.present = True
        self.section = s.section
        self.owned = s.owned
        self.events: list[list[Any]] = []
        self.node_ptr = 0
        self.enraged = self.poisoned = False
        self.fresh = True
        self.first_t: float | None = None
        self.death_t: float | None = None
        self.rage: list[list[float | None]] = []
        self.rage_left = 0
        self.hp_pts: list[list[float]] = []
        self.hp_gap = HP_GAP
        self.last_t = 0.0
        self.st_prev = list(s.st_pend)
        self.fl_prev: dict[str, bool] = {}
        self.procs: dict[str, int] = {}
        self.bu: dict[str, dict[str, int]] = {k: {} for k in addrs.ST_ORDER}
        self.sevents: list[list[Any]] = []
        self.pshare: dict[str, int] = {}
        self.pcum = 0
        self.pgiven: dict[str, int] = {}
        self.pedge = False
        self.status_out: dict[str, dict[str, Any]] = {}
        self.parts_out: list[dict[str, Any]] = []
        self.skey: tuple[Any, ...] | None = None
        self.pmax: dict[int, int] = {}
        self.pcount: dict[int, int] = {}
        self.pbroken: dict[int, bool] = {}
        self.pdone: set[int] = set()
        self.pt: dict[int, float | None] = {}
        self.psrc: dict[int, str | None] = {}
        self.part_last: dict[int, str] = {}
        self.limp_r, self.cap_byte = s.limp_r, s.cap_byte
        self.target = s.target

    @property
    def dead(self) -> bool:
        return self.hp <= 0


class Quest:
    def __init__(self, s: Sample) -> None:
        self.wall = s.wall
        self.id = datetime.fromtimestamp(s.wall).strftime("%Y%m%d-%H%M%S")
        self.t0 = self.last_t = s.t
        self.timer_start = self.last_timer = s.timer
        self.reward_start = self.reward = s.reward
        self.qstate_last = s.quest_state
        self.qstate_cleared = False
        self.qend = 0
        self.local = s.local
        self.cur_hunters: list[HunterS] = []
        pen = s.penalty
        seed = round((3 * pen - s.reward) / pen) if pen > 0 else 0
        self.carts_seed = seed if 0 <= seed <= 3 else 0
        self.raw_sum = [0.0] * 4
        self.mot_sum = [0.0] * 4
        self.hunters: dict[int, HunterState] = {}
        self.max_players = 0
        self.faints: list[dict[str, Any]] = []
        self.hits: list[Hit] = []
        self.hit_cache: list[dict[str, Any]] = []
        self.shots: list[dict[str, Any]] = []
        self.hit_dirty: set[int] = set()
        self.taken: list[dict[str, Any]] = []
        self.tracks: dict[int, Track] = {}
        self.retired: list[Track] = []
        self.gens: dict[int, int] = {}
        self.seq = 0
        self.combat_start: float | None = None
        self.all_dead_t: float | None = None
        self.outcome: str | None = None
        self.captured = False
        self.end_t: float | None = None
        self.timer_zero = False
        self.joined = False
        self.cut = False

    @property
    def carts(self) -> int:
        return self.carts_seed + len(self.faints)


class Tracker:
    def __init__(self, config: Config | None = None) -> None:
        self.cfg = config or Config()
        self.q: Quest | None = None
        self.last: Quest | None = None
        self.offline: str | None = None
        self._finished: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.detect_join = False
        self._seen_out = False

    def set_history(self, summaries: list[dict[str, Any]]) -> None:
        self.history = list(summaries)

    def pop_finished(self) -> list[dict[str, Any]]:
        out, self._finished = self._finished, []
        return out

    def set_offline(self, status: str | None, t: float | None = None, cut: bool = False) -> None:
        if self.q:
            if cut:
                self.q.cut = True
            self._end(t)
        self.offline = status
        self._seen_out = False

    def feed(self, s: Sample) -> None:
        self.offline = None
        if s.overlay != addrs.OVERLAY_QUEST:
            self._seen_out = True
            if self.q:
                self._end(s.t)
            return
        q = self.q
        if q and s.timer > q.last_timer + 3 * FPS and s.timer > 0:
            self._end(s.t)
            q = None
        if q is None:
            if not s.hunters:
                return
            q = self.q = Quest(s)
            q.joined = self.detect_join and not self._seen_out and joined_mid_quest(s.timer)
            self._seen_out = True
            self.last = None
        dt = s.t - q.last_t
        q.last_t = s.t
        q.last_timer = s.timer
        q.reward = s.reward
        q.local = s.local
        q.qstate_last = s.quest_state
        if s.quest_end:
            q.qend = s.quest_end
        if s.quest_state == 2:
            q.qstate_cleared = True
        if s.timer <= 0 < q.timer_start:
            q.timer_zero = True
        if s.hunters:
            q.cur_hunters = s.hunters
        self._hunters(q, s, dt)
        seen = set()
        for slot, m in enumerate(s.monsters):
            seen.add(m.ptr)
            self._monster(q, m, slot, s.t)
        for ptr, tr in q.tracks.items():
            if ptr not in seen:
                tr.present = False
        self._combat_state(q, s.t)

    def _hunters(self, q: Quest, s: Sample, dt: float = 0.0) -> None:
        window = q.combat_start is not None and q.all_dead_t is None and 0 < dt <= 2.0
        for h in s.hunters:
            state = q.hunters.setdefault(
                h.index,
                {
                    "vtable": h.vtable,
                    "fainted": h.hp <= 0 or h.state == 3,
                    "pending": False,
                    "weapon": None,
                    "name": None,
                    "hp": None,
                    "hpmax": 0,
                    "drawn_s": 0.0,
                    "drawn_seen": False,
                    "drawn": None,
                    "last_ev": None,
                    "ammo": None,
                    "ammo_t": None,
                    "ammo_prev": None,
                },
            )
            state["drawn"] = h.drawn
            if h.drawn is not None:
                state["drawn_seen"] = True
                if h.drawn and window:
                    state["drawn_s"] += dt
            state["vtable"] = h.vtable
            if h.ammo is not None and h.ammo != state["ammo"]:
                state["ammo_prev"], state["ammo"], state["ammo_t"] = state["ammo"], h.ammo, s.t
            if h.weapon:
                state["weapon"] = h.weapon
            if isinstance(h.name, str) and h.name.strip():
                state["name"] = h.name.strip()
            down = h.hp <= 0 or h.state == 3
            if h.max_hp:
                state["hpmax"] = max(state["hpmax"], h.max_hp)
            elif h.hp > 0:
                state["hpmax"] = max(state["hpmax"], h.hp)
            rel_t = round(s.t - q.t0, 2)
            if not state["fainted"]:
                old, new = state["hp"], max(h.hp, 0)
                if old is not None and new < old:
                    self._taken(q, state, h, rel_t, "hit", new - old, new)
                elif old is not None and new > old and not down:
                    last = state["last_ev"]
                    ev = q.taken[last] if last is not None else None
                    if last is not None and ev and ev["kind"] == "heal" and rel_t - ev["t"] < HEAL_MERGE_S:
                        q.taken[last] = dict(ev, t=rel_t, d=ev["d"] + new - old, hp=new, sec=h.section)
                    else:
                        self._taken(q, state, h, rel_t, "heal", new - old, new)
            state["hp"] = max(h.hp, 0)
            if down and not state["fainted"] and h.vtable == addrs.HUNTER_VTABLE:
                fatal = q.taken[state["last_ev"]] if state["last_ev"] is not None else None
                if fatal and not (fatal["kind"] == "hit" and fatal["hp"] == 0 and fatal["t"] == rel_t):
                    fatal = None
                evs = [e for e in q.taken if e["h"] == h.index and e["t"] >= rel_t - FAINT_LOG_S][-FAINT_LOG_N:]
                q.faints.append({"t": rel_t, "index": h.index, "m": fatal["m"] if fatal else None, "log": evs})
            state["fainted"] = down
        n = sum(1 for state in q.hunters.values() if state["vtable"] == addrs.HUNTER_VTABLE)
        q.max_players = max(q.max_players, n, len(s.hunters))

    def _taken(self, q: Quest, state: HunterState, h: HunterS, t: float, kind: str, d: int, hp: int) -> None:
        m, how = None, "infer"
        if kind == "hit":
            if h.hit_by is not None and h.hit_by in q.tracks:
                m, how = q.tracks[h.hit_by].key, "node"
            elif h.section:
                c = [x for x in q.tracks.values() if x.large and not x.dead and x.present and x.section == h.section]
                m = c[0].key if len(c) == 1 else None
        q.taken.append({"t": t, "h": h.index, "kind": kind, "d": d, "hp": hp, "sec": h.section, "m": m, "src": how})
        state["last_ev"] = len(q.taken) - 1

    def _monster(self, q: Quest, s: MonsterS, slot: int, t: float) -> None:
        tr = q.tracks.get(s.ptr)
        if tr is not None:
            reborn = s.hp >= s.max_hp and s.hp > tr.hp_last and not any(s.acc) and any(tr.acc)
            if tr.species != s.species or tr.max_hp != s.max_hp or reborn:
                q.retired.append(tr)
                tr = None
        if tr is None:
            gen = q.gens[s.ptr] = q.gens.get(s.ptr, 0) + 1
            q.seq += 1
            tr = q.tracks[s.ptr] = Track(s, q.seq, gen, slot)
        tr.present = True
        tr.slot = slot
        tr.section = s.section
        tr.owned = s.owned
        was_enraged = tr.enraged
        tr.enraged = bool(s.flags & addrs.ENRAGED_BIT)
        tr.rage_left = s.rage
        tr.last_t = tt = round(t - q.t0, 2)
        if tr.enraged and not was_enraged:
            tr.rage.append([tt, None])
        elif was_enraged and not tr.enraged and tr.rage and tr.rage[-1][1] is None:
            tr.rage[-1] = [tr.rage[-1][0], tt]
        tr.poisoned = bool(s.status_flags & addrs.POISON_BIT)
        counted = tr.large or self.cfg.include_small
        hp = max(s.hp, 0)

        nptr = s.node.ptr if s.node is not None else 0
        if (
            s.owned == 0
            and s.node is not None
            and s.node.owner_class == 0
            and 0 <= s.node.owner_hunter_index <= 3
            and nptr != tr.node_ptr
        ):
            n = s.node
            tr.events.append([t, n.owner_hunter_index, n.motion, n.dtype, _crit_sign(n.crit_bits), False])
        tr.node_ptr = nptr
        tr.events = [e for e in tr.events if t - e[0] <= 4.0]

        if tr.fresh:
            tr.fresh = False
            if counted:
                self._seed(q, tr, s, t)
            tr.acc = [a if a < 0x8000 else 0 for a in s.acc]
            tr.pend = list(s.pending)
            tr.hp = tr.hp_last = hp
            self._curve(tr, tt, hp)
            self._status_and_parts(q, tr, s, tt, [], True)
            return

        dsum = 0
        new_hits = []
        for i in range(4):
            d = (s.acc[i] - tr.acc[i]) & 0xFFFF
            if d >= 0x8000:
                d = s.acc[i]
            if d > 0:
                dsum += d
                dmg = min(max(1, int(d * s.defmult)), max(0, tr.hp_last - tr.credit))
                if dmg > 0 and counted:
                    h = self._hit(q, tr, f"h{i}", t, d, dmg, s)
                    tr.credit += dmg
                    tr.last_hunter_hit = h
                    new_hits.append(h)
        tr.acc = list(s.acc)

        grow = sum(max(0, a - b) for a, b in zip(s.pending, tr.pend))
        fresh_unexpl = max(0, grow - dsum)
        tr.unexplained = max(0, tr.unexplained + grow - dsum)
        tr.pend = list(s.pending)
        if s.node is not None and s.node.owner_class != 0:
            tr.nonhunter_node = True
        elif fresh_unexpl > 0 and s.node is not None and 0 <= s.node.owner_hunter_index <= 3:
            tr.unexpl_owner = s.node.owner_hunter_index
            tr.unexpl_node = (s.node.motion, s.node.dtype)

        if hp < tr.hp_last:
            lost = tr.hp_last - hp
            matched = min(lost, tr.credit)
            tr.credit -= matched
            rest = lost - matched
            if rest > 0 and counted:
                self._unmatched_loss(q, tr, s, t, rest, matched, fresh_unexpl)
        tr.hp = tr.hp_last = hp
        self._curve(tr, tt, hp)

        if s.hit_flag == 0 and not any(s.pending):
            tr.credit = 0
            if tr.unexplained == 0:
                tr.unexpl_owner = None
        self._status_and_parts(q, tr, s, tt, new_hits, False)

    def _unmatched_loss(
        self, q: Quest, tr: Track, s: MonsterS, t: float, rest: int, matched: int, fresh_unexpl: int
    ) -> None:
        if tr.poisoned and tr.fl_prev.get("poison") is False and not tr.pedge and "poison" in tr.bu:
            self._poison_start(tr)
            tr.pedge = True
        evs = [e for e in tr.events if not e[5]] if s.owned == 0 else []
        if evs and not tr.poisoned and not any(s.pending):
            self._split(q, tr, t, rest, evs)
        elif rest <= 2 and matched > 0 and tr.unexplained == 0 and not tr.poisoned and tr.last_hunter_hit is not None:
            tr.last_hunter_hit.dmg += rest
            q.hit_dirty.add(tr.last_hunter_hit.i)
        else:
            if tr.nonhunter_node:
                src = "monster"
            elif tr.unexpl_owner is not None and tr.unexplained > 0 and s.owned != 0 and not tr.poisoned:
                src = f"h{tr.unexpl_owner}"
            elif tr.unexplained > 0:
                src = "monster"
            elif tr.poisoned:
                src = "poison"
            else:
                src = self._remote_source(q, s)
            if src.startswith("h"):
                h = self._hit(q, tr, src, t, 0, rest, None)
                h.synced = True
                if tr.unexpl_node is not None and src == f"h{tr.unexpl_owner}":
                    h.motion, h.dtype = tr.unexpl_node
            elif src == "poison":
                self._poison_hits(q, tr, t, rest)
            else:
                self._hit(q, tr, src, t, rest, rest, None)
            waiting = any(s.pending)
            tr.unexplained = fresh_unexpl if waiting else 0
            tr.unexpl_owner = tr.unexpl_owner if waiting and fresh_unexpl else None
            tr.nonhunter_node = bool(waiting and s.node is not None and s.node.owner_class != 0)

    def _status_and_parts(self, q: Quest, tr: Track, s: MonsterS, tt: float, hits: list[Hit], first: bool) -> None:
        tr.limp_r, tr.cap_byte = s.limp_r, s.cap_byte
        tr.target = s.target
        cur, prev = list(s.st_pend), tr.st_prev
        tr.st_prev = cur
        if not first and s.owned and hits:
            self._attribute(tr, hits, cur, prev)
        elif not first and s.owned and s.node is not None:
            self._status_shot(q, tr, s.node, tt, cur, prev)
        if not s.status and not s.parts:
            return
        key = (
            s.status_flags,
            s.part_mode,
            s.broken,
            tuple((k, tuple(v)) for k, v in s.status.items()),
            tuple(tuple(p) for p in s.parts),
        )
        if key == tr.skey:
            return
        tr.skey = key
        new_events: list[list[Any]] = []
        if s.status:
            new_events += self._track_status(tr, s, tt)
        new_events += self._track_parts(tr, s, tt)
        if new_events:
            tr.sevents = tr.sevents + new_events

    def _track_status(self, tr: Track, s: MonsterS, tt: float) -> list[list[Any]]:
        new_events: list[list[Any]] = []
        out: dict[str, dict[str, Any]] = {}
        for slot, (_ao, _to, bit) in addrs.ST_PAIRS.items():
            if slot not in s.status:
                continue
            active = bool(s.status_flags & bit)
            was = tr.fl_prev.get(slot)
            if active and was is False:
                tr.procs[slot] = tr.procs.get(slot, 0) + 1
                bu = tr.bu[slot]
                if slot == "poison" and tr.pedge:
                    bu = tr.pshare
                who = max(bu, key=lambda k: bu[k]) if bu else None
                new_events.append([tt, "stun" if slot == "ko" else slot, None, who])
                if slot == "poison" and not tr.pedge:
                    self._poison_start(tr)
                tr.pedge = False
                tr.bu[slot] = {}
            tr.fl_prev[slot] = active
            acc, thr = s.status[slot][0], s.status[slot][1]
            out[slot] = {"acc": acc, "thr": thr, "count": tr.procs.get(slot, 0), "active": active}
        tr.status_out = out
        return new_events

    def _track_parts(self, tr: Track, s: MonsterS, tt: float) -> list[list[Any]]:
        entries: list[tuple[int, list[int]]] = []
        if s.part_mode in (8, 9):
            entries = [(i, p) for i, p in enumerate(s.parts[: addrs.PART_N]) if p[0]]
        elif s.part_mode == 1 and s.parts:
            entries = [(-1, s.parts[0])]
        new_events: list[list[Any]] = []
        if not entries:
            return new_events
        parts_out = []
        for i, (_act, dur, cnt) in entries:
            broken = i >= 0 and bool(s.broken >> i & 1)
            tr.pmax[i] = max(tr.pmax.get(i, dur), dur)
            prev_count, prev_broken = tr.pcount.get(i), tr.pbroken.get(i)
            if prev_count is None:
                if broken or cnt > 0:
                    tr.pdone.add(i)
                    tr.pt[i], tr.psrc[i] = None, None
            else:
                risen = broken and not prev_broken
                if i not in tr.pdone and (risen or cnt > prev_count):
                    tr.pdone.add(i)
                    tr.pt[i], tr.psrc[i] = tt, tr.part_last.get(i)
                if risen:
                    new_events.append([tt, "break", i, tr.psrc.get(i) if i in tr.psrc else tr.part_last.get(i)])
            tr.pcount[i], tr.pbroken[i] = cnt, broken
            parts_out.append(
                {
                    "i": i,
                    "dur": dur,
                    "max": tr.pmax[i],
                    "count": cnt,
                    "broken": broken,
                    "t": tr.pt.get(i),
                    "src": tr.psrc.get(i),
                }
            )
        tr.parts_out = parts_out
        return new_events

    @staticmethod
    def _split_int(total: int, weights: list[int]) -> list[int]:
        tot = sum(weights)
        base = [int(total * w / tot) for w in weights]
        left = total - sum(base)
        for k in sorted(range(len(weights)), key=lambda j: -(total * weights[j] / tot - base[j]))[:left]:
            base[k] += 1
        return base

    def _status_shot(self, q: Quest, tr: Track, node: NodeS, tt: float, cur: list[int], prev: list[int]) -> None:
        if node.owner_class != 0 or not 0 <= node.owner_hunter_index <= 3:
            return
        src = f"h{node.owner_hunter_index}"
        ammo = self._ammo_at(q, src, q.t0 + tt)
        if ammo is None:
            return
        gains: dict[str, int] = {}
        for k, name in enumerate(addrs.ST_ORDER):
            if name == "ko":
                continue
            g = cur[k] - prev[k] if cur[k] >= prev[k] else cur[k]
            if g > 0 and ammo_mod.plausible(ammo, name):
                gains[name] = g
                tr.bu[name][src] = tr.bu[name].get(src, 0) + g
        if gains:
            q.shots.append({"t": tt, "src": src, "m": tr.key, "ammo": ammo, "st": gains})

    def _attribute(self, tr: Track, hits: list[Hit], cur: list[int], prev: list[int]) -> None:
        gains: dict[str, int] = {}
        for k, name in enumerate(addrs.ST_ORDER):
            gains[name] = max(0, cur[k] - prev[k] if cur[k] >= prev[k] else cur[k])
        node_hit = next((h for h in hits if h.motion or h.dtype or h.ko), hits[-1])
        ko_weights = [max(0, h.ko) for h in hits]
        if gains["ko"] <= 0:
            shares = [0] * len(hits)
        elif sum(ko_weights) > 0:
            shares = self._split_int(gains["ko"], ko_weights)
        else:
            shares = [gains["ko"] if h is node_hit else 0 for h in hits]
        for h, v in zip(hits, shares):
            h.kov = v
            if v:
                tr.bu["ko"][h.source] = tr.bu["ko"].get(h.source, 0) + v
        for slot in ("poison", "s1", "s2", "s4"):
            if gains[slot] > 0:
                st = dict(node_hit.st or {})
                st[slot] = st.get(slot, 0) + gains[slot]
                node_hit.st = st
                tr.bu[slot][node_hit.source] = tr.bu[slot].get(node_hit.source, 0) + gains[slot]

    def _curve(self, tr: Track, tt: float, hp: int) -> None:
        pts = tr.hp_pts
        dead = hp <= 0
        if dead and tr.death_t is None:
            tr.death_t = tt
        if pts and pts[-1][1] == hp:
            return
        if pts and not dead and tt - pts[-1][0] < tr.hp_gap:
            return
        pts.append([tt, hp])
        if len(pts) > HP_MAX_PTS:
            tr.hp_pts = [*pts[:-1:2], pts[-1]]
            tr.hp_gap *= 2

    def _remote_source(self, q: Quest, s: MonsterS) -> str:
        players = [h for h in q.cur_hunters if h.vtable == addrs.HUNTER_VTABLE]
        if len(players) < 2 or s.owned != 0 or any(s.pending):
            return "other"
        cands = [h for h in players if h.index != q.local]
        return f"h{cands[0].index}" if len(players) == 2 and len(cands) == 1 else "remote"

    def _weight(self, q: Quest, i: int) -> float:
        known = [q.raw_sum[k] / q.mot_sum[k] for k in range(4) if q.mot_sum[k] > 0]
        if q.mot_sum[i] > 0:
            return q.raw_sum[i] / q.mot_sum[i]
        return sum(known) / len(known) if known else 1.0

    def _split(self, q: Quest, tr: Track, t: float, amount: int, evs: list[list[Any]]) -> None:
        weights: dict[int, float] = {}
        for e in evs:
            weights[e[1]] = weights.get(e[1], 0.0) + max(e[2], 1) * self._weight(q, e[1])
            e[5] = True
        tot = sum(weights.values())
        base = {i: int(amount * v / tot) for i, v in weights.items()}
        left = amount - sum(base.values())
        for i in sorted(weights, key=lambda k: -(amount * weights[k] / tot - base[k]))[:left]:
            base[i] += 1
        shares = {i: v for i, v in base.items() if v > 0}
        for i, v in sorted(shares.items()):
            h = self._hit(q, tr, f"h{i}", t, 0, v, None)
            h.synced = True
            h.est = len(shares) > 1
            mine = [e for e in evs if e[1] == i]
            if len(mine) == 1:
                h.motion, h.dtype, h.crit = mine[0][2], mine[0][3], mine[0][4]

    def _seed(self, q: Quest, tr: Track, s: MonsterS, t: float) -> None:
        raws = [(i, a) for i, a in enumerate(s.acc) if 0 < a < 0x8000]
        if not raws:
            return
        dmgs = [max(1, int(a * s.defmult)) for _, a in raws]
        lost = max(0, s.max_hp - max(s.hp, 0))
        total = sum(dmgs)
        if total > lost:
            dmgs = [d * lost // total for d in dmgs]
        for (i, a), d in zip(raws, dmgs):
            if d > 0:
                self._add(q, Hit(t - q.t0, f"h{i}", tr.key, -1, a, d, pre=True, sec=s.section, hpb=tr.max_hp))

    AMMO_FLIGHT_S = 0.5

    @staticmethod
    def _hunter_of(q: Quest, src: str) -> HunterState | None:
        return q.hunters.get(int(src[1:])) if src[:1] == "h" and src[1:].isdigit() else None

    def _ammo_at(self, q: Quest, src: str, t: float) -> int | None:
        hs = self._hunter_of(q, src)
        if not hs or hs["ammo"] is None:
            return None
        if hs["ammo_prev"] is not None and hs["ammo_t"] is not None and t - hs["ammo_t"] < self.AMMO_FLIGHT_S:
            return hs["ammo_prev"]
        return hs["ammo"]

    def _hit(self, q: Quest, tr: Track, src: str, t: float, raw: int, dmg: int, s: MonsterS | None) -> Hit:
        h = Hit(t - q.t0, src, tr.key, raw=raw, dmg=dmg, sec=tr.section, hpb=tr.hp_last)
        h.ammo = self._ammo_at(q, src, t)
        if s is not None:
            h.ms = s.status_flags & 0x0A
        if tr.first_t is None:
            tr.first_t = round(t - q.t0, 2)
        if s is not None:
            n = s.node
            if n is not None and n.owner_class == 0 and src == f"h{n.owner_hunter_index}":
                h.motion, h.dtype, h.ko = n.motion, n.dtype, n.ko
                h.crit = _crit_sign(n.crit_bits)
            best = max(range(8), key=lambda k: s.pending[k] - tr.pend[k])
            if s.pending[best] - tr.pend[best] > 0:
                h.part = best
                if src[:1] == "h":
                    tr.part_last[best] = src
        if s is not None and src[0] == "h" and h.motion > 0:
            i = int(src[1:])
            q.raw_sum[i] += raw
            q.mot_sum[i] += h.motion
        if q.combat_start is None:
            q.combat_start = t
        self._add(q, h)
        return h

    @staticmethod
    def _poison_start(tr: Track) -> None:
        tr.pshare = {k: v for k, v in tr.bu["poison"].items() if v > 0 and k[:1] == "h"}
        tr.pcum, tr.pgiven = 0, {}
        tr.bu["poison"] = {}

    def _poison_hits(self, q: Quest, tr: Track, t: float, amount: int) -> None:
        share = tr.pshare
        if not share:
            self._hit(q, tr, "poison", t, amount, amount, None)
            return
        tot = float(sum(share.values()))
        gives: dict[str, int] = {}
        for _ in range(amount):
            tr.pcum += 1
            k = max(sorted(share), key=lambda j: share[j] * tr.pcum / tot - tr.pgiven.get(j, 0))
            tr.pgiven[k] = tr.pgiven.get(k, 0) + 1
            gives[k] = gives.get(k, 0) + 1
        for k, v in sorted(gives.items()):
            h = self._hit(q, tr, k, t, 0, v, None)
            h.synced, h.dot, h.est, h.ammo = True, True, len(share) > 1, None

    @staticmethod
    def _add(q: Quest, h: Hit) -> None:
        h.i = len(q.hits)
        q.hits.append(h)

    def _combat_state(self, q: Quest, t: float) -> None:
        large = [x for x in list(q.tracks.values()) + q.retired if x.large]
        if large and all(x.dead for x in large):
            if q.all_dead_t is None:
                q.all_dead_t = t
        else:
            q.all_dead_t = None

    def _end(self, t: float | None) -> None:
        q = self.q
        if q is None:
            return
        q.end_t = q.last_t
        large = [x for x in list(q.tracks.values()) + q.retired if x.large]
        if q.carts >= 3 or q.timer_zero or q.qend == 5:
            q.outcome = "fail"
        elif q.qend == 7:
            q.outcome = "abandoned"
        elif q.qstate_cleared or (large and all(x.dead for x in large)):
            q.outcome = "clear"
        else:
            q.outcome = "ended"
        q.captured = bool(
            q.outcome == "clear"
            and large
            and any(not x.dead for x in large)
            and all(x.dead or x.procs.get("s1", 0) > 0 for x in large)
        )
        self.q = None
        self.last = q
        if q.hits or q.faints or large:
            self._finished.append(self.build_record(q))

    def _cur(self) -> Quest | None:
        return self.q or self.last

    def _label(self, q: Quest, src: str) -> tuple[str, str, bool]:
        if src == "poison":
            return "poison", "Poison", False
        if src == "monster":
            return "monster", "Monsters", False
        if src == "other":
            return "other", "Other", False
        if src == "remote":
            return "remote", "Others", False
        i = int(src[1:])
        hs = q.hunters.get(i)
        name = hs["name"] if hs else None
        if hs and hs["vtable"] != addrs.HUNTER_VTABLE:
            return "comrade", name or "Felyne", False
        if i == q.local:
            return "player", name or self.cfg.names.get("you", "You"), True
        return "player", name or self.cfg.names.get(f"p{i + 1}", f"P{i + 1}"), False

    def _name(self, q: Quest, src: str) -> str | None:
        hs = self._hunter_of(q, src)
        return (hs["name"] if hs else None) or None

    def _weapon(self, q: Quest, src: str) -> str | None:
        hs = self._hunter_of(q, src)
        return (hs["weapon"] if hs else None) or None

    def _combat_s(self, q: Quest) -> float:
        if q.combat_start is None:
            return 0.0
        end = q.all_dead_t if q.all_dead_t is not None else (q.end_t if q.end_t is not None else q.last_t)
        return max(0.0, end - q.combat_start)

    def _sources(self, q: Quest) -> tuple[list[dict[str, Any]], int, float]:
        combat = self._combat_s(q)
        agg: dict[str, dict[str, int]] = {}
        for h in q.hits:
            a = agg.setdefault(
                h.source, {"damage": 0, "live": 0, "hits": 0, "max": 0, "crits": 0, "ad": 0, "an": 0, "est": 0}
            )
            a["damage"] += h.dmg
            if not h.pre:
                a["live"] += h.dmg
                a["hits"] += not h.dot
                if not h.synced:
                    a["max"] = max(a["max"], h.dmg)
                    a["ad"] += h.dmg
                    a["an"] += 1
                a["crits"] += h.crit == 1
            if h.est:
                a["est"] += h.dmg
        total = sum(a["damage"] for a in agg.values())
        out: list[dict[str, Any]] = []
        for src, a in agg.items():
            if a["damage"] <= 0:
                continue
            kind, label, local = self._label(q, src)
            out.append(
                {
                    "id": src,
                    "kind": kind,
                    "label": label,
                    "local": local,
                    "damage": a["damage"],
                    "pct": round(100.0 * a["damage"] / total, 1) if total else 0.0,
                    "dps": round(a["live"] / max(combat, 1.0), 2) if combat > 0 else 0.0,
                    "hits": a["hits"],
                    "max_hit": a["max"],
                    "avg_hit": round(a["ad"] / a["an"], 1) if a["an"] else 0.0,
                    "est_damage": a["est"],
                    "crits": a["crits"],
                    "name": self._name(q, src) if kind == "player" else None,
                    "weapon": self._weapon(q, src) if kind in ("player", "comrade") else None,
                }
            )
        out.sort(key=lambda d: -d["damage"])
        return out, total, combat

    def _monsters(self, q: Quest) -> list[dict[str, Any]]:
        everyone = sorted(list(q.tracks.values()) + q.retired, key=lambda x: (not x.large, x.seq))
        out = []
        for m in everyone:
            if not (m.large or (self.cfg.include_small and m.present)):
                continue
            hp = max(m.hp, 0)
            limp_pct, capture_pct, capturable = capture_info(m.species, m.limp_r, m.cap_byte, hp, m.max_hp)
            out.append(
                {
                    "key": m.key,
                    "species": m.species,
                    "name": m.name,
                    "large": m.large,
                    "hp": hp,
                    "max_hp": m.max_hp,
                    "pct": round(100.0 * hp / m.max_hp, 1) if m.max_hp else 0.0,
                    "enraged": m.enraged,
                    "poisoned": m.poisoned,
                    "dead": m.dead,
                    "rage_s": -(-m.rage_left // FPS) if m.enraged and 0 < m.rage_left <= 1 << 14 else None,
                    "limp_pct": limp_pct,
                    "capture_pct": capture_pct,
                    "capturable": capturable,
                    "area": area_label(m.section) if m.present and not m.dead else None,
                    "target": self._target(q, m),
                    "target_label": self._target_label(q, m),
                }
            )
        return out

    def _target(self, q: Quest, m: Track) -> int | None:
        i = m.target
        if i is None or m.dead or not m.present or i not in q.hunters:
            return None
        return i

    def _target_label(self, q: Quest, m: Track) -> str | None:
        i = self._target(q, m)
        return None if i is None else self._label(q, f"h{i}")[1]

    def _names(self, q: Quest) -> dict[str, str]:
        return {m.key: m.name for m in list(q.tracks.values()) + q.retired}

    def _hit_dict(self, q: Quest, h: Hit, names: dict[str, str]) -> dict[str, Any]:
        _, label, _ = self._label(q, h.source)
        return {
            "t": round(h.t, 1),
            "source": h.source,
            "label": label,
            "monster": names.get(h.monster, ""),
            "part": h.part,
            "raw": h.raw,
            "dmg": h.dmg,
            "motion": h.motion,
            "dtype": h.dtype,
            "crit": h.crit,
            "ko": h.ko,
            "synced": h.synced,
            "est": h.est,
            "weapon": self._weapon(q, h.source),
            "ammo": h.ammo,
        }

    @staticmethod
    def _log_hit(h: Hit) -> dict[str, Any]:
        d: dict[str, Any] = {
            "t": round(h.t, 2),
            "src": h.source,
            "m": h.monster,
            "part": h.part,
            "raw": h.raw,
            "dmg": h.dmg,
            "mot": h.motion,
            "dt": h.dtype,
            "crit": h.crit,
            "ko": h.ko,
            "pre": h.pre,
            "syn": h.synced,
            "est": h.est,
            "sec": h.sec,
            "hpb": h.hpb,
        }
        if h.ammo is not None:
            d["ammo"] = h.ammo
        if h.ms:
            d["ms"] = h.ms
        if h.dot:
            d["dot"] = 1
        if h.kov is not None:
            d["kov"] = h.kov
        if h.st:
            d["st"] = dict(h.st)
        return d

    def _log(self, q: Quest) -> dict[str, Any]:
        cache, hits = q.hit_cache, q.hits
        for i in q.hit_dirty:
            if i < len(cache):
                cache[i] = self._log_hit(hits[i])
        q.hit_dirty.clear()
        for i in range(len(cache), len(hits)):
            cache.append(self._log_hit(hits[i]))
        mons: dict[str, dict[str, Any]] = {}
        for m in list(q.tracks.values()) + q.retired:
            if not (m.large or (self.cfg.include_small and m.present)):
                continue
            hp = max(m.hp, 0)
            pts = list(m.hp_pts)
            if not pts or pts[-1][1] != hp or pts[-1][0] < m.last_t:
                pts.append([m.last_t, hp])
            mons[m.key] = {
                "name": m.name,
                "species": m.species,
                "large": m.large,
                "max_hp": m.max_hp,
                "first_t": m.first_t,
                "death_t": m.death_t,
                "rage": list(m.rage),
                "hp": pts,
            }
            if m.status_out:
                mons[m.key]["status"] = {k: dict(v) for k, v in m.status_out.items()}
            if m.parts_out:
                mons[m.key]["parts"] = [dict(p) for p in m.parts_out]
            if m.sevents:
                mons[m.key]["events"] = [list(e) for e in m.sevents]
            limp_pct, capture_pct, capturable = capture_info(m.species, m.limp_r, m.cap_byte, hp, m.max_hp)
            mons[m.key].update({"limp_pct": limp_pct, "capture_pct": capture_pct, "capturable": capturable})
        hunters = {}
        for i, st in q.hunters.items():
            hunters[str(i)] = {
                "weapon": st.get("weapon"),
                "name": st.get("name"),
                "local": i == q.local,
                "felyne": st.get("vtable", addrs.HUNTER_VTABLE) != addrs.HUNTER_VTABLE,
                "hp_max": st["hpmax"] or None,
                "drawn_s": round(st["drawn_s"], 1) if st["drawn_seen"] else None,
            }
        out: dict[str, Any] = {
            "v": 1,
            "hits": list(cache),
            "shots": list(q.shots),
            "monsters": mons,
            "hunters": hunters,
            "taken": list(q.taken),
            "faints": list(q.faints),
            "end": round(max(0.0, (q.end_t if q.end_t is not None else q.last_t) - q.t0), 2),
        }
        if q.combat_start is not None:
            c0 = max(0.0, q.combat_start - q.t0)
            out["combat"] = [round(c0, 2), round(c0 + self._combat_s(q), 2)]
        return out

    def _targets(self, q: Quest) -> list[Track]:
        larges = [m for m in sorted(list(q.tracks.values()) + q.retired, key=lambda x: x.seq) if m.large]
        seen: set[int] = set()
        out = []
        for m in larges:
            if m.species not in seen:
                seen.add(m.species)
                out.append(m)
        return out

    def _owned(self, q: Quest) -> bool | None:
        for m in sorted(q.tracks.values(), key=lambda x: x.seq):
            if m.large and not m.dead:
                return bool(m.owned)
        return None

    def _compare(self, q: Quest) -> dict[str, Any] | None:
        targets = self._targets(q)
        if not targets:
            return None
        species = targets[0].species
        runs = [
            h
            for h in self.history
            if h.get("outcome") == "clear" and not h.get("partial") and h.get("target_species", [None])[:1] == [species]
        ]
        if not runs:
            return None
        return {
            "best_time_s": min(r["duration_s"] for r in runs),
            "last_time_s": runs[0]["duration_s"],
            "runs": len(runs),
        }

    def snapshot(self) -> dict[str, Any]:
        q = self._cur()
        if self.offline:
            status = self.offline
        elif self.q:
            status = "quest"
        elif self.last:
            status = "ended"
        else:
            status = "village"
        snap: dict[str, Any] = {
            "status": status,
            "quest": None,
            "monsters": [],
            "sources": [],
            "totals": {"damage": 0, "dps": 0.0, "combat_s": 0.0, "est_damage": 0},
            "hits": [],
            "compare": None,
            "log": None,
        }
        if q is None:
            return snap
        sources, total, combat = self._sources(q)
        live = sum(h.dmg for h in q.hits if not h.pre)
        names = self._names(q)
        shown = [h for h in q.hits if not h.pre][-self.cfg.max_hits :]
        snap.update(
            {
                "quest": {
                    "id": q.id,
                    "elapsed_s": round(max(0, q.timer_start - q.last_timer) / FPS, 1),
                    "timer_left_s": round(q.last_timer / FPS, 1),
                    "carts": q.carts,
                    "outcome": q.outcome,
                    "captured": q.captured,
                    "players": q.max_players,
                    "owned": self._owned(q),
                    "partial": self._partial(q) if q.outcome else None,
                },
                "monsters": self._monsters(q),
                "sources": sources,
                "totals": {
                    "est_damage": sum(h.dmg for h in q.hits if h.est),
                    "damage": total,
                    "dps": round(live / max(combat, 1.0), 2) if combat > 0 else 0.0,
                    "combat_s": round(combat, 1),
                },
                "hits": [self._hit_dict(q, h, names) for h in shown],
                "compare": self._compare(q),
                "log": self._log(q),
            }
        )
        return snap

    @staticmethod
    def _partial(q: Quest) -> str | None:
        if q.joined and q.cut:
            return "both"
        return "start" if q.joined else ("end" if q.cut else None)

    def build_record(self, q: Quest) -> dict[str, Any]:
        sources, total, combat = self._sources(q)
        names = self._names(q)
        players = [
            {
                "label": s["label"],
                "name": s.get("name"),
                "local": bool(s["local"]),
                "damage": s["damage"],
                "pct": s["pct"],
                "dps": s["dps"],
                "hits": s["hits"],
                "max_hit": s["max_hit"],
                "weapon": s.get("weapon"),
            }
            for s in sources
            if s["kind"] in ("player", "comrade")
        ]
        targets = self._targets(q)
        partial = self._partial(q)
        return {
            "id": q.id,
            "started": datetime.fromtimestamp(q.wall).isoformat(timespec="seconds"),
            "duration_s": round(max(0, q.timer_start - q.last_timer) / FPS, 1),
            "outcome": q.outcome,
            "captured": q.captured,
            "carts": q.carts,
            "targets": [m.name for m in targets],
            "target_species": [m.species for m in targets],
            "players": players,
            "total_damage": total,
            "combat_s": round(combat, 1),
            "search_s": round(max(0.0, q.combat_start - q.t0), 1) if q.combat_start is not None else None,
            "quest_state": q.qstate_last,
            "reward_start": q.reward_start,
            "reward_end": q.reward,
            "faints": q.faints,
            "carts_seed": q.carts_seed,
            "sources": sources,
            "monsters": self._monsters(q),
            "hits": [dict(self._hit_dict(q, h, names), pre=h.pre) for h in q.hits],
            "log": self._log(q),
            "span": {
                "wall0": round(q.wall, 3),
                "wall1": round(q.wall + max(0.0, q.last_t - q.t0), 3),
                "timer0": q.timer_start,
                "timer1": q.last_timer,
            },
            **({"partial": partial} if partial else {}),
        }
