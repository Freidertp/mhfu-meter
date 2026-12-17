import os
import tempfile
import unittest
from unittest import mock

import cairo

from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import frame, paint, settings, uistate
from mhfu_meter.ui.core import MeterCore


class FakeVis:
    def __init__(self, want=True, mode="live"):
        self.want, self.mode, self.calls = want, mode, []

    def update(self, snap, now):
        self.calls.append((snap.get("status"), now))
        return self.want


class FlakyEngine(DemoEngine):
    def __init__(self):
        super().__init__(skip=100)
        self.force_status("quest")
        self.fail = False

    def snapshot(self):
        if self.fail:
            raise RuntimeError("boom")
        return super().snapshot()


class CoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self._tmp.name
        self._theme = paint.K._t
        self.cfg = settings.load(path="/nonexistent")

    def tearDown(self):
        object.__setattr__(paint.K, "_t", self._theme)
        if self._env is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self._env
        self._tmp.cleanup()

    def core(self, status="quest", vis=None, engine=None, **kw):
        eng = engine or DemoEngine(skip=100)
        eng.force_status(status)
        return MeterCore(eng, self.cfg, vis=vis, **kw)

    def paint(self, core):
        h = core.refresh()
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.cfg.width, int(h) + 2)
        core.paint(cairo.Context(surf))
        return h, surf

    def region(self, core, name, menu=False):
        regs = core.state["menu_regions" if menu else "regions"]
        for r in regs:
            if r[4][0] == name:
                return r
        self.fail(f"no region {name!r} in {[r[4] for r in regs]}")
        return None


class Refresh(CoreCase):
    def test_refresh_returns_height_and_sets_snap(self):
        c = self.core()
        self.assertEqual(c.state["snap"]["status"], "no_emulator")
        h = c.refresh()
        self.assertGreater(h, 0)
        self.assertEqual(c.state["snap"]["status"], "quest")
        self.assertEqual(c.hfloat, h)
        self.assertIsNotNone(c.last_good)
        self.assertIn("quest", c.state["snap"])

    def test_refresh_keeps_last_good_snapshot_on_error(self):
        eng = FlakyEngine()
        c = MeterCore(eng, self.cfg)
        h1 = c.refresh()
        good = c.state["snap"]
        eng.fail = True
        with mock.patch("sys.stderr"):
            h2 = c.refresh()
            h3 = c.refresh()
        self.assertIs(c.state["snap"], good)
        self.assertEqual(h2, h1)
        self.assertEqual(h3, h1)
        self.assertTrue(c.warned)

    def test_refresh_without_any_good_snapshot_does_not_raise(self):
        eng = FlakyEngine()
        eng.fail = True
        c = MeterCore(eng, self.cfg)
        with mock.patch("sys.stderr"):
            h = c.refresh()
        self.assertEqual(h, c.hfloat)
        self.assertEqual(c.state["snap"]["status"], "no_emulator")

    def test_refresh_rejects_unpaintable_snapshot(self):
        eng = FlakyEngine()
        c = MeterCore(eng, self.cfg)
        c.refresh()
        good = c.state["snap"]
        eng.snapshot = lambda: "not a dict"
        with mock.patch("sys.stderr"):
            c.refresh()
        self.assertIs(c.state["snap"], good)

    def test_history_loaded_in_village(self):
        c = self.core("village")
        c.refresh()
        self.assertTrue(c.state["history"])
        self.assertLessEqual(len(c.state["history"]), uistate.HISTORY_ROWS)

    def test_session_failure_tolerated(self):
        c = self.core()
        c.engine.session = mock.Mock(side_effect=RuntimeError("x"))
        c.refresh()
        self.assertEqual(c.state["session"], [])

    def test_view_argument_applied(self):
        c = self.core(view="parts")
        self.assertEqual(c.state["view"], "parts")
        c = self.core(view="bogus")
        self.assertEqual(c.state["view"], "damage")


