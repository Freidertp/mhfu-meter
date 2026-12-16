import struct
import unittest

from mhfu_meter import addrs
from mhfu_meter.engine import Poller, decode_name
from tests.support.fakes import H0, H1, build, equip


class PollerIds(unittest.TestCase):
    def test_weapon_and_name(self):
        hs = Poller(mem=build())._read_hunters()
        self.assertEqual([(h.index, h.weapon, h.name) for h in hs], [(0, "hbg", "Hunter"), (1, "hammer", "Partner")])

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
