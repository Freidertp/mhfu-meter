from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, MutableMapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..update.controller import Updater
    from .settings import UiSettings
    from .uistate import Runner


def _prepare_platform(env: MutableMapping[str, str] | None = None) -> None:
    env = os.environ if env is None else env
    if env.get("MHFU_QT_PLATFORM"):
        env["QT_QPA_PLATFORM"] = env["MHFU_QT_PLATFORM"]
        return
    if not sys.platform.startswith("linux") or not env.get("DISPLAY"):
        return
    cur = env.get("QT_QPA_PLATFORM", "")
    if not cur or cur.split(";")[0].strip().startswith("wayland"):
        env["QT_QPA_PLATFORM"] = "xcb"


def _qt() -> tuple[Any, Any, Any]:
    from PySide6 import QtCore, QtGui, QtWidgets

    return QtCore, QtGui, QtWidgets


REFRESH_MS = 200
TOPMOST_EVERY_MS = 2000
IS_WIN = sys.platform.startswith("win")
STATUS_TIP = {
    "no_emulator": "PPSSPP not running",
    "no_game": "No game loaded",
    "unsupported": "Unsupported game",
    "village": "Waiting for quest",
    "quest": "In quest",
    "ended": "Quest ended",
}


def screen_for_rect(
    screens: Sequence[tuple[float, float, float, float, float]], rect: Sequence[float] | None
) -> int | None:
    if not rect:
        return None
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    for i, (x, y, w, h, dpr) in enumerate(screens):
        if x <= cx < x + w * dpr and y <= cy < y + h * dpr:
            return i
    return None


def clipboard_runner(text_fn: Callable[[str], object], image_fn: Callable[[bytes], object]) -> Runner:
    def run(cmd: list[str], data: bytes) -> bool:
        if not cmd or cmd[0] != "wl-copy":
            raise FileNotFoundError(cmd[0] if cmd else "")
        if "--type" in cmd and "image/png" in cmd:
            image_fn(data)
        else:
            text_fn(data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data))
        return True

    return run


def position_key(screen_name: str | None, platform: str | None = None) -> str:
    return "qt:" + (screen_name or "")


def wheel_dy(angle_y: float) -> float:
    return -angle_y / 120.0


