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


class _VMon:
    __slots__ = (
        "bad",
        "cred",
        "def_until",
        "deficit",
        "div_since",
        "hp",
        "la",
        "lhp",
        "lown",
        "lp",
        "lpend",
        "old",
        "old_until",
        "peer_ptr",
        "php",
        "pown",
        "ppend",
        "src",
        "vacc",
    )

    def __init__(self, acc: Sequence[int]) -> None:
        self.vacc = list(acc)
        self.la: list[int] | None = None
        self.lp: list[int] | None = None
        self.lpend: list[int] | None = None
        self.ppend: list[int] | None = None
        self.lown: int | None = None
        self.pown: int | None = None
        self.src: str | None = None
        self.lhp: int | None = None
        self.php: int | None = None
        self.deficit = 0
        self.def_until = -1e9
        self.hp: int | None = None
        self.peer_ptr: int | None = None
        self.div_since: float | None = None
        self.bad = False
        self.cred = {"L": 0, "P": 0}
        self.old: str | None = None
        self.old_until = -1e9


class LinkMerger:
    def __init__(self, cfg: Config, log: Callable[[str], None] | None = None) -> None:
        self.tracker = Tracker(cfg)
        self.log: Callable[[str], None] = log or (lambda m: None)
        self.q: deque[tuple[float, Sample | None, str | None]] = deque()
        self.peer_t: list[float] = []
        self.peer_s: list[Sample] = []
        self.peer_gen: int | None = None
        self.last_arrival = -1e9
        self.al = Aligner()
        self.vm: dict[tuple[int, int, int], _VMon] = {}
        self.quest_id: str | None = None
        self.stats = self._new_stats()
        self.connected = False
        self.peer_name: str | None = None
        self._logged: set[str] = set()
        self.done_info: dict[str, dict[str, Any]] = {}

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

    def add_peer(self, gen: int | None, s: Sample | None, now: float) -> None:
        if gen != self.peer_gen:
            self.peer_gen = gen
            self.peer_t, self.peer_s = [], []
            self.al = Aligner()
            for v in self.vm.values():
                v.lp = v.ppend = v.pown = v.php = None
        self.last_arrival = now
        if s is None or s.overlay != addrs.OVERLAY_QUEST:
            if self.peer_s and (s is None or s.overlay != addrs.OVERLAY_QUEST):
                self.peer_t, self.peer_s = [], []
            if s is not None:
                self.al.peer(s)
            return
        self.al.peer(s)
        if self.peer_t and s.t < self.peer_t[-1]:
            self.peer_t, self.peer_s = [], []
        self.peer_t.append(s.t)
        self.peer_s.append(s)
        if self.peer_t[0] < s.t - PEER_KEEP_S - 2:
            k = bisect.bisect_left(self.peer_t, s.t - PEER_KEEP_S)
            del self.peer_t[:k]
            del self.peer_s[:k]

    def push_local(self, t: float, s: Sample | None, status: str | None = None) -> None:
        self.q.append((t, s, status))
        if s is not None:
            self.al.local(s)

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
        if now - t >= MAX_WAIT_S or now - self.last_arrival > PEER_LIVE_S:
            return False
        if self.al.offset is None:
            return True
        return not (self.peer_t and self.peer_t[-1] + self.al.offset >= t)

    def _peer_at(self, t: float) -> Sample | None:
        if self.al.offset is None or not self.peer_t:
            return None
        if self.al.spread is not None and self.al.spread > SPREAD_MAX_S:
            return None
        tp = t - self.al.offset
        k = bisect.bisect_right(self.peer_t, tp) - 1
        if k < 0 or tp - self.peer_t[k] > PEER_STALE_S:
            return None
        return self.peer_s[k]

    @staticmethod
    def _players(hs: Iterable[HunterS]) -> list[HunterS]:
        return [h for h in hs if h.vtable == addrs.HUNTER_VTABLE]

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

    def _pair(self, m: MonsterS, v: _VMon, p: Sample) -> MonsterS | None:
        cands = [pm for pm in p.monsters if pm.species == m.species and pm.max_hp == m.max_hp]
        if not cands:
            return None
        if v.peer_ptr is not None:
            for pm in cands:
                if pm.ptr == v.peer_ptr:
                    return pm
        taken = {x.peer_ptr for x in self.vm.values() if x is not v}
        free = [pm for pm in cands if pm.ptr not in taken] or cands
        pm = min(free, key=lambda x: abs(x.hp - m.hp))
        v.peer_ptr = pm.ptr
        return pm

    def merge(self, s: Sample) -> Sample:
        if s.overlay != addrs.OVERLAY_QUEST or not s.monsters:
            return s
        st = self.stats
        st["samples"] += 1
        p = self._peer_at(s.t) if self.connected else None
        hmap: dict[int, int] | None = None
        if p is not None and s.wall and p.wall and abs(s.wall - p.wall) > WALL_TOL_S:
            self._note(f"the partner's stream is from another time (clocks {s.wall - p.wall:.0f} s apart); not merged")
            p = None
        if p is not None:
            hmap = self._hunter_map(s, p)
            if hmap is None:
                self._note("the partner's stream is a different party or quest; not merged")
                p = None
            else:
                st["with_peer"] += 1
                for h in p.hunters:
                    if h.index == p.local and h.name:
                        st["peer_names"].add(h.name)
        elif self.connected and any(m.owned == 0 for m in s.monsters if is_large(m.species)):
            st["est_risk"] += 1
            self._note(
                "no aligned data from the partner (link slow, or not in the same quest yet)"
                if self.al.offset is not None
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
            pm = self._pair(m, v, p) if p is not None and not v.bad else None
            if pm is not None and abs(pm.hp - m.hp) > DIVERGE_HP * max(1, m.max_hp):
                if v.div_since is None:
                    v.div_since = s.t
                elif s.t - v.div_since > DIVERGE_S:
                    v.bad = True
                    self._note(
                        f"the partner's {species_name(m.species)} HP does not follow ours; that monster is not merged"
                    )
                    pm = None
            elif pm is not None:
                v.div_since = None
            lost = 0
            if pm is None:
                v.lp = v.ppend = v.pown = v.php = None
                lost = v.cred["P"]
                v.cred["P"] = 0
            prev = {"L": (v.lhp, v.lpend), "P": (v.php, v.ppend)}
            dl = _delta(m.acc, v.la)
            if v.lown == 0 and m.owned and _acq_jump(dl, m, v.lpend, v.lhp):
                st["acq_sync"] += 1
                self._note("this console's acc[] jumped when it took the monster over; jump ignored")
                dl = [0, 0, 0, 0]
            v.la, v.lpend, v.lown, v.lhp = list(m.acc), list(m.pending), m.owned, m.hp
            dp = [0, 0, 0, 0]
            paired = pm is not None and hmap is not None
            if pm is not None and hmap is not None:
                pacc = [0, 0, 0, 0]
                for i, a in enumerate(pm.acc[:4]):
                    j = hmap.get(i, i)
                    if 0 <= j < 4:
                        pacc[j] = a
                dp = _delta(pacc, v.lp)
                if v.pown == 0 and pm.owned and _acq_jump(dp, pm, v.ppend, v.php):
                    st["acq_sync"] += 1
                    self._note("the partner's acc[] jumped when it took the monster over; jump ignored")
                    dp = [0, 0, 0, 0]
                v.lp, v.ppend, v.pown, v.php = pacc, list(pm.pending), pm.owned, pm.hp
            peer_wins = paired and not m.owned and bool(pm is not None and pm.owned)
            src = "P" if peer_wins else "L"
            side: dict[str, MonsterS] = {"L": m}
            if pm is not None and paired:
                side["P"] = pm
            deltas = {"L": dl, "P": dp}
            src_hp = side[src].hp
            switched = src != v.src and v.src is not None
            if switched:
                v.old, v.old_until = v.src, s.t + TRAIL_S
            old = v.old if v.old != src and v.old in side and s.t <= v.old_until else None
            carry: MonsterS | None = None
            if old is not None and any(deltas[old]):
                om, (ohp, opend) = side[old], prev[old]
                if _pend_growth(om.pending, opend) > 0 or (ohp is not None and om.hp < ohp):
                    carry = om
                    v.cred[old] += _dmg(deltas[old], om.defmult)
            v.cred[src] += _dmg(deltas[src], side[src].defmult)
            for k in sorted(side, key=lambda k: k != src):
                sm, php = side[k], prev[k][0]
                x = php - sm.hp if php is not None and sm.hp < php else 0
                matched = min(x, v.cred[k])
                v.cred[k] -= matched
                if sm.hit_flag == 0 and not any(sm.pending):
                    v.cred[k] = 0
                if k == src and switched:
                    if v.hp is not None:
                        v.deficit = max(0, sm.hp + matched - v.hp)
                        v.def_until = s.t + HOLD_S
                elif k == src:
                    v.deficit -= min(x - matched, v.deficit)
                elif k == old and matched > 0:
                    v.deficit += matched
                    v.def_until = s.t + HOLD_S
            if v.deficit > 0 and not switched and s.t > v.def_until:
                self._note(f"HP of the two consoles did not converge after a switch ({v.deficit} HP)")
                v.deficit = 0
            if lost > 0 and src == "L":
                v.deficit += lost
                v.def_until = s.t + HOLD_S
            v.src = src
            d = deltas[src]
            if carry is not None and old is not None:
                d = [a + b for a, b in zip(d, deltas[old], strict=False)]
            elif old is not None and v.cred[old] > 0:
                carry = side[old]
            v.vacc = [(a + b) & 0xFFFF for a, b in zip(v.vacc, d, strict=False)]
            if pm is not None and hmap is not None and src == "P":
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
            if carry is not None:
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

    def active(self) -> bool:
        st = self.stats
        return bool(self.connected and self.tracker.q is not None and st["with_peer"] > 0 and not st["failed"])

    def info(self) -> dict[str, Any]:
        st = self.stats
        return {
            "samples": st["samples"],
            "with_peer": st["with_peer"],
            "peer_src": st["peer_src"],
            "est_risk": st["est_risk"],
            "acq_sync": st["acq_sync"],
            "offset": round(self.al.offset, 3) if self.al.offset is not None else None,
            "spread": round(self.al.spread, 3) if self.al.spread is not None else None,
            "reasons": dict(st["reasons"]),
            "failed": st["failed"],
            "peer_names": sorted(st["peer_names"]),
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
