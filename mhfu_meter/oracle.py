from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeGuard

Frame = dict[str, Any]
Truth = dict[str, Any]
Check = Callable[..., None]


class MemoryImage(Protocol):
    def read(self, addr: int, n: int) -> bytes | None: ...


OVL_ADDR, OVL_NAME_OFF, OVL_MAGIC, OVL_QUEST = 0x09A5F300, 0x20, b"MWo3", "game_task.ovl"
MON_TABLE, MON_TABLE_N = 0x09C12240, 20
HUNTER_MGR, HUNTER_LIST_OFF, HUNTER_LIST_N = 0x09A4F204, 0x0C, 6
LOCAL_PTR, LOCAL_IDX_OFF = 0x089CC558, 0x28
QUEST_TIMER, QUEST_STATE0, QUEST_STATE6, QUEST_REWARD, QUEST_PENALTY = (
    0x09A05F10,
    0x09A05F00,
    0x09A05F06,
    0x09A05F14,
    0x09A05F18,
)
PTR_MIN, PTR_MAX = 0x08800000, 0x0A000000
VT_MIN, VT_MAX, HUNTER_VT = 0x089B0000, 0x089C8000, 0x089BB3CC
E_HIDX, E_SPECIES = 0x1E6, 0x1E8
E_SECTION = 0x29A
COMRADE_NAME = 0x09A03FB0
E_STATE, E_HP, E_DEFMULT, E_MAXHP, E_ACC = 0x298, 0x2E4, 0x384, 0x41E, 0x482
E_OWNED, E_STATUS, E_RAGE, E_FLAGS, E_BROKEN, E_TARGET = 0x6DB, 0x522, 0x56C, 0x638, 0x577, 0x511
E_PART_MODE, E_PART_BASE, E_CAP, E_EQUIP = 0x4C2, 0x57C, 0x4BC, 0x4E8
E_PEND_POISON = 0x390
ENRAGED = 0x20
STATUS = {
    "s1": (0x44C, 0x44A, 0x01),
    "s2": (0x446, 0x444, 0x02),
    "poison": (0x388, 0x450, 0x04),
    "s4": (0x458, 0x456, 0x08),
    "ko": (0x440, 0x566, 0x10),
}
PARTY_BASE, PARTY_STRIDE, PARTY_SLOTS, PARTY_NAME, PARTY_EQUIP = 0x09A1FFD8, 0xC8, 4, 0x08, 0x40
LOCAL_CHAR, LOCAL_CHAR_EQUIP = 0x0999A240, 0x20
SPECIES_TABLE, SPECIES_STRIDE, SPECIES_LIMP = 0x09BB8AB0, 0x1D0, 0x108
NEVER_CAPTURE = frozenset({54, 59, 60, 64, 65, 76, 79, 80, 88})
FPS = 30
OVERKILL_WINDOW_S = 0.5
RECENT_S = 1.0
WEAPONS = {
    0: "gs",
    1: "hbg",
    2: "hammer",
    3: "lance",
    4: "sns",
    5: "lbg",
    6: "db",
    7: "ls",
    8: "hh",
    9: "gl",
    10: "bow",
}
LARGE = {
    1: "Rathian",
    2: "Fatalis",
    6: "Yian Kut-Ku",
    7: "Lao-Shan Lung",
    8: "Cephadrome",
    11: "Rathalos",
    14: "Diablos",
    15: "Khezu",
    17: "Gravios",
    20: "Gypceros",
    21: "Plesioth",
    22: "Basarios",
    26: "Monoblos",
    27: "Velocidrome",
    28: "Gendrome",
    31: "Iodrome",
    33: "Kirin",
    36: "Crimson Fatalis",
    37: "Pink Rathian",
    38: "Blue Yian Kut-Ku",
    39: "Purple Gypceros",
    40: "Yian Garuga",
    41: "Silver Rathalos",
    42: "Gold Rathian",
    43: "Black Diablos",
    44: "White Monoblos",
    45: "Red Khezu",
    46: "Green Plesioth",
    47: "Black Gravios",
    48: "Daimyo Hermitaur",
    49: "Azure Rathalos",
    50: "Ashen Lao-Shan Lung",
    51: "Blangonga",
    52: "Congalala",
    53: "Rajang",
    54: "Kushala Daora",
    55: "Shen Gaoren",
    58: "Yama Tsukami",
    59: "Chameleos",
    60: "Rusted Kushala Daora",
    64: "Lunastra",
    65: "Teostra",
    67: "Shogun Ceanataur",
    68: "Bulldrome",
    71: "White Fatalis",
    72: "Yama Tsukami",
    75: "Tigrex",
    76: "Akantor",
    77: "Giadrome",
    78: "Yian Garuga",
    79: "King Shakalaka",
    80: "Vespoid Queen",
    81: "Nargacuga",
    82: "Hypnocatrice",
    83: "Lavasioth",
    84: "Copper Blangonga",
    85: "Emerald Congalala",
    86: "Plum Daimyo Hermitaur",
    87: "Terra Shogun Ceanataur",
    88: "Ukanlos",
    89: "Furious Rajang",
}


def capture_math(
    r: float | None, cap_byte: int, hp: int, max_hp: int, species: int
) -> tuple[float | None, float | None, bool]:
    if r is None or not r > 0:
        return None, None, False
    v = max(cap_byte, 0)
    m = 1.0 if v < 8 else 0.5 if v < 16 else 0.6 if v < 24 else 0.5
    limp = round(100 * r * m, 1)
    if species in NEVER_CAPTURE:
        return limp, None, False
    return limp, round(100 * (r + 0.1) * m, 1), 0 < hp <= int((max_hp * (r + 0.1)) * m)


def _ptr_ok(p: int | None) -> TypeGuard[int]:
    return p is not None and PTR_MIN <= p < PTR_MAX and p % 4 == 0


class _Rd:
    def __init__(self, mem: MemoryImage) -> None:
        self.mem = mem

    def b(self, a: int, n: int) -> bytes | None:
        try:
            v = self.mem.read(a, n)
        except Exception:
            return None
        return v if v is not None and len(v) == n else None

    def u8(self, a: int) -> int | None:
        v = self.b(a, 1)
        return None if v is None else v[0]

    def s8(self, a: int) -> int | None:
        v = self.u8(a)
        return None if v is None else v - 256 if v > 127 else v

    def u16(self, a: int) -> int | None:
        v = self.b(a, 2)
        return None if v is None else struct.unpack("<H", v)[0]

    def s16(self, a: int) -> int | None:
        v = self.b(a, 2)
        return None if v is None else struct.unpack("<h", v)[0]

    def u32(self, a: int) -> int | None:
        v = self.b(a, 4)
        return None if v is None else struct.unpack("<I", v)[0]

    def f32(self, a: int) -> float | None:
        v = self.b(a, 4)
        return None if v is None else struct.unpack("<f", v)[0]


def _name16(b: bytes | None) -> str | None:
    if not b:
        return None
    s = b.decode("utf-16le", "replace").split("\0", 1)[0]
    s = "".join(c for c in s if c.isprintable() and c != "�").strip()
    return s or None


def _comrade_name(rd: _Rd) -> str | None:
    b = rd.b(COMRADE_NAME, 0x14)
    if not b:
        return None
    raw = b.split(b"\0", 1)[0]
    if not raw or any(c < 0x20 or c > 0x7E for c in raw):
        return None
    return raw.decode("ascii").strip() or None


