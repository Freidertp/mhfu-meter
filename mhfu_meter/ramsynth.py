from __future__ import annotations

import struct
from collections.abc import Iterable
from typing import Any

from . import addrs
from .engine import Poller
from .mem import MemoryBase
from .model import Sample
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


def _name_bytes(name: str) -> bytes:
    encoded = name[:8].encode("utf-16le")
    return encoded + bytes(addrs.PARTY_NAME_LEN - len(encoded))


def _equip(index: int) -> bytes:
    return bytes([1, 5]) + struct.pack("<H", 100 + index) + bytes([0x10 + index]) * (addrs.EQUIP_LEN - 4)


class SynthMemory(MemoryBase):
    def __init__(self) -> None:
        self.ram = bytearray(RAM_SIZE)
        self.fd: int | None = None
        self._alive = True
        self._hit_n = 0
        self._node_slots: dict[int, int] = {}
        self.put(addrs.GAME_ID_ADDR, addrs.GAME_ID)

    def attach(self) -> str:
        self.fd = 0
        return "ok"

    def alive(self) -> bool:
        return self._alive

    def close(self) -> None:
        self.fd = None

    def read(self, addr: int, n: int) -> bytes | None:
        if self.fd is None or n <= 0:
            return None
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        if off < 0 or off + n > RAM_SIZE:
            return None
        return bytes(self.ram[off : off + n])

    def put(self, addr: int, data: bytes | bytearray) -> None:
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        self.ram[off : off + len(data)] = data

    def p(self, addr: int, fmt: str, *values: int | float) -> None:
        self.put(addr, struct.pack("<" + fmt, *values))

    def set_sample(self, s: Sample) -> None:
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
        written: set[int] = set()
        self._hunters(s, written)
        self._monsters(s, written)

    def _hunters(self, s: Sample, written: set[int]) -> None:
        self.p(addrs.HUNTER_MGR_PTR, "I", MGR)
        ptrs = [hunter.ptr for hunter in s.hunters][: addrs.HUNTER_LIST_LEN]
        self.put(MGR + addrs.HUNTER_LIST_OFF, struct.pack("<6I", *(ptrs + [0] * (6 - len(ptrs)))))
        for hunter in s.hunters[: addrs.HUNTER_LIST_LEN]:
            ptr = hunter.ptr
            written.add(ptr)
            weapon_code = next((raw for raw, key in RAW_TO_KEY.items() if key == hunter.weapon), 0xFF)
            self.p(ptr + addrs.O_VTABLE, "I", hunter.vtable)
            self.p(ptr + addrs.O_HIDX, "HBB", hunter.index, weapon_code, 0)
            self.p(ptr + addrs.O_STATE, "B", hunter.state)
            self.p(ptr + addrs.O_SECTION, "H", hunter.section)
            self.p(ptr + addrs.O_HP, "h", hunter.hp)
            self.p(ptr + addrs.O_DRAWN, "B", hunter.drawn or 0)
            if hunter.ammo is not None:
                self.p(ptr + addrs.O_AMMO, "B", hunter.ammo)
            self.p(ptr + addrs.O_HUNTER_REDHP, "hh", (hunter.max_hp or 0), (hunter.max_hp or 0))
            if hunter.name:
                equip = _equip(hunter.index)
                slot = addrs.PARTY_BASE + hunter.index * addrs.PARTY_STRIDE
                self.put(ptr + addrs.O_EQUIP, equip)
                self.put(slot + addrs.PARTY_EQUIP_OFF, equip)
                self.put(slot + addrs.PARTY_NAME_OFF, _name_bytes(hunter.name))
            else:
                self.put(ptr + addrs.O_EQUIP, bytes(addrs.EQUIP_LEN))
            if hunter.hit_by is not None:
                node = HIT_BASE + (self._hit_n % POOL) * SLOT
                self._hit_n += 1
                self.p(node + addrs.N_OWNER, "I", hunter.hit_by)
                self.p(ptr + addrs.O_NODE, "I", node)
                self.p(hunter.hit_by + addrs.O_CLASS, "B", 1)

    def _monsters(self, s: Sample, written: set[int]) -> None:
        mons = s.monsters[: addrs.MONSTER_TABLE_LEN]
        ptrs = [mon.ptr for mon in mons]
        self.put(addrs.MONSTER_TABLE, struct.pack("<20I", *(ptrs + [0] * (20 - len(ptrs)))))
        slow_start = addrs.SLOW_START
        for mon in mons:
            ptr = mon.ptr
            written.add(ptr)
            self.p(ptr + addrs.O_VTABLE, "I", MON_VT)
            self.p(ptr + addrs.O_SPECIES, "BB", mon.species, 1)
            self.p(ptr + addrs.O_HP, "h", mon.hp)
            self.p(ptr + addrs.O_MAXHP, "h", mon.max_hp)
            self.p(ptr + addrs.O_DEFMULT, "f", mon.defmult)
            self.put(ptr + addrs.O_PENDING, struct.pack("<8h", *mon.pending))
            self.p(ptr + addrs.O_HITFLAG, "B", mon.hit_flag)
            self.put(ptr + addrs.O_ACC, struct.pack("<4H", *[cur & 0xFFFF for cur in mon.acc]))
            self.p(ptr + addrs.O_OWNED, "B", mon.owned)
            self.p(ptr + addrs.O_SECTION, "H", mon.section)
            self.put(ptr + addrs.O_PEND_S2, struct.pack("<5h", *mon.st_pend))
            for key, (amount_off, thr_off, _bit) in addrs.ST_PAIRS.items():
                if key in mon.status:
                    cur, thr = mon.status[key]
                    self.p(ptr + amount_off, "h", cur)
                    if key != "ko":
                        self.p(ptr + thr_off, "h", thr)
            block = bytearray(addrs.SLOW_END - slow_start)
            block[addrs.O_CAP_BYTE - slow_start] = mon.cap_byte & 0xFF
            block[addrs.O_PART_MODE - slow_start] = mon.part_mode
            block[addrs.O_STATUS - slow_start] = mon.status_flags
            struct.pack_into("<h", block, addrs.O_RAGE - slow_start, mon.rage)
            struct.pack_into("<I", block, addrs.O_FLAGS - slow_start, mon.flags)
            block[addrs.O_BROKEN - slow_start] = mon.broken
            block[addrs.O_TARGET - slow_start] = 255 if mon.target is None else mon.target
            ko = mon.status.get("ko")
            struct.pack_into("<h", block, addrs.O_KO_THR - slow_start, ko[1] if ko else 0)
            for i, part in enumerate(mon.parts[: addrs.PART_N]):
                off = addrs.O_PART_BASE + addrs.PART_STRIDE * i - slow_start
                block[off] = part[0]
                struct.pack_into("<h", block, off + 4, part[1])
                block[off + 6] = part[2]
            self.put(ptr + slow_start, block)
            self.p(
                addrs.SPECIES_TABLE + mon.species * addrs.SPECIES_STRIDE + addrs.SPECIES_LIMP_OFF,
                "f",
                2.0 if mon.limp_r is None else mon.limp_r,
            )
            node = mon.node
            if node is None:
                self.p(ptr + addrs.O_NODE, "I", 0)
                continue
            slot = self._node_slots.setdefault(ptr, len(self._node_slots) % POOL)
            node_base = NODE_BASE + slot * SLOT
            self.p(ptr + addrs.O_NODE, "I", node_base)
            self.put(node_base, bytes(addrs.NODE_READ))
            self.p(node_base + addrs.N_OWNER, "I", node.owner_ptr)
            self.p(node_base + addrs.N_MOTION, "BB", node.motion, node.dtype)
            self.p(node_base + addrs.N_CRIT, "B", node.crit_bits)
            self.p(node_base + addrs.N_KO, "B", node.ko)
            if node.owner_ptr not in written and addrs.PTR_MIN <= node.owner_ptr < addrs.PTR_MAX:
                self.p(node.owner_ptr + addrs.O_HIDX, "H", node.owner_hunter_index)
                self.p(node.owner_ptr + addrs.O_CLASS, "B", node.owner_class)


def synthesize(
    samples: Iterable[Sample], rec_dir: str | None, source: str | None = None
) -> list[tuple[Any, str, float]]:
    sample_list = list(samples)
    synth = SynthMemory()
    cur = {"t": sample_list[0].t if sample_list else 0.0, "wall": sample_list[0].wall if sample_list else 0.0}
    writer = RecordingWriter(rec_dir, default_meta(synthetic=True, source=source, poll_hz=None))
    rec = RecordingMemory(synth, writer, dump_every_s=0.5, time_fn=lambda: cur["t"], wall_fn=lambda: cur["wall"])
    poller = Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)
    out: list[tuple[Any, str, float]] = []
    for s in sample_list:
        cur["t"], cur["wall"] = s.t, s.wall
        synth.set_sample(s)
        d = poller.poll()
        out.append((d, poller.status, s.t))
    synth._alive = False
    for _ in range(400):
        cur["t"] += 0.004
        cur["wall"] += 0.004
        d = poller.poll()
        out.append((d, poller.status, cur["t"]))
        if d is None:
            break
    rec.end()
    writer.close({"synthetic": True, "source": source, "samples": len(sample_list)})
    return out
