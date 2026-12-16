import dataclasses
import json
import os
import tempfile
import unittest
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
try:
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError as e:
    raise unittest.SkipTest(f"PySide6 not available: {e}") from None

from mhfu_meter import __main__ as M
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import frame, paint, position, qt_app, settings, uistate, win_overlay

Qt = QtCore.Qt
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])
QTest = QtTest.QTest


class ScreenForRect(unittest.TestCase):
    SCREENS = ((0, 0, 1920, 1080, 1.0), (1920, 0, 1280, 720, 1.5))

    def test_picks_screen_containing_centre(self):
        self.assertEqual(qt_app.screen_for_rect(self.SCREENS, (100, 100, 300, 300)), 0)
        self.assertEqual(qt_app.screen_for_rect(self.SCREENS, (2000, 100, 2200, 300)), 1)

    def test_dpr_native_extents(self):
        self.assertEqual(qt_app.screen_for_rect(self.SCREENS, (3600, 900, 3700, 1000)), 1)
        self.assertIsNone(qt_app.screen_for_rect(self.SCREENS, (3900, 100, 4000, 200)))
        self.assertIsNone(qt_app.screen_for_rect(self.SCREENS[:1], (3000, 100, 3200, 200)))

    def test_centre_on_boundary(self):
        self.assertEqual(qt_app.screen_for_rect(self.SCREENS, (1910, 0, 1930, 20)), 1)
        self.assertEqual(qt_app.screen_for_rect(self.SCREENS, (1900, 0, 1918, 20)), 0)

    def test_none_and_empty(self):
        self.assertIsNone(qt_app.screen_for_rect(self.SCREENS, None))
        self.assertIsNone(qt_app.screen_for_rect(self.SCREENS, ()))
        self.assertIsNone(qt_app.screen_for_rect([], (0, 0, 10, 10)))

    def test_negative_origin_screen(self):
        scr = [(-1920, 0, 1920, 1080, 1.0), (0, 0, 2560, 1440, 1.0)]
        self.assertEqual(qt_app.screen_for_rect(scr, (-1000, 10, -900, 100)), 0)
        self.assertEqual(qt_app.screen_for_rect(scr, (10, 10, 100, 100)), 1)


class ClipboardRunner(unittest.TestCase):
    def setUp(self):
        self.texts, self.images = [], []
        self.run = qt_app.clipboard_runner(self.texts.append, self.images.append)

    def test_text(self):
        self.run(["wl-copy"], "héllo".encode())
        self.assertEqual(self.texts, ["héllo"])
        self.run(["wl-copy", "--type", "text/plain"], b"abc")
        self.assertEqual(self.texts[-1], "abc")
        self.assertEqual(self.images, [])

    def test_text_str_and_bytearray(self):
        self.run(["wl-copy"], "plain")
        self.run(["wl-copy"], bytearray(b"ba"))
        self.assertEqual(self.texts, ["plain", "ba"])

    def test_image_png(self):
        self.run(["wl-copy", "--type", "image/png"], b"\x89PNG")
        self.assertEqual(self.images, [b"\x89PNG"])
        self.assertEqual(self.texts, [])

    def test_other_command_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.run(["xclip", "-selection", "clipboard"], b"x")
        with self.assertRaises(FileNotFoundError):
            self.run([], b"x")
        self.assertEqual((self.texts, self.images), ([], []))


class SmallHelpers(unittest.TestCase):
    def test_wheel_dy(self):
        self.assertEqual(qt_app.wheel_dy(120), -1.0)
        self.assertEqual(qt_app.wheel_dy(-120), 1.0)
        self.assertEqual(qt_app.wheel_dy(60), -0.5)
        self.assertEqual(qt_app.wheel_dy(0), 0)

    def test_position_key(self):
        self.assertEqual(qt_app.position_key("DP-1", "win32"), "qt:DP-1")
        self.assertEqual(qt_app.position_key("DP-1", "linux"), "qt:DP-1")
        self.assertEqual(qt_app.position_key("", "linux"), "qt:")
        with mock.patch.object(qt_app.sys, "platform", "win32"):
            self.assertEqual(qt_app.position_key("\\\\.\\DISPLAY1"), "qt:\\\\.\\DISPLAY1")
        with mock.patch.object(qt_app.sys, "platform", "linux"):
            self.assertEqual(qt_app.position_key("DP-1"), "qt:DP-1")

    def test_tray_pixmap(self):
        pm = qt_app.tray_pixmap(24)
        self.assertEqual((pm.width(), pm.height()), (24, 24))
        self.assertFalse(pm.isNull())