def make_classes() -> tuple[type, type]:
    QtCore, QtGui, QtWidgets = _qt()
    import cairo

    from . import position as pos_mod
    from . import tooltip
    from .frame import game_monitor_name, use_state_theme
    from .paint import Painter

    Qt = QtCore.Qt
    QWidget: Any = QtWidgets.QWidget

    def to_qimage(surf: cairo.ImageSurface, dpr: float) -> Any:
        img = QtGui.QImage(
            surf.get_data(),
            surf.get_width(),
            surf.get_height(),
            surf.get_stride(),
            QtGui.QImage.Format_ARGB32_Premultiplied,
        )
        img.setDevicePixelRatio(dpr)
        return img

    def base_flags() -> Any:
        f = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        if QtGui.QGuiApplication.platformName() == "xcb":
            f |= Qt.X11BypassWindowManagerHint
        return f

    class TipWindow(QWidget):
        def __init__(self, scale: float) -> None:
            super().__init__(None, base_flags() | Qt.WindowTransparentForInput)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.scale = scale
            self.tip: Any = None
            self.theme_state: Any = None
            self._measure = Painter(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), 300, 1.0, False)

        def show_tip(self, tip: Any, gx: float, gy: float, theme_state: Any, screen_geo: Any) -> None:
            use_state_theme(theme_state)
            self.tip, self.theme_state = tip, theme_state
            w, h, _ = tooltip.layout(self._measure, tip)
            sw, sh = int(w * self.scale + 0.999), int(h * self.scale + 0.999)
            g = screen_geo
            x, y = tooltip.place(sw, sh, gx - g.x(), gy - g.y(), g.width(), g.height())
            self.setGeometry(int(g.x() + x), int(g.y() + y), sw, sh)
            if not self.isVisible():
                self.show()
                _win_noactivate(self)
            self.update()

        def hide_tip(self) -> None:
            self.tip = None
            if self.isVisible():
                self.hide()

        def paintEvent(self, ev: Any) -> None:
            if self.tip is None:
                return
            dpr = self.devicePixelRatioF()
            surf = cairo.ImageSurface(
                cairo.FORMAT_ARGB32, max(1, int(self.width() * dpr + 0.5)), max(1, int(self.height() * dpr + 0.5))
            )
            cr = cairo.Context(surf)
            cr.scale(self.scale * dpr, self.scale * dpr)
            use_state_theme(self.theme_state)
            tooltip.paint_tip(Painter(cr, 300, 1.0, True), self.tip)
            surf.flush()
            qp = QtGui.QPainter(self)
            qp.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            qp.drawImage(0, 0, to_qimage(surf, dpr))
            qp.end()

    class Overlay(QWidget):
        def __init__(
            self,
            engine: Any,
            cfg: UiSettings,
            view: str | None = None,
            compact: bool = False,
            vis: Any = None,
            tray: bool = False,
            updater: Updater | None = None,
        ) -> None:
            flags = base_flags()
            if cfg.click_through:
                flags |= Qt.WindowTransparentForInput
            super().__init__(None, flags)
            from .core import MeterCore

            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_NoSystemBackground)
            self.setMouseTracking(True)
            self.setWindowTitle("MHFU meter")
            self.engine, self.cfg, self.vis = engine, cfg, vis
            cb = QtGui.QGuiApplication.clipboard()
            self.core = MeterCore(
                engine,
                cfg,
                view,
                compact,
                vis,
                runner=clipboard_runner(cb.setText, lambda data: cb.setImage(QtGui.QImage.fromData(data, "PNG"))),
            )
            self.state = self.core.state
            from ..version import LABEL

            self.version = LABEL
            self.state["version"] = LABEL
            self.updater = updater
            self._upd_t = -1e9
            self._tray_t = -1e9
            self.height_px = 60
            self.panel_xy: tuple[int, int] | None = None
            self.screen_: Any = None
            self.placed_on_game = False
            self.drag: tuple[Any, tuple[float, float], tuple[float, float]] | None = None
            self.press: tuple[float, float] | None = None
            self.pointer: tuple[float, float] | None = None
            self.force_show = False
            self.tip = TipWindow(cfg.scale) if not cfg.click_through else None
            self.state["tip_inpanel"] = False
            self._pick_screen()
            self._resize()
            self._apply_position(reload=True)
            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(REFRESH_MS)
            if IS_WIN:
                self.top_timer = QtCore.QTimer(self)
                self.top_timer.timeout.connect(lambda: _win_topmost(self))
                self.top_timer.start(TOPMOST_EVERY_MS)
            self.tray = _make_tray(self) if tray else None
            if vis is None:
                self._show()
            self.tick()

        def _game_screen(self) -> Any:
            app = QtGui.QGuiApplication
            if IS_WIN:
                try:
                    from ..mem_win import ppsspp_window_rect

                    rect = ppsspp_window_rect()
                except Exception:
                    rect = None
                scr = app.screens()
                i = screen_for_rect(
                    [
                        (
                            s.geometry().x(),
                            s.geometry().y(),
                            s.geometry().width(),
                            s.geometry().height(),
                            s.devicePixelRatio(),
                        )
                        for s in scr
                    ],
                    rect,
                )
                return scr[i] if i is not None else None
            name = game_monitor_name()
            return next((s for s in app.screens() if name and s.name() == name), None)

        def _pick_screen(self) -> None:
            app = QtGui.QGuiApplication
            scr = None
            if self.cfg.monitor:
                scr = next((s for s in app.screens() if s.name() == self.cfg.monitor), None)
                self.placed_on_game = scr is not None
            if scr is None and not self.cfg.monitor:
                scr = self._game_screen()
                self.placed_on_game = scr is not None
            self.screen_ = scr or app.primaryScreen()

        def _bounds(self) -> tuple[int, int, int, int] | None:
            g = self.screen_.geometry() if self.screen_ is not None else None
            if g is None or g.width() <= 0:
                return None
            return (g.width(), g.height(), self.width(), self.height())

        def _key(self) -> str:
            return position_key(self.screen_.name() if self.screen_ is not None else "")

        def _topleft(self, b: Sequence[float]) -> tuple[int, int]:
            if self.panel_xy is not None:
                return self.panel_xy
            return pos_mod.anchor_to_topleft(self.cfg.anchor, self.cfg.margin_x, self.cfg.margin_y, *b)

        def _apply_position(self, reload: bool = False) -> None:
            b = self._bounds()
            if b is None:
                return
            if reload:
                self.panel_xy = pos_mod.load_position(self._key())
            if self.panel_xy is not None:
                self.panel_xy = pos_mod.clamp(self.panel_xy[0], self.panel_xy[1], *b)
            x, y = self._topleft(b)
            g = self.screen_.geometry()
            self.move(g.x() + int(x), g.y() + int(y))

        def _resize(self) -> None:
            w = int(self.cfg.width * self.cfg.scale)
            h = int(self.height_px * self.cfg.scale + 0.999)
            if (w, h) != (self.width(), self.height()):
                self.resize(w, h)
                self.setFixedSize(w, h)

        def _retry_screen(self) -> None:
            if self.placed_on_game or self.cfg.monitor:
                return
            scr = self._game_screen()
            if scr is not None:
                self.placed_on_game = True
                if scr is not self.screen_:
                    self.screen_ = scr
                    self._apply_position(reload=True)

        def _show(self) -> None:
            if not self.isVisible():
                self.show()
                _win_noactivate(self)
                _win_topmost(self)

        def set_force_show(self, on: object) -> None:
            self.force_show = bool(on)
            self.tick()

        def tick(self) -> None:
            visible = self.isVisible()
            if self.vis is not None or self.force_show:
                want, changed = self.core.tick_visibility(visible) if self.vis is not None else (True, False)
                want = want or self.force_show
                if changed:
                    self.update()
                if want != visible:
                    if want:
                        self._retry_screen()
                        self._apply_position(reload=True)
                        self._show()
                    else:
                        self.hide()
                        self._hide_tip()
                if not want:
                    self._update_status()
                    self._tray_status()
                    return
            elif not visible:
                self._show()
            if not self.placed_on_game:
                self._retry_screen()
            self._set_height(self.core.refresh())
            if self.pointer is not None:
                self._update_tip()
            self._update_status()
            self._tray_status()

        def _status(self) -> str:
            try:
                return str(self.engine.snapshot().get("status") or "no_emulator")
            except Exception:
                return str(self.state["snap"].get("status") or "no_emulator")

        def _update_status(self) -> None:
            if self.updater is None:
                return
            now = time.monotonic()
            if now - self._upd_t < 1.0:
                return
            self._upd_t = now
            offer = self.updater.offer_label(self._status())
            label, build = offer or (None, None)
            if label != self.state.get("update_offer") or build != self.state.get("update_build"):
                self.state["update_offer"] = label
                self.state["update_build"] = build
                self._relayout()
            act = getattr(self.tray, "_update_action", None) if self.tray is not None else None
            if act is not None:
                act.setVisible(bool(label))
                if label:
                    act.setText(f"Install update ({label})")

        def ask_update(self) -> None:
            if self.updater is None:
                return
            offer = self.updater.offer_label(self._status())
            if not offer:
                return
            from ..version import long_label

            box = QtWidgets.QMessageBox()
            box.setWindowTitle("MHFU meter")
            box.setText(f"Install update {long_label(*offer)}?")
            box.setIcon(QtWidgets.QMessageBox.NoIcon)
            install = box.addButton("Install", QtWidgets.QMessageBox.AcceptRole)
            later = box.addButton("Later", QtWidgets.QMessageBox.RejectRole)
            box.setDefaultButton(install)
            box.setEscapeButton(later)
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            box.exec()
            if box.clickedButton() is install:
                if self.updater.install(self._status(), args=sys.argv[1:]):
                    QtWidgets.QApplication.quit()
                    return
            else:
                self.updater.later()
            self._upd_t = -1e9
            self._update_status()

        def _tray_status(self) -> None:
            if self.tray is None:
                return
            now = time.monotonic()
            if now - self._tray_t < 1.0:
                return
            self._tray_t = now
            st = self._status()
            tip = f"MHFU meter {self.version}: {STATUS_TIP.get(st, st)}"
            note = self.updater.note() if self.updater is not None else ""
            self.tray.setToolTip(tip + ("\n" + note if note else ""))

        def _set_height(self, hf: float) -> None:
            h = int(hf + 0.999)
            if h != self.height_px:
                self.height_px = h
                self._resize()
                self._apply_position()
            self.update()

        def _relayout(self) -> None:
            self._set_height(self.core.relayout())

        def paintEvent(self, ev: Any) -> None:
            dpr = self.devicePixelRatioF()
            w = max(1, int(self.width() * dpr + 0.5))
            h = max(1, int(self.height() * dpr + 0.5))
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            cr = cairo.Context(surf)
            s = self.cfg.scale * dpr
            cr.scale(s, s)
            self.core.paint(cr)
            surf.flush()
            qp = QtGui.QPainter(self)
            qp.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            qp.drawImage(0, 0, to_qimage(surf, dpr))
            qp.end()

        def _xy(self, ev: Any) -> tuple[float, float]:
            p = ev.position()
            return p.x() / self.cfg.scale, p.y() / self.cfg.scale

        def mousePressEvent(self, ev: Any) -> None:
            b = ev.button()
            if b == Qt.LeftButton:
                g = ev.globalPosition()
                bnd = self._bounds()
                start = self._topleft(bnd) if bnd else (0, 0)
                self.drag = (pos_mod.DragSession(), (g.x(), g.y()), start)
                self.press = self._xy(ev)
                self.core.hover(None)
                self._hide_tip()
                self.update()
            elif b in (Qt.RightButton, Qt.MiddleButton):
                self._click(*self._xy(ev), 3 if b == Qt.RightButton else 2)

        def mouseMoveEvent(self, ev: Any) -> None:
            if self.drag is not None:
                sess, (gx0, gy0), (sx, sy) = self.drag
                b = self._bounds()
                if b is None or self.state["locked"]:
                    return
                g = ev.globalPosition()
                new = sess.update(g.x() - gx0, g.y() - gy0, sx, sy, b)
                if new is not None and new != self.panel_xy:
                    self.panel_xy = new
                    sg = self.screen_.geometry()
                    self.move(sg.x() + new[0], sg.y() + new[1])
                return
            p = ev.position()
            self.pointer = (p.x(), p.y())
            if self.core.hover_at(p.x() / self.cfg.scale, p.y() / self.cfg.scale):
                self.update()
            self._update_tip()

        def mouseReleaseEvent(self, ev: Any) -> None:
            if ev.button() != Qt.LeftButton or self.drag is None:
                return
            sess = self.drag[0]
            self.drag = None
            if sess.end() == "drag":
                if self.panel_xy is not None and not self.state["locked"]:
                    pos_mod.save_position(self._key(), *self.panel_xy)
            elif self.press is not None:
                self._click(self.press[0], self.press[1], 1)

        def wheelEvent(self, ev: Any) -> None:
            if self.core.scroll(wheel_dy(ev.angleDelta().y())):
                self._relayout()
                ev.accept()

        def leaveEvent(self, ev: Any) -> None:
            self.pointer = None
            if self.core.hover(None):
                self.update()
            self._hide_tip()

        def _click(self, x: float, y: float, button: int) -> None:
            for e in self.core.click(x, y, button):
                if e == "reset_pos":
                    pos_mod.clear_position(self._key())
                    self.panel_xy = None
                    self._apply_position()
                elif e == "update":
                    QtCore.QTimer.singleShot(0, self.ask_update)
            self._update_tip()
            self._relayout()

        def _hide_tip(self) -> None:
            if self.tip is not None:
                self.tip.hide_tip()

        def _update_tip(self) -> None:
            if self.tip is None:
                return
            st = self.state
            pointer = self.pointer
            tip = tooltip.content(st, st.get("hover")) if pointer is not None and self.drag is None else None
            if tip is None or pointer is None or not self.isVisible():
                self._hide_tip()
                return
            g = self.mapToGlobal(QtCore.QPoint(int(pointer[0]), int(pointer[1])))
            scr = self.screen_ or QtGui.QGuiApplication.primaryScreen()
            self.tip.show_tip(tip, g.x(), g.y(), st, scr.geometry())

        def closeEvent(self, ev: Any) -> None:
            self._hide_tip()
            super().closeEvent(ev)

    return Overlay, TipWindow


