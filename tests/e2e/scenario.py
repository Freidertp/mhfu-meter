import struct

from mhfu_meter import oracle as O
from mhfu_meter.model import HunterS, MonsterS, NodeS, Sample

HUNTER_PTRS = (0x090B3580, 0x090BD4F0)
MON_PTR = 0x090C7AE0
MGR_PTR = 0x09A60000
NODE_PTR = 0x09A70000
NAMES = ("Hunter", "Partner")
EQUIP = (bytes([1, 6, 5, 0] + [0] * 8) + bytes(range(1, 61)), bytes([1, 5, 9, 0] + [0] * 8) + bytes(range(2, 62)))
SPECIES = 11
LIMP = 0.3


def build(seed_hp=3600):
    out = []
    t0 = 1000.0
    timer0 = 90000
    hp = seed_hp
    acc = [0, 0, 0, 0]
    ko = [0, 80]
    poison = [0, 100]
    s1 = [0, 60]
    s2 = [0, 60]
    s4 = [0, 0]
    parts = [[1, 300, 0], [1, 200, 0], [1, 400, 0], [0, 0, 0], [1, 150, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]]
    broken = 0
    flags_base = 0x8002
    status_flags = 0
    hunter_hp = [100, 100]
    state = [0, 0]
    dm = 0.95
    reward, pen = 4800, 1600
    pending = [0] * 8
    pend_ko = 0
    stun_until = poison_until = -1
    n = 1500
    for k in range(n):
        t = t0 + k * 0.1
        raw_hits = []
        if k % 12 == 5:
            raw_hits.append((0, 40 + (k % 5) * 4, 3, 30 + k % 4, 1))
        if k % 19 == 7:
            raw_hits.append((1, 12 + (k % 3) * 3, 1, 0, 0))
        if any(pending) and k % 2 == 0:
            for j in range(8):
                if pending[j]:
                    hp -= max(1, int(pending[j] * dm))
                    if j < 8 and parts[j][0]:
                        parts[j][1] -= max(1, int(pending[j] * dm))
                        if parts[j][1] <= 0:
                            parts[j][2] += 1
                            parts[j][1] = [300, 200, 400, 0, 150][j] if j < 5 else 0
                            if parts[j][2] == 1 and j in (0, 2):
                                broken |= 1 << j
            if pend_ko:
                ko[0] += pend_ko
                pend_ko = 0
            pending = [0] * 8
        node = None
        if raw_hits and not any(pending):
            for hi, d, mot, kov, crit in raw_hits:
                acc[hi] += d
                part = (k // 12) % 5 if hi == 0 else (k // 19) % 3
                pending[part] += d
                pend_ko += kov
                node = NodeS(
                    owner_ptr=HUNTER_PTRS[hi],
                    owner_class=0,
                    owner_hunter_index=hi,
                    motion=mot * 20,
                    dtype=1,
                    crit_bits=0x80 if crit else 0,
                    ko=kov,
                    ptr=NODE_PTR,
                )
                poison[0] += 3 if hi == 1 else 0
                s1[0] += 2
                s2[0] += 1
        if ko[0] >= ko[1] and not (status_flags & 0x10):
            status_flags |= 0x10
            stun_until = k + 20
        if status_flags & 0x10 and k >= stun_until:
            status_flags &= ~0x10
            ko[0] = 0
            ko[1] += 20
        if poison[0] >= poison[1] and not (status_flags & 0x04):
            status_flags |= 0x04
            poison_until = k + 60
        if status_flags & 0x04:
            if k % 10 == 0:
                hp -= 4
            if k >= poison_until:
                status_flags &= ~0x04
                poison[0] = 0
        if s1[0] >= s1[1] and not (status_flags & 0x01):
            status_flags |= 0x01
        if status_flags & 0x01 and k % 50 == 49:
            status_flags &= ~0x01
            s1[0] = 0
        if k == 700:
            dm = 0.85
        enraged = 200 <= k < 600 or k >= 1000
        if k == 400:
            hunter_hp[1], state[1] = 0, 3
        if k == 600:
            hunter_hp[1], state[1] = 100, 0
        if k in (100, 300):
            hunter_hp[0] -= 20
        if k == 350:
            hunter_hp[0] += 15
        timer = timer0 - 3 * k
        if k == 400:
            reward -= pen
        target = 1 if k < 500 else 0
        hp_now = max(hp, 0)
        hs = [
            HunterS(
                index=i,
                ptr=HUNTER_PTRS[i],
                vtable=O.HUNTER_VT,
                hp=hunter_hp[i],
                state=state[i],
                section=103,
                weapon=("gs", "lbg")[i],
                name=NAMES[i],
                drawn=1,
                max_hp=100,
                ammo=(None, 6 if k < 300 else (22 if k < 700 else 9))[i],
            )
            for i in range(2)
        ]
        ms = [
            MonsterS(
                ptr=MON_PTR,
                species=SPECIES,
                hp=hp_now,
                max_hp=seed_hp,
                defmult=dm,
                pending=list(pending),
                hit_flag=2 if any(pending) else 0,
                acc=list(acc),
                node=node,
                status_flags=status_flags,
                rage=300 if enraged else 0,
                flags=flags_base | (0x20 if enraged else 0),
                section=96,
                owned=1,
                st_pend=[0, 0, 0, 0, pend_ko],
                status={"s1": list(s1), "s2": list(s2), "poison": list(poison), "s4": list(s4), "ko": list(ko)},
                part_mode=8,
                parts=[list(p) for p in parts],
                broken=broken,
                limp_r=LIMP,
                cap_byte=10,
                target=target,
            )
        ]
        out.append(
            Sample(
                t=t,
                overlay="game_task.ovl",
                timer=timer,
                reward=reward,
                quest_state=0,
                penalty=pen,
                local=0,
                hunters=hs,
                monsters=ms,
                wall=1_900_000_000 + k * 0.1,
            )
        )
        if hp_now <= 0:
            break
    return out


class Ram:
    def __init__(self):
        self.b = bytearray(0x2000000)

    def read(self, addr, n):
        o = (addr & 0x3FFFFFFF) - 0x08000000
        return bytes(self.b[o : o + n]) if o >= 0 and o + n <= len(self.b) else None

    def w(self, addr, fmt, *v):
        o = (addr & 0x3FFFFFFF) - 0x08000000
        struct.pack_into(fmt, self.b, o, *v)

    def wb(self, addr, data):
        o = (addr & 0x3FFFFFFF) - 0x08000000
        self.b[o : o + len(data)] = data


def to_ram(ram, s):
    ram.wb(O.OVL_ADDR, b"MWo3" + bytes(28) + s.overlay.encode() + b"\0")
    if s.overlay != O.OVL_QUEST:
        return
    ram.w(O.QUEST_TIMER, "<I", s.timer)
    ram.w(O.QUEST_REWARD, "<I", s.reward)
    ram.w(O.QUEST_PENALTY, "<I", s.penalty)
    ram.w(O.QUEST_STATE0, "<B", s.quest_state)
    ram.w(O.LOCAL_PTR, "<I", MGR_PTR + 0x800)
    ram.w(MGR_PTR + 0x800 + O.LOCAL_IDX_OFF, "<B", s.local)
    ram.w(O.HUNTER_MGR, "<I", MGR_PTR)
    ram.wb(MGR_PTR + O.HUNTER_LIST_OFF, struct.pack("<6I", *([h.ptr for h in s.hunters] + [0] * 6)[:6]))
    for h in s.hunters:
        p = h.ptr
        ram.w(p, "<I", h.vtable)
        ram.w(p + O.E_HIDX, "<H", h.index)
        wc = {v: k for k, v in O.WEAPONS.items()}.get(h.weapon, 0)
        ram.w(p + O.E_SPECIES, "<BB", wc, 0)
        ram.w(p + O.E_STATE, "<B", h.state)
        ram.w(p + O.E_HP, "<h", h.hp)
        if h.ammo is not None:
            ram.w(p + O.E_AMMO, "<B", h.ammo)
        ram.wb(p + O.E_EQUIP, EQUIP[h.index])
        slot = O.PARTY_BASE + h.index * O.PARTY_STRIDE
        ram.wb(slot + O.PARTY_EQUIP, EQUIP[h.index])
        ram.wb(slot + O.PARTY_NAME, (h.name or "").encode("utf-16le").ljust(0x10, b"\0"))
    tab = [0] * O.MON_TABLE_N
    for i, m in enumerate(s.monsters):
        tab[i] = m.ptr
    ram.wb(O.MON_TABLE, struct.pack("<20I", *tab))
    for m in s.monsters:
        p = m.ptr
        ram.w(p, "<I", O.HUNTER_VT - 0x1000)
        ram.w(p + O.E_SPECIES, "<BB", m.species, 1)
        ram.w(p + O.E_HP, "<h", m.hp)
        ram.w(p + O.E_MAXHP, "<h", m.max_hp)
        ram.w(p + O.E_DEFMULT, "<f", m.defmult)
        ram.w(p + O.E_ACC, "<4H", *m.acc)
        ram.w(p + O.E_OWNED, "<B", m.owned)
        ram.w(p + O.E_SECTION, "<H", m.section)
        ram.w(p + O.E_STATUS, "<B", m.status_flags)
        ram.w(p + O.E_RAGE, "<h", m.rage)
        ram.w(p + O.E_FLAGS, "<I", m.flags)
        ram.w(p + O.E_BROKEN, "<B", m.broken)
        ram.w(p + O.E_PART_MODE, "<B", m.part_mode)
        ram.w(p + O.E_CAP, "<b", m.cap_byte)
        ram.w(p + O.E_TARGET, "<B", 255 if m.target is None else m.target)
        for k, (ao, to, _b) in O.STATUS.items():
            a, th = m.status[k]
            ram.w(p + ao, "<h", a)
            ram.w(p + to, "<h", th)
        for i, (a, d, c) in enumerate(m.parts):
            o = p + O.E_PART_BASE + 8 * i
            ram.w(o, "<B", a)
            ram.w(o + 4, "<h", d)
            ram.w(o + 6, "<B", c)
        ram.w(p + 0x3B8, "<8h", *m.pending)
        ram.w(p + 0x38C, "<5h", *m.st_pend)
        ram.w(p + 0x285, "<B", m.hit_flag)
        ram.w(p + 0x2F0, "<I", m.node.ptr if m.node else 0)
        if m.node:
            n = m.node
            ram.w(n.ptr + 0x10, "<I", n.owner_ptr)
            ram.w(n.ptr + 0x1E, "<BB", n.motion & 0xFF, n.dtype)
            ram.w(n.ptr + 0x2B, "<B", n.crit_bits)
            ram.w(n.ptr + 0x30, "<B", n.ko)
        if m.limp_r is not None:
            ram.w(O.SPECIES_TABLE + m.species * O.SPECIES_STRIDE + O.SPECIES_LIMP, "<f", m.limp_r)
