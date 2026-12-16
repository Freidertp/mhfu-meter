from __future__ import annotations

import contextlib
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import cairo

from . import uistate
from .frame import render, sanitize
from .uistate import HISTORY_ROWS, MODE_IDS, Action, Controller, Runner, State

if TYPE_CHECKING:
    from .settings import UiSettings

HISTORY_TTL_S = 6.0
HISTORY_FETCH = 30


class MeterCore:
    def __init__(
        self,
        engine: Any,
        cfg: UiSettings,
        view: str | None = None,
        compact: bool = False,
        vis: Any = None,
        runner: Runner | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.engine, self.cfg, self.vis, self.clock = engine, cfg, vis, clock
        self.vis_mode: str | None = None
        self.pre_food: str | None = None
        self.live_view = "damage"
        prefs = uistate.load_prefs()
        if view in MODE_IDS:
            prefs["mode"] = view
        self.state = uistate.new_state(sanitize({"status": "no_emulator"}), cfg, prefs)
        self.state["compact"] = compact
        kw: dict[str, Any] = {"runner": runner} if runner is not None else {}
        self.ctl = Controller(engine, self.state, cfg.width, cfg.opacity, render_fn=render, **kw)
        self.hfloat = 60.0
        self.last_good: dict[str, Any] | None = None
        self.hist_at = 0.0
        self.warned = False

    def tick_visibility(self, visible_now: bool) -> tuple[bool, bool]:
        if self.vis is None:
            return True, False
        try:
            want = self.vis.update(self.engine.snapshot(), self.clock())
        except Exception as e:
            print(f"mhfu-meter: visibility check failed: {e!r}", file=sys.stderr)
            want = visible_now
        mode = getattr(self.vis, "mode", None)
        changed = mode != self.vis_mode
        if changed:
            self.enter_vis_mode(mode)
        return bool(want), changed

    def enter_vis_mode(self, mode: str | None) -> None:
        st = self.state
        if mode == "food":
            if st["view"] != "food":
                self.pre_food = st["view"]
            st["saved"], st["view"] = None, "food"
            self.vis_mode = mode
            return
        if st["view"] == "food":
            st["view"] = self.pre_food or "damage"
        if mode == "history":
            self.live_view = st["view"] if st["view"] != "history" else self.live_view
            st["saved"], st["view"] = None, "history"
            self.hist_at = 0.0
        elif mode == "live" and (st["view"] == "history" or st["saved"] is not None):
            st["saved"], st["view"] = None, self.live_view or "damage"
        self.vis_mode = mode

    def refresh(self) -> float:
        st = self.state
        self.ctl.expire_confirm()
        prev_status = st["snap"]["status"]
        h: float | None = None
        snap: dict[str, Any] | None
        try:
            snap = sanitize(self.engine.snapshot())
            self.refresh_history(snap, prev_status)
            self.refresh_session()
            h = self.measure(dict(st, snap=snap))
            self.last_good = snap
        except Exception as e:
            if not self.warned:
                print(f"mhfu-meter: bad snapshot ({e!r}); showing the last good one", file=sys.stderr)
                self.warned = True
            snap = self.last_good
        if snap is not None:
            st["snap"] = snap
            for s in snap["sources"]:
                if s.get("local"):
                    st["local_label"] = s.get("label")
        if h is None:
            h = self.measure(st) if snap is not None else self.hfloat
        self.hfloat = h
        return h

    def refresh_session(self) -> None:
        fn = getattr(self.engine, "session", None)
        try:
            self.state["session"] = [r for r in fn() if not (isinstance(r, dict) and r.get("partial"))] if fn else []
        except Exception:
            self.state["session"] = []

    def refresh_history(self, snap: dict[str, Any], prev_status: str) -> None:
        st = self.state
        need = (
            st["view"] == "history"
            or snap["status"] in ("village", "ended")
            or not st["history_all"]
            or (snap["status"] != prev_status)
        )
        now = self.clock()
        if need and (now - self.hist_at > HISTORY_TTL_S or snap["status"] != prev_status):
            self.hist_at = now
            try:
                h = self.engine.history(0 if st["view"] == "history" else HISTORY_FETCH)
                if isinstance(h, list):
                    st["history_all"] = h
                    st["history"] = h[:HISTORY_ROWS]
            except Exception:
                pass

    def measure(self, state: State | None = None) -> float:
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        state = dict(self.state if state is None else state, hint_h=None)
        return render(cairo.Context(surf), state, self.cfg.width, self.cfg.opacity, draw=False)

    def relayout(self) -> float:
        with contextlib.suppress(Exception):
            self.hfloat = self.measure()
        return self.hfloat

    def paint(self, cr: cairo.Context) -> None:
        try:
            self.state["hint_h"] = self.hfloat
            render(cr, self.state, self.cfg.width, self.cfg.opacity, draw=True)
        except Exception as e:
            print(f"mhfu-meter: draw failed: {e!r}", file=sys.stderr)
        finally:
            self.state.pop("hint_h", None)

    def click(self, x: float, y: float, button: int) -> list[str]:
        self.ctl.click(x, y, button)
        eff = list(self.ctl.effects)
        self.ctl.effects.clear()
        return eff

    def hover(self, act: Action | None) -> bool:
        if act != self.state.get("hover"):
            self.state["hover"] = act
            return True
        return False

    def hover_at(self, x: float, y: float) -> bool:
        return self.hover(uistate.region_at(self.state, x, y))

    def scroll(self, dy: float) -> bool:
        return self.ctl.scroll(dy)
