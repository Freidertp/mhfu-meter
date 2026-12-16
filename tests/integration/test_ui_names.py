import unittest

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as A


def render(state):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 400, 600)
    cr = cairo.Context(surf)
    h = A.render(cr, state, 320, 0.8, draw=False)
    A.render(cr, state, 320, 0.8, draw=True)
    return h


class UiNames(unittest.TestCase):
    def state(self, status, view, compact=False, long=False, old=False):
        e = DemoEngine(skip=90)
        e.force_status(status)
        e.start()
        snap = A.sanitize(e.snapshot())
        hist = e.history(8)
        e.stop()
        if long:
            for x in snap["sources"] + snap["hits"]:
                x["label"] = "WWWWWWWW"
            for h in hist:
                for p in h["players"]:
                    p["label"] = "WWWWWWWW"
        if old:
            for h in hist:
                for p in h["players"]:
                    p.pop("name", None), p.pop("local", None)
        return {
            "snap": snap,
            "view": view,
            "compact": compact,
            "history": hist,
            "local_label": next((s["label"] for s in snap["sources"] if s.get("local")), None),
            "hdr_bottom": 28,
        }

    def test_long_names_all_views(self):
        for status, view, compact in [
            ("quest", "damage", False),
            ("quest", "hits", False),
            ("ended", "damage", False),
            ("village", "history", False),
            ("village", "damage", False),
            ("quest", "damage", True),
        ]:
            with self.subTest(view=view, status=status, compact=compact):
                self.assertGreater(render(self.state(status, view, compact, long=True)), 20)

    def test_my_player_flag_and_fallback(self):
        pl = [{"label": "Bob", "local": False}, {"label": "Hunter", "local": True}]
        self.assertIs(A._my_player(pl, {"local_label": "x"}), pl[1])
        old = [{"label": "P2"}, {"label": "You"}]
        self.assertIs(A._my_player(old, {"local_label": None}), old[1])
        old = [{"label": "P2"}, {"label": "Hunter"}]
        self.assertIs(A._my_player(old, {"local_label": "Hunter"}), old[1])

    def test_old_history_without_fields(self):
        st = self.state("village", "history", old=True)
        self.assertGreater(render(st), 20)
        self.assertGreater(render(self.state("village", "damage", old=True)), 20)


if __name__ == "__main__":
    unittest.main()
