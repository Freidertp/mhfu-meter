# UI architecture

How the panel is built, for contributors: one panel painted with cairo into an image, two thin hosts that put the
image on screen (GTK4 with layer-shell on Linux/Wayland, Qt/PySide6 on Windows and on Linux under X11/XWayland), and a
plain-text fallback. Everything above the host is shared and toolkit-free. Choosing a host as a user is covered in
[cross-platform.md](../cross-platform.md).

```
engine snapshot ──► core.MeterCore ──► frame.render ──► views.* ──► paint.Painter ──► textengine (Pango | Qt)
                        ▲  state (uistate)                  themes (K)            │
 host input ────────────┘  hit_test / Controller                     cairo ImageSurface ──► host window
```

## Modules

| Module | Role | Toolkit imports |
|---|---|---|
| `ui/core.py` `MeterCore` | Host-independent logic: UI state, snapshot refresh, auto-mode visibility, measuring, input mapping | none |
| `ui/frame.py` | `render(cr, state, width, opacity, draw)`: snapshot to painted panel; `sanitize()`; `game_monitor_name()` | none |
| `ui/views.py` | Chrome (title bar, chips row for saved quests, dropdowns, footer) and one painter per mode | none |
| `ui/compact.py` | Compact mode: the whole panel as one monster HP bar line | none |
| `ui/uistate.py` | State dict, prefs (`ui.json`), hit-testing, `Controller` (actions, History, copy/PNG) | none |
| `ui/paint.py` | `Painter` (text, rows, bars, chips, tags, regions, tips), `K` (active theme proxy), formatting helpers | none |
| `ui/textengine.py` | Text backends: Pango (Linux default) or Qt (Windows) | PyGObject or PySide6, lazily |
| `ui/tooltip.py` | Floating tooltip layout/painting; `TipPopup` (GTK layer surface) | GTK only in `TipPopup` |
| `ui/themes/` | `Theme` dataclass + one module per theme (see `themes.md`) | none |
| `ui/icons.py` | Vector weapon icons, optional ISO sprites | none |
| `ui/food.py`, `views.view_food` | Food (Felyne Kitchen) layouts | none |
| `ui/settings.py` | `[ui]` config section (`UiSettings`) | none |
| `ui/position.py`, `ui/anchor.py` | Pure placement geometry and `position.json` | none |
| `ui/hypr.py` | Hyprland window/monitor queries | none (sockets, `hyprctl`) |
| `textui.py` | Plain-text renderer for `python3 -m mhfu_meter text` (no panel) | none |
| `ui/app.py` | GTK4 + gtk4-layer-shell host | GTK4 |
| `ui/qt_app.py`, `ui/win_overlay.py` | Qt host, Win32 window styles | PySide6, ctypes |

`MeterCore` is the host contract. A host owns the window and calls `tick_visibility()` (auto mode only), `refresh()`
(returns the panel height in layout px), `click/hover/leave/scroll` with coordinates in layout px (window pixels divided
by `[ui] scale`), and paints with `frame.render(cr, core.state, cfg.width, cfg.opacity)` using `core.hfloat` as the
height hint. Hosts refresh every 200 ms. A bad snapshot never reaches the painter: `sanitize()` coerces it, and
`refresh()` keeps the last good snapshot if one cannot be painted; `relayout()` keeps the old height if measuring fails.

Host selection (`pick_host` in `mhfu_meter/__main__.py`) and its fallback order are described in
[cross-platform.md](../cross-platform.md). Both hosts have a `--demo` entry point
(`python3 -m mhfu_meter.ui.app --demo`, `python3 -m mhfu_meter.ui.qt_app --demo`) that runs `DemoEngine` synthetic data
with `--view`, `--status`, `--theme`, `--anchor`, `--monitor`, `--compact`, `--seconds`, `--skip`; the Qt one also takes
`--text pango|qt` and `--tray`.

## UI state machine

`uistate.new_state(snap, cfg, prefs)` builds the dict the painter reads. Important keys:

