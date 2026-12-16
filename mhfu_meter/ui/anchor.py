from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .position import clamp

DEFAULT_MARGIN = 12
DEFAULT_REL = ("top-right", DEFAULT_MARGIN, DEFAULT_MARGIN)
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")


@dataclass(frozen=True)
class WindowState:
    visible: bool
    x: int
    y: int
    w: int
    h: int
    mon_x: int = 0
    mon_y: int = 0
    mon_w: int = 0
    mon_h: int = 0
    monitor: str = ""

    def local_rect(self) -> tuple[int, int, int, int]:
        return (self.x - self.mon_x, self.y - self.mon_y, self.w, self.h)


def should_show(boss_ok: object, window: WindowState | None, backend_ok: bool = True) -> bool:
    if not backend_ok:
        return bool(boss_ok)
    return bool(boss_ok) and window is not None and window.visible


def rel_to_xy(rel: tuple[str, float, float], win_w: float, win_h: float, pw: float, ph: float) -> tuple[int, int]:
    corner, dx, dy = rel
    vert, _, horiz = str(corner).partition("-")
    x = dx if horiz == "left" else win_w - pw - dx
    y = dy if vert == "top" else win_h - ph - dy
    return round(x), round(y)


def xy_to_rel(x: float, y: float, win_w: float, win_h: float, pw: float, ph: float) -> tuple[str, int, int]:
    right = x + pw / 2 > win_w / 2
    bottom = y + ph / 2 > win_h / 2
    corner = ("bottom" if bottom else "top") + "-" + ("right" if right else "left")
    dx = win_w - pw - x if right else x
    dy = win_h - ph - y if bottom else y
    return corner, round(dx), round(dy)


def to_margins(
    win_rect: Sequence[float], x: float, y: float, mon_w: float, mon_h: float, pw: float, ph: float
) -> tuple[int, int]:
    return clamp(win_rect[0] + x, win_rect[1] + y, mon_w, mon_h, pw, ph)


def place(
    rel: tuple[str, float, float] | None,
    win_rect: Sequence[float],
    mon_w: float,
    mon_h: float,
    pw: float,
    ph: float,
    pos: tuple[float, float] | None = None,
) -> tuple[tuple[int, int], tuple[int, int]]:
    ww, wh = win_rect[2], win_rect[3]
    x, y = pos if pos is not None else rel_to_xy(rel or DEFAULT_REL, ww, wh, pw, ph)
    x, y = clamp(x, y, ww, wh, pw, ph)
    return (x, y), to_margins(win_rect, x, y, mon_w, mon_h, pw, ph)
