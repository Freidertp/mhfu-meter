import importlib
import pkgutil
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

from .. import fonts as _fonts

_fonts.register()

DEFAULT = "skada"

RGB = tuple


@dataclass
class Theme:
    name: str
    label: str
    description: str = ""

    width: int = 320
    zoom: float = 1.0

    font: str = "Inter, Noto Sans, Archivo Meter Condensed, DejaVu Sans, Liberation Sans, Sans"
    font_num: Optional[str] = None
    font_title: Optional[str] = None
    font_scale: float = 1.0
    weight: int = 400
    weight_bold: int = 700
    weight_title: Optional[int] = None
    tnum: bool = True
    text_condense: float = 1.0
    header_upper: bool = False
    header_spacing: float = 0.0
    header_size: float = 8.5
    header_alpha: float = 0.8
    title_upper: bool = False
    title_spacing: float = 0.0
    text_shadow: float = 0.0
    text_halo: float = 0.0
    shadow_color: RGB = (0.0, 0.0, 0.0)

    bg: RGB = (0.05, 0.06, 0.08)
    bg2: Optional[RGB] = None
    txt: RGB = (0.93, 0.94, 0.96)
    dim: RGB = (0.58, 0.62, 0.68)
    accent: RGB = (0.40, 0.72, 1.0)
    red: RGB = (0.93, 0.35, 0.36)
    amber: RGB = (0.95, 0.70, 0.22)
    green: RGB = (0.30, 0.82, 0.46)
    cyan: RGB = (0.35, 0.85, 0.85)
    ink: RGB = (1.0, 1.0, 1.0)
    local_edge: RGB = (1.0, 1.0, 1.0)
    local_icon: Optional[RGB] = None
    src_colors: dict = field(default_factory=lambda: {
        "h0": (0.29, 0.64, 1.0), "h1": (1.0, 0.62, 0.26), "h2": (0.37, 0.83, 0.55),
        "h3": (0.70, 0.55, 1.0), "poison": (0.78, 0.40, 0.84), "monster": (0.85, 0.36, 0.33),
        "remote": (0.80, 0.72, 0.45), "other": (0.55, 0.60, 0.66),
    })
    menu_bg: RGB = (0.09, 0.10, 0.13)
    menu_border_alpha: float = 0.22
    tip_bg: Optional[RGB] = None
    tip_alpha: float = 0.96
    tip_border: Optional[RGB] = None
    tip_border_alpha: float = 1.0
    tip_title: Optional[RGB] = None
    border: Optional[RGB] = None
    border_alpha: float = 0.0
    border_w: float = 1.0
    radius: float = 8.0
    dur_legend: str = "Bar = durability left"
    sep_alpha: float = 0.25

    pad: int = 8
    title_h: int = 24
    row_h: int = 20
    row_gap: int = 2
    hp_bar_h: int = 5
    icon: int = 14
    foot_h: int = 36
    compact_h: int = 30

    bar_track_alpha: float = 0.05
    bar_alpha: float = 0.45
    bar_alpha_local: float = 0.80
    bar_radius: float = 3.0
    local_edge_w: float = 2.5
    hover_alpha: float = 0.16
    chip_alpha: float = 0.2
    icon_mix: float = 0.65
    min_bar_w: float = 3.0
    row_text_size: float = 11.0
    title_size: float = 11.0
    monster_size: float = 12.0
    foot_size: float = 10.5
    cell_text_size: float = 10.5

    rank_inline: bool = False
    force_ranks: bool = False
    merge_cells: Optional[Callable] = None

    draw_hp_block: Optional[Callable] = None
    draw_menu_glyph: Optional[Callable] = None
    draw_panel: Optional[Callable] = None
    draw_titlebar: Optional[Callable] = None
    draw_bar: Optional[Callable] = None
    draw_hp_bar: Optional[Callable] = None
    draw_chip: Optional[Callable] = None
    draw_menu: Optional[Callable] = None
    draw_menu_hover: Optional[Callable] = None
    draw_footer_sep: Optional[Callable] = None
    draw_dur: Optional[Callable] = None

    @property
    def layout_width(self):
        return int(round(self.width / self.zoom))

    @property
    def col_scale(self):
        return max(1.0, self.cell_text_size * self.font_scale / 10.5)

    @property
    def icon_w(self):
        return self.icon + 4

    @property
    def outcome_colors(self):
        return {"clear": self.green, "fail": self.red, "ended": self.dim, "abandoned": self.dim,
                "partial": self.dim}

    @property
    def status_colors(self):
        return {"poison": self.src_colors["poison"], "ko": self.amber, "s1": (0.95, 0.85, 0.35),
                "s2": (0.50, 0.70, 1.0), "s4": (0.75, 0.60, 0.50)}

    @property
    def event_colors(self):
        s = self.status_colors
        return {"break": self.cyan, "stun": self.amber, "poison": s["poison"],
                "s1": s["s1"], "s2": s["s2"], "s4": s["s4"]}

    def variant(self, **kw):
        return replace(self, **kw)


_REGISTRY = {}


def _discover():
    if _REGISTRY:
        return
    for mod in pkgutil.iter_modules(__path__):
        try:
            m = importlib.import_module(f"{__name__}.{mod.name}")
        except Exception as e:
            import sys
            print(f"mhfu-meter: theme module {mod.name} failed to load ({e!r})", file=sys.stderr)
            continue
        t = getattr(m, "THEME", None)
        if isinstance(t, Theme):
            _REGISTRY[t.name] = t


def names():
    _discover()
    return sorted(_REGISTRY, key=lambda n: (n != DEFAULT, n))


def get(name=None):
    _discover()
    return _REGISTRY.get(name or DEFAULT) or _REGISTRY[DEFAULT]
