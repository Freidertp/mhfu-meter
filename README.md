# MHFU Meter

A Skada-style damage meter overlay for Monster Hunter Freedom Unite running in PPSSPP. It shows who dealt how much
damage, live, and keeps a history of your quests.

![Damage view in a quest](docs/images/damage.png)

> Screenshots are rendered offscreen from the built-in demo (`--demo`) with synthetic data.

## Disclaimer

MHFU Meter is an unofficial fan project. It is not affiliated with, authorized by or endorsed by Capcom. Monster Hunter
is a trademark of Capcom Co., Ltd. The project ships no game assets: weapon icons are extracted at runtime from your own
game ISO, and without one the meter draws vector icons. The meter is read-only. It only reads PPSSPP's memory and never
writes to the emulator or the game.

## Features

- Live damage per source (hunters, Felyne, Poison, Monster) with damage, share and DPS, plus a monster HP block with
  stun, tranquilizer and poison buildup, enrage and capture marks.
- Per-player drill-down into attacks, with one row per ammo type for gunners.
- Views: Damage, Parts, Taken, Carts, Stun, Status, Activity, Areas, Timeline, Hits, Compare, History and the Felyne
  kitchen (Food).
- Quest history saved automatically, with pin, note, delete, prune and compare, and a trend per target monster.
- Auto mode: the overlay appears when a quest starts, lingers after it, then shows the quest log in the village.
- Live link: two meters merge both consoles into one exact result (see below).
- Copy a summary or save a PNG from the menu.
- Command line tools for history, recording and replaying RAM, and a self-check against an independent oracle
  (`python3 -m mhfu_meter --help`).
- Overlay themes, Linux and Windows hosts, no game focus stealing, click-through.

| | |
|---|---|
| ![Attacks drill-down](docs/images/attacks.png) | ![Monster parts](docs/images/parts.png) |
| ![Timeline](docs/images/timeline.png) | ![Quest history](docs/images/history.png) |

The result screen after a quest, with the live link chip:

![End of quest](docs/images/ended.png)

## Requirements

- Monster Hunter Freedom Unite, US release (game id `ULUS10391`), running in PPSSPP 1.20.x.
- Windows 10 or 11, or Linux. On Linux the native overlay needs a Wayland compositor with layer-shell (Hyprland, Sway and
  other wlroots compositors, KDE Plasma). X11, XWayland and GNOME use the Qt host. Details in
  [docs/cross-platform.md](docs/cross-platform.md).
- macOS is not supported.

## Install and run

### Windows