def _hunter_name(rd: _Rd, ptr: int, idx: int) -> str | None:
    eq = rd.b(ptr + E_EQUIP, 0x48)
    if not eq or not any(eq):
        return None
    slots = [idx] + [i for i in range(PARTY_SLOTS) if i != idx]
    places = [
        (PARTY_BASE + i * PARTY_STRIDE + PARTY_NAME, PARTY_BASE + i * PARTY_STRIDE + PARTY_EQUIP)
        for i in slots
        if 0 <= i < PARTY_SLOTS
    ]
    places.append((LOCAL_CHAR, LOCAL_CHAR + LOCAL_CHAR_EQUIP))
    for nat, eat in places:
        if rd.b(eat, 0x48) == eq:
            n = _name16(rd.b(nat, 0x10))
            if n:
                return n
    return None


E_AMMO = 0x689
AMMO_MAX = 63


def _ammo(rd: _Rd, p: int, weapon: str | None) -> int | None:
    if weapon not in ("hbg", "lbg"):
        return None
    a = rd.u8(p + E_AMMO)
    return a if a is not None and a <= AMMO_MAX else None


def decode_raw(mem: MemoryImage, limp_cache: dict[int, float | None] | None = None) -> Frame:
    rd = _Rd(mem)
    limp_cache = {} if limp_cache is None else limp_cache
    hdr = rd.b(OVL_ADDR, 0x40)
    if hdr is None:
        return {"overlay": None}
    ov = hdr[OVL_NAME_OFF:].split(b"\0", 1)[0].decode("ascii", "replace") if hdr[:4] == OVL_MAGIC else ""
    f: Frame = {
        "overlay": ov,
        "timer": None,
        "reward": None,
        "penalty": None,
        "qs0": None,
        "qs6": None,
        "local": None,
        "hunters": None,
        "monsters": None,
    }
    if ov != OVL_QUEST:
        return f
    f["timer"], f["reward"], f["penalty"] = rd.u32(QUEST_TIMER), rd.u32(QUEST_REWARD), rd.u32(QUEST_PENALTY)
    f["qs0"], f["qs6"] = rd.u8(QUEST_STATE0), rd.u8(QUEST_STATE6)
    lp = rd.u32(LOCAL_PTR)
    f["local"] = rd.u8(lp + LOCAL_IDX_OFF) if _ptr_ok(lp) else 0
    mgr = rd.u32(HUNTER_MGR)
    if _ptr_ok(mgr):
        lst = rd.b(mgr + HUNTER_LIST_OFF, 4 * HUNTER_LIST_N)
        if lst is not None:
            hs = []
            for p in struct.unpack(f"<{HUNTER_LIST_N}I", lst):
                if not _ptr_ok(p):
                    continue
                vt, idx, ident = rd.u32(p), rd.u16(p + E_HIDX), rd.b(p + E_SPECIES, 2)
                hp, st = rd.s16(p + E_HP), rd.u8(p + E_STATE)
                if vt is None or not VT_MIN <= vt < VT_MAX or idx is None or idx > 3 or hp is None or st is None:
                    continue
                player = vt == HUNTER_VT and ident is not None and ident[1] == 0
                hs.append(
                    {
                        "index": idx,
                        "vtable": vt,
                        "hp": hp,
                        "state": st,
                        "weapon": WEAPONS.get(ident[0]) if player and ident else None,
                        "ammo": _ammo(rd, p, WEAPONS.get(ident[0]) if player and ident else None),
                        "name": _hunter_name(rd, p, idx) if player else _comrade_name(rd),
                    }
                )
            f["hunters"] = hs
    elif mgr is not None:
        f["hunters"] = []
    raw = rd.b(MON_TABLE, 4 * MON_TABLE_N)
    if raw is not None:
        ms = []
        for p in struct.unpack(f"<{MON_TABLE_N}I", raw):
            if not _ptr_ok(p):
                continue
            vt, ident = rd.u32(p), rd.b(p + E_SPECIES, 2)
            if vt is None or not VT_MIN <= vt < VT_MAX or ident is None or ident[1] != 1:
                continue
            sp = ident[0]
            mx, hp = rd.s16(p + E_MAXHP), rd.s16(p + E_HP)
            if mx is None or hp is None or mx <= 0:
                continue
            m: Frame = {
                "ptr": p,
                "species": sp,
                "hp": hp,
                "max_hp": mx,
                "defmult": rd.f32(p + E_DEFMULT),
                "owned": rd.u8(p + E_OWNED),
                "flags": rd.u32(p + E_FLAGS),
                "rage": rd.s16(p + E_RAGE),
                "sflags": rd.u8(p + E_STATUS),
                "broken": rd.u8(p + E_BROKEN),
                "part_mode": rd.u8(p + E_PART_MODE),
                "cap": rd.s8(p + E_CAP),
                "target": rd.u8(p + E_TARGET),
                "section": rd.u16(p + E_SECTION),
            }
            acc = rd.b(p + E_ACC, 8)
            m["acc"] = list(struct.unpack("<4H", acc)) if acc else None
            status: dict[str, list[int]] = {}
            for k, (ao, to, _bit) in STATUS.items():
                a, th = rd.s16(p + ao), rd.s16(p + to)
                if a is not None and th is not None:
                    status[k] = [a, th]
            m["status"] = status or None
            m["pend_poison"] = rd.s16(p + E_PEND_POISON)
            parts, ok = [], True
            for i in range(8):
                o = p + E_PART_BASE + 8 * i
                a, d, c = rd.u8(o), rd.s16(o + 4), rd.u8(o + 6)
                if a is None or d is None or c is None:
                    ok = False
                    break
                parts.append([a, d, c])
            m["parts"] = parts if ok else None
            if sp not in limp_cache:
                v = rd.f32(SPECIES_TABLE + sp * SPECIES_STRIDE + SPECIES_LIMP)
                limp_cache[sp] = v if v is not None and 0.0 <= v <= 1.0 else None
            m["limp_r"] = limp_cache[sp]
            ms.append(m)
        f["monsters"] = ms
    return f


def decode_sample(s: Any) -> Frame:
    hs = [
        {
            "index": h.index,
            "vtable": h.vtable,
            "hp": h.hp,
            "state": h.state,
            "weapon": getattr(h, "weapon", None),
            "name": getattr(h, "name", None),
            "ammo": getattr(h, "ammo", None),
        }
        for h in s.hunters
    ]
    ms = [
        {
            "ptr": m.ptr,
            "species": m.species,
            "hp": m.hp,
            "max_hp": m.max_hp,
            "defmult": m.defmult,
            "owned": m.owned,
            "flags": m.flags,
            "rage": m.rage,
            "sflags": m.status_flags if m.status else None,
            "broken": m.broken if m.parts else None,
            "part_mode": m.part_mode if m.parts else None,
            "cap": m.cap_byte if m.limp_r is not None else None,
            "target": m.target,
            "section": m.section,
            "acc": list(m.acc),
            "status": {k: list(v) for k, v in m.status.items()} or None,
            "pend_poison": m.st_pend[2] if m.status else None,
            "parts": [list(p) for p in m.parts] or None,
            "limp_r": m.limp_r,
        }
        for m in s.monsters
    ]
    return {
        "overlay": s.overlay,
        "timer": s.timer,
        "reward": s.reward,
        "penalty": s.penalty or None,
        "qs0": s.quest_state,
        "qs6": None,
        "local": s.local,
        "hunters": hs,
        "monsters": ms,
    }


class MixedImage:
    def __init__(self, main: MemoryImage, extra: MemoryImage | None) -> None:
        self.main, self.extra = main, extra

    def read(self, addr: int, n: int) -> bytes | None:
        if addr == QUEST_STATE6 and n == 1 and self.extra is not None:
            return self.extra.read(addr, n)
        return self.main.read(addr, n)


