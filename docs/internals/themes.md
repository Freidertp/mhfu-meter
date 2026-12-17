# Themes and fonts

How the panel's look is parameterized (themes) and how the bundled font is made available, for contributors who add or
change a theme. Users select a theme with `[ui] theme` (see [configuration.md](../configuration.md)).

## Theme system

A theme is a `Theme` dataclass instance (`mhfu_meter/ui/themes/__init__.py`) that parameterizes the shared painter
(`ui/paint.py`) and views (`ui/views.py`): size, fonts, palette, metrics and bar style. What scalar knobs cannot express
is done with optional hook callables (`draw_*`); each receives the `Painter` `p` (use `p.cr` for cairo, `p.draw` is
always true when a hook runs). A hook left as `None` falls back to the defaults in `paint.py` (`default_<name>`), which
reproduce the original look. Views and the painter read the active theme through the proxy `paint.K` (`K.row_h`,
`K.dim`, ...), never through constants.

### Registration and selection

Every module in `ui/themes/` that defines a module-level `THEME` (a `Theme`) is registered under `THEME.name` by
`themes._discover()` (`pkgutil.iter_modules`). A module that fails to import is reported on stderr and skipped, so a
broken theme cannot kill the meter. `themes.names()` lists them (default first), `themes.get(name)` returns one and
falls back to the default (`skada`) for unknown names. Select with `[ui] theme = "<name>"` in `config.toml`
(`ui/settings.py`; default `skada`) or `--theme` on the demo entry points. `Theme.variant(**changes)` returns a modified
copy (used for the `[ui] font` override).

Shipped themes (`themes.names()` lists the default first, then the rest alphabetically). `_shared.py` holds helpers used
by several themes and defines no theme.

| Name | Window (px) | Zoom | Description |
|---|---|---|---|
| `skada` | 345 | 1.15 | Default. WoW Skada (ElvUI): flat class-colour bars, black translucent window, 1 px borders |
| `card` | 380 | 1.1 | Light frosted card with pill rows and soft bars |
| `current` | 320 | 1.0 | The original dark translucent panel; all `Theme` defaults |
| `glass` | 380 | 1.13 | Smoked blue-black glass, soft gradient bars |
| `glassmin_a` | 380 | 1.13 | Square smoked glass, thin underline bars |
| `glassmin_b` | 380 | 1.13 | Square smoked glass, faint fill with a coloured underline, plain-text status |
| `glassmin_c` | 376 | 1.1 | Smoked navy glass, square, hairlines and thin underlines only |
| `hud` | 400 | 1.15 | High-contrast tactical HUD: black panel, sharp edges, monospace numbers |
| `hunter` | 400 | 1.15 | Dark stained wood with an aged-gold frame and parchment text |
| `minimal` | 360 | 1.07 | Flat near-black, hairlines, thin bars, typographic |

The v15 panel redesign (target tag, Enraged and Capture tags, mini status bars, title-bar link chip, compact HP bar)
added the palette fields `tag_red`, `tag_green`, `track`, `track_alpha`, `part_color` and the metric `compact_h`, which
every theme sets or inherits.

### Adding a theme

1. Create `mhfu_meter/ui/themes/<name>.py`, `from . import Theme` and `from ..paint import K, ...` for helpers
   (`round_rect`, `lerp`, `hp_color`).
2. Define `THEME = Theme(name="<name>", label="...", description="...", ...)` overriding only what differs from the
   defaults.
