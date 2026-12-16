from __future__ import annotations

import struct

from . import addrs
from .engine import Poller
from .mem import MemoryBase
from .ramrec import RecordingMemory, RecordingWriter, default_meta
from .weapons import RAW_TO_KEY

RAM_SIZE = 0x2000000
LOCAL_BLK = 0x09E00000
MGR = 0x09E00100
MON_VT = 0x089BC000
NODE_BASE = 0x09E10000
HIT_BASE = 0x09E40000
SLOT = 0x100
POOL = 0x1000


def _name_bytes(name):
    b = name[:8].encode("utf-16le")
    return b + bytes(addrs.PARTY_NAME_LEN - len(b))


def _equip(idx):
    return bytes([1, 5]) + struct.pack("<H", 100 + idx) + bytes([0x10 + idx]) * (addrs.EQUIP_LEN - 4)


class SynthMemory(MemoryBase):
    def __init__(self):
        self.ram = bytearray(RAM_SIZE)
        self.fd = None
        self._alive = True
        self._hit_n = 0
        self._node_slots = {}
        self.put(addrs.GAME_ID_ADDR, addrs.GAME_ID)

    def attach(self):
        self.fd = 0
        return "ok"

    def alive(self):
        return self._alive

    def close(self):
        self.fd = None

    def read(self, addr, n):
        if self.fd is None or n <= 0:
            return None
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        if off < 0 or off + n > RAM_SIZE:
            return None
        return bytes(self.ram[off : off + n])

    def put(self, addr, data):
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        self.ram[off : off + len(data)] = data

    def p(self, addr, fmt, *v):
        self.put(addr, struct.pack("<" + fmt, *v))

    def set_sample(self, s):
        if s.overlay:
            self.put(addrs.OVERLAY_ADDR, addrs.OVERLAY_MAGIC + bytes(0x3C))
            self.put(
                addrs.OVERLAY_ADDR + addrs.OVERLAY_NAME_OFF, s.overlay.encode("ascii") + bytes(0x20 - len(s.overlay))
            )
        if s.overlay != addrs.OVERLAY_QUEST:
            return
        self.p(addrs.QUEST_TIMER, "I", s.timer)
        self.p(addrs.QUEST_REWARD, "I", s.reward)
        self.p(addrs.QUEST_STATE, "B", s.quest_state)
        self.p(addrs.QUEST_PENALTY, "I", s.penalty)
        self.p(addrs.LOCAL_PTR_ADDR, "I", LOCAL_BLK)
        self.p(LOCAL_BLK + addrs.LOCAL_IDX_OFF, "B", s.local)
        written = set()
        self._hunters(s, written)
        self._monsters(s, written)

    def _hunters(self, s, written):
        self.p(addrs.HUNTER_MGR_PTR, "I", MGR)
        ptrs = [h.ptr for h in s.hunters][: addrs.HUNTER_LIST_LEN]
        self.put(MGR + addrs.HUNTER_LIST_OFF, struct.pack("<6I", *(ptrs + [0] * (6 - len(ptrs)))))
        for h in s.hunters[: addrs.HUNTER_LIST_LEN]:
            p = h.ptr
            written.add(p)
            wpn = next((raw for raw, key in RAW_TO_KEY.items() if key == h.weapon), 0xFF)
            self.p(p + addrs.O_VTABLE, "I", h.vtable)
            self.p(p + addrs.O_HIDX, "HBB", h.index, wpn, 0)
            self.p(p + addrs.O_STATE, "B", h.state)
            self.p(p + addrs.O_SECTION, "H", h.section)
            self.p(p + addrs.O_HP, "h", h.hp)
            self.p(p + addrs.O_DRAWN, "B", h.drawn or 0)
            if getattr(h, "ammo", None) is not None:
                self.p(p + addrs.O_AMMO, "B", h.ammo)
            self.p(p + addrs.O_HUNTER_REDHP, "hh", (h.max_hp or 0), (h.max_hp or 0))
            if h.name:
                eq = _equip(h.index)
                slot = addrs.PARTY_BASE + h.index * addrs.PARTY_STRIDE
                self.put(p + addrs.O_EQUIP, eq)
                self.put(slot + addrs.PARTY_EQUIP_OFF, eq)
                self.put(slot + addrs.PARTY_NAME_OFF, _name_bytes(h.name))
            else:
                self.put(p + addrs.O_EQUIP, bytes(addrs.EQUIP_LEN))
            if h.hit_by is not None:
                n = HIT_BASE + (self._hit_n % POOL) * SLOT
                self._hit_n += 1
                self.p(n + addrs.N_OWNER, "I", h.hit_by)
                self.p(p + addrs.O_NODE, "I", n)
                self.p(h.hit_by + addrs.O_CLASS, "B", 1)

    def _monsters(self, s, written):
        mons = s.monsters[: addrs.MONSTER_TABLE_LEN]
        ptrs = [m.ptr for m in mons]
        self.put(addrs.MONSTER_TABLE, struct.pack("<20I", *(ptrs + [0] * (20 - len(ptrs)))))
        S = addrs.SLOW_START
        for m in mons:
            p = m.ptr
            written.add(p)
            self.p(p + addrs.O_VTABLE, "I", MON_VT)
            self.p(p + addrs.O_SPECIES, "BB", m.species, 1)
            self.p(p + addrs.O_HP, "h", m.hp)
            self.p(p + addrs.O_MAXHP, "h", m.max_hp)
            self.p(p + addrs.O_DEFMULT, "f", m.defmult)
            self.put(p + addrs.O_PENDING, struct.pack("<8h", *m.pending))
            self.p(p + addrs.O_HITFLAG, "B", m.hit_flag)
            self.put(p + addrs.O_ACC, struct.pack("<4H", *[a & 0xFFFF for a in m.acc]))
            self.p(p + addrs.O_OWNED, "B", m.owned)
            self.p(p + addrs.O_SECTION, "H", m.section)
            self.put(p + addrs.O_PEND_S2, struct.pack("<5h", *m.st_pend))
            for k, (ao, to, _bit) in addrs.ST_PAIRS.items():
                if k in m.status:
                    a, t = m.status[k]
                    self.p(p + ao, "h", a)
                    if k != "ko":
                        self.p(p + to, "h", t)
            blk = bytearray(addrs.SLOW_END - S)
            blk[addrs.O_CAP_BYTE - S] = m.cap_byte & 0xFF
            blk[addrs.O_PART_MODE - S] = m.part_mode
            blk[addrs.O_STATUS - S] = m.status_flags
            struct.pack_into("<h", blk, addrs.O_RAGE - S, m.rage)
            struct.pack_into("<I", blk, addrs.O_FLAGS - S, m.flags)
            blk[addrs.O_BROKEN - S] = m.broken
            blk[addrs.O_TARGET - S] = 255 if m.target is None else m.target
            ko = m.status.get("ko")
            struct.pack_into("<h", blk, addrs.O_KO_THR - S, ko[1] if ko else 0)
            for i, part in enumerate(m.parts[: addrs.PART_N]):
                o = addrs.O_PART_BASE + addrs.PART_STRIDE * i - S
                blk[o] = part[0]
                struct.pack_into("<h", blk, o + 4, part[1])
                blk[o + 6] = part[2]
            self.put(p + S, blk)
            self.p(
                addrs.SPECIES_TABLE + m.species * addrs.SPECIES_STRIDE + addrs.SPECIES_LIMP_OFF,
                "f",
                2.0 if m.limp_r is None else m.limp_r,
            )
            n = m.node
            if n is None:
                self.p(p + addrs.O_NODE, "I", 0)
                continue
            slot = self._node_slots.setdefault(p, len(self._node_slots) % POOL)
            nb = NODE_BASE + slot * SLOT
            self.p(p + addrs.O_NODE, "I", nb)
            self.put(nb, bytes(addrs.NODE_READ))
            self.p(nb + addrs.N_OWNER, "I", n.owner_ptr)
            self.p(nb + addrs.N_MOTION, "BB", n.motion, n.dtype)
            self.p(nb + addrs.N_CRIT, "B", n.crit_bits)
            self.p(nb + addrs.N_KO, "B", n.ko)
            if n.owner_ptr not in written and addrs.PTR_MIN <= n.owner_ptr < addrs.PTR_MAX:
                self.p(n.owner_ptr + addrs.O_HIDX, "H", n.owner_hunter_index)
                self.p(n.owner_ptr + addrs.O_CLASS, "B", n.owner_class)


def synthesize(samples, rec_dir, source=None):
    samples = list(samples)
    sm = SynthMemory()
    cur = {"t": samples[0].t if samples else 0.0, "wall": samples[0].wall if samples else 0.0}
    writer = RecordingWriter(rec_dir, default_meta(synthetic=True, source=source, poll_hz=None))
    rec = RecordingMemory(sm, writer, dump_every_s=0.5, time_fn=lambda: cur["t"], wall_fn=lambda: cur["wall"])
    poller = Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)
    out = []
    for s in samples:
        cur["t"], cur["wall"] = s.t, s.wall
        sm.set_sample(s)
        d = poller.poll()
        out.append((d, poller.status, s.t))
    sm._alive = False
    for _ in range(400):
        cur["t"] += 0.004
        cur["wall"] += 0.004
        d = poller.poll()
        out.append((d, poller.status, cur["t"]))
        if d is None:
            break
    rec.end()
    writer.close({"synthetic": True, "source": source, "samples": len(samples)})
    return out
