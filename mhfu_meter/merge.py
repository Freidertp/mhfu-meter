from __future__ import annotations

import bisect
import statistics
from collections import Counter, deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from . import addrs
from .model import HunterS, MonsterS, Sample
from .names import is_large, species_name
from .tracker import Tracker

if TYPE_CHECKING:
    from .config import Config

FPS = addrs.FRAMES_PER_SEC
MAX_WAIT_S = 3.0
PEER_STALE_S = 0.6
PEER_KEEP_S = 8.0
PEER_LIVE_S = 3.0
HOLD_S = 3.0
TRAIL_S = 1.0
Q_WINDOW = 16
Q_MIN = 4
SPREAD_MAX_S = 1.0
SUM_TOL = 3
WALL_TOL_S = 300.0
DIVERGE_HP = 0.15
DIVERGE_S = 6.0
IDLE_S = 5.0
LAT_CREEP = 0.001
LOCAL = ""


def _delta(new: Sequence[int], old: Sequence[int] | None) -> list[int]:
    if old is None:
        return [0, 0, 0, 0]
    out: list[int] = []
    for a, b in zip(new, old, strict=False):
        d = (a - b) & 0xFFFF
        out.append(d if d < 0x8000 else 0)
    return out


def _dmg(d: Sequence[int], defmult: float) -> int:
    return sum(max(1, int(a * defmult)) for a in d if a > 0)


def _pend_growth(new: Sequence[int], old: Sequence[int] | None) -> int:
    if old is None:
        return 0
    return sum(max(0, a - b) for a, b in zip(new, old, strict=False))


def _acq_jump(d: Sequence[int], m: MonsterS, pend: Sequence[int] | None, hp: int | None) -> bool:
    if not any(d) or _pend_growth(m.pending, pend) > 0:
        return False
    return hp is None or hp - m.hp < _dmg(d, m.defmult)


class Aligner:
    def __init__(self) -> None:
        self.ql: deque[float] = deque(maxlen=Q_WINDOW)
        self.qp: deque[float] = deque(maxlen=Q_WINDOW)
        self.last_l: int | None = None
        self.last_p: int | None = None
        self.offset: float | None = None
        self.spread: float | None = None

    def _q(self, dq: deque[float], s: Sample, last: int | None) -> int | None:
        if s.overlay != addrs.OVERLAY_QUEST or s.timer <= 0 or s.timer == last:
            return s.timer if s.overlay == addrs.OVERLAY_QUEST else None
        if last is not None:
            dq.append(s.t + s.timer / FPS)
        return s.timer

    def local(self, s: Sample) -> None:
        self.last_l = self._q(self.ql, s, self.last_l)
        self._update()

    def peer(self, s: Sample) -> None:
        self.last_p = self._q(self.qp, s, self.last_p)
        self._update()

    def _update(self) -> None:
        if len(self.ql) < Q_MIN or len(self.qp) < Q_MIN:
            return
        self.offset = statistics.median(self.ql) - statistics.median(self.qp)
        self.spread = max(_iqr(self.ql), _iqr(self.qp))


