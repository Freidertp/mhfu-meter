from __future__ import annotations

import contextlib
import json
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .. import history, paths

MODES = (
    ("damage", "Damage"),
    ("attacks", "My attacks"),
    ("parts", "Parts"),
    ("taken", "Taken"),
    ("carts", "Carts"),
    ("ko", "Stun"),
    ("status", "Status"),
    ("activity", "Activity"),
    ("areas", "Areas"),
    ("timeline", "Timeline"),
    ("hits", "Hits"),
    ("compare", "Compare"),
    ("history", "History"),
    ("food", "Food"),
)
MODE_IDS = tuple(m for m, _ in MODES)
MODE_TITLES = dict(MODES)
NO_SEGMENT_MODES = ("hits", "history", "food")
HISTORY_ROWS = 8
CHIP_S = 1.5
PREF_VERSION = 1

State = dict[str, Any]
Action = tuple[Any, ...]
Runner = Callable[[list[str], bytes], bool]


def prefs_path(env: Mapping[str, str] | None = None) -> Path:
    return paths.state_dir(env) / "ui.json"


def load_prefs(path: str | Path | None = None) -> dict[str, Any]:
    try:
        with open(path or prefs_path()) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if raw.get("mode") in MODE_IDS:
        out["mode"] = raw["mode"]
    if raw.get("segment") in ("quest", "session"):
        out["segment"] = raw["segment"]
    if raw.get("numbers") in ("full", "short"):
        out["numbers"] = raw["numbers"]
    for k in ("rank_numbers", "locked"):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    return out


def save_prefs(prefs: Mapping[str, Any], path: str | Path | None = None) -> bool:
    p = Path(path or prefs_path())
    data = {"version": PREF_VERSION}
    data.update({k: prefs[k] for k in ("mode", "segment", "numbers", "rank_numbers", "locked") if k in prefs})
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.replace(tmp, p)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return True
    except OSError:
        return False


DEFAULTS: dict[str, Any] = {
    "view": "damage",
    "segment": "quest",
    "drill": None,
    "menu": None,
    "compact": False,
    "history": [],
    "history_all": [],
    "local_label": None,
    "hdr_bottom": 28,
    "saved": None,
    "session": [],
    "numbers": "full",
    "rank_numbers": False,
    "locked": False,
    "hover": None,
    "compare_with": None,
    "chips": {},
    "regions": [],
    "menu_regions": [],
    "tips": {},
    "tip_rows": {},
    "hist_off": 0,
    "confirm": None,
    "food_style": "a",
    "food_more": False,
    "drill_cols": "short",
    "status_inline": False,
    "show_total": False,
}


def new_state(snap: dict[str, Any], cfg: Any = None, prefs: Mapping[str, Any] | None = None) -> State:
    st = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    st["snap"] = snap
    st["cache"] = {}
    if cfg is not None:
        st["numbers"] = getattr(cfg, "numbers", "full")
        st["rank_numbers"] = bool(getattr(cfg, "rank_numbers", False))
        st["theme"] = getattr(cfg, "theme", None)
        st["food_style"] = getattr(cfg, "food_style", "a")
        st["drill_cols"] = getattr(cfg, "drill_cols", "short")
        st["status_inline"] = bool(getattr(cfg, "status_inline", False))
        st["show_total"] = bool(getattr(cfg, "show_total", False))
        st["font"] = getattr(cfg, "font", "") or ""
    for k, v in (prefs or {}).items():
        if k == "mode":
            st["view"] = v
        else:
            st[k] = v
    return st


def ensure(state: State) -> State:
    for k, v in DEFAULTS.items():
        if k not in state:
            state[k] = dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v
    state.setdefault("cache", {})
    if state.get("view") not in MODE_IDS:
        state["view"] = "damage"
    return state


def _inside(r: Sequence[Any], x: float, y: float) -> bool:
    return r[0] <= x < r[2] and r[1] <= y < r[3]


def region_at(state: State, x: float, y: float) -> Action | None:
    if state.get("menu"):
        for r in reversed(state.get("menu_regions") or []):
            if _inside(r, x, y):
                return r[4]
        return None
    for r in reversed(state.get("regions") or []):
        if _inside(r, x, y):
            return r[4]
    return None


def hit_test(state: State, x: float, y: float, button: int) -> Action | None:
    if button == 2:
        return ("reset_pos",)
    if state.get("menu"):
        if button == 1:
            return region_at(state, x, y) or ("close_menu",)
        return ("close_menu",)
    if state.get("compact"):
        return ("toggle_compact",) if button == 3 else None
    if button == 3:
        return ("toggle_compact",) if y < state.get("title_h", 24) else ("back",)
    if button == 1:
        return region_at(state, x, y)
    return None