| Key | Meaning |
|---|---|
| `view` | Current mode, one of `MODES`: damage, attacks ("My attacks"), parts, taken, carts, ko ("Stun"), status, activity, areas, timeline, hits, compare, history, food |
| `segment` | `quest` or `session`; `NO_SEGMENT_MODES` (hits, history, food) ignore it |
| `drill` | Drill-down target tuple (for example `("attacks", source)`), or `None`; right-click goes back |
| `menu` | `None`, `"mode"`, `"seg"` or `"main"` dropdown |
| `saved` | A saved quest record opened from History (views then render it instead of the live snapshot) |
| `compact` | One-line mode, the monster HP bar with your numbers (right-click toggles it) |
| `hover`, `confirm` | Hovered action; an armed destructive action (see below) |
| `regions`, `menu_regions`, `tips`, `tip_rows` | Filled by the painter while rendering (see hit-testing) |
| `numbers`, `rank_numbers`, `locked` | Persistent preferences |
| `drill_cols`, `status_inline`, `show_total`, `food_style`, `font`, `theme` | From `[ui]` (undecided layouts stay switchable) |

Persistent prefs (`mode`, `segment`, `numbers`, `rank_numbers`, `locked`) live in `ui.json` in the state directory
(`load_prefs` keeps only valid keys; `save_prefs` writes atomically). Position is a separate file (see Placement).

Actions are tuples applied by `Controller.apply`: `set_mode`, `set_seg`, `drill`, `back`,
`mode_menu/seg_menu/main_menu`, `close_menu`, `toggle_compact`, `cycle_compare`, `open_saved`, `open_session`, `delete`,
`pin`, `hist_page`, `food_more`, `menu_item` (copy, png, lock, compact, numbers, ranks, clear), `reset_pos` and
`update`. The gear menu lists, in order: Copy summary, Save PNG, Lock/Unlock position, Compact mode, Numbers (1,234 or
1.2k), Rank numbers (on/off), Clear history (two-click) and, when known, the version. Actions that need the host return
side effects through `Controller.effects` (`"reset_pos"`, `"update"`; the host clears the list).

Click mapping (`hit_test`): middle button always `reset_pos`; with a menu open, left picks the item under the pointer
and anything else closes the menu; in compact mode only right-click acts (toggle); right-click on the title bar toggles
compact, elsewhere it is "back"; left click uses the region under the pointer.

Destructive actions (delete a saved quest, "clear all") use a two-click confirmation: the first click arms the action
for 5 s (`CONFIRM_S`) and the UI shows the question; the identical second click runs it; a click on a different action
(or on nothing) cancels it and is swallowed. Transient notices ("Copied", "Saved PNG") live 1.5 s and replace the
segment selector in the title bar.

Copy summary uses `wl-copy` on Linux; the Qt host injects a runner that uses the Qt clipboard instead
(`clipboard_runner`). PNG export renders at 2x into `Pictures/mhfu-meter/<quest>-<view>.png` and also puts the image on
the clipboard.

## Auto mode (visibility)

`MeterCore.tick_visibility` drives show/hide from `mhfu_meter/visibility.py` (`Visibility`, which says whether to show
and which `mode` is showing: `live`, `history`, `food` or `None`). It is the only show/hide rule: the panel is shown
while a quest with a large monster runs, lingers after it, then optionally shows the quest log in the village, and shows
the Food view while the kitchen's Order Food menu is open. `enter_vis_mode` swaps the view on each change:

- food: remember the previous view (`pre_food`), show Food; when it closes restore the previous view.
- history: remember the live view (`live_view`) and show History; the log is re-fetched immediately.
- live (coming back from history): restore `live_view`.

History is refetched at most every 6 s (`HISTORY_TTL_S`, 30 rows). The hidden panel does no layout or drawing work. In
the Qt host a tray "Show meter now" item (`force_show`) overrides auto mode.

## Views

