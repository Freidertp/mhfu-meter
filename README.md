# MHFU Meter

A read-only damage meter overlay for Monster Hunter Freedom Unite in PPSSPP, with exact per-hunter damage
when the party's meters are linked.

[![CI](https://github.com/Freidertp/mhfu-meter/actions/workflows/ci.yml/badge.svg)](https://github.com/Freidertp/mhfu-meter/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Freidertp/mhfu-meter/actions/workflows/codeql.yml/badge.svg)](https://github.com/Freidertp/mhfu-meter/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Freidertp/mhfu-meter/badge)](https://scorecard.dev/viewer/?uri=github.com/Freidertp/mhfu-meter)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18314/badge)](https://www.bestpractices.dev/projects/18314)
[![Latest release](https://img.shields.io/github/v/tag/Freidertp/mhfu-meter?filter=%21v%2A&sort=semver&label=release)](https://github.com/Freidertp/mhfu-meter/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
![Platform: Windows | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

![The panel during a quest, cycling through its views](docs/images/hero.gif)

## Quick start

### Requirements

- Monster Hunter Freedom Unite, US release (game id `ULUS10391`), running in PPSSPP 1.20.x.
- Windows 10 or 11, or Linux. On Linux the native panel needs a Wayland compositor with layer-shell (Hyprland, Sway
  and other wlroots compositors, KDE Plasma). On other desktops (X11, XWayland, GNOME) the GTK host falls back to a
  plain window; use `--host qt` for the Qt host. Details in [docs/cross-platform.md](docs/cross-platform.md).
- macOS is not supported.

### Install on Windows

1. Download `mhfu-meter-windows.zip` from the [Releases](https://github.com/Freidertp/mhfu-meter/releases) page and
   unzip it anywhere you can write to. Keep `mhfu-meter.exe` and the `_internal` folder together.
2. Start PPSSPP and load the game, then run `mhfu-meter.exe`. A bar-chart icon appears in the tray.
3. Releases are not code signed yet ([policy](docs/code-signing-policy.md)), so Windows SmartScreen may warn the first
   time. To avoid it, right-click the zip before unzipping, open Properties, tick Unblock and press OK. Otherwise
   choose More info, then Run anyway. Updates installed by the meter itself do not trigger the warning.

No Python or admin rights are needed. The meter asks before installing an update. To check a download before running
it, see [Verifying downloads](SECURITY.md#verifying-downloads). First run, troubleshooting and updates:
[docs/windows.md](docs/windows.md).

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
- For the Qt host (`--host qt`), install `PySide6-Essentials` and `pycairo` with pip.
- `./install-service.sh` runs the meter as a systemd user service (`./install-service.sh uninstall` removes it).
- `python3 -m mhfu_meter extract-icons --iso <path>` extracts weapon icons from your own game ISO.

### Link several meters

Put the same `key` in `[link]` on every meter, set `listen = true` on one (the hub) and `peer` on the others. Setup,
router and firewall: [docs/link.md](docs/link.md). Test the connection with `python3 -m mhfu_meter link-test`.

### Using the meter

The panel never takes focus. Click `Damage` to change the view, click a player to see their attacks, right-click to go
back, drag to move it. The gear menu holds Copy summary, Save PNG and Lock position, among others.

## Features

- Live damage per source (hunters, Felyne, poison, monsters) with damage, share and DPS.
- A monster HP block with status buildup, enrage and capture marks, and the monster's area on all 28 maps.
- Per-player drill-down into attacks, one row per ammo type for gunners.
- Views: Damage, Parts, Taken, Carts, Stun, Status, Activity, Areas, Timeline, Hits, Compare, History and the Felyne
  kitchen (Food).
- Quest history saved automatically, with pin, note, delete, prune, compare and a trend per target monster.
- Auto mode: the panel appears when a quest starts, lingers after it, then shows the quest log in the village.
- Live link: the hub, a meter with `listen = true`, accepts up to `max_peers` connecting meters (default 16), and every
  meter merges the consoles of its quest into one exact result. A quest has at most four hunters.
- Ten themes, a native GTK host for Linux and a Qt host for Windows (also usable on Linux). The panel never takes
  focus, and click-through is optional.
- Windows builds offer updates from GitHub Releases ([docs/windows.md](docs/windows.md)).
- Copy a summary or save a PNG from the menu. Command line tools cover history, recording and replay, and a
  self-check against an independent oracle (`python3 -m mhfu_meter --help`).

## How it works

The meter reads the emulated PSP RAM of a running PPSSPP and never writes to it, signals it or pauses it. It polls the
RAM at 250 Hz by default, turns changes in each monster's per-hunter damage tally into hits, matches them against the
monster's HP drops, and attributes the remainder (poison, other monsters, the Felyne comrade) by rule. Quests are
checked against an independent decoder (`oracle.py`) in tests and through `selfcheck`.

In an ad-hoc quest only the console that simulates a monster knows exactly who dealt each hit. The other consoles see
bare HP drops and show estimates marked `~`. With the live link, each meter sends its own RAM reads to the others over
TCP, authenticated by a shared key, and merges the streams into one exact record. If the link fails, each meter keeps
working alone.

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

Further reading: [memory-access.md](docs/internals/memory-access.md) (how RAM is read),
[damage-attribution.md](docs/internals/damage-attribution.md),
[live-link-protocol.md](docs/internals/live-link-protocol.md) and the module map in
[architecture.md](docs/internals/architecture.md).

## Configuration

The meter works without configuration. Optional settings live in `config.toml`; every key and the file locations are in
[docs/configuration.md](docs/configuration.md).

## Development

Setup, checks and code style: [CONTRIBUTING.md](CONTRIBUTING.md). Test tiers and CI:
[testing.md](docs/internals/testing.md). Questions and shared setups go to
[Discussions](https://github.com/Freidertp/mhfu-meter/discussions); bugs and feature requests to issues.

## Roadmap

- Code-sign the Windows build ([policy](docs/code-signing-policy.md)).
- Linux packaging beyond a source checkout (a pip-installable `mhfu-meter` command exists; distribution packages do
  not).
- Other game releases. Every address is specific to the US build `ULUS10391`, so a new release needs its own memory map
  first ([memory-map.md](docs/internals/memory-map.md)).

## FAQ

**Why do some numbers start with `~`?** They are estimates. The local console only sees the monster's HP drop and infers
who did it. With the live link they become exact.

**Does it work with other regions or versions?** Only the US release (`ULUS10391`) is supported.

**Does it affect the game or the emulator?** No. It only reads memory, never writes or signals, and uses no cheats or
savestates.

**Does it work with ad-hoc parties?** Yes. The meter reads your own PPSSPP and does not touch its networking. Without
the live link, numbers for hunters on other consoles are estimates. With it, they are exact.

**Where is my data stored?** In per-user directories for saved quests, settings and cache, listed in
[docs/configuration.md](docs/configuration.md). Nothing is sent anywhere except the optional live link and the update
check on Windows ([network connections](docs/code-signing-policy.md)).

**How do I uninstall?** Delete the unzipped folder (Windows) or the clone (Linux). On Linux, run
`./install-service.sh uninstall` first if you installed the service, and `pip uninstall mhfu-meter` if you used pip.
To remove saved quests and settings as well, delete the directories listed in
[docs/configuration.md](docs/configuration.md).

## Screenshots

Rendered offscreen from the built-in demo (`--demo`) with synthetic data.

| | |
|---|---|
| ![Damage view](docs/images/damage.png) | ![Attacks drill-down](docs/images/attacks.png) |
| ![Monster parts](docs/images/parts.png) | ![Timeline](docs/images/timeline.png) |
| ![Quest history](docs/images/history.png) | ![End of quest summary](docs/images/ended.png) |

## Reporting bugs

Open an issue with the [bug report form](https://github.com/Freidertp/mhfu-meter/issues/new/choose): include the
version (gear menu or tray tooltip), your platform and PPSSPP version, and `meter.log`. Questions and setup help
go to [Discussions](https://github.com/Freidertp/mhfu-meter/discussions); security problems go through
[SECURITY.md](SECURITY.md), never a public issue.

## Cryptography

The meter uses cryptography in two places, both from the Python standard library: the live link authenticates partners
with an HMAC-SHA256 handshake keyed by scrypt from the shared passphrase, and the updater checks every download against
the release's SHA-256 checksum. Releases also carry GitHub build-provenance attestations. Details and limits are in
[SECURITY.md](SECURITY.md).

## Documentation

See the [documentation index](docs/README.md): user guides, internals, [release process](docs/release-process.md) and
the [changelog](CHANGELOG.md). Contributions: [CONTRIBUTING.md](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md).
Security reports: [SECURITY.md](SECURITY.md).

## License and disclaimer

GPL-3.0-or-later, see [LICENSE](LICENSE). Third-party work, including mhef (GPL-3.0-or-later) and the Archivo font
(SIL OFL 1.1), is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

MHFU Meter is an unofficial fan project, not affiliated with, authorized by or endorsed by Capcom. Monster Hunter is a
trademark of Capcom Co., Ltd. The project ships no game assets: weapon icons are extracted at runtime from your own
game ISO, and without one the meter draws vector icons. The meter is read-only: it only reads PPSSPP's memory and never
writes to the emulator or the game. Windows builds are not code signed yet; each release ships a SHA-256 checksum and is
built from this repository by GitHub Actions.
