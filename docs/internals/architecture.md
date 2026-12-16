# Architecture

MHFU Meter is a read-only damage meter for Monster Hunter Freedom Unite (ULUS10391) running in PPSSPP. It reads the
emulator's RAM, attributes every point of damage to a hunter, and shows the result in an overlay. Related documents:

| Topic | Document |
|---|---|
| Engine, snapshot schema, analysis, quest storage | [engine-and-analysis.md](engine-and-analysis.md) |
| Live link (wire protocol, hub relay, merge, partial-record sync) | [live-link-protocol.md](live-link-protocol.md) |
| RAM recordings, replay, synthetic data | [recordings.md](recordings.md) |
| Windows auto-updater | [updater.md](updater.md) |
| User configuration | [../configuration.md](../configuration.md) |
| Reading emulator memory | [memory-access.md](memory-access.md) |
| Memory layout | [memory-map.md](memory-map.md) |
| Damage attribution | [damage-attribution.md](damage-attribution.md) |

## Layers

Imports point down the diagram only: `tracker.py` and `analysis.py` import no I/O or UI code, and `oracle.py` imports no
other package module. `tests/unit/test_layers.py` enforces the boundaries: nothing outside `ui/` imports the UI or a GUI toolkit (except
`isoicons.py`, which uses cairo, and the CLI's lazy host imports), and `oracle.py` stays independent of the pipeline it
checks.

```mermaid
flowchart TB
    subgraph L1["1. Memory access (read-only)"]
        mem["mem.py<br/>PSPMemory, Linux"]
        memwin["mem_win.py<br/>WindowsMemory"]
        rep["mem_replay.py, ramrec.py<br/>recordings, RecordingMemory"]
    end
    subgraph L2["2. Decoding"]
        poller["engine.Poller<br/>addrs.py, model.py"]
    end
    subgraph L3["3. Tracking and attribution"]
        tracker["tracker.Tracker<br/>pure, no I/O"]
    end
    subgraph L4["4. Analysis and storage"]
        analysis["analysis.py"]
        store["store.py, history.py"]
    end
    subgraph L5["5. Hosts"]
        gtk["ui/app.py<br/>GTK4 layer-shell"]
        qt["ui/qt_app.py<br/>Qt"]
        text["textui.py"]
    end
    mem --> poller
    memwin --> poller
    rep --> poller
    poller -- "Sample" --> tracker
    tracker -- "snapshot, record" --> analysis
    tracker -- "finished quest" --> store
    analysis --> gtk
    analysis --> qt
    analysis --> text
    store --> analysis
    link["link.py, merge.py, questsync.py"]
    upd["update/ (Windows build)"]
    oracle["oracle.py, selfcheck.py"]
    poller <-. "frames" .-> link
    link -. "merged samples" .-> tracker
    upd -.-> qt
    oracle -. "independent decode of the same RAM" .-> tracker
```

* `engine.Engine` owns the poll thread and wires layers 1 to 4 together; hosts only call `Engine.snapshot()`.
* `oracle.py` imports none of the decoding or tracking code. It decodes the same RAM with its own offsets table and is
  the yardstick for tests and `selfcheck` ([testing.md](testing.md)).
* The link, the updater and the kitchen decoder are side modules: a failure in any of them degrades to local-only
  tracking and never stops the engine.

## Module map

Package `mhfu_meter/`:

| Module | Role |
|---|---|
| `__main__.py` | CLI entry (`python3 -m mhfu_meter`). Sub-commands: `overlay`, `text`, `auto`, `history`, `show`, `delete`, `pin`, `unpin`, `note`, `prune`, `compare`, `record`, `replay`, `extract-icons`, `selfcheck`, `link-test`. No sub-command means `auto` on Windows and `overlay` elsewhere. |
| `addrs.py` | Constants of the supported game build: RAM addresses, offsets, vtables, overlay names. |
| `mem.py` | `MemoryBase` and the Linux backend `PSPMemory` (reads PPSSPP's shared-memory RAM file through `/proc/<pid>/fd`, opened read-only). `make_memory()` picks the backend per OS. |
| `mem_win.py` | Windows backend: asks the PPSSPP window for `Memory::base`, then `ReadProcessMemory` (read-only access rights only). |
| `mem_replay.py` | `ReplayMemory`: feeds a `Poller` the exact bytes of a recording; `replay()` runs the whole pipeline over a recording directory. |
| `ramrec.py` | RAM recording format, frame encoder/decoder, `RecordingMemory` (a tap around any backend), `SparseImage`. Also the wire encoding of the live link. |
| `ramsynth.py` | Builds synthetic RAM (`SynthMemory`) from `Sample` objects and records what the real `Poller` reads. |
| `model.py` | Plain dataclasses passed between layers: `Sample`, `HunterS`, `MonsterS`, `NodeS`. |
| `engine.py` | `Poller` (RAM to `Sample`) and `Engine` (polling thread, tracker, saving, link wiring, snapshot). |
| `tracker.py` | Pure attribution and quest lifecycle. `feed(Sample)` in, `snapshot()` and finished records out. No I/O. |
| `analysis.py` | Pure, stdlib-only analyses over a quest `log` (tables, segments, summary text). Works on live snapshots and saved records alike. |
| `store.py` | Saved quests: one JSON file per quest, pin/note metadata, trash, pruning. |
| `history.py` | Small helpers for the quest-log view (paging, session line). |
| `config.py` | `config.toml` loading for `[meter]`, `[names]`, `[link]`, `[update]`. Every problem falls back to defaults. |
| `paths.py` | Per-OS config, data, state, cache and PPSSPP ini locations. |
| `visibility.py` | Show/hide state machine of `auto` mode (pure). |
| `textui.py` | Plain ANSI terminal view (`text` command). |
| `demo.py` | `DemoEngine`: synthetic snapshots for developing the UI without the game (`--demo`). |
| `selfcheck.py` | `selfcheck` command: runs a private engine next to the game and compares it with `oracle.py` while you play. |
| `oracle.py` | Independent ground truth decoded straight from RAM, used by tests and `selfcheck`. |
| `link.py` | Live link transport: handshake, framing, threads, reconnect. |
| `merge.py` | Live link merge of the samples of up to four consoles (`LinkMerger`) and the merged-record check. |
| `questsync.py` | Partial quest records and adopting the partner's complete record. |
| `linksynth.py` | Synthetic multi-console quest (ground truth plus each console's view) for link tests. |
| `names.py` | Monster species table. |
| `weapons.py` | Canonical weapon keys (`gs ls sns db hammer hh lance gl lbg hbg bow`). |
| `attacks.py` | Attack names from (weapon, motion value, damage type). |
| `ammo.py` | Bowgun ammo ids to names. |
| `areas.py` | Area labels from the game's internal area id. |
| `kitchen.py` | Read-only decoder of the Felyne Kitchen "Order Food" menu. |
| `isoicons.py` | Extracts weapon-class icons from the user's own ISO into a cache; nothing from the game is bundled. |
| `version.py` | Build number and tag (see [updater.md](updater.md)). |
| `update/` | Windows auto-updater: `github.py` (Releases client), `install.py` (staging, swap, rollback), `controller.py` (when to check, what to offer, boot record, CI self-test). |
| `ui/` | Overlay. See below. |

Package `mhfu_meter/ui/`:

| Module | Role |
|---|---|
| `core.py` | Host-independent logic (`MeterCore`): UI state, snapshot refresh, auto-mode visibility. |
| `frame.py` | Toolkit-independent rendering: snapshot to a cairo-painted panel. |
| `views.py` | One painter per mode (Damage, My attacks, Parts, Taken, Carts, Stun, Status, Activity, Areas, Timeline, Hits, Compare, History, Food). |
| `paint.py`, `textengine.py` | cairo primitives; text through Pango (Linux) or Qt (Windows, where Pango does not exist). |
| `uistate.py` | UI state, preferences (`ui.json`), hit-testing, actions. |
| `settings.py` | `[ui]` and `[icons]` config. |
| `themes/` | Visual themes (`skada` is the default). |
| `tooltip.py`, `icons.py`, `fonts.py`, `food.py`, `style.css` | Tooltip rendering, weapon icons, bundled fonts, Food layouts, GTK CSS. |
| `position.py`, `anchor.py` | Overlay placement geometry and the saved dragged position (`position.json`). |
| `app.py`, `hypr.py` | Linux host: GTK4 + gtk4-layer-shell, Hyprland window tracking. |
| `qt_app.py`, `win_overlay.py` | Qt host (Windows, also usable on Linux via XWayland): tray icon, frameless always-on-top window, Win32 window styles. |

Outside the package: `tests/` (unittest, in `unit/`, `integration/` and `e2e/`), `tools/` (recording and rendering helpers), `packaging/windows/`
(PyInstaller spec, exe entry point, updater smoke test), `.github/workflows/windows-build.yml`, `systemd/`
(user service units), `captures/` and `recordings/` (local, git-ignored data used by some tests). Bundled fonts are in `mhfu_meter/assets/fonts`.

## Data flow

One poll tick, from RAM to the painted overlay:

```mermaid
sequenceDiagram
    participant R as PPSSPP RAM
    participant M as mem backend
    participant P as Poller
    participant E as Engine (mhfu-poll)
    participant T as Tracker
    participant S as Store
    participant H as Host (UI thread)
    E->>P: poll()
    P->>M: read(addr, n), several small reads
    M->>R: pread / ReadProcessMemory
    R-->>M: bytes
    M-->>P: bytes or None
    P-->>E: Sample (None while offline)
    E->>T: feed(Sample), under Engine._lock
    T-->>E: finished quest, if any
    E->>S: save(record)
    H->>E: snapshot(), under the same lock
    E-->>H: dict
    H->>H: views / frame / themes paint it
```

Text form:

```
PPSSPP RAM
  |  mem.PSPMemory (Linux) / mem_win.WindowsMemory (Windows)         read-only
  v
Poller.poll()  ->  Sample (one per loop iteration; None while offline)
  |
  v
Engine.step()  ->  Tracker.feed(Sample)        (under Engine._lock)
  |                    |
  |                    +-> finished quest -> Tracker.build_record -> Engine._save_finished -> Store.save
  v
Engine.snapshot()  (UI thread, under the same lock)  ->  dict  ->  views / frame  ->  overlay
```

With the live link configured, two extra paths exist (see [live-link-protocol.md](live-link-protocol.md)):

* The `Poller` reads through a `RecordingMemory` whose frame sink is the link, so every read is also sent to every
  partner.
* Each partner's frames (direct or relayed by a hub) are replayed through their own `Poller` (`link.PeerMemory`), merged
  with the local samples by `LinkMerger`, and fed to a second `Tracker`. `snapshot()` returns the merged tracker's view while `merger.active()`.
  When a quest ends, `Engine._pick_records` pairs the local and merged records and `Engine._choose` saves one.

```mermaid
flowchart LR
    subgraph A["Console A"]
        pa["PPSSPP"] --> ea["Engine A<br/>Poller, Tracker, LinkMerger"]
    end
    subgraph B["Console B"]
        pb["PPSSPP"] --> eb["Engine B<br/>Poller, Tracker, LinkMerger"]
    end
    ea <-- "TCP, HMAC handshake<br/>deflated RAM-read frames<br/>complete quest records" --> eb
    ea --> sa[("Store A")]
    eb --> sb[("Store B")]
```

Both engines send every RAM read they do and receive the partner's. Either side listens, dials, or both; one
authenticated connection is active at a time.

`Poller` details:

* `Sample` carries the clock (`t`, monotonic), the wall clock, the active overlay name, quest timer, reward,
  quest state, local hunter index, hunters and monsters.
* Slow fields are re-read every `SLOW_EVERY` (25) polls, or on every poll while the quest overlay is not active.
  The monster table is rescanned every `TABLE_EVERY` (10) polls in a quest. The game id is re-checked every
  `GAME_EVERY` (125) polls.
* Fast fields (monster HP, pending damage, per-hunter damage tally, attack node) are read on every poll.
* When not attached it retries every `RETRY_S` (2 s). It reports a status: `no_emulator`, `no_game`,
  `unsupported`, or `ok`.
* The Felyne Kitchen is decoded only in the village (`kitchen.py`); a failure there never affects damage tracking.

## Threads and cadence

| Thread | Owner | Work |
|---|---|---|
| `mhfu-poll` | `Engine` | Loop: `step()` then sleep for the returned period. Holds `Engine._lock` while feeding the tracker. |
| UI thread | host | Calls `Engine.snapshot()` (takes the lock, cheap) and renders. |
| `mhfu-link-listen`, `mhfu-link-dial`, `mhfu-link-hs` | `Link` | Accept, dial with backoff, one short thread per incoming handshake. |
| `mhfu-link-rx`, `mhfu-link-tx` | each `Conn` | Decode partner frames / batch, compress and send our frames. |
| `mhfu-update` | `Updater` | Release check and download (packaged Windows build only). |

The engine thread never touches a socket; it only appends frames to a bounded queue and drains bounded queues.

Loop period (`Engine.step` return value):

| Situation | Period |
|---|---|
| No emulator / no game | 1 s (`IDLE_S`) |
| Village and menus | 0.125 s (`LOBBY_S`) |
| In a quest | `1 / poll_hz` (default 250 Hz) |

`Engine._run` schedules against a monotonic deadline and resynchronises if it falls more than 1 s behind. `step()`
catches every exception into `Engine.last_error`, so the meter survives anything.

## Process model

The overlay runs as one long-lived process:

* **Linux**: `python3 -m mhfu_meter auto`, typically as the systemd user service `systemd/mhfu-meter.service`
  (installed by `install-service.sh`). Host: GTK4 + layer-shell.
* **Windows**: `mhfu-meter.exe` with no arguments runs `auto` with a tray icon. Host: Qt. A lock file
  (`qt-meter.lock` in the state directory) keeps a second copy from starting.
* `--host gtk|qt` or `MHFU_HOST` override the toolkit.

`__main__.run_live` builds the engine (`link.make_engine` wires the link when `[link]` is valid), builds a
`Visibility` for `auto`, calls `engine.start()`, runs the host, and calls `engine.stop()` on exit. The contract is
that `__main__` starts the engine and the UI only reads `snapshot()`.

### Auto mode (`visibility.py`)

`Visibility.update(snap, now)` returns whether the overlay should be shown and sets `mode`:

| Condition | Result |
|---|---|
| Food menu open in the village (`snap["kitchen"]["open"]`) | visible, mode `food` |
| Quest running and at least one large monster in `snap["monsters"]` | visible, mode `live` |
| Emulator or game gone (`no_emulator`, `no_game`, `unsupported`) | hidden |
| Quest just ended | stays up `linger_s` (30 s) showing the result |
| After the linger, in the village, `idle_history` on and at least one saved quest | visible, mode `history` |
| Otherwise | hidden |

A new boss cancels the linger. When the food menu closes, auto mode falls back to the village behaviour. `auto_show =
false` disables auto mode's hiding (the overlay is always visible). `has_history` is a cached directory listing
(at most one per 2 s).

## Files on disk

All paths come from `paths.py`. "Home" is `HOME` on Linux and `USERPROFILE` on Windows. On Windows, `APPDATA` and
`LOCALAPPDATA` are used when absolute, else `~\AppData\Roaming` and `~\AppData\Local`.

| What | Linux | Windows |
|---|---|---|
| Config (`config.toml`, optional, never written by the meter) | `~/.config/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| Quest data (`quests/`, `trash/`, `quest-meta.json`) | `~/.local/share/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| State (`position.json`, `ui.json`, `meter.log`, locks, `selfcheck*`) | `$XDG_STATE_HOME/mhfu-meter/` (default `~/.local/state/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Cache (extracted weapon icons, `icons/`) | `$XDG_CACHE_HOME/mhfu-meter/` (default `~/.cache/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\cache\` |
| PNG exports | `~/Pictures/mhfu-meter/` | `Pictures\mhfu-meter\` in the user profile |
| Updater files (`updates/`, `versions/`, `state\update.json`) | not used | `%LOCALAPPDATA%\mhfu-meter\` |
| PPSSPP ini candidates (read-only, to find the ISO for icons) | `~/.config/ppsspp/PSP/SYSTEM/ppsspp.ini` | `Documents\PPSSPP\PSP\SYSTEM\ppsspp.ini`, `Documents\PPSSPP\memstick\PSP\SYSTEM\ppsspp.ini` |

Notes:

* `[meter] data_dir` in `config.toml` overrides the quest data location.
* `ui.json` holds the view preferences (`mode`, `segment`, `numbers`, `rank_numbers`, `locked`; atomic writes).
  `position.json` holds dragged positions per monitor (`{"version": 1, "monitors": {...}}`; the Qt host uses keys
  `qt:<screen>` so it never moves the GTK meter).
* The windowed Windows exe has no console, so `packaging/windows/meter_main.py` routes stdout/stderr to
  `state\meter.log` (appended) when they are missing.
* Weapon icons are optional. They come from the user's own ISO: `[icons] iso_path`, else the first entry of
  PPSSPP's recent-files list, else a default path. If none is found the meter draws vector icons.

## Safety properties

* The meter never writes emulator memory. Linux opens the RAM file `O_RDONLY`; Windows requests only
  `PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION` and sends PPSSPP's main window only read-only queries.
* Nothing received over the link is executed or written anywhere but the in-process memory image; sizes are capped
  (see the link protocol).
* A failing link, kitchen decode, updater or merge must never stop damage tracking: each is wrapped and degrades to
  the local-only behaviour.