Every `view_*(p, st, cx, y)` returns the new y. `Ctx` is the per-render view of the data (live snapshot or saved record,
quest or session segment) with an analysis cache keyed on the data version, so a 5 Hz tick without new data costs
nothing. `views.py` also draws the chrome: the title bar, the in-panel dropdowns, and the footer.

Title bar: mode menu, segment selector (or a notice for 1.5 s), then at the right Carts, elapsed time, "best m:ss"
(`_best_text`, the quest time of your best clear of this monster), the link chip and the gear menu. The chip shows
only when a link is configured and the panel shows a live quest: one green square per partner merged in the last seconds
(at most three), or "Link lost" in amber. The states and hover texts are listed in
[link.md](../link.md#3-what-you-see-in-the-game); the `link` snapshot dict (`Engine.link_info`) is in
[engine-and-analysis.md](engine-and-analysis.md). A
quest that has ended shows the outcome word in the title when the end-of-quest summary is not shown. During a live quest
there is no chips row. Saved quests keep it (status chips, quest outcome, partial-record marks); "Update X.Y.Z" is a
chip too.

| Mode | Content |
|---|---|
| Damage | One bar per source, damage, %, DPS; hover tooltip with hit statistics; optional Total row (`show_total`, otherwise the total is in the title tooltip). Only hunters and Felyne are ranked; Monster, Poison and the rest follow below, dimmed and unnumbered (`analysis.hunters_first`). Poison is violet in Skada |
| Damage, quest ended | End-of-quest summary (status `ended`): banner ("Quest clear 0:43"), info line with the targets, carts and the comparison with your best ("New best - 0:03 faster", "0:12 slower than best 0:46"; `best_delta_excluding` leaves out the run that just finished), Total row, highlights line |
| Attacks (drill from Damage) | Per-attack rows of one source; gunners get one row per loaded ammo (columns Dmg % Hits Avg, or Dmg % only with `drill_cols = "short"`, the rest in the tooltip); status buildup caused by the ammo is a dim trailing label (`status_inline`) or tooltip only |
| Parts | Bars in theme `part_color` (ochre in Skada), a green "Broken x2" tag, a dark "70 / 100" tag and a durability mark (theme `draw_dur`; Skada: 3 px line); drill to who broke it |
| Taken, Carts | Damage taken per hunter and faints; drill-downs list the events (time, monster, change, HP after) |
| Stun, Status | Stun buildup and procs; status buildup/procs and ACTIVE |
| Activity, Areas | Active share and weapon-out time; time per area |
| Timeline | Square graph boxes. HP line on a 100% / 50% / 0% axis with event shapes (diamond break, square stun, circle status) and a legend of the kinds present, cumulative damage per hunter (hunters only, with totals), hit ticks along the bottom, enrage summary |
| Hits | The last hits (`HITS_ROWS`) with raw/damage values |
| Compare | The local hunter against another player, side by side (needs two players; click cycles the opponent, `compare_with`) |
| History | Saved quests, 8 per page (`HISTORY_ROWS`), pin/delete, wheel scrolling, trend sparkline for the current target species. A row has the duration at the right, an outcome-coloured left edge, the date on line 2, carts in red and no hunter name; the fastest clear per monster carries a gold "Best" (`history.best_clear_ids`, `history_word`) |
| Food | Felyne Kitchen: chefs, best meals, ingredient pairs; layouts below |

Live-only elements: the monster HP block under the title. Drill-downs during a quest keep the HP bar and info line
(without the status bars). The block is a bar with the name, `cur / max (pct%)` or "Dead", then an info line
(`Painter.info_cluster`):

- Target tag first (`target_tag`, `target_of`): an eye and the target's name, filled with the class colour when the
  monster targets you, an outline for a partner or a Felyne.
- A single red "Enraged m:ss" tag, a green "Capture" tag (theme `tag_red`, `tag_green`; `Painter.tag`), "Poison" as
  text.
- Status bars (`Painter.status_bars`): mini bars, three per row, labelled "51 / 80" or, when triggered, "Stunned" etc.

When no quest is running, `STATUS_TEXT` gives the message for `no_emulator`, `no_game` and `unsupported`; in the village
(`status == "village"`, Damage view, no drill-down) `frame._idle_view` shows the last saved result or a waiting message.

Compact mode (`ui/compact.py`): the line is the monster HP bar with the name, %, target tag, your damage and DPS. The
numbers come from the same `damage_table` as the Damage view, so they always match. Themes with line HP bars (`hp_bar_h`
<= 3) draw the bar as a line under the text.

Food layouts, chosen by `[ui] food_style`: `list` (full list in `views.py`), `a` Top picks (default: chefs in the title,
best meals as underlined rows, the rest behind "N more"), `b` Effect first (one block per effect with a large coloured
value), `c` Table (aligned columns, penalties folded into short "Avoid" lines). All show one ingredient pair per row
with a `+N` tag for the other ingredients that work the same; full names and chef skill odds appear in the hover
tooltip. One hue per stat (attack warm orange, health, stamina, defense, elemental resistances).

## Painting pipeline

1. `frame.render` activates the state's theme (`paint.use`), puts the `[ui] font` family first with the theme's list
   as fallback, builds a `Painter(cr, width, opacity, draw)`, and runs a **measuring pass** (`draw=False`) first so the
   background can be sized (`state["hint_h"]`); then the real pass runs. The measuring pass also fills the hit-test
   regions.
2. Views call painter primitives (`text`, `row`, `header`, `chip`, `tag`, `eye`, `border`, `kv`, `hp_block`, `tip`,
   ...). Rows take a spec: label, local flag, colour, fraction, number cells, weapon key, rank, sub-label, click action,
   bar, dim.
3. Themes parameterize the painter through scalar fields and optional `draw_*` hooks (`Painter.call("draw_bar", ...)`
   only runs while drawing). `paint.K` is a proxy to the active theme; views read `K.<field>`, never constants.
4. Row heights and column positions are fixed, so nothing shifts when numbers change. Numbers are never ellipsized
   (`Painter.clipped` records anything that was cut; tests assert numbers are not in it). Local-player names are bold.
5. The host blits the surface: GTK draws it in a `DrawingArea` draw function; Qt wraps `surface.get_data()` in a
   `QImage` (`Format_ARGB32_Premultiplied`, zero copy) and paints it with `CompositionMode_Source`.

Layout coordinates are "layout px". The on-screen size is `layout * [ui] scale`, where the theme zoom multiplies the
scale (`settings.apply_theme`); the configured width is the layout width unless `[ui] width` was set explicitly.

## Text engine

All text goes through `textengine`, so nothing in the painter imports GTK. Pick with `textengine.get()`: environment
`MHFU_TEXT=pango|qt` wins, else Pango when PyGObject is importable, else Qt. Reasons: pycairo ships wheels for every OS,
Pango does not on Windows, so there Qt draws the text straight into the cairo surface's pixel buffer (a `QImage` over
`surface.get_data()`, a `QPainter` with the cairo context's matrix and clip).

Shared interface used by `Painter`:

```
eng.layout(cr, text, family, weight, px, tnum, spacing, width=None, align=None) -> layout
layout.size() -> (w, h)  in user units;   layout.is_ellipsized()
layout.show(cr)                   fill at the current point with cr's solid source
layout.halo(cr, rgba, line_w)     stroke glyph outlines (dark text halo)
```

`family` is a comma-separated list, `px` an absolute size, `width` the box for end-ellipsizing, `align` `"r"`/`"c"`
inside it. The Qt backend needs a `QGuiApplication` (`ensure_qt_app()` creates one for tests and PNG export). It caches
`QFont`/metrics per key. Text metrics differ slightly between backends, so tests compare panel height parity (see
`testing.md`). `textengine.has_family(name)` checks that a family resolves, bundled fonts included.

## Tooltip

The painter registers hover tips (`Painter.tip(action, title, note, rows)`): `state["tips"][action]` is `(title, note)`
and `state["tip_rows"][action]` the aligned label/value rows. `tooltip.content(state, action)` returns
`(title, rows, note)`; `layout`, `paint_tip` and `place` (next to the pointer, flipping to the other side to stay inside
the bounds) are theme driven (`tip_bg`, `tip_alpha`, `tip_border`, `tip_title`). Column titles carry their explanation
in tooltips instead of a fixed legend.

- GTK: `TipPopup` is a second small layer-shell surface that follows the cursor, so it is never clipped by the panel;
  it has no input region and no keyboard focus. If layer-shell is unusable, `state["tip_inpanel"]` is set and
  `tooltip.draw_inpanel` paints it inside the panel, clamped.
- Qt: `TipWindow`, a second input-transparent, never-activating window next to the pointer.
- With `click_through` there is no tooltip.

## Input and hit-testing

The painter records `(x0, y0, x1, y1, action)` regions while rendering; with a menu open `menu_regions` take over
(`region_at`). Later regions win (searched in reverse). Hosts:

| | GTK (`app.py`) | Qt (`qt_app.py`) |
|---|---|---|
| Left press/drag | `GestureDrag`; a click if the pointer moved less than 4 px (`DRAG_THRESHOLD`), delivered at release | press records position, release decides click or drag |
| Right / middle | `GestureClick` buttons 3 and 2 | mouse events |
| Wheel | `EventControllerScroll` (vertical) | `wheelEvent`; `wheel_dy` converts Qt's +120 per notch up to GTK's +1 per notch down |
| Hover | `EventControllerMotion` | mouse tracking |
| Click-through | Empty surface input region | `WindowTransparentForInput` |
| Locked | Dragging is disabled when `locked` | same |

## Placement and anchoring

Configuration: `[ui] anchor` (`top-left` ... `bottom-right`), `margin_x`, `margin_y`, `monitor`. Everything in
`position.py` is in logical pixels and independent of fractional scaling.

- **Monitor choice.** `[ui] monitor` if set; otherwise the monitor showing the PPSSPP window; otherwise the
  first/primary monitor. If the game is not found yet the host retries every 3 s, moves once when it sees the game, then
  stays put. GTK uses `frame.game_monitor_name()` (`hyprctl clients/monitors -j`, window class `PPSSPPSDL`). Qt on Linux
  does the same; on Windows it asks `mem_win.ppsspp_window_rect()` (a handle-free lookup of the `PPSSPPWnd` window) and
  `screen_for_rect` picks the screen containing the window's centre (Qt keeps a screen's top-left in native pixels and
  scales its size, Win32 rects are native pixels, so a screen spans `x .. x + w * dpr`).
