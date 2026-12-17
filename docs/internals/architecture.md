# Architecture

This document is the entry point for contributors. It describes the layers of MHFU Meter, the module map, the data flow
of one poll tick, the threads and the files the meter writes. The meter is a read-only damage meter for Monster Hunter
Freedom Unite (`ULUS10391`) running in PPSSPP: it reads the emulator's RAM, attributes every point of damage to a hunter
and shows the result in a panel.

Two terms recur. The *panel* is the meter's on-screen window. The *game overlay* is a code module that the game loads
into RAM (`game_task.ovl` during a quest, `lobby_task.ovl` in the village); the meter reads its name to know where the
player is. The `overlay` command and the layer-shell `OVERLAY` layer keep their names.

| Topic | Document |
|---|---|
| Reading emulator memory | [memory-access.md](memory-access.md) |
| Addresses and structures | [memory-map.md](memory-map.md) |
| Damage attribution and quest tracking | [damage-attribution.md](damage-attribution.md) |
| Engine, snapshot schema, analysis, quest storage | [engine-and-analysis.md](engine-and-analysis.md) |
| Lookup tables (monsters, areas, weapons, ammo, attacks) | [game-data.md](game-data.md) |
| Live link: wire protocol, relay, merge, record sync | [live-link-protocol.md](live-link-protocol.md) |
| RAM recordings, replay, synthetic data | [recordings.md](recordings.md) |
| The panel: state, views, painting, hosts | [ui.md](ui.md) |
| Felyne Kitchen decoder | [kitchen.md](kitchen.md) |
| Windows auto-updater | [updater.md](updater.md) |
| Tests | [testing.md](testing.md) |
| Config keys and file locations | [../configuration.md](../configuration.md) |

## Layers

`tests/unit/test_layers.py` enforces two boundaries. Nothing outside `ui/` imports the UI or a GUI toolkit (the
exceptions are `isoicons.py`, which uses cairo, and the lazy host imports in `__main__.py`). `oracle.py` imports none of
`tracker`, `engine` or `analysis`, so it stays an independent check of the pipeline. By design (not enforced by a test),
`tracker.py` performs no I/O and takes monotonic time only from `Sample.t`; it also reads `Sample.wall` for quest ids
and timestamps.

```mermaid
flowchart TB
    subgraph L1["Memory access (read-only)"]
        mem["mem.py: PSPMemory (Linux)"]
        memwin["mem_win.py: WindowsMemory"]
        rep["mem_replay.py: ReplayMemory"]
    end
    poller["engine.Poller: RAM to Sample<br/>(addrs.py, model.py)"]
    tracker["tracker.Tracker: attribution, quest lifecycle"]
    engine["engine.Engine: poll thread, saving, snapshot()"]
    store[("store.py: quest JSON files")]
    analysis["analysis.py: tables from a log"]
    hosts["ui/: GTK host, Qt host<br/>textui.py"]
    link["link.py, merge.py, questsync.py"]
    oracle["oracle.py, selfcheck.py"]

    mem --> poller
    memwin --> poller
    rep --> poller
    poller -- "Sample" --> tracker
    tracker -- "finished record" --> engine
    engine --> store
    engine -- "snapshot()" --> hosts
    hosts --> analysis
    poller <-. "frames" .-> link
    link -. "merged samples" .-> tracker
    oracle -. "decodes the same RAM independently" .-> tracker
```

- `Engine` owns the poll thread and wires the pieces together. Hosts only call `Engine.snapshot()` and the quest-log
  methods.
- The link, the updater and the kitchen decoder are side modules. A failure in any of them degrades to local-only
  tracking and does not stop the engine.

## Module map

Package `mhfu_meter/`:

| Module | Role |
|---|---|
| `__main__.py` | CLI entry (`python3 -m mhfu_meter`). Commands and options: [configuration](../configuration.md#command-line-and-environment). Without a command it runs `auto` on Windows and `overlay` elsewhere. |
| `addrs.py` | Constants of the supported game build: RAM addresses, offsets, vtables. |
| `model.py` | Dataclasses passed between layers: `Sample`, `HunterS`, `MonsterS`, `NodeS`. |
| `mem.py` | `MemoryBase`, the `MemoryBackend` protocol and the Linux backend `PSPMemory`. `make_memory()` picks the backend per OS. |
| `mem_win.py` | Windows backend `WindowsMemory`. |
| `mem_replay.py` | `ReplayMemory`: feeds a `Poller` the exact bytes of a recording. `replay()` runs the pipeline over a recording directory. |
| `ramrec.py` | RAM recording format, frame encoder and decoder, `RecordingMemory` (a tap around any backend), `SparseImage`. Its frames are also the wire payload of the live link. |
| `ramsynth.py` | `SynthMemory`: lays `Sample` objects out as raw RAM so the real `Poller` can decode them. |
| `engine.py` | `Poller` (RAM to `Sample`) and `Engine` (poll thread, tracker, saving, link wiring, snapshot). |
| `tracker.py` | Attribution and quest lifecycle. `feed(Sample)` in; `snapshot()` and finished records out. |
| `analysis.py` | Pure analyses over a quest `log`: tables, segments, summary text. Works on live snapshots and saved records. |
| `store.py` | Saved quests: one JSON file per quest, pin and note metadata, trash, pruning. |
| `history.py` | Helpers for the quest-log view: paging, session line, best-clear marks. |
| `config.py` | `config.toml` loading for `[meter]`, `[names]`, `[link]`, `[update]`. Invalid values fall back to defaults. |
| `paths.py` | Per-OS config, data, state and cache directories, PPSSPP ini candidates. |
| `visibility.py` | `Visibility`: the show/hide state machine of `auto` mode. |
| `textui.py` | Plain terminal view (`text` command). |
| `demo.py` | `DemoEngine`: synthetic snapshots for developing the UI without the game (`--demo`). |
| `oracle.py` | Independent ground truth decoded from RAM with its own offsets table. Used by tests and `selfcheck`. |
| `selfcheck.py` | `selfcheck` command: runs a private engine next to the game and compares it with the oracle. |
| `link.py` | Live link transport: handshake, framing, relay, reconnect, threads. |
| `merge.py` | `LinkMerger`: merges the samples of all linked consoles into one tracker; the merged-record check. |
| `questsync.py` | Partial quest records and adopting a partner's complete record. |
| `linksynth.py` | Synthetic multi-console quest (ground truth plus each console's view) for link tests. |
| `names.py` | Monster species table. |
| `weapons.py` | Weapon class byte to canonical key and name. |
| `attacks.py` | Attack names from (weapon, motion value, damage type). |
| `ammo.py` | Bowgun ammo ids to names and status slots. |
| `areas.py` | Area labels from the game's internal area id. |
| `kitchen.py` | Read-only decoder of the Felyne Kitchen menu. |
| `isoicons.py` | Extracts weapon-class icons from the user's own ISO into a cache. Nothing from the game is bundled. |
| `version.py` | Build number and tag ([updater.md](updater.md)). |
| `update/` | Windows auto-updater: `github.py` (Releases client), `install.py` (staging, swap, rollback), `controller.py` (schedule, offer, boot record, CI self-test). |
| `ui/` | The panel, below. |

Package `mhfu_meter/ui/` (details in [ui.md](ui.md) and [themes.md](themes.md)):

| Module | Role |
|---|---|
| `core.py` | `MeterCore`: host-independent UI state, snapshot refresh, auto-mode visibility. |
| `frame.py` | Snapshot to a cairo-painted panel. |
| `views.py`, `compact.py`, `food.py` | One painter per mode (Damage, My attacks, Parts, Taken, Carts, Stun, Status, Activity, Areas, Timeline, Hits, Compare, History, Food), the compact one-line mode, the Food layouts. |
| `paint.py`, `textengine.py`, `fonts.py` | cairo primitives; text through Pango (Linux) or Qt (Windows); bundled fonts. |
| `uistate.py`, `settings.py` | UI state, preferences, hit-testing, actions; the `[ui]` and `[icons]` config. |
| `themes/` | Visual themes, one module each (`skada` is the default). |
| `tooltip.py`, `icons.py`, `style.css` | Tooltip rendering, weapon icons, GTK CSS. |
| `position.py`, `anchor.py` | Panel placement geometry and the saved dragged position. |
| `app.py`, `hypr.py` | Linux host: GTK4 with gtk4-layer-shell, Hyprland window tracking. |
| `qt_app.py`, `win_overlay.py` | Qt host (Windows, also usable on Linux via XWayland): tray icon, frameless always-on-top window, Win32 window styles. |

Outside the package: `tests/` (`unit/`, `integration/`, `e2e/`), `tools/` (recording, rendering and research helpers),
`packaging/windows/` (PyInstaller spec, exe entry point, updater smoke test), `.github/workflows/`, `systemd/` (user
service templates) and the git-ignored local data directories `captures/` and `recordings/`. Bundled fonts are in
`mhfu_meter/assets/fonts`.

## Data flow of one poll tick

```mermaid
sequenceDiagram
    participant E as Engine (mhfu-poll)
    participant P as Poller
    participant M as memory backend
    participant T as Tracker
    participant S as Store
    participant H as Host (UI thread)
    E->>P: poll()
    P->>M: read(addr, n), several small reads
    M-->>P: bytes or None
    P-->>E: Sample, or None while offline
    E->>T: feed(Sample), under Engine._lock
    T-->>E: finished quest records, if any
    E->>S: save(record)
    H->>E: snapshot(), under the same lock
    E-->>H: dict
    H->>H: views paint it
```

`Engine.step()` runs one tick. It polls, feeds the tracker (or `set_offline` when `poll()` returns `None`), runs the
link step when a link exists, saves finished quests and returns the time to wait. Any exception is caught into
`Engine.last_error`.

The `Poller` reads fast fields (monster HP, pending damage, attack node) on every poll in a quest and slow fields
(hunter list, quest timer, monster status blocks) every 25th poll; the loop runs at `poll_hz` in a quest, 8 Hz in the
village and 1 Hz without a game. The full cadence table is in
[memory-access.md](memory-access.md#poll-cadence-what-the-poller-reads). While not attached, the `Poller` retries every
`RETRY_S` (2 s) and reports `no_emulator`, `no_game` or `unsupported`. A `Sample` carries the monotonic clock `t`, the
wall clock, the game overlay name, quest timer, reward, quest state bytes, the local hunter index, the hunters and the
monsters. The Felyne Kitchen is decoded only in the village; a failure there leaves damage tracking untouched.

### With the live link

A meter with a valid, enabled `[link]` section builds its `Poller` on a `RecordingMemory` whose frame sink is the link,
so every RAM read is also sent to the partners. A hub relays each partner's frames to the other partners. Each partner's
frames, direct or relayed, are replayed through their own `Poller` (`link.PeerMemory`), merged with the local samples by
`LinkMerger` and fed to a second tracker. While `merger.active()`, `snapshot()` returns the merged tracker's view. At
the end of a quest `Engine._pick_records` pairs the local and the merged record and `Engine._choose` saves one. Wire
protocol, relay, merge and record sync are in [live-link-protocol.md](live-link-protocol.md); setup is in
[../link.md](../link.md).

## Threads

| Thread | Owner | Work |
|---|---|---|
| `mhfu-poll` | `Engine` | Loop: `step()`, then wait for the returned period. Holds `Engine._lock` while feeding the tracker. |
| UI thread | host | Calls `Engine.snapshot()` (takes the lock) and paints. |
| `mhfu-link-listen`, `mhfu-link-dial`, `mhfu-link-hs` | `Link` | Accept connections, dial with backoff, one short thread per incoming handshake. |
| `mhfu-link-rx`, `mhfu-link-tx` | each `Conn` | Decode partner frames; batch, compress and send local frames. |
| `mhfu-update` | `Updater` | Release check and download (packaged Windows build only). |

The engine thread never touches a socket. It appends frames to bounded queues and drains bounded queues.

`Engine._run` schedules against a monotonic deadline and resynchronises when it falls more than 1 s behind.

## Process model

The meter is one long-lived process.

- Linux: `python3 -m mhfu_meter auto`, typically as the systemd user service from `systemd/mhfu-meter.service`
  (installed by `install-service.sh`). Host: GTK4 with layer-shell.
- Windows: `mhfu-meter.exe` without arguments runs `auto` with a tray icon. Host: Qt. A lock file keeps a second copy
  from starting.
- `--host gtk|qt` or `MHFU_HOST` overrides the host; the selection order and fallback are in
  [cross-platform.md](../cross-platform.md#how-the-host-is-chosen).

`__main__._run_live` builds the engine (`link.make_engine` wires the link when `[link]` is valid and not disabled),
builds a `Visibility` for `auto`, calls `engine.start()`, runs the host and calls `engine.stop()` on exit.

### Auto mode (`visibility.py`)

`Visibility.update(snap, now)` returns whether the panel is shown and sets `mode`:

| Condition | Result |
|---|---|
| Food menu open in the village (`snap["kitchen"]["open"]`) | Visible, mode `food`. |
| Quest running with at least one large monster | Visible, mode `live`. |
| Emulator or game gone (`no_emulator`, `no_game`, `unsupported`) | Hidden. |
| Quest ended | Stays visible for `linger_s` (default 30 s). |
| After the linger, outside a quest, `idle_history` on and at least one saved quest | Visible, mode `history`. |
| Otherwise | Hidden. |

A new large monster cancels the linger. When the food menu closes, the village rules apply again. With
`auto_show = false` no `Visibility` is built and the panel is always visible. The saved-quest check is a cached
directory count (refreshed at most every 2 s).

## Files written

| File | Writer |
|---|---|
| `quests/<id>.json`, `trash/`, `quest-meta.json` | `store.py` (atomic writes). |
| `ui.json` (view preferences), `position.json` (dragged positions) | `ui/uistate.py`, `ui/position.py`. |
| `meter.log` | `packaging/windows/meter_main.py`, when the windowed exe has no console. |
| `selfcheck.log`, `selfcheck/` | `selfcheck.py`. |
| `icons/` (extracted weapon icons) | `isoicons.py`. |
| Updater files | `update/install.py`, `update/controller.py` ([updater.md](updater.md)). |

`config.toml` is read and never written. Directories per OS are in
[configuration.md](../configuration.md#files-and-directories). Weapon icons are optional: without an ISO the meter draws
vector icons.

## Safety properties

- The meter never writes emulator memory: the backends open the RAM read-only and send PPSSPP no state-changing message
  ([memory-access.md](memory-access.md)).
- Data received over the link is never executed and is stored only in an in-process memory image. Sizes are capped (see
  [live-link-protocol.md](live-link-protocol.md)).
- A failing link, kitchen decode, updater or merge degrades to local-only behaviour. Damage tracking continues.