class _Mon:
    def __init__(self, f: Frame, t: float) -> None:
        self.ptr, self.species, self.max_hp = f["ptr"], f["species"], f["max_hp"]
        self.large = self.species in LARGE
        self.first_t = self.last_t = t
        self.hp_first = self.hp_prev = max(f["hp"], 0)
        self.defmult = self.dm_first = f["defmult"] if f["defmult"] is not None else 1.0
        self.hp_lost = 0
        self.drop_frames = 0
        self.remote_drop = 0
        self.remote_drops = 0
        acc = f["acc"] or [0] * 4
        self.acc_last = list(acc)
        self.acc_pre = [a if a < 0x8000 else 0 for a in acc]
        self.acc_alive, self.acc_dead = [0] * 4, [0] * 4
        self.hit_frames = [0] * 4
        self.est = [0.0] * 4
        self.hit_log: list[tuple[float, int, int]] = []
        self.first_dmg_t: float | None = None
        self.last_dmg_t: float | None = None
        self.growth: list[tuple[float, int, float]] = []
        self.max_dmg = [0] * 4
        self.owned_all, self.remote_frames, self.frames = True, 0, 0
        self.dead_t: float | None = None
        self.rage: list[list[float | None]] = []
        self.flags_seen = False
        self.rage_left: int | None = None
        self.fl_prev: dict[str, bool] = {}
        self.procs: dict[str, int] = {}
        self.events: list[tuple[float, str]] = []
        self.pp_prev: int | None = None
        self.pend_seen = False
        self.pcyc: dict[int, int] = {}
        self.pshare: dict[int, dict[int, int]] = {}
        self.pdrop: dict[int, int] = {}
        self.pamb: set[int] = set()
        self.pdrop_all: dict[int, int] = {}
        self.grow_t = -1e9
        self.status_final: dict[str, list[int]] = {}
        self.status_seen = False
        self.parts_seen, self.part_mode = False, 0
        self.parts: dict[int, dict[str, Any]] = {}
        self.breaks: list[tuple[float, int]] = []
        self.broken_last = 0
        self.cap, self.limp_r = 0, None
        self.target, self.target_seen = None, False
        self.enraged = False
        self.sflags = 0
        self.section = 0
        self.present = True
        self.hp_final = self.hp_first

    @property
    def dead(self) -> bool:
        return self.hp_final <= 0


class _Q:
    def __init__(self, f: Frame, t: float) -> None:
        self.t0 = self.t_last = t
        self.timer_start = self.timer_last = f["timer"]
        self.timer_zero = False
        self.penalty = f["penalty"] or 0
        seed = (
            round((3 * self.penalty - f["reward"]) / self.penalty)
            if self.penalty > 0 and f["reward"] is not None
            else 0
        )
        self.seed = seed if 0 <= seed <= 3 else 0
        self.local = f["local"] or 0
        self.hunters: dict[int, dict[str, Any]] = {}
        self.faints: list[dict[str, Any]] = []
        self.taken_events: list[tuple[float, int, int, int]] = []
        self.mons: list[_Mon] = []
        self.cur: dict[int, _Mon] = {}
        self.qs0_cleared = False
        self.qs6: int | None = None
        self.combat_start: float | None = None
        self.all_dead_t: float | None = None
        self.rf: tuple[int, int] | None = None
        self.closing = False