1. Download `mhfu-meter-windows.zip` from the [Releases](https://github.com/Freidertp/mhfu-meter/releases) page and
   unzip it anywhere you can write to. Keep `mhfu-meter.exe` and the `_internal` folder together.
2. Start PPSSPP and load the game, then run `mhfu-meter.exe`. A bar-chart icon appears in the tray.
3. Releases are not code signed yet, so Windows SmartScreen may warn the first time. To avoid it, right-click the
   zip before unzipping, open Properties, tick Unblock and press OK. Otherwise choose More info, then Run anyway.
   Updates installed by the meter itself do not trigger the warning.

The meter checks GitHub Releases for new versions and always asks before installing one. No Python or admin rights are
needed. See [docs/windows.md](docs/windows.md).

### Linux

Install GTK 4, gtk4-layer-shell, PyGObject and pycairo from your distribution (Python 3.11 or newer). Typical package
names:

| Distribution | Packages |
|---|---|
| Arch | `gtk4 gtk4-layer-shell python-gobject python-cairo` |
| Debian / Ubuntu | `gir1.2-gtk-4.0 gir1.2-gtk4layershell-1.0 python3-gi python3-gi-cairo python3-cairo` |
| Fedora | `gtk4 gtk4-layer-shell python3-gobject python3-cairo` |

Then:

```sh
git clone https://github.com/Freidertp/mhfu-meter.git
cd mhfu-meter
python3 -m mhfu_meter          # or ./run.sh
```

Try it without the game: `python3 -m mhfu_meter --demo overlay`.

Optional:

- `pip install .[linux-gtk]` installs the `mhfu-meter` command.
- On X11, XWayland or GNOME, install PySide6 (`pip install PySide6-Essentials`) and run with `--host qt`.
- `./install-service.sh` runs the meter as a systemd user service (`./install-service.sh uninstall` removes it).
- `python3 -m mhfu_meter extract-icons --iso <path>` extracts weapon icons from your own game ISO.

### Using the meter

The panel never takes focus. Click `Damage` to change the view, click a player to see their attacks, right-click to go
back, drag to move it. The gear menu holds copy summary, save PNG and lock.

## Configuration

The meter works without configuration. Optional settings live in `config.toml`
(`~/.config/mhfu-meter/config.toml` on Linux, `%APPDATA%\mhfu-meter\config.toml` on Windows) and cover polling, auto
mode, history size, player labels, window placement, opacity, scale and the link. The meter never writes this file. Every
key is described in [docs/configuration.md](docs/configuration.md).

## Live link

When two people play together, only the console that simulates the monster knows exactly who dealt each hit; the other
meter has to estimate and marks those numbers with `~`. With the live link, the two meters exchange what they read from
their own PPSSPP over a direct, key-protected TCP connection and both show, and save, the same exact result. If the link
fails, each meter keeps working on its own. Setup, router and firewall notes are in [docs/link.md](docs/link.md).

## FAQ

**Why do some numbers start with `~`?** They are estimates. The local console only sees the monster's HP drop and infers
who did it. With the live link they become exact.

**Does it work with other regions or versions?** Only the US release (`ULUS10391`) is supported, because memory addresses
are specific to it. Other releases are reported as unsupported.

**Does it work online or ad-hoc?** The meter reads your own PPSSPP and does not touch networking. For a party on two
consoles, use the live link to get exact numbers for both.

**Does it affect the game or the emulator?** No. It only reads memory (on Linux through PPSSPP's shared-memory file
descriptor, on Windows through `ReadProcessMemory`), never writes or signals, and does not use cheats or savestates.
Anti-cheat is not involved.

**Where is my data stored?** Saved quests in `~/.local/share/mhfu-meter/` (Linux) or `%APPDATA%\mhfu-meter\` (Windows);
settings, position and log in the state directory; icons in the cache directory. Full table in
[docs/configuration.md](docs/configuration.md). Nothing is sent anywhere except the optional link to your partner and
the update check on Windows.

**How do I uninstall?** Windows: delete the unzipped folder and `%APPDATA%\mhfu-meter` and `%LOCALAPPDATA%\mhfu-meter`.
Linux: `./install-service.sh uninstall` if you installed the service, `pip uninstall mhfu-meter` if you used pip, then
delete the clone and the directories above.

## Documentation

User guides:

- [Configuration](docs/configuration.md)
- [Live link](docs/link.md)
- [Windows guide](docs/windows.md)
- [Linux and Windows platform support](docs/cross-platform.md)
- [Code signing policy](docs/code-signing-policy.md)

Internals:

- [Architecture](docs/internals/architecture.md)
- [Memory access](docs/internals/memory-access.md) and [memory map](docs/internals/memory-map.md)
- [Damage attribution](docs/internals/damage-attribution.md)
- [Engine and analysis](docs/internals/engine-and-analysis.md)
- [Game data](docs/internals/game-data.md)
- [UI](docs/internals/ui.md) and [themes](docs/internals/themes.md)
- [Weapon icons from the ISO](docs/internals/iso-icons.md)
- [Felyne kitchen](docs/internals/kitchen.md)
- [Live link protocol](docs/internals/live-link-protocol.md)
- [Recordings](docs/internals/recordings.md) and [research tools](docs/internals/research-tools.md)
- [Updater](docs/internals/updater.md)
- [Testing](docs/internals/testing.md)

See also the [changelog](CHANGELOG.md).

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md) first.

## Security

Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## Code signing

Windows builds are currently unsigned. Every release is built from this repository by GitHub Actions and ships with a
SHA-256 checksum. Signing will follow the [code signing policy](docs/code-signing-policy.md) once a certificate is
available.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). Third-party work, including mhef (GPL-3.0-or-later) and the Archivo font
(SIL OFL 1.1), is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
