# Live link: protocol, merge and record sync

User guide: [../link.md](../link.md). Code: `mhfu_meter/link.py` (transport, hub and relay), `merge.py` (merge),
`questsync.py` (partial records), `engine.py` (wiring), `linksynth.py` (test data), `ramrec.py` (frame encoding), tests in
`tests/integration/test_link_two_engines.py`, `test_link_hub.py`, `test_link_merge_multi.py`, `test_link_multi.py`,
`test_link_reconnect.py`, `test_link_reconnect_merge.py` and `test_link_ui_status.py`.

## Why

In an ad-hoc quest only the console that simulates a monster (the monster's "owner", byte `+0x6DB != 0`) applies hits
through the pending-damage array and the per-hunter damage tally `acc[]` (`+0x482`). The other consoles see only bare
HP drops and have to guess who dealt them (`synced` / estimated hits, shown with `~`). If the meters exchange what they
read, each can use the owner's view at every moment, and all of them save the same exact result. A quest holds up to
four players, so up to four consoles.

## Concepts

* **Roles are symmetric.** A meter listens (`[link] listen = true`), dials (`[link] peer = "host:port"`), or both.
  "Host" and "guest" in the user guide only mean "the side that listens" and "the side that dials".
* **Hub topology.** A listening meter (the "hub") accepts many authenticated connections at once, up to `[link]
  max_peers` (default 16, range 1 to 64; abuse protection, not a party size). A dialer has one connection, to its host.
  Every connection is a `Conn`; a meter's "direct partners" are its live `Conn`s. A hub also relays the streams of its
  direct partners to each other, within a party (below), so every meter ends up with the stream of every console of
  its party.
* **What is sent.** The frames the local `Poller` reads, in the same encoding as RAM recordings
  ([recordings.md](recordings.md)): every RAM read the poller does, plus an entity dump about once per second while a
  quest is active. The receiver replays them through its own `Poller` and gets the partner's `Sample`s. The local
  stream goes to every direct partner as DATA, whatever its protocol version.
* **Safety.** The link only ever receives RAM-read bytes and turns them into numbers for display. Nothing from the peer
  is executed or written anywhere but an in-process memory image. Message, inflate and image sizes are capped, HELLO is
  JSON with checked field types. There is no TLS: the data is RAM numbers; the shared key only keeps strangers from
  feeding data.

## Configuration

`[link]` keys are listed in [../configuration.md](../configuration.md). The link is built only when `listen` or `peer`
is set and `LinkConfig.problem()` is empty (a `key` is required; `peer` must parse as `host`, `host:port` or
`[v6]:port`). Otherwise `make_engine` logs `disabled: <reason>` and returns a plain engine. Default port: 47290.
`max_peers` counts live direct connections, whether they were accepted or dialed.

## Wire format

All integers are big-endian.

```
connection   MAGIC (8 bytes "MHFULINK"), then messages
message      u8 type, u32 length, body       (length <= 1 MiB; HELLO <= 4 KiB)
```

| Type | Name | Body |
|---|---|---|
| 1 | HELLO | JSON `{"magic": "MHFU-LINK", "proto", "min_proto", "game", "name", "nonce" (32 hex chars), "mid" (16 hex chars), "app": "mhfu-meter", "ver"}` (sorted keys). `name` max 32 chars. `ver` is the app tag (`v13` or `dev`). `mid` is random per `Link` instance and stable while the meter runs; v10 to v18 meters send none. |
| 2 | AUTH | 32 bytes HMAC-SHA256 (below). |
| 3 | DATA | Raw-deflate chunk of the frame stream. One deflate stream per connection; every chunk ends with a sync flush so the receiver can decode it at once. |
| 4 | GAP | Empty. The sender dropped frames (slow link). |
| 5 | PING | 8-byte f64 sender clock. Sent every 2 s. |
| 6 | PONG | The PING body, echoed. The sender computes RTT from it. |
| 7 | BYE | UTF-8 reason (max 400 bytes); the sender then closes. |
| 8 | INFO | JSON `{"name"}`: the sender's announced name changed. |
| 9 | RECORD | Raw-deflate JSON `{"wall", "record"}`: a complete saved quest record. |
| 10 | WANT | Raw-deflate JSON `{"wall", "keys": [quest key, ...]}`: "send me the complete record of these quests". |
| 11 | RDATA | `u8 slot` then a raw-deflate chunk of the relayed frame stream of that slot (below). Protocol 2 only. |
| 12 | RGAP | `u8 slot`: the hub dropped relayed frames of that slot. Protocol 2 only. |
| 13 | PEERS | JSON `{"peers": [{"slot", "id", "name", "epoch"}, ...]}`: the relay roster. Protocol 2 only. |
| 14 | RRECORD | Same body as RECORD, forwarded by a hub. Protocol 2 only. |
| 15 | RWANT | Same body as WANT, forwarded by a hub. Protocol 2 only. |

Types 9 to 15 were each added without breaking older meters: a meter that does not know a type ignores it (unknown
types are skipped by the reader). A protocol 2 meter also ignores types 11 to 15 on a connection that negotiated protocol
1, and it never sends them there.

### Handshake

Both sides run it at once, with an 8 s socket timeout:

1. Send `MAGIC` and HELLO. Read and compare the peer's `MAGIC` (else "not a meter (bad magic)"), then its HELLO (a BYE
   instead means the peer refused us; its reason is raised).
