import struct
import unittest

from mhfu_meter import kitchen as k

TABLE = 0x09000000


def reader(blob, base=TABLE):
    def rd(addr, n):
        off = addr - base
        if off < 0 or off + n > len(blob):
            return None
        return bytes(blob[off : off + n])

    return rd


def message_table(raw):
    return struct.pack("<II", 8, 8) + raw + b"\0"


def read_msg(raw):
    mem = k.Mem(reader(message_table(raw)))
    return k.Decoder()._msg(mem, TABLE, 0, {})


class TranslatedNames(unittest.TestCase):
    NAMES = (
        "Salmón serpiente",
        "Menú del día",
        "Pâté de poisson à la crème",
        "Süße Äpfel und Brötchen",
        "Pão de queijo e açúcar",
        "Piña colada, señor",
        "Straße naïve",
        "Frozen Apples",
    )

    def test_utf8_names_decode_through_message_path(self):
        for name in self.NAMES:
            self.assertEqual(read_msg(name.encode("utf-8")), name)

    def test_latin1_names_decode(self):
        self.assertEqual(read_msg("Salmón".encode("latin1")), "Salmón")

    def test_cstr_stops_at_terminator(self):
        mem = k.Mem(reader(b"Menu\0junk\0"))
        self.assertEqual(mem.cstr(TABLE), "Menu")

    def test_cstr_unterminated_fails(self):
        mem = k.Mem(reader(b"A" * 200))
        with self.assertRaises(k.KitchenError):
            mem.cstr(TABLE)


class GarbageRejected(unittest.TestCase):
    BAD = (
        b"\xe3\x81",
        b"\x89\x9a\xa7",
        b"ab\x01c",
        b"\x1b[0m",
        b"\xc2\x85text",
        "ẞàá…".encode(),
        b"",
    )

    def test_bad_bytes_raise_not_garbage(self):
        for raw in self.BAD:
            with self.assertRaises(k.KitchenError, msg=repr(raw)):
                read_msg(raw)

    def test_clean_text_rejects_controls_and_symbols(self):
        for t in ("a\tb", "x\x7fy", "£$€¤", "a|b§"):
            self.assertFalse(k._clean_text(t), repr(t))


def felyne_memory(name_bytes):
    p = 0x09999000
    base = p
    blob = bytearray(0x80000)
    chef = p + k.CHEF_BASE - base
    blob[chef] = 3
    blob[chef + 1] = 0
    blob[chef + 3] = 1
    str_addr = base + 0x7F000
    blob[str_addr - base : str_addr - base + len(name_bytes) + 1] = name_bytes + b"\0"
    ptr = struct.pack("<I", str_addr)

    def rd(addr, n):
        if addr == k.FELYNE_NAMES and n == 4:
            return ptr
        off = addr - base
        if off >= 0 and off + n <= len(blob):
            return bytes(blob[off : off + n])
        if k.WHIM_PROB <= addr < k.WHIM_PROB + 64:
            return bytes(n)
        return None

    return p, rd


class ChefNames(unittest.TestCase):
    def name_for(self, raw):
        p, rd = felyne_memory(raw)
        return k.Decoder().chefs(k.Mem(rd), p)[0]["name"]

    def test_translated_name_kept(self):
        self.assertEqual(self.name_for("Müñeca".encode()), "Müñeca")

    def test_garbage_name_falls_back(self):
        for raw in (b"\x89\x9a\xa7", b"ab\x01c", b"\xe3\x81"):
            self.assertEqual(self.name_for(raw), "Chef 1", repr(raw))

    def test_unreadable_name_falls_back(self):
        p, rd = felyne_memory(b"x")

        def broken(addr, n):
            return None if addr == k.FELYNE_NAMES else rd(addr, n)

        self.assertEqual(k.Decoder().chefs(k.Mem(broken), p)[0]["name"], "Chef 1")


class ReadFailsClosed(unittest.TestCase):
    def test_unknown_overlay_returns_none(self):
        self.assertIsNone(k.Decoder().read(lambda a, n: None, overlay="other.ovl"))
        self.assertIsNone(k.Decoder().read(lambda a, n: None, overlay=k.LOBBY_OVERLAY))

    def test_unreadable_memory_returns_none(self):
        self.assertIsNone(k.Decoder().read(lambda a, n: b"", overlay=k.LOBBY_OVERLAY))


if __name__ == "__main__":
    unittest.main()
