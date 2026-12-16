import struct
import sys
from pathlib import Path

B = 0x08000000


def load(p):
    return Path(p).read_bytes()


class R:
    def __init__(s, d):
        s.d = d

    def u8(s, a):
        return s.d[a - B]

    def s8(s, a):
        return struct.unpack_from("<b", s.d, a - B)[0]

    def s16(s, a):
        return struct.unpack_from("<h", s.d, a - B)[0]

    def u32(s, a):
        return struct.unpack_from("<I", s.d, a - B)[0]

    def s32(s, a):
        return struct.unpack_from("<i", s.d, a - B)[0]

    def cstr(s, a):
        o = a - B
        return s.d[o : s.d.index(b"\0", o)].decode("latin1")


SAVE_PTR = 0x089CC558
KITCHEN_PTR = 0x09CFB998
FELYNE_NAMES = 0x089B3724
EBOOT_MSG = 0x089CC5C4
LOBBY_MSG = 0x0966A698
CATS, COUNTS, EFF, WHIM_PROB = 0x09CCFAD0, 0x09CCFB20, 0x09CCFB30, 0x09CCF628
CAT = ["Meat", "Veg", "Fish", "Bran", "Fruit", "Milk", "Drink"]
ETYPE = {
    1: "Attack",
    2: "Defense",
    3: "Health",
    4: "Stamina",
    5: "Fire res",
    6: "Water res",
    7: "Thunder res",
    8: "Dragon res",
    9: "Ice res",
}


def msg(r, table, i):
    return r.cstr(table + r.u32(table + 4 * i))


def pair_index(a, b):
    a, b = min(a, b), max(a, b)
    return sum(7 - i for i in range(a)) + (b - a)


def effect(r, tier, ca, cb):
    t1, v1, t2, v2, f = struct.unpack_from("<BbBbH", r.d, EFF - B + 6 * (tier * 28 + pair_index(ca, cb)))
    return [(ETYPE[t], v) for t, v in ((t1, v1), (t2, v2)) if t], f


def main(path):
    r = R(load(path))
    ovl = r.cstr(0x09A5F320)
    P = r.u32(SAVE_PTR)
    K = r.u32(KITCHEN_PTR)
    print(f"{path}\n overlay={ovl} P={P:#x} K={K:#x}")
    chefs = []
    for i in range(5):
        a = P + 0x696FC + 0x70 * i
        st = r.s8(a)
        if not st:
            continue
        lv = r.s8(a + 3)
        band = r.u8(a + 0xA + (0 if lv < 4 else 1 if lv < 7 else 2))
        skills = [r.u8(a + 7 + j) for j in range(3)]
        prob = list(r.d[WHIM_PROB - B + 3 * band : WHIM_PROB - B + 3 * band + 3]) if band < 15 else None
        name = r.cstr(r.u32(FELYNE_NAMES + 4 * r.u8(a + 1)))
        chefs.append((i, st, name, lv))
        print(
            f"  chef[{i}] status={st} name={name}({r.u8(a + 1)}) color={r.s8(a + 2)} lv={lv} exp?={r.s16(a + 4)} b6={r.s8(a + 6)} "
            f"whims={[msg(r, EBOOT_MSG, 1124 + k) for k in skills]} bands={list(r.d[a + 0xA - B : a + 0xD - B])} prob={prob}"
        )
    on_duty = sum(1 for c in chefs if c[1] == 3)
    tier = on_duty - 1
    lvl0 = r.s8(P + 0x696FF)
    n = r.u8(COUNTS - 1 + lvl0) if lvl0 > 0 else 0
    print(f"  on-duty chefs={on_duty} tier={tier} first-chef level={lvl0} -> offered={n}")
    order = [r.u32(K + 0x8C + 4 * j) for j in range(16)]
    if ovl == "lobby_task.ovl" and tier >= 0:
        for j, iid in enumerate(order[:n]):
            print(
                f"   {j}: id={iid:2d} {msg(r, LOBBY_MSG, 172 + 16 * tier + iid):16s} {CAT[r.u8(CATS + 16 * tier + iid)]}"
            )
    print(
        f"  K+6c={r.s32(K + 0x6C)} step={r.s32(K + 0x70)} selA={r.s32(K + 0x74)} selB={r.s32(K + 0x78)} page={r.s32(K + 0x7C)} "
        f"K+80={r.s32(K + 0x80)} row={r.s32(K + 0x84)} pair={r.s32(K + 0xD0)} K+d4={r.s32(K + 0xD4)}  ui@09B100C0={r.u32(0x09B100C0):#x}"
    )
    f = P + 0x69936
    print(
        f"  food: ate={r.u8(f)} sta={r.s16(P + 0x69938)} b={[r.s8(P + 0x6993A + j) for j in range(8)]} whim_fired={list(r.d[P + 0x69942 - B : P + 0x69947 - B])}"
    )
    if r.s32(K + 0x74) >= 0 and r.s32(K + 0x78) >= 0 and tier >= 0:
        ca, cb = (r.u8(CATS + 16 * tier + r.s32(K + x)) for x in (0x74, 0x78))
        e, fl = effect(r, tier, ca, cb)
        print(
            f'  predicted {CAT[ca]}+{CAT[cb]}: {e or "nothing"}  "{msg(r, LOBBY_MSG, 252 + fl) if ovl == "lobby_task.ovl" else fl}"'
        )


if __name__ == "__main__":
    for p in sys.argv[1:]:
        main(p)