2. Validate HELLO: JSON object, `magic == "MHFU-LINK"`, integer `proto`, `min_proto` in `1..proto` (absent means
   `proto`), `game == ULUS10391`, string `name`, 32-hex `nonce`, and `mid` absent or 16 hex chars (lowercased).
   Failures reply with BYE and close. A nonce or `mid` equal to our own means "connected to itself".
3. Version check: the ranges `[min_proto, proto]` of both sides must overlap. Otherwise BYE `version mismatch: the other
   meter speaks link protocol N, this one M; update both meters to the same release`. The refused dialer sets
   `update_needed`, and the UI shows `Link: update needed`. This build has `PROTO = 2` and `MIN_PROTO = 1`, so it talks
   to every meter from v10 on. The protocol of a connection is `min(PROTO, peer proto)`, decided per connection: protocol
   1 is exactly the old wire behaviour (DATA is the sender's own stream only).
4. **Link full gate** (acceptor only): if this meter already has `max_peers` live connections and the newcomer is not
   the same peer as one of them (rules below), the acceptor replies BYE `link full: the other meter already has N
   partners` (`N` is `max_peers`; `1 partner` when it is 1) and closes, before it sends its own AUTH. A meter that is
   refused this way logs it once and keeps retrying with the normal backoff. The refusal text reaches the dialer as
   `refused by the other meter: link full: ...`, and `Link.status()["full"]` is then true (see below). It works for
   v10 to v18 dialers too, which show the BYE reason as any refusal.
5. Send AUTH, read the peer's AUTH, compare in constant time. A mismatch replies with BYE `authentication failed: check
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
  first failure and every 10th. A refusal (including link full or a duplicate) counts as a failure.
* **Listen loop**: binds `bind:port` (IPv4 unless `bind` contains `:`), accepts with a 1 s tick. If it cannot bind it
  logs `cannot listen on port N: <error>` and retries with the same backoff series.
* **Liveness**: no message for 15 s closes the connection. The reader reads with a 1 s select tick, so a timeout never
  loses a partly received message (`MsgReader`).
* **Activation** (`Link._activate`, under the link lock): decides replacement and the limit (below), increments
  `connects`, asks the recorder for a full entity dump at the next frame (the new receiver needs one), logs `connected
  to <name> (<addr>, they dialed|we dialed)`, and starts the reader and writer threads of the `Conn`.
* **Close**: `disconnected from <name>: <reason>` is logged, `Link.error` becomes the reason, and the sources that came
  through that connection (its own and the relayed ones) disappear. `Link.stop()` sends BYE `meter closing` on every
  connection.

### Replacement, crossed connections and the limit

Two connections are "the same peer" (`Link._same_peer`) when both HELLOs carry a `mid` and the two are equal. When either
side has no `mid` (a v10 to v18 meter), they are the same peer only if neither has one, the announced name is not empty
and equal, and the remote IP is equal (the port differs on every dial). A `mid` never matches a mid-less connection.

On activation, with `olds` the live connections of the same peer:

| Situation | Result |
|---|---|
| No same peer, fewer than `max_peers` live connections | The new connection is added. |
| Same peer (reconnect after a drop that the hub has not noticed yet) | The old connections are closed with `replaced by a new connection`, even when the hub is full. |
| Both have a `mid` and an old connection of that peer was dialed by a meter with a lower `mid` than the new one's dialer | The new connection is refused with BYE `duplicate connection`. |
| Not the same peer as any live one and `max_peers` live connections exist | The newcomer is refused with the link full BYE. Existing partners are never dropped for a stranger. |

"The dialer's `mid`" is our own `mid` when we dialed (role `D`), else the peer's. Two meters that dial each other at the
same moment each end up with two connections; both sides keep the one dialed by the meter with the lowest `mid` and drop
the other, so they agree without talking. Mid-less peers have no crossed-connection rule: a newer authenticated
connection of the same name and IP replaces the old one. A v10 to v18 meter as a host still holds one connection only
and replaces it with the newest authenticated connection.

### Sending (`Conn._writer`, engine never blocks)

* The engine thread calls `Conn.push(frame)` on every direct connection (`LinkSink`); each queue holds at most
  `OUT_MAX_FRAMES = 2500` frames (about 10 s at 250 Hz). On overflow the whole backlog is dropped and a GAP is sent.
  Dropping never breaks the delta coding because dropped frames were never encoded.
* The writer wakes every 100 ms (or when a control message is queued) and sends, in one write: control messages
  (RECORD/WANT/RRECORD/RWANT), GAP, one DATA chunk (frames encoded with this connection's `FrameEncoder`, deflate level 6
  with a sync flush, at most 4 MiB raw per chunk), on protocol 2 connections the relay output (PEERS, RGAP, RDATA, below),
  PING every 2 s, and INFO when the announced name changed. A chunk over 1 MiB closes the connection (cannot happen with
  the raw cap).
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
  can run past the end of RAM. The local sink and the RAM recording keep the full frame. Relayed frames were already
  checked on arrival and only go to protocol 2 receivers.
* Frames go to a `PeerPipeline`: a `PeerMemory` (a `ReplayMemory` fed from a queue) under a real `Poller`. The stream may
  start anywhere; the sender's attach state is taken from its frames (reads mean attached; `close` means gone), the game
  id was already checked in the handshake. If the peer RAM image exceeds 2048 pages (8 MB) the pipeline is rebuilt.
* The receiving `Poller` reads slow fields (quest timer) every `SLOW_EVERY` polls and the monster table every
  `TABLE_EVERY` polls. A pipeline that starts mid-stream (late connection, reconnect, relay slot) would otherwise poll
  them out of phase with the sender and read a stale timer for up to 0.5 s, which skews the alignment. On every frame
  that carries both the overlay read and the monster-table read, the poll counter is floored to a multiple of
  `lcm(SLOW_EVERY, TABLE_EVERY)`, so receiver and sender agree within about 1 s.
* A frame is turned into a `Sample` only while its connection or relay slot is the current owner of its source id (see
  "Source ids"); other copies are still decoded so their decoder stays in step, but produce nothing.
* Each resulting `Sample` (or `None` while the partner is offline) is appended to `Link.peer_q` (max 2500) as `(source id,
  gen, sample, poller status)`. A GAP or RGAP from the peer gives that source a new `gen`, so the merger restarts its
  alignment.
* Stream errors (`StreamError`, `zlib.error`) and protocol errors (`LinkProtocolError`: a bad PEERS, RDATA or RGAP) close
  the connection with BYE `corrupt data from the other meter (...)`.
* RECORD, WANT, RRECORD and RWANT are inflated (cap 8 MiB) and parsed as JSON; anything that is not a JSON object is
  ignored. They are queued in `ctrl_q` (max 64) as `("record" | "want", body)` and read with `Link.drain_ctrl()`.
* INFO updates the peer's shown name (printable characters, 32 max). BYE closes with `closed by the other meter: <reason>`.

## Relay (protocol 2)

The hub forwards the streams of its direct partners to each other, so a guest receives every console of its party over its
one connection. A meter only relays the streams of its own direct partners, never a stream it received by relay, so there
is at most one hop. A hub's own local stream is not relayed: it is the connection's DATA.

### Party-based relay

The hub does not relay everyone to everyone. A relay decision is made per pair (source `X`, receiving connection `Y`),
every time the writer of `Y` wakes (`Link._relay_eval`):

* `Conn.names` is the set of player hunter names (`vtable == HUNTER_VTABLE`, non-empty name) in the latest decoded
  sample of that partner's own stream that had any. A partner that never showed a hunter has an empty set; the last
  non-empty set is kept.
* While `X.names` and `Y.names` intersect, `X` is relayed to `Y`. When they stop intersecting the relay continues for
  `RELAY_HOLD_S = 30 s` (no flapping at a quest change), then stops. An idle meter with no hunters seen relays nothing
  and receives only the hub's own stream.
* `X` is relayed to `Y` only if `Y.proto >= 2`. `X` may be any protocol, so the stream of a v10 to v18 partner reaches
  protocol 2 partners of its party. A protocol 1 partner gets no relay at all: it only sees the hub's own stream, and
  its control messages are neither forwarded nor does it receive forwarded ones.
* Each relayed source has a `RelaySlot` for `Y`: a **slot** number (the lowest free one in `1..255`), an **epoch** (from a
  counter shared by the whole hub, new whenever a relay starts), its own `FrameEncoder` and deflate stream, and a frame
  queue (2500 frames, overflow clears the queue and sends RGAP). Starting a relay therefore always starts fresh coding:
  the first frames are literal.
* The **roster** is the list of the slots relayed to `Y` now: `{slot, id, name, epoch}`, where `id` is the partner's
  `mid`, or `<hub mid>.<n>` for a mid-less partner, and `name` its announced name. When the roster changes (a slot
  starts or ends, a name changes) the hub sends PEERS before any RDATA that depends on it. It is sent again, possibly
  empty, whenever it changes, never otherwise.

### Messages

| Message | Format and validation |
|---|---|
| PEERS | JSON `{"peers": [...]}` with at most 64 entries. Each entry: `slot` int `1..255`, unique; `id` printable string of 1 to 32 chars, unique; `name` printable string of at most 32 chars; `epoch` int `0 .. 2^31 - 1`. Anything else closes the connection (BYE `corrupt data ...`). |
| RDATA | `u8 slot` (`1..255`, else the connection is closed) and a raw-deflate chunk, sync flushed; whole body at most 1 MiB. Raw size per chunk at most 4 MiB. A slot that is not in the roster is ignored. |
| RGAP | Exactly 1 byte, `slot` in `1..255` (else the connection is closed). Unknown slots are ignored. |
| RRECORD, RWANT | Body identical to RECORD and WANT. Accepted only on a protocol 2 connection. |

On receipt of PEERS the receiver replaces the relay roster of that connection (`Conn.rin`): an entry whose slot, `id`
and `epoch` are unchanged keeps its decoder (only the name is updated); a new slot or a new epoch gets a fresh decoder and
pipeline (an epoch change resets the decoders); a slot missing from the roster means that partner is gone, and its
source disappears. Relayed frames pass `frame_ok` and `sanitize_frame` like direct ones, and they are never relayed again.

### Source ids and dedupe

Every stream has a **source id**:

* A direct partner: its HELLO `mid`, or `c<n>` (unique per connection on this meter) when it sent none.
* A relayed partner: the `id` of its PEERS entry.

`Link._recompute` builds the map from source id to its current owner (`Conn` or `RelayIn`): first every live direct
connection, then relayed entries in connection order. A relayed entry is ignored when its id equals this meter's own
`mid` (the hub echoing us) or when the id is already owned, so a partner that is reachable directly and through the hub is
used directly. Whenever the owner of a source id changes the source gets a new `gen`; a GAP or RGAP does the same. `gen`
values come from one counter for the whole `Link`, so they never repeat, and a source that disappears drops its `gen`.

### Records through the hub

RECORD and WANT go to every direct partner (`send_record`, `send_want`). A hub that receives one from a protocol 2
partner also forwards the same body to every other protocol 2 partner as RRECORD and RWANT (no party check). A receiver
treats RRECORD and RWANT like RECORD and WANT but never forwards them again. Replies are sent normally (broadcast to all
direct partners), so a complete record or a WANT answer reaches the whole mesh. Records from a protocol 1 partner are not
forwarded, and a protocol 1 partner never gets forwarded ones.

## Link interface for the engine

| Member | Meaning |
|---|---|
| `drain()` | Pops `(source id, gen, sample or None, poller status)` for every decoded sample, from all sources. |
| `sources()` | Live source ids and their display names (direct partners by their announced name, relayed ones by roster name; deduped). |
| `connected()` | True while any direct partner is up. `connects` increments on every new direct connection. |
| `drain_ctrl()` | Pops `("record" | "want", body)` from any connection (RECORD, WANT, RRECORD, RWANT). |
| `send_record()`, `send_want()` | Queue the message on every live direct connection; false when there is none. |
| `status()` | See below. |

`Link.status()` returns `state` (`on`, `waiting`, `off`), `peer` (the names of all sources joined with `, `, or the last
peer's name while down), `addr` (first live connection), `error`, `listening`, `update_needed`, `partners` (one `{id,
name, direct, proto}` for each source; relayed ones report the hub's protocol), `full` (the last error is a `link full`
refusal), and, from the first live connection only, `rx`, `tx`, `frames_in`, `frames_out`, `dropped`, `rtt_ms`, `up_s`.

### Status and UI

`Engine.link_info()` builds the snapshot entry. The names it uses are `LinkMerger.live_names()`: the local hunter names
of the streams merged in the current quest during the last `PEER_LIVE_S`, sorted (a partner that left drops out); when
none is merged, all connected partner names. Saved records list every partner merged at any time in the quest. The overlay shows a quiet chip
in the quest title row, only when `[link]` is configured and dropped first when space is short:

| State | Chip | Tooltip label |
|---|---|---|
| Connected | One small green square per merged partner (1 to 3), or one square when connected but nothing merged. | `Link: ` and up to three names joined with `, `, then ` and N more` (`Link: Partner`, `Link: Partner, Third`, `Link: Partner, Third, Fourth and 2 more`), `Link: on` when no name is known yet. |
| Not connected, protocol mismatch | `Link lost` in amber. | `Link: update needed` |
| Not connected, last refusal was link full | `Link lost` in amber. | `Link: full` (not shown while connected) |
| Not connected | `Link lost` in amber. | `Link: off` |

There is also a `Link` row in the tooltip of the title. A saved merged quest shows `merged with <names>` there.

## Compatibility

Dialers and hosts from v10 to v18 speak protocol 1 only; this build negotiates down per connection.

| Dialer | Host | Result |
|---|---|---|
| v10 to v18 | this build | Connects as protocol 1. The old meter gets the hub's own stream and the hub's RECORD/WANT only (no relay messages, tested), and its stream is relayed to the protocol 2 partners of its party. It merges only with the host. |
| this build | v10 to v18 | Connects as protocol 1: each side has the other's stream, nothing more. The old host keeps one connection (the newest wins). |
| this build | this build | Protocol 2, all of the above. |
| mixed party on one hub | | Protocol 2 meters merge every console of the party. The protocol 1 meter merges only with the host; the others still get its stream through the hub. |
| a future release with `min_proto` above 2 | any | BYE `version mismatch`; `Link: update needed`. |

A v10 to v18 meter sends no `mid`, so a reconnect of it replaces its old connection by name and IP (see above), and its
source id on this meter is `c<n>`. When the hub is full it is refused with the link full BYE like any other newcomer.

## Merge (`merge.LinkMerger`)

A second `Tracker` is fed merged samples; the engine keeps the local-only tracker too. `LinkMerger` is engine-thread
only: `set_sources()` and `add_peer()` per decoded peer item (with its source id), `push_local()` every poll, `pump()` to
feed the merged tracker. `Engine._link_step` does exactly that, in that order.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `MAX_WAIT_S` | 3.0 s | A local sample waits at most this long for peer data. |
| `PEER_STALE_S` | 0.6 s | A peer sample older than this (aligned) is not used. |
| `PEER_KEEP_S` | 8.0 s | Peer samples kept for lookup, per source. |
| `PEER_LIVE_S` | 3.0 s | No sample from a source for this long: stop waiting for it. |
| `IDLE_S` | 5.0 s | A source whose samples are not in a quest (or `None`) for this long is not waited for. |
| `HOLD_S` | 3.0 s | Longest time an HP deficit may stay open after a source switch. |
| `TRAIL_S` | 1.0 s | After a source switch or a takeover, how long a real hit of the old source is still counted. |
| `Q_WINDOW`, `Q_MIN` | 16, 4 | Timer readings per side kept / needed before the offset is trusted. |
| `SPREAD_MAX_S` | 1.0 s | A timer this irregular (IQR on either side) cannot be aligned. |
| `SUM_TOL` | 3 | HP: tolerance of the final sum check (per monster). |
| `WALL_TOL_S` | 300 s | Allowed disagreement of the PCs' wall clocks. |
| `DIVERGE_HP`, `DIVERGE_S` | 0.15, 6 s | Paired monsters whose HP differs by this fraction of max HP for this long are not the same monster. |

### Several sources

`set_sources(sources)` drops every source that `Link.sources()` no longer lists (its unconfirmed credit is handled like a
partner drop, below). `add_peer(gen, s, now, src)` keeps, per source id: a sample buffer, an `Aligner`, a generation, the
time of the last arrival and the time it went idle. A new `gen` empties the buffer and aligner of that source and resets
that console's state of every monster. A sample that is `None` or not in a quest empties the buffer and starts the idle
timer. The buffer of each source is capped to `PEER_KEEP_S` of samples.

**Party grouping.** For a local sample, each source is looked up at the aligned time. A source is used for that sample
only when it passes `_match`: wall clocks within `WALL_TOL_S`, and the hunters map (`_hunter_map`) onto the local party.
Streams that do not match are ignored for that sample and are not waited for; if no source matched at all, the reason is
noted (logged once per reason and quest) and, when a monster is not owned locally, `est_risk` counts. A merge therefore
combines every matching source and ignores the rest silently, so a hub that sees fifteen unrelated meters still works. At
most the hunters of the quest, three partners, can match at a time.

**Waiting.** A local sample waits (up to `MAX_WAIT_S`) while any source is live (a sample within `PEER_LIVE_S`), not
idle past `IDLE_S`, not known to be another party, and not yet aligned or not yet covering the sample's time.

**Per-console state.** For each large monster the merger keeps, for the local console and each source, the last `acc[]`,
pending damage, owned flag, HP and paired pointer, the HP-divergence timer, a flag for "not the same monster", the
unconfirmed hit credit, and the time it last claimed the monster. Per monster it keeps the virtual `acc[]`, the current
source, the hand-over source and its deadline, the HP deficit and the merged HP.

**Source selection**, in order, for each large monster at each sample:

1. The local console, if it owns the monster.
2. A source that claimed the monster in this very sample (ownership went from 0 to claimed), first by source id.
3. The source of the previous sample, if it still claims it.
4. The first claiming source by source id.
5. The local console.

A monster owned by a console whose stream is missing is estimated, so the record is not exact.

### Alignment

The quest timer (frames left) runs on all consoles, so for each stream `Q = t + timer / 30` is nearly constant.
`offset = median(Q_local) - median(Q_peer)` over the last 16 readings per side (one reading per change of the timer
value), one `Aligner` per source. The peer sample used for a local time `t` is the latest one at or before `t - offset`.
Local samples wait up to 3 s for peer coverage, so the merged view lags by about the real link latency. If no source is
usable, the meter is not connected, or the sample is not in a quest, samples pass through unchanged (the local-only
estimates). `info()["offset"]` is the offset of the first source (by id) that has one.

### Pairing

* **Hunters** are paired by in-game name (fallback: same index when neither names conflict). A named player the local
  side does not have means a different party; the sample of that source is not merged. The number of player hunters must
  match.
* **Monsters** are paired by species and max HP (the remembered peer pointer first, else the unpaired candidate with the
  closest HP). Small monsters are never merged.
* A wall-clock difference over 5 min, a different party, or a diverged monster disables the merge for that source, quest
  or monster. `stats["peer_names"]` collects the local hunter name of each stream that was used, only from matching
  streams.

### Merged sample

* Hunters, quest fields, pointers, species and max HP come from the local sample.
* For each large monster, the selected source is the source of every simulated field (HP, pending damage, hit flag,
  attack node, status buildup, parts, flags, rage, ownership). Hunter indices in a peer's attack node and monster target
  are translated to local indices by the name map of that source.
* `acc[]` is virtual: for each console, the delta of its counter against its own previous value is computed (a decrease
  is a reset and counts 0); only the selected source's delta is added to the virtual counter. No console's counter can
  double count another's. When a console takes ownership and its counter jumps in that frame with no pending-damage
  growth and no matching HP drop in the same frame, the jump is a re-sync and is ignored (counted in `acq_sync`).
* **Trail set**: the consoles other than the selected source whose real hits are still counted. It holds the hand-over
  source for `TRAIL_S` after a switch, every console with unconfirmed credit, and every source that claimed the monster
  within `TRAIL_S` (a claim and a hit can appear before the old source lets go, an alignment error between streams). A
  trailing console's delta is added to the virtual counter when its counter grows together with its pending damage or with
  an HP drop; the trailing console's pending damage and hit flag are passed on until that hit's HP drop is seen. This
  covers a hit that lands in the frame where ownership moves.
* **Credit** per console: like the tracker, each console keeps the damage of its own counted hits that has not yet shown as
  an HP drop. An HP drop up to that credit is the console's own hit; the rest is a bare (synced) drop. A console with
  no hit flag and no pending damage has its credit cleared. This does not rely on frame-exact pending data, so a peer
  frame skipped or repeated by the alignment does not break it.
* **HP deficit**: the selected source may not yet show drops that another console already applied. The deficit is the
  amount by which the merged HP is ahead of the source: merged HP = source HP - deficit. On a switch it starts as the new
  source's HP (plus its own hits of that frame) above the previous merged HP. Afterwards each bare HP drop of the source
  pays it back first, and a trailing console's own HP drop that the source did not show yet adds to it, so no HP point is
  counted twice. When a console's stream or monster pairing is lost, its unconfirmed credit is added to the deficit (`+=
  lost`) and its counters restart from the next usable frame. A deficit still open after `HOLD_S` without a new switch is
  dropped and logged (`HP of the two consoles did not converge after a switch`).

### Merged view and record choice

* `LinkMerger.active()` (the snapshot shows the merged tracker) = connected, quest running, peer data used for it,
  nothing failed.
* When a quest ends, the local tracker and the merged tracker each produce a record with the same id (both use the local
  start time). `Engine._pick_records` pairs them; a local record waits up to `MAX_WAIT_S + 3` s for its merged twin, a
  merged record up to 30 s for the local one.
* `Engine._choose`. In every `link` dict `peer` is the names joined with `, ` (or null) and `peers` is the sorted list of
  names (the partners merged in this quest, else the connected ones):

| Situation | Saved record |
|---|---|
| No merged twin in time | Local; if connected, `link = {merged: false, peer, peers, reason: "the merged result was not ready in time"}`. |
| No partner data used | Local; with estimates at risk, `link = {merged: false, peer, peers, reason}` (reasons joined, or "no data from the partner"). |
| `check_record` fails | Local, `link = {merged: false, peer, peers, reason: "merge check failed (...)"}`, and a log line. |
| `check_record` passes | Merged, `link = {merged: true, exact, peer, peers, est_damage, hp_lost, peer_frames, acq_sync, offset_s}`. |

### Exact merge

`check_record(rec)` sums, per large monster, all hit damage in the log and compares it with the HP actually lost (`max_hp -
last HP point`). For a record that starts partial (`partial` is `start` or `both`) the meter did not see the monster at full
health, so the first HP point replaces `max_hp`. It passes when every large monster is within `SUM_TOL = 3`. `exact`
additionally requires zero inferred damage: every point read from the owner's `acc[]`. Inferred damage is a hit with
`est`, a `syn` hit that is not damage over time, or source `remote` / `other` (the "Others" / "Other" rows). The UI drops
the `~` marks when the merged view is active; a record with `exact: false` was merged but still contained inferred damage.

## Partial records and record sync (`questsync.py`)

A record is partial (`partial: "start" | "end" | "both"`) when this meter missed part of the quest (see
[engine-and-analysis.md](engine-and-analysis.md)). With the link up, complete records replace partial ones so all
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
synced. Keys received from a partner are re-validated (`clean_key`).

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
| A complete record was just saved and the link is up | Send RECORD (once per connection count and id; the `meal` field is removed first). |
| WANT or RWANT received | For each saved complete record that matches a key, send RECORD. A record that itself came from a partner (`link.from_peer`) is never sent back. |
| RECORD or RRECORD received | Validate (`valid_record`: dict, string id and `started`, list of players, usable key), ignore partial ones, remember it, and adopt it. |

Through a hub each of these messages also reaches the other protocol 2 partners (RRECORD, RWANT), so a meter that missed
a quest gets the complete record from whichever partner holds it.

**Adoption** (`Engine._adopt`, `questsync.adopt`): every stored partial record of the same quest is replaced by a
deep copy of the partner's complete record. The copy keeps the partner's id (when it matches `YYYYMMDD-HHMMSS[-n]`, else
the smallest partial id), drops `partial`, re-points `local` flags in `players`, `sources` and `log.hunters` at this
meter's hunter (by name), keeps this meter's own `meal`, and gets `link = {from_peer: true, peer, peers}` and `supersedes =
[partial ids]`. The partials move to `trash/` first (one may have the same id), their pin and note carry over to the new
record, and a record already adopted before is replaced in place with the union of `supersedes`. The log line is
`quest <id>: replaced N partial record(s) with the complete record from <peer>`. If no partner has the complete
quest, or there is no link, the partials stay.

## Test data: `linksynth.py`

Only one console's recordings exist for real quests, so `linksynth` builds the consoles' views of one synthetic quest.
`Plan` sets duration, monster, hunters, an ownership schedule (which console simulates the monster, or nobody during a
handover gap), hit cadence, link `latency`, `sync_every` (the non-owner's HP only changes this often, bundling hits),
`node_seen` (chance the non-owner sees an attack node at all), different clocks per console (`t_a`, `t_b`), wall skew,
timer skew, and `swap_b_index` (console B numbers the hunters the other way round, to test the name map). `truth()`
generates the hits and the exact damage per hunter; `views(plan)` returns `(samples_A, samples_B, expected, hits)`.
`views_n(plan)` returns `(samples_per_console, expected, hits)` for three or more consoles: one per name in
`Plan.names`, owners labelled `A` to `D`, per-console clock, wall and timer skew, and hunter index permutations in
`Plan.perms`.

The rules each console follows come from live observation: the owner applies every hit (`pending[part] += raw`,
`acc[hunter] += raw` in the hit frame, HP down one frame later); the other consoles see the attack node only sometimes,
no pending/acc growth, and an HP that follows the owner's after `latency`; all count the same quest timer down; `acc[]`
only grows on the console that applied the hit. `expected` is what a merged meter must show. The command-line use is in
[recordings.md](recordings.md).

## Tests

* `tests.integration.test_link_two_engines` (about 25 s): configuration (`max_peers` default and range), handshake
  (wrong key, version mismatch, scanner, message caps, partial reads); peer pipeline (mid-stream start, sender offline,
  frame limits); merge of synthetic two-console quests (both sides, index mapping by name, handover gaps, latency, timer
  skew, `acc[]` re-sync, degradation with no peer, late peer, outage, another quest, another party); two engines linked
  over localhost (same exact record on both sides, connection cut and reconnect); a non-blocking sender.
* `tests.integration.test_link_reconnect` runs two engines where one is closed mid-quest and reopened, and both stores end
  with one identical record.
* `tests.integration.test_link_hub`: HELLO `mid` and the negotiated protocol; new and old meters (the previous release's
  `link.py` is the old side) in both directions, with proof that an old meter gets no relay message; the link full
  refusal (existing partners untouched, an old dialer gets the BYE, same `mid` and same name and IP replace when full,
  the gate in isolation); meshes of three and four meters over localhost, drop and rejoin, an idle meter that gets only
  the hub, two parties with control forwarding; source owner, dedupe and `gen`; malformed PEERS, RDATA and RGAP close
  with BYE while valid and unknown messages keep the link.
* `tests.integration.test_link_merge_multi` (about 25 s) merges three and four consoles (switching owners, index
  permutations and skews, handover gaps, a hit in the frame of an ownership change, latency, partner drops, random drops,
  never-received owners), keeps another party ignored while the rest merge, covers six sources of one party and many
  foreign sources, and fuzzes ownership plans. `MHFU_SLOW=1` adds 320 random plans.
* `tests.integration.test_link_multi`: the label rules (names, `and N more`, merged names win, `Link: full` only when
  not connected), the square count, the source id in the engine step, `peers` in the record's `link` dict, the chip UI.
* `tests.integration.test_link_reconnect_merge`: a partner drop with unmatched hits does not double count, a late-joined
  merged record passes the check, `check_record` uses the first HP point of a partial start, and a partial hunter list
  after a reconnect is not merged.
* Heavy opt-in tier: `MHFU_SLOW=1` with the `RealRecordingTests` class of `test_link_two_engines` (a real two-player
  recording merged with itself must equal the local result, about 25 s).
