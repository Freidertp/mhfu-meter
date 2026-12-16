# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Release numbers are plain integers (v11, v12, ...), one per build of the Windows release workflow, because the Windows
updater compares them as numbers. Builds up to v10 were published before this repository went public, so it continues
at v11. `pyproject.toml` carries the same number as its static version.

## [14]

Maintenance release. The meter behaves exactly as in v13.

### Changed

- CI: updated GitHub Actions (checkout, setup-python, upload-artifact and download-artifact).

## [13]

Maintenance release: code quality, tests and documentation. The meter behaves exactly as in v12.

### Changed

- Type annotations across the whole package, checked by mypy in CI.
- Stricter ruff rules, and the code is formatted with `ruff format`.
- Tests are reorganised into `tests/unit`, `tests/integration` and `tests/e2e`. The default run is fast; the slow tests
  run with `MHFU_SLOW=1`. CI reports coverage.
- Release notes are generated from this changelog by `tools/release_notes.py` instead of a one-line commit summary.
- README and architecture documentation rewritten, with diagrams, a module map and a release process document.

### Added

- A module-boundary test that guards the package layering.
- Dependabot configuration, a pre-commit configuration and CODEOWNERS.
- `tools/render_screenshots.py --gif` and `--social` render the README animation and the social preview image from
  the demo engine.

## [12]

### Changed

- README and code signing policy now state that Windows builds are not signed yet, and explain how to avoid the
  SmartScreen warning on first install.

## [11] - Initial public release

### Added

- Damage meter overlay for Monster Hunter Freedom Unite in PPSSPP, reading emulator memory read-only. GTK4 with
  layer-shell on Linux, Qt on Windows, plus a text view and a demo mode.
- Skada theme and a theme system for the overlay views.
- Quest history: automatic saving, show, compare, pin, note, delete and prune commands.
- Live link: two meters connect peer to peer and merge both consoles into exact numbers, with reconnect and partial quest
  records completed from the partner.
- Windows auto-updater from GitHub Releases: checksum verified, asks before installing, swaps through a helper and rolls
  back after crashed starts.
- Weapon icons extracted at runtime from the user's own game ISO (`extract-icons`). No game assets are shipped.
- Felyne kitchen view.
- RAM recording and replay (`record`, `replay`) and `selfcheck` against an independent oracle.
- Bundled font "Archivo Meter Condensed" (SIL OFL 1.1).