- **Dragging.** `DragSession` decides click vs drag and applies `margin = clamp(margin + round(offset))` to the
  margins currently applied. GTK's `GestureDrag` offset is measured in the surface's current coordinates, so the rule
  works from the *committed* position (a margin only takes effect with the next surface commit; basing updates on the
  requested one would move twice and jitter). The host forces a frame after a margin change so it is committed
  (after-paint hook). `clamp` keeps the whole panel on the monitor (a panel larger than the monitor pins to 0). Bottom
  anchors grow upwards, so the panel is re-anchored and re-clamped when its height changes.
- **Saved position.** `position.json` in the state directory:
  `{"version": 1, "monitors": {"DP-1": {"x": 10, "y": 40}}}`, margins from the monitor's top-left, written atomically,
  corrupt files tolerated. It is separate from `config.toml`, which the meter never writes. The Qt host keys its entries
  `qt:<screen name>` so it can share the file with the GTK host. Middle-click clears the entry (`reset_pos`).
- **Window-relative anchoring (not wired).** `anchor.py` holds backend-neutral geometry for anchoring the panel to the
  emulator window: `WindowState`, `should_show` (boss logic AND window visible), `rel_to_xy`/`xy_to_rel` (corner +
  offset relative to the window), `to_margins`, `place`. `hypr.py` implements the Hyprland side (`GameState`, `Watcher`
  on the event socket with debounced refresh, polling fallback at about 4 Hz, `overlay_visible`, `to_window_state`).
  Neither is used by the running meter: the meter does not follow the game window and does not hide when it is
  minimised; it only chooses the monitor. They are tested with real `hyprctl` JSON fixtures and are the base for a
  future window-following mode.