class Oracle:
    def __init__(self) -> None:
        self._limp: dict[int, float | None] = {}
        self._q: _Q | None = None
        self._done: list[Truth] = []
        self.frames = 0

    def observe(self, mem: MemoryImage, t: float) -> None:
        self._feed(decode_raw(mem, self._limp), t)

    def observe_sample(self, s: Any) -> None:
        self._feed(decode_sample(s), s.t)

    def _feed(self, f: Frame, t: float) -> None:
        if f.get("overlay") is None:
            return
        self.frames += 1
        if f["overlay"] != OVL_QUEST:
            self._finish()
            return
        q = self._q
        tm = f["timer"]
        if q is not None and tm is not None and q.timer_last is not None and tm > q.timer_last + 3 * FPS and tm > 0:
            self._finish()
            q = None
        if q is None:
            if not f["hunters"] or tm is None:
                return
            q = self._q = _Q(f, t)
        q.t_last = t
        if tm is not None:
            q.timer_last = tm
            if tm <= 0 < (q.timer_start or 0):
                q.timer_zero = True
        if f["local"] is not None:
            q.local = f["local"]
        if f["qs0"] == 2:
            q.qs0_cleared = True
        if f["qs6"] is not None:
            q.qs6 = f["qs6"]
            if f["qs6"] in (4, 5):
                q.closing = True
        if f["hunters"] is not None:
            self._hunters(q, f["hunters"], t)
        if f["monsters"] is not None:
            self._monsters(q, f["monsters"], t)
        self._derived(q, f, t)

    def _hunters(self, q: _Q, hs: list[Frame], t: float) -> None:
        for h in hs:
            st = q.hunters.setdefault(
                h["index"],
                {
                    "vtable": h["vtable"],
                    "weapon": None,
                    "name": None,
                    "down": None,
                    "hp": None,
                    "taken": 0,
                    "taken_hits": 0,
                    "healed": 0,
                    "max_hit": 0,
                    "ammo_log": [],
                },
            )
            st["vtable"] = h["vtable"]
            am = h.get("ammo")
            if am is not None and (not st["ammo_log"] or st["ammo_log"][-1][1] != am):
                st["ammo_log"].append((t - q.t0, am))
            if h.get("weapon"):
                st["weapon"] = h["weapon"]
            if h.get("name"):
                st["name"] = h["name"]
            down = h["hp"] <= 0 or h["state"] == 3
            new = max(h["hp"], 0)
            if st["down"] is False and st["hp"] is not None:
                if new < st["hp"]:
                    st["taken"] += st["hp"] - new
                    st["taken_hits"] += 1
                    st["max_hit"] = max(st["max_hit"], st["hp"] - new)
                    q.taken_events.append((t - q.t0, h["index"], new - st["hp"], new))
                elif new > st["hp"] and not down:
                    st["healed"] += new - st["hp"]
                    q.taken_events.append((t - q.t0, h["index"], new - st["hp"], new))
            st["hp"] = new
            if st["down"] is False and down:
                q.faints.append({"t": t - q.t0, "index": h["index"], "vtable": h["vtable"]})
            st["down"] = down

    def _monsters(self, q: _Q, ms: list[Frame], t: float) -> None:
        seen = set()
        for f in ms:
            seen.add(f["ptr"])
            m = q.cur.get(f["ptr"])
            if m is not None:
                hp = f["hp"]
                reborn = (
                    hp >= f["max_hp"]
                    and hp > m.hp_prev
                    and f["acc"] is not None
                    and not any(f["acc"])
                    and any(m.acc_last)
                )
                if m.species != f["species"] or m.max_hp != f["max_hp"] or reborn:
                    m.present = False
                    m = None
            if m is None:
                m = _Mon(f, t)
                q.cur[f["ptr"]] = m
                q.mons.append(m)
                first = True
            else:
                first = False
            m.present = True
            m.frames += 1
            m.last_t = t
            self._mon_frame(q, m, f, t, first)
        for p, m in q.cur.items():
            if p not in seen:
                m.present = False

    def _mon_frame(self, q: _Q, m: _Mon, f: Frame, t: float, first: bool) -> None:
        rel = t - q.t0
        hp = max(f["hp"], 0)
        if f["defmult"] is not None and 0.0 < f["defmult"] < 4.0:
            m.defmult = f["defmult"]
        owned = f["owned"]
        if owned is not None:
            m.remote_frames += owned == 0
            m.owned_all = m.owned_all and owned != 0
        alive_before = m.hp_prev > 0
        grown = []
        if not first:
            if f["acc"] is not None:
                for i in range(4):
                    d = (f["acc"][i] - m.acc_last[i]) & 0xFFFF
                    if d >= 0x8000:
                        d = f["acc"][i]
                    if d > 0:
                        grown.append(i)
                        m.grow_t = rel
                        if alive_before:
                            m.acc_alive[i] += d
                            m.hit_frames[i] += 1
                            m.est[i] += d * m.defmult
                            m.max_dmg[i] = max(m.max_dmg[i], int(d * m.defmult))
                            m.growth.append((t, i, d * m.defmult))
                            m.hit_log.append((rel, i, d))
                            m.last_dmg_t = rel
                            m.first_dmg_t = rel if m.first_dmg_t is None else m.first_dmg_t
                            if m.large and q.combat_start is None:
                                q.combat_start = t
                        else:
                            m.acc_dead[i] += d
                m.acc_last = list(f["acc"])
            if alive_before and hp < m.hp_prev:
                if f["sflags"] is not None and f["sflags"] & 0x04 and not grown and "poison" in (f["status"] or {}):
                    cycle = m.procs.get("poison", 0) + (1 if m.fl_prev.get("poison") is False else 0)
                    m.pdrop_all[cycle] = m.pdrop_all.get(cycle, 0) + m.hp_prev - hp
                    if rel - m.grow_t >= 1.0:
                        m.pdrop[cycle] = m.pdrop.get(cycle, 0) + m.hp_prev - hp
                m.hp_lost += m.hp_prev - hp
                m.last_dmg_t = rel
                m.first_dmg_t = rel if m.first_dmg_t is None else m.first_dmg_t
                m.drop_frames += 1
                if owned == 0:
                    m.remote_drop += m.hp_prev - hp
                    m.remote_drops += 1
                if m.large and q.combat_start is None:
                    q.combat_start = t
        elif f["acc"] is not None:
            m.acc_last = list(f["acc"])
        m.hp_prev = m.hp_final = hp
        if hp <= 0 and m.dead_t is None:
            m.dead_t = rel
        if f["flags"] is not None:
            if f["flags"]:
                m.flags_seen = True
            en = bool(f["flags"] & ENRAGED)
            if en and not m.enraged:
                m.rage.append([rel, None])
            elif m.enraged and not en and m.rage and m.rage[-1][1] is None:
                m.rage[-1][1] = rel
            m.enraged = en
            m.rage_left = f.get("rage")
        pp = f.get("pend_poison")
        if pp is not None:
            m.pend_seen = True
            if m.pp_prev is not None:
                g = pp - m.pp_prev if pp >= m.pp_prev else pp
                if g > 0:
                    if len(grown) == 1:
                        m.pcyc[grown[0]] = m.pcyc.get(grown[0], 0) + g
                    else:
                        m.pamb.add(m.procs.get("poison", 0) + 1)
            m.pp_prev = pp
        if f["status"]:
            m.status_seen = True
            m.status_final = {k: list(v) for k, v in f["status"].items()}
        if f.get("section") is not None:
            m.section = f["section"]
        if f["sflags"] is not None:
            m.sflags = f["sflags"]
            if f["status"]:
                for k, (_ao, _to, bit) in STATUS.items():
                    if k not in f["status"]:
                        continue
                    on = bool(f["sflags"] & bit)
                    if on and m.fl_prev.get(k) is False:
                        m.procs[k] = m.procs.get(k, 0) + 1
                        m.events.append((rel, "stun" if k == "ko" else k))
                        if k == "poison":
                            m.pshare[m.procs[k]] = dict(m.pcyc)
                            m.pcyc = {}
                    m.fl_prev[k] = on
        if f["parts"]:
            m.parts_seen = True
            mode = f["part_mode"] or 0
            m.part_mode = mode
            br = f["broken"] or 0
            entries = []
            if mode in (8, 9):
                entries = [(i, p) for i, p in enumerate(f["parts"]) if p[0]]
            elif mode == 1:
                entries = [(-1, f["parts"][0])]
            for i, (_a, dur, cnt) in entries:
                pt = m.parts.get(i)
                isb = i >= 0 and bool(br >> i & 1)
                if pt is None:
                    pt = m.parts[i] = {
                        "dur": dur,
                        "max": dur,
                        "count": cnt,
                        "broken": isb,
                        "t": None,
                        "start_done": isb or cnt > 0,
                    }
                else:
                    pt["max"] = max(pt["max"], dur)
                    if not pt["start_done"] and (cnt > pt["count"] or (isb and not pt["broken"])):
                        pt["t"], pt["start_done"] = rel, True
                    if isb and not pt["broken"]:
                        m.breaks.append((rel, i))
                    pt.update(dur=dur, count=cnt, broken=isb)
            m.broken_last = br
        if f["cap"] is not None:
            m.cap = f["cap"]
        if f["limp_r"] is not None:
            m.limp_r = f["limp_r"]
        if f["target"] is not None:
            m.target_seen = True
            m.target = f["target"] if f["target"] <= 3 else None

    def _derived(self, q: _Q, f: Frame, t: float) -> None:
        large = [m for m in q.mons if m.large]
        if large and all(m.dead for m in large):
            if q.all_dead_t is None:
                q.all_dead_t = t
            q.closing = True
        else:
            q.all_dead_t = None
        if f["reward"] is not None and q.penalty > 0 and f["reward"] > 0 and not q.closing and not q.qs0_cleared:
            rf = round((3 * q.penalty - f["reward"]) / q.penalty)
            q.rf = (rf, q.seed + sum(1 for x in q.faints if x["vtable"] == HUNTER_VT))

    def _finish(self) -> None:
        if self._q is not None:
            self._done.append(self._truth(self._q, True))
            self._q = None

    def close(self) -> None:
        self._finish()

    def quests(self) -> list[Truth]:
        out = list(self._done)
        if self._q is not None:
            out.append(self._truth(self._q, False))
        return out

    def _truth(self, q: _Q, ended: bool) -> Truth:
        large = [m for m in q.mons if m.large]
        player_faints = [x for x in q.faints if x["vtable"] == HUNTER_VT]
        carts = q.seed + len(player_faints)
        if carts >= 3 or q.timer_zero:
            outcome = "fail"
        elif q.qs6 == 7:
            outcome = "abandoned"
        elif q.qs0_cleared or (large and all(m.dead for m in large)):
            outcome = "clear"
        else:
            outcome = "ended"
        captured = bool(
            outcome == "clear"
            and large
            and any(not m.dead for m in large)
            and all(m.dead or m.procs.get("s1", 0) > 0 for m in large)
        )
        end = q.all_dead_t if q.all_dead_t is not None else q.t_last
        combat = max(0.0, end - q.combat_start) if q.combat_start is not None else 0.0
        elapsed = max(0, (q.timer_start or 0) - (q.timer_last or 0)) / FPS
        hun = {}
        for i, st in q.hunters.items():
            hun[i] = {
                "index": i,
                "weapon": st["weapon"],
                "name": st["name"],
                "local": i == q.local,
                "player": st["vtable"] == HUNTER_VT,
                "felyne": st["vtable"] != HUNTER_VT,
                "taken": st["taken"],
                "taken_hits": st["taken_hits"],
                "healed": st["healed"],
                "max_taken": st["max_hit"],
                "ammo_log": list(st["ammo_log"]),
            }
        mons = []
        for m in q.mons:
            if not m.large:
                continue
            lp, cp, cb = capture_math(m.limp_r, m.cap, m.hp_final, m.max_hp, m.species)
            recent = sum(g for tt, _i, g in m.growth if tt >= q.t_last - RECENT_S)
            slack = [0.0] * 4
            if m.dead:
                td = (m.dead_t or 0.0) + q.t0
                for tt, i, g in m.growth:
                    if tt >= td - OVERKILL_WINDOW_S:
                        slack[i] += g
            gen = sum(1 for x in q.mons if x.ptr == m.ptr and x is not m and q.mons.index(x) < q.mons.index(m)) + 1
            mons.append(
                {
                    "key_prefix": f"{m.ptr:08x}",
                    "ptr": m.ptr,
                    "gen": gen,
                    "species": m.species,
                    "name": LARGE[m.species],
                    "max_hp": m.max_hp,
                    "hp_first": m.hp_first,
                    "hp_final": m.hp_final,
                    "hp_lost": m.hp_lost,
                    "lost_before": max(0, m.max_hp - m.hp_first),
                    "dead": m.dead,
                    "death_t": m.dead_t,
                    "first_t": m.first_t - q.t0,
                    "defmult": m.defmult,
                    "dm_first": m.dm_first,
                    "owned_all": m.owned_all,
                    "remote_frames": m.remote_frames,
                    "remote_drop": m.remote_drop,
                    "remote_drops": m.remote_drops,
                    "frames": m.frames,
                    "present": m.present,
                    "acc": [
                        {
                            "pre": m.acc_pre[i],
                            "alive": m.acc_alive[i],
                            "dead": m.acc_dead[i],
                            "hits": m.hit_frames[i],
                            "est": m.est[i],
                            "slack": slack[i],
                            "max_dmg": m.max_dmg[i],
                            "total": m.acc_pre[i] + m.acc_alive[i],
                        }
                        for i in range(4)
                    ],
                    "enraged": m.enraged,
                    "poisoned": bool(m.sflags & 0x04),
                    "sflags": m.sflags,
                    "section": m.section,
                    "hit_log": list(m.hit_log),
                    "last_dmg_t": m.last_dmg_t,
                    "first_dmg_t": m.first_dmg_t,
                    "recent_est": recent,
                    "rage": [list(r) for r in m.rage],
                    "rage_data": m.flags_seen,
                    "rage_left": m.rage_left,
                    "poison": {
                        "data": m.pend_seen,
                        "drop": dict(m.pdrop),
                        "drop_all": dict(m.pdrop_all),
                        "share": {k: dict(v) for k, v in m.pshare.items()},
                        "ambiguous": sorted(m.pamb),
                    },
                    "procs": dict(m.procs),
                    "events": list(m.events),
                    "status": dict(m.status_final),
                    "status_data": m.status_seen,
                    "parts": {i: dict(p) for i, p in m.parts.items()},
                    "part_mode": m.part_mode,
                    "part_breaks": list(m.breaks),
                    "parts_data": m.parts_seen,
                    "broken_mask": m.broken_last,
                    "limp_pct": lp,
                    "capture_pct": cp,
                    "capturable": cb,
                    "capture_data": m.limp_r is not None,
                    "target": None if m.dead or not m.present else m.target,
                    "target_data": m.target_seen,
                }
            )
        rf = q.rf
        w0 = q.combat_start - q.t0 if q.combat_start is not None else 0.0
        ev_t = [x[0] for x in q.taken_events] + [m["last_dmg_t"] for m in mons if m["last_dmg_t"] is not None]
        w1 = w0 + combat
        return {
            "win": (w0, max(w1, w0)),
            "last_event_t": max(ev_t or [0.0]),
            "ended": ended,
            "t0": q.t0,
            "t_end": q.t_last,
            "elapsed_s": elapsed,
            "timer_start": q.timer_start,
            "timer_last": q.timer_last,
            "timer_left_s": (q.timer_last or 0) / FPS,
            "timer_zero": q.timer_zero,
            "carts": carts,
            "carts_seed": q.seed,
            "faints": [dict(x) for x in player_faints],
            "comrade_faints": [dict(x) for x in q.faints if x["vtable"] != HUNTER_VT],
            "reward_faints": rf[0] if rf else None,
            "reward_faints_carts": rf[1] if rf else None,
            "penalty": q.penalty,
            "outcome": outcome,
            "captured": captured,
            "qs0_cleared": q.qs0_cleared,
            "qs6": q.qs6,
            "local": q.local,
            "hunters": hun,
            "taken_events": list(q.taken_events),
            "combat_s": combat,
            "monsters": mons,
            "players": sum(1 for h in hun.values() if h["player"]) or len(hun),
        }