def _win_noactivate(w: Any) -> None:
    if IS_WIN:
        try:
            from . import win_overlay

            win_overlay.no_activate(int(w.winId()))
        except Exception:
            pass


def _win_topmost(w: Any) -> None:
    if IS_WIN and w.isVisible():
        try:
            from . import win_overlay

            win_overlay.topmost(int(w.winId()))
        except Exception:
            pass


def tray_pixmap(size: int = 32) -> Any:
    QtCore, QtGui, _ = _qt()
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setBrush(QtGui.QColor(20, 22, 28, 230))
    p.setPen(QtCore.Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, size * 0.2, size * 0.2)
    for i, (frac, col) in enumerate(((0.9, (74, 163, 255)), (0.62, (255, 158, 66)), (0.35, (94, 212, 140)))):
        y = size * (0.18 + i * 0.25)
        p.setBrush(QtGui.QColor(*col))
        p.drawRoundedRect(QtCore.QRectF(size * 0.14, y, size * 0.72 * frac, size * 0.17), 2, 2)
    p.end()
    return pm


def _make_tray(overlay: Any) -> Any:
    _, QtGui, QtWidgets = _qt()
    if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
        return None
    tray = QtWidgets.QSystemTrayIcon(QtGui.QIcon(tray_pixmap()), overlay)
    menu = QtWidgets.QMenu()
    upd = menu.addAction("Install update")
    upd.setVisible(False)
    upd.triggered.connect(overlay.ask_update)
    show = menu.addAction("Show meter now")
    show.setCheckable(True)
    show.toggled.connect(overlay.set_force_show)
    menu.addSeparator()
    menu.addAction("Quit").triggered.connect(QtWidgets.QApplication.quit)
    tray.setContextMenu(menu)
    tray._menu = menu
    tray._update_action = upd
    tray.activated.connect(lambda reason: show.toggle() if reason == QtWidgets.QSystemTrayIcon.Trigger else None)
    tray.setToolTip("MHFU meter " + overlay.version)
    tray.show()
    return tray


