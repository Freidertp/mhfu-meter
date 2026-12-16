import struct
import unittest

from mhfu_meter import addrs
from mhfu_meter.engine import Poller, decode_name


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


class PollerIds(unittest.TestCase):
    def test_weapon_and_name(self):
        hs = Poller(mem=build())._read_hunters()
        self.assertEqual([(h.index, h.weapon, h.name) for h in hs],
                         [(0, "hbg", "Hunter"), (1, "hammer", "Partner")])

    def test_name_found_by_equipment_when_slots_differ(self):
        hs = Poller(mem=build(swap_slots=True))._read_hunters()
        self.assertEqual([h.name for h in hs], ["Hunter", "Partner"])

    def test_no_match_no_name(self):
        m = build()
        m.put(addrs.PARTY_BASE + addrs.PARTY_EQUIP_OFF, b"\xee" * addrs.EQUIP_LEN)
        hs = Poller(mem=m)._read_hunters()
        self.assertEqual([h.name for h in hs], [None, "Partner"])

    def test_local_char_fallback(self):
        m = build()
        m.put(addrs.PARTY_BASE + addrs.PARTY_EQUIP_OFF, b"\xee" * addrs.EQUIP_LEN)
        m.put(addrs.LOCAL_CHAR, "Hunter".encode("utf-16le") + b"\0\0")
        m.put(addrs.LOCAL_CHAR + addrs.LOCAL_CHAR_EQUIP_OFF, equip(6, 0x47, 3))
        self.assertEqual(Poller(mem=m)._read_hunters()[0].name, "Hunter")

    def test_non_player_vtable_has_no_weapon(self):
        m = build()
        m.put(H1, struct.pack("<I", addrs.HUNTER_VTABLE + 0x10))
        hs = Poller(mem=m)._read_hunters()
        self.assertEqual((hs[1].weapon, hs[1].name), (None, None))

    def test_unknown_class(self):
        m = build()
        m.put(H0 + addrs.O_WEAPON, bytes([42]))
        self.assertIsNone(Poller(mem=m)._read_hunters()[0].weapon)

    def test_decode_name(self):
        self.assertEqual(decode_name("Partner".encode("utf-16le")), "Partner")
        self.assertEqual(decode_name("Ab".encode("utf-16le") + b"\0\0xx"), "Ab")
        self.assertIsNone(decode_name(b"\0" * 16))
        self.assertIsNone(decode_name(None))
        self.assertIsNone(decode_name(b"\x01\x00\x02\x00"))


if __name__ == "__main__":
    unittest.main()
