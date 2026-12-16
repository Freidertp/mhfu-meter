# MHFU Meter

A read-only, Skada-style damage meter overlay for Monster Hunter Freedom Unite in PPSSPP, with exact per-hunter damage
when two consoles are linked.

[![CI](https://github.com/Freidertp/mhfu-meter/actions/workflows/ci.yml/badge.svg)](https://github.com/Freidertp/mhfu-meter/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Freidertp/mhfu-meter)](https://github.com/Freidertp/mhfu-meter/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
![Platform: Windows | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

![The overlay during a quest, cycling through its views](docs/images/hero.gif)

## Features

- Live damage per source (hunters, Felyne, poison, monsters) with damage, share and DPS, plus a monster HP block with
  stun, tranquilizer and poison buildup, enrage and capture marks.
- Per-player drill-down into attacks, one row per ammo type for gunners.
- Views: Damage, Parts, Taken, Carts, Stun, Status, Activity, Areas, Timeline, Hits, Compare, History and the Felyne
  kitchen (Food).
- Quest history saved automatically, with pin, note, delete, prune, compare and a trend per target monster.
- Auto mode: the overlay appears when a quest starts, lingers after it, then shows the quest log in the village.
- Live link: the meters of up to four players merge all their consoles into one exact result.
- Copy a summary or save a PNG from the menu; command line tools for history, RAM recording and replay, and a
  self-check against an independent oracle (`python3 -m mhfu_meter --help`).
- Themes, a native Linux host and a Qt host for Windows, no focus stealing, click-through.

## How it works

### Reading the game

The meter reads the emulated PSP RAM of a running PPSSPP and never writes to it, signals it or pauses it.

- Linux: PPSSPP maps emulated memory from a shared-memory file (`/dev/shm/ppsspp_0.ram`, already unlinked) and keeps the
  descriptor open. The meter opens `/proc/<pid>/fd/<n>` with `O_RDONLY` and uses `pread`. No root, no ptrace.
- Windows: the meter asks PPSSPP's main window for `Memory::base` (the host address of emulated RAM) with
  `SendMessageTimeout`, opens the process with `PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION` only, and calls
  `ReadProcessMemory`.

Details and rejected alternatives: [memory-access.md](docs/internals/memory-access.md).

### Attributing damage

The game does not expose a damage log, so the meter reconstructs one from RAM polled at up to 250 Hz. Each monster
carries a pending per-part damage array and a cumulative per-hunter damage tally. The tracker turns tally deltas into
hits per hunter, matches them against the monster's HP drops, and attributes the remainder (poison, other monsters,
Felyne comrade) by rule. Quests are checked against an independent decoder, `oracle.py`, in tests and through
`selfcheck`. See [damage-attribution.md](docs/internals/damage-attribution.md).

### Two consoles, one exact result

In an ad-hoc quest only the console that simulates a monster applies hits through the pending array and the per-hunter
tally. The other console sees bare HP drops and can only estimate who caused them; those numbers are marked `~`.

With the live link, each meter sends the RAM reads of its own PPSSPP to the other over a direct TCP connection
authenticated by a shared key (HMAC-SHA256 handshake, no TLS, only RAM numbers cross the wire). Each meter replays the
partners' reads through their own decoders and aligns the streams on the quest timer. For every monster it then takes
the fields from the console that owns it at that moment, builds a merged tracker and checks the result: the summed hit
damage per monster must match the HP actually lost. Both meters save the same exact record. If the link fails, each
meter keeps working alone. Protocol and merge: [live-link-protocol.md](docs/internals/live-link-protocol.md); setup:
[docs/link.md](docs/link.md).

### Architecture

```mermaid
flowchart TB
    subgraph mem["Memory access (read-only)"]
        M1["mem.py (Linux)"]
        M2["mem_win.py (Windows)"]
        M3["mem_replay.py, ramrec.py (recordings)"]
    end
    subgraph dec["Decoding"]
        P["Poller (engine.py)<br/>addrs.py, model.py"]
    end
    subgraph trk["Tracking and attribution"]
        T["tracker.py"]
    end
    subgraph ana["Analysis and storage"]
        A["analysis.py"]
        S["store.py"]
    end
    subgraph host["Hosts"]
        U1["ui: GTK layer-shell"]
        U2["ui: Qt"]
        U3["textui.py"]
    end
    M1 --> P
    M2 --> P
    M3 --> P
    P -->|Sample| T
    T --> A
    T -->|finished quest| S
    A --> U1
    A --> U2
    A --> U3
    S --> A
    L["link.py, merge.py, questsync.py"] <-.-> P
    L -.-> T
    UP["update/ (Windows)"] -.-> U2
    O["oracle.py, selfcheck.py"] -.->|verifies| T
```

Module map and data flow of one poll tick: [architecture.md](docs/internals/architecture.md).

## Quick start

### Requirements

- Monster Hunter Freedom Unite, US release (game id `ULUS10391`), running in PPSSPP 1.20.x.
- Windows 10 or 11, or Linux. On Linux the native overlay needs a Wayland compositor with layer-shell (Hyprland, Sway and
  other wlroots compositors, KDE Plasma). X11, XWayland and GNOME use the Qt host. Details in
  [docs/cross-platform.md](docs/cross-platform.md).
- macOS is not supported.

### Install on Windows

1. Download `mhfu-meter-windows.zip` from the [Releases](https://github.com/Freidertp/mhfu-meter/releases) page and
   unzip it anywhere you can write to. Keep `mhfu-meter.exe` and the `_internal` folder together.
2. Start PPSSPP and load the game, then run `mhfu-meter.exe`. A bar-chart icon appears in the tray.
3. Releases are not code signed yet, so Windows SmartScreen may warn the first time. To avoid it, right-click the
   zip before unzipping, open Properties, tick Unblock and press OK. Otherwise choose More info, then Run anyway.
   Updates installed by the meter itself do not trigger the warning.

The meter checks GitHub Releases for new versions and always asks before installing one. No Python or admin rights are
needed. See [docs/windows.md](docs/windows.md).

### Install on Linux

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

The meter works without configuration. Optional settings live in `config.toml` (`~/.config/mhfu-meter/config.toml` on
Linux, `%APPDATA%\mhfu-meter\config.toml` on Windows). The meter never writes this file. Every key is described in
[docs/configuration.md](docs/configuration.md).

## Development

```sh
pip install -e .[dev]
python3 -m unittest discover      # fast default run
ruff check . && ruff format --check . && mypy
python3 tools/check_public.py
```

Setup, the full suite and the code-style rules are in [CONTRIBUTING.md](CONTRIBUTING.md). Test strategy:
[testing.md](docs/internals/testing.md).

## Roadmap

- Code-sign the Windows build ([policy](docs/code-signing-policy.md)); until then SmartScreen warns on first install.
- Linux packaging beyond a source checkout (a pip-installable `mhfu-meter` command exists; distribution packages do not).
- Other game releases: every address is specific to the US build `ULUS10391`, so a new release needs its own memory map
  first ([memory-map.md](docs/internals/memory-map.md)).

## FAQ

**Why do some numbers start with `~`?** They are estimates. The local console only sees the monster's HP drop and infers
who did it. With the live link they become exact.

**Does it work with other regions or versions?** Only the US release (`ULUS10391`) is supported.

**Does it affect the game or the emulator?** No. It only reads memory, never writes or signals, and uses no cheats or
savestates.

**Does it work online or ad-hoc?** The meter reads your own PPSSPP and does not touch networking. For a party on two
consoles, use the live link for exact numbers.

**Where is my data stored?** Saved quests in `~/.local/share/mhfu-meter/` (Linux) or `%APPDATA%\mhfu-meter\` (Windows);
settings, position and log in the state directory; icons in the cache directory. Full table in
[docs/configuration.md](docs/configuration.md). Nothing is sent anywhere except the optional link to your partner and
the update check on Windows.

**How do I uninstall?** Windows: delete the unzipped folder, `%APPDATA%\mhfu-meter` and `%LOCALAPPDATA%\mhfu-meter`.
Linux: `./install-service.sh uninstall` if you installed the service, `pip uninstall mhfu-meter` if you used pip, then
delete the clone and the directories above.

## Screenshots

Rendered offscreen from the built-in demo (`--demo`) with synthetic data.

| | |
|---|---|
| ![Damage view](docs/images/damage.png) | ![Attacks drill-down](docs/images/attacks.png) |
| ![Monster parts](docs/images/parts.png) | ![Timeline](docs/images/timeline.png) |
| ![Quest history](docs/images/history.png) | ![End of quest summary](docs/images/ended.png) |

## Documentation

See the [documentation index](docs/README.md): user guides, internals, [release process](docs/release-process.md) and the
[changelog](CHANGELOG.md). Contributions: [CONTRIBUTING.md](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md).
Security reports: [SECURITY.md](SECURITY.md).

## License and disclaimer

GPL-3.0-or-later, see [LICENSE](LICENSE). Third-party work, including mhef (GPL-3.0-or-later) and the Archivo font
(SIL OFL 1.1), is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

MHFU Meter is an unofficial fan project, not affiliated with, authorized by or endorsed by Capcom. Monster Hunter is a
trademark of Capcom Co., Ltd. The project ships no game assets: weapon icons are extracted at runtime from your own
game ISO, and without one the meter draws vector icons. The meter is read-only: it only reads PPSSPP's memory and never
writes to the emulator or the game. Windows builds are not code signed yet; each release ships a SHA-256 checksum and is
built from this repository by GitHub Actions.