def _single_instance() -> Any:
    QtCore, _, _ = _qt()
    from .. import paths

    d = paths.state_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return True
    lock = QtCore.QLockFile(str(d / "qt-meter.lock"))
    lock.setStaleLockTime(0)
    return lock if lock.tryLock(100) else None


def _setup_icons(cfg: UiSettings) -> None:
    from .icons import set_sprites

    try:
        style = getattr(cfg, "icon_style", "tint")
        if style == "vector":
            set_sprites({}, style)
            return
        from .. import isoicons

        if isoicons.ensure_cache():
            set_sprites(isoicons.load_sprites(), style)
    except Exception as e:
        print(f"mhfu-meter: game icons unavailable ({e!r}); using vector icons", file=sys.stderr)


def _make_updater(update_cfg: Any) -> Updater | None:
    if update_cfg is None:
        return None
    try:
        from ..update import controller

        if not controller.enabled(update_cfg):
            return None
        up = controller.Updater(update_cfg)
        up.start()
        return up
    except Exception as e:
        print(f"mhfu-meter: updater unavailable ({e!r})", file=sys.stderr)
        return None


def run_overlay(
    engine: Any,
    *,
    view: str | None = None,
    compact: bool = False,
    seconds: float | None = None,
    cfg: UiSettings | None = None,
    vis: Any = None,
    tray: bool | None = None,
    single: bool = False,
    update_cfg: Any = None,
) -> int:
    _prepare_platform()
    QtCore, _, QtWidgets = _qt()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([sys.argv[0] if sys.argv else "mhfu-meter"])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("mhfu-meter")
    from . import fonts

    fonts.register()
    from . import settings as settings_mod

    cfg = cfg or settings_mod.load()
    lock = _single_instance() if single else True
    if lock is None:
        print("mhfu-meter: already running", file=sys.stderr)
        return 0
    _setup_icons(cfg)
    Overlay, _ = make_classes()
    updater = _make_updater(update_cfg)
    w = Overlay(engine, cfg, view, compact, vis, tray=(vis is not None) if tray is None else tray, updater=updater)
    if seconds:
        QtCore.QTimer.singleShot(int(seconds * 1000), app.quit)
    try:
        return app.exec()
    finally:
        w.timer.stop()
        if updater is not None:
            updater.stop()
        del lock