@dataclass
class Mismatch:
    id: str
    expected: object
    actual: object
    detail: str = ""
    where: str = "record"

    def __str__(self) -> str:
        return f"{self.id}[{self.where}]: expected {self.expected!r}, got {self.actual!r} ({self.detail})"


@dataclass
class Result:
    mismatches: list[Mismatch] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    _n: dict[str, int] = field(default_factory=dict, repr=False)
    _bad: set[str] = field(default_factory=set, repr=False)

    def check(
        self, cid: str, ok: bool, expected: object, actual: object, detail: str = "", where: str = "record"
    ) -> bool:
        key = (where + ":" if where != "record" else "") + cid
        self._n[key] = self._n.get(key, 0) + 1
        if not ok:
            self._bad.add(key)
            self.mismatches.append(Mismatch(cid, expected, actual, detail, where))
        return ok

    def skip(self, cid: str, reason: str, where: str = "record") -> None:
        self.skipped.setdefault((where + ":" if where != "record" else "") + cid, reason)

    def finish(self) -> Result:
        self.passed = sorted(k for k in self._n if k not in self._bad)
        self.skipped = {k: v for k, v in self.skipped.items() if k not in self._n}
        return self

    @property
    def ok(self) -> bool:
        return not self.mismatches

    def report(self) -> str:
        return "\n".join(str(m) for m in self.mismatches)


def _near(a: float | None, b: float | None, tol: float) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol + 1e-9


def _norm(obj: dict[str, Any], snapshot: bool) -> dict[str, Any]:
    log = obj.get("log") or {}
    if snapshot:
        q = obj.get("quest") or {}
        return {
            "duration": q.get("elapsed_s"),
            "timer_left": q.get("timer_left_s"),
            "carts": q.get("carts"),
            "outcome": q.get("outcome"),
            "captured": q.get("captured"),
            "combat": (obj.get("totals") or {}).get("combat_s"),
            "sources": obj.get("sources") or [],
            "monsters": obj.get("monsters") or [],
            "log": log,
            "totals": obj.get("totals") or {},
        }
    srcs = obj.get("sources") or []
    return {
        "duration": obj.get("duration_s"),
        "timer_left": None,
        "carts": obj.get("carts"),
        "outcome": obj.get("outcome"),
        "captured": obj.get("captured"),
        "combat": obj.get("combat_s"),
        "sources": srcs,
        "monsters": obj.get("monsters") or [],
        "log": log,
        "totals": {"damage": obj.get("total_damage"), "combat_s": obj.get("combat_s")},
    }


def map_monsters(truth: Truth, log: dict[str, Any]) -> dict[str, str]:
    used, out = set(), {}
    keys = list((log.get("monsters") or {}).items())
    for tm in truth["monsters"]:
        for k, lm in keys:
            if k in used or not k.startswith(tm["key_prefix"]):
                continue
            if lm.get("species") == tm["species"] and lm.get("max_hp") == tm["max_hp"]:
                used.add(k)
                out[tm["key_prefix"] + f"#{tm['gen']}"] = k
                tm["_key"] = k
                break
        else:
            tm["_key"] = None
    return out