3. Add `draw_*` hooks only if scalars are not enough. Hooks get the `Painter`; do not import GTK or Qt.
4. Run the theme tests (`tests.integration.test_ui_themes`, `tests.integration.test_ui_skada`; the full sweep needs
   `MHFU_SLOW=1`, see [testing.md](testing.md)): every theme must render every mode and state without
   exceptions and must never ellipsize numbers or the title. Look at it with `tools/render_previews.py --themes <name>`
   (see [testing.md](testing.md#offscreen-preview-tools)).

Layout rules a theme must respect: the layout width (`width / zoom`) should stay at or above 300 so all columns fit;
`col_scale = max(1, cell_text_size * font_scale / 10.5)` widens table columns when the number font grows.

### `Theme` fields

| Group | Fields (defaults) |
|---|---|
| Size | `width` 320 (on-screen logical px), `zoom` 1.0 (the layout is painted at this zoom; `layout_width = width / zoom`; zoom also multiplies `[ui] scale`) |
| Typography | `font` (Pango-style comma-separated family list, with fallbacks), `font_num` (numbers, table cells), `font_title` (title bar, monster name), `font_scale`, `weight` 400, `weight_bold` 700, `weight_title`, `tnum` (tabular figures), `text_condense` (horizontal text scale; below 1 fakes a condensed face when none is installed), `header_upper`, `header_spacing`, `header_size` 8.5, `header_alpha` 0.8, `title_upper`, `title_spacing`, `text_shadow` and `text_halo` (alpha of a 1 px drop shadow or dark outline under all text), `shadow_color` |
| Palette | `bg`, `bg2` (bottom colour of a vertical gradient, `None` = flat), `txt`, `dim`, `accent`, `red`, `amber`, `green`, `cyan`, `ink` (tint for tracks, hover, zebra: white on dark themes, dark on light), `tag_red` (Enraged tag), `tag_green` (Capture, Broken tags), `track`, `track_alpha` (bar track colour and alpha, used by the status mini bars), `part_color` (Parts bars, `None` = `accent`; Skada ochre), `local_edge`, `local_icon`, `src_colors` (per source: `h0`..`h3`, `poison`, `monster`, `remote`, `other`) |
| Menus and tooltip | `menu_bg`, `menu_border_alpha`, `tip_bg` (`None` = `menu_bg`), `tip_alpha`, `tip_border` (`None` = `ink` at `menu_border_alpha`), `tip_border_alpha`, `tip_title` (`None` = `accent`) |
| Frame | `border`, `border_alpha`, `border_w`, `radius`, `sep_alpha` (title separator), `dur_legend` (Parts footer text naming the durability mark the theme draws) |
| Metrics (layout px, before zoom) | `pad` 8, `title_h` 24, `row_h` 20, `row_gap` 2, `hp_bar_h` 5 (3 or less draws the compact line bar under the text), `icon` 14, `foot_h` 36, `compact_h` 30 |
| Bars | `bar_track_alpha`, `bar_alpha`, `bar_alpha_local`, `bar_radius`, `local_edge_w`, `hover_alpha`, `chip_alpha`, `icon_mix` (non-local icons: player colour mixed this much toward `ink`), `min_bar_w` (smallest visible fill for a non-zero value) |
| Text sizes | `row_text_size` 11, `title_size` 11, `monster_size` 12, `foot_size` 10.5 (second footer line is 0.5 smaller), `cell_text_size` 10.5 |
| Row layout | `rank_inline` ("1. Name" as one label after the icon), `force_ranks` (show ranks whatever `[ui] rank_numbers` says), `merge_cells(titles, cells) -> str or None` (folds the number columns into one string per row, so no column titles are drawn) |
| Hooks | `draw_hp_block(p, m, y, bars) -> height` (whole monster HP block), `draw_menu_glyph(p, cx, cy, color, alpha)`, `draw_panel(p, w, h, opacity)`, `draw_titlebar(p, w, title_h)`, `draw_bar(p, x, y, w, h, frac, color, local, hover, has_bar)`, `draw_hp_bar(p, x, y, w, h, pct, color, dead)`, `draw_chip(p, x, y, w, h, color)` (background only), `draw_menu(p, x, y, w, h)`, `draw_menu_hover(p, x, y, w, h)`, `draw_footer_sep(p, x, y, w)`, `draw_dur(p, x, y, w, h, frac)` (Parts durability) |

Derived properties: `outcome_colors` (clear green, fail red, ended/abandoned/partial dim), `status_colors` (poison, ko,
s1, s2, s4), `event_colors` (break, stun, poison, s1, s2, s4).

## The default theme: Skada

`skada` imitates the WoW Skada damage meter with the ElvUI skin: flat class-coloured bars on a grey track in a black
translucent window. Metrics follow a real Skada profile.

| Element | Value |
|---|---|
| Window width | 345 px on screen, `zoom` 1.15, so the layout width is 300 |
| Bar height | 21 px (`row_h`, and `hp_bar_h` for the monster bar), `row_gap` 1, `pad` 3 |
| Bar texture | flat, no rounding (`bar_radius` 0), minimum fill 2 px |
| Bar alpha | 0.85 (local and others alike, `local_edge_w` 0) |
| Bar background (track) | grey (0.3, 0.3, 0.3) at alpha 0.6 |
| Window | black at alpha 0.5 at the default panel opacity 0.85 (scales with opacity), 1 px black border, square corners, no shadows |
| Title bar | 19 px, black at alpha 0.71 (scales with opacity), 1 px black border; `sep_alpha` 0 |
| Compact mode | `compact_h` 26, no title bar (one plain window); the HP bar with name, %, target tag, your damage and DPS |
| Hover | white tint at alpha 0.14 on a bar |
| Chips and tags | chips: tinted background at alpha 0.18; tags: solid `tag_red` / `tag_green` fill or an outline |
| Tooltip | black at alpha 0.85, black 1 px border; menu background (0.07, 0.07, 0.07) at 0.97 with a 1 px black outline |
| Source colours | h0 green, h1 blue, h2 orange, h3 purple, poison violet, monster tan, remote teal, other grey |
| Accent / text | accent gold (1.0, 0.82, 0.0); text white; dim (0.78, 0.78, 0.78) |
| Typography | weight 600 for regular, bold and title; sizes 13 (rows, cells, title, monster), header 11, footer 11.5; no tabular figures; ranks inline ("1. Name", always shown) |
| Number format | one merged cell: `1,323 (1.9, 91.9%)` = amount, then (rate, percent); in attack/part drill-downs `535 (72.5%, 9 hits)`; Total row `1,679 (5.6)`. Tables without a `%` column keep their own columns (`merge_cells` returns `None`) |
| Monster HP block | one bar: name left, `482 / 1,679 (28.7%)` right (`Dead` for a dead monster); thin ticks mark the capture threshold (green, alpha 0.9) and the limp threshold (white, 0.45); an info line below holds the target tag (eye and name), a red "Enraged m:ss" tag, a green "Capture" tag, "Poison" text and the area, then the mini status bars, three per row |
| Durability (Parts) | 3 px line under the row text |
| Menu glyph | flat gear icon (ring with eight teeth) |

Fonts: the theme asks for the bundled condensed family first and lists free families after it; when the first family is
not installed the fallback face is squeezed horizontally (`text_condense` below 1) to look condensed.
`[ui] font = "<family>"` puts another installed family first for every theme.

## Fonts

`mhfu_meter/ui/fonts.py` makes the families in `mhfu_meter/assets/fonts` resolve without a system install.
`themes/__init__.py` calls `fonts.register()` at import, before the first text layout exists.

| Platform | Mechanism |
|---|---|
| Linux | The folder is added to the process' fontconfig (`FcConfigAppFontAddDir` via ctypes on `libfontconfig`) |
| Windows | Each file is added with `gdi32.AddFontResourceExW(path, FR_PRIVATE)`: process-private, no admin rights, nothing installed system-wide |

Details: `fonts.FONT_DIR` is `mhfu_meter/assets/fonts` (inside `sys._MEIPASS` in a PyInstaller build); `font_files()`
returns the sorted `.ttf`/`.otf`/`.ttc` files; `register()` runs once per process and returns whether anything was
registered. Failure is silent by design: every theme keeps free fallback families in its font list, and every theme
lists the bundled "Archivo Meter Condensed" before wide generic fallbacks (DejaVu Sans, Sans) so numbers are never
ellipsized on systems without Adwaita Sans, Inter or Noto Sans. `textengine.has_family(name)` checks that a family
resolves, bundled fonts included, for both Pango and Qt.

The bundled font is **Archivo Meter Condensed** (SemiBold and Bold static instances of the open font Archivo, SIL Open
Font License 1.1, renamed to mark them as modified versions; see `mhfu_meter/assets/fonts/README.md` and `OFL.txt`). The
static instances are regenerated from the upstream variable font with
`python3 tools/make_fonts.py "Archivo[wdth,wght].ttf"` (needs fontTools). New fonts are added by dropping files into
`mhfu_meter/assets/fonts` and naming the family first in a theme's `font` list. The packaged Windows build must include
the folder (`packaging/windows/mhfu-meter.spec`).
