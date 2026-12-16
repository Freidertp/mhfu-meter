# Configuration

MHFU Meter works without any configuration. To change something, create a `config.toml` file. Every section and key is
optional; a missing file, an unreadable file, a syntax error, or a value of the wrong type or outside its range simply
falls back to the default for that key (or, for a TOML syntax error, for the whole file). The meter never writes this
file.

## Where the files are

| What | Linux | Windows |
|---|---|---|
| `config.toml` | `~/.config/mhfu-meter/config.toml` | `%APPDATA%\mhfu-meter\config.toml` (paste `%APPDATA%\mhfu-meter` into the Explorer address bar) |
| Saved quests (`quests/`, `trash/`, `quest-meta.json`) | `~/.local/share/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| Window position, view choices (`position.json`, `ui.json`), log (`meter.log` on Windows) | `$XDG_STATE_HOME/mhfu-meter/` (default `~/.local/state/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Extracted weapon icons | `$XDG_CACHE_HOME/mhfu-meter/icons/` (default `~/.cache/mhfu-meter/icons/`) | `%LOCALAPPDATA%\mhfu-meter\cache\icons\` |
| PNG exports | `~/Pictures/mhfu-meter/` | `Pictures\mhfu-meter\` in your user folder |

Changes take effect when the meter is restarted (Linux: `systemctl --user restart mhfu-meter` if you run it as the
service; Windows: tray icon, right-click, Quit, then start it again).

## Example

```toml
[meter]
linger_s = 45

[names]
you = "Hunter"

[ui]
anchor = "top-left"
opacity = 0.9
scale = 1.2

