import unittest

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as UA
from mhfu_meter.ui import tooltip
from mhfu_meter.ui import uistate as U
from tests.e2e import ui_probe as P
from tests.support.builders import Cfg

ON = {
    "configured": True,
    "state": "on",
    "peer": "Partner",
    "merged": True,
    "label": "Link: Partner",
    "error": None,
    "rtt_ms": 40,
}
OFF = dict(ON, state="off", peer=None, merged=False, label="Link: off")


def render(link):
    e = DemoEngine(skip=160)
    e.force_status("quest")
    e.start()
    snap = UA.sanitize(e.snapshot())
    snap.pop("link", None)
    if link is not None:
        snap["link"] = link
    st = U.new_state(snap, Cfg(), {})
    st["view"] = "damage"
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    UA.render(cr, st, 380, 0.85, draw=False)
    with P.capturing() as cap:
        cap.on = True
        UA.render(cr, st, 380, 0.85, draw=True)
        cap.on = False
    return st, [i.text for i in cap.items if i.kind == "text"]


def link_row(st):
    return dict(st["tip_rows"].get(("mode_menu",)) or []).get("Link")


def link_region(st):
    return [r for r in st["regions"] if r[4] == ("link",)]


class LinkUi(unittest.TestCase):
    def test_connected(self):
        st, txt = render(ON)
        self.assertFalse([t for t in txt if t.startswith("Link")])
        self.assertEqual(len(link_region(st)), 1)
        self.assertEqual(tooltip.content(st, ("link",))[0], "Link: Partner")
        self.assertEqual(link_row(st), "Partner")
        self.assertIn(("Link", "Partner"), tooltip.content(st, ("mode_menu",))[1])

    def test_square_sits_left_of_gear(self):
        st, _ = render(ON)
        x0, _y0, x1, _y1, _a = link_region(st)[0]
        main = next(r for r in st["regions"] if r[4] == ("main_menu",))
        self.assertLessEqual(x1, main[0])
        self.assertGreater(x0, 0)

    def test_down(self):
        st, txt = render(OFF)
        self.assertIn("Link lost", txt)
        self.assertEqual(len(link_region(st)), 1)
        self.assertEqual(tooltip.content(st, ("link",))[0], "Link: off")
        self.assertEqual(link_row(st), "off")

    def test_partner_outdated(self):
        msg = "partner runs an old version (link protocol 2): update it, or set allow_legacy = true"
        st, txt = render(dict(OFF, label="Link: partner outdated", legacy_refused=True, error=msg))
        self.assertIn("Link lost", txt)
        self.assertEqual(tooltip.content(st, ("link",))[0], "Link: partner outdated")
        self.assertEqual(tooltip.content(st, ("link",))[2], msg)
        self.assertEqual(link_row(st), "partner outdated")

    def test_down_has_no_note(self):
        st, _ = render(OFF)
        self.assertEqual(tooltip.content(st, ("link",))[2], "")

    def test_unconfigured_nothing_but_row(self):
        st, txt = render(dict(OFF, configured=False))
        self.assertFalse([t for t in txt if t.startswith("Link")])
        self.assertFalse(link_region(st))
        self.assertEqual(link_row(st), "off")

    def test_no_link_key(self):
        st, txt = render(None)
        self.assertFalse([t for t in txt if t.startswith("Link")])
        self.assertFalse(link_region(st))
        self.assertIsNone(link_row(st))


if __name__ == "__main__":
    unittest.main()
