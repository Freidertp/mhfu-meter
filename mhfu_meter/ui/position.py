from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeGuard

from .. import paths

DRAG_THRESHOLD = 4.0
STATE_VERSION = 1


def state_path(env: Mapping[str, str] | None = None) -> Path:
    return paths.state_dir(env) / "position.json"


def anchor_to_topleft(
    anchor: str, margin_x: float, margin_y: float, mon_w: float, mon_h: float, win_w: float, win_h: float
) -> tuple[int, int]:
    vert, _, horiz = str(anchor).partition("-")
    x = margin_x if horiz == "left" else mon_w - win_w - margin_x
    y = margin_y if vert == "top" else mon_h - win_h - margin_y
    return round(x), round(y)


def clamp(x: float, y: float, mon_w: float, mon_h: float, win_w: float, win_h: float) -> tuple[int, int]:
    mx = max(0, mon_w - win_w)
    my = max(0, mon_h - win_h)
    return int(min(max(x, 0), mx)), int(min(max(y, 0), my))


def exceeds_threshold(dx: float, dy: float, threshold: float = DRAG_THRESHOLD) -> bool:
    return dx * dx + dy * dy > threshold * threshold


class DragSession:
    def __init__(self, threshold: float = DRAG_THRESHOLD) -> None:
        self.threshold = threshold
        self.dragging = False

    def update(
        self, off_x: float, off_y: float, cur_x: float, cur_y: float, bounds: Sequence[float]
    ) -> tuple[int, int] | None:
        if not self.dragging:
            if not exceeds_threshold(off_x, off_y, self.threshold):
                return None
            self.dragging = True
        return clamp(cur_x + round(off_x), cur_y + round(off_y), bounds[0], bounds[1], bounds[2], bounds[3])

    def end(self) -> str:
        return "drag" if self.dragging else "click"


def _coordinate_ok(n: object) -> TypeGuard[int | float]:
    return isinstance(n, (int, float)) and not isinstance(n, bool) and n == n and abs(n) <= 1e6


def _valid_xy(v: object) -> tuple[int, int] | None:
    if not isinstance(v, dict):
        return None
    x, y = v.get("x"), v.get("y")
    if not _coordinate_ok(x) or not _coordinate_ok(y):
        return None
    return round(x), round(y)


def _read(path: str | Path) -> dict[str, tuple[int, int]]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    mons = data.get("monitors") if isinstance(data, dict) else None
    if not isinstance(mons, dict):
        return {}
    out: dict[str, tuple[int, int]] = {}
    for k, v in mons.items():
        xy = _valid_xy(v)
        if isinstance(k, str) and xy is not None:
            out[k] = xy
    return out


def _write(path: str | Path, mons: Mapping[str, tuple[int, int]]) -> None:
    path = Path(path)
    if not mons:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    data = {"version": STATE_VERSION, "monitors": {k: {"x": x, "y": y} for k, (x, y) in sorted(mons.items())}}
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def load_position(monitor: str | None, path: str | Path | None = None) -> tuple[int, int] | None:
    return _read(path or state_path()).get(monitor or "")


def save_position(monitor: str | None, x: float, y: float, path: str | Path | None = None) -> bool:
    path = path or state_path()
    mons = _read(path)
    mons[monitor or ""] = (round(x), round(y))
    try:
        _write(path, mons)
        return True
    except OSError:
        return False


def clear_position(monitor: str | None, path: str | Path | None = None) -> bool:
    path = path or state_path()
    mons = _read(path)
    mons.pop(monitor or "", None)
    try:
        _write(path, mons)
        return True
    except OSError:
        return False
