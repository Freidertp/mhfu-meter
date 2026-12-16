from mhfu_meter import addrs
from mhfu_meter.model import HunterS, MonsterS, NodeS, Sample

VT = addrs.HUNTER_VTABLE
PTR = 0x090C7AE0
NODE = 0x090E0000


def hunters(n=2, hp=100, state=0, sections=None):
    sections = sections or [0] * n
    return [
        HunterS(index=i, ptr=0x090B3580 + i * 0x6000, vtable=VT, hp=hp, state=state, section=sections[i])
        for i in range(n)
    ]


def mon(
    owned=1,
    section=0,
    hp=1000,
    acc=(0, 0, 0, 0),
    pend=None,
    species=8,
    max_hp=1000,
    ptr=PTR,
    flag=None,
    node=None,
    status=0,
):
    pend = pend or [0] * 8
    return MonsterS(
        ptr=ptr,
        species=species,
        hp=hp,
        max_hp=max_hp,
        defmult=0.95,
        pending=pend,
        hit_flag=(2 if any(pend) else 0) if flag is None else flag,
        acc=list(acc),
        node=node,
        status_flags=status,
        section=section,
        owned=owned,
    )


def smp(t, mons, timer=90000, hs=None, overlay="game_task.ovl", **kw):
    return Sample(
        t=t,
        overlay=overlay,
        timer=timer,
        reward=2700,
        hunters=hunters() if hs is None else hs,
        monsters=mons,
        wall=1_800_000_000 + t,
        **kw,
    )


def src(snap, sid):
    return next((s for s in snap["sources"] if s["id"] == sid), None)


def pm(
    hp=1000,
    owned=1,
    pend=None,
    st_pend=None,
    acc=(0, 0, 0, 0),
    status=None,
    flags=0,
    mode=0,
    parts=None,
    broken=0,
    node=None,
    **kw,
):
    return MonsterS(
        ptr=PTR,
        species=8,
        hp=hp,
        max_hp=1000,
        defmult=0.95,
        pending=pend or [0] * 8,
        hit_flag=2 if pend and any(pend) else 0,
        acc=list(acc),
        node=node,
        status_flags=flags,
        owned=owned,
        st_pend=st_pend or [0] * 5,
        status=status or {},
        part_mode=mode,
        parts=parts or [],
        broken=broken,
        **kw,
    )


def nd(hunter, ko=0, mot=10):
    return NodeS(
        owner_ptr=1, owner_class=0, owner_hunter_index=hunter, motion=mot, dtype=1, crit_bits=0, ko=ko, ptr=NODE
    )


PEND = [100, 0, 0, 0, 0, 0, 0, 0]

ST = {"s1": [0, 100], "s2": [0, 100], "poison": [0, 100], "s4": [0, 100], "ko": [0, 100]}


class Cfg:
    numbers = "full"
    rank_numbers = False
    theme = "glassmin_a"

    def __init__(self, **kw):
        self.__dict__.update(kw)
