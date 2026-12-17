# Configuration

Every `config.toml` key of the MHFU Meter, with its type, default and effect, and every file and directory the meter
reads or writes on Linux and Windows. This is the reference for users who want to change a setting.

The meter works without any configuration. To change something, create a `config.toml` file. Every section and key is
optional, and the meter never writes the file. Changes take effect when the meter restarts.

## Invalid values

| Case | Result |
|---|---|
| File missing, unreadable or not valid TOML | All defaults. This includes a file that is not valid UTF-8. |
| Key of the wrong type, or an unknown choice (`anchor = "middle"`) | The default for that key. |
| Number outside the range in `[meter]` or `[link]` | The default for that key. |
| Number outside the range in `[ui]` | The nearest allowed value (`opacity = 5` becomes `1.0`). |
| Unknown key or section | Ignored. |

## Example

A valid `config.toml` that sets one key from each section. Omit what you do not need.

```toml
[meter]
linger_s = 45
max_quests = 500

[names]
you = "Ana"
p2 = "Ben"

[ui]
theme = "skada"
anchor = "top-left"
opacity = 0.9
scale = 1.2

[icons]
style = "tint"
iso_path = "C:/Games/mhfu.iso"

[link]
peer = "203.0.113.7:47290"
key = "<shared secret>"

[update]
enabled = true
```

## Files and directories

