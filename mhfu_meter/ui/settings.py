from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import paths

ICON_STYLES = ("tint", "original", "vector")
FOOD_STYLES = ("list", "a", "b", "c")
ANCHORS = ("top-left", "top-right", "bottom-left", "bottom-right")
CONFIG_PATH = paths.config_file()


@dataclass
class UiSettings:
    anchor: str = "top-right"
    margin_x: int = 24
    margin_y: int = 64
    width: int = 320
    opacity: float = 0.85
    scale: float = 1.0
    monitor: str = ""
    click_through: bool = False
    icon_style: str = "tint"
    numbers: str = "full"
    rank_numbers: bool = False
    theme: str = "skada"
    food_style: str = "a"
    drill_cols: str = "short"
    status_inline: bool = False
    show_total: bool = False
    font: str = ""


def _num(v: object, lo: float, hi: float, default: Any, cast: Callable[[float], Any]) -> Any:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return cast(min(max(v, lo), hi))


def load(path: str | Path = CONFIG_PATH, theme: str | None = None) -> UiSettings:
    s = UiSettings(theme=theme or "skada")
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return apply_theme(s, False)
    icons = raw.get("icons")
    if isinstance(icons, dict) and icons.get("style") in ICON_STYLES:
        s.icon_style = icons["style"]
    table = raw.get("ui", {})
    if not isinstance(table, dict):
        return apply_theme(s, False)
    if table.get("anchor") in ANCHORS:
        s.anchor = table["anchor"]
    s.margin_x = _num(table.get("margin_x"), 0, 4000, s.margin_x, int)
    s.margin_y = _num(table.get("margin_y"), 0, 4000, s.margin_y, int)
    s.width = _num(table.get("width"), 200, 1200, s.width, int)
    s.opacity = _num(table.get("opacity"), 0.1, 1.0, s.opacity, float)
    s.scale = _num(table.get("scale"), 0.5, 4.0, s.scale, float)
    if isinstance(table.get("monitor"), str):
        s.monitor = table["monitor"].strip()
    if isinstance(table.get("click_through"), bool):
        s.click_through = table["click_through"]
    if table.get("numbers") in ("full", "short"):
        s.numbers = table["numbers"]
    if isinstance(table.get("rank_numbers"), bool):
        s.rank_numbers = table["rank_numbers"]
    if isinstance(table.get("font"), str):
        s.font = table["font"].strip()
    if table.get("drill_cols") in ("full", "short"):
        s.drill_cols = table["drill_cols"]
    if isinstance(table.get("status_inline"), bool):
        s.status_inline = table["status_inline"]
    if isinstance(table.get("show_total"), bool):
        s.show_total = table["show_total"]
    if table.get("food_style") in FOOD_STYLES:
        s.food_style = table["food_style"]
    if isinstance(table.get("theme"), str) and not theme:
        s.theme = table["theme"].strip()
    return apply_theme(s, "width" in table)


def apply_theme(s: UiSettings, width_set: bool) -> UiSettings:
    from . import themes

    t = themes.get(s.theme)
    s.theme = t.name
    if not width_set:
        s.width = t.layout_width
    s.scale = s.scale * t.zoom
    return s
