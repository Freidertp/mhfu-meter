from __future__ import annotations

import struct
import sys
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar, TypeGuard

from . import addrs, kitchen, merge, questsync, weapons
from .config import Config, load_config
from .mem import MemoryBackend, make_memory
from .model import HunterS, MonsterS, NodeS, Sample
from .store import Store
from .tracker import Tracker

if TYPE_CHECKING:
    from collections.abc import Callable

    from .link import Link

Record = dict[str, Any]

RETRY_S = 2.0
SLOW_EVERY = 25
TABLE_EVERY = 10
GAME_EVERY = 125
IDLE_S = 1.0
LOBBY_S = 0.125
KITCHEN_EVERY = 8


def _ptr_ok(p: int | None) -> TypeGuard[int]:
    return p is not None and addrs.PTR_MIN <= p < addrs.PTR_MAX and p % 4 == 0


def decode_ascii_name(b: bytes | None) -> str | None:
    if not b:
        return None
    raw = bytes(b).split(b"\0", 1)[0]
    if not raw or any(c < 0x20 or c > 0x7E for c in raw):
        return None
    return raw.decode("ascii").strip() or None


def decode_name(b: bytes | None) -> str | None:
    if not b:
        return None
    try:
        s = b.decode("utf-16le", "replace").split("\0", 1)[0]
    except Exception:
        return None
    s = "".join(c for c in s if c.isprintable() and c != "\ufffd").strip()
    return s or None


def _vt_ok(v: int) -> bool:
    return addrs.VTABLE_MIN <= v < addrs.VTABLE_MAX


