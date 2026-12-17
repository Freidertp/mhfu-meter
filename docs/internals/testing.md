# Testing

Test tiers, commands, environment gates and what CI runs, for contributors. Tests use `unittest` (no pytest needed); run
everything from the repository root. [CONTRIBUTING.md](../../CONTRIBUTING.md) links here.

## Layout

| Directory | Contents | Needs |
|---|---|---|
| `tests/unit/` | Pure Python, fast: tracker, analysis, combat log, poller, names, ammo, attacks, paths, position, anchor, fonts (files), Windows backend with a fake Win32 API, updater (`test_update`; `test_update_http` runs the HTTP client against a local server), command line (`test_cli_commands`: history, show, pin, note, delete, prune, compare, replay and the live-view routing with fake hosts), text view and Linux memory backend (`test_textui_mem`, against a fake `/proc` and a fake RAM file), Hyprland integration (`test_hypr`: pure parsing plus a fake Hyprland socket pair driving `Watcher`), `test_visibility`, `test_layers` (module boundaries), `test_malformed_input` (regressions for bugs the fuzz tests found), the fuzz tests `test_fuzz_*` ([Fuzzing](#fuzzing)) | nothing; the fuzz tests skip without `hypothesis` |
| `tests/integration/` | Anything multi-component or needing a toolkit: GTK/cairo rendering (`test_ui_*`, `test_kitchen`, `test_isoicons`, `test_link_ui_status`, `test_fonts_pango`, `test_ui_tooltip`), Qt host and text backend (`test_qt_host`, `test_textengine`), engines over localhost and the multi-partner hub, merge and labels (`test_link_two_engines`, `test_link_reconnect`, `test_link_reconnect_merge`, `test_link_hub`, `test_link_merge_multi`, `test_link_multi`, `test_link_engines_multi`), recording format and replay (`test_ram_recording`, `test_recording_stream`, `test_ammo_recording`), `test_selfcheck` | GTK4 + PyGObject, PySide6 (Qt modules skip without it) |
| `tests/e2e/` | End-to-end validation against the oracle (below) | GTK4 + PyGObject |
| `tests/support/` | Shared helpers, no tests: `builders` (tracker samples, monsters, hunters), `fakes` (fake PSP memory), `hitlog` (analysis log builders), `frames` (random recording frames), `capture_adapter` (jsonl hit log to `Sample`s), `data` (local data paths), `slow` (the `@slow` decorator), `fuzz` (Hypothesis budgets) and `fuzz_strategies` (shared strategies), `link_v18` and `link_v20` (v18 and v20 live-link meters, protocols 1 and 2, for compatibility tests) | |

`tests/unit/test_layers.py` parses the sources with `ast` and enforces two rules: modules outside `mhfu_meter/ui` never
import `mhfu_meter.ui`, `gi`, `cairo` or `PySide6` (listed exceptions: `isoicons.py` uses cairo, `__main__.py` imports
the UI entry points), and `oracle.py` imports none of `tracker`, `engine`, `analysis`.

## Running

```
python3 -m unittest discover                       # default run: about 790 tests, a few minutes; skips depend on local data and PySide6
MHFU_SLOW=1 python3 -m unittest discover           # adds the slow tier (long; used by the full CI tier and before every release)
python3 -m unittest discover -s tests/unit -t .    # unit tests only (seconds)
python3 -m unittest tests.integration.test_ui_themes -v    # one module
python3 -m unittest discover --durations 20        # slowest tests
```

The default run skips the slow tests: full theme x mode sweep, the real-recording replays (heavy bowgun breakdown, link
merge with a real two-player recording) and the recording tiers of the end-to-end suite. `MHFU_SLOW` also widens
`test_link_engines_multi`'s randomized ownership sweep from 3 seeds to 25. Mark a test slow with `@slow` from
`tests/support/slow.py` (it is `unittest.skipUnless(MHFU_SLOW == "1", ...)`). A test taking more than about 10 s belongs
there.

| Variable | Effect |
|---|---|
| `MHFU_SLOW=1` | Run the slow tests |
| `MHFU_FUZZ_SCALE=n` | Multiply every fuzz test's example budget by `n` (default 1, or 10 with `MHFU_SLOW=1`) |
| `QT_QPA_PLATFORM=offscreen` | Set by the Qt tests themselves; needed in CI for any Qt run |
| `MHFU_TEXT=pango\|qt` | Force the text backend |
| `MHFU_E2E_VERBOSE=1` | e2e: print every passed and skipped check id |
| `MHFU_E2E_PNG_DIR=dir` | e2e: keep the PNG snapshots (2x, one per mode x segment x drill-down; default is a temp dir, removed afterwards) |

## Fuzzing

The parsers that read untrusted input are fuzzed with property-based tests ([Hypothesis](https://hypothesis.readthedocs.io/)),
which gives the project dynamic analysis of its own code on every CI run. The tests are in `tests/unit/test_fuzz_*.py`
and need the `dev` extra (`pip install -e ".[dev]"`); without `hypothesis` they skip with a clear reason.

| Module | Target | Properties |
|---|---|---|
| `test_fuzz_link` | `recv_msg`, `MsgReader.read`, `pack_msg`: framing over arbitrary bytes and chunking | Same messages and same error as a simple reference parser; `LinkError` is the only exception; the size limit holds; pack and read round-trip |
| | `parse_hello`, `make_hello`, `handshake` against a hostile peer | Only `LinkError` (or `OSError` on the socket); an accepted hello has a 16 byte nonce, a printable name of at most 32 characters, a valid `mid` and protocol; round-trip |
| | `unpack_json_z`, `pack_json_z` | Never raises, `None` on damage or over `MAX_RECORD_INFLATE`; round-trip |
| | `parse_peers` (relay roster) | Only `LinkProtocolError`; accepted rosters respect the caps, slot and id uniqueness |
| | `frame_ok`, `sanitize_frame`, `Inbound.decode`, `PeerPipeline` | Only `zlib.error`, `StreamError` or `LinkError`; sanitized events stay inside the RAM window; mutated real frames reach the poller without any other exception; inflate bombs are refused |
| | `Conn._reader` with `RECORD`, `WANT`, `PEERS`, `RDATA`, `RGAP`, `INFO`, `PING`, `DATA` messages | The reader never reaches its catch-all `receiver error` branch |
| `test_fuzz_ramrec` | `FrameEncoder`, `StreamDecoder`, `SparseImage`, `RecordingReader` | Round-trip with any chunking; damaged or truncated streams give a frame prefix or `StreamError`, never another exception; chunking never changes the result; `meta` is always a dict |
| `test_fuzz_records` | `questsync.quest_key`, `clean_key`, `same_quest`, `valid_record`, `adopt`; `Store` | No exception for any JSON shape (NaN, huge numbers, wrong types); keys are finite and capped; adoption does not mutate the peer record; corrupt files never break listing; unsafe ids never load |
| `test_fuzz_config` | `load_config`, `ui.settings.load`, `LinkConfig.peer_addr` | Any TOML or bytes give a config inside the documented ranges (NaN, infinity, wrong types); the token never shows in `repr` |
| `test_fuzz_kitchen` | `kitchen.Decoder.read`, `Mem.cstr`, `SnapshotReader`, the text helpers | Garbage and half-valid game memory give `None` or a state that every formatter accepts |
| `test_fuzz_update` | `parse_release`, `GitHubClient.latest`, `parse_checksum`, redirect handling, `safe_extract`, `load_state` | Only `UpdateError` or `InstallError`; the token is never sent to another host and redirects stay on https and bounded; extraction stays inside its folder |

Budgets are set by `tests/support/fuzz.py`. Every test declares its example count with `@fuzz.budget(n)`. The settings
are fixed so a run is reproducible and leaves nothing in the repository: `derandomize=True`, `database=None`, Hypothesis's
storage directory moved to the system temp folder (no `.hypothesis/` directory, which `.gitignore` lists anyway) and a
3 s deadline per example (6 s or more for the pipeline tests).

| Tier | Budget | Time |
|---|---|---|
| Default (fast CI tier) | `n` examples per test, 20 to 300 | about 25 s for all fuzz tests |
| `MHFU_SLOW=1` (full tier) | 10 times `n` | several minutes |

Raise the budget with `MHFU_FUZZ_SCALE`, for example `MHFU_FUZZ_SCALE=100 python3 -m unittest tests.unit.test_fuzz_link`.
Runs stay deterministic. A failure prints the minimal input and a `@reproduce_failure` line; turn the input into a plain
regression test in `tests/unit/test_malformed_input.py` (no Hypothesis) together with the fix. Some findings depend on
the Python version (the JSON parser's recursion limit differs between 3.12 and 3.14), so also run the fuzz tests on the
oldest supported interpreter.

## Live link tests

The `tests/integration/test_link_*` modules run the link, the merger and real `Engine` instances over localhost sockets
and compare the merged result with the exact synthetic truth from `mhfu_meter/linksynth.py` (protocol and merge:
[live-link-protocol.md](live-link-protocol.md); recipe for trying it by hand: [recordings.md](recordings.md)).

| Module | Covers |
|---|---|
| `test_link_two_engines` | `ConfigTests` (port, enabled, key, `peer_addr`, `allow_legacy` default `false` and parsing; `max_peers` is not tested here). `KeyTests` (scrypt key, legacy key, per-protocol cache, refuse-legacy hello). `HandshakeMatrixTests` (this build with itself, v20 and v18 in both roles, wrong key with an old peer, `allow_legacy = false` refuses v20 and v18, the default refuses them in both roles, the `BYE` reason an old meter classifies as a version refusal, new with new on protocol 3 for every `allow_legacy` combination, legacy MAC on protocol 3 fails). `LegacyRefusedTests` (`legacy_refused` flag, `Link: partner outdated` label and error, cleared on connect). `HandshakeTests` (right and wrong key, version mismatch, protocol ranges, old-build hello, scanner that is not a meter, message size cap, partial message kept across a read timeout). `PeerPipelineTests` (mid-stream start, sender offline, frame limits, out-of-range events dropped, sent frames pass the old receiver check). `BadReadOverConnTests`. `MergeTests` (exact on both sides, index mapping by name, hand-over gaps, latency and timer skew, partner drop, different party not merged; the hand-over sweep and random hand-overs are slow). `EnginePairTests` (both meters save the same record, cut connection recovers, sender never blocks). `EngineLinkInfoTests`, `UpdateNeededTests`. `RealRecordingTests` (slow; needs a local recording) |
| `test_link_hub` | `HelloTests` (constants, `mid`, negotiated protocol, full message), `NegotiationTests` (v18, v20 and new dialers and hubs, a hub relaying between v20 and new, `allow_legacy = false` on the hub and on a dialer, the default config refusing a v20 or v18 dialer and hub with the old meter ending in `update_needed` and the new one in `legacy_refused`, new with new on the default, `legacy_refused` cleared once `allow_legacy` is set and the partner connects, self connection), `OldInteropTests` (an old meter gets no relay messages), `FullHubTests` (refusal, existing partners untouched, same `mid` replaces, gate unit test), `MeshTests` (three and four meters, drop and rejoin, idle meter, two parties), `OwnerTests` (direct beats relayed, generation change on restart, unique `mid`-less ids), `MalformedTests` (bad `PEERS`, `RDATA`, `RGAP` close with `BYE`) |
| `test_link_merge_multi` | The N-source merger without sockets: three and four consoles, index permutations, hand-over gaps, partner drops, other party ignored, six sources, `live_names()`, partners stalled for seconds (at the quest start after a long idle time, mid-quest), buffered quest data kept past an idle sample, lookup time never going back, seeded random ownership plans (20 by default, 320 more with `MHFU_SLOW=1`) |
| `test_link_engines_multi` | Three to four engines over sockets: ownership switching, mid-stream start, drops of dialer and hub-side connections (owner or not), an old meter mixed in (`tests/support/link_v18.py`), a v20 meter mixed in (`tests/support/link_v20.py`), a full hub refuses the next dialer, two parties and an idle meter, random plans (3 seeds by default, 25 with `MHFU_SLOW=1`). Runs with the product's merge timeouts (see below) |
| `test_link_reconnect` | Partial records (`TrackerPartialTests`), same-quest matching, adoption of the complete record, the record wire messages, and a restart mid-quest that ends with one complete record on both meters |
| `test_link_reconnect_merge` | No double count after a partner drops with unmatched hits, a late-joined merged record passes the check, `check_record` uses the first HP point of a partial start, a partial hunter list after reconnect is not merged |
| `test_link_multi` | Chip labels (`LinkLabels`: one, merged names, none merged, "and N more", three-square cap, full, off), routing (`LinkRouting`: source id in the engine step, `peers` in the record's link dict), chip drawing (`LinkChipUi`: squares widen, full chip) |
| `test_link_ui_status` | The title-bar chip: connected, square left of the gear, "Link lost", `Link: partner outdated` with its hover note, unconfigured, no key |

`test_link_engines_multi` replays recordings about ten times faster than real time, so a tenth of a second of CPU
starvation would be a second of replay time. To keep the outcome independent of the machine's load, its harness keeps
every replay in step in replay time, not wall time:

- No meter steps more than `SKEW_S` (0.3 s) of replay time ahead of another one that is still running.
- No meter steps more than `SKEW_S` ahead of what each partner's link has received from it (on the current connection).
- When a replay ends, the meter keeps feeding its merger until it has received every partner stream to its end, then
  finishes. Without this, the end of the quest was merged without the partners' last seconds.
- The drop tests hold the cut meter's reconnection until a fixed replay time (21 s) instead of relying on the one-second
  redial backoff.
- The synthetic plans start hitting at 3 s into the quest. The hub relays a partner only after it has seen hunter names
  from both sides, which happens only inside a quest, and a relayed stream is readable from the sender's next full RAM
  dump (every second), so the first second or two of the first quest of a party are not relayed, by design.

A meter that waits more than 30 s of wall time for the others fails the test with a clear message instead of
continuing out of step.

`python3 -m mhfu_meter selfcheck` is the live counterpart of the oracle: it compares the running meter with the oracle
while you play and logs differences (`mhfu_meter/selfcheck.py`; it needs a running game, so no test depends on it beyond
`tests/integration/test_selfcheck.py`).

## Local data

Recordings in `recordings/` and captures in `captures/` (jsonl hit logs, `captures/kitchen/` RAM snapshots) are large,
personal and not part of the repository. Tests that need them skip themselves when the data is absent: `test_tracker`,
`test_combat_log`, `test_ram_recording`, `test_recording_stream`, `test_kitchen`, `test_ammo_recording`, the
real-recording class of `test_link_two_engines`, and e2e tiers C, S and R. A fresh clone therefore runs the pure-Python
tests, the demo-engine UI tests and the e2e scenario tier. `DemoEngine` (`mhfu_meter/demo.py`) supplies deterministic
synthetic quests for most UI tests; `DemoEngine(skip=N)` starts N demo seconds into the cycle.

Record your own with `python3 tools/record_ram.py` (see `recordings.md`); `tools/synth_recordings.py` and
`mhfu_meter/ramsynth.py` turn captures into synthetic RAM recordings (`recordings/synthetic/`).

## Continuous integration

`.github/workflows/ci.yml` has two tiers; a newer run on the same ref cancels the older one.

| Tier | When | What |
|---|---|---|
| Fast | Every push and pull request | Jobs `lint` and `test`, aiming for under 5 minutes |
| Full | Weekly (Mondays), on demand (`workflow_dispatch`, input `full`, default true) and in every release | The same lint and the slow tests under coverage |

| Job | Steps |
|---|---|
| `lint` (Python 3.13) | `ruff check .`, `ruff format --check .`, `mypy`, `python tools/check_public.py` (tracked files contain no personal data), `python tools/check_links.py` (relative Markdown links and anchors resolve), and `zizmor`, a security linter for the GitHub Actions workflows; pinned `ruff==0.17.7`, `mypy==2.4.1` |
| `test`, fast tier (Ubuntu 24.04, xvfb, system PyGObject/GTK4) | Installs `hypothesis` from `.github/requirements-test.txt` (hashes pinned, generated with `uv pip compile --python-version 3.12 --universal --generate-hashes`), then `xvfb-run -a python3 -m unittest discover`, without `MHFU_SLOW` and without coverage. Qt tests skip (no PySide6) |
| `test`, full tier | `MHFU_SLOW=1` under coverage, including the multi-engine live link fuzz and the hand-over sweeps; the coverage report is written to the job summary |

`.github/workflows/windows-build.yml` runs the portable subset on Windows with Qt offscreen: `tests.unit.test_mem_win`,
`tests.unit.test_paths`, `tests.integration.test_recording_stream`, `tests.integration.test_link_two_engines`,
`tests.integration.test_link_reconnect`, `tests.integration.test_qt_host`, `tests.unit.test_update`. Its `checks` job
calls the CI workflow with the full tier, and a release is published only when the Windows build and the full tier
both pass ([release-process.md](../release-process.md#what-the-release-workflow-does)). If a flaky test fails the
full tier, use "Re-run failed jobs" on the release run.

Two more workflows scan the repository: `CodeQL` (`.github/workflows/codeql.yml`, Python and GitHub Actions, on pushes
to `main`, pull requests and weekly) and `Scorecard` (`.github/workflows/scorecard.yml`, OpenSSF Scorecard on pushes to
`main` and weekly).

Local lint and type check: `pip install -e ".[dev]"`, then the same commands as the `lint` job. Coverage locally:
`python3 -m coverage run -m unittest discover && python3 -m coverage report`.

## End-to-end validation: game bytes to painted text

Chain under test: RAM bytes, `Poller`, `Tracker`, snapshot / saved record, `analysis`, `views`, painted strings.

The yardstick is `mhfu_meter/oracle.py`. It imports none of those stages, keeps its own offsets table (copied from the
spec) and derives what happened from the raw fields alone. `oracle.compare()` checks pipeline output against it.
`tests/e2e/ui_probe.py` records every string the painter draws (text, position, width, alignment, weight, whether it was
ellipsized, weapon icon keys) by wrapping `Painter.text`/`icon` while each view is measured, grouped by
`mode/segment/drill` and by visual row (strings with the same y); `tests/e2e/uicheck.py` asserts them. Numbers are
formatted independently of the views in the checker (thousands separators for the "full" pref), and every mismatch names
the view, the displayed text and the raw oracle value (`Mismatch.detail`).

| File | Role |
|---|---|
| `harness.py` | Feeds the real Tracker and the Oracle from the same Samples; returns a `Run` (live snapshot just before the end, the ended snapshot, the saved record) |
| `scenario.py` | A generated ~150 s hunt with everything old captures lack (status buildup, stun and poison procs, part breaks, enrage, capture thresholds, monster target, names, weapons, a faint, ...), also laid out as raw game RAM (`Ram`, `to_ram`) so the oracle's raw decoder is checked against its Sample decoder |
| `ui_probe.py` | Painter capture: `render_views`, `make_state`, `row_with`, tooltips per action (`Views.tips`) |
| `uicheck.py` | `check_ui(views, truth, pipeline, kind)`: title bar and chips, HP block, status bars, every view, drill-downs, tooltips |
| `test_e2e.py` | The tiers below plus mutation tests |

Tiers:

| Tier | Input | Notes |
|---|---|---|
| C | `captures/*.jsonl` to Samples to the real Tracker; the oracle reads the same Samples | fields a capture lacks are skipped with a reason |
| Scenario | generated hunt, as Samples and as raw RAM | always runs, needs no local data |
| S | `recordings/synthetic/*/` (captures re-encoded as RAM), real Poller | the oracle reads an image of exactly the bytes the Poller read, so both see the same frames |
| R | `recordings/<timestamp>/` real RAM recordings | PNGs go to `recordings/<timestamp>/e2e/`; a recording still being written is skipped |

The UI checks run under two themes' layouts (`glassmin_a`, the reference for result ids, and `skada`, which merges a
row's numbers into one cell like `738 (25.4, 61.7%)`; `uicheck.cells()` unfolds them). Mutation tests prove the checkers
work: `test_record_mutations`, `test_log_mutations`, `test_ui_catches_wrong_numbers` (a mutated number must be caught
under every layout) and `test_clipped_numbers_are_flagged`.

### What is checked (coverage)

Columns: where it appears, the pipeline field, check ids, exactness, tiers (C captures, S synthetic, R real; "scenario"
= generated hunt) and what a real hunt needs to exercise it. The raw game values each check reads are in the memory
documentation.

| On screen | Pipeline | Check ids | Exactness | Tiers; needs |
|---|---|---|---|---|
| Title bar time | `quest.elapsed_s`, `record.duration_s` | time.elapsed, ui.title.time | 0.1 s, then floored to mm:ss | C S R |
| Title bar mode, segment | segments from `log.monsters` | ui.title.mode/segment | exact | C S R |
| Chip `Carts n` | `quest.carts`, `log.faints` | carts.*, ui.chip.carts | exact; faint times 0.01 s | C S R; a faint (reward cross-check needs live captures or real) |
| Chip CLEAR / FAIL / ENDED | `quest.outcome` | outcome, ui.chip.outcome | exact | C S R; a clear, a fail, an abort |
| Chip `Record +m:ss` | compare / history | ui.chip.record | exact string | C (fabricated history); real history |
| Saved record lead `mm-dd HH:MM Target` | `started`, `targets` | ui.chip.lead | exact | C S R |
| HP block: name, `cur / max (pct%)`, DEAD | `monsters[]` | mon.final, ui.hp.* | exact (pct 0.1) | C S R |
| HP block: ENRAGED | `monsters[].enraged`, `log...rage` | rage.intervals, ui.hp.enraged | intervals 0.2 s | C (live captures) S R; an enrage |
| HP block: CAPTURE ticks | `limp_pct`, `capture_pct`, `capturable` | capture, ui.hp.capture | exact | scenario, R; a monster near 20 % HP |
| Poison ticks credited to the poisoner | `log.hits[].dot`, `est` | poison.credit, poison.share | credit within the HP lost; share +-1 HP | S R; a poisoned monster |
| HP block: POISON `-> name` | `poisoned`, `target` | ui.hp.poison/target | exact | scenario, R |
| HP block: status bars | `log.monsters[].status` | status.values, ui.hp.bars | exact | scenario, R |
| Damage rows: name, bold, weapon icon | `sources[]`, `log.hunters` | hunter.*, src.*, ui.damage.* | exact; defaults `You` / `P<n>` | names, weapons: scenario, R |
| Damage per hunter | `sources[].damage` | dmg.hunter_est/raw, dmg.max_hit | raw exact; damage +-(hits+2) per monster, minus overkill; remote-owned damage is an estimate (`~`) | C S R; remote-owned only in R multiplayer |
| Total row | `totals.damage` | dmg.total, dmg.pre, dmg.all | exact; pre-start seeding loses at most 1 per hunter | C S R |
| %, DPS | `sources[].pct/dps` | src.pct, src.dps | 0.1 %; DPS from the oracle window | C S R |
| Damage hover tooltip | `sources[]` | dmg.hits, src.hits/max, ui.tooltip.* | hits exact; max +-2; avg and crit not cross-checked | C S R |
| Attacks drill | `log.hits` | ui.attacks.* | rows sum to player damage; hits = acc frames + synced hits; gunners get per-ammo rows | C S R; multiplayer for synced |
| Hits: ammo | `log.hits[].ammo` | ammo.hits | ammo loaded at the hit or up to 0.6 s before | R (gunner) |
| Parts: rows, `broken xN` | `log.monsters[].parts`, `events` | parts.*, ui.parts.* | exact; times 0.01 s | scenario, R; a part break |
| Taken, Carts and drill-downs | `log.taken`, `faints` | taken.*, ui.taken.*, ui.carts.* | exact inside the quest window | C S R; a faint |
| Stun, Status | `status`, `events` | status.*, ui.stun.*, ui.status.* | exact; times to the second | scenario, R |
| Timeline | `log.monsters[].rage` | rage.intervals, ui.timeline.rage | count exact; p and avg up to the end-of-quest ambiguity | C S R |
| Hits last rows `(raw)` | `hits`, `log.hits` | ui.hits.raw | exact | C S R |
| Compare | `log.taken`, `faints` | ui.compare.* | exact | C S R; two players |
| Segments | `log` | ui.segments.* | totals add up | C S R |
| Any number | | ui.clipped | never ellipsized | C S R |

Not covered by an oracle: Activity (active %, weapon out), Areas (section ids), crit % and average hit, attack names,
session aggregation beyond one quest.

Multiplayer note encoded in the real-recording tests: a hit with no `acc[]` growth on this console is a `synced` log hit
(a Felyne's special attacks, or every hit while the partner's console simulates the monster); synced hits only appear in
that window and never as acc hits.

## Offscreen preview tools

No tool takes desktop screenshots: they render the real painter into cairo images with a generated earthy background (no
game art) so themes can be compared and documented. They need the GTK/Pango path (`mhfu_meter.ui.app`) and write under
`previews/`.

| Tool | Produces |
|---|---|
| `tools/render_screenshots.py [--gif] [--social] [--all] [--out DIR] [--theme NAME] [--scale N]` | The README images (`--out` default `docs/images/`): the six screenshots (default), `hero.gif` (`--gif`, needs ffmpeg) and the 1280x640 `social-preview.png` (`--social`), all from the demo engine; `--theme` defaults to `skada`, `--scale` to 2 |
| `tools/render_previews.py [--themes a,b] [--states damage,attacks] [--out previews] [--scale N] [--no-sheets]` | `previews/<theme>/<state>.png`, `previews/<theme>/overview.png`, `previews/compare_<state>.png`: every theme x a fixed set of panel states over the generated background |
| `tools/render_tooltip_previews.py [--themes ...] [--out previews/tooltip]` | `<theme>_damage_tooltip.png` and `<theme>_drilldown_tooltip.png`: the floating tooltip with the pointer on the first bar / first attack row |
| `tools/render_food.py [snapshot.bin] [out.png] [--hover N] [--style STYLE] [--more] [-v]` | The Food view from a kitchen RAM snapshot (`captures/kitchen/`); `--style` is a `[ui] food_style` value (default `list`); `--hover` takes a meal row number or `kind:N` such as `food_avoid:0` |

`tools/render_previews.py` composes each panel over the background at the theme's zoom and `--scale`; hover states are
set in state only (the floating tooltip is rendered by `render_tooltip_previews.py`).
