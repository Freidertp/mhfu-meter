# Testing

Tests use `unittest` (no pytest needed). They live in `tests/`; the end-to-end harness is in `tests/e2e/`.

## Running

```
python3 -m unittest discover            # everything, about 20 minutes
python3 -m unittest tests.test_themes -v    # one module
python3 -m unittest tests.e2e.test_e2e      # end-to-end validation, about 40 s
```

Run only the modules for what you touched while developing. The slow ones are the link tests (two engines replay recordings
over localhost) and the theme/UI tests that render every mode.

| Variable | Effect |
|---|---|
| `QT_QPA_PLATFORM=offscreen` | Set by the Qt tests themselves; needed in CI for any Qt run |
| `MHFU_TEXT=pango\|qt` | Force the text backend |
| `MHFU_E2E_FULL=1` | Enable the real-recording tier of `tests/test_link.py` |
| `MHFU_E2E_VERBOSE=1` | e2e: print every passed and skipped check id |
| `MHFU_E2E_PNG_DIR=dir` | e2e: keep the PNG snapshots (2x, one per mode x segment x drill-down; default is a temp dir, removed afterwards) |

## What the tests need

| Needs | Tests | Without it |
|---|---|---|
| Nothing (pure Python) | analysis, core, log, names, ammo (logic), weapons, kitchen logic, quest log, link merge/protocol, update, paths, position, anchor, mem_win (mocked Win32), ramrec, stream, ... | always run |
| GTK4 + PyGObject (`gi`) | Anything importing `mhfu_meter.ui.app` (it imports GTK modules): `test_themes`, `test_ui_skada`, `test_link_ui`, `test_partial_ui`, `test_poison_credit`, `test_quest_log`, `test_status_bars`, `test_names`, `test_weapons`, `test_kitchen`, `test_update` (UI parts), `tests/e2e/ui_probe.py`; `test_fonts` for the Pango family check | cannot be imported on a machine without GTK4/PyGObject |
| PySide6 (offscreen Qt) | `test_qt_host` (host, flags, input, tooltip, drag and position persistence, auto mode, `win_overlay` with a fake `user32`, host picking), `test_textengine` (Qt text backend: metrics, ellipsizing, pixels, transform, clip, halo, height parity with Pango) | module raises `SkipTest` |
| Pango | the Pango-parity test in `test_textengine` | skipped |
| Local RAM recordings in `recordings/` | `test_ammo` (heavy bowgun recording), `test_link` real-recording class (also needs `MHFU_E2E_FULL=1`), e2e tiers S and R | skipped |
| Local capture data in `captures/` (jsonl hit logs, `captures/kitchen/` RAM snapshots) | `test_core` live-capture cases, `test_log`, `test_ramrec` capture cases, `test_stream` (one capture), `test_kitchen`, e2e tier C | skipped (the e2e capture tier skips with "local capture data not present") |

Recordings and captures are large, personal local data and are not part of the repository. A fresh clone therefore runs the
pure-Python tests, the demo-engine UI tests and the e2e scenario tier, and skips the rest. `DemoEngine` (`mhfu_meter/demo.py`)
supplies deterministic synthetic quests for most UI tests; `DemoEngine(skip=N)` starts N demo seconds into the cycle.

Record your own with `python3 tools/record_ram.py` (see the memory docs); `tools/synth_recordings.py` and `mhfu_meter/ramsynth.py`
turn captures into synthetic RAM recordings (`recordings/synthetic/`).

## Test layout

| Area | Modules |
|---|---|
| Tracking and analysis | `test_core` (tracker: hits, monsters, pre-damage, quest end), `test_analysis`, `test_log` (combat log), `test_phase2` (statuses, parts, events, capture), `test_poison_credit`, `test_attacks`, `test_areas_comrade`, `test_felyne_rage_search`, `test_status_bars`, `test_poller_ids`, `test_weapons`, `test_ammo`, `test_names`, `test_selfcheck`, `test_kitchen` |
| Storage and sync | `test_quest_log`, `test_link`, `test_link_restart`, `test_link_ui`, `test_partial_ui` |
| Recording and replay | `test_ramrec`, `test_stream`, `capture_adapter.py` (jsonl hit-log to `Sample`s) |
| UI | `test_ui_skada` (Skada layout, clicks, menus), `test_themes` (every theme renders every mode/state, numbers never cut), `test_meter_core`, `test_textengine`, `test_qt_host`, `test_position`, `test_anchor`, `test_fonts`, `test_isoicons` |
| Platform | `test_mem_win` (Windows backend with a fake Win32 API), `test_paths`, `test_update` (versions, GitHub client, offer rules, updater end to end, safe extraction, swap) |
| End to end | `tests/e2e/` (below) |

