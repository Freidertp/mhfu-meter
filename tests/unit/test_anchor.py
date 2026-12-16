import unittest

from mhfu_meter.ui import anchor as A
from mhfu_meter.ui import hypr as H

MON0 = {
    "id": 0,
    "name": "HDMI-A-1",
    "x": 1080,
    "y": 420,
    "width": 1920,
    "height": 1080,
    "scale": 1,
    "transform": 0,
    "activeWorkspace": {"id": 1, "name": "1"},
    "specialWorkspace": {"id": 0, "name": ""},
}
MON1 = {
    "id": 1,
    "name": "DP-1",
    "x": 0,
    "y": 0,
    "width": 1920,
    "height": 1080,
    "scale": 1,
    "transform": 3,
    "activeWorkspace": {"id": 11, "name": "11"},
    "specialWorkspace": {"id": 0, "name": ""},
}


def client(ws_id=1, ws_name=None, mon=0, **kw):
    c = {
        "class": "PPSSPPSDL",
        "mapped": True,
        "hidden": False,
        "at": [1097, 458],
        "size": [1886, 1030],
        "workspace": {"id": ws_id, "name": ws_name or str(ws_id)},
        "monitor": mon,
        "fullscreen": 0,
    }
    c.update(kw)
    return c


class GeometryTests(unittest.TestCase):
    def test_rel_roundtrip(self):
        for rel in (("top-right", 12, 12), ("bottom-left", 5, 40), ("top-left", 0, 0), ("bottom-right", 7, 9)):
            xy = A.rel_to_xy(rel, 800, 600, 300, 100)
            self.assertEqual(A.xy_to_rel(*xy, 800, 600, 300, 100), rel)

    def test_default_top_right(self):
        self.assertEqual(A.rel_to_xy(A.DEFAULT_REL, 800, 600, 300, 100), (488, 12))

    def test_follows_resize(self):
        self.assertEqual(A.rel_to_xy(("bottom-right", 10, 10), 1000, 700, 300, 100), (690, 590))

    def test_margins_offset_and_monitor_clamp(self):
        (x, y), m = A.place(None, (17, 38, 1886, 1030), 1920, 1080, 320, 100)
        self.assertEqual((x, y), (1554, 12))
        self.assertEqual(m, (17 + 1554, 38 + 12))
        _, m = A.place(None, (1500, 0, 800, 600), 1920, 1080, 320, 100)
        self.assertEqual(m[0], 1600)

    def test_clamp_to_window(self):
        (x, y), _ = A.place(None, (0, 0, 400, 300), 1920, 1080, 320, 100, pos=(900, -5))
        self.assertEqual((x, y), (80, 0))
        (x, y), _ = A.place(None, (0, 0, 200, 50), 1920, 1080, 320, 100)
        self.assertEqual((x, y), (0, 0))

    def test_window_shrinks_reclamps(self):
        rel = ("bottom-right", 10, 10)
        (x, y), _ = A.place(rel, (0, 0, 300, 120), 1920, 1080, 320, 100)
        self.assertEqual((x, y), (0, 10))

    def test_should_show(self):
        w = A.WindowState(True, 0, 0, 10, 10)
        self.assertTrue(A.should_show(True, w))
        self.assertFalse(A.should_show(False, w))
        self.assertFalse(A.should_show(True, None))
        self.assertFalse(A.should_show(True, A.WindowState(False, 0, 0, 10, 10)))
        self.assertTrue(A.should_show(True, None, backend_ok=False))


class HyprParseTests(unittest.TestCase):
    def state(self, clients, mons=(MON0, MON1)):
        return H.game_state(list(clients), list(mons))

    def test_visible_on_active_workspace(self):
        g = self.state([client(1)])
        self.assertTrue(g.visible)
        self.assertEqual((g.monitor, g.local_rect()), ("HDMI-A-1", (17, 38, 1886, 1030)))

    def test_other_workspace_hidden(self):
        self.assertFalse(self.state([client(4)]).visible)

    def test_special_workspace(self):
        c = client(-98, "special:magic")
        self.assertFalse(self.state([c]).visible)
        mon = dict(MON0, specialWorkspace={"id": -98, "name": "special:magic"})
        self.assertTrue(self.state([c], [mon, MON1]).visible)

    def test_hidden_unmapped_and_missing(self):
        self.assertFalse(self.state([client(1, hidden=True)]).visible)
        self.assertIsNone(self.state([client(1, mapped=False)]))
        self.assertIsNone(self.state([dict(client(1), **{"class": "other"})]))
        self.assertIsNone(self.state([]))
        self.assertIsNone(H.game_state("junk", None))

    def test_fullscreen_geometry(self):
        g = self.state([client(1, at=[1080, 420], size=[1920, 1080], fullscreen=2)])
        self.assertEqual(g.local_rect(), (0, 0, 1920, 1080))

    def test_rotated_scaled_monitor(self):
        self.assertEqual(H.monitor_logical_rect(MON1), (0, 0, 1080, 1920))
        m = dict(MON0, scale=1.5)
        self.assertEqual(H.monitor_logical_rect(m), (1080, 420, 1280, 720))
        self.assertIsNone(H.monitor_logical_rect({"width": 0, "height": 5}))

    def test_largest_window_wins(self):
        small = client(1, size=[100, 100])
        self.assertEqual(H.find_game_client([small, client(1)])["size"], [1886, 1030])

    def test_events(self):
        self.assertEqual(H.parse_event(b"workspacev2>>4,4\n"), ("workspacev2", "4,4"))
        self.assertTrue(H.is_relevant("closewindow>>0x1"))
        self.assertFalse(H.is_relevant("submap>>x"))

    def test_predicates(self):
        g = self.state([client(4)])
        self.assertFalse(H.overlay_visible(True, g))
        self.assertFalse(H.overlay_visible(True, None))
        self.assertTrue(H.overlay_visible(True, None, hypr_ok=False))
        self.assertTrue(H.demo_visible(None))
        self.assertFalse(H.demo_visible(g))
        self.assertIsNotNone(H.to_window_state(g))


if __name__ == "__main__":
    unittest.main()
