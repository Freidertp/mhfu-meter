import json
import os
from pathlib import Path

from .. import paths

DRAG_THRESHOLD = 4.0
STATE_VERSION = 1


def state_path(env=None) -> Path:
    return paths.state_dir(env) / "position.json"


def anchor_to_topleft(anchor, margin_x, margin_y, mon_w, mon_h, win_w, win_h):
    vert, _, horiz = str(anchor).partition("-")
    x = margin_x if horiz == "left" else mon_w - win_w - margin_x
    y = margin_y if vert == "top" else mon_h - win_h - margin_y
    return int(round(x)), int(round(y))


def clamp(x, y, mon_w, mon_h, win_w, win_h):
    mx = max(0, mon_w - win_w)
    my = max(0, mon_h - win_h)
    return int(min(max(x, 0), mx)), int(min(max(y, 0), my))


def exceeds_threshold(dx, dy, threshold=DRAG_THRESHOLD) -> bool:
    return dx * dx + dy * dy > threshold * threshold


class DragSession:

    def __init__(self, threshold=DRAG_THRESHOLD):
        self.threshold = threshold
        self.dragging = False

    def update(self, off_x, off_y, cur_x, cur_y, bounds):
        if not self.dragging:
            if not exceeds_threshold(off_x, off_y, self.threshold):
                return None
            self.dragging = True
        return clamp(cur_x + round(off_x), cur_y + round(off_y), *bounds)

    def end(self) -> str:
        return "drag" if self.dragging else "click"


def _valid_xy(v):
    if not isinstance(v, dict):
        return None
    x, y = v.get("x"), v.get("y")
    if any(isinstance(n, bool) or not isinstance(n, (int, float)) or n != n or abs(n) > 1e6
           for n in (x, y)):
        return None
    return int(round(x)), int(round(y))


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    mons = data.get("monitors") if isinstance(data, dict) else None
    if not isinstance(mons, dict):
        return {}
    out = {}
    for k, v in mons.items():
        xy = _valid_xy(v)
        if isinstance(k, str) and xy is not None:
            out[k] = xy
    return out


def _write(path, mons):
    path = Path(path)
    if not mons:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    data = {"version": STATE_VERSION,
            "monitors": {k: {"x": x, "y": y} for k, (x, y) in sorted(mons.items())}}
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def load_position(monitor, path=None):
    return _read(path or state_path()).get(monitor or "")


def save_position(monitor, x, y, path=None) -> bool:
    path = path or state_path()
    mons = _read(path)
    mons[monitor or ""] = (int(round(x)), int(round(y)))
    try:
        _write(path, mons)
        return True
    except OSError:
        return False


def clear_position(monitor, path=None) -> bool:
    path = path or state_path()
    mons = _read(path)
    mons.pop(monitor or "", None)
    try:
        _write(path, mons)
        return True
    except OSError:
        return False