CI (`.github/workflows/windows-build.yml`) runs the portable subset on Windows: `test_mem_win`, `test_paths`, `test_stream`,
`test_link`, `test_link_restart`, `test_qt_host`, `test_update`.

## End-to-end validation: game bytes to painted text

Chain under test: RAM bytes, `Poller`, `Tracker`, snapshot / saved record, `analysis`, `views`, painted strings.

The yardstick is `mhfu_meter/oracle.py`. It imports none of those stages, keeps its own offsets table (copied from the spec)
and derives what happened from the raw fields alone. `oracle.compare()` checks pipeline output against it.
`tests/e2e/ui_probe.py` records every string the painter draws (text, position, width, alignment, weight, whether it was
ellipsized, weapon icon keys) by wrapping `Painter.text`/`icon` while each view is measured, grouped by `mode/segment/drill`
and by visual row (strings with the same y); `tests/e2e/uicheck.py` asserts them. Numbers are formatted independently of
the views in the checker (thousands separators for the "full" pref), and every mismatch names the view, the displayed text and
the raw oracle value (`Mismatch.detail`).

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

The UI checks run under two themes' layouts (`glassmin_a`, the reference for result ids, and `skada`, which merges a row's numbers
into one cell like `738 (25.4, 61.7%)`; `uicheck.cells()` unfolds them). Mutation tests prove the checkers work:
`test_record_mutations`, `test_log_mutations`, `test_ui_catches_wrong_numbers` (a mutated number must be caught under every
layout) and `test_clipped_numbers_are_flagged`.

### What is checked (coverage)

Columns: where it appears, the pipeline field, check ids, exactness, tiers (C captures, S synthetic, R real; "scenario" =
generated hunt) and what a real hunt needs to exercise it. The raw game values each check reads are in the memory documentation.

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

Not covered by an oracle: Activity (active %, weapon out), Areas (section ids), crit % and average hit, attack names, session
aggregation beyond one quest.

Multiplayer note encoded in the real-recording tests: a hit with no `acc[]` growth on this console is a `synced` log hit (a
Felyne's special attacks, or every hit while the partner's console simulates the monster); synced hits only appear in that
window and never as acc hits.

## Offscreen preview tools

No tool takes desktop screenshots: they render the real painter into cairo images with a generated earthy background (no
game art) so themes can be compared and documented. They need the GTK/Pango path (`mhfu_meter.ui.app`) and write under
`previews/`.

| Tool | Produces |
|---|---|
| `tools/render_previews.py [--themes a,b] [--states damage,attacks] [--out previews] [--scale 2]` | `previews/<theme>/<state>.png`, `previews/<theme>/overview.png`, `previews/compare_<state>.png`: every theme x a fixed set of overlay states over the generated background |
| `tools/render_skada_previews.py [--out previews/skada] [--theme ...] [--scale 2]` | `previews/skada/*.png`: Damage and drill-down views of the Skada-style layout on real recordings replayed through the real pipeline (needs `recordings/`); also the open layout questions (drill-down columns, inline status, Total row) |
| `tools/render_tooltip_previews.py [--themes ...] [--out previews/tooltip]` | `<theme>_damage_tooltip.png` and `<theme>_drilldown_tooltip.png`: the floating tooltip with the pointer on the first bar / first attack row |
| `tools/render_food.py [snapshot.bin] [out.png] [--hover N] [--style list\|a\|b\|c] [--more] [-v]` | The Food view from a kitchen RAM snapshot (`captures/kitchen/`); `--hover` takes a meal row number or `kind:N` such as `food_avoid:0` |
| `tools/render_font_preview.py [--scores ...] [--fonts ...] [--out previews/fonts] [--top 3]` | Compares candidate fonts for the Skada theme against the current one: rendered meter, text strips, side-by-side sheets and a score page. Preview only: each candidate is a temporary theme variant registered in the process, product defaults are untouched |

`tools/render_previews.py` composes each panel over the background at the theme's zoom and `--scale`; hover states are set in
state only (the floating tooltip is rendered by `render_tooltip_previews.py`).