class Poller:
    status: str
    overlay: str
    timer: int
    reward: int
    qstate: int
    local: int
    penalty: int
    qend: int
    hunters: list[HunterS]
    table: list[tuple[int, int]]
    mslow: dict[int, dict[str, Any]]
    limp: dict[int, float | None]
    hnode: dict[int, int]
    hlatch: dict[int, int]
    kitchen: dict[str, Any] | None

    def __init__(
        self,
        mem: MemoryBackend | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.mem: MemoryBackend = mem or make_memory()
        self.clock = clock
        self.wall_clock = wall_clock
        self.status = "no_emulator"
        self._last_try = -1e9
        self._i = 0
        self._detail = ""
        self._reset_cache()

    def _reset_cache(self) -> None:
        self.overlay = ""
        self.timer = self.reward = self.qstate = self.local = self.penalty = 0
        self.qend = 0
        self.hunters = []
        self.table = []
        self.mslow = {}
        self.limp = {}
        self.hnode = {}
        self.hlatch = {}
        self.kitchen = None
        self._kdec = kitchen.Decoder()

    def close(self) -> None:
        self.mem.close()

    def _lost(self, status: str, now: float) -> None:
        self.mem.close()
        self.status = status
        self._reset_cache()
        self._last_try = now

    def poll(self) -> Sample | None:
        now = self.clock()
        m = self.mem
        if m.fd is None:
            if now - self._last_try < RETRY_S:
                return None
            self._last_try = now
            st = m.attach()
            self._log_detail(getattr(m, "detail", "") or "")
            if st != "ok":
                self.status = st
                if st != "no_game" or m.fd is None:
                    m.close()
                return None
            self.status = "ok"
            self._i = 0
        i = self._i
        self._i += 1
        if i % SLOW_EVERY == 0 or self.overlay != addrs.OVERLAY_QUEST:
            if not m.alive():
                self._lost("no_emulator", now)
                return None
            if i % GAME_EVERY == 0:
                game = m.check_game()
                if game != "ok":
                    self._lost(game, now)
                    return None
            self._slow()
        in_quest = self.overlay == addrs.OVERLAY_QUEST
        if in_quest and i % TABLE_EVERY == 0:
            self._table()
            for ptr, species in self.table:
                if ptr not in self.mslow:
                    self._slow_mon(ptr, species)
        if in_quest:
            self._hunter_nodes()
        mons = self._monsters() if in_quest else []
        self._kitchen(in_quest, i)
        return Sample(
            t=now,
            overlay=self.overlay,
            timer=self.timer,
            reward=self.reward,
            quest_state=self.qstate,
            quest_end=self.qend,
            penalty=self.penalty,
            local=self.local,
            hunters=list(self.hunters) if in_quest else [],
            monsters=mons,
            wall=self.wall_clock(),
        )

    def _log_detail(self, det: object) -> None:
        if isinstance(det, str) and det != self._detail:
            self._detail = det
            if det:
                print(f"mhfu-meter: {det}", file=sys.stderr)

    def _kitchen(self, in_quest: bool, i: int) -> None:
        if in_quest or self.overlay != kitchen.LOBBY_OVERLAY:
            self.kitchen = None
            return
        try:
            opened = kitchen.menu_state(self.mem.read, self.overlay)
            if opened or self.kitchen is None or i % KITCHEN_EVERY == 0:
                self.kitchen = self._kdec.read(self.mem.read, self.overlay)
            elif self.kitchen.get("open"):
                self.kitchen = dict(self.kitchen, open=False)
        except Exception:
            self.kitchen = None

    def _slow(self) -> None:
        m = self.mem
        hdr = m.read(addrs.OVERLAY_ADDR, 0x40)
        name = ""
        if hdr and hdr[:4] == addrs.OVERLAY_MAGIC:
            name = hdr[addrs.OVERLAY_NAME_OFF :].split(b"\0", 1)[0].decode("ascii", "replace")
        self.overlay = name
        if name != addrs.OVERLAY_QUEST:
            self.hunters, self.table, self.mslow = [], [], {}
            self.hnode, self.hlatch = {}, {}
            self.timer = self.reward = self.qstate = self.penalty = 0
            self.qend = 0
            return
        self.timer = m.u32(addrs.QUEST_TIMER) or 0
        self.reward = m.u32(addrs.QUEST_REWARD) or 0
        self.qstate = m.u8(addrs.QUEST_STATE) or 0
        self.qend = m.u8(addrs.QUEST_END) or 0
        self.penalty = m.u32(addrs.QUEST_PENALTY) or 0
        lp = m.u32(addrs.LOCAL_PTR_ADDR)
        self.local = (m.u8(lp + addrs.LOCAL_IDX_OFF) or 0) if _ptr_ok(lp) else 0
        self.hunters = self._read_hunters()
        for ptr, species in self.table:
            self._slow_mon(ptr, species)

    def _slow_mon(self, ptr: int, species: int) -> None:
        m = self.mem
        b = m.read(ptr + addrs.SLOW_START, addrs.SLOW_END - addrs.SLOW_START)
        if b:
            base = addrs.SLOW_START
            sec = m.read(ptr + addrs.O_SECTION, 2)
            mode = b[addrs.O_PART_MODE - base]
            parts = []
            for i in range(addrs.PART_N):
                o = addrs.O_PART_BASE + addrs.PART_STRIDE * i - base
                parts.append([b[o], struct.unpack_from("<h", b, o + 4)[0], b[o + 6]])
            cap = b[addrs.O_CAP_BYTE - base]
            self.mslow[ptr] = {
                "status": b[addrs.O_STATUS - base],
                "rage": struct.unpack_from("<h", b, addrs.O_RAGE - base)[0],
                "flags": struct.unpack_from("<I", b, addrs.O_FLAGS - base)[0],
                "section": struct.unpack("<H", sec)[0] if sec else 0,
                "mode": mode,
                "parts": parts,
                "broken": b[addrs.O_BROKEN - base],
                "ko_thr": struct.unpack_from("<h", b, addrs.O_KO_THR - base)[0],
                "cap": cap - 256 if cap > 127 else cap,
                "target": b[addrs.O_TARGET - base] if b[addrs.O_TARGET - base] <= 3 else None,
                "limp": self._limp(species),
            }

    def _limp(self, species: int) -> float | None:
        if species in self.limp:
            return self.limp[species]
        b = self.mem.read(addrs.SPECIES_TABLE + species * addrs.SPECIES_STRIDE + addrs.SPECIES_LIMP_OFF, 4)
        ratio = None
        if b is not None:
            v = struct.unpack("<f", b)[0]
            if 0.0 <= v <= 1.0:
                ratio = v
        self.limp[species] = ratio
        return ratio

    def _hunter_nodes(self) -> None:
        m = self.mem
        fresh = []
        for h in self.hunters:
            if h.weapon in ("hbg", "lbg"):
                h = replace(h, ammo=self._ammo(h.ptr))
            fresh.append(h)
            v = m.u32(h.ptr + addrs.O_NODE)
            if v is None or v == self.hnode.get(h.ptr):
                continue
            self.hnode[h.ptr] = v
            if not _ptr_ok(v):
                continue
            owner = m.u32(v + addrs.N_OWNER)
            if not _ptr_ok(owner):
                continue
            cls = m.u8(owner + addrs.O_CLASS)
            if cls == 1:
                self.hlatch[h.ptr] = owner
        self.hunters = fresh

    def _ammo(self, ptr: int) -> int | None:
        a = self.mem.u8(ptr + addrs.O_AMMO)
        return a if a is not None and a <= addrs.AMMO_MAX else None

    def _read_hunters(self) -> list[HunterS]:
        m = self.mem
        mgr = m.u32(addrs.HUNTER_MGR_PTR)
        out: list[HunterS] = []
        if not _ptr_ok(mgr):
            return out
        lst = m.read(mgr + addrs.HUNTER_LIST_OFF, 4 * addrs.HUNTER_LIST_LEN)
        if not lst:
            return out
        for p in struct.unpack(f"<{addrs.HUNTER_LIST_LEN}I", lst):
            if not _ptr_ok(p):
                continue
            vt = m.u32(p)
            ident = m.read(p + addrs.O_HIDX, 4)
            b = m.read(p + addrs.O_STATE, addrs.O_HP + 2 - addrs.O_STATE)
            if vt is None or not _vt_ok(vt) or not ident or not b:
                continue
            idx = struct.unpack_from("<H", ident)[0]
            if idx > 3:
                continue
            hp = struct.unpack_from("<h", b, addrs.O_HP - addrs.O_STATE)[0]
            sec = struct.unpack_from("<H", b, addrs.O_SECTION - addrs.O_STATE)[0]
            player = vt == addrs.HUNTER_VTABLE and ident[3] == 0
            wpn = weapons.decode(ident[2]) if player else None
            name = (
                self._hunter_name(p, idx) if player else (self._comrade_name() if vt != addrs.HUNTER_VTABLE else None)
            )
            drawn = m.u8(p + addrs.O_DRAWN) if player else None
            ammo = self._ammo(p) if wpn in ("hbg", "lbg") else None
            hp_block = m.read(p + addrs.O_HUNTER_REDHP, 4)
            max_hp = None
            if hp_block:
                v = struct.unpack_from("<h", hp_block, 2)[0]
                if addrs.HUNTER_MAXHP_MIN <= v <= addrs.HUNTER_MAXHP_MAX and v >= hp:
                    max_hp = v
            out.append(
                HunterS(
                    index=idx,
                    ptr=p,
                    vtable=vt,
                    hp=hp,
                    state=b[0],
                    section=sec,
                    weapon=wpn,
                    name=name,
                    drawn=drawn,
                    max_hp=max_hp,
                    hit_by=self.hlatch.pop(p, None),
                    ammo=ammo,
                )
            )
        return out

    def _comrade_name(self) -> str | None:
        b = self.mem.read(addrs.COMRADE_NAME, addrs.COMRADE_NAME_LEN)
        return decode_ascii_name(b)

    def _hunter_name(self, ptr: int, idx: int) -> str | None:
        m = self.mem
        eq = m.read(ptr + addrs.O_EQUIP, addrs.EQUIP_LEN)
        if not eq or not any(eq):
            return None
        slots = [idx] + [i for i in range(addrs.PARTY_SLOTS) if i != idx]
        bases = [addrs.PARTY_BASE + i * addrs.PARTY_STRIDE for i in slots if 0 <= i < addrs.PARTY_SLOTS]
        places = [(base + addrs.PARTY_NAME_OFF, base + addrs.PARTY_EQUIP_OFF) for base in bases]
        places.append((addrs.LOCAL_CHAR, addrs.LOCAL_CHAR + addrs.LOCAL_CHAR_EQUIP_OFF))
        for name_at, eq_at in places:
            if m.read(eq_at, addrs.EQUIP_LEN) == eq:
                name = decode_name(m.read(name_at, addrs.PARTY_NAME_LEN))
                if name:
                    return name
        return None

    def _table(self) -> None:
        m = self.mem
        raw = m.read(addrs.MONSTER_TABLE, 4 * addrs.MONSTER_TABLE_LEN)
        if raw is None:
            return
        tab: list[tuple[int, int]] = []
        for p in struct.unpack(f"<{addrs.MONSTER_TABLE_LEN}I", raw):
            if not _ptr_ok(p):
                continue
            vt = m.u32(p)
            ident = m.read(p + addrs.O_SPECIES, 2)
            if vt is None or not _vt_ok(vt) or not ident or ident[1] != 1:
                continue
            tab.append((p, ident[0]))
        self.table = tab

    _NOSLOW: ClassVar[dict[str, Any]] = {
        "status": 0,
        "rage": 0,
        "flags": 0,
        "section": 0,
        "mode": 0,
        "parts": [],
        "broken": 0,
        "ko_thr": 0,
        "cap": 0,
        "limp": None,
    }

    def _monsters(self) -> list[MonsterS]:
        m = self.mem
        out = []
        base = addrs.BULK_START
        for ptr, species in self.table:
            b = m.read(ptr + base, addrs.BULK_END - base)
            if b is None:
                continue
            max_hp = struct.unpack_from("<h", b, addrs.O_MAXHP - base)[0]
            if max_hp <= 0:
                continue
            hp = struct.unpack_from("<h", b, addrs.O_HP - base)[0]
            defmult = struct.unpack_from("<f", b, addrs.O_DEFMULT - base)[0]
            if not (0.0 < defmult < 4.0):
                defmult = 1.0
            slow = self.mslow.get(ptr) or self._NOSLOW
            status_pend = struct.unpack_from("<5h", b, addrs.O_PEND_S2 - base)
            status_bars = {}
            for k, (acc_off, thr_off, _bit) in addrs.ST_PAIRS.items():
                status_bars[k] = [
                    struct.unpack_from("<h", b, acc_off - base)[0],
                    slow["ko_thr"] if k == "ko" else struct.unpack_from("<h", b, thr_off - base)[0],
                ]
            out.append(
                MonsterS(
                    ptr=ptr,
                    species=species,
                    hp=hp,
                    max_hp=max_hp,
                    defmult=defmult,
                    pending=list(struct.unpack_from("<8h", b, addrs.O_PENDING - base)),
                    hit_flag=b[addrs.O_HITFLAG - base],
                    acc=list(struct.unpack_from("<4H", b, addrs.O_ACC - base)),
                    node=self._node(struct.unpack_from("<I", b, addrs.O_NODE - base)[0]),
                    owned=m.u8(ptr + addrs.O_OWNED) or 0,
                    status_flags=slow["status"],
                    rage=slow["rage"],
                    flags=slow["flags"],
                    section=slow["section"],
                    st_pend=list(status_pend),
                    status=status_bars,
                    part_mode=slow["mode"],
                    parts=slow["parts"],
                    broken=slow["broken"],
                    limp_r=slow["limp"],
                    cap_byte=slow["cap"],
                    target=slow.get("target"),
                )
            )
        return out

    def _node(self, nptr: int) -> NodeS | None:
        if not _ptr_ok(nptr):
            return None
        m = self.mem
        nb = m.read(nptr, addrs.NODE_READ)
        if nb is None:
            return None
        owner = struct.unpack_from("<I", nb, addrs.N_OWNER)[0]
        owner_class, hunter_index = 1, 0xFF
        if _ptr_ok(owner):
            ident = m.read(owner + addrs.O_HIDX, 4)
            if ident:
                hunter_index = struct.unpack_from("<H", ident, 0)[0]
                owner_class = ident[3]
        return NodeS(
            owner_ptr=owner,
            owner_class=owner_class,
            owner_hunter_index=hunter_index,
            motion=nb[addrs.N_MOTION],
            dtype=nb[addrs.N_DTYPE],
            crit_bits=nb[addrs.N_CRIT],
            ko=nb[addrs.N_KO],
            ptr=nptr,
        )


class Engine:
    HOLD_S = 3.0
    PEER_REC_KEEP_S = 1800.0
    PEER_REC_MAX = 10

    def __init__(
        self,
        config: Config | None = None,
        poller: Poller | None = None,
        store: Store | None = None,
        clock: Callable[[], float] = time.monotonic,
        link: Link | None = None,
    ) -> None:
        self.clock = clock
        self._period = IDLE_S
        self.cfg = config or load_config()
        self.poller = poller or Poller()
        self.store = store or Store(self.cfg.data_dir)
        self.tracker = Tracker(self.cfg)
        self.tracker.detect_join = True
        self.tracker.set_history(self.store.list(100))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error: Exception | None = None
        self._session: list[Record] = []
        self._meal: Any = None
        self._meal_armed = True
        self.link = link
        self.merger: merge.LinkMerger | None = None
        self._held: dict[str, tuple[Record, float]] = {}
        self._mdone: dict[str, tuple[Record, float]] = {}
        self._local_name = ""
        self._wall_ref: tuple[float, float] | None = None
        self._peer_recs: list[tuple[Record | None, Record, float, float]] = []
        self._sync_connects = 0
        self._sent: set[tuple[int, str | None]] = set()
        self._run_ids: set[str] = set()
        if link is not None and getattr(self.cfg.link, "merge", True):
            self.merger = merge.LinkMerger(self.cfg, log=getattr(link, "log", None))
            self.merger.tracker.set_history(self.tracker.history)
            self.merger.tracker.detect_join = True

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if self.link is not None:
            self.link.start()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mhfu-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
        self.finish()
        if self.link is not None:
            self.link.stop()

    def finish(self) -> None:
        with self._lock:
            self.tracker.set_offline(self.tracker.offline or "no_emulator", None, cut=True)
            if self.merger is not None:
                self.merger.finish(self.clock(), cut=True)
            self._save_finished(force=True)
        self.poller.close()

    def _refresh_history(self) -> None:
        self.tracker.set_history(self.store.list(100))
        if self.merger is not None:
            self.merger.tracker.set_history(self.tracker.history)

    def _save_finished(self, force: bool = False) -> None:
        done = self.tracker.pop_finished()
        if self.merger is not None:
            done = self._pick_records(self.merger, done, force)
        for rec in done:
            if self._meal:
                rec["meal"], self._meal, self._meal_armed = self._meal, None, False
            self._session = ([*self._session, rec])[-50:]
            try:
                self.store.save(rec)
            except OSError as e:
                self.last_error = e
                continue
            self._run_ids.add(rec["id"])
            if self.link is not None:
                try:
                    self._after_save(rec)
                except Exception as e:
                    self.last_error = e
        if done:
            try:
                self.store.prune(getattr(self.cfg, "max_quests", 0))
            except OSError as e:
                self.last_error = e
            self._refresh_history()

    def _pick_records(self, merger: merge.LinkMerger, local_done: list[Record], force: bool) -> list[Record]:
        now = self.clock()
        out: list[Record] = []
        for rec in local_done:
            peer_done = self._mdone.pop(rec["id"], None)
            if peer_done is not None:
                out.append(self._choose(merger, rec, peer_done[0]))
            else:
                self._held[rec["id"]] = (rec, now + merge.MAX_WAIT_S + self.HOLD_S)
        for merged in merger.tracker.pop_finished():
            held = self._held.pop(merged["id"], None)
            if held is not None:
                out.append(self._choose(merger, held[0], merged))
            else:
                self._mdone[merged["id"]] = (merged, now + 30.0)
        for qid, (rec, deadline) in list(self._held.items()):
            if force or now >= deadline:
                del self._held[qid]
                out.append(self._choose(merger, rec, None))
        for qid, (_, deadline) in list(self._mdone.items()):
            if force or now >= deadline:
                del self._mdone[qid]
        return out

    def _choose(self, merger: merge.LinkMerger, local: Record, merged: Record | None) -> Record:
        link = self.link
        info = merger.done_info.pop(local["id"], None) or {}
        peer = self._peer_label()
        peers = self._peer_names()
        if merged is None:
            if link is not None and link.connected():
                local["link"] = {
                    "merged": False,
                    "peer": peer,
                    "peers": peers,
                    "reason": "the merged result was not ready in time",
                }
                link.log(f"quest {local['id']}: saved the local result (merged result not ready)")
            return local
        if not info.get("with_peer"):
            if info.get("est_risk") or info.get("reasons"):
                local["link"] = {
                    "merged": False,
                    "peer": peer,
                    "peers": peers,
                    "reason": "; ".join(sorted(info.get("reasons", {}))) or "no data from the partner",
                }
            return local
        ok, exact, det = merge.check_record(merged)
        if not ok:
            bad = [
                f"{d['name']}: hits {d['sum']} vs HP lost {d['lost']}" for d in det["monsters"].values() if not d["ok"]
            ]
            local["link"] = {
                "merged": False,
                "peer": peer,
                "peers": peers,
                "reason": "merge check failed (" + "; ".join(bad) + ")",
            }
            if link is not None:
                link.log(f"quest {local['id']}: merge check failed, saved the local result: {'; '.join(bad)}")
            return local
        merged["link"] = {
            "merged": True,
            "exact": bool(exact),
            "peer": peer,
            "peers": peers,
            "est_damage": det["est"],
            "hp_lost": det["lost"],
            "peer_frames": info.get("peer_src", 0),
            "acq_sync": info.get("acq_sync", 0),
            "offset_s": info.get("offset"),
        }
        if link is not None:
            link.log(
                f"quest {local['id']}: saved the merged result "
                f"({'exact' if exact else 'not exact'}, estimated {det['est']} of {det['lost']} HP)"
            )
        return merged

    def _wall_now(self) -> float:
        if self._wall_ref is None:
            return time.time()
        clock_ref, wall_ref = self._wall_ref
        return wall_ref + (self.clock() - clock_ref)

    def _partials(self, max_age_s: float | None = None, limit: int = 200) -> list[Record]:
        out = []
        now = self._wall_now()
        for row in self.store.list(limit):
            if not row.get("partial"):
                continue
            raw_span = row.get("span")
            span = raw_span if isinstance(raw_span, dict) else {}
            if (
                max_age_s is not None
                and isinstance(span.get("wall1"), (int, float))
                and now - span["wall1"] > max_age_s
            ):
                continue
            rec = self.store.load(row["id"])
            if rec is not None and questsync.is_partial(rec):
                out.append(rec)
        return out

    def _after_save(self, rec: Record) -> None:
        link = self.link
        if link is None:
            return
        if questsync.is_partial(rec):
            key = questsync.quest_key(rec)
            for peer_key, peer_rec, offset, _t in reversed(self._peer_recs):
                if questsync.same_quest(key, peer_key, offset):
                    self._adopt(peer_rec, peer_key, offset)
                    return
            if key is not None and link.connected():
                link.send_want([key], self._wall_now())
        elif link.connected():
            self._offer(rec)

    def _offer(self, rec: Record) -> None:
        link = self.link
        if link is None:
            return
        tag = (link.connects, rec.get("id"))
        if tag in self._sent or questsync.quest_key(rec) is None:
            return
        out = dict(rec)
        out.pop("meal", None)
        if link.send_record(out, self._wall_now()):
            self._sent.add(tag)

    def _sync_step(self) -> None:
        lk = self.link
        if lk is None:
            return
        if lk.connected() and lk.connects != self._sync_connects:
            self._sync_connects = lk.connects
            keys = [k for k in (questsync.quest_key(r) for r in self._partials(questsync.WANT_MAX_AGE_S)) if k]
            if keys:
                lk.send_want(keys[: questsync.MAX_WANT], self._wall_now())
        drain = getattr(lk, "drain_ctrl", None)
        for kind, d in drain() if drain else []:
            try:
                if kind == "want":
                    self._on_want(d)
                elif kind == "record":
                    self._on_record(d)
            except Exception as e:
                self.last_error = e

    def _on_want(self, d: Record) -> None:
        keys = [k for k in (questsync.clean_key(x) for x in (d.get("keys") or [])[: questsync.MAX_WANT]) if k]
        wall = d.get("wall")
        if not keys or not isinstance(wall, (int, float)):
            return
        off = wall - self._wall_now()
        for row in self.store.list(200):
            if row.get("partial") or not isinstance(row.get("span"), dict):
                continue
            rkey = questsync.quest_key(row)
            if rkey is None or not any(questsync.same_quest(dict(k, mons=[]), rkey, off) for k in keys):
                continue
            rec = self.store.load(row["id"])
            if rec is None or questsync.is_partial(rec) or (rec.get("link") or {}).get("from_peer"):
                continue
            if any(questsync.same_quest(k, questsync.quest_key(rec), off) for k in keys):
                self._offer(rec)

    def _on_record(self, d: Record) -> None:
        rec, wall = d.get("record"), d.get("wall")
        if not isinstance(rec, dict) or not questsync.valid_record(rec) or questsync.is_partial(rec):
            return
        if not isinstance(wall, (int, float)):
            return
        off = self._wall_now() - wall
        key: Record | None = questsync.quest_key(rec)
        now = self.clock()
        self._peer_recs = [x for x in self._peer_recs if now - x[3] < self.PEER_REC_KEEP_S]
        self._peer_recs = ([*self._peer_recs, (key, rec, off, now)])[-self.PEER_REC_MAX :]
        self._adopt(rec, key, off)

    def _adopt(self, prec: Record, pkey: Record | None, off: float) -> Record | None:
        parts = [r for r in self._partials() if questsync.same_quest(questsync.quest_key(r), pkey, off)]
        if not parts:
            return None
        rec = questsync.adopt(prec, parts, self._local_name, self._peer_label(), self._peer_names())
        pinned = any(self.store.is_pinned(p["id"]) for p in parts)
        note = next(
            (meta.get("note") for meta in (self.store._meta().get(p["id"]) or {} for p in parts) if meta.get("note")),
            None,
        )
        for p in parts:
            self.store.delete(p["id"])
        old = self.store.load(rec["id"])
        if old and (old.get("link") or {}).get("from_peer"):
            rec["supersedes"] = sorted(set(old.get("supersedes") or []) | set(rec["supersedes"]))
            self.store.save(rec, replace=True)
        else:
            self.store.save(rec)
        if pinned:
            self.store.pin(rec["id"], True)
        if note:
            self.store.set_note(rec["id"], note)
        gone = {p["id"] for p in parts}
        if gone & self._run_ids and not any(
            item.get("id") == rec["id"] and not item.get("partial") for item in self._session
        ):
            self._session = [item for item in self._session if item.get("id") not in gone] + [rec]
            self._session = self._session[-50:]
        self._refresh_history()
        if self.link is not None:
            self.link.log(
                f"quest {rec['id']}: replaced {len(parts)} partial record(s) "
                f"with the complete record from {rec['link'].get('peer') or 'the other meter'}"
            )
        return rec

    def _merged_names(self) -> list[str]:
        if self.merger is not None and self.merger.stats.get("peer_names"):
            return sorted(self.merger.stats["peer_names"])
        return []

    def _connected_names(self) -> list[str]:
        if self.link is None:
            return []
        st = self.link.status()
        names = [str(p["name"]) for p in st.get("partners") or [] if p.get("name")]
        if not names and st.get("peer"):
            names = [str(st["peer"])]
        return sorted(set(names))

    def _peer_names(self) -> list[str]:
        return self._merged_names() or self._connected_names()

    @staticmethod
    def _shown_names(names: list[str]) -> str | None:
        if len(names) <= 3:
            return ", ".join(names) or None
        return ", ".join(names[:3]) + f" and {len(names) - 3} more"

    def _peer_label(self) -> str | None:
        return ", ".join(self._peer_names()) or None

    def local_name(self) -> str:
        return self._local_name

    def _link_step(self, s: Sample | None) -> None:
        now = self.clock()
        lk, mg = self.link, self.merger
        if lk is None:
            return
        if s is not None and s.wall:
            self._wall_ref = (s.t, s.wall)
        self._sync_step()
        if s is not None and s.hunters:
            for h in s.hunters:
                if h.index == s.local and h.name:
                    self._local_name = h.name
        if mg is None:
            lk.drain()
            return
        mg.set_connected(lk.connected(), getattr(lk, "peer_name", None))
        mg.set_sources(lk.sources())
        for src, gen, ps, _st in lk.drain():
            mg.add_peer(gen, ps, now, src)
        mg.push_local(s.t if s is not None else now, s, self.poller.status)
        mg.pump(now)

    def link_info(self) -> dict[str, Any]:
        lc = getattr(self.cfg, "link", None)
        configured = bool(lc and (lc.listen or lc.peer))
        if self.link is None:
            return {
                "configured": configured,
                "state": "off",
                "peer": None,
                "peers": [],
                "count": 0,
                "merged": False,
                "label": "Link: off",
                "full": False,
                "update_needed": False,
                "legacy_refused": False,
                "error": (lc.problem() or None) if lc else None,
            }
        st = self.link.status()
        up = st["state"] == "on"
        live = self.merger.live_names() if up and self.merger is not None else []
        peers = (live or self._connected_names()) if up else []
        peer = self._shown_names(peers) if up else None
        count = (min(3, len(live)) or 1) if up else 0
        full = bool(not up and st.get("full"))
        merged = bool(up and self.merger is not None and self.merger.active())
        upd = bool(not up and st.get("update_needed"))
        old = bool(not up and st.get("legacy_refused") and not upd)
        label = (
            "Link: " + (peer or "on")
            if up
            else (
                "Link: update needed"
                if upd
                else "Link: partner outdated"
                if old
                else "Link: full"
                if full
                else "Link: off"
            )
        )
        return {
            "configured": True,
            "state": "on" if up else "off",
            "peer": peer,
            "peers": peers,
            "count": count,
            "merged": merged,
            "label": label,
            "update_needed": upd,
            "legacy_refused": old,
            "full": full,
            "error": st.get("error"),
            "rtt_ms": st.get("rtt_ms"),
            "listening": st.get("listening"),
        }

    def step(self) -> float:
        fast = 1.0 / self.cfg.poll_hz
        try:
            s = self.poller.poll()
            if s is None:
                self._period = IDLE_S
            elif s.overlay == addrs.OVERLAY_QUEST:
                self._period = fast
            else:
                self._period = LOBBY_S
            with self._lock:
                if s is None:
                    self.tracker.set_offline(self.poller.status, self.clock())
                else:
                    self.tracker.feed(s)
                    self._note_meal(getattr(self.poller, "kitchen", None))
                if self.link is not None:
                    self._link_step(s)
                if self.tracker._finished or (
                    self.merger is not None and (self.merger.tracker._finished or self._held or self._mdone)
                ):
                    self._save_finished()
        except Exception as e:
            self.last_error = e
        return self._period

    def _note_meal(self, kitchen_state: dict[str, Any] | None) -> None:
        if not kitchen_state:
            return
        meal = kitchen_state.get("meal")
        if meal is None:
            self._meal_armed = True
        elif self._meal_armed:
            self._meal = meal

    def _run(self) -> None:
        fast = 1.0 / self.cfg.poll_hz
        nxt = time.monotonic()
        while not self._stop.is_set():
            period = self.step()
            nxt += period
            if period != fast and nxt < time.monotonic():
                nxt = time.monotonic()
            slack = nxt - time.monotonic()
            if slack > 0:
                self._stop.wait(slack)
            elif slack < -1.0:
                nxt = time.monotonic()

    def snapshot(self) -> Record:
        with self._lock:
            if self.merger is not None and self.merger.active():
                snap = self.merger.tracker.snapshot()
            else:
                snap = self.tracker.snapshot()
            snap["link"] = self.link_info()
            k = getattr(self.poller, "kitchen", None)
            snap["kitchen"] = k if isinstance(k, dict) else None
            return snap

    def session(self) -> list[Record]:
        with self._lock:
            return list(self._session)

    def history(self, limit: int = 20) -> list[Record]:
        return self.store.list(limit)

    def _log_changed(self, ok: bool) -> bool:
        if ok:
            with self._lock:
                self._refresh_history()
        return ok

    def delete_quest(self, quest_id: str) -> bool:
        return self._log_changed(self.store.delete(quest_id))

    def delete_all_quests(self) -> int:
        n = self.store.delete_all(keep_pinned=True)
        self._log_changed(bool(n))
        return n

    def pin_quest(self, quest_id: str, pinned: bool = True) -> bool:
        return self._log_changed(self.store.pin(quest_id, pinned))

    def note_quest(self, quest_id: str, note: str) -> bool:
        return self._log_changed(self.store.set_note(quest_id, note))

    def prune_quests(self) -> int:
        n = self.store.prune(getattr(self.cfg, "max_quests", 0))
        self._log_changed(bool(n))
        return n

    def load_quest(self, quest_id: str) -> Record:
        return self.store.load(quest_id) or {}
