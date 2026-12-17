import struct
import unittest

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import kitchen as k

POOL = bytes([0, 0, 0, 1, 1, 2, 3, 3, 4, 5, 6, 7, 9, 12, 15, 16, 20, 0x41, 0x61, 0x20, 0xC3, 0xA9, 0xFF, 0x80])
SAVE = 0x08A00000
KITCHEN = 0x09D00000


class FakeRam:
    def __init__(self, seed, patches):
        self.seed = seed
        self.patches = patches

    def byte(self, addr):
        got = self.patches.get(addr)
        if got is not None:
            return got
        h = (addr * 2654435761 + self.seed * 40503 + (addr >> 7) * 97) & 0xFFFFFFFF
        return POOL[(h >> 11) % len(POOL)]

    def __call__(self, addr, n):
        if n <= 0 or addr < 0 or addr + n > 0x0C000000:
            return None
        return bytes(self.byte(addr + i) for i in range(n))


def put(patches, addr, data):
    for i, b in enumerate(data):
        patches[addr + i] = b


@st.composite
def kitchens(draw):
    patches = {}
    lobby = draw(st.integers(0, 9)) != 0
    if lobby:
        put(patches, k.OVERLAY_ADDR, b"MWo3")
        put(patches, k.OVERLAY_ADDR + k.OVERLAY_NAME_OFF, k.LOBBY_OVERLAY.encode() + b"\0")
    p = SAVE if draw(st.integers(0, 9)) else draw(st.sampled_from([SAVE + 4, SAVE + 2, 0x08700000, 0x0A000000]))
    kp = KITCHEN if draw(st.integers(0, 9)) else draw(st.sampled_from([KITCHEN + 8, KITCHEN + 1, 0]))
    put(patches, k.SAVE_PTR, struct.pack("<I", p))
    put(patches, k.KITCHEN_PTR, struct.pack("<I", kp))
    put(patches, k.UI_ID_ADDR, struct.pack("<I", draw(st.sampled_from([k.UI_ID_KITCHEN, 0, 5]))))
    put(patches, kp + 0x6C, struct.pack("<i", draw(st.integers(-1, 3))))
    for i in range(k.CHEF_SLOTS):
        base = p + k.CHEF_BASE + k.CHEF_STRIDE * i
        put(patches, base, bytes([draw(st.sampled_from([0, 1, 3, 3, 3, 3, 255]))]))
        put(patches, base + 3, bytes([draw(st.integers(0, 9))]))
        put(patches, base + 7, bytes(draw(st.lists(st.integers(0, 40), min_size=3, max_size=3))))
        put(patches, base + 0x0A, bytes(draw(st.lists(st.integers(0, 16), min_size=3, max_size=3))))
    put(patches, p + k.FIRST_CHEF_LEVEL, bytes([draw(st.integers(1, 9))]))
    put(patches, k.COUNTS, bytes(draw(st.lists(st.integers(0, 20), min_size=10, max_size=10))))
    put(patches, kp + 0x8C, struct.pack("<16I", *draw(st.lists(st.integers(0, 17), min_size=16, max_size=16))))
    put(patches, p + k.ATE_FLAG, bytes([draw(st.sampled_from([0, 1, 1, 2]))]))
    put(patches, kp + 0x74, struct.pack("<i", draw(st.integers(-1, 16))))
    put(patches, kp + 0x78, struct.pack("<i", draw(st.integers(-1, 16))))
    put(patches, kp + 0x80, struct.pack("<i", draw(st.integers(-1, 5))))
    for table in (k.LOBBY_MSG, k.EBOOT_MSG):
        text = draw(st.sampled_from([b"Felyne Meal\0", b"Fish\0", b"\xc3\xa9t\xc3\xa9\0", b"\0", b"a\x01b\0"]))
        put(patches, table + 0x400, text)
        if draw(st.integers(0, 4)):
            for i in [*range(172, 261), *range(1124, 1171)]:
                put(patches, table + 4 * i, struct.pack("<I", 0x400))
        idx = st.one_of(st.integers(172, 260), st.integers(1124, 1170))
        offsets = st.sampled_from([0x400, 0x404, 0x10000, 0xFFFFFFFF])
        for i, off in draw(st.lists(st.tuples(idx, offsets), max_size=30)):
            put(patches, table + 4 * i, struct.pack("<I", off))
    return FakeRam(draw(st.integers(0, 1 << 20)), patches)


def format_everything(test, state):
    test.assertIsInstance(state["tier"], int)
    test.assertTrue(0 <= state["tier"] <= 4)
    test.assertIsInstance(state["open"], bool)
    k.chef_line(state["chefs"])
    for chef in state["chefs"]:
        test.assertIsInstance(k.whim_text(chef), str)
        test.assertIsInstance(k.whim_list(chef), str)
    for combo in state["combos"]:
        for limit in (None, 12, 40):
            test.assertIsInstance(k.combo_names(combo, limit), str)
        k.options_tip(combo)
        k.pick(combo)
        k.main_effect(combo)
        for e in k.ordered_effects(combo):
            k.one_effect(e)
        test.assertIsInstance(combo["negative"], bool)
    k.meal_line(state["meal"])
    if state["combos"]:
        test.assertIs(state["best"], state["combos"][0])
    else:
        test.assertNotIn("best", state)


class Decode(unittest.TestCase):
    @fuzz.budget(150)
    @given(kitchens())
    def test_structured_memory(self, rd):
        dec = k.Decoder()
        for _ in range(2):
            state = dec.read(rd)
            self.assertTrue(state is None or isinstance(state, dict))
            if state is not None:
                format_everything(self, state)
        k.menu_state(rd)

    @fuzz.budget(250)
    @given(st.integers(0, 1 << 20), st.booleans())
    def test_unstructured_memory(self, seed, lobby):
        rd = FakeRam(seed, {})
        k.Decoder().read(rd, k.LOBBY_OVERLAY if lobby else None)
        k.menu_state(rd, k.LOBBY_OVERLAY if lobby else None)
        k.overlay_name(rd)

    @fuzz.budget(300)
    @given(st.binary(max_size=300), st.integers(-100, 1 << 31), st.integers(-3, 400))
    def test_snapshot_reader(self, blob, addr, n):
        rd = k.SnapshotReader(blob)
        got = rd(addr, n)
        self.assertTrue(got is None or len(got) == n)
        k.Decoder().read(rd)
        k.menu_state(rd)

    @fuzz.budget(300)
    @given(st.binary(max_size=200), st.integers(1, 200))
    def test_cstr_is_bounded(self, blob, limit):
        mem = k.Mem(lambda a, n: blob[a:][:n] if a < len(blob) and n > 0 else None)
        try:
            text = mem.cstr(0, limit)
        except k.KitchenError:
            return
        self.assertIsInstance(text, str)
        self.assertLess(len(text), limit + 32)

    @fuzz.budget(400)
    @given(st.text(max_size=40))
    def test_clean_text_is_a_bool(self, text):
        self.assertIsInstance(k._clean_text(text), bool)


if __name__ == "__main__":
    unittest.main()
