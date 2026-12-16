# Live link: protocol, merge and record sync

User guide: [../link.md](../link.md). Code: `mhfu_meter/link.py` (transport), `merge.py` (merge), `questsync.py`
(partial records), `engine.py` (wiring), `linksynth.py` (test data), `ramrec.py` (frame encoding), tests in
`tests/integration/test_link_two_engines.py`, `test_link_reconnect.py` and `test_link_ui_status.py`.

## Why

In an ad-hoc quest only the console that simulates a monster (the monster's "owner", byte `+0x6DB != 0`) applies hits
through the pending-damage array and the per-hunter damage tally `acc[]` (`+0x482`). The other console sees only bare
HP drops and has to guess who dealt them (`synced` / estimated hits, shown with `~`). If both meters exchange what they
read, each can use the owner's view at every moment, and both save the same exact result.

## Concepts

* **Roles are symmetric.** A meter listens (`[link] listen = true`), dials (`[link] peer = "host:port"`), or both.
  "Host" and "guest" in the user guide only mean "the side that listens" and "the side that dials".
* **One connection at a time.** A newer authenticated connection replaces the old one.
* **What is sent.** The frames the local `Poller` reads, in the same encoding as RAM recordings
  ([recordings.md](recordings.md)): every RAM read the poller does, plus an entity dump about once per second while a
  quest is active. The receiver replays them through its own `Poller` and gets the partner's `Sample`s.
* **Safety.** The link only ever receives RAM-read bytes and turns them into numbers for display. Nothing from the peer
  is executed or written anywhere but an in-process memory image. Message, inflate and image sizes are capped, HELLO is
  JSON with checked field types. There is no TLS: the data is RAM numbers; the shared key only keeps strangers from
  feeding data.

## Configuration

`[link]` keys are listed in [../configuration.md](../configuration.md). The link is built only when `listen` or `peer`
is set and `LinkConfig.problem()` is empty (a `key` is required; `peer` must parse as `host`, `host:port` or
`[v6]:port`). Otherwise `make_engine` logs `disabled: <reason>` and returns a plain engine. Default port: 47290.

## Wire format

All integers are big-endian.

```
connection   MAGIC (8 bytes "MHFULINK"), then messages
message      u8 type, u32 length, body       (length <= 1 MiB; HELLO <= 4 KiB)
```

| Type | Name | Body |
|---|---|---|
| 1 | HELLO | JSON `{"magic": "MHFU-LINK", "proto", "min_proto", "game", "name", "nonce" (32 hex chars), "app": "mhfu-meter", "ver"}` (sorted keys). `name` max 32 chars. `ver` is the app tag (`v13` or `dev`). |
| 2 | AUTH | 32 bytes HMAC-SHA256 (below). |
| 3 | DATA | Raw-deflate chunk of the frame stream. One deflate stream per connection; every chunk ends with a sync flush so the receiver can decode it at once. |
| 4 | GAP | Empty. The sender dropped frames (slow link). |
| 5 | PING | 8-byte f64 sender clock. Sent every 2 s. |
| 6 | PONG | The PING body, echoed. The sender computes RTT from it. |
| 7 | BYE | UTF-8 reason (max 400 bytes); the sender then closes. |
| 8 | INFO | JSON `{"name"}`: the sender's announced name changed. |
| 9 | RECORD | Raw-deflate JSON `{"wall", "record"}`: a complete saved quest record. |
| 10 | WANT | Raw-deflate JSON `{"wall", "keys": [quest key, ...]}`: "send me the complete record of these quests". |

RECORD and WANT were added without a protocol bump: meters that do not know a type ignore it (unknown types are
skipped by the reader).

### Handshake

Both sides run it at once, with an 8 s socket timeout:

1. Send `MAGIC` and HELLO. Read and compare the peer's `MAGIC` (else "not a meter (bad magic)"), then its HELLO (a BYE
   instead means the peer refused us; its reason is raised).
2. Validate HELLO: JSON object, `magic == "MHFU-LINK"`, integer `proto`, `min_proto` in `1..proto` (absent means
   `proto`), `game == ULUS10391`, string `name`, 32-hex `nonce`. Failures reply with BYE and close. A nonce equal to our
   own means "connected to itself".