def popen_runner(argv: list[str], data: bytes) -> bool:
    p = subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )

    def feed() -> None:
        stdin = p.stdin
        try:
            if stdin is not None:
                stdin.write(data)
                stdin.close()
        except OSError:
            pass
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(timeout=10)

    threading.Thread(target=feed, daemon=True).start()
    return True


class Controller:
    def __init__(
        self,
        engine: Any,
        state: State,
        width: int = 320,
        opacity: float = 0.85,
        render_fn: Callable[..., float] | None = None,
        runner: Runner = popen_runner,
        pref_file: str | Path | None = None,
        pictures_dir: str | Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        summary_fn: Callable[[Any, str, str], str] | None = None,
    ) -> None:
        self.engine, self.state = engine, ensure(state)
        self.width, self.opacity = width, opacity
        self.render_fn = render_fn
        self.runner = runner
        self.pref_file = pref_file
        self.pictures_dir = Path(pictures_dir) if pictures_dir else paths.pictures_dir()
        self.clock = clock
        self.summary_fn = summary_fn
        self.effects: list[str] = []

    def chip(self, text: str, secs: float = CHIP_S) -> None:
        self.state["chips"][text] = self.clock() + secs

    def _save(self) -> None:
        st = self.state
        seg = st["segment"] if st["segment"] in ("quest", "session") else "quest"
        save_prefs(
            {
                "mode": st["view"],
                "segment": seg,
                "numbers": st["numbers"],
                "rank_numbers": st["rank_numbers"],
                "locked": st["locked"],
            },
            self.pref_file,
        )

    def click(self, x: float, y: float, button: int) -> str | None:
        act = hit_test(self.state, x, y, button)
        conf = self.state.get("confirm")
        if conf is not None and act != conf:
            self.state["confirm"] = None
            return None
        return self.apply(act) if act else None

    def expire_confirm(self) -> None:
        st = self.state
        if st.get("confirm") is not None and self.clock() > st.get("confirm_until", 0):
            st["confirm"] = None

    def apply(self, act: Action) -> str:
        st = self.state
        kind = act[0]
        st["hover"] = None
        if st.get("confirm") is not None and st["confirm"] != act:
            st["confirm"] = None
        if kind == "close_menu":
            st["menu"] = None
        elif kind in ("mode_menu", "seg_menu", "main_menu"):
            want = {"mode_menu": "mode", "seg_menu": "seg", "main_menu": "main"}[kind]
            st["menu"] = None if st["menu"] == want else want
        elif kind == "set_mode":
            st["view"], st["drill"], st["menu"] = act[1], None, None
            if act[1] == "history":
                st["saved"] = None
                st["hist_off"] = 0
            self._save()
        elif kind == "set_seg":
            st["segment"], st["drill"], st["menu"] = act[1], None, None
            self._save()
        elif kind == "drill":
            st["drill"] = act[1]
        elif kind == "back":
            if st["drill"] is not None:
                st["drill"] = None
            elif st["saved"] is not None:
                st["saved"], st["view"], st["segment"] = None, "history", "quest"
        elif kind == "toggle_compact":
            st["compact"] = not st["compact"]
            st["menu"] = None
        elif kind == "cycle_compare":
            st["compare_with"] = act[1] if len(act) > 1 else None
        elif kind == "open_saved":
            self.open_saved(act[1])
        elif kind == "delete":
            self._confirmed(act, lambda: self._delete(act[1]))
        elif kind == "pin":
            self._pin(act[1])
        elif kind == "hist_page":
            self._hist_move(act[1] * HISTORY_ROWS)
        elif kind == "open_session":
            if st.get("session"):
                st["view"], st["segment"], st["drill"], st["saved"] = "damage", "session", None, None
                self._save()
        elif kind == "food_more":
            st["food_more"] = not st.get("food_more")
        elif kind == "reset_pos":
            self.effects.append("reset_pos")
        elif kind == "update":
            st["menu"] = None
            self.effects.append("update")
        elif kind == "menu_item":
            self._menu_item(act[1])
        st["tips"] = {}
        return kind

    CONFIRM_S = 5.0

    def _confirmed(self, act: Action, fn: Callable[[], Any] | None) -> Any:
        st = self.state
        if st.get("confirm") == act:
            st["confirm"] = None
            return fn() if fn is not None else None
        st["confirm"] = act
        st["confirm_until"] = self.clock() + self.CONFIRM_S
        return None

    def _reload_history(self) -> None:
        st = self.state
        try:
            h = self.engine.history(0)
        except Exception:
            return
        if isinstance(h, list):
            st["history_all"] = h
            st["history"] = h[:HISTORY_ROWS]
            st["hist_off"] = history.clamp_off(st.get("hist_off", 0), len(h), HISTORY_ROWS)

    def _engine_call(self, name: str, *args: Any) -> Any:
        fn = getattr(self.engine, name, None)
        if fn is None:
            self.chip("Not available")
            return None
        try:
            return fn(*args)
        except Exception:
            self.chip("Failed", 3.0)
            return None

    def _delete(self, qid: str) -> None:
        if self._engine_call("delete_quest", qid):
            self.chip("Deleted")
        self._reload_history()

    def _pin(self, qid: str) -> None:
        cur: dict[str, Any] = next((h for h in self.state.get("history_all") or [] if h.get("id") == qid), {})
        self._engine_call("pin_quest", qid, not cur.get("pinned"))
        self._reload_history()

    def _clear_all(self) -> None:
        n = self._engine_call("delete_all_quests")
        self.chip(f"Cleared {n}" if n else "Nothing to clear")
        self._reload_history()

    def _hist_move(self, delta: int) -> None:
        st = self.state
        st["hist_off"] = history.clamp_off(
            st.get("hist_off", 0) + delta, len(st.get("history_all") or []), HISTORY_ROWS
        )

    def scroll(self, dy: float) -> bool:
        st = self.state
        if st["view"] != "history" or st.get("menu") or st.get("saved") or not dy:
            return False
        st["confirm"] = None
        self._hist_move(history.ROWS if dy > 0 else -history.ROWS)
        return True

    def _menu_item(self, name: str) -> None:
        st = self.state
        if name == "clear":
            act = ("menu_item", "clear")
            if st.get("confirm") == act:
                st["menu"], st["confirm"] = None, None
                self._clear_all()
            else:
                self._confirmed(act, None)
            return
        st["menu"] = None
        if name == "copy":
            self.copy_summary()
        elif name == "png":
            self.save_png()
        elif name == "lock":
            st["locked"] = not st["locked"]
            self._save()
        elif name == "compact":
            st["compact"] = not st["compact"]
        elif name == "numbers":
            st["numbers"] = "short" if st["numbers"] == "full" else "full"
            self._save()
        elif name == "ranks":
            st["rank_numbers"] = not st["rank_numbers"]
            self._save()

    def open_saved(self, qid: str) -> bool:
        st = self.state
        try:
            rec = self.engine.load_quest(qid)
        except Exception:
            rec = None
        if not isinstance(rec, dict) or not rec:
            self.chip("Not found")
            return False
        st["saved"], st["view"], st["segment"], st["drill"] = rec, "damage", "quest", None
        st["compare_with"] = None
        return True

    def current_obj(self) -> dict[str, Any]:
        return self.state.get("saved") or self.state["snap"]

    def mode_key(self) -> str:
        st = self.state
        d = st.get("drill")
        if d and d[0] == "attacks":
            return "attacks:" + str(d[1])
        v = st["view"]
        if v == "attacks":
            return "attacks:" + str(st.get("local_src") or "h0")
        return v if v in ("damage", "taken", "ko", "parts") else "damage"

    def summary(self) -> str:
        from .. import analysis

        fn = self.summary_fn or analysis.summary_text
        st = self.state
        seg = st["segment"] if st["segment"] != "session" else "quest"
        return fn(self.current_obj(), seg, self.mode_key())

    def copy_summary(self) -> bool:
        try:
            text = self.summary()
            self.runner(["wl-copy"], text.encode("utf-8"))
            self.chip("Copied")
            return True
        except FileNotFoundError:
            self.chip("wl-copy missing", 3.0)
        except Exception:
            self.chip("Copy failed", 3.0)
        return False

    def png_path(self) -> Path:
        st = self.state
        obj = st.get("saved") or st["snap"]
        qid = (obj.get("id") if st.get("saved") else (obj.get("quest") or {}).get("id")) or "quest"
        qid = "".join(c for c in str(qid) if c.isalnum() or c in "-_.") or "quest"
        return self.pictures_dir / f"{qid}-{st['view']}.png"

    def save_png(self) -> bool:
        import cairo

        st = dict(self.state, menu=None, hover=None, chips={})
        st.pop("hint_h", None)
        try:
            render = self.render_fn
            if render is None:
                raise TypeError("no render function")
            probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
            h = int(render(probe, st, self.width, self.opacity, False) + 1)
            sc = 2
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.width * sc, h * sc)
            cr = cairo.Context(surf)
            cr.scale(sc, sc)
            render(cr, st, self.width, self.opacity, True)
            path = self.png_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            surf.write_to_png(str(path))
            data = path.read_bytes()
        except Exception:
            self.chip("PNG failed", 3.0)
            return False
        try:
            self.runner(["wl-copy", "--type", "image/png"], data)
            self.chip("Saved PNG")
        except FileNotFoundError:
            self.chip("Saved PNG (wl-copy missing)", 3.0)
        except Exception:
            self.chip("Saved PNG")
        return True