[link]
peer = "203.0.113.7:47290"
key = "<shared secret>"
```

## `[meter]`

| Key | Default | Range | Meaning |
|---|---|---|---|
| `poll_hz` | `250` | 5 to 1000 | How often memory is read during a quest. Outside quests the meter polls about 8 times a second, and once a second when no game is found. |
| `include_small` | `false` | true / false | Also list small monsters in the monster list. |
| `max_hits` | `50` | 1 to 1000 | Recent hits kept for the Hits view. |
| `linger_s` | `30` | 0 to 86400 | Seconds the result stays up after a quest ends (auto mode). |
| `auto_show` | `true` | true / false | Show the meter only during quests and linger, then the quest log (auto mode). `false` keeps it always visible. |
| `idle_history` | `true` | true / false | Outside quests, after the linger, keep the meter up showing the quest log while at least one quest is saved. `false` hides it instead. |
| `max_quests` | `200` | 0 to 100000 | Saved quests kept. The oldest unpinned ones beyond this are moved to `trash/`; pinned quests are never removed. `0` keeps everything. |
| `data_dir` | see the table above | path | Where saved quests live. `~` is expanded. |

## `[names]`

Labels for hunters whose in-game name is not known. The in-game name is used when it can be read; these apply otherwise.

| Key | Default | Meaning |
|---|---|---|
| `you` | `You` | Label of the local hunter. |
| `p2`, `p3`, `p4` | `P2`, `P3`, `P4` | Labels for the other party slots. |

## `[link]`

Live link between two meters. See [link.md](link.md) for how to set it up. The link is active when `listen` is true or
`peer` is set, and a `key` is given.

| Key | Default | Meaning |
|---|---|---|
| `listen` | `false` | Accept the partner's connection on `port`. |
| `port` | `47290` | TCP port to listen on, and the default port of `peer`. 1 to 65535. |
| `bind` | `""` | Local address to listen on. Empty means all interfaces; an address containing `:` selects IPv6. |
| `peer` | `""` | `host`, `host:port` or `[v6]:port` of the partner to connect to. |
| `key` | `""` | Shared secret, identical on both meters. Required. |
| `name` | `""` | Name announced to the partner. Empty uses your in-game hunter name. |
| `max_peers` | `16` | Most partners that may be connected to this meter at once, 1 to 64. Protection against abuse; anyone with the key can join. |
| `merge` | `true` | `false` only shows the link status and never combines results. |
| `enabled` | derived | Set to `false` to switch the link off without deleting the rest of the section. |

## `[update]`

Windows packaged build only (see [windows.md](windows.md)). Ignored on Linux and in source checkouts.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | `false` disables the update check. |
| `token` | `""` | Optional GitHub access token with read-only access to the repository. Not needed for a public repository; only for a private fork. |

## `[icons]`

| Key | Default | Meaning |
|---|---|---|
| `style` | `tint` | Weapon icon style: `tint` (game icons tinted to the bar colour), `original` (game icons as they are), `vector` (icons drawn by the meter; no ISO needed). |
| `iso_path` | unset | Path to your own game ISO, used once to extract the weapon icons. By default the meter uses the most recent ISO in PPSSPP's recent-files list. A portable PPSSPP is not found automatically; set this key. Without an ISO the meter falls back to drawn icons. Nothing from the game is bundled. |

If no ISO is found, the meter writes one line to its log saying so (once per start) and draws the icons itself. Set
`iso_path` to get the game icons.

Use forward slashes in Windows paths, for example `iso_path = "C:/Games/mhfu.iso"`. You can also run
`python3 -m mhfu_meter extract-icons --iso <path>`.

## `[ui]`

| Key | Default | Range / values | Meaning |
|---|---|---|---|
| `theme` | `skada` | `skada`, `card`, `current`, `glass`, `glassmin_a`, `glassmin_b`, `glassmin_c`, `hud`, `hunter`, `minimal` | Visual theme. An unknown name falls back to the default. |
| `anchor` | `top-right` | `top-left`, `top-right`, `bottom-left`, `bottom-right` | Screen corner the panel sticks to. |
| `margin_x` | `24` | 0 to 4000 | Distance from the left or right screen edge. |
| `margin_y` | `64` | 0 to 4000 | Distance from the top or bottom screen edge. |
| `width` | theme default | 200 to 1200 | Panel width in layout pixels (before the theme's zoom). Leave unset to use the theme's own width. |
| `scale` | `1.0` | 0.5 to 4.0 | Size multiplier (multiplied with the theme's zoom). |
| `opacity` | `0.85` | 0.1 to 1.0 | Panel background opacity. |
| `monitor` | `""` | monitor name | Screen to show the panel on. Empty uses the screen showing PPSSPP, else the primary screen. |
| `click_through` | `false` | true / false | Mouse clicks go through the panel to the game (the panel cannot be clicked). |
| `numbers` | `full` | `full`, `short` | `1,234` or `1.2k`. Your choice in the menu is remembered and takes precedence. |
| `rank_numbers` | `false` | true / false | Number the rows. The menu choice is remembered and takes precedence. |
| `font` | `""` | font family | Preferred font family. Themes keep their own fallbacks. |
| `drill_cols` | `short` | `full`, `short` | Attack drill-down columns: `full` shows Damage, %, Hits and Average; `short` shows Damage and % (the rest in the tooltip). |
| `status_inline` | `false` | true / false | Show status buildup next to the ammo name instead of only in the tooltip. |
| `show_total` | `false` | true / false | Show a Total row in the Damage view (otherwise the total is in the tooltip of the title). |
| `food_style` | `a` | `list`, `a`, `b`, `c` | Layout of the Felyne Kitchen view: `list` shows every pair; `a`, `b`, `c` are compact layouts. |

The panel position you set by dragging is stored in `position.json` (per monitor), not in `config.toml`. The view you
last used, number format, and lock state are stored in `ui.json`.

## Command line

| Option | Meaning |
|---|---|
| `--demo` | Use synthetic data instead of the game. |
| `--host gtk\|qt` or `MHFU_HOST` | Overlay toolkit. Default: Qt on Windows, GTK on Linux. |
| `link-test` | Test the live link without playing; see [link.md](link.md). |
