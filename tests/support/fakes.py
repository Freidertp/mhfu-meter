import struct

from mhfu_meter import addrs


class FakeMem:
    fd = 1

    def __init__(self):
        self.b = {}

    def put(self, addr, data):
        for i, c in enumerate(data):
            self.b[addr + i] = c

    def read(self, addr, n):
        return bytes(self.b.get(addr + i, 0) for i in range(n))

    def u32(self, addr):
        return struct.unpack("<I", self.read(addr, 4))[0]

    def u8(self, addr):
        return self.read(addr, 1)[0]


MGR = 0x09A4F1BC
H0, H1 = 0x090B3580, 0x090BD4F0


def equip(t, wid, seed):
    return bytes([1, t]) + struct.pack("<H", wid) + bytes([seed]) * 8 + bytes(range(seed, seed + 0x3C))


def build(slot_names=("Hunter", "Partner"), swap_slots=False):
    m = FakeMem()
    m.put(addrs.HUNTER_MGR_PTR, struct.pack("<I", MGR))
    m.put(MGR + addrs.HUNTER_LIST_OFF, struct.pack("<6I", H0, H1, 0, 0, 0, 0))
    eqs = [equip(6, 0x47, 3), equip(5, 0x3C, 9)]
    for i, (p, cls) in enumerate(((H0, 1), (H1, 2))):
        m.put(p, struct.pack("<I", addrs.HUNTER_VTABLE))
        m.put(p + addrs.O_HIDX, struct.pack("<HBB", i, cls, 0))
        m.put(p + addrs.O_HP, struct.pack("<h", 100))
        m.put(p + addrs.O_EQUIP, eqs[i])
    for i, name in enumerate(slot_names):
        j = 1 - i if swap_slots else i
        base = addrs.PARTY_BASE + j * addrs.PARTY_STRIDE
        m.put(base + addrs.PARTY_NAME_OFF, name.encode("utf-16le").ljust(addrs.PARTY_NAME_LEN, b"\0"))
        m.put(base + addrs.PARTY_EQUIP_OFF, eqs[i])
    return m