## GTK host (Linux, Wayland)

- `gtk4-layer-shell` must be linked before libwayland-client: `app.py` loads it with `ctypes` before anything imports
  `gi`.
- Layer `OVERLAY`, namespace `mhfu-meter`, keyboard mode `NONE`, exclusive zone 0, anchored TOP|LEFT with margins once
  the panel was moved or a position was saved, else the configured anchor and margins.
- Without layer-shell support it falls back to a plain window (no placement, no popup tooltip).
- `style.css` makes the window and its children transparent with no shadow or border.
- `run_overlay(engine, vis=...)` holds the application while hidden in auto mode. `Gtk.Application` ids:
  `org.mhfu.meter`, `org.mhfu.meter.demo`.
- GNOME/Mutter has no layer-shell, so the GTK host cannot draw the panel there; use the Qt host (see
  `../cross-platform.md`).

## Qt host (Windows, and Linux X11/XWayland)

- `_prepare_platform()`: on Linux Qt's native Wayland backend cannot place or stack windows, so the host uses XWayland
  (`xcb`) whenever an X display exists, also over a session-wide `wayland;xcb` preference. `MHFU_QT_PLATFORM` forces a
  platform; an explicit non-Wayland `QT_QPA_PLATFORM` (`offscreen`, `xcb`) is kept. Must run before the `QApplication`
  is created.
