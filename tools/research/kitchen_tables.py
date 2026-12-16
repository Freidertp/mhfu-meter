import struct
import sys
from pathlib import Path

B = 0x08000000
d = Path(sys.argv[1] if len(sys.argv) > 1 else "captures/kitchen/k1.bin").read_bytes()
CAT = ["Meat", "Veg", "Fish", "Bran", "Fruit", "Milk", "Drink"]
T = {1: "Atk", 2: "Def", 3: "HP", 4: "Sta", 5: "Fire", 6: "Water", 7: "Thdr", 8: "Drg", 9: "Ice"}
CATS = 0x09CCFAD0
COUNTS = 0x09CCFB20
EFF = 0x09CCFB30
MSG = 0x0966A698


def msg(i):
    o = MSG + struct.unpack_from("<I", d, MSG - B + 4 * i)[0] - B
    return d[o : d.index(b"\0", o)].decode("latin1")


def eff(tier, k):
    t1, v1, t2, v2, f = struct.unpack_from("<BbBbH", d, EFF - B + 6 * (tier * 28 + k))
    s = [f"{T.get(t, t)}{v:+d}" for t, v in ((t1, v1), (t2, v2)) if t]
    return (" ".join(s) or "none"), msg(252 + f)


def pair_index(a, b):
    a, b = min(a, b), max(a, b)
    return sum(7 - i for i in range(a)) + (b - a)


if __name__ == "__main__":
    print("counts", list(d[COUNTS - B : COUNTS - B + 9]))
    for tier in range(5):
        cats = d[CATS - B + 16 * tier : CATS - B + 16 * tier + 16]
        print(f"\n== tier {tier} (chefs={tier + 1}?)")
        print("  ", ", ".join(f"{msg(172 + 16 * tier + i)}={CAT[c]}" for i, c in enumerate(cats)))
        for a in range(7):
            for b in range(a, 7):
                e, f = eff(tier, pair_index(a, b))
                print(f'   {CAT[a]}+{CAT[b]}: {e}   "{f}"')