def compare(truth: Truth, record: dict[str, Any] | None = None, snapshot: dict[str, Any] | None = None) -> Result:
    r = Result()
    if record is not None:
        _compare_one(r, truth, _norm(record, False), "record")
    if snapshot is not None:
        _compare_one(r, truth, _norm(snapshot, True), "snapshot")
    return r.finish()


def _compare_one(r: Result, truth: Truth, v: dict[str, Any], where: str) -> None:
    log = v["log"]

    def ck(cid: str, ok: bool, e: object, a: object, d: str = "") -> None:
        r.check(cid, ok, e, a, d, where)

    def sk(cid: str, why: str) -> None:
        r.skip(cid, why, where)

    hits = list(log.get("hits", []))
    map_monsters(truth, log)

    ck(
        "time.elapsed",
        _near(v["duration"], truth["elapsed_s"], 0.1),
        truth["elapsed_s"],
        v["duration"],
        "timer {} -> {} frames".format(truth["timer_start"], truth["timer_last"]),
    )
    if v["timer_left"] is not None:
        ck(
            "time.timer_left",
            _near(v["timer_left"], truth["timer_left_s"], 0.1),
            truth["timer_left_s"],
            v["timer_left"],
        )
    else:
        sk("time.timer_left", "records do not store the timer")
    ck(
        "time.combat",
        _near(v["combat"], truth["combat_s"], 0.15),
        truth["combat_s"],
        v["combat"],
        "first damaging frame .. all large dead / quest end",
    )
    ck(
        "carts.count",
        v["carts"] == truth["carts"],
        truth["carts"],
        v["carts"],
        f"seed {truth['carts_seed']} + {len(truth['faints'])} faint edges",
    )
    lf = [(f["index"], f["t"]) for f in log.get("faints", [])]
    tf = [(f["index"], f["t"]) for f in truth["faints"]]
    ck(
        "carts.faints",
        len(lf) == len(tf) and all(a[0] == b[0] and _near(a[1], b[1], 0.011) for a, b in zip(lf, tf)),
        tf,
        lf,
        "hunter index + time of each faint edge (hp > 0 -> <= 0 or state -> 3)",
    )
    if truth["comrade_faints"]:
        ck(
            "carts.comrade",
            len(lf) == len(tf),
            len(tf),
            len(lf),
            "faints of non-player hunters (vtable != 0x089BB3CC): {}".format(truth["comrade_faints"]),
        )
    if truth["reward_faints"] is not None:
        ck(
            "carts.reward",
            truth["reward_faints"] == truth["reward_faints_carts"],
            truth["reward_faints_carts"],
            truth["reward_faints"],
            "(3*penalty - reward)/penalty before clear vs faint edges + seed",
        )
    else:
        sk("carts.reward", "penalty/reward unknown")
    if truth["ended"]:
        ck(
            "outcome",
            v["outcome"] == truth["outcome"],
            truth["outcome"],
            v["outcome"],
            "carts={} timer_zero={} qs0_cleared={} all large dead={}".format(
                truth["carts"], truth["timer_zero"], truth["qs0_cleared"], [m["dead"] for m in truth["monsters"]]
            ),
        )
        ck(
            "outcome.captured",
            bool(v.get("captured")) == truth["captured"],
            truth["captured"],
            v.get("captured"),
            "cleared with a large monster alive and its tranquilizer flag 0x01 set (+0x522)",
        )
        if truth["qs6"] is not None:
            want = {4: "clear", 5: "fail", 7: "fail" if truth["outcome"] == "fail" else "abandoned"}.get(truth["qs6"])
            if want:
                ck("outcome.qs6", v["outcome"] == want, want, v["outcome"], "u8 0x09A05F06 = {}".format(truth["qs6"]))
        else:
            sk("outcome.qs6", "0x09A05F06 not available")
    else:
        ck("outcome", v["outcome"] is None, None, v["outcome"], "quest still running: no outcome yet")
        sk("outcome.qs6", "quest still running")

    lmons = log.get("monsters") or {}
    tkeys = {m["_key"] for m in truth["monsters"] if m.get("_key")}
    ck(
        "mon.match",
        all(m.get("_key") for m in truth["monsters"]) and {k for k, m in lmons.items() if m.get("large")} == tkeys,
        [(m["key_prefix"], m["species"], m["max_hp"]) for m in truth["monsters"]],
        [(k, m.get("species"), m.get("max_hp")) for k, m in lmons.items() if m.get("large")],
        "large monster instances (pointer, species, max HP)",
    )
    mlist = {m["key"]: m for m in v["monsters"]}
    for tm in truth["monsters"]:
        k = tm.get("_key")
        if not k:
            continue
        lm = lmons[k]
        tag = "{}({})".format(tm["name"], k)
        sm = mlist.get(k) or {}
        pct = round(100.0 * tm["hp_final"] / tm["max_hp"], 1)
        ck(
            "mon.final",
            sm.get("hp") == tm["hp_final"]
            and sm.get("max_hp") == tm["max_hp"]
            and sm.get("dead") == tm["dead"]
            and _near(sm.get("pct"), pct, 0.001)
            and sm.get("name") == tm["name"],
            (tm["hp_final"], tm["max_hp"], pct, tm["dead"], tm["name"]),
            (sm.get("hp"), sm.get("max_hp"), sm.get("pct"), sm.get("dead"), sm.get("name")),
            tag,
        )
        mh = [h for h in hits if h["m"] == k]
        live = [h for h in mh if not h.get("pre")]
        pre = [h for h in mh if h.get("pre")]
        dsum = sum(h["dmg"] for h in live)
        pend = 0 if truth["ended"] else int(tm["recent_est"]) + 2
        ck(
            "dmg.total",
            tm["hp_lost"] <= dsum <= tm["hp_lost"] + pend,
            tm["hp_lost"],
            dsum,
            f"{tag}: sum of non-pre hit dmg vs sum of HP drops between frames while alive",
        )
        psum = sum(h["dmg"] for h in pre)
        want_pre = sum(max(1, int(a * tm["dm_first"])) for a in (x["pre"] for x in tm["acc"]) if a > 0)
        lost_b = tm["lost_before"]
        n_pre = sum(1 for x in tm["acc"] if x["pre"] > 0)
        okp = psum == want_pre if want_pre <= lost_b else lost_b - n_pre <= psum <= lost_b
        ck("dmg.pre", okp, f"{want_pre} (acc*defmult) capped at {lost_b}", psum, tag)
        for i in range(4):
            a = tm["acc"][i]
            hs = [h for h in mh if h["src"] == f"h{i}"]
            ns = [h for h in hs if not h.get("syn")]
            raw = sum(h["raw"] for h in ns)
            ck(
                "dmg.hunter_raw",
                raw == a["total"],
                a["total"],
                raw,
                f"{tag} h{i}: sum raw of non-synced hits incl. pre vs acc[{i}] growth (pre {a['pre']} + {a['alive']})",
            )
            nlive = [h for h in ns if not h.get("pre")]
            ck(
                "dmg.hits",
                len(nlive) == a["hits"],
                a["hits"],
                len(nlive),
                f"{tag} h{i}: non-synced hits vs frames in which acc[{i}] grew",
            )
            dm = sum(h["dmg"] for h in ns)
            est = a["pre"] * tm["dm_first"] * min(1.0, lost_b / max(1e-9, want_pre)) + a["est"]
            tol = len(ns) + 2
            lo, hi = est - tol - a["slack"], est + tol
            ck(
                "dmg.hunter_est",
                lo <= dm <= hi,
                f"{est:.1f} +-{tol} (-{a['slack']:.1f} overkill)",
                dm,
                f"{tag} h{i}: damage vs sum(acc growth * defmult of that frame)",
            )
            if nlive and a["max_dmg"]:
                mx = max(h["dmg"] for h in nlive)
                top = a["max_dmg"]
                ck(
                    "dmg.max_hit",
                    mx <= top + 2 and (mx >= top - 2 or tm["dead"]),
                    top,
                    mx,
                    f"{tag} h{i}: biggest hit vs biggest single-frame acc growth * defmult",
                )
            if tm["remote_frames"] and tm["remote_drop"]:
                sy = [h for h in hs if h.get("syn")]
                ck("dmg.synced", all(h.get("syn") for h in sy), "synced", len(sy), tag)
        _poison_checks(ck, sk, tm, mh, tag)
        if tm["remote_drop"]:
            allsyn = [h for h in mh if h.get("syn") or h["src"] in ("remote", "other", "poison", "monster")]
            ck(
                "dmg.remote",
                sum(h["dmg"] for h in allsyn) >= 1,
                ">0 non-acc damage while remote-owned",
                sum(h["dmg"] for h in allsyn),
                f"{tag}: {tm['remote_drop']} HP dropped while +0x6DB == 0",
            )
        else:
            sk("dmg.remote", "monster simulated locally on every frame")
        if tm["rage_data"]:
            lr = [list(x) for x in lm.get("rage", [])]
            tr = tm["rage"]
            ok = len(lr) == len(tr)
            for a, b in zip(lr, tr):
                ok = (
                    ok
                    and _near(a[0], b[0], 0.2)
                    and ((a[1] is None) == (b[1] is None))
                    and (a[1] is None or _near(a[1], b[1], 0.2))
                )
            ck("rage.intervals", ok, tr, lr, f"{tag}: flags & 0x20 edges relative to quest start")
        else:
            sk("rage.intervals", "no +0x638 flags in this data")
        if tm["status_data"]:
            lst = lm.get("status") or {}
            for slot, (acc, thr) in tm["status"].items():
                e = lst.get(slot) or {}
                ck(
                    "status.values",
                    e.get("acc") == acc and e.get("thr") == thr,
                    (acc, thr),
                    (e.get("acc"), e.get("thr")),
                    f"{tag} {slot}: final buildup/threshold",
                )
                ck(
                    "status.procs",
                    e.get("count") == tm["procs"].get(slot, 0),
                    tm["procs"].get(slot, 0),
                    e.get("count"),
                    f"{tag} {slot}: rising edges of the +0x522 bit",
                )
            ev = [e for e in lm.get("events", []) if e[1] != "break"]
            tev = tm["events"]
            ck(
                "status.events",
                len(ev) == len(tev) and all(a[1] == b[1] and _near(a[0], b[0], 0.011) for a, b in zip(ev, tev)),
                tev,
                ev,
                tag,
            )
            stuns = [e for e in tev if e[1] == "stun"]
            ck(
                "status.stun",
                len([e for e in lm.get("events", []) if e[1] == "stun"]) == len(stuns),
                len(stuns),
                len([e for e in lm.get("events", []) if e[1] == "stun"]),
                tag,
            )
        else:
            sk("status.values", "no status accumulators in this data")
            sk("status.procs", "no status accumulators in this data")
            sk("status.events", "no status accumulators in this data")
            sk("status.stun", "no status accumulators in this data")
        if tm["parts_data"]:
            lp = {p["i"]: p for p in lm.get("parts", [])}
            ck("parts.set", set(lp) == set(tm["parts"]), sorted(tm["parts"]), sorted(lp), tag)
            for i, pt in tm["parts"].items():
                e = lp.get(i, {})
                ck(
                    "parts.state",
                    (e.get("dur"), e.get("count"), e.get("broken"), e.get("max"))
                    == (pt["dur"], pt["count"], pt["broken"], pt["max"]),
                    (pt["dur"], pt["count"], pt["broken"], pt["max"]),
                    (e.get("dur"), e.get("count"), e.get("broken"), e.get("max")),
                    f"{tag} part {i}",
                )
                if i >= 0:
                    ck(
                        "parts.time",
                        (e.get("t") is None) == (pt["t"] is None)
                        and (pt["t"] is None or _near(e.get("t"), pt["t"], 0.011)),
                        pt["t"],
                        e.get("t"),
                        f"{tag} part {i}: first depletion time",
                    )
            lb = [(e[2], e[0]) for e in lm.get("events", []) if e[1] == "break"]
            tb = [(i, t) for t, i in tm["part_breaks"]]
            ck(
                "parts.break",
                len(lb) == len(tb) and all(a[0] == b[0] and _near(a[1], b[1], 0.011) for a, b in zip(lb, tb)),
                tb,
                lb,
                f"{tag}: rising bits of +0x577",
            )
        else:
            sk("parts.set", "no part blocks in this data")
            sk("parts.state", "no part blocks in this data")
            sk("parts.time", "no part blocks in this data")
            sk("parts.break", "no part blocks in this data")
        if tm["capture_data"]:
            ck(
                "capture",
                (sm.get("limp_pct"), sm.get("capture_pct"), sm.get("capturable"))
                == (tm["limp_pct"], tm["capture_pct"], tm["capturable"]),
                (tm["limp_pct"], tm["capture_pct"], tm["capturable"]),
                (sm.get("limp_pct"), sm.get("capture_pct"), sm.get("capturable")),
                tag,
            )
            ck(
                "capture.log",
                (lm.get("limp_pct"), lm.get("capture_pct"), lm.get("capturable"))
                == (tm["limp_pct"], tm["capture_pct"], tm["capturable"]),
                (tm["limp_pct"], tm["capture_pct"], tm["capturable"]),
                (lm.get("limp_pct"), lm.get("capture_pct"), lm.get("capturable")),
                tag,
            )
        else:
            sk("capture", "no species limp ratio in this data")
            sk("capture.log", "no species limp ratio in this data")
        if tm["target_data"]:
            ck("target", sm.get("target") == tm["target"], tm["target"], sm.get("target"), tag)
        else:
            sk("target", "no +0x511 target byte in this data")

    lh = log.get("hunters") or {}
    names_any = any(h["name"] for h in truth["hunters"].values())
    for i, h in truth["hunters"].items():
        e = lh.get(str(i))
        if e is None:
            ck("hunter.meta", False, f"hunter {i} present", None, "log.hunters")
            continue
        ck("hunter.local", bool(e.get("local")) == h["local"], h["local"], e.get("local"), f"hunter {i}")
        if h["weapon"] is not None or e.get("weapon"):
            ck("hunter.weapon", e.get("weapon") == h["weapon"], h["weapon"], e.get("weapon"), f"hunter {i} (+0x1E8)")
        if names_any:
            ck("hunter.name", e.get("name") == h["name"], h["name"], e.get("name"), f"hunter {i} (party table)")
    if not any(h["weapon"] for h in truth["hunters"].values()):
        sk("hunter.weapon", "no weapon class in this data")
    if not names_any:
        sk("hunter.name", "no hunter names in this data")
    any_ammo = False
    for i, h in truth["hunters"].items():
        alog = h["ammo_log"]
        if not alog:
            continue
        any_ammo = True
        mine = [x for x in hits if x["src"] == f"h{i}" and not x.get("pre") and not x.get("syn")]
        bad = [
            (x["t"], x.get("ammo"), [a for _t, a in alog if _t <= x["t"] + 0.1][-1:] or None)
            for x in mine
            if x.get("ammo") not in ammo_window(alog, x["t"])
        ]
        ck(
            "ammo.hits",
            not bad,
            "every hit tagged with the ammo loaded around it (u8 +0x689)",
            f"{len(bad)} of {len(mine)} hits differ: {bad[:5]}",
            f"hunter {i}",
        )
    if not any_ammo:
        sk("ammo.hits", "no gunner ammo byte in this data")
    tk = list(log.get("taken", []))
    for i, h in truth["hunters"].items():
        mine = [e for e in tk if e.get("h") == i]
        hit = [-e["d"] for e in mine if e.get("kind") == "hit"]
        heal = sum(e["d"] for e in mine if e.get("kind") == "heal")
        ck(
            "taken.total",
            sum(hit) == h["taken"],
            h["taken"],
            sum(hit),
            f"hunter {i}: HP lost while up (+0x2E4 drops)",
        )
        ck("taken.hits", len(hit) == h["taken_hits"], h["taken_hits"], len(hit), f"hunter {i}: HP drop events")
        ck("taken.max", max(hit or [0]) == h["max_taken"], h["max_taken"], max(hit or [0]), f"hunter {i}")
        ck("taken.heal", heal == h["healed"], h["healed"], heal, f"hunter {i}: HP gained while up (merged heals)")
    total = sum(s["damage"] for s in v["sources"])
    comb = v["combat"] or 0.0
    for s in v["sources"]:
        sh = [h for h in hits if h["src"] == s["id"]]
        ck("src.sum", s["damage"] == sum(h["dmg"] for h in sh), sum(h["dmg"] for h in sh), s["damage"], s["id"])
        nl = [h for h in sh if not h.get("pre")]
        ck(
            "src.hits",
            s["hits"] == len([h for h in nl if not h.get("dot")]),
            len([h for h in nl if not h.get("dot")]),
            s["hits"],
            s["id"] + " (poison ticks are damage over time, not hits)",
        )
        ns = [h for h in nl if not h.get("syn")]
        ck(
            "src.max",
            s["max_hit"] == max([h["dmg"] for h in ns] or [0]),
            max([h["dmg"] for h in ns] or [0]),
            s["max_hit"],
            s["id"],
        )
        ck(
            "src.pct",
            total > 0 and _near(s["pct"], 100.0 * s["damage"] / total, 0.051),
            round(100.0 * s["damage"] / total, 1) if total else 0,
            s["pct"],
            s["id"],
        )
        liv = sum(h["dmg"] for h in nl)
        lo, hi = liv / max(comb + 0.05, 1.0), liv / max(comb - 0.05, 1.0)
        ck(
            "src.dps",
            (lo - 0.011 <= s["dps"] <= hi + 0.011) if comb > 0 else s["dps"] == 0,
            f"{lo:.2f}..{hi:.2f}",
            s["dps"],
            s["id"],
        )
        if s["id"].startswith("h") and s["id"][1:].isdigit():
            i = int(s["id"][1:])
            h = truth["hunters"].get(i)
            if h:
                ck("src.local", bool(s["local"]) == h["local"], h["local"], s["local"], s["id"])
                if h["name"] and not h["player"]:
                    ck(
                        "src.label",
                        s["label"] == h["name"],
                        h["name"],
                        s["label"],
                        s["id"] + " (Felyne record 0x09A03FB0)",
                    )
                elif h["name"]:
                    ck(
                        "src.label",
                        s["label"] == h["name"] and s["name"] == h["name"],
                        h["name"],
                        (s["label"], s["name"]),
                        s["id"],
                    )
                else:
                    sk("src.label", "hunter names unknown")
                if h["weapon"]:
                    ck("src.weapon", s["weapon"] == h["weapon"], h["weapon"], s["weapon"], s["id"])
    if v["totals"].get("damage") is not None:
        ck("src.total", v["totals"]["damage"] == total, total, v["totals"]["damage"], "totals.damage vs sources")
    lost = sum(m["hp_lost"] + m["lost_before"] for m in truth["monsters"])
    n_pre = sum(sum(1 for a in m["acc"] if a["pre"] > 0) for m in truth["monsters"] if m["lost_before"])
    pend = 0 if truth["ended"] else sum(int(m["recent_est"]) + 2 for m in truth["monsters"])
    lost_before = sum(m["lost_before"] for m in truth["monsters"])
    ck(
        "dmg.all",
        lost - n_pre <= total <= lost + pend,
        lost,
        total,
        f"all sources vs HP actually lost on large monsters (incl. {lost_before} lost before the first frame; the "
        "pre-start seeding rounds down by <= 1 per hunter)",
    )