- Window flags: `FramelessWindowHint | WindowStaysOnTopHint | Tool | WindowDoesNotAcceptFocus`,
  `WA_TranslucentBackground`, `WA_ShowWithoutActivating`, `WA_NoSystemBackground`. Under `xcb` also
  `X11BypassWindowManagerHint` (override-redirect: never tiled, focused or decorated).
- Windows (`win_overlay.py`, ctypes, a no-op elsewhere): `no_activate` adds `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` so
  clicks never take focus from the game and the panel stays out of Alt-Tab and the taskbar; `topmost` re-asserts
  `HWND_TOPMOST` without activating, every 2 s (`TOPMOST_EVERY_MS`), because a borderless-fullscreen PPSSPP that gets
  activated can end up above the panel.
- Tray icon (auto mode, or `--tray`): bar-chart glyph drawn at runtime, tooltip with version and engine status, items
  Install update (packaged build only), Show meter now, Quit. The "Update X.Y.Z" chip and tray item appear once a
  build is downloaded, never mid-quest; installing asks "Install update X.Y.Z (build N)?".
- A lock file in the state directory keeps a second copy from starting (packaged Windows app, `single=True`).
- Not yet: following the PPSSPP window (see placement above).

## Icons

`icons.draw_weapon(cr, key, x, y, size, rgb, alpha)` draws a weapon-class icon and never raises. Two sources:

- **Vector** (always available, original art): silhouettes drawn with cairo paths on a 16x16 grid and scaled to the
  square; a part in front of another cuts a thin gap into it so they stay readable at 14-16 px. Non-player sources
  (Monster claws, Poison droplet, Remote linked rings, Other diamond) are always vector. Unknown keys draw a neutral
  dot.
- **Game icons** extracted from the user's own ISO (`mhfu_meter/isoicons.py`; the ISO is never distributed): 12x12
  sprites cached locally, loaded at start by `_setup_icons` (`set_sprites`). `[icons] style` (`icon_style`): `tint`
  (default; the greyscale sprite times the player colour, cached per key and colour), `original`, or `vector` (skip
  sprites entirely). Any failure falls back to the vector icons. Sprites are scaled by integer factors with
  nearest-neighbour filtering when the device size allows, else a smooth filter.

## Configuration

The `[ui]` and `[icons]` keys, their ranges and defaults are listed in [configuration.md](../configuration.md). Invalid
values are ignored and numbers are clamped (`ui/settings.py`).