class PreparePlatform(unittest.TestCase):
    def prep(self, env, platform="linux"):
        with mock.patch.object(qt_app.sys, "platform", platform):
            qt_app._prepare_platform(env)
        return env

    def test_wayland_xcb_with_display_becomes_xcb(self):
        self.assertEqual(self.prep({"QT_QPA_PLATFORM": "wayland;xcb", "DISPLAY": ":0"})["QT_QPA_PLATFORM"], "xcb")

    def test_plain_wayland_becomes_xcb(self):
        self.assertEqual(self.prep({"QT_QPA_PLATFORM": "wayland", "DISPLAY": ":1"})["QT_QPA_PLATFORM"], "xcb")

    def test_unset_with_display_becomes_xcb(self):
        self.assertEqual(self.prep({"DISPLAY": ":0"})["QT_QPA_PLATFORM"], "xcb")

    def test_offscreen_and_xcb_kept(self):
        self.assertEqual(self.prep({"QT_QPA_PLATFORM": "offscreen", "DISPLAY": ":0"})["QT_QPA_PLATFORM"], "offscreen")
        self.assertEqual(
            self.prep({"QT_QPA_PLATFORM": "xcb;wayland", "DISPLAY": ":0"})["QT_QPA_PLATFORM"], "xcb;wayland"
        )

    def test_no_display_untouched(self):
        self.assertEqual(self.prep({"QT_QPA_PLATFORM": "wayland;xcb"}), {"QT_QPA_PLATFORM": "wayland;xcb"})
        self.assertEqual(self.prep({}), {})
        self.assertEqual(self.prep({"DISPLAY": ""}), {"DISPLAY": ""})

    def test_override_forces(self):
        env = self.prep({"MHFU_QT_PLATFORM": "wayland", "QT_QPA_PLATFORM": "offscreen", "DISPLAY": ":0"})
        self.assertEqual(env["QT_QPA_PLATFORM"], "wayland")
        env = self.prep({"MHFU_QT_PLATFORM": "minimal"})
        self.assertEqual(env["QT_QPA_PLATFORM"], "minimal")
        env = self.prep({"MHFU_QT_PLATFORM": "windows"}, platform="win32")
        self.assertEqual(env["QT_QPA_PLATFORM"], "windows")

    def test_non_linux_untouched(self):
        for plat in ("win32", "darwin"):
            env = self.prep({"QT_QPA_PLATFORM": "wayland", "DISPLAY": ":0"}, platform=plat)
            self.assertEqual(env["QT_QPA_PLATFORM"], "wayland")
            self.assertEqual(self.prep({"DISPLAY": ":0"}, platform=plat), {"DISPLAY": ":0"})

    def test_default_env_is_os_environ(self):
        with mock.patch.dict(os.environ, {"MHFU_QT_PLATFORM": "offscreen"}):
            qt_app._prepare_platform()
            self.assertEqual(os.environ["QT_QPA_PLATFORM"], "offscreen")


class FakeUser32:
    def __init__(self, style=0x100, pos_ret=1):
        self.style, self.pos_ret, self.calls = style, pos_ret, []

    def GetWindowLongPtrW(self, hwnd, idx):
        self.calls.append(("get", hwnd, idx))
        return self.style

    def SetWindowLongPtrW(self, hwnd, idx, val):
        self.calls.append(("set", hwnd, idx, val))
        self.style = val
        return 0

    def SetWindowPos(self, *a):
        self.calls.append(("pos", *a))
        return self.pos_ret