class Measure(CoreCase):
    def test_measure_equals_render_draw_false(self):
        c = self.core()
        c.refresh()
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        expect = frame.render(
            cairo.Context(surf), dict(c.state, hint_h=None), self.cfg.width, self.cfg.opacity, draw=False
        )
        self.assertEqual(c.measure(), expect)

    def test_measure_state_override(self):
        c = self.core()
        c.refresh()
        compact = dict(c.state, compact=True)
        self.assertLess(c.measure(compact), c.measure())

    def test_relayout_updates_hfloat(self):
        c = self.core()
        c.refresh()
        c.state["compact"] = True
        self.assertEqual(c.relayout(), c.hfloat)
        self.assertLess(c.hfloat, 60)

    def test_relayout_keeps_old_height_on_failure(self):
        c = self.core()
        h = c.refresh()
        with mock.patch.object(c, "measure", side_effect=RuntimeError):
            self.assertEqual(c.relayout(), h)

    def test_paint_fills_regions_and_clears_hint(self):
        c = self.core()
        _h, surf = self.paint(c)
        self.assertTrue(c.state["regions"])
        self.assertNotIn("hint_h", c.state)
        self.assertGreater(len(bytes(surf.get_data()).strip(b"\0")), 0)

    def test_paint_survives_render_error(self):
        c = self.core()
        c.refresh()
        with mock.patch("mhfu_meter.ui.core.render", side_effect=RuntimeError("x")), mock.patch("sys.stderr"):
            c.paint(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10)))
        self.assertNotIn("hint_h", c.state)


class Input(CoreCase):
    def test_click_mode_label_opens_menu(self):
        c = self.core()
        self.paint(c)
        r = self.region(c, "mode_menu")
        self.assertEqual(c.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 1), [])
        self.assertEqual(c.state["menu"], "mode")
        self.paint(c)
        c.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 1)
        self.assertIsNone(c.state["menu"])

    def test_click_menu_item_changes_mode(self):
        c = self.core()
        self.paint(c)
        r = self.region(c, "mode_menu")
        c.click((r[0] + r[2]) / 2, 5, 1)
        self.paint(c)
        item = next(m for m in c.state["menu_regions"] if m[4] == ("set_mode", "parts"))
        c.click((item[0] + item[2]) / 2, (item[1] + item[3]) / 2, 1)
        self.assertEqual(c.state["view"], "parts")
        self.assertIsNone(c.state["menu"])
        self.assertEqual(uistate.load_prefs()["mode"], "parts")
        self.assertTrue(str(uistate.prefs_path()).startswith(self._tmp.name))

    def test_middle_click_returns_reset_pos_effect_once(self):
        c = self.core()
        self.paint(c)
        self.assertEqual(c.click(5, 5, 2), ["reset_pos"])
        self.assertEqual(c.click(5, 5, 2), ["reset_pos"])
        self.assertEqual(c.ctl.effects, [])

    def test_right_click_body_goes_back_from_drill(self):
        c = self.core()
        self.paint(c)
        r = self.region(c, "drill")
        c.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 1)
        self.assertIsNotNone(c.state["drill"])
        c.click(100, 100, 3)
        self.assertIsNone(c.state["drill"])

    def test_right_click_title_toggles_compact(self):
        c = self.core()
        self.paint(c)
        c.click(100, 3, 3)
        self.assertTrue(c.state["compact"])

    def test_hover_at_row_true_then_false(self):
        c = self.core()
        self.paint(c)
        r = self.region(c, "drill")
        x, y = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        self.assertTrue(c.hover_at(x, y))
        self.assertEqual(c.state["hover"][0], "drill")
        self.assertFalse(c.hover_at(x, y))
        self.assertTrue(c.hover_at(5000, 5000))
        self.assertIsNone(c.state["hover"])
        self.assertFalse(c.hover(None))

    def test_scroll_only_in_history(self):
        c = self.core("village")
        c.refresh()
        self.assertFalse(c.scroll(1))
        c.state["view"] = "history"
        self.assertFalse(c.scroll(0))
        c.state["history_all"] = [{"id": str(i)} for i in range(40)]
        self.assertTrue(c.scroll(1))
        self.assertTrue(c.scroll(-1))


