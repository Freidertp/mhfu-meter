from __future__ import annotations

import contextlib
from ctypes import CDLL

with contextlib.suppress(OSError):
    CDLL("libgtk4-layer-shell.so")

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell
except (ValueError, ImportError):
    LayerShell = None
from gi.repository import Gdk, GLib, Gtk

from . import position as pos_mod
from . import settings as settings_mod
from . import tooltip, uistate
from .core import MeterCore
from .frame import DRILL_MODE, REFRESH_MS, VIEWS, game_monitor_name, render, sanitize, use_state_theme
from .icons import set_sprites
from .views import _my_player

__all__ = ["DRILL_MODE", "_my_player", "main", "render", "run_overlay", "sanitize", "use_state_theme"]


def find_gdk_monitor(name: str | None) -> Gdk.Monitor | None:
    mons = Gdk.Display.get_default().get_monitors()
    for i in range(mons.get_n_items()):
        m = mons.get_item(i)
        if name and m.get_connector() == name:
            return m
    return None


class Overlay:
    def __init__(
        self,
        app: Gtk.Application,
        engine: Any,
        cfg: settings_mod.UiSettings,
        view: str | None = None,
        compact: bool = False,
        vis: Any = None,
    ) -> None:
        self.app, self.engine, self.cfg = app, engine, cfg
        self.vis = vis
        self.core = MeterCore(engine, cfg, view, compact, vis)
        self.state = self.core.state
        self.ctl = self.core.ctl
        self.height = 60
        self.placed_on_game = False
        self.mon: Gdk.Monitor | None = None
        self.pos: tuple[int, int] | None = None
        self.layer_ok = False
        self.drag: pos_mod.DragSession | None = None
        self.committed: tuple[int, int] | None = None
        self.drag_start_y = 0.0
        self.drag_start_x = 0.0
        self._paint_hooked = False
        self.win = Gtk.Window(application=app)
        self.win.add_css_class("mhfu-overlay")
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.area = Gtk.DrawingArea()
        self.area.set_content_width(int(cfg.width * cfg.scale))
        self.area.set_content_height(int(60 * cfg.scale))
        self.area.set_draw_func(self._draw)
        self.win.set_child(self.area)
        self._setup_layer()
        if cfg.click_through:
            self.win.connect("realize", self._make_click_through)
        else:
            d = Gtk.GestureDrag(button=1)
            d.connect("drag-begin", self._drag_begin)
            d.connect("drag-update", self._drag_update)
            d.connect("drag-end", self._drag_end)
            self.area.add_controller(d)
            for button in (2, 3):
                g = Gtk.GestureClick(button=button)
                g.connect("pressed", self._on_click, button)
                self.area.add_controller(g)
            sc = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
            sc.connect("scroll", self._on_scroll)
            self.area.add_controller(sc)
            mc = Gtk.EventControllerMotion()
            mc.connect("motion", self._on_motion)
            mc.connect("leave", self._on_leave)
            self.area.add_controller(mc)
        self.tip_popup: tooltip.TipPopup | None = None
        self.pointer: tuple[float, float] | None = None
        self._setup_tip_popup()
        self.win.set_visible(vis is None)
        self.tick()
        GLib.timeout_add(REFRESH_MS, self.tick)
        if not self.placed_on_game:
            GLib.timeout_add_seconds(3, self._retry_monitor)

    def _pick_monitor(self) -> tuple[Gdk.Monitor | None, bool]:
        name = self.cfg.monitor or game_monitor_name()
        if name:
            m = find_gdk_monitor(name)
            if m:
                return m, True
        mons = Gdk.Display.get_default().get_monitors()
        return (mons.get_item(0) if mons.get_n_items() else None), bool(self.cfg.monitor)

    def _setup_layer(self) -> None:
        if LayerShell is None or not LayerShell.is_supported():
            print("mhfu-meter: layer-shell unavailable, using a plain window", file=sys.stderr)
            return
        w = self.win
        LayerShell.init_for_window(w)
        LayerShell.set_namespace(w, "mhfu-meter")
        LayerShell.set_layer(w, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(w, LayerShell.KeyboardMode.NONE)
        LayerShell.set_exclusive_zone(w, 0)
        self.layer_ok = True
        mon, found = self._pick_monitor()
        self.placed_on_game = found
        self.mon = mon
        if mon is not None:
            LayerShell.set_monitor(w, mon)
        self._apply_position(reload=True)

    def _setup_tip_popup(self) -> None:
        if self.layer_ok and not self.cfg.click_through:
            try:
                self.tip_popup = tooltip.TipPopup(self.app, LayerShell, self.mon, self.cfg.scale, use_state_theme)
            except Exception as e:
                print(f"mhfu-meter: tooltip popup unavailable ({e!r}); drawing it inside the panel", file=sys.stderr)
                self.tip_popup = None
        self.state["tip_inpanel"] = self.tip_popup is None and not self.cfg.click_through

    def _update_tip(self) -> None:
        st = self.state
        tip = tooltip.content(st, st.get("hover")) if self.pointer is not None and self.drag is None else None
        if self.tip_popup is not None:
            b = self._bounds()
            if tip is None or b is None or self.pointer is None or not self.win.get_visible():
                self.tip_popup.hide()
            else:
                ox, oy = self._current_topleft(b)
                if self.tip_popup.mon is not self.mon:
                    self.tip_popup.set_monitor(self.mon)
                self.tip_popup.show(tip, ox + self.pointer[0], oy + self.pointer[1], st)
        else:
            st["pointer"] = (
                (self.pointer[0] / self.cfg.scale, self.pointer[1] / self.cfg.scale) if self.pointer else None
            )
            self.area.queue_draw()

    def _win_size(self) -> tuple[int, int]:
        return (int(self.cfg.width * self.cfg.scale), int(self.height * self.cfg.scale + 0.999))

    def _bounds(self) -> tuple[int, int, int, int] | None:
        if self.mon is None:
            return None
        g = self.mon.get_geometry()
        if g.width <= 0 or g.height <= 0:
            return None
        return (g.width, g.height, *self._win_size())

    def _mon_key(self) -> str:
        return (self.mon.get_connector() if self.mon is not None else None) or ""

    def _set_anchor(self, topleft: Sequence[int] | None) -> None:
        w, L = self.win, LayerShell
        edges = {"top": L.Edge.TOP, "bottom": L.Edge.BOTTOM, "left": L.Edge.LEFT, "right": L.Edge.RIGHT}
        if topleft is not None:
            vert, horiz, mx, my = "top", "left", topleft[0], topleft[1]
        else:
            vert, horiz = self.cfg.anchor.split("-")
            mx, my = self.cfg.margin_x, self.cfg.margin_y
        for name, e in edges.items():
            L.set_anchor(w, e, name in (vert, horiz))
            L.set_margin(w, e, 0)
        L.set_margin(w, edges[vert], my)
        L.set_margin(w, edges[horiz], mx)

    def _apply_position(self, reload: bool = False) -> None:
        if not self.layer_ok:
            return
        b = self._bounds()
        if reload:
            saved = pos_mod.load_position(self._mon_key()) if b else None
            self.pos = saved
        if self.pos is not None and b is not None:
            self.pos = pos_mod.clamp(self.pos[0], self.pos[1], *b)
            self._set_anchor(self.pos)
        else:
            self.pos = None
            self._set_anchor(None)

    def _current_topleft(self, b: tuple[int, int, int, int]) -> tuple[int, int]:
        if self.pos is not None:
            return self.pos
        return pos_mod.anchor_to_topleft(self.cfg.anchor, self.cfg.margin_x, self.cfg.margin_y, *b)

    def _drag_begin(self, gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        self.drag = pos_mod.DragSession()
        self.drag_start_x = x
        self.drag_start_y = y
        self._set_hover(None)
        if self.tip_popup is not None:
            self.tip_popup.hide()
        b = self._bounds()
        self.committed = self._current_topleft(b) if b else None
        clock = self.win.get_frame_clock()
        if clock is not None and not self._paint_hooked:
            clock.connect("after-paint", self._after_paint)
            self._paint_hooked = True

    def _after_paint(self, clock: Gdk.FrameClock) -> None:
        if self.drag is not None and self.pos is not None:
            self.committed = self.pos

    def _drag_update(self, gesture: Gtk.GestureDrag, off_x: float, off_y: float) -> None:
        b = self._bounds()
        if self.drag is None or not self.layer_ok or b is None or self.state["locked"]:
            return
        cx, cy = self.committed or self._current_topleft(b)
        new = self.drag.update(off_x, off_y, cx, cy, b)
        if new is not None and new != self.pos:
            self.pos = new
            self._set_anchor(new)
            self.area.queue_draw()

    def _drag_end(self, gesture: Gtk.GestureDrag, off_x: float, off_y: float) -> None:
        d, self.drag = self.drag, None
        if d is None:
            return
        if d.end() == "drag":
            if self.pos is not None and not self.state["locked"]:
                pos_mod.save_position(self._mon_key(), *self.pos)
        else:
            self._on_click(gesture, 1, self.drag_start_x, self.drag_start_y, 1)

    def _reset_position(self) -> None:
        pos_mod.clear_position(self._mon_key())
        self.pos = None
        if self.layer_ok:
            self._set_anchor(None)

    def _retry_monitor(self) -> bool:
        if self.placed_on_game:
            return False
        name = game_monitor_name()
        mon = find_gdk_monitor(name) if name else None
        if mon is None:
            return True
        self.placed_on_game = True
        if LayerShell is not None and LayerShell.is_supported():
            LayerShell.set_monitor(self.win, mon)
            self.mon = mon
            self._apply_position(reload=True)
        return False

    def _make_click_through(self, win: Gtk.Window) -> None:
        surf = win.get_surface()
        if surf is not None:
            surf.set_input_region(cairo.Region())

    def _on_scroll(self, ctrl: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        if self.ctl.scroll(dy):
            self.area.queue_draw()
            return True
        return False

    def _on_click(
        self, gesture: Gtk.GestureClick | Gtk.GestureDrag, n_press: int, x: float, y: float, button: int
    ) -> None:
        sc = self.cfg.scale
        self.ctl.click(x / sc, y / sc, button)
        self._update_tip()
        for e in self.ctl.effects:
            if e == "reset_pos":
                self._reset_position()
        self.ctl.effects.clear()
        self._refresh_layout()

    def _set_hover(self, act: uistate.Action | None) -> None:
        if act != self.state.get("hover"):
            self.state["hover"] = act
            self.area.queue_draw()
        self._update_tip()

    def _on_motion(self, ctrl: Gtk.EventControllerMotion, x: float, y: float) -> None:
        if self.drag is not None:
            return
        sc = self.cfg.scale
        self.pointer = (x, y)
        self._set_hover(uistate.region_at(self.state, x / sc, y / sc))

    def _on_leave(self, ctrl: Gtk.EventControllerMotion) -> None:
        self.pointer = None
        self._set_hover(None)

    def tick(self) -> bool:
        if self.vis is not None:
            want, changed = self.core.tick_visibility(self.win.get_visible())
            if changed:
                self.area.queue_draw()
            if want != self.win.get_visible():
                if want:
                    self._apply_position(reload=True)
                self.win.set_visible(want)
            if not want:
                if self.tip_popup is not None:
                    self.tip_popup.hide()
                return True
        self._set_height(self.core.refresh())
        if self.pointer is not None:
            self._update_tip()
        return True

    def _set_height(self, hf: float) -> None:
        self.core.hfloat = hf
        h = int(hf + 0.999)
        if h != self.height:
            self.height = h
            self.area.set_content_height(int(h * self.cfg.scale + 0.999))
            if self.pos is not None:
                self._apply_position()
        self.area.queue_draw()

    def _refresh_layout(self) -> None:
        self._set_height(self.core.relayout())

    def _draw(self, area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        s = self.cfg.scale
        cr.scale(s, s)
        self.core.paint(cr)


def _load_css() -> None:
    prov = Gtk.CssProvider()
    prov.load_from_path(str(Path(__file__).with_name("style.css")))
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def _setup_icons(cfg: settings_mod.UiSettings) -> None:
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


def run_overlay(
    engine: Any,
    *,
    view: str | None = None,
    compact: bool = False,
    seconds: float | None = None,
    cfg: settings_mod.UiSettings | None = None,
    vis: Any = None,
    app_id: str = "org.mhfu.meter",
) -> int:
    cfg = cfg or settings_mod.load()
    _setup_icons(cfg)
    app = Gtk.Application(application_id=app_id)

    def on_activate(a: Gtk.Application) -> None:
        _load_css()
        if vis is not None:
            a.hold()
        Overlay(a, engine, cfg, view, compact, vis)
        if seconds:
            GLib.timeout_add(int(seconds * 1000), lambda: (a.quit(), False)[1])

    app.connect("activate", on_activate)
    return app.run([sys.argv[0]])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m mhfu_meter.ui.app")
    ap.add_argument("--demo", action="store_true", required=True)
    ap.add_argument("--monitor", default=None)
    ap.add_argument("--view", choices=VIEWS, default=None)
    ap.add_argument("--status", choices=("quest", "ended", "village", "no_emulator", "no_game", "unsupported"))
    ap.add_argument("--anchor", choices=settings_mod.ANCHORS)
    ap.add_argument("--compact", action="store_true")
    ap.add_argument("--theme", default=None, help="visual theme (see mhfu_meter/ui/themes/)")
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--skip", type=float, default=0.0, help="start N demo seconds into the cycle")
    args = ap.parse_args(argv)
    from ..demo import DemoEngine

    cfg = settings_mod.load(theme=args.theme)
    if args.monitor:
        cfg.monitor = args.monitor
    if args.anchor:
        cfg.anchor = args.anchor
    eng = DemoEngine(skip=args.skip)
    eng.force_status(args.status)
    eng.start()
    try:
        return run_overlay(
            eng, view=args.view, compact=args.compact, seconds=args.seconds, cfg=cfg, app_id="org.mhfu.meter.demo"
        )
    finally:
        eng.stop()


if __name__ == "__main__":
    sys.exit(main())