def main(argv: Sequence[str] | None = None) -> int:
    from . import settings as settings_mod
    from .uistate import MODE_IDS

    ap = argparse.ArgumentParser(prog="python3 -m mhfu_meter.ui.qt_app")
    ap.add_argument("--demo", action="store_true", required=True)
    ap.add_argument("--view", choices=MODE_IDS, default=None)
    ap.add_argument("--status", choices=("quest", "ended", "village", "no_emulator", "no_game", "unsupported"))
    ap.add_argument("--anchor", choices=settings_mod.ANCHORS)
    ap.add_argument("--monitor", default=None)
    ap.add_argument("--compact", action="store_true")
    ap.add_argument("--theme", default=None)
    ap.add_argument("--text", choices=("pango", "qt"), default=None, help="text backend (qt = as on Windows)")
    ap.add_argument("--tray", action="store_true")
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--skip", type=float, default=0.0)
    args = ap.parse_args(argv)
    _prepare_platform()
    if args.text:
        os.environ["MHFU_TEXT"] = args.text
    from ..demo import DemoEngine

    cfg = settings_mod.load(theme=args.theme)
    if args.anchor:
        cfg.anchor = args.anchor
    if args.monitor:
        cfg.monitor = args.monitor
    eng = DemoEngine(skip=args.skip)
    eng.force_status(args.status)
    eng.start()
    try:
        return run_overlay(eng, view=args.view, compact=args.compact, seconds=args.seconds, cfg=cfg, tray=args.tray)
    finally:
        eng.stop()


if __name__ == "__main__":
    sys.exit(main())
