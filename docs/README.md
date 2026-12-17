# Documentation

This index lists the documents in the repository by audience. Start from the README for an overview and the quick
start.

## Using the meter

| Document | Content |
|---|---|
| [configuration.md](configuration.md) | Every `config.toml` key and the files the meter reads and writes. |
| [link.md](link.md) | Live link setup: roles, shared key, router and firewall. |
| [windows.md](windows.md) | Windows install, first run, updates and troubleshooting. |
| [cross-platform.md](cross-platform.md) | UI hosts and platform differences (users and contributors). |
| [code-signing-policy.md](code-signing-policy.md) | Signing status, privacy and the network connections the meter makes. |
| [../CHANGELOG.md](../CHANGELOG.md) | Changes per release. |
| [../SECURITY.md](../SECURITY.md) | Supported versions, private reporting and security scope. |

## Contributing and releases

| Document | Content |
|---|---|
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Development setup, checks, code style and pull requests. |
| [release-process.md](release-process.md) | Versions, build numbers and how a release is built and published. |
| [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) | Third-party licenses. |

## Internals

Start with [architecture.md](internals/architecture.md).

| Document | Content |
|---|---|
| [architecture.md](internals/architecture.md) | Layers, module map, data flow of one poll tick, threads, files. |
| [memory-access.md](internals/memory-access.md) | How RAM is read on Linux and Windows, and the rejected channels. |
| [memory-map.md](internals/memory-map.md) | Addresses and structures of the supported game build. |
| [damage-attribution.md](internals/damage-attribution.md) | From RAM bytes to hits, sources, statuses and carts. |
| [engine-and-analysis.md](internals/engine-and-analysis.md) | Engine, snapshot schema, analysis and quest storage. |
| [game-data.md](internals/game-data.md) | Monsters, weapons, attacks, ammo and areas. |
| [live-link-protocol.md](internals/live-link-protocol.md) | Wire format, hub and relay, merge, partial-record sync. |
| [recordings.md](internals/recordings.md) | RAM recording format, replay and synthetic data. |
| [ui.md](internals/ui.md) | Views, painting and hosts. |
| [themes.md](internals/themes.md) | Themes and fonts. |
| [iso-icons.md](internals/iso-icons.md) | Weapon icons extracted from the user's ISO. |
| [kitchen.md](internals/kitchen.md) | Felyne kitchen decoder and view. |
| [updater.md](internals/updater.md) | Windows updater design. |
| [testing.md](internals/testing.md) | Test layout, tiers and the oracle. |
| [research-tools.md](internals/research-tools.md) | Tools for finding new addresses. |