class WinOverlay(unittest.TestCase):
    def test_no_activate_sets_exstyle(self):
        u = FakeUser32(0x100)
        self.assertTrue(win_overlay.no_activate(1234, user32=u))
        sets = [c for c in u.calls if c[0] == "set"]
        self.assertEqual(len(sets), 1)
        _, hwnd, idx, val = sets[0]
        self.assertEqual((hwnd, idx), (1234, win_overlay.GWL_EXSTYLE))
        self.assertEqual(val, 0x100 | win_overlay.WS_EX_NOACTIVATE | win_overlay.WS_EX_TOOLWINDOW)

    def test_no_activate_idempotent(self):
        u = FakeUser32(win_overlay.WS_EX_NOACTIVATE | win_overlay.WS_EX_TOOLWINDOW)
        self.assertTrue(win_overlay.no_activate(1, user32=u))
        self.assertFalse([c for c in u.calls if c[0] == "set"])

    def test_exstyle_helper_masks_to_32_bits(self):
        self.assertEqual(win_overlay.exstyle_with_noactivate(-1), 0xFFFFFFFF)
        self.assertEqual(
            win_overlay.exstyle_with_noactivate(0), win_overlay.WS_EX_NOACTIVATE | win_overlay.WS_EX_TOOLWINDOW
        )

    def test_topmost_calls_setwindowpos(self):
        u = FakeUser32()
        self.assertTrue(win_overlay.topmost(77, user32=u))
        ((_, hwnd, after, x, y, cx, cy, flags),) = [c for c in u.calls if c[0] == "pos"]
        self.assertEqual((hwnd, after), (77, win_overlay.HWND_TOPMOST))
        self.assertEqual((x, y, cx, cy), (0, 0, 0, 0))
        self.assertTrue(flags & win_overlay.SWP_NOACTIVATE)
        self.assertTrue(flags & win_overlay.SWP_NOMOVE and flags & win_overlay.SWP_NOSIZE)

    def test_topmost_returns_false_when_api_fails(self):
        self.assertFalse(win_overlay.topmost(1, user32=FakeUser32(pos_ret=0)))

    def test_noop_off_windows(self):
        with mock.patch.object(win_overlay.sys, "platform", "linux"):
            self.assertFalse(win_overlay.no_activate(1))
            self.assertFalse(win_overlay.topmost(1))

    def test_qt_wrappers_are_noops_on_linux(self):
        w = QtWidgets.QWidget()
        qt_app._win_noactivate(w)
        qt_app._win_topmost(w)


class MainHelpers(unittest.TestCase):
    def test_pick_host_platform_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MHFU_HOST", None)
            self.assertEqual(M.pick_host(platform="win32"), "qt")
            self.assertEqual(M.pick_host(platform="linux"), "gtk")
            self.assertEqual(M.pick_host(platform="darwin"), "gtk")
            self.assertEqual(M.pick_host(None, "linux"), "gtk")

    def test_pick_host_arg_wins_over_env(self):
        with mock.patch.dict(os.environ, {"MHFU_HOST": "qt"}):
            self.assertEqual(M.pick_host("gtk", "win32"), "gtk")
            self.assertEqual(M.pick_host("qt", "linux"), "qt")

    def test_pick_host_env(self):
        with mock.patch.dict(os.environ, {"MHFU_HOST": " QT "}):
            self.assertEqual(M.pick_host(platform="linux"), "qt")
        with mock.patch.dict(os.environ, {"MHFU_HOST": "gtk"}):
            self.assertEqual(M.pick_host(platform="win32"), "gtk")

    def test_pick_host_invalid_falls_back(self):
        with mock.patch.dict(os.environ, {"MHFU_HOST": "motif"}):
            self.assertEqual(M.pick_host(platform="win32"), "qt")
            self.assertEqual(M.pick_host("bogus", "linux"), "gtk")

    def test_pick_host_uses_sys_platform(self):
        with mock.patch.dict(os.environ, {"MHFU_HOST": ""}):
            with mock.patch.object(M.sys, "platform", "win32"):
                self.assertEqual(M.pick_host(), "qt")
            with mock.patch.object(M.sys, "platform", "linux"):
                self.assertEqual(M.pick_host(), "gtk")

    def test_default_cmd(self):
        self.assertEqual(M.default_cmd("win32"), "auto")
        self.assertEqual(M.default_cmd("linux"), "overlay")
        with mock.patch.object(M.sys, "platform", "win32"):
            self.assertEqual(M.default_cmd(), "auto")
        with mock.patch.object(M.sys, "platform", "linux"):
            self.assertEqual(M.default_cmd(), "overlay")


def has_flag(flags, f):
    return (flags & f) == f


class FakeVis:
    def __init__(self, want, mode):
        self.want, self.mode = want, mode

    def update(self, snap, now):
        return self.want


class HostCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._gm = mock.patch.object(frame, "game_monitor_name", return_value=None)
        cls._gm.start()
        cls.Overlay, cls.TipWindow = qt_app.make_classes()

    @classmethod
    def tearDownClass(cls):
        cls._gm.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = os.environ.get("XDG_STATE_HOME")
        self._env_local = os.environ.get("LOCALAPPDATA")
        os.environ["XDG_STATE_HOME"] = self._tmp.name
        os.environ["LOCALAPPDATA"] = self._tmp.name
        self._theme = paint.K._t
        self.cfg = settings.load(path="/nonexistent")
        self.widgets = []

    def tearDown(self):
        for w in self.widgets:
            w.timer.stop()
            if w.tip is not None:
                w.tip.close()
                w.tip.deleteLater()
            w.close()
            w.deleteLater()
        APP.processEvents()
        object.__setattr__(paint.K, "_t", self._theme)
        if self._env is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self._env
        if self._env_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self._env_local
        self._tmp.cleanup()

    def make(self, status="quest", cfg=None, vis=None, tray=False, **kw):
        eng = DemoEngine(skip=100)
        eng.force_status(status)
        w = self.Overlay(eng, cfg or self.cfg, vis=vis, tray=tray, **kw)
        self.widgets.append(w)
        if w.isVisible():
            QTest.qWaitForWindowExposed(w)
        APP.processEvents()
        w.grab()
        return w

    def pt(self, w, x, y):
        s = self.cfg.scale if w.cfg is self.cfg else w.cfg.scale
        return QtCore.QPoint(int(x * s), int(y * s))

    def move_to(self, w, pt):
        ev = QtGui.QMouseEvent(
            QtCore.QEvent.MouseMove,
            QtCore.QPointF(pt),
            QtCore.QPointF(w.mapToGlobal(pt)),
            Qt.NoButton,
            Qt.NoButton,
            Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(w, ev)
        APP.processEvents()

    def region(self, w, name):
        for r in w.state["regions"]:
            if r[4][0] == name:
                return r
        self.fail(f"no region {name!r}")
        return None

    def centre(self, w, r):
        return self.pt(w, (r[0] + r[2]) / 2, (r[1] + r[3]) / 2)

    def pos_file(self):
        return position.state_path()


class Window(HostCase):
    def test_flags_and_attributes(self):
        w = self.make()
        f = w.windowFlags()
        for flag in (Qt.FramelessWindowHint, Qt.WindowStaysOnTopHint, Qt.Tool, Qt.WindowDoesNotAcceptFocus):
            self.assertTrue(has_flag(f, flag), flag)
        self.assertFalse(has_flag(f, Qt.WindowTransparentForInput))
        self.assertTrue(w.testAttribute(Qt.WA_TranslucentBackground))
        self.assertTrue(w.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(w.hasMouseTracking())
        self.assertIsNotNone(w.tip)
        self.assertTrue(has_flag(w.tip.windowFlags(), Qt.WindowTransparentForInput))
        self.assertTrue(w.tip.testAttribute(Qt.WA_ShowWithoutActivating))

    def test_click_through(self):
        w = self.make(cfg=dataclasses.replace(self.cfg, click_through=True))
        self.assertTrue(has_flag(w.windowFlags(), Qt.WindowTransparentForInput))
        self.assertIsNone(w.tip)

    def test_size_follows_cfg(self):
        cfg = dataclasses.replace(self.cfg, scale=2.0, width=300)
        w = self.make(cfg=cfg)
        self.assertEqual(w.width(), 600)
        self.assertEqual(w.height(), int(w.height_px * 2.0 + 0.999))
        self.assertGreater(w.height_px, 30)
        w1 = self.make()
        self.assertEqual(w1.width(), int(self.cfg.width * self.cfg.scale))
        self.assertEqual(w1.height(), int(w1.height_px * self.cfg.scale + 0.999))

    def test_height_follows_content(self):
        quest = self.make("quest")
        empty = self.make("no_emulator")
        self.assertGreater(quest.height(), empty.height())

    def test_grab_has_pixels_after_tick(self):
        w = self.make()
        w.tick()
        img = w.grab().toImage()
        self.assertEqual((img.width(), img.height()), (w.width(), w.height()))
        self.assertTrue(img.hasAlphaChannel())
        opaque = sum(
            1 for y in range(0, img.height(), 3) for x in range(0, img.width(), 3) if img.pixelColor(x, y).alpha() > 0
        )
        self.assertGreater(opaque, 100)

    def test_visible_without_vis(self):
        self.assertTrue(self.make().isVisible())

    def test_tray_false(self):
        self.assertIsNone(self.make(tray=False).tray)

    def test_placed_top_right_on_screen(self):
        w = self.make()
        g = w.screen_.geometry()
        self.assertEqual(w.x(), g.x() + g.width() - w.width() - self.cfg.margin_x)
        self.assertEqual(w.y(), g.y() + self.cfg.margin_y)

    def test_tooltip_window_class(self):
        self.assertTrue(issubclass(self.TipWindow, QtWidgets.QWidget))


class AutoMode(HostCase):
    def test_hidden_until_vis_wants(self):
        vis = FakeVis(False, None)
        w = self.make(vis=vis)
        self.assertFalse(w.isVisible())
        w.tick()
        self.assertFalse(w.isVisible())
        vis.want, vis.mode = True, "live"
        w.tick()
        self.assertTrue(w.isVisible())
        vis.want, vis.mode = False, None
        w.tick()
        self.assertFalse(w.isVisible())

    def test_force_show_overrides(self):
        w = self.make(vis=FakeVis(False, None))
        w.set_force_show(True)
        self.assertTrue(w.isVisible())
        w.set_force_show(False)
        self.assertFalse(w.isVisible())

    def test_history_mode_switches_view(self):
        vis = FakeVis(True, "history")
        w = self.make("village", vis=vis)
        self.assertTrue(w.isVisible())
        self.assertEqual(w.state["view"], "history")


class Input(HostCase):
    def test_hover_shows_and_leave_hides_tip(self):
        w = self.make()
        r = self.region(w, "drill")
        self.move_to(w, self.centre(w, r))
        self.assertEqual(w.state["hover"][0], "drill")
        self.assertTrue(w.tip.isVisible())
        self.assertGreater(w.tip.width(), 0)
        self.assertGreater(w.tip.height(), 0)
        QtWidgets.QApplication.sendEvent(w, QtCore.QEvent(QtCore.QEvent.Leave))
        self.assertFalse(w.tip.isVisible())
        self.assertIsNone(w.state["hover"])

    def test_hover_empty_area_has_no_tip(self):
        w = self.make()
        self.move_to(w, self.pt(w, 150, w.height_px - 2))
        self.assertFalse(w.tip.isVisible())

    def test_click_mode_label_opens_menu(self):
        w = self.make()
        r = self.region(w, "mode_menu")
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, self.centre(w, r))
        self.assertEqual(w.state["menu"], "mode")
        self.assertFalse(os.path.exists(self.pos_file()))

    def test_click_row_drills_and_right_click_goes_back(self):
        w = self.make()
        r = self.region(w, "drill")
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, self.centre(w, r))
        self.assertIsNotNone(w.state["drill"])
        w.grab()
        QTest.mouseClick(w, Qt.RightButton, Qt.NoModifier, self.pt(w, 100, 100))
        self.assertIsNone(w.state["drill"])

    def test_right_and_middle_click_reach_core(self):
        w = self.make()
        with mock.patch.object(w.core, "click", wraps=w.core.click) as click:
            QTest.mouseClick(w, Qt.RightButton, Qt.NoModifier, self.pt(w, 100, 100))
            QTest.mouseClick(w, Qt.MiddleButton, Qt.NoModifier, self.pt(w, 100, 100))
        buttons = [c.args[2] for c in click.call_args_list]
        self.assertEqual(buttons, [3, 2])

    def test_middle_click_resets_saved_position(self):
        w = self.make()
        position.save_position(w._key(), 10, 10)
        w.panel_xy = (10, 10)
        QTest.mouseClick(w, Qt.MiddleButton, Qt.NoModifier, self.pt(w, 100, 100))
        self.assertIsNone(w.panel_xy)
        self.assertIsNone(position.load_position(w._key()))

    def test_left_press_release_calls_core_click_button_1(self):
        w = self.make()
        with mock.patch.object(w.core, "click", return_value=[]) as click:
            QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, self.pt(w, 100, 100))
        click.assert_called_once()
        self.assertEqual(click.call_args.args[2], 1)
        self.assertAlmostEqual(click.call_args.args[0], int(100 * self.cfg.scale) / self.cfg.scale, delta=0.01)

    def test_drag_moves_window_and_saves_position(self):
        w = self.make()
        x0, y0 = w.x(), w.y()
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(100, 100))
        QTest.mouseMove(w, QtCore.QPoint(70, 120))
        self.assertEqual((w.x(), w.y()), (x0 - 30, y0 + 20))
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(70, 120))
        self.assertEqual(w.panel_xy, (w.x() - w.screen_.geometry().x(), w.y() - w.screen_.geometry().y()))
        with open(self.pos_file()) as f:
            data = json.load(f)
        key = "qt:" + w.screen_.name()
        self.assertIn(key, data["monitors"])
        self.assertEqual(data["monitors"][key], {"x": w.panel_xy[0], "y": w.panel_xy[1]})
        self.assertTrue(str(self.pos_file()).startswith(self._tmp.name))
        self.assertIsNone(w.drag)

    def test_small_movement_is_a_click_not_a_drag(self):
        w = self.make()
        x0, y0 = w.x(), w.y()
        r = self.region(w, "mode_menu")
        c = self.centre(w, r)
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, c)
        QTest.mouseMove(w, c + QtCore.QPoint(2, 1))
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, c + QtCore.QPoint(2, 1))
        self.assertEqual((w.x(), w.y()), (x0, y0))
        self.assertEqual(w.state["menu"], "mode")
        self.assertFalse(os.path.exists(self.pos_file()))

    def test_locked_does_not_move(self):
        w = self.make()
        w.state["locked"] = True
        x0, y0 = w.x(), w.y()
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(100, w.height() - 2))
        QTest.mouseMove(w, QtCore.QPoint(60, w.height() - 2))
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(60, w.height() - 2))
        self.assertEqual((w.x(), w.y()), (x0, y0))
        self.assertFalse(os.path.exists(self.pos_file()))

    def test_saved_position_is_restored(self):
        w = self.make()
        key = w._key()
        position.save_position(key, 40, 50)
        w2 = self.make()
        g = w2.screen_.geometry()
        self.assertEqual((w2.x(), w2.y()), (g.x() + 40, g.y() + 50))

    def test_wheel_calls_core_scroll(self):
        w = self.make()

        def wheel(delta):
            ev = QtGui.QWheelEvent(
                QtCore.QPointF(50, 50),
                QtCore.QPointF(w.mapToGlobal(QtCore.QPoint(50, 50))),
                QtCore.QPoint(0, 0),
                QtCore.QPoint(0, delta),
                Qt.NoButton,
                Qt.NoModifier,
                Qt.NoScrollPhase,
                False,
            )
            QtWidgets.QApplication.sendEvent(w, ev)

        with mock.patch.object(w.core, "scroll", return_value=False) as sc:
            wheel(120)
            wheel(-120)
        self.assertEqual([c.args[0] for c in sc.call_args_list], [-1.0, 1.0])

    def test_wheel_scrolls_history_and_relayouts(self):
        w = self.make("village")
        w.state["view"] = "history"
        w.state["history_all"] = [{"id": str(i), "targets": ["x"], "players": []} for i in range(40)]
        w.state["history"] = w.state["history_all"][: uistate.HISTORY_ROWS]
        off = w.state.get("hist_off", 0)
        ev = QtGui.QWheelEvent(
            QtCore.QPointF(50, 50),
            QtCore.QPointF(w.mapToGlobal(QtCore.QPoint(50, 50))),
            QtCore.QPoint(0, 0),
            QtCore.QPoint(0, -120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        with mock.patch.object(w, "_relayout") as rel:
            QtWidgets.QApplication.sendEvent(w, ev)
        self.assertGreater(w.state["hist_off"], off)
        rel.assert_called_once()


class SingleInstance(unittest.TestCase):
    def test_second_lock_refused(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_STATE_HOME": d}):
            a = qt_app._single_instance()
            self.assertTrue(a)
            try:
                if a is not True:
                    self.assertIsNone(qt_app._single_instance())
            finally:
                if a is not True:
                    a.unlock()


if __name__ == "__main__":
    unittest.main()