| What | Linux | Windows |
|---|---|---|
| `config.toml` (read only) | `~/.config/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| Saved quests: `quests/`, `trash/`, `quest-meta.json` | `~/.local/share/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| Window positions `position.json`, view choices `ui.json`, single-instance lock `qt-meter.lock` | `$XDG_STATE_HOME/mhfu-meter/` (default `~/.local/state/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Log `meter.log` (packaged exe only; on Linux the output goes to the terminal or the systemd journal) | not used | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Extracted weapon icons `icons/` | `$XDG_CACHE_HOME/mhfu-meter/` (default `~/.cache/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\cache\` |
| Updater files: `updates/`, `versions/`, `state/update.json` | not used | `%LOCALAPPDATA%\mhfu-meter\` |
| PNG exports `<quest id>-<view>.png` | `~/Pictures/mhfu-meter/` | `Pictures\mhfu-meter\` in your user folder |

The config and data paths on Linux do not follow `XDG_CONFIG_HOME` or `XDG_DATA_HOME`. `[meter] data_dir` moves only
the saved quests.

The meter also reads these files, which belong to other programs:

| What | Where |
|---|---|
| PPSSPP's emulated RAM, read only | Linux: shared-memory file descriptor of the `PPSSPP` process under `/proc`. Windows: the PPSSPP process, through the Win32 API. See [internals/memory-access.md](internals/memory-access.md). |
| Your game ISO, to extract weapon icons once | `[icons] iso_path`, else the first `Recent` entry (`FileName0`) of PPSSPP's `ppsspp.ini`, if it is an existing `.iso` file. |
| PPSSPP's `ppsspp.ini` | Linux: `~/.config/ppsspp/PSP/SYSTEM/`. Windows: `Documents\PPSSPP\PSP\SYSTEM\` or `Documents\PPSSPP\memstick\PSP\SYSTEM\`. |

## `[meter]`

| Key | Type | Default | Range | Effect |
|---|---|---|---|---|
| `poll_hz` | integer | `250` | 5 to 1000 | Memory reads per second during a quest. Outside a quest the meter reads 8 times a second, and once a second when no game is found. |
| `include_small` | boolean | `false` | | Count and list small monsters too. |
| `max_hits` | integer | `50` | 1 to 1000 | Recent hits kept for the Hits view. |
| `linger_s` | integer | `30` | 0 to 86400 | Seconds the result stays up after a quest ends in auto mode. |
| `auto_show` | boolean | `true` | | Auto mode: show the panel during quests with a large monster and for `linger_s` after, then the quest log, plus while the Felyne Kitchen is open outside a quest, and hide it otherwise. `false` keeps it always visible and also removes the tray icon. Applies to the `auto` command, which the Windows exe and the Linux service run. |
| `idle_history` | boolean | `true` | | In auto mode, keep the quest log up outside quests while at least one quest is saved. `false` hides the panel instead. |
| `max_quests` | integer | `200` | 0 to 100000 | Saved quests kept. Pinned quests do not count toward this limit and are never removed. Older unpinned quests beyond it move to `trash/`, which keeps the newest 20. `0` keeps everything. |
| `data_dir` | string | see "Files and directories" | non-empty path | Where saved quests live. `~` expands to your home folder. |

## `[names]`

Labels for hunters whose in-game name cannot be read. The in-game name wins when it is available.

| Key | Type | Default | Effect |
|---|---|---|---|
| `you` | string | `You` | Label of the local hunter. |
| `p2`, `p3`, `p4` | string | `P2`, `P3`, `P4` | Labels for the other party slots. |

## `[link]`

The live link between meters. Setup is in [link.md](link.md), the protocol in
[internals/live-link-protocol.md](internals/live-link-protocol.md). The link is active when `listen` is true or `peer`
is set, `key` is non-empty and `peer` is valid.

| Key | Type | Default | Range | Effect |
|---|---|---|---|---|
| `listen` | boolean | `false` | | Act as a hub: accept partners on `port`. |
| `port` | integer | `47290` | 1 to 65535 | TCP port to listen on, and the default port of `peer`. |
| `bind` | string | `""` | | Local address to listen on. Empty means all IPv4 interfaces. An address that contains `:` selects IPv6. |
| `peer` | string | `""` | | Hub to connect to: `host`, `host:port` or `[v6]:port`. A bad value disables the link. |
| `key` | string | `""` | | Shared passphrase, identical on every meter. Surrounding spaces are trimmed. Required: without it the link stays off, and the log says "set [link] key". |
| `name` | string | `""` | | Name announced to the other meters. Empty uses your in-game hunter name. |
| `max_peers` | integer | `16` | 1 to 64 | Most direct connections (accepted or dialed) at once. Anyone with the key can join, so this bounds the load. |
| `merge` | boolean | `true` | | `false` connects and shows the link status but never combines results. |
| `allow_legacy` | boolean | `false` | | `true` links with meters up to release 20, which use a weaker key derivation (see [SECURITY.md](../SECURITY.md#what-the-meter-does-not-protect)). The default refuses them: the panel shows `Link: partner outdated` and the other meter shows `Link: update needed`. Set it to `true` only while a partner cannot update yet, and back to `false` afterwards. Two meters of release 21 or later link either way. |
| `enabled` | boolean | derived | | Only `false` has an effect: it switches the link off and keeps the rest of the section. |

## `[update]`

Windows packaged build only. Linux and source checkouts never check for updates. See [windows.md](windows.md) for what
users see and [internals/updater.md](internals/updater.md) for the design.

| Key | Type | Default | Effect |
|---|---|---|---|
| `enabled` | boolean | `true` | `false` turns the update check off. |
| `token` | string | `""` | GitHub access token with read-only access, sent only to `api.github.com`. Needed only for a private fork. |

## `[icons]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `style` | string | `tint` | `tint`: game icons tinted to the bar colour. `original`: game icons as they are. `vector`: icons drawn by the meter, no ISO needed. |
| `iso_path` | string | unset | Your own game ISO, used once to extract the weapon icons. `~` expands. |

Without `iso_path` the meter uses the first `Recent` entry (`FileName0`) of PPSSPP's `ppsspp.ini`, if it is an existing
`.iso` file (a `.cso` gives none). A portable PPSSPP is not found automatically, so set the key. If no ISO is found, the
meter logs one line saying so and draws the icons itself. Nothing from the game is bundled. Use forward slashes in
Windows paths. To extract the icons by hand, run `python3 -m mhfu_meter extract-icons --iso <path>`; see
[internals/iso-icons.md](internals/iso-icons.md).

## `[ui]`

Themes are listed in [internals/themes.md](internals/themes.md).

| Key | Type | Default | Range or values | Effect |
|---|---|---|---|---|
| `theme` | string | `skada` | `skada`, `card`, `current`, `glass`, `glassmin_a`, `glassmin_b`, `glassmin_c`, `hud`, `hunter`, `minimal` | Visual theme. An unknown name selects `skada`. |
| `anchor` | string | `top-right` | `top-left`, `top-right`, `bottom-left`, `bottom-right` | Screen corner the panel sticks to. |
| `margin_x` | integer | `24` | 0 to 4000 | Distance from the left or right screen edge. |
| `margin_y` | integer | `64` | 0 to 4000 | Distance from the top or bottom screen edge. |
| `width` | integer | the theme's width | 200 to 1200 | Panel width before scaling. A `width` that is present but invalid (wrong type) gives 320, not the theme's width. |
| `scale` | number | `1.0` | 0.5 to 4.0 | Size multiplier, applied on top of the theme's own zoom. |
| `opacity` | number | `0.85` | 0.1 to 1.0 | Panel background opacity. |
| `monitor` | string | `""` | monitor name | Screen to show the panel on. Empty: the screen that shows PPSSPP where the host can tell (Windows, Hyprland), else the primary screen. A name that matches no screen selects the primary screen on the Qt host and the first monitor on the GTK host. |
| `click_through` | boolean | `false` | | Mouse clicks pass through the panel to the game, so the panel cannot be clicked. |
| `numbers` | string | `full` | `full`, `short` | `1,234` or `1.2k`. |
| `rank_numbers` | boolean | `false` | | Number the rows. |
| `font` | string | `""` | font family | Preferred font family. Themes keep their own fallbacks. |
| `drill_cols` | string | `short` | `full`, `short` | Columns of the attack drill-down: `full` shows Damage, %, Hits and Average, `short` shows Damage and %. |
| `status_inline` | boolean | `false` | | Show status buildup next to the ammo name instead of only in the tooltip. |
| `show_total` | boolean | `false` | | Show a Total row in the Damage view. |
| `food_style` | string | `a` | `list`, `a`, `b`, `c` | Layout of the Felyne Kitchen view. |

Choices made in the panel menu are stored in `ui.json` and win over `config.toml`: the view and segment, `numbers`,
`rank_numbers` and the lock state. The position you set by dragging is stored per monitor in `position.json`.

## Command line and environment

Run the meter as `python3 -m mhfu_meter [--demo] [--host gtk|qt] [command]`, or `mhfu-meter.exe` on Windows. With no
command, Windows runs `auto` and Linux runs `overlay`, chosen by the platform alone.

| Command | Effect |
|---|---|
| `overlay` | The panel, always visible. |
| `auto` | The panel with the show and hide rules from `[meter]`, plus the tray icon on the Qt host (only while `auto_show` is `true`). |
| `text` | A plain-text view in the terminal. |
| `history [n]`, `show <id>`, `compare <species>` | Read saved quests. |
| `pin <id>`, `unpin <id>`, `note <id> <text>`, `delete <id>`, `prune` | Manage saved quests. |
| `record <file>`, `replay <file>` | Record raw samples, or replay them. See [internals/recordings.md](internals/recordings.md). |
| `extract-icons [--iso <path>]` | Extract the weapon icons. |
| `link-test` (or `--link-test`) | Test the live link without playing. See [link.md](link.md). |
| `selfcheck` | Compare the live meter with an independent decoder while you play. |

| Option or variable | Effect |
|---|---|
| `--demo` | Use synthetic data instead of the game. |
| `--host gtk\|qt`, `MHFU_HOST` | Choose the UI host. See [cross-platform.md](cross-platform.md). |
| `MHFU_QT_PLATFORM` | Linux, Qt host: set Qt's `QT_QPA_PLATFORM` explicitly. |
| `MHFU_TEXT=pango\|qt` | Force the text engine. |
