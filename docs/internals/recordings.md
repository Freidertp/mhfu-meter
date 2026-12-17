# RAM recordings, replay and synthetic data

The recording format, the replay backend and the tools that make recordings, for contributors who debug or test without
the game.

A RAM recording stores exactly the bytes the `Poller` read, one frame per poll. Replaying it feeds the real
`Poller` -> `Tracker` -> store pipeline, so a recorded quest is a faithful regression test and a way to debug without
the game. The same frame format is what travels over the [live link](live-link-protocol.md).

Code: `mhfu_meter/ramrec.py`, `mem_replay.py`, `ramsynth.py`, `linksynth.py`; tools `tools/record_ram.py`,
`tools/synth_recordings.py`, `tools/link_synth.py`. Recordings are large local data and are not part of the repository
(`recordings/` and `captures/` are git-ignored; tests that need them skip, see [testing.md](testing.md#local-data)).

## Recording directory

```
<dir>/meta.json        format "mhfu-ramrec", version 1
<dir>/frames.bin.gz    gzip stream of length-prefixed frames
```

`meta.json` is written when the recording is committed (`"complete": false`) and rewritten atomically last at close:

| Key | Meaning |
|---|---|
| `format`, `version`, `game`, `created` | Fixed `mhfu-ramrec`, `1`, `ULUS10391`, ISO timestamp. |
| `poll_hz`, `SLOW_EVERY`, `TABLE_EVERY`, `GAME_EVERY` | Poller cadence parameters at record time (`poll_hz` is null for synthetic recordings). |
| `source` | `live`, or the capture file for synthetic recordings; `synthetic: true` for the latter. |
| `recorder` | The command-line arguments of `record_ram.py`. |
| `complete`, `frames`, `bytes`, `duration_s`, `summary` | Filled at close. `summary` carries what the recorder's own engine saw: `stopped`, `quests_saved`, `outcome`, `targets`, `target_species`, `quest_id`, `quest_duration_s`, `players`, `total_damage`. |

The gzip file is synced about once per second (`Z_SYNC_FLUSH`), so a crash leaves a readable file: the reader stops at
the last whole frame. `RecordingReader.frames()` yields frames in order; a truncated or damaged tail just ends the
iteration.

## Frame encoding

The uncompressed byte stream is the concatenation of length-prefixed frames; the gzip file is that stream compressed,
and the link sends the same stream raw-deflated.

```
frame      varint body_length, then body
body       f64 t (the poller clock, exact, little endian)
           zigzag varint: wall-clock delta in microseconds since the previous frame
           varint event_count, then the events
event      op byte: bits 0-2 op, bits 3-4 value mode, bit 5 attach flag
```

| Op | Name | Details |
|---|---|---|
| 0 | attach | bits 3-4 = result code (`ok`, `no_emulator`, `no_game`, `unsupported`); bit 5 = the file/handle is open afterwards. |
| 1 | alive | bit 3 = result. |
| 2 | close | No payload. |
| 3 | read | varint key id, then the value. A new key has id == number of known keys, followed by `u32 addr` and `varint n`. |
| 4 | dump | Same as read, but flagged as an extra read made by the recorder (see Dumps). |

Value mode (bits 3-4) for reads and dumps: `0` = `None` (the read failed), `1` = unchanged since the last value of this
key, `2` = XOR with the last value (`n` bytes), `3` = literal `n` bytes. A key is `(addr, n)`. The coding is stateful
per stream: one `FrameEncoder` / `FrameDecoder` pair belongs to one stream from its first frame, and a new network
connection starts a fresh pair. Wall time is stored in whole microseconds.

Classes: `FrameEncoder`, `FrameDecoder` (one frame at a time), `StreamDecoder` (incremental `feed(bytes) -> [Frame]`
with any chunking; `StreamError` on a corrupt frame, carrying the frames decoded before it), `encode_frames` /
`decode_frames` helpers, `TeeSink(*sinks)` (fans out; a sink that raises is dropped and noted in `.failed`, so a broken
partner can never break recording or the meter), `RecordingWriter` and `RecordingReader`.

`RecordingWriter(None, meta)` buffers in memory until `commit(dir)` (used by the recorder's "candidate", below).

## Recording tap: `RecordingMemory`

Wraps any memory backend. Use it as `Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)`: `clock()` opens a
frame and everything the poller does until its next `clock()` (attach, alive, close, reads) is recorded into that frame.
`Poller.poll()` calls `clock()` exactly once and `wall_clock()` at most once for this reason. The writer is any frame
sink (`write_frame`, optional `close`).

**Dumps.** Every `dump_every_s` (recorder default 0.5 s; the link uses 1.0 s) while the quest game overlay
(`game_task.ovl`) is loaded, the tap adds `dump` events read straight from the inner backend: the game overlay header,
game id, the monster table and each monster entity (`0x800` bytes), the hunter manager, hunter list and each hunter
entity, the quest-timer block, party block, local character, Felyne comrade name, local pointer block, the species table
rows of the monsters present, and the attack node of each entity. Dumps give the replay a complete picture of structures
the poller only partly reads on a given poll. Dumps are skipped outside quests.

`SparseImage` (a `MemoryBase`) keeps the bytes known so far in 4 KiB pages with a validity mask; `read()` returns `None`
unless every requested byte was seen.

## Replay

`ReplayMemory(rec_dir)` (or `frames=` an iterable of `Frame`, which may block, as the link does) is a memory backend
whose fake clock advances one recorded frame per `clock()` call:

- Reads are answered from that frame's recorded results, matched by `(addr, n)`, in order. If the poller asks
  for something not recorded in this frame, the sparse image answers (`stats["fallback"]`), or `None`
  (`stats["misses"]`). Dump events only update the image.
- `attach()`/`alive()` replay the recorded attach/alive events; once the recording is exhausted, `alive()` turns false
  so the poller goes offline and the tracker ends the quest.
- `rm.now()` is the engine clock, `rm.wall_clock()` the recorded wall clock.

`mem_replay.replay(rec_dir, cfg=None, data_dir=None, on_frame=None, snapshot_every_s=None, frames=None)` runs a real
`Engine` over a recording (temporary data dir by default) and returns
`ReplayResult(engine, records, snapshots, final_snapshot, frames, mem)`. `snapshot_every_s` collects snapshots during
quests plus one when each quest ends.

`python3 -m mhfu_meter link-test --replay DIR --speed N` plays a recording as if it were the live game.

## `tools/record_ram.py`

```
python3 tools/record_ram.py [--out DIR] [--once] [--max-min 90] [--dump-every 0.5] [--poll-hz N]
```

Runs a real `Engine` over a `RecordingMemory` at the engine's own cadence, next to whatever other meter is running (both
only read). While you are in the village it keeps a **candidate** recording in memory and restarts it about every 5 s.
When the quest game overlay appears, the candidate is committed to `DIR/YYYYmmdd-HHMMSS/` (so every recording starts
with an attach and replays from a fresh `Poller`) and written until 10 s after the game overlay is gone, the emulator
disappears, or `--max-min` is reached. The recorder's own saved quest goes to `DIR/<recording>/live/quests/`. Ctrl-C or
SIGTERM finalizes the current recording. Defaults: `--out` = `recordings/` in the repo, `--max-min` 90, `--dump-every`
0.5, `--poll-hz` = the meter's config. On exit it prints wall time and CPU use.

`systemd/mhfu-recorder.service` is a user-unit template (not installed by `install-service.sh`) for recording alongside
the meter service; copy it to `~/.config/systemd/user/` and adjust the paths.

## Synthetic recordings

The captures in `captures/` are `Sample`-level (not raw RAM). `ramsynth.SynthMemory` is a flat 32 MB RAM that lays a
`Sample` out at the real addresses (`set_sample`); `ramsynth.synthesize(samples, rec_dir, source)` drives a fresh
`Poller` over it once per sample (clock = `sample.t`, wall = `sample.wall`), records what the poller read into a normal
recording (dumps every 0.5 s), then polls with `alive()` false until the poller reports offline. The recordings replay
through the same pipeline as live ones.

```
python3 tools/synth_recordings.py [--out recordings/synthetic]
```

writes one recording per `captures/*.jsonl` to `recordings/synthetic/<capture-name>/` (files whose name starts with
`hitlog` go through `tests/support/capture_adapter.py`).

### `tools/link_synth.py`: several consoles, one quest

```
python3 tools/link_synth.py /tmp/linkpair [--duration 100] [--seed 7] [--consoles {2,3,4}]
```

Uses `linksynth.Plan` ([live-link-protocol.md](live-link-protocol.md#test-data-linksynthpy)) to write one recording per
console, `/tmp/linkpair/A` and `/tmp/linkpair/B` (with `--consoles 3` or `4` also `/tmp/linkpair/C` and
`/tmp/linkpair/D`), each console's view of one synthetic quest, and `/tmp/linkpair/expected.txt` (the exact damage per
hunter a merged meter must show). Default is 2 consoles. To exercise the link on one machine (this is the single home of
this recipe; `/tmp/linkpair` stands for any empty directory):

```
python3 -m mhfu_meter link-test --listen --key test --replay /tmp/linkpair/A --speed 4          # terminal 1, the hub
python3 -m mhfu_meter link-test --peer 127.0.0.1:47290 --key test --replay /tmp/linkpair/B --speed 4   # terminal 2, a connecting meter
```

With three or four consoles, start one more `--peer` terminal per console (each with its own
`--replay /tmp/linkpair/<letter>`). Start the dialing terminals right after terminal 1: whatever happens before the
connection stays local. Every terminal must end with `merged with ... (exact)` and the numbers in `expected.txt`.
`link-test` uses a temporary data directory, so it never writes to your quest log (`--keep` keeps the temporary
records).

## Sample-level recordings (older format)

`python3 -m mhfu_meter record FILE [--seconds N]` writes one JSON line per changed `Sample` (and
`{"offline": status, "t": ...}` lines); `replay FILE` feeds them to a `Tracker` and prints the final snapshot. This path
bypasses the `Poller`, so it cannot catch decoding bugs; prefer RAM recordings.