3. Version check: the ranges `[min_proto, proto]` of both sides must overlap. Otherwise BYE `version mismatch: the other
   meter speaks link protocol N, this one M; update both meters to the same release`. The refused dialer sets
   `update_needed`, and the UI shows `Link: update needed`. Currently `PROTO = MIN_PROTO = 1`.
4. Send AUTH, read the peer's AUTH, compare in constant time. A mismatch replies with BYE `authentication failed: check
   that [link] key is the same on both meters`.

```
key   = sha256(passphrase)
AUTH  = HMAC-SHA256(key, "mhfu-link-auth|" role "|" own_nonce "|" peer_nonce "|" own_HELLO_body)
role  = "D" (dialer) or "A" (acceptor)
```

The verifier recomputes the MAC with the opposite role, the nonces swapped and the HELLO body it received, so a MAC
made by one role never verifies as the other and cannot be reflected. Nonces are 16 random bytes per connection.

A listener allows at most 4 concurrent handshakes (extra connections are closed at once) and does not log peers that
are not meters (port scanners).

### Connection life

* **Dial loop**: while no connection is active it connects (8 s timeout, `TCP_NODELAY`), runs the handshake as `D`, and
  waits for the connection to end. After consecutive failures it waits `1, 2, 4, 8, 15, 30` s (then stays at 30 s)
  times a random factor 0.8 to 1.2; a successful connection resets the count. The "cannot reach" error is logged on the
  first failure and every 10th.
* **Listen loop**: binds `bind:port` (IPv4 unless `bind` contains `:`), accepts with a 1 s tick. If it cannot bind it
  logs `cannot listen on port N: <error>` and retries with the same backoff series.
* **Liveness**: no message for 15 s closes the connection. The reader reads with a 1 s select tick, so a timeout never
  loses a partly received message (`MsgReader`).
* **Activation** (`Link._activate`): increments `gen` and `connects`, closes any older connection, asks the recorder for
  a full entity dump at the next frame (the receiver needs one), logs `connected to <name> (<addr>, they dialed|we
  dialed)`.
* **Close**: `disconnected from <name>: <reason>` is logged and `gen` is incremented. `Link.stop()` sends BYE `meter
  closing`.

### Sending (`Conn._writer`, engine never blocks)

* The engine thread calls `Conn.push(frame)`; the queue holds at most `OUT_MAX_FRAMES = 2500` frames (about 10 s at 250
  Hz). On overflow the whole backlog is dropped and a GAP is sent. Dropping never breaks the delta coding because
  dropped frames were never encoded.
* The writer wakes every 100 ms (or when a control message is queued) and sends, in one write: control messages
  (RECORD/WANT), GAP, one DATA chunk (frames encoded with this connection's `FrameEncoder`, deflate level 6 with a sync
  flush, at most 4 MiB raw per chunk), PING every 2 s, and INFO when the announced name changed. A chunk over 1 MiB
  closes the connection (cannot happen with the raw cap).
* A new connection always starts a fresh encoder: its first values are literal, later ones delta-coded.
* Announced name: `[link] name`, else the local hunter's in-game name once seen.

### Receiving (`Conn._reader`)

* Inflate is capped at 16 MiB per chunk; the stream decoder's partial tail is capped at 4 MiB.
* Each decoded frame must pass `frame_ok`: finite clocks and no read/dump event larger than `0x10000` bytes. A violation
  closes the connection. Events that are legitimate but carry nothing usable (a read of `n <= 0`, an empty dump, a read
  or dump with data outside PSP RAM `RAM_BASE .. +64 MiB`) are dropped from the frame (`sanitize_frame`); a read that
  returned nothing is kept at any address. The replay falls back to the RAM image for a dropped read, as for any miss.
* The sender applies the stricter check of v10 to v16 before a frame goes on the wire (`sanitize_frame(send=True)`):
  every read/dump event, with or without data, must have `0 < n <= 0x10000` and lie inside `RAM_BASE .. +32 MiB`.
  Those receivers close the connection on any other event ("frame outside the limits"). The sender records such
  events itself: the poller reads at game pointers, which can be null or stale, and the entity dumps of `0x800` bytes
  can run past the end of RAM. The local sink and the RAM recording keep the full frame.
* Frames go to `PeerPipeline`: a `PeerMemory` (a `ReplayMemory` fed from a queue) under a real `Poller`. The stream may
  start anywhere; the sender's attach state is taken from its frames (reads mean attached; `close` means gone), the game
  id was already checked in the handshake. If the peer RAM image exceeds 2048 pages (8 MB) the pipeline is rebuilt.
* Each resulting `Sample` (or `None` while the partner is offline) is appended to `Link.peer_q` (max 2500) tagged with
  the current `gen`. A GAP from the peer increments `gen`, so the merger restarts its alignment.
* Stream errors (`StreamError`, `zlib.error`) close the connection with BYE `corrupt data from the other meter`.
* Control messages (RECORD, WANT) are inflated (cap 8 MiB), parsed as JSON and queued in `ctrl_q` (max 64).
* INFO updates the peer's shown name (printable characters, 32 max). BYE closes with `closed by the other meter: <reason>`.

### Status and UI

`Link.status()` returns `state` (`on`, `waiting`, `off`), `peer`, `addr`, `error`, `listening`, `update_needed`, and while
connected `rx`, `tx`, `frames_in`, `frames_out`, `dropped`, `rtt_ms`, `up_s`. The overlay shows a quiet chip in the quest
title row (`Link: <peer>`, `Link: off`, `Link: update needed`; only when `[link]` is configured and dropped first when
space is short) and a `Link` row in the tooltip of the title. A saved merged quest shows `merged with <peer>` there.

## Merge (`merge.LinkMerger`)

A second `Tracker` is fed merged samples; the engine keeps the local-only tracker too. `LinkMerger` is engine-thread
only: `push_local()` every poll, `add_peer()` per decoded peer item, `pump()` to feed the merged tracker.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `MAX_WAIT_S` | 3.0 s | A local sample waits at most this long for peer data. |
| `PEER_STALE_S` | 0.6 s | A peer sample older than this (aligned) is not used. |
| `PEER_KEEP_S` | 8.0 s | Peer samples kept for lookup. |
| `PEER_LIVE_S` | 3.0 s | No peer sample for this long: stop waiting for it. |
| `HOLD_S` | 3.0 s | Longest wait for a new source to catch up after a source switch. |
| `TRAIL_S` | 1.0 s | After a source switch, how long a real hit of the old source is still counted. |
| `Q_WINDOW`, `Q_MIN` | 16, 4 | Timer readings per side kept / needed before the offset is trusted. |
| `SPREAD_MAX_S` | 1.0 s | A timer this irregular (IQR on either side) cannot be aligned. |
| `SUM_TOL` | 3 | HP: tolerance of the final sum check (per monster). |
| `WALL_TOL_S` | 300 s | Allowed disagreement of the two PCs' wall clocks. |
| `DIVERGE_HP`, `DIVERGE_S` | 0.15, 6 s | Paired monsters whose HP differs by this fraction of max HP for this long are not the same monster. |

### Several sources

`add_peer(gen, s, now, src)` keeps one buffer, one `Aligner`, one generation and one hunter map per source id;
`set_sources()` drops the state of sources that are no longer listed (their unconfirmed credit is handled like a partner
drop). Sources whose hunters do not match the local party (or whose wall clock is far off) are ignored for that sample
and are not waited for; a source idle for `IDLE_S` (5 s) is not waited for either. For each large monster the source is,
in order: the local console if it owns the monster; a peer that claimed it in this sample (first claim); the source of
the last sample if it still claims it; the first claiming peer by source id; else the local console. Credit, debt,
hand-over tail and re-sync detection are kept per console; a console whose claim and hit appear before the old source
lets go (alignment error between streams) is carried like the old source's tail. A monster owned by a console whose
stream is missing is estimated, so the record is not exact.

### Alignment

The quest timer (frames left) runs on both consoles, so for each stream `Q = t + timer / 30` is nearly constant.
`offset = median(Q_local) - median(Q_peer)` over the last 16 readings per side (one reading per change of the timer
value). The peer sample used for a local time `t` is the latest one at or before `t - offset`. Local samples wait up to
3 s for peer coverage, so the merged view lags by about the real link latency. If the partner is not live, the meter is
not connected, or the sample is not in a quest, samples pass through unchanged (the local-only estimates).

### Pairing

* **Hunters** are paired by in-game name (fallback: same index when neither names conflict). A named player the local
  side does not have means a different party; the sample is not merged. The number of player hunters must match.
* **Monsters** are paired by species and max HP (the remembered peer pointer first, else the unpaired candidate with the
  closest HP). Small monsters are never merged.
* A wall-clock difference over 5 min, a different party, or a diverged monster disables the merge for that quest or
  monster (a reason is logged once per quest).

### Merged sample

* Hunters, quest fields, pointers, species and max HP come from the local sample.
* For each large monster, the console that owns it at that moment is the source of every simulated field (HP,
  pending damage, hit flag, attack node, status buildup, parts, flags, rage, ownership). The local console wins when both
  claim it. Hunter indices in the peer's attack node and monster target are translated to local indices by the name map.
* `acc[]` is virtual: for each console, the delta of its counter against its own previous value is computed (a decrease
  is a reset and counts 0); only the source console's delta is added to the virtual counter. Neither console's counter
  can double count the other's. When a console takes ownership and its counter jumps in that frame with no
  pending-damage growth and no matching HP drop in the same frame, the jump is a re-sync and is ignored (counted in
  `acq_sync`).
* Hand-over tail: for `TRAIL_S` after a switch, a real hit of the old source (its counter grows together with its
  pending damage or with an HP drop) is still added to the virtual counter, and the old source's pending damage and hit
  flag are passed on until that hit's HP drop is seen. This covers a hit that lands in the frame where ownership moves.
* Credit per console: like the tracker, each console keeps the damage of its own counted hits that has not yet shown as
  an HP drop. An HP drop up to that credit is the console's own hit; the rest is a bare (synced) drop. This does not
  rely on frame-exact pending data, so a peer frame skipped or repeated by the alignment does not break it.
* HP debt: when the source switches, the new source may not yet show drops the old one already applied. The difference
  (new source HP before its own hits of that frame, minus the previous merged HP) is a debt: merged HP = source HP -
  debt. Each later HP drop of the old source that matches its own credit adds to the debt. Only the source's bare HP
  drops pay it back, so no HP point is counted twice. A debt still open after `HOLD_S` is dropped and logged.
* When the partner's data is unusable for a monster, its counters restart from the next usable frame.

### Merged view and record choice

* `LinkMerger.active()` (the snapshot shows the merged tracker) = connected, quest running, peer data seen for it,
  nothing failed.
* When a quest ends, the local tracker and the merged tracker each produce a record with the same id (both use the local
  start time). `Engine._pick_records` pairs them; a local record waits up to `MAX_WAIT_S + 3` s for its merged twin, a
  merged record up to 30 s for the local one.
* `Engine._choose`:

| Situation | Saved record |
|---|---|
| No merged twin in time | Local; if connected, `link = {merged: false, reason: "the merged result was not ready in time"}`. |
| No partner data used | Local; with estimates at risk, `link = {merged: false, reason}` (reasons joined, or "no data from the partner"). |
| `check_record` fails | Local, `link = {merged: false, reason: "merge check failed (...)"}`, and a log line. |
| `check_record` passes | Merged, `link = {merged: true, exact, peer, est_damage, hp_lost, peer_frames, acq_sync, offset_s}`. |

### Exact merge

`check_record(rec)` sums, per large monster, all hit damage in the log and compares it with the HP actually lost
(`max_hp - last HP point`). It passes when every large monster is within `SUM_TOL = 3`. `exact` additionally requires
zero inferred damage: every point read from the owner's `acc[]`. Inferred damage is a hit with `est`, a `syn` hit that
is not damage over time, or source `remote` / `other` (the "Others" / "Other" rows). The UI drops the `~` marks when
the merged view is active; a record with `exact: false` was merged but still contained inferred damage.

## Partial records and record sync (`questsync.py`)

A record is partial (`partial: "start" | "end" | "both"`) when this meter missed part of the quest (see
[engine-and-analysis.md](engine-and-analysis.md)). With the link up, complete records replace partial ones so both
meters end with the same single record.

| Constant | Value |
|---|---|
| `ANCHOR_TOL_S` | 60 s |
| `TIMER_TOL` | 20 s of quest timer frames |
| `WALL_TOL_S` | 120 s |
| `MAX_WANT` | 20 keys per message |
| `WANT_MAX_AGE_S` | 2 days (only partial records this recent are asked for) |
| Peer records remembered | 10, for 30 minutes |

**Quest key** (`quest_key`): `{"span": {wall0, wall1, timer0, timer1}, "mons": [[species, max_hp] ...], "names":
[hunter names ...]}` (max 8 entries each). Records without a usable `span` (older records) have no key and are never
synced. Keys received from the partner are re-validated (`clean_key`).

**Same quest** (`same_quest(part, full, off)`), after correcting the other side's wall times by `off` (the offset
measured when its message arrived: our current wall time minus the `wall` field of the message):

1. The partial's timer range lies inside the complete record's, with 20 s of slack at each end.
2. The wall ranges overlap, with 120 s of slack.
3. The timer anchor `wall + timer/30` (the wall time at which the timer would reach zero, constant for one quest) of
   both ends of the partial lies within 60 s of the range of the complete record's anchors.
4. At least one hunter name in common and, when both have large monsters, at least one `(species, max_hp)` in common.

**Flow**

| Event | Action |
|---|---|
| New connection (`link.connects` changed) | Send WANT with the keys of local partial records (at most 20, newer than 2 days). |
| A partial record was just saved | If a previously received complete record matches, adopt it now; else, when connected, send WANT. |
| A complete record was just saved and the link is up | Send RECORD (once per connection and id; the `meal` field is removed first). |
| WANT received | For each saved complete record that matches a key, send RECORD. A record that itself came from the partner (`link.from_peer`) is never sent back. |
| RECORD received | Validate (`valid_record`: dict, string id and `started`, list of players, usable key), ignore partial ones, remember it, and adopt it. |

**Adoption** (`Engine._adopt`, `questsync.adopt`): every stored partial record of the same quest is replaced by a
deep copy of the partner's complete record. The copy keeps the partner's id (when it matches `YYYYMMDD-HHMMSS[-n]`, else
the smallest partial id), drops `partial`, re-points `local` flags in `players`, `sources` and `log.hunters` at this
meter's hunter (by name), keeps this meter's own `meal`, and gets `link = {from_peer: true, peer}` and `supersedes =
[partial ids]`. The partials move to `trash/` first (one may have the same id), their pin and note carry over to the new
record, and a record already adopted before is replaced in place with the union of `supersedes`. The log line is
`quest <id>: replaced N partial record(s) with the complete record from <peer>`. If the partner also lacks the complete
quest, or there is no link, the partials stay.

## Test data: `linksynth.py`

Only one console's recordings exist for real quests, so `linksynth` builds two consoles' views of one synthetic quest.
`Plan` sets duration, monster, hunters, an ownership schedule (which console simulates the monster, or nobody during a
handover gap), hit cadence, link `latency`, `sync_every` (the non-owner's HP only changes this often, bundling hits),
`node_seen` (chance the non-owner sees an attack node at all), different clocks per console (`t_a`, `t_b`), wall skew,
timer skew, and `swap_b_index` (console B numbers the hunters the other way round, to test the name map). `truth()`
generates the hits and the exact damage per hunter; `views(plan)` returns `(samples_A, samples_B, expected, hits)`.

The rules each console follows come from live observation: the owner applies every hit (`pending[part] += raw`,
`acc[hunter] += raw` in the hit frame, HP down one frame later); the other console sees the attack node only sometimes,
no pending/acc growth, and an HP that follows the owner's after `latency`; both count the same quest timer down; `acc[]`
only grows on the console that applied the hit. `expected` is what a merged meter must show. The command-line use is in
[recordings.md](recordings.md).

## Tests

`tests.integration.test_link_two_engines` (about 25 s) covers: handshake (wrong key, version mismatch, scanner, message
caps, partial reads); peer pipeline (mid-stream start, sender offline, frame limits); merge of synthetic two-console
quests (both sides, index mapping by name, handover gaps, latency, timer skew, `acc[]` re-sync, degradation with no
peer, late peer, outage, another quest, another party); two engines linked over localhost (same exact record on both
sides, connection cut and reconnect); a non-blocking sender. `tests.integration.test_link_reconnect` runs two engines where one is
closed mid-quest and reopened, and both stores end with one identical record. Heavy opt-in tier:
`MHFU_SLOW=1` with the `RealRecordingTests` class of `test_link_two_engines` (a real two-player recording merged with
itself must equal the local result, about 25 s).

`views_n(plan)` returns `(samples_per_console, expected, hits)` for 3-4 consoles (one per name in `Plan.names`, owners labelled `A` to `D`, per-console clock, wall and timer skew, and hunter index permutations in `Plan.perms`). `tests.integration.test_link_merge_multi` (about 25 s) covers it; `MHFU_SLOW=1` adds 320 random plans.