def _iqr(v: Iterable[float]) -> float:
    ordered = sorted(v)
    n = len(ordered)
    return ordered[(3 * n) // 4] - ordered[n // 4] if n >= 4 else 0.0


class _SM:
    __slots__ = ("acc", "bad", "claim_t", "cred", "div_since", "hp", "own", "pend", "ptr")

    def __init__(self) -> None:
        self.acc: list[int] | None = None
        self.pend: list[int] | None = None
        self.own: int | None = None
        self.hp: int | None = None
        self.ptr: int | None = None
        self.div_since: float | None = None
        self.bad = False
        self.cred = 0
        self.claim_t = -1e9

    def reset(self) -> None:
        self.acc = self.pend = self.own = self.hp = None


class _VMon:
    __slots__ = ("def_until", "deficit", "hp", "old", "old_until", "s", "src", "vacc")

    def __init__(self, acc: Sequence[int]) -> None:
        self.vacc = list(acc)
        self.s: dict[str, _SM] = {LOCAL: _SM()}
        self.src: str | None = None
        self.deficit = 0
        self.def_until = -1e9
        self.hp: int | None = None
        self.old: str | None = None
        self.old_until = -1e9


class _Source:
    __slots__ = (
        "al",
        "cover",
        "gen",
        "idle_since",
        "idle_t",
        "last_arrival",
        "last_t",
        "lat",
        "s",
        "t",
        "tp",
        "used_name",
        "used_t",
    )

    def __init__(self) -> None:
        self.t: list[float] = []
        self.s: list[Sample] = []
        self.gen: int | None = None
        self.last_arrival = -1e9
        self.al = Aligner()
        self.idle_since: float | None = None
        self.lat: float | None = None
        self.cover = -1e9
        self.last_t = -1e9
        self.idle_t: list[float] = []
        self.tp = -1e9
        self.used_name = ""
        self.used_t = -1e9


class LinkMerger:
    def __init__(self, cfg: Config, log: Callable[[str], None] | None = None) -> None:
        self.tracker = Tracker(cfg)
        self.log: Callable[[str], None] = log or (lambda m: None)
        self.q: deque[tuple[float, Sample | None, str | None]] = deque()
        self.srcs: dict[str, _Source] = {}
        self.vm: dict[tuple[int, int, int], _VMon] = {}
        self.quest_id: str | None = None
        self.stats = self._new_stats()
        self.connected = False
        self.peer_name: str | None = None
        self._logged: set[str] = set()
        self.done_info: dict[str, dict[str, Any]] = {}
        self.last_t = -1e9

    @staticmethod
    def _new_stats() -> dict[str, Any]:
        return {
            "samples": 0,
            "with_peer": 0,
            "peer_src": 0,
            "local_src": 0,
            "est_risk": 0,
            "acq_sync": 0,
            "reasons": Counter(),
            "failed": None,
            "peer_names": set(),
        }

    def _quest_check(self) -> None:
        q = self.tracker.q
        qid = q.id if q is not None else None
        if qid != self.quest_id:
            self.quest_id = qid
            if qid is not None:
                self.vm = {}
                self.stats = self._new_stats()
                self._logged = set()

    def _note(self, reason: str, quiet: int = 0) -> None:
        self.stats["reasons"][reason] += 1
        if reason not in self._logged and self.stats["reasons"][reason] > quiet:
            self._logged.add(reason)
            self.log(f"merge: {reason}")

    def set_connected(self, up: bool, peer_name: str | None = None) -> None:
        self.connected = up
        if peer_name:
            self.peer_name = peer_name

    def set_sources(self, sources: dict[str, str]) -> None:
        for k in [k for k in self.srcs if k not in sources]:
            del self.srcs[k]

    def add_peer(self, gen: int | None, s: Sample | None, now: float, src: str = "p") -> None:
        sc = self.srcs.get(src)
        if sc is None:
            sc = self.srcs[src] = _Source()
        if gen != sc.gen:
            sc.gen = gen
            sc.t, sc.s, sc.idle_t = [], [], []
            sc.al = Aligner()
            sc.lat = None
            sc.last_t = sc.cover = sc.tp = -1e9
            for v in self.vm.values():
                c = v.s.get(src)
                if c is not None:
                    c.reset()
        if s is not None:
            d = now - s.t
            creep = LAT_CREEP * max(0.0, now - sc.last_arrival)
            sc.lat = d if sc.lat is None else min(d, sc.lat + creep)
            if s.t < sc.last_t:
                sc.t, sc.s, sc.idle_t = [], [], []
                sc.tp = -1e9
            sc.last_t = s.t
        sc.last_arrival = now
        if s is None or s.overlay != addrs.OVERLAY_QUEST:
            if sc.idle_since is None:
                sc.idle_since = now
                if sc.t:
                    sc.idle_t.append(s.t if s is not None else sc.t[-1] + 1e-6)
            sc.cover = now if s is None or sc.lat is None else s.t + sc.lat
            if s is not None:
                sc.al.peer(s)
            return
        sc.idle_since = None
        sc.al.peer(s)
        sc.t.append(s.t)
        sc.s.append(s)
        if sc.t[0] < s.t - PEER_KEEP_S - 2:
            k = bisect.bisect_left(sc.t, s.t - PEER_KEEP_S)
            del sc.t[:k]
            del sc.s[:k]
            del sc.idle_t[: bisect.bisect_left(sc.idle_t, sc.t[0])]

    def push_local(self, t: float, s: Sample | None, status: str | None = None) -> None:
        self.q.append((t, s, status))
        if s is not None:
            for sc in self.srcs.values():
                sc.al.local(s)

    def pump(self, now: float, flush: bool = False) -> None:
        while self.q:
            t, s, status = self.q[0]
            if not flush and s is not None and self._wait(t, s, now):
                break
            self.q.popleft()
            fin = len(self.tracker._finished)
            if s is None:
                self.tracker.set_offline(status, t)
            else:
                self.tracker.feed(self.merge(s))
            if len(self.tracker._finished) > fin:
                for rec in self.tracker._finished[fin:]:
                    self.done_info[rec["id"]] = self.info()
            self._quest_check()

    def finish(self, now: float, status: str = "no_emulator", cut: bool = False) -> None:
        self.pump(now, flush=True)
        fin = len(self.tracker._finished)
        self.tracker.set_offline(self.tracker.offline or status, None, cut=cut)
        for rec in self.tracker._finished[fin:]:
            self.done_info[rec["id"]] = self.info()

    def _wait(self, t: float, s: Sample, now: float) -> bool:
        if not self.connected or s.overlay != addrs.OVERLAY_QUEST:
            return False
        if now - t >= MAX_WAIT_S:
            return False
        for sc in self.srcs.values():
            if now - sc.last_arrival > PEER_LIVE_S:
                continue
            if sc.idle_since is not None and now - sc.idle_since > IDLE_S and sc.cover >= t:
                continue
            if sc.s and isinstance(self._match(s, sc.s[-1]), str):
                continue
            if sc.al.offset is None or sc.last_t + sc.al.offset < t:
                return True
        return False

    def _peer_at(self, sc: _Source, t: float) -> Sample | None:
        if sc.al.offset is None or not sc.t:
            return None
        if sc.al.spread is not None and sc.al.spread > SPREAD_MAX_S:
            return None
        tp = sc.tp = max(t - sc.al.offset, sc.tp)
        k = bisect.bisect_right(sc.t, tp) - 1
        if k < 0 or tp - sc.t[k] > PEER_STALE_S:
            return None
        i = bisect.bisect_right(sc.idle_t, sc.t[k])
        if i < len(sc.idle_t) and sc.idle_t[i] <= tp:
            return None
        return sc.s[k]

    @staticmethod
    def _players(hs: Iterable[HunterS]) -> list[HunterS]:
        return [h for h in hs if h.vtable == addrs.HUNTER_VTABLE]

    def _match(self, s: Sample, p: Sample) -> dict[int, int] | str:
        if s.wall and p.wall and abs(s.wall - p.wall) > WALL_TOL_S:
            return f"the partner's stream is from another time (clocks {s.wall - p.wall:.0f} s apart); not merged"
        hmap = self._hunter_map(s, p)
        if hmap is None:
            return "the partner's stream is a different party or quest; not merged"
        return hmap

    def _hunter_map(self, s: Sample, p: Sample) -> dict[int, int] | None:
        loc = {h.index: h for h in s.hunters}
        by_name = {h.name: h.index for h in s.hunters if h.name}
        out: dict[int, int] = {}
        for h in p.hunters:
            if h.name and h.name in by_name:
                out[h.index] = by_name[h.name]
            elif h.name and by_name and h.vtable == addrs.HUNTER_VTABLE:
                return None
            elif h.index in loc and not (loc[h.index].name and h.name and loc[h.index].name != h.name):
                out[h.index] = h.index
        if len(set(out.values())) != len(out):
            return None
        if len(self._players(p.hunters)) != len(self._players(s.hunters)):
            return None
        return out

    def _pair(self, m: MonsterS, v: _VMon, k: str, c: _SM, p: Sample) -> MonsterS | None:
        cands = [pm for pm in p.monsters if pm.species == m.species and pm.max_hp == m.max_hp]
        if not cands:
            return None
        if c.ptr is not None:
            for pm in cands:
                if pm.ptr == c.ptr:
                    return pm
        taken = {x.s[k].ptr for x in self.vm.values() if x is not v and k in x.s}
        free = [pm for pm in cands if pm.ptr not in taken] or cands
        pm = min(free, key=lambda x: abs(x.hp - m.hp))
        c.ptr = pm.ptr
        return pm

    def merge(self, s: Sample) -> Sample:
        if s.overlay != addrs.OVERLAY_QUEST or not s.monsters:
            return s
        st = self.stats
        st["samples"] += 1
        use: dict[str, tuple[Sample, dict[int, int]]] = {}
        fails: list[str] = []
        if self.connected:
            for k in sorted(self.srcs):
                p = self._peer_at(self.srcs[k], s.t)
                if p is None:
                    continue
                r = self._match(s, p)
                if isinstance(r, str):
                    fails.append(r)
                    continue
                use[k] = (p, r)
        self.last_t = s.t
        if use:
            st["with_peer"] += 1
            for k, (p, _hm) in use.items():
                for h in p.hunters:
                    if h.index == p.local and h.name:
                        st["peer_names"].add(h.name)
                        self.srcs[k].used_name = h.name
                        self.srcs[k].used_t = s.t
        else:
            if fails:
                self._note(fails[0])
            if self.connected and any(m.owned == 0 for m in s.monsters if is_large(m.species)):
                st["est_risk"] += 1
                self._note(
                    "no aligned data from the partner (link slow, or not in the same quest yet)"
                    if any(sc.al.offset is not None for sc in self.srcs.values())
                    else "waiting for the quest timer to align the streams",
                    quiet=250,
                )
        lptr = {h.index: h.ptr for h in s.hunters}
        mons: list[MonsterS] = []
        changed = False
        for m in s.monsters:
            if not is_large(m.species):
                mons.append(m)
                continue
            key = (m.ptr, m.species, m.max_hp)
            v = self.vm.get(key)
            if v is None:
                v = self.vm[key] = _VMon(m.acc)
            side: dict[str, MonsterS] = {LOCAL: m}
            deltas: dict[str, list[int]] = {}
            prev: dict[str, tuple[int | None, list[int] | None]] = {}
            hm: dict[str, dict[int, int]] = {}
            fresh: set[str] = set()
            lost = 0
            for k in sorted((set(v.s) | set(use)) - {LOCAL}):
                c = v.s.get(k)
                pm = None
                if k in use and (c is None or not c.bad):
                    if c is None:
                        c = v.s[k] = _SM()
                    pm = self._pair(m, v, k, c, use[k][0])
                    if pm is not None and abs(pm.hp - m.hp) > DIVERGE_HP * max(1, m.max_hp):
                        if c.div_since is None:
                            c.div_since = s.t
                        elif s.t - c.div_since > DIVERGE_S:
                            c.bad = True
                            self._note(
                                f"the partner's {species_name(m.species)} HP does not follow ours; that monster is not merged"
                            )
                            pm = None
                    elif pm is not None:
                        c.div_since = None
                if c is None:
                    continue
                if pm is None:
                    c.reset()
                    lost += c.cred
                    c.cred = 0
                    if k not in self.srcs:
                        del v.s[k]
                    continue
                hmap = use[k][1]
                pacc = [0, 0, 0, 0]
                for i, a in enumerate(pm.acc[:4]):
                    j = hmap.get(i, i)
                    if 0 <= j < 4:
                        pacc[j] = a
                dp = _delta(pacc, c.acc)
                if c.own == 0 and pm.owned and _acq_jump(dp, pm, c.pend, c.hp):
                    st["acq_sync"] += 1
                    self._note("the partner's acc[] jumped when it took the monster over; jump ignored")
                    dp = [0, 0, 0, 0]
                prev[k] = (c.hp, c.pend)
                if c.own == 0 and pm.owned:
                    fresh.add(k)
                    c.claim_t = s.t
                c.acc, c.pend, c.own, c.hp = pacc, list(pm.pending), pm.owned, pm.hp
                side[k] = pm
                deltas[k] = dp
                hm[k] = hmap
            lc = v.s[LOCAL]
            prev[LOCAL] = (lc.hp, lc.pend)
            dl = _delta(m.acc, lc.acc)
            if lc.own == 0 and m.owned and _acq_jump(dl, m, lc.pend, lc.hp):
                st["acq_sync"] += 1
                self._note("this console's acc[] jumped when it took the monster over; jump ignored")
                dl = [0, 0, 0, 0]
            lc.acc, lc.pend, lc.own, lc.hp = list(m.acc), list(m.pending), m.owned, m.hp
            deltas[LOCAL] = dl
            if m.owned:
                src = LOCAL
            else:
                claim = [k for k in sorted(side) if k != LOCAL and side[k].owned]
                keep = [v.src] if v.src in claim else []
                src = next(iter([k for k in claim if k in fresh] + keep + claim + [LOCAL]))
            src_hp = side[src].hp
            switched = src != v.src and v.src is not None
            if switched:
                v.old, v.old_until = v.src, s.t + TRAIL_S
            old = v.old if v.old != src and v.old in side and s.t <= v.old_until else None
            trail = {old} if old is not None else set()
            trail.update(
                k
                for k in side
                if k not in (src, old) and (v.s[k].cred > 0 or (k != LOCAL and s.t - v.s[k].claim_t <= TRAIL_S))
            )
            carries: list[str] = []
            for k in sorted(trail):
                if any(deltas[k]):
                    om, (ohp, opend) = side[k], prev[k]
                    if _pend_growth(om.pending, opend) > 0 or (ohp is not None and om.hp < ohp):
                        carries.append(k)
                        v.s[k].cred += _dmg(deltas[k], om.defmult)
            v.s[src].cred += _dmg(deltas[src], side[src].defmult)
            left = 0
            for k in sorted(side, key=lambda k: k != src):
                sm, php = side[k], prev[k][0]
                ck = v.s[k]
                x = php - sm.hp if php is not None and sm.hp < php else 0
                matched = min(x, ck.cred)
                ck.cred -= matched
                if sm.hit_flag == 0 and not any(sm.pending):
                    ck.cred = 0
                if k == src and switched:
                    if v.hp is not None:
                        v.deficit = max(0, sm.hp + matched - v.hp)
                        left = max(0, v.hp - sm.hp - matched)
                        v.def_until = s.t + HOLD_S
                elif k == src:
                    paid = min(x - matched, v.deficit)
                    v.deficit -= paid
                    left = x - matched - paid
                elif k in trail:
                    shown = min(left, ck.cred)
                    ck.cred -= shown
                    left -= shown
                    covered = min(left, matched)
                    left -= covered
                    if matched > covered:
                        v.deficit += matched - covered
                        v.def_until = s.t + HOLD_S
            if v.deficit > 0 and not switched and s.t > v.def_until:
                self._note(f"HP of the two consoles did not converge after a switch ({v.deficit} HP)")
                v.deficit = 0
            if lost > 0:
                v.deficit += lost
                v.def_until = s.t + HOLD_S
            v.src = src
            d = deltas[src]
            for k in carries:
                d = [a + b for a, b in zip(d, deltas[k], strict=False)]
            pass_on = [side[k] for k in carries]
            pass_on.extend(side[k] for k in sorted(trail) if k not in carries and v.s[k].cred > 0)
            v.vacc = [(a + b) & 0xFFFF for a, b in zip(v.vacc, d, strict=False)]
            if src != LOCAL:
                pm = side[src]
                hmap = hm[src]
                st["peer_src"] += 1
                node = pm.node
                if node is not None and node.owner_class == 0:
                    j = hmap.get(node.owner_hunter_index, node.owner_hunter_index)
                    node = replace(node, owner_hunter_index=j, owner_ptr=lptr.get(j, node.owner_ptr))
                tgt = pm.target
                if tgt is not None:
                    tgt = hmap.get(tgt, tgt)
                mm = replace(
                    m,
                    acc=list(v.vacc),
                    hp=pm.hp,
                    defmult=pm.defmult,
                    pending=list(pm.pending),
                    hit_flag=pm.hit_flag,
                    node=node,
                    owned=pm.owned,
                    status_flags=pm.status_flags,
                    rage=pm.rage,
                    flags=pm.flags,
                    st_pend=list(pm.st_pend),
                    status=dict(pm.status),
                    part_mode=pm.part_mode,
                    parts=[list(x) for x in pm.parts],
                    broken=pm.broken,
                    target=tgt,
                )
            else:
                st["local_src"] += 1
                mm = replace(m, acc=list(v.vacc)) if v.vacc != list(m.acc) else m
            for carry in pass_on:
                mm = replace(
                    mm,
                    pending=[a + b for a, b in zip(mm.pending, carry.pending, strict=False)],
                    hit_flag=max(mm.hit_flag, carry.hit_flag),
                )
            if v.deficit > 0:
                mm = replace(mm, hp=max(0, src_hp - v.deficit))
            v.hp = mm.hp
            changed = changed or mm is not m
            mons.append(mm)
        return replace(s, monsters=mons) if changed else s

    def live_names(self) -> list[str]:
        if self.tracker.q is None or not self.connected:
            return []
        return sorted(
            {sc.used_name for sc in self.srcs.values() if sc.used_name and self.last_t - sc.used_t <= PEER_LIVE_S}
        )

    def active(self) -> bool:
        st = self.stats
        return bool(self.connected and self.tracker.q is not None and st["with_peer"] > 0 and not st["failed"])

    def info(self) -> dict[str, Any]:
        st = self.stats
        als = [sc.al for _k, sc in sorted(self.srcs.items()) if sc.al.offset is not None]
        al = als[0] if als else None
        return {
            "samples": st["samples"],
            "with_peer": st["with_peer"],
            "peer_src": st["peer_src"],
            "est_risk": st["est_risk"],
            "acq_sync": st["acq_sync"],
            "offset": round(al.offset, 3) if al is not None and al.offset is not None else None,
            "spread": round(al.spread, 3) if al is not None and al.spread is not None else None,
            "reasons": dict(st["reasons"]),
            "failed": st["failed"],
            "peer_names": sorted(st["peer_names"]),
            "sources": len(self.srcs),
        }


def check_record(rec: dict[str, Any]) -> tuple[bool, bool, dict[str, Any]]:
    log = rec.get("log") or {}
    mons = log.get("monsters") or {}
    hits = log.get("hits") or []
    per: dict[Any, dict[str, int]] = {}
    for h in hits:
        k = h.get("m")
        e = per.setdefault(k, {"sum": 0, "est": 0, "players": 0})
        d = int(h.get("dmg") or 0)
        e["sum"] += d
        src = str(h.get("src") or "")
        if h.get("est") or (h.get("syn") and not h.get("dot")) or src in ("remote", "other"):
            e["est"] += d
        elif src.startswith("h"):
            e["players"] += d
    joined = rec.get("partial") in ("start", "both")
    ok, lost_all, est_all, out = True, 0, 0, {}
    for k, m in mons.items():
        if not m.get("large"):
            continue
        pts = m.get("hp") or []
        if not pts:
            continue
        top = max(0, int(pts[0][1])) if joined else int(m.get("max_hp") or 0)
        lost = top - max(0, int(pts[-1][1]))
        e = per.get(k, {"sum": 0, "est": 0, "players": 0})
        good = abs(e["sum"] - lost) <= SUM_TOL
        ok = ok and good
        lost_all += lost
        est_all += e["est"]
        out[k] = {
            "name": m.get("name"),
            "lost": lost,
            "sum": e["sum"],
            "players": e["players"],
            "est": e["est"],
            "ok": good,
        }
    exact = ok and est_all == 0
    return ok, exact, {"monsters": out, "lost": lost_all, "est": est_all}
