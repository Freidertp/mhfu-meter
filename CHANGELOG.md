# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

From 1.0.0 on, releases have a [Semantic Versioning](https://semver.org/spec/v2.0.0.html) version
(`MAJOR.MINOR.PATCH`, in `pyproject.toml`) and a build number. Headings read `## [1.0.0] - build 25`. The release tag
stays `v<build>` (`v25`), because installed meters compare tags as plain integers to find updates. How each part is
chosen: [docs/release-process.md](docs/release-process.md#versions-and-build-numbers).

Up to release 24, a release had only its build number, shown as `v24`, and headings read `## [24]`. Builds up to v10
were published before this repository went public, so it continued at v11.

## [1.0.0] - build 25

The first release with a semantic version. Nothing changes in how the meter tracks, links or updates; only how the
version is shown.

### Changed

- The meter shows its version as `1.0.0` instead of `v25`: at the bottom of the `≡` menu, in the tray tooltip, and in
  the update chip and prompt (`Update 1.0.1`, with the build number in its tooltip). Meters up to release 24 keep
  showing offered updates as `v<build>`.
- Releases are titled `MHFU Meter 1.0.0 (build 25)`. The tag stays `v25`, so every installed meter since release 11
  keeps finding and installing updates as before. The commit also gets a plain `1.0.0` git tag.
- The exe's file version is `1.0.0.25` and its product version `1.0.0`.
- The release workflow refuses to publish when the version in `pyproject.toml` is not `MAJOR.MINOR.PATCH`, is not
  greater than the latest release's, or has no section in this changelog.
- The live link still sends the build tag (`v25`) as the meter's version, so partners on any release see no change.

## [24]

### Added

- Property-based fuzz tests (Hypothesis) for every parser of untrusted input: live link framing, hello, relay roster,
  frames and message dispatch, quest records and the record store, `config.toml`, the kitchen decoder, recordings and
  update metadata. They run in the fast CI tier and with a larger budget in the full tier, and back the dynamic analysis
  claim of the OpenSSF Best Practices badge. `hypothesis` joins the `dev` extra.

### Changed

- The updater's HTTP client reports a malformed download URL as offline instead of raising `ValueError`.
- A meter that refuses an old partner now says so: the title bar hover shows `Link: partner outdated` with
  "partner runs an old version: update it, or set allow_legacy = true". The old meter keeps showing `Link: update needed`.
- Docs: configuration, link guide, security notes and protocol notes describe the new default.

### Fixed

- A recording stream with an oversized wall-clock field raised an `OverflowError` instead of a `StreamError`.
- Deeply nested JSON in a hello, an `INFO` message, a release document, the update state file, a quest record file or a
  recording's `meta.json` could raise `RecursionError` where a clean refusal was intended.
- A quest record from a partner with `NaN`, infinite or huge numbers, or with `monsters` or `sources` that are not
  lists, could raise inside quest matching and adoption; such values are now ignored.
- A `config.toml` value of `nan` for a `[ui]` number (such as `margin_x`) crashed settings loading.
- A release document with an asset whose name is a list or object raised `TypeError` instead of `UpdateError`.
- A quest file whose `id` is not a string could break the quest list; it is now skipped.
- `RecordingReader.meta` could be a list or number when `meta.json` held other JSON; it is now always a dict.

### Security

- Live link: `[link] allow_legacy` now defaults to `false`, so the meter no longer links with meters up to release 20,
  which derive the link key with a single SHA-256. Setting `allow_legacy = true` in `[link]` still allows them.

### Upgrade note

Partners on release 20 or older can no longer link with a meter of this release until they update, or until this meter
sets `allow_legacy = true` in `[link]`. Two meters of release 21 or later link either way.

## [23]

Releases 21 and 22 were not published: 21 went to a test run of the release workflow, and 22 stopped at the SBOM
attestation (the SBOM had no serial number). This release ships their changes.

### Security

- Live link: the authentication key is now derived from the passphrase with scrypt instead of a single SHA-256, so a
  captured handshake no longer allows fast offline guessing of the passphrase. Meters negotiate this as link protocol 3.
  Meters up to release 20 still link as before, with their older key.
- New `[link] allow_legacy` setting (default `true`). `false` refuses meters up to release 20; set it on every meter once
  all partners have updated.

### Changed

- Build and lint dependencies of the CI and Windows release workflows are pinned with hashes, and Dependabot keeps
  them up to date.
- Docs: a 14-day acknowledgement target for vulnerability reports, tests required for features and fixes, and README
  sections on reporting bugs and on the cryptography the meter uses.

## [20]

### Fixed

- Live link: when a partner's PC or connection stalled for a second or two right as the quest started, after a long
  stay in the gathering hall, the meter stopped waiting for that partner too early and the start of the quest was not
  merged exactly. It now waits for the partner's data, still at most 3 seconds.
- Live link: the last data a partner sent before leaving a quest is kept until the meter has merged it, even when it
  arrives together with the partner's first lobby data.
- Live link: a small correction of the stream alignment could pair an older partner reading after a newer one and count
  damage twice, which failed the merge check.
- A `config.toml` that is not valid UTF-8 no longer stops the `[ui]` settings from loading; all defaults are used, as for
  other invalid files.
- The best-time comparison ignores partial records (joined late or cut short), like the analysis already did.
- `tools/link_synth.py --help` described only two consoles; it supports two to four.
- The multi-meter link tests no longer depend on the speed or load of the machine.

## [19]

### Added

- Live link for up to four players. The hub accepts many connecting meters (`max_peers`, default 16) and passes each
  console's data on within your party, so every meter combines all consoles and saves the same exact result. Anyone with
  the same key can join without changes on the hub. Older meters still connect but only merge with the hub.
- The title bar chip shows one green square for each merged partner, and its tooltip lists the partner names.
- `Link: full` is shown when the other meter has no room for more connecting meters.
- Area numbers for the three Tower maps and Snowy Mountains Peak.

### Fixed

- A record started after reopening the meter mid-quest is checked from its first HP reading, so it no longer fails the
  merge check.
- When a partner dropped while their console owned the monster, part of the damage could be counted twice.
- A partner stream that starts mid-quest is now aligned to the quest timer straight away, which removes occasional
  merge-check failures after a reconnect.

## [18]

### Added

- Area numbers for every map with a numbered minimap (24 maps, 209 area ids), so the HP block shows the boss's area
  on all of them. Tower and Snowy Mountains Peak are not covered yet.

## [17]

### Fixed

- A quest that ends after three carts is saved as FAIL, not as abandoned (the game sets the same end byte for both).
- Updater: when Windows (Smart App Control or another App Control policy) blocked the restart of the freshly
  installed meter, the update helper crashed with a traceback and the user thought the update had failed. The helper
  now retries through the shell and, if that is blocked too, shows "MHFU Meter was updated to vN. Windows blocked the
  automatic restart. Open MHFU Meter again." The update stays installed, a blocked restart does not count as a failed
  start, and the next start you make finishes it. The meter logs "updated to vN" once after an update.
- Live link: the connection dropped mid-quest with "frame outside the limits" when the partner's meter read at a
  stale game pointer or dumped a block that ran past the end of RAM. The receiver now drops such events instead of
  closing the connection, and the sender no longer sends them, so the meter links cleanly with v10 to v16 as well.
- Live link: when the partner's stream stopped in the middle of a quest, a partner hit whose HP drop had not been seen
  yet was counted a second time, so the merge check failed ("hits 2517 vs HP lost 2485") and the local result was
  saved instead of the merged one.
- "icon extraction failed:" was logged with no reason. It now always names the error, and says how to set `iso_path`
  when no game ISO is found.

## [16]

Release 15 was never published (its Windows build failed while writing these notes), so this is the first
release with the changes below.

A redesign of the meter panel (default Skada theme), plus maintenance fixes. Other themes get the same layout with their
own colours. Records, the live link and the updater are unchanged, so v15 links with v10 to v14.

### Fixed

- Live link: when the monster changed owner in the same frame as a hit (or a frame of the partner's stream was skipped
  or repeated by the alignment), the merged record could count that hit twice, once for the player and once as "Other",
  and then fail its check and fall back to the local record. The merge now tracks each console's own hits until their
  HP drop is seen, counts the old owner's last hit across the hand-over, and no longer mistakes a hit that arrives
  together with a takeover for an `acc[]` re-sync.
- Compact mode showed a DPS slightly different from the Damage table (25.1 against 25.4). Both now use the same
  computation.
- `tools/release_notes.py` no longer fails on the Windows build when the changelog has a character outside the
  console code page.
- `tools/render_food.py --help` printed a crash instead of the usage.
- Kitchen view: a Felyne chef name that does not decode cleanly now shows "Chef N" instead of unreadable text.

### Changed

- The monster's target is a tag with an eye and the hunter's name, first on the line under the HP bar: filled with the
  hunter's colour when the monster is after you, outlined for your partner or the Felyne. It replaces the old arrow and
  name.
- Rage is one red "Enraged 0:22" tag at the right of that line, and a capturable monster shows a green "Capture" tag.
- Stun, Tranq, Poison, Sleep and Paralysis are small bars, three per row, with "51 / 80" inside. A triggered status
  fills its bar and says "Stunned", "Poisoned", "Asleep", "Paralyzed" or "Tranquilized".
- During a quest the row of chips is gone. Carts, the quest time next to your best clear ("00:30  best 00:46") and a
  small green link square sit in the title bar; "Link lost" in amber replaces the square when the link drops. Short
  notices such as "Copied" show for 1.5 s where the segment selector is. A saved quest keeps its chips row.
- Damage table: only hunters and the Felyne are ranked and listed first. Monster and Poison come below, dimmed and
  without a number. Poison is violet everywhere in the Skada theme, so it no longer shares the first hunter's green.
- Opening a hunter's attacks (or any other drill-down) during a quest keeps the monster's HP bar and its line visible.
- Parts: ochre bars with white text, a green "Broken" / "Broken x2" tag, a dark "70 / 100" tag and a white durability
  line at the bottom of the row.
- Timeline: legend under the HP graph with a shape per event (diamond for a break, square for a stun, circle for a
  status, triangle for a cart), readable "100%", "50%" and "0%" labels, a damage graph of the hunters only with their
  totals, and square boxes.
- History: the quest time is large at the right of each row, a coloured edge shows the outcome, the fastest clear of
  each monster is marked "Best" in gold, the date is on the second line and carts are red. Your name is no longer
  repeated on every row.
- Compact mode is the monster's HP bar with its name, percentage, the target tag, and your damage and DPS.
- End of quest: a "Quest clear 0:43" banner (red for a failed quest), the monster, carts and "New best - 0:03 faster"
  or "0:12 slower than best 0:46", the damage table with a Total row, and a line with the biggest hit, stuns and broken
  parts.
- The player tooltip says "Hit count may be low" when some of that player's hits come from drops synced from the
  partner's console without the live link (damage totals stay exact). Documented in
  `docs/internals/damage-attribution.md`.
- When no game ISO is found for the weapon icons, the meter logs once how to set `[icons] iso_path` in `config.toml`.
  Documented in `docs/configuration.md` and `docs/windows.md`.
- Removed unused constants and helpers left by earlier refactors.

### Added

- Regression tests for live-link hand-overs at and around the frame of a hit, plus a randomized hand-over test (slow
  suite).
- Unit tests for the kitchen decoder: translated (UTF-8) names with accents, rejection of garbage bytes, and failing
  closed on unreadable or unknown data.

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
- Skada theme and a theme system for the panel views.
- Quest history: automatic saving, show, compare, pin, note, delete and prune commands.
- Live link: two meters connect peer to peer and merge both consoles into exact numbers, with reconnect and partial
  quest records completed from the partner.
- Windows auto-updater from GitHub Releases: checksum verified, asks before installing, swaps through a helper and rolls
  back after crashed starts.
- Weapon icons extracted at runtime from the user's own game ISO (`extract-icons`). No game assets are shipped.
- Felyne kitchen view.
- RAM recording and replay (`record`, `replay`) and `selfcheck` against an independent oracle.
- Bundled font "Archivo Meter Condensed" (SIL OFL 1.1).

[1.0.0]: https://github.com/Freidertp/mhfu-meter/releases/tag/v25
[24]: https://github.com/Freidertp/mhfu-meter/releases/tag/v24
[23]: https://github.com/Freidertp/mhfu-meter/releases/tag/v23
[20]: https://github.com/Freidertp/mhfu-meter/releases/tag/v20
[19]: https://github.com/Freidertp/mhfu-meter/releases/tag/v19
[18]: https://github.com/Freidertp/mhfu-meter/releases/tag/v18
[17]: https://github.com/Freidertp/mhfu-meter/releases/tag/v17
[16]: https://github.com/Freidertp/mhfu-meter/releases/tag/v16
[14]: https://github.com/Freidertp/mhfu-meter/releases/tag/v14
[13]: https://github.com/Freidertp/mhfu-meter/releases/tag/v13
[12]: https://github.com/Freidertp/mhfu-meter/releases/tag/v12
[11]: https://github.com/Freidertp/mhfu-meter/releases/tag/v11
