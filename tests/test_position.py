import json
import tempfile
import unittest
from pathlib import Path

from mhfu_meter.ui import position as P


class MathTests(unittest.TestCase):
    def test_anchor_conversion(self):
        a = (1920, 1080, 320, 200)
        self.assertEqual(P.anchor_to_topleft("top-left", 24, 64, *a), (24, 64))
        self.assertEqual(P.anchor_to_topleft("top-right", 24, 64, *a), (1576, 64))
        self.assertEqual(P.anchor_to_topleft("bottom-left", 24, 64, *a), (24, 816))
        self.assertEqual(P.anchor_to_topleft("bottom-right", 24, 64, *a), (1576, 816))

    def test_clamp(self):
        b = (1000, 500, 300, 100)
        self.assertEqual(P.clamp(10, 10, *b), (10, 10))
        self.assertEqual(P.clamp(-5, -9, *b), (0, 0))
        self.assertEqual(P.clamp(900, 450, *b), (700, 400))
        self.assertEqual(P.clamp(700, 400, *b), (700, 400))
        self.assertEqual(P.clamp(5, 5, 200, 50, 300, 100), (0, 0))

    def test_clamp_after_height_grows(self):
        self.assertEqual(P.clamp(10, 450, 1000, 500, 300, 100), (10, 400))

    def test_threshold(self):
        self.assertFalse(P.exceeds_threshold(0, 0))
        self.assertFalse(P.exceeds_threshold(3, 2))
        self.assertFalse(P.exceeds_threshold(4, 0))
        self.assertTrue(P.exceeds_threshold(4, 1))
        self.assertTrue(P.exceeds_threshold(-5, 0))


class DragTests(unittest.TestCase):
    B = (1000, 500, 300, 100)

    def test_click(self):
        d = P.DragSession()
        self.assertIsNone(d.update(1, 2, 50, 50, self.B))
        self.assertIsNone(d.update(-2, 1, 50, 50, self.B))
        self.assertEqual(d.end(), "click")

    def test_drag_then_return_is_still_drag(self):
        d = P.DragSession()
        self.assertEqual(d.update(10, 0, 50, 50, self.B), (60, 50))
        self.assertIsNotNone(d.update(0, 0, 60, 50, self.B))
        self.assertEqual(d.end(), "drag")

    def test_no_jitter_simulated_pointer(self):
        d = P.DragSession()
        origin = [100, 100]
        grab = (30, 12)
        for px, py in [(131, 112), (140, 120), (200, 160), (190, 150), (300, 300)]:
            off = (px - origin[0] - grab[0], py - origin[1] - grab[1])
            r = d.update(off[0], off[1], origin[0], origin[1], self.B)
            if r is None:
                continue
            origin[:] = r
            self.assertEqual((px - origin[0], py - origin[1]), grab)
        self.assertEqual(d.update(0, 0, origin[0], origin[1], self.B), tuple(origin))

    def test_clamped_at_edge_then_returns(self):
        d = P.DragSession()
        origin = [650, 400]
        grab = (10, 10)
        for px, py in [(700, 450), (900, 700), (760, 560), (500, 450)]:
            off = (px - origin[0] - grab[0], py - origin[1] - grab[1])
            origin[:] = d.update(off[0], off[1], origin[0], origin[1], self.B)
            self.assertTrue(0 <= origin[0] <= 700 and 0 <= origin[1] <= 400)
        self.assertEqual(origin, [490, 400])


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sub" / "position.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_and_multi_monitor(self):
        self.assertIsNone(P.load_position("DP-1", self.path))
        self.assertTrue(P.save_position("DP-1", 10.4, 20, self.path))
        self.assertTrue(P.save_position("HDMI-A-1", 5, 6, self.path))
        self.assertEqual(P.load_position("DP-1", self.path), (10, 20))
        self.assertEqual(P.load_position("HDMI-A-1", self.path), (5, 6))
        self.assertIsNone(P.load_position("eDP-1", self.path))
        self.assertEqual(json.loads(self.path.read_text())["version"], 1)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["position.json"])

    def test_clear(self):
        P.save_position("A", 1, 2, self.path)
        P.save_position("B", 3, 4, self.path)
        self.assertTrue(P.clear_position("A", self.path))
        self.assertIsNone(P.load_position("A", self.path))
        self.assertEqual(P.load_position("B", self.path), (3, 4))
        P.clear_position("B", self.path)
        self.assertFalse(self.path.exists())
        self.assertTrue(P.clear_position("B", self.path))

    def test_corrupt_files(self):
        self.path.parent.mkdir(parents=True)
        for text in (
            "",
            "{not json",
            "[]",
            '{"monitors": 3}',
            '{"monitors": {"A": {"x": "1", "y": 2}}}',
            '{"monitors": {"A": {"x": true, "y": 2}}}',
            '{"monitors": {"A": {"x": NaN, "y": 2}}}',
        ):
            self.path.write_text(text)
            self.assertIsNone(P.load_position("A", self.path), text)
        self.path.write_text("garbage")
        self.assertTrue(P.save_position("A", 1, 2, self.path))
        self.assertEqual(P.load_position("A", self.path), (1, 2))

    def test_save_unwritable(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x")
        self.assertFalse(P.save_position("A", 1, 2, blocker / "p.json"))

    def test_state_path_env(self):
        self.assertEqual(P.state_path({"XDG_STATE_HOME": "/x/y"}), Path("/x/y/mhfu-meter/position.json"))
        self.assertEqual(P.state_path({"XDG_STATE_HOME": "rel"}), Path.home() / ".local/state/mhfu-meter/position.json")
        self.assertEqual(P.state_path({}), Path.home() / ".local/state/mhfu-meter/position.json")


if __name__ == "__main__":
    unittest.main()
