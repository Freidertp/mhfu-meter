import json
import math
import os
import tempfile
import unittest

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import config
from mhfu_meter.ui import settings, themes

SPECIAL_FLOATS = ["nan", "inf", "-inf", "+nan", "+inf", "1e400", "-1e400", "1e-400", "0.0", "-0.0"]


def toml_text(s):
    return json.dumps(s, ensure_ascii=True)


toml_scalars = st.one_of(
    st.booleans().map(lambda b: "true" if b else "false"),
    st.integers(-(10**6), 10**6).map(str),
    st.integers().map(str),
    st.floats(allow_nan=False, allow_infinity=False).map(repr),
    st.sampled_from(SPECIAL_FLOATS),
    st.text(max_size=30).map(toml_text),
    st.sampled_from(["", "[]", "{}", "1979-05-27", "07:32:00", "1979-05-27T07:32:00Z", "0x10", "1_000", "'lit'"]),
)
toml_values = st.recursive(
    toml_scalars,
    lambda inner: st.one_of(
        st.lists(inner, max_size=3).map(lambda xs: "[" + ", ".join(xs) + "]"),
        st.dictionaries(st.text(alphabet="abcxyz", min_size=1, max_size=3), inner, max_size=3).map(
            lambda d: "{" + ", ".join(f"{k} = {v}" for k, v in d.items()) + "}"
        ),
    ),
    max_leaves=4,
)

METER_KEYS = ["poll_hz", "include_small", "max_hits", "linger_s", "max_quests", "auto_show", "idle_history", "data_dir"]
LINK_KEYS = ["enabled", "listen", "port", "bind", "peer", "key", "name", "merge", "max_peers", "allow_legacy"]
UI_KEYS = [
    "anchor",
    "margin_x",
    "margin_y",
    "width",
    "opacity",
    "scale",
    "monitor",
    "click_through",
    "numbers",
    "rank_numbers",
    "font",
    "drill_cols",
    "status_inline",
    "show_total",
    "food_style",
    "theme",
]
TABLES = {
    "meter": METER_KEYS,
    "names": ["you", "p2", "p3", "p4"],
    "link": LINK_KEYS,
    "update": ["enabled", "token"],
    "ui": UI_KEYS,
    "icons": ["style"],
}
known_strings = st.sampled_from(
    ["top-left", "bottom-right", "tint", "vector", "full", "short", "list", "a", "skada", "glass", "nope", ""]
).map(toml_text)


@st.composite
def toml_documents(draw):
    out = []
    for table, keys in TABLES.items():
        if draw(st.integers(0, 5)) == 0:
            continue
        out.append(f"[{table}]")
        out.extend(
            f"{key} = {draw(st.one_of(toml_values, known_strings, st.sampled_from(SPECIAL_FLOATS)))}"
            for key in keys
            if draw(st.booleans())
        )
    if draw(st.integers(0, 9)) == 0:
        out.append(draw(st.sampled_from(["[meter", "meter = 5", "[[ui]]", "ui = 1", "[ui]\nwidth = nan\nwidth = 3"])))
    return "\n".join(out).encode()


documents = st.one_of(toml_documents(), st.binary(max_size=200), st.text(max_size=200).map(str.encode))