class Visibility(CoreCase):
    def test_without_vis(self):
        c = self.core()
        self.assertEqual(c.tick_visibility(False), (True, False))
        self.assertEqual(c.tick_visibility(True), (True, False))

    def test_history_then_live_restores_view(self):
        vis = FakeVis(True, "history")
        c = self.core("village", vis=vis)
        c.state["view"] = "parts"
        self.assertEqual(c.tick_visibility(False), (True, True))
        self.assertEqual(c.state["view"], "history")
        self.assertEqual(c.live_view, "parts")
        self.assertEqual(c.hist_at, 0.0)
        self.assertEqual(c.tick_visibility(True), (True, False))
        vis.mode = "live"
        self.assertEqual(c.tick_visibility(True), (True, True))
        self.assertEqual(c.state["view"], "parts")
        self.assertEqual(c.vis_mode, "live")

    def test_live_when_already_live_view_untouched(self):
        vis = FakeVis(True, "live")
        c = self.core(vis=vis)
        c.state["view"] = "taken"
        c.tick_visibility(False)
        self.assertEqual(c.state["view"], "taken")

    def test_food_remembers_and_restores_view(self):
        vis = FakeVis(True, "food")
        c = self.core("village", vis=vis)
        c.state["view"] = "taken"
        c.tick_visibility(False)
        self.assertEqual(c.state["view"], "food")
        self.assertEqual(c.pre_food, "taken")
        vis.mode = "live"
        c.tick_visibility(True)
        self.assertEqual(c.state["view"], "taken")

    def test_food_does_not_overwrite_pre_food_when_repeated(self):
        c = self.core("village", vis=FakeVis(True, "food"))
        c.state["view"] = "taken"
        c.enter_vis_mode("food")
        c.enter_vis_mode("food")
        self.assertEqual(c.pre_food, "taken")

    def test_food_then_history(self):
        vis = FakeVis(True, "food")
        c = self.core("village", vis=vis)
        c.state["view"] = "parts"
        c.tick_visibility(False)
        vis.mode = "history"
        c.tick_visibility(True)
        self.assertEqual(c.state["view"], "history")

    def test_want_false_and_mode_none(self):
        vis = FakeVis(False, None)
        c = self.core(vis=vis)
        self.assertEqual(c.tick_visibility(True), (False, False))
        self.assertEqual(vis.calls[0][0], "quest")

    def test_vis_exception_keeps_current_visibility(self):
        vis = FakeVis()
        vis.update = mock.Mock(side_effect=RuntimeError("x"))
        c = self.core(vis=vis)
        with mock.patch("sys.stderr"):
            self.assertEqual(c.tick_visibility(True)[0], True)
            self.assertEqual(c.tick_visibility(False)[0], False)

    def test_live_clears_saved_quest(self):
        vis = FakeVis(True, "live")
        c = self.core(vis=vis)
        c.state["saved"] = {"id": "x"}
        c.live_view = "attacks"
        c.tick_visibility(False)
        self.assertIsNone(c.state["saved"])
        self.assertEqual(c.state["view"], "attacks")


if __name__ == "__main__":
    unittest.main()


class UpdateChip(CoreCase):
    def test_chip_click_asks_the_host(self):
        c = self.core(status="village")
        c.state["update_offer"] = "v13"
        self.paint(c)
        r = self.region(c, "update")
        self.assertEqual(c.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 1), ["update"])

    def test_chip_shows_the_version_and_the_build_in_its_tip(self):
        c = self.core(status="village")
        c.state["update_offer"] = "1.0.1"
        c.state["update_build"] = 26
        self.paint(c)
        self.assertIsNotNone(self.region(c, "update"))
        self.assertEqual(c.state["tips"][("update",)], ("Update 1.0.1", "Build 26"))

    def test_fallback_chip_has_no_repeated_build(self):
        c = self.core(status="village")
        c.state["update_offer"] = "build 26"
        c.state["update_build"] = 26
        self.paint(c)
        self.assertEqual(c.state["tips"][("update",)], ("Update build 26", ""))

    def test_no_chip_without_offer(self):
        c = self.core(status="village")
        self.paint(c)
        self.assertFalse([r for r in c.state["regions"] if r[4][0] == "update"])

    def test_version_in_main_menu_only_when_set(self):
        c = self.core()
        self.paint(c)
        r = self.region(c, "main_menu")
        c.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 1)
        self.paint(c)
        self.assertNotIn(("menu_item", "version"), [m[4] for m in c.state["menu_regions"]])
        c.state["version"] = "v13"
        self.paint(c)
        self.assertIn(("menu_item", "version"), [m[4] for m in c.state["menu_regions"]])
