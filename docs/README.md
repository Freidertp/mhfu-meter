# Documentation

## User guides

| Document | Content |
|---|---|
| [configuration.md](configuration.md) | Every `config.toml` key and the files the meter reads and writes. |
| [link.md](link.md) | Live link setup: roles, key, router and firewall. |
| [windows.md](windows.md) | Windows install, first run, troubleshooting, updates. |
| [cross-platform.md](cross-platform.md) | Linux and Windows hosts, what differs per platform. |
| [code-signing-policy.md](code-signing-policy.md) | Signing status, privacy policy and network connections. |

## Internals

Start with [architecture.md](internals/architecture.md).

| Document | Content |
|---|---|
| [architecture.md](internals/architecture.md) | Layers, module map, data flow of one poll tick, threads, files. |
| [memory-access.md](internals/memory-access.md) | How RAM is read on Linux and Windows, rejected channels. |
| [memory-map.md](internals/memory-map.md) | Addresses and structures of the supported game build. |
| [damage-attribution.md](internals/damage-attribution.md) | From RAM bytes to hits, sources, statuses, carts. |
| [engine-and-analysis.md](internals/engine-and-analysis.md) | Engine, snapshot schema, analysis, quest storage. |
| [game-data.md](internals/game-data.md) | Monsters, weapons, attacks, ammo, areas. |
| [live-link-protocol.md](internals/live-link-protocol.md) | Wire format, merge, partial-record sync. |
| [recordings.md](internals/recordings.md) | RAM recording format, replay, synthetic data. |
| [ui.md](internals/ui.md), [themes.md](internals/themes.md) | Views, painting, hosts, themes and fonts. |
| [iso-icons.md](internals/iso-icons.md) | Weapon icons extracted from the user's ISO. |
| [kitchen.md](internals/kitchen.md) | Felyne kitchen decoder and view. |
| [updater.md](internals/updater.md) | Windows auto-updater. |
| [testing.md](internals/testing.md) | Test layout, tiers and the oracle. |
| [research-tools.md](internals/research-tools.md) | Tools for finding new addresses. |

## Project

- [release-process.md](release-process.md): how releases are built and published.
- [../CONTRIBUTING.md](../CONTRIBUTING.md), [../CHANGELOG.md](../CHANGELOG.md), [../SECURITY.md](../SECURITY.md).