def _poison_checks(ck: Check, sk: Check, tm: dict[str, Any], mh: list[dict[str, Any]], tag: str) -> None:
    pz = tm.get("poison") or {}
    if not pz.get("data") or not tm.get("status_data"):
        sk("poison.credit", "no pending poison buildup / status flags in this data")
        sk("poison.share", "no pending poison buildup / status flags in this data")
        return
    ev = sorted(t for t, kind in tm["events"] if kind == "poison")
    dots = [h for h in mh if h.get("dot") and not h.get("pre")]
    other = sum(h["dmg"] for h in mh if h["src"] in ("poison", "monster", "other", "remote") and not h.get("pre"))
    credited: dict[int, dict[str, float]] = {}
    for h in dots:
        k = sum(1 for t in ev if t <= h["t"] + 0.011)
        row = credited.setdefault(k, {})
        row[h["src"]] = row.get(h["src"], 0) + h["dmg"]
    for k in sorted(set(pz["drop_all"]) | set(credited)):
        drop, got = pz["drop"].get(k, 0), credited.get(k, {})
        loose = pz["drop_all"].get(k, 0)
        tot = sum(got.values())
        share = {i: v for i, v in (pz["share"].get(k) or {}).items() if v > 0}
        ck(
            "poison.credit",
            tot <= loose and drop - tot <= other + 2,
            f"{int(drop - other - 2)}..{int(loose)} HP of poison ticks (<= {int(other)} of it not a hunter's)",
            tot,
            f"{tag} poisoning {k}: dot damage vs HP lost in frames with the poison flag and no hunter hit",
        )
        if k in pz["ambiguous"]:
            sk("poison.share", f"{tag} poisoning {k}: buildup of simultaneous hits")
            continue
        if not share:
            ck("poison.share", tot == 0, "no buildup seen: nothing credited", got, f"{tag} poisoning {k}")
            continue
        s_tot = float(sum(share.values()))
        ok = set(got) <= {f"h{i}" for i in share} and all(
            abs(got.get(f"h{i}", 0) - tot * v / s_tot) <= 1.0001 for i, v in share.items()
        )
        ck(
            "poison.share",
            ok,
            {f"h{i}": round(tot * v / s_tot, 1) for i, v in share.items()},
            got,
            f"{tag} poisoning {k}: share of the buildup {share}",
        )


def ammo_window(alog: list[tuple[float, int]], t: float, flight: float = 0.6, slack: float = 0.1) -> set[int]:
    out = set()
    cur = None
    for tt, a in alog:
        if tt <= t - flight:
            cur = a
        elif tt <= t + slack:
            if cur is not None:
                out.add(cur)
            cur = a
        else:
            break
    if cur is not None:
        out.add(cur)
    return out


def hunter_bounds(tm: dict[str, Any], i: int, synced: bool = False, pre: bool = True) -> tuple[float, float]:
    a = tm["acc"][i]
    want = sum(max(1, int(x["pre"] * tm["dm_first"])) for x in tm["acc"] if x["pre"] > 0)
    scale = min(1.0, tm["lost_before"] / max(1e-9, want))
    est = (a["pre"] * tm["dm_first"] * scale if pre else 0.0) + a["est"]
    tol = a["hits"] + 2
    poison = sum((tm.get("poison") or {}).get("drop_all", {}).values())
    return est - tol - a["slack"], est + tol + ((tm["remote_drop"] + poison) if synced else 0)