def check_config(test, cfg):
    test.assertTrue(5 <= cfg.poll_hz <= 1000)
    test.assertTrue(1 <= cfg.max_hits <= 1000)
    test.assertTrue(0 <= cfg.linger_s <= 86400)
    test.assertTrue(0 <= cfg.max_quests <= 100000)
    for flag in (cfg.auto_show, cfg.idle_history, cfg.include_small):
        test.assertIsInstance(flag, bool)
    test.assertIsInstance(cfg.data_dir, str)
    test.assertTrue(cfg.data_dir)
    test.assertEqual(set(cfg.names), {"you", "p2", "p3", "p4"})
    for name in cfg.names.values():
        test.assertTrue(isinstance(name, str) and name == name.strip() and name)
    lc = cfg.link
    test.assertTrue(1 <= lc.port <= 65535)
    test.assertTrue(1 <= lc.max_peers <= 64)
    for text in (lc.bind, lc.peer, lc.key, lc.name):
        test.assertTrue(isinstance(text, str) and text == text.strip())
    if lc.enabled:
        test.assertTrue(lc.listen or lc.peer)
        test.assertEqual(lc.problem(), "")
    addr = lc.peer_addr()
    test.assertTrue(addr is None or (addr[0] and 0 < addr[1] < 65536))
    test.assertIsInstance(lc.problem(), str)
    test.assertIsInstance(cfg.update.enabled, bool)
    test.assertIsInstance(cfg.update.token, str)
    shown = "set" if cfg.update.token else "unset"
    test.assertEqual(repr(cfg.update), f"UpdateConfig(enabled={cfg.update.enabled!r}, token={shown})")


def check_settings(test, s):
    test.assertIn(s.anchor, settings.ANCHORS)
    test.assertTrue(0 <= s.margin_x <= 4000 and 0 <= s.margin_y <= 4000)
    test.assertIsInstance(s.margin_x, int)
    test.assertGreater(s.width, 0)
    test.assertTrue(math.isfinite(s.opacity) and 0.1 <= s.opacity <= 1.0)
    test.assertTrue(math.isfinite(s.scale) and s.scale > 0)
    test.assertIn(s.icon_style, settings.ICON_STYLES)
    test.assertIn(s.numbers, ("full", "short"))
    test.assertIn(s.drill_cols, ("full", "short"))
    test.assertIn(s.food_style, settings.FOOD_STYLES)
    test.assertIsInstance(s.theme, str)
    for flag in (s.click_through, s.rank_numbers, s.status_inline, s.show_total):
        test.assertIsInstance(flag, bool)


def need_themes(test):
    try:
        themes.get("skada")
    except KeyError:
        test.skipTest("the UI themes need cairo")


class Files(unittest.TestCase):
    def write(self, data):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "config.toml")
        with open(path, "wb") as f:
            f.write(data)
        return path

    @fuzz.budget(250)
    @given(documents)
    def test_load_config(self, data):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.toml")
            with open(path, "wb") as f:
                f.write(data)
            check_config(self, config.load_config(path))

    @fuzz.budget(250)
    @given(documents, st.one_of(st.none(), st.sampled_from(["skada", "glass", "nope", ""])))
    def test_ui_settings(self, data, theme):
        need_themes(self)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.toml")
            with open(path, "wb") as f:
                f.write(data)
            check_settings(self, settings.load(path, theme))

    @fuzz.budget(20)
    @given(st.just(0))
    def test_missing_file_gives_defaults(self, _):
        need_themes(self)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "none.toml")
            self.assertEqual(config.load_config(path), config.Config(data_dir=config.load_config(path).data_dir))
            check_settings(self, settings.load(path))


class PeerAddress(unittest.TestCase):
    @fuzz.budget(500)
    @given(
        st.one_of(
            st.text(max_size=40),
            st.builds(lambda h, p: f"{h}:{p}", st.text(alphabet="ab.-[]:0123456789", max_size=15), st.text(max_size=8)),
            st.builds(lambda h, p: f"[{h}]:{p}", st.text(alphabet="ab:0123456789.", max_size=12), st.text(max_size=8)),
            st.builds(lambda h, p: f"[{h}]{p}", st.text(max_size=6), st.text(max_size=6)),
        ),
        st.integers(-5, 70000),
        st.text(max_size=10),
    )
    def test_peer_addr_and_problem(self, peer, port, key):
        lc = config.LinkConfig(peer=peer, port=port, key=key, listen=False)
        addr = lc.peer_addr()
        self.assertTrue(addr is None or (isinstance(addr[0], str) and addr[0] and 0 < addr[1] < 65536))
        self.assertIsInstance(lc.problem(), str)
        if lc.problem() == "" and peer.strip():
            self.assertIsNotNone(addr)


if __name__ == "__main__":
    unittest.main()
