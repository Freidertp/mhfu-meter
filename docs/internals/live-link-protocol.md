# Live link: protocol, relay, merge and record sync

Design reference for contributors: the transport, the handshake, the hub and relay topology, the N-source merge and the
partial-record sync of the live link. User setup is in [../link.md](../link.md).

| Area | Module |
|---|---|
| Transport, handshake, hub, relay, framing | `mhfu_meter/link.py` |
| N-source merge and the merge check | `mhfu_meter/merge.py` |
| Partial-record sync | `mhfu_meter/questsync.py`, `Engine._sync_step` and `Engine._adopt` in `engine.py` |
| Frame encoding (shared with RAM recordings) | `mhfu_meter/ramrec.py`, see [recordings.md](recordings.md) |
| Synthetic multi-console data | `mhfu_meter/linksynth.py`, `tools/link_synth.py` |

## Why

In an ad-hoc quest only the console that simulates a monster (the monster's "owner", byte `+0x6DB != 0`) applies hits
through the pending-damage array and the per-hunter damage tally `acc[]` (`+0x482`). The other consoles see only bare HP
drops and have to guess who dealt them (estimated hits, shown with `~`). If the meters exchange what they read, each can
use the owner's view at every moment, and all of them save the same exact result. A quest holds at most four hunters
(`PARTY_SLOTS = 4`), so up to four consoles.

## Concepts

- **Roles are symmetric in the code.** A meter listens (`[link] listen = true`), dials (`[link] peer = "host:port"`), or
  both. The listening meter is the hub, a meter with `peer` set is a connecting meter (a dialer in the code), and every
  other linked meter, from one meter's point of view, is a partner (the UI term).
- **Hub topology.** A listening meter accepts any number of authenticated connections up to `[link] max_peers`
  (default 16, range 1 to 64; abuse protection, not a party size). A dialer holds one connection, to its hub. Each
  connection is a `Conn`; a meter's direct partners are its live `Conn`s. The hub also relays the stream of each direct
  partner to the other direct partners of the same party, so every meter ends up with the stream of every console of
  its party.
- **What is sent.** The frames the local `Poller` reads, in the encoding of RAM recordings: every RAM read the poller
  performs, plus an entity dump about once per second while a quest is active. The receiver replays them through its
  own `Poller` and gets the partner's `Sample`s. The local stream goes to every direct partner as `DATA`, whatever its
  protocol version.
- **Safety of the receiver.** The frame stream is turned into numbers for display. Nothing from a partner is executed,
  and the only write is into an in-process memory image. Complete quest records (`RECORD`) are a second input: a
  validated record is saved to the quest store (`questsync.valid_record`, `Engine._adopt`). Message, inflate and image
  sizes are capped, HELLO is JSON with checked field types.

```mermaid
flowchart LR
    subgraph party["Party in one quest"]
        G1["Connecting 1<br/>(v19)"]
        G2["Connecting 2<br/>(v19)"]
        G3["Connecting 3<br/>(v10 to v18)"]
    end
    H["Hub<br/>listens on TCP 47290"]
    X["Meter in another quest<br/>(idle or other party)"]
    G1 <-->|"DATA: own stream<br/>RDATA: streams of 2 and 3"| H
    G2 <-->|"DATA, RDATA"| H
    G3 <-->|"DATA only: hub stream,<br/>no relay"| H
    X <-->|"DATA: hub stream only"| H
```

A relay is decided per pair (source, receiver) and only for partners whose hunter names intersect, see
[Relay](#relay-protocol-2). The hub's own stream is the connection's `DATA` and is not relayed.

## Configuration

Keys, defaults and ranges are in [../configuration.md](../configuration.md#link); the default port is
`LINK_PORT = 47290`. `make_engine` builds a `Link` only when `listen` or `peer` is set, `LinkConfig.problem()` is empty
(a `key` is required and `peer` must parse) and `[link] enabled` is not `false`. Otherwise it logs `disabled: <reason>`
(for example `disabled: [link] enabled = false`) and returns a plain engine. `max_peers` counts live direct connections,
accepted or dialed. `merge = false` builds the link and the chip but no `LinkMerger`.

## Wire format

TCP, big-endian integers.

```
connection   MAGIC (8 bytes "MHFULINK"), then messages
message      u8 type, u32 length, body      (length <= MAX_MSG = 1 MiB; HELLO <= MAX_HELLO = 4 KiB)
```

| Type | Name | Body |
|---|---|---|
| 1 | `HELLO` | JSON with sorted keys: `magic` (`"MHFU-LINK"`), `proto`, `min_proto`, `game` (`ULUS10391`), `name` (max 32 chars), `nonce` (32 hex chars), `app` (`"mhfu-meter"`), `ver` (app tag such as `v19` or `dev`), `mid` (16 hex chars, optional). `mid` is random per `Link` instance; v10 to v18 meters send none. |
| 2 | `AUTH` | 32-byte HMAC-SHA256, see below. |
| 3 | `DATA` | Raw-deflate chunk of the sender's own frame stream. One deflate stream per connection; every chunk ends with a sync flush so the receiver decodes it at once. |
| 4 | `GAP` | Empty. The sender dropped frames (slow link). |
| 5 | `PING` | 8-byte f64 sender clock, every `PING_S = 2 s`. |
| 6 | `PONG` | The `PING` body, echoed. The sender computes the RTT. |
| 7 | `BYE` | UTF-8 reason (at most 400 bytes). The sender then closes. |
| 8 | `INFO` | JSON `{"name"}`: the sender's announced name changed. |
| 9 | `RECORD` | Raw-deflate JSON `{"wall", "record"}`: a complete saved quest. |
| 10 | `WANT` | Raw-deflate JSON `{"wall", "keys": [quest key, ...]}`: "send me the complete record of these quests". |
| 11 | `RDATA` | `u8 slot`, then a raw-deflate chunk of the relayed stream of that slot. Protocol 2 only. |
| 12 | `RGAP` | `u8 slot`: the hub dropped relayed frames of that slot. Protocol 2 only. |
| 13 | `PEERS` | JSON `{"peers": [{"slot", "id", "name", "epoch"}, ...]}`: the relay roster. Protocol 2 only. |
| 14 | `RRECORD` | Same body as `RECORD`, forwarded by a hub. Protocol 2 only. |
| 15 | `RWANT` | Same body as `WANT`, forwarded by a hub. Protocol 2 only. |

The reader skips message types it does not know, so types 9 to 15 were added without breaking older meters. A protocol 2
meter neither sends nor accepts types 11 to 15 on a connection that negotiated protocol 1.

Protocol 3 (release 21) has the same messages as protocol 2 and changes only how the authentication key is derived from
the passphrase (see [Key derivation](#key-derivation)). "Protocol 2" in this document means protocol 2 or later.

Sizes: a `DATA` or `RDATA` chunk may inflate to at most `MAX_INFLATE = 16 MiB`; the partial tail in the stream decoder
is capped at `MAX_PENDING = 4 MiB`; a `RECORD` or `WANT` inflates to at most `MAX_RECORD_INFLATE = 8 MiB`.

## Handshake and authentication

Both sides run `handshake()` at once with `HANDSHAKE_S = 8 s` set as a timeout on each socket operation
(`sock.settimeout`; `_recv_exact` loops on it), not as a total deadline. The side that dialed uses role `D`, the side
that accepted uses role `A`. Both sides run the same code, so either can send the version, game or authentication `BYE`;
the diagram shows them from the acceptor for brevity.

```mermaid
sequenceDiagram
    participant D as Connecting meter (dialer, role D)
    participant A as Hub (acceptor, role A)
    D->>A: MAGIC, HELLO(proto, min_proto, game, name, nonce_D, mid_D)
    A->>D: MAGIC, HELLO(proto, min_proto, game, name, nonce_A, mid_A)
    Note over D,A: Each side checks MAGIC, HELLO fields, game id, protocol range, own nonce or mid (connected to itself)
    alt version or game mismatch, bad HELLO
        A-->>D: BYE "version mismatch: ..."
    end
    Note over A: Gate: max_peers live connections and newcomer is not an already connected partner
    alt hub is full
        A-->>D: BYE "link full: the other meter already has N partners"
    end
    D->>A: AUTH = HMAC(key, "mhfu-link-auth|D|nonce_D|nonce_A|HELLO_D")
    A->>D: AUTH = HMAC(key, "mhfu-link-auth|A|nonce_A|nonce_D|HELLO_A")
    Note over D,A: Each side recomputes the other's MAC (opposite role, nonces swapped, received HELLO) and compares in constant time
    alt MAC differs
        A-->>D: BYE "authentication failed: check that [link] key is the same on both meters"
    end
    Note over A: _activate(): replace same partner, refuse duplicate or full
    alt refused at activation
        A-->>D: BYE "duplicate connection" or "link full: ..."
    end
    D-->>A: DATA, PING, RECORD, WANT (reader and writer threads start)
    A-->>D: DATA, PEERS, RDATA, PING, RECORD, WANT
```

Steps in `handshake()`:

1. Send `MAGIC` and `HELLO`. Read the peer's `MAGIC` (else `not a meter (bad magic)`) and then its `HELLO`. A `BYE`
   instead means the other meter refused us; its reason is raised as `refused by the other meter: ...`.
2. `parse_hello` validates: JSON object, `magic == "MHFU-LINK"`, integer `proto`, `min_proto` in `1..proto` (absent
   means `proto`), `game == ULUS10391`, string `name`, 32-hex `nonce`, `mid` absent or 16 hex chars (lowercased). A
   failure sends `BYE` and closes. A nonce or `mid` equal to our own raises `connected to itself`.
3. Version check: the ranges `[min_proto, proto]` of both sides must overlap (`proto_compatible`). Otherwise
   `BYE version mismatch: the other meter speaks link protocol N, this one M; update both meters to the same release`.
   The side that sees the mismatch sets `update_needed`, and the UI shows `Link: update needed`. This build has
   `PROTO = 3` and `MIN_PROTO = 1`. The protocol of a connection is `min(PROTO, peer proto)`, decided per connection.
   `[link] allow_legacy` defaults to `false`: the meter announces `min_proto = 3` (`own_min_proto`) and refuses a peer
   whose range ends below 3 (`LinkLegacyRefused`). The `BYE` reason is `version mismatch: partner runs an old version
   (link protocol N): update it, or set allow_legacy = true on the newer meter`; the prefix `version mismatch` is what
   v10 to v20 meters classify as a version refusal (they also see our `min_proto` above their `proto` in the hello, and
   usually report that first), so they show `Link: update needed`. The refusing side does not set `update_needed`. It
   sets `legacy_refused`, keeps the local error `partner runs an old version (link protocol N): update it, or set
   allow_legacy = true`, and the UI shows `Link: partner outdated` with that error in the hover. `legacy_refused` is
   cleared on the next successful connection. With `allow_legacy = true` the meter announces `min_proto = 1` and links
   with protocols 1 and 2 as before.
4. **Link-full gate** (acceptor only, `Link._gate`): when `max_peers` live connections exist and the newcomer is not the
   same partner as one of them, the acceptor sends `BYE link full: the other meter already has N partners` (`1 partner`
   when `max_peers` is 1) and closes, before it sends its own `AUTH`. The dialer raises `LinkError` with
   `refused by the other meter: link full: ...` (`_refused`; `LinkFull` is raised only on the acceptor), and
   `Link.status()["full"]` becomes true. The acceptor logs a refusal once per remote IP and text.
5. Send `AUTH`, read the peer's `AUTH`, compare with `hmac.compare_digest`. A mismatch sends
   `BYE authentication failed: check that [link] key is the same on both meters`.

```
key   = derive(passphrase as UTF-8, negotiated protocol)      see Key derivation
AUTH  = HMAC-SHA256(key, "mhfu-link-auth|" role "|" own_nonce "|" peer_nonce "|" own_HELLO_body)
role  = "D" (dialer) or "A" (acceptor)
```

### Key derivation

The key depends on the protocol negotiated from the two HELLOs, which both sides know before either sends `AUTH`
(`LinkKeys.for_proto`):

| Negotiated protocol | Key | Function |
|---|---|---|
| 3 or later | `scrypt(passphrase, salt = "mhfu-meter link key, protocol 3", N = 2^15, r = 8, p = 1, 32 bytes)` | `derive_key` |
| 1 or 2 (v10 to v20 peers) | `SHA-256(passphrase)` | `legacy_key` |

scrypt with these parameters costs about 32 MiB of memory and 0.08 s on a 2018 desktop CPU (Intel Core i5-8600), well
under a second on a low-end PC. The salt is fixed and protocol-specific: both meters must derive the same key from the
passphrase alone, and the salt keeps tables computed for other uses of scrypt from applying. `Link` derives each key at
most once per process, on the first handshake that needs it, under a lock, so later connections and reconnects pay
nothing.

`legacy_key` exists only so that a new meter can still link with v10 to v20 meters. It is used only when the peer's
HELLO shows that it cannot speak protocol 3 (`proto` below 3), and never when `[link] allow_legacy = false` (the default). Code
scanning (CodeQL `py/weak-sensitive-data-hashing`) reports this function; the alert is expected and can be dismissed as
"won't fix" with this paragraph as the justification, until a later release removes protocols 1 and 2.

Nonces are 16 random bytes per connection (`os.urandom`). The verifier recomputes the MAC with the opposite role, the
nonces swapped and the HELLO body it received. A MAC made for one role therefore never verifies as the other (no
reflection), and a MAC captured on one connection never verifies on another (fresh nonces).

An acceptor allows at most 4 concurrent handshakes (`BoundedSemaphore(4)`); further connections are closed at once. It
does not log a `LinkError` whose text starts with `not a meter` (bad magic or HELLO, as from port scanners). Other
failures are logged: a silent client gives `handshake failed: timed out`, one that closes at once gives
`<ip>:<port>: connection closed`.

### What the authentication protects, and what it does not

There is no TLS and no per-message authentication.

Protected:

- Mutual proof of knowledge of the shared key at connect time. A meter without the key cannot complete the handshake, so
  it cannot stream frames, `RECORD`s or `WANT`s into the meter, and it cannot take a `max_peers` slot.
- No reflection and no replay of a handshake (roles, per-connection nonces, own HELLO bound into the MAC). The HELLO
  fields `proto`, `name`, `mid` and `game` cannot be altered in transit without failing the MAC check.

Not protected:

- **Confidentiality.** HELLO (hunter name, game id, app version) and every later message (RAM reads of the game, hunter
  names, saved records) travel in clear text. Anyone on the path can read them. The acceptor also sends its HELLO to
  any TCP client before authentication (so a port scan learns the name, game id and version), and the link-full
  refusal is sent before `AUTH`, so an unauthenticated client can tell whether the hub is full.
- **Integrity after the handshake.** An on-path attacker can inject, modify, drop or hijack the TCP stream once the
  handshake is done. The effect is limited to what the receiver does with frames: it displays numbers, and the size
  caps and `frame_ok` / `sanitize_frame` checks keep a bad stream from crashing the meter or growing memory.
- **Offline guessing.** The nonces and MACs are visible on the wire, so a captured handshake allows guessing the
  passphrase offline. On protocol 3 each guess costs one scrypt run, which slows such guessing by many orders of
  magnitude; on protocol 1 and 2 connections (v10 to v20 peers) the key is a plain SHA-256 of the passphrase and a short
  passphrase falls quickly. Use a long random passphrase either way.
- **Downgrade to the legacy key.** HELLO is bound into the MAC, so an on-path attacker cannot make two new meters
  complete a handshake on protocol 2. But each side sends its `AUTH` before it checks the other's, so anyone who reaches
  a meter, or alters a HELLO in transit, can make it send one `AUTH` made with the legacy key, which can then be
  attacked offline. `[link] allow_legacy = false`, the default, closes this; set it to `true` only while a partner on
  release 20 or older cannot update.
- **Partners with the key.** Any holder of the key is trusted equally. The hub forwards a partner's stream to other
  partners of the same party, so a malicious key holder can feed false numbers into those merges. A key holder can also
  send complete records that are saved into your quest history (`valid_record` checks structure, not truth). A
  connecting meter also trusts the hub's `PEERS` roster.
- **Denial of service.** An unauthenticated client can hold a handshake slot (4 in total) for as long as it keeps
  sending one byte per 8 s, because the timeout applies to each read, not to the whole handshake.

## Connection life

- **Dial loop** (`Link._dial_loop`): while no connection is active it connects (`HANDSHAKE_S` timeout, `TCP_NODELAY`),
  runs the handshake as `D`, and waits for the connection to end. After consecutive failures it waits
  `BACKOFF_S = (1, 2, 4, 8, 15, 30)` s (then stays at 30 s) times a random factor 0.8 to 1.2; a successful connection
  resets the count. `cannot reach HOST:PORT: <error>` is logged on the first failure and every 10th. A refusal,
  including link full or a duplicate, counts as a failure.
- **Listen loop** (`Link._listen_loop`): binds `bind:port` (IPv4 unless `bind` contains `:`, then IPv6) and accepts with
  a 1 s tick. If it cannot bind it logs `cannot listen on port N: <error>` and retries with the same backoff series.
- **Liveness**: no message for `TIMEOUT_S = 15 s` closes the connection. The reader selects with a 1 s tick and buffers
  partial messages (`MsgReader`), so a timeout never loses part of a message.
- **Activation** (`Link._activate`, under the link lock): decides replacement and the limit (below), increments
  `connects`, asks the recorder for a full entity dump at the next frame (a new receiver needs one), logs
  `connected to <name> (<addr>, they dialed|we dialed)` and starts the reader and writer threads of the `Conn`.
- **Close** (`Conn.close`, `Link._conn_closed`): logs `disconnected from <name>: <reason>`, sets `Link.error` to the
  reason, and removes every source that came through that connection, its own and the relayed ones. `Link.stop()` sends
  `BYE meter closing` on every connection.

### Replacement, crossed connections and the limit

Two connections are the same partner (`Link._same_peer`) when both HELLOs carry a `mid` and the two are equal. When
either side has no `mid` (a v10 to v18 meter), they are the same partner only if neither has one, the announced name is
non-empty and equal, and the remote IP is equal (the port differs on every dial). A `mid` never matches a mid-less
connection.

On activation, with `olds` the live connections of the same partner:

| Situation | Result |
|---|---|
| Not the same peer as any live one, fewer than `max_peers` live connections | The new connection is added. |
| Same partner (reconnect after a drop that this meter has not noticed yet) | The old connections close with `replaced by a new connection`, even when the hub is full. |
| Both have a `mid` and an old connection of that peer was dialed by a meter with a lower `mid` than the new one's dialer | The new connection is refused with `BYE duplicate connection`. |
| Not the same peer and `max_peers` live connections (not counting `olds`) exist | The newcomer is refused with the link-full `BYE`. Existing partners are never dropped for a stranger. |

The dialer's `mid` is our own `mid` when we dialed (role `D`), else the partner's. Two meters that dial each other at
the same moment each end up with two connections; both keep the one dialed by the meter with the lowest `mid` and drop
the other, so they agree without talking. A mid-less partner has no crossed-connection rule: a newer authenticated
connection of the same name and IP replaces the old one. A v10 to v18 meter acting as a hub holds one connection only
and replaces it with the newest authenticated connection.

## Sending and receiving

### Sending (`Conn._writer`; the engine thread never blocks)

- The engine thread calls `Conn.push(frame)` on every direct connection (`LinkSink`). Each queue holds at most
  `OUT_MAX_FRAMES = 2500` frames (about 10 s at 250 Hz). On overflow the whole backlog is dropped and a `GAP` is sent.
  Dropping never breaks the delta coding, because dropped frames were never encoded.
- The writer wakes every `FLUSH_S = 0.1 s` (or when a control message is queued) and sends in one write: control
  messages (`RECORD`, `WANT`, `RRECORD`, `RWANT`), `GAP`, one `DATA` chunk (frames encoded with this connection's
  `FrameEncoder`, deflate level 6 with sync flush, frames taken until 4 MiB of raw data), on protocol 2 connections the
  relay output (`PEERS`, `RGAP`, `RDATA`), `PING` every 2 s, and `INFO` when the announced name changed. A chunk over
  1 MiB closes the connection (cannot happen with the raw cap).
- A new connection always starts a fresh encoder: its first values are literal, later ones delta-coded.
- The announced name is `[link] name`, else the local hunter's in-game name once seen.
- `sanitize_frame(send=True)` applies the stricter rule of v10 to v16 receivers: every read or dump event must have
  `0 < n <= 0x10000` and lie inside `RAM_BASE .. +32 MiB`. The poller reads at game pointers that can be null or stale,
  and the 0x800-byte entity dumps can run past the end of RAM, so such events occur. The local recording keeps the full
  frame. Relayed frames were already checked on arrival and only go to protocol 2 receivers.

### Receiving (`Conn._reader`, `Inbound`)

- Each decoded frame must pass `frame_ok`: finite clocks and no read or dump event larger than `MAX_EVENT_N = 0x10000`
  bytes. A violation closes the connection. `sanitize_frame` then drops events that carry nothing usable: a read of
  `n <= 0`, an empty dump, or data outside PSP RAM (`RAM_BASE .. +64 MiB`). A read that returned nothing is kept at any
  address. The replay falls back to the RAM image for a dropped read, as for any miss.
- Frames go to a `PeerPipeline`: a `PeerMemory` (a `ReplayMemory` fed from a queue) under a real `Poller`. The stream
  may start anywhere. The sender's attach state comes from its frames (a read with data means attached; `close` means
  gone); the game id was checked in the handshake. If the partner's RAM image exceeds `MAX_PAGES = 2048` pages (8 MB),
  the pipeline is rebuilt.
- A frame becomes a `Sample` only while its connection or relay slot is the current owner of its source id (see
  [Source ids and dedupe](#source-ids-and-dedupe)). Other copies are still decoded, so their decoder stays in step, but
  produce nothing.
- Each resulting `Sample` (or `None` while the partner is offline) is appended to `Link.peer_q` (at most
  `PEER_MAX_SAMPLES = 2500`) as `(source id, gen, sample, poller status)`. A `GAP` or `RGAP` gives that source a new
  `gen`, so the merger restarts its alignment.
- Stream errors (`StreamError`, `zlib.error`) and protocol errors (`LinkProtocolError`: a bad `PEERS`, `RDATA` or
  `RGAP`) close the connection with `BYE corrupt data from the other meter (...)`.
- `RECORD`, `WANT`, `RRECORD` and `RWANT` are inflated and parsed as JSON; anything that is not a JSON object is
  ignored. They go to `ctrl_q` (at most `CTRL_MAX = 64`) as `("record" | "want", body)` and are read with
  `Link.drain_ctrl()`.
- `INFO` updates the shown name of the partner (printable characters, 32 at most). `BYE` closes with
  `closed by the other meter: <reason>`.

### Poll-phase sync

The receiving `Poller` reads the slow fields (including the quest timer) every `SLOW_EVERY = 25` polls in a quest (every
poll outside a quest) and the monster table every `TABLE_EVERY = 10` polls. The receiver runs one `poll()` for each
frame it gets, and the frame holds only the reads the sender made at that poll. A pipeline that starts mid-stream (late
connection, reconnect, relay slot, a rebuilt pipeline) starts with its poll counter at 0 and would run out of phase with
the sender, reading the timer up to `SLOW_EVERY - 1` frames late. That skews the alignment on the quest timer.

`PeerPipeline._sync_phase` fixes the phase: on every frame that carries both the game overlay read (`OVERLAY_ADDR`,
`0x40` bytes) and the monster-table read (`4 * MONSTER_TABLE_LEN` bytes), the poll counter is floored to a multiple of
`PHASE_POLLS = lcm(SLOW_EVERY, TABLE_EVERY) = 50`. Such a frame occurs exactly at the sender's counter multiples of 50,
so the receiver's counter equals the sender's modulo 50 from the first such frame on. Relayed streams get the same
treatment because each relay slot has its own `PeerPipeline`.

## Relay (protocol 2)

The hub forwards the streams of its direct partners to each other, so a connecting meter receives every console of its
party over its one connection. A meter relays only the streams of its own direct partners, never a stream it received by
relay, so there is at most one hop.

### Party-based relay

A relay decision is made per pair (source `X`, receiving connection `Y`) whenever the writer of `Y` wakes
(`Link._relay_eval`):

- `Conn.names` is the set of player hunter names (`vtable == HUNTER_VTABLE`, non-empty name) in the latest decoded
  sample of that partner's own stream that had any. A partner that never showed a hunter has an empty set; the last
  non-empty set is kept.
- While `X.names` and `Y.names` intersect, `X` is relayed to `Y`. When they stop intersecting the relay continues for
  `RELAY_HOLD_S = 30 s` (no flapping at a quest change), then stops. An idle meter with no hunters seen relays nothing
  and receives only the hub's own stream.
- `X` is relayed to `Y` only if `Y.proto >= 2`. `X` may be any protocol, so the stream of a v10 to v18 partner reaches
  the protocol 2 partners of its party. A protocol 1 partner gets no relay at all: it sees only the hub's own stream,
  its control messages are not forwarded, and it receives none.
- Each relayed source has a `RelaySlot` for `Y`: a **slot** number (the lowest free one in `1..MAX_SLOT = 255`), an
  **epoch** (from a counter shared by the whole hub, new whenever a relay starts), its own `FrameEncoder` and deflate
  stream, and a frame queue (`OUT_MAX_FRAMES`; overflow clears the queue and sends `RGAP`). A started relay therefore
  always starts fresh coding.
- The **roster** is the list of slots relayed to `Y` now: `{slot, id, name, epoch}`, where `id` is the partner's `mid`,
  or `<hub mid>.<n>` for a mid-less partner, and `name` its announced name. The hub sends `PEERS` before any `RDATA`
  that depends on a change, and only when the roster changes (possibly empty).

### Message validation

| Message | Format and validation |
|---|---|
| `PEERS` | JSON `{"peers": [...]}` with at most `MAX_ROSTER = 64` entries. Each entry: `slot` int `1..255`, unique; `id` printable string of 1 to `ID_MAX = 32` chars, unique; `name` printable string of at most 32 chars; `epoch` int `0 .. 2^31 - 1`. Anything else closes the connection (`BYE corrupt data ...`). |
| `RDATA` | `u8 slot` (`1..255`, else the connection is closed), then a raw-deflate chunk, sync flushed; whole body at most 1 MiB. A slot that is not in the roster is ignored. |
| `RGAP` | Exactly 1 byte, `slot` in `1..255` (else the connection is closed). Unknown slots are ignored. |
| `RRECORD`, `RWANT` | Body identical to `RECORD` and `WANT`. Accepted only on a protocol 2 connection. |

On `PEERS` the receiver replaces the relay roster of that connection (`Conn.rin`). An entry whose slot, `id` and `epoch`
are unchanged keeps its decoder (only the name is updated). A new slot or a new epoch gets a fresh decoder and pipeline.
A slot missing from the roster means that partner is gone and its source disappears. Relayed frames pass `frame_ok` and
`sanitize_frame` like direct ones and are never relayed again.

### Source ids and dedupe

Every stream has a **source id**:

- A direct partner: its HELLO `mid`, or `c<n>` (unique per connection on this meter) when it sent none.
- A relayed partner: the `id` of its `PEERS` entry.

`Link._recompute` builds the map from source id to its current owner (`Conn` or `RelayIn`): first every live direct
connection, then relayed entries in connection order. A relayed entry is ignored when its id equals this meter's own
`mid` (the hub echoing us) or when the id is already owned, so a partner reachable both directly and through the hub is
used directly. Whenever the owner of a source id changes, the source gets a new `gen`; a `GAP` or `RGAP` does the same.
`gen` values come from one counter for the whole `Link`, so they never repeat, and a source that disappears drops its
`gen`.

### Records through the hub

`RECORD` and `WANT` go to every direct partner (`Link.send_record`, `send_want`). A hub that receives one from a
protocol 2 partner forwards the same body to every other protocol 2 partner as `RRECORD` or `RWANT` (no party check). A
receiver treats them like `RECORD` and `WANT` but never forwards them again. Replies are broadcast to all direct
partners, so a complete record or a `WANT` answer reaches the whole mesh. Records from a protocol 1 partner are not
forwarded.

## Link interface for the engine

| Member | Meaning |
|---|---|
| `drain()` | Pops `(source id, gen, sample or None, poller status)` for every decoded sample, from all sources. |
| `sources()` | Live source ids and their display names (direct partners by announced name, relayed ones by roster name; deduped). |
| `connected()` | True while any direct partner is up. `connects` increments on every new direct connection. |
| `drain_ctrl()` | Pops `("record" \| "want", body)` from any connection. |
| `send_record()`, `send_want()` | Queue the message on every live direct connection; false when there is none. |
| `status()` | `state` (`on`, `waiting`, `off`), `peer` (names of all sources joined with `, `, or the last peer's name while down), `addr` (first live connection), `error`, `listening`, `update_needed`, `legacy_refused` (the last handshake was refused because the peer is a legacy meter and `allow_legacy` is false; cleared on connect), `partners` (`{id, name, direct, proto}` per source; relayed ones report the hub's protocol), `full` (the last error starts with `refused by the other meter: link full`), and, from the first live connection only, `rx`, `tx`, `frames_in`, `frames_out`, `dropped`, `rtt_ms`, `up_s`. |

### Status and UI

`Engine.link_info()` builds the snapshot entry that the panel draws (`_link_item` in `mhfu_meter/ui/views.py`). The
names come from `LinkMerger.live_names()`: the local hunter names of the streams used in the current quest during the
last `PEER_LIVE_S` (3 s), sorted, so a partner that left drops out. When none is used, all connected partner names are
shown. A saved record lists every partner merged at any time in the quest. The chip is drawn only when `[link]` is
configured and only in the live view. The states, hover texts and their meaning are in the user guide, section
[What you see in the game](../link.md#3-what-you-see-in-the-game). The label comes from `Engine.link_info()`:
`Link: off` when not connected, `Link: update needed` when `update_needed`, `Link: partner outdated` when `legacy_refused` (its error is the hover note), `Link: full` when `Link.status()["full"]`,
else `Link: ` plus up to three names and ` and N more`.

## Compatibility

v10 to v18 meters speak protocol 1 only (`PROTO = 1`; v18 sends `min_proto` 1, none sends `mid`). v19 and v20 speak
protocols 1 and 2 with the legacy key. This build speaks 1 to 3 (by default, `allow_legacy = false`, only 3) and negotiates per
connection.

| Dialer | Hub | Result |
|---|---|---|
| v10 to v18 | this build with `allow_legacy = true` | Protocol 1. The old meter gets the hub's own stream and the hub's `RECORD`/`WANT` only; its stream is relayed to the protocol 2 partners of its party. It merges only with the hub. |
| this build with `allow_legacy = true` | v10 to v18 | Protocol 1: each side has the other's stream, nothing more. The old hub keeps one connection (the newest wins). |
| v19 or v20 | this build with `allow_legacy = true`, or the reverse | Protocol 2 with the legacy key: everything above. |
| this build | this build | Protocol 3: protocol 2 with the scrypt key. |
| v10 to v20 | this build with `allow_legacy = false` (the default), or the reverse | Refused in both roles: `BYE version mismatch`. The old meter shows `Link: update needed`; this build shows `Link: partner outdated` and logs the reason. |
| Mixed party on one hub | | Protocol 2 meters merge every console of the party. The protocol 1 meter merges only with the hub; the others still get its stream through the hub. |
| A future release with `min_proto` above 3 | any | `BYE version mismatch`; `Link: update needed`. |

A v10 to v18 meter sends no `mid`, so its reconnect replaces its old connection by name and IP, and its source id on
this meter is `c<n>`. When the hub is full it is refused like any other newcomer. `tests/support/link_v18.py` (protocol 1) and
`tests/support/link_v20.py` (protocol 2, legacy key) hold earlier releases' link modules as the old side in the tests.

## Merge (`merge.LinkMerger`)

A second `Tracker` is fed merged samples; the engine keeps the local-only tracker too. `LinkMerger` runs on the engine
thread only. `Engine._link_step` calls, per step and in this order: `set_connected()`, `set_sources()`, `add_peer()` for
each drained partner item, `push_local()` and `pump()`.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `MAX_WAIT_S` | 3.0 s | A local sample waits at most this long for partner data. |
| `PEER_STALE_S` | 0.6 s | A partner sample older than this (after alignment) is not used. |
| `PEER_KEEP_S` | 8.0 s | Partner samples kept for lookup, per source. |
| `PEER_LIVE_S` | 3.0 s | No sample from a source for this long: stop waiting for it. |
| `IDLE_S` | 5.0 s | A source whose samples are not in a quest (or `None`) for this long is not waited for. |
| `LAT_CREEP` | 0.001 | How fast the lowest seen delay of a source may grow again, per second of local time. |
| `HOLD_S` | 3.0 s | Longest time an HP deficit may stay open after a source switch. |
| `TRAIL_S` | 1.0 s | After a source switch or a takeover, how long a real hit of the old source still counts. |
| `Q_WINDOW`, `Q_MIN` | 16, 4 | Timer readings per side kept and needed before the offset is trusted. |
| `SPREAD_MAX_S` | 1.0 s | A timer this irregular (IQR on either side) cannot be aligned. |
| `SUM_TOL` | 3 | HP tolerance of the final sum check, per monster. |
| `WALL_TOL_S` | 300 s | Allowed disagreement of the PCs' wall clocks. |
| `DIVERGE_HP`, `DIVERGE_S` | 0.15, 6 s | Paired monsters whose HP differs by this fraction of max HP for this long are not the same monster. |

### Alignment on the quest timer

The quest timer (frames left, 30 per second) runs on all consoles, so for each stream `Q = t + timer / 30` is nearly
constant. One `Aligner` per source keeps the last `Q_WINDOW` readings per side (one reading per change of the timer
value) and sets `offset = median(Q_local) - median(Q_peer)` once both sides have `Q_MIN` readings. The peer sample used
for a local time `t` is the latest one at or before `t - offset`, and only if it is at most `PEER_STALE_S` old and the
partner did not leave the quest between that sample and `t - offset`. The lookup time `t - offset` never goes back for a
source: when the offset estimate moves back, the previous lookup time is kept. `acc[]` is cumulative, so pairing an older
partner sample after a newer one would count the same damage twice. Local
samples wait up to `MAX_WAIT_S` for partner coverage, so the merged view lags by about the real link latency. Without a
usable source, when not connected, or outside a quest, samples pass through unchanged (local estimates).
`info()["offset"]` is the offset of the first source (by id) that has one.

Alignment relies on both streams reading the timer at the same poll cadence, which is why late-joined and relayed
streams need the [poll-phase sync](#poll-phase-sync).

### Several sources

`set_sources()` drops every source that `Link.sources()` no longer lists; its unconfirmed credit is treated like a
partner drop (below). `add_peer(gen, s, now, src)` keeps per source id: a sample buffer (capped to `PEER_KEEP_S`), an
`Aligner`, a generation, the time of the last arrival and the time it went idle. A new `gen` empties the buffer and
aligner of that source and resets its state for every monster. A sample that is `None` or not in a quest starts the idle
timer and marks the time the partner left the quest, but keeps the buffer: local samples that are still waiting may
need the last partner samples of the quest, which often arrive in the same batch as the first idle one. A stream whose
time goes back empties the buffer.

Each source also keeps its lowest seen delay, `now - s.t` over all samples (it may grow again by `LAT_CREEP`, so clock
drift does not pile up). The last idle sample, shifted by that delay, gives the local time up to which the partner is
known to be out of the quest, at most one shortest link delay too late ("idle cover"). Without a sample time (`None`)
the cover is the arrival time.

**Party grouping.** For each local sample every source is looked up at its aligned time. A source is used for that
sample only if it passes `_match`: wall clocks within `WALL_TOL_S` and a hunter map (`_hunter_map`) onto the local
party. Sources that do not match are ignored for that sample and are not waited for. If none matched, the reason is
noted (logged once per reason) and, when a large monster is not owned locally, `est_risk` counts. A hub that sees
fifteen unrelated meters therefore still works. At most three partners can match at a time, the other hunters of a
quest.

**Waiting.** A local sample at time `t` waits (up to `MAX_WAIT_S`) while some source is live (a sample within
`PEER_LIVE_S`), not idle, not known to be another party, and not yet aligned or not yet covering `t` (its latest sample
of any kind, mapped with the offset, is before `t`). A source counts as idle only when it has been out of a quest for
`IDLE_S` and its idle cover reaches `t`. A partner that sat in the gathering hall for minutes and whose first quest
samples are late (a busy PC or a slow link) is therefore still waited for at the start of the quest, instead of being
skipped on the strength of old idle samples.

**Pairing.** Hunters pair by in-game name, falling back to the same index when neither name conflicts. A named player
the local side does not have means a different party. The number of player hunters must match. Monsters pair by species
and max HP: the remembered partner pointer first, else the unpaired candidate with the closest HP. Small monsters are
never merged. A wall-clock difference over `WALL_TOL_S`, a different party or a diverged monster disables the merge for
that source, quest or monster.

**Per-console state.** For each large monster the merger keeps, for the local console and each source: the last `acc[]`,
pending damage, owned flag, HP and paired pointer, the HP-divergence timer, a "not the same monster" flag, the
unconfirmed hit credit, and the time it last claimed the monster. Per monster it keeps the virtual `acc[]`, the current
source, the hand-over source and its deadline, the HP deficit and the merged HP.

### Ownership-based source selection

For each large monster at each sample the source of the simulated fields is chosen in this order:

1. The local console, if it owns the monster.
2. A source that claimed the monster in this very sample (ownership went from 0 to claimed), first by source id.
3. The source of the previous sample, if it still claims it.
4. The first claiming source by source id.
5. The local console.

A monster owned by a console whose stream is missing is estimated, so the record is not exact.

### Merged sample

- Hunters, quest fields, pointers, species and max HP come from the local sample.
- For each large monster the selected source supplies every simulated field: HP, pending damage, hit flag, attack node,
  status buildup, parts, flags, rage and ownership. Hunter indices in a partner's attack node and target are translated
  to local indices by that source's name map.
- `acc[]` is virtual. For each console the delta of its counter against its own previous value is computed (a decrease
  is a reset and counts 0), and only the selected source's delta is added to the virtual counter. No console's counter
  can double count another's. When a console takes ownership and its counter jumps in that frame with no pending-damage
  growth and no matching HP drop, the jump is a re-sync and is ignored (counted in `acq_sync`).
- **Trail set**: the consoles other than the selected source whose real hits are still counted. It holds the hand-over
  source for `TRAIL_S` after a switch, every console with unconfirmed credit, and every source that claimed the monster
  within `TRAIL_S`. A trailing console's delta is added to the virtual counter when its counter grows together with its
  pending damage or with an HP drop, and its pending damage and hit flag are passed on until that hit's HP drop is seen.
  This covers a hit that lands in the frame where ownership moves.
- **Credit** per console: like the tracker, each console keeps the damage of its own counted hits that has not yet shown
  as an HP drop. An HP drop up to that credit is the console's own hit; the rest is a bare (synced) drop. A console with
  no hit flag and no pending damage has its credit cleared. This does not rely on frame-exact pending data, so a partner
  frame skipped or repeated by the alignment does not break it.
- **HP deficit**: the selected source may not yet show drops that another console already applied. Merged HP is the
  source HP minus the deficit. On a switch the deficit starts as the new source's HP (plus its own hits of that frame)
  above the previous merged HP. Afterwards each bare HP drop of the source pays it back first, and a trailing console's
  own HP drop that the source did not show yet adds to it, so no HP point counts twice. When a console's stream or
  monster pairing is lost, its unconfirmed credit is added to the deficit and its counters restart from the next usable
  frame. A deficit still open after `HOLD_S` without a new switch is dropped and logged (
  `HP of the two consoles did not converge after a switch`).

### Merge check and record choice

`LinkMerger.active()` (the snapshot shows the merged tracker) is true while connected, in a quest, with partner data
used for it and nothing failed.

When a quest ends, the local and the merged tracker each produce a record with the same id (both use the local start
time). `Engine._pick_records` pairs them. A local record waits up to `MAX_WAIT_S + HOLD_S` (6 s) for its merged twin
(`Engine.HOLD_S = 3.0`), a merged record up to 30 s for the local one. `Engine._choose` then saves one. In every `link`
dict `peer` is the names joined with `, ` (or null) and `peers` is the sorted list of names (the partners merged in this
quest, else the connected ones).

| Situation | Saved record |
|---|---|
| No merged twin in time | Local; if connected, `link = {merged: false, peer, peers, reason: "the merged result was not ready in time"}`. |
| No partner data used | Local; with estimates at risk, `link = {merged: false, peer, peers, reason}` (reasons joined, or "no data from the partner"). |
| `check_record` fails | Local, `link = {merged: false, peer, peers, reason: "merge check failed (...)"}`, and a log line. |
| `check_record` passes | Merged, `link = {merged: true, exact, peer, peers, est_damage, hp_lost, peer_frames, acq_sync, offset_s}`. |

`check_record(rec)` sums, per large monster, all hit damage in the log and compares it with the HP actually lost
(`max_hp` minus the last HP point). For a record that starts partial (`partial` is `start` or `both`) the meter did not
see the monster at full health, so the first HP point replaces `max_hp`. It passes when every large monster is within
`SUM_TOL = 3` HP. `exact` additionally requires zero inferred damage: every point read from the owner's `acc[]`.
Inferred damage is a hit with `est`, a `syn` hit that is not damage over time, or source `remote` or `other` (the
"Others" rows). The UI drops the `~` marks when the merged view is active; a record with `exact: false` was merged but
still contained inferred damage.

## Partial records and record sync (`questsync.py`)

A record is partial (`partial: "start" | "end" | "both"`) when this meter missed part of the quest (see
[engine-and-analysis.md](engine-and-analysis.md)). With the link up, complete records replace partial ones, so all
meters end with the same single record.

| Constant | Value |
|---|---|
| `ANCHOR_TOL_S` | 60 s |
| `TIMER_TOL` | 20 s of quest timer frames |
| `WALL_TOL_S` | 120 s |
| `MAX_WANT` | 20 keys per message |
| `WANT_MAX_AGE_S` | 2 days (only partial records this recent are asked for) |
| `Engine.PEER_REC_MAX`, `PEER_REC_KEEP_S` | 10 records, 1800 s |

**Quest key** (`quest_key`):
`{"span": {wall0, wall1, timer0, timer1}, "mons": [[species, max_hp] ...], "names": [hunter names ...]}` (at most 8
entries each). Records without a usable `span` (older records) have no key and are never synced. Keys received from a
partner are re-validated by `clean_key`.

**Same quest** (`same_quest(part, full, off)`), after correcting the other side's wall times by `off` (our wall time
when the message arrived minus its `wall` field):

1. The partial's timer range lies inside the complete record's, with `TIMER_TOL` of slack at each end.
2. The wall ranges overlap, with `WALL_TOL_S` of slack.
3. The timer anchor `wall + timer/30` (the wall time at which the timer would reach zero, constant for one quest) of
   both ends of the partial lies within `ANCHOR_TOL_S` of the range of the complete record's anchors.
4. At least one hunter name in common and, when both have large monsters, at least one `(species, max_hp)` in common.

**Flow**

| Event | Action |
|---|---|
| New connection (`link.connects` changed) | Send `WANT` with the keys of local partial records (at most 20, newer than 2 days). |
| A partial record was just saved | If a previously received complete record matches, adopt it now; else, when connected, send `WANT`. |
| A complete record was just saved and the link is up | Send `RECORD` (once per connection count and id; the `meal` field is removed first). |
| `WANT` or `RWANT` received | For each saved complete record that matches a key, send `RECORD`. A record that itself came from a partner (`link.from_peer`) is never sent back. |
| `RECORD` or `RRECORD` received | Validate (`valid_record`: dict, string id and `started`, list of players, usable key), ignore partial ones, remember it, and adopt it. |

Through a hub each of these messages also reaches the other protocol 2 partners as `RRECORD` or `RWANT`, so a meter that
missed a quest gets the complete record from whichever partner holds it.

**Adoption** (`Engine._adopt`, `questsync.adopt`): every stored partial record of the same quest is replaced by a deep
copy of the partner's complete record. The copy keeps the partner's id (when it matches `YYYYMMDD-HHMMSS[-n]`, else the
smallest partial id), drops `partial`, re-points `local` flags in `players`, `sources` and `log.hunters` at this meter's
hunter (by name), keeps this meter's own `meal`, keeps the partner's `link` dict with `from_peer: true`, `peer` and
`peers` set, and gets `supersedes = [partial ids]`. The partials move to `trash/` first (one may have the same id),
their pin and note carry over, and a record adopted before is replaced in place with the union of `supersedes`. The log
line is `quest <id>: replaced N partial record(s) with the complete record from <peer>`.

## Failure modes

| Failure | Behavior |
|---|---|
| Wrong key | Handshake ends with `BYE authentication failed`; the dialer retries with backoff; nothing is merged. |
| Incompatible protocol | `BYE version mismatch`; `update_needed` is set until the next successful connection; chip `Link: update needed`. |
| Old peer and `allow_legacy = false` (default) | `BYE version mismatch: partner runs an old version ...`; the old meter shows `Link: update needed`; this one sets `legacy_refused`, keeps `update_needed` unset and shows `Link: partner outdated`. The dialer retries with backoff. |
| Hub full | `BYE link full`; the dialer shows `Link: full` and retries with backoff. Existing partners stay. |
| Not a meter, scanner, wrong game | The acceptor closes. Texts starting `not a meter` are not logged; silent or instantly closing clients are (`handshake failed: timed out`, `connection closed`). A client that sends nothing frees its handshake slot after 8 s, but one that drips bytes can hold it longer. |
| Silent partner | No message for 15 s closes the connection; the dialer reconnects. |
| Slow link | A sender queue over 2500 frames is dropped and a `GAP` or `RGAP` is sent; the receiver restarts that source's alignment; hits in the gap stay local estimates. |
| Malformed or oversized data | `frame_ok` failure, inflate over a cap, `StreamError` or bad `PEERS`/`RDATA`/`RGAP` closes the connection. |
| Partner drops mid-quest | The source disappears; its unconfirmed credit goes to the HP deficit; later hits of its monsters are estimated (`~`) unless another source owns them. |
| Hub drops | Every connecting meter loses all relayed sources and its direct link and reconnects, relays restart with fresh epochs and literal frames. |
| Stream from another time or party | `_match` fails for that source; it is ignored and not waited for; a reason is logged once. |
| HP does not follow | After `DIVERGE_S` the monster is not merged for that console. |
| Merge check fails | The local record is saved with `link.merged = false` and a log line. |
| Meter closed mid-quest | The record is partial; a later `RECORD` from a partner replaces it. |
| Port in use or unbindable | `cannot listen on port N: ...` is logged; the listen loop retries with backoff; dialing is unaffected. |

## Test data: `linksynth.py`

Only one console's recordings exist for real quests, so `linksynth` builds the views of all consoles of one synthetic
quest. `Plan` sets duration, monster, hunters, an ownership schedule (which console simulates the monster, or nobody
during a handover gap), hit cadence and the time of the first hit (`first_hit`, default 1.5 s into the quest), the
lobby time before and after the quest (`lobby_s`), link `latency`, `sync_every` (the non-owner's HP only changes this often, bundling
hits), `node_seen` (chance that a non-owner sees an attack node at all), different clocks per console (`t_a`, `t_b`),
wall skew, timer skew, and `swap_b_index` (console B numbers the hunters the other way round, to test the name map).
`truth()` generates the hits and the exact damage per hunter. `views(plan)` returns
`(samples_A, samples_B, expected, hits)`. `views_n(plan)` returns `(samples_per_console, expected, hits)` for three or
more consoles: one per name in `Plan.names`, owners labelled `A` to `D`, per-console clock, wall and timer skew, and
hunter index permutations in `Plan.perms`.

The rules each console follows come from live observation: the owner applies every hit (`pending[part] += raw`,
`acc[hunter] += raw` in the hit frame, HP down one frame later); the other consoles see the attack node only sometimes,
no pending or `acc` growth, and an HP that follows the owner's after `latency`; all count the same quest timer down;
`acc[]` only grows on the console that applied the hit. `expected` is what a merged meter must show.

`tools/link_synth.py OUT --consoles {2,3,4}` writes one recording per console (`OUT/A` to `OUT/D`) and
`OUT/expected.txt`. Usage with `link-test` is in
[recordings.md](recordings.md#toolslink_synthpy-several-consoles-one-quest).

## Tests

The live link tests (`tests/integration/test_link_*`, with `tests/support/link_v18.py` and `tests/support/link_v20.py`
as the old-meter sides) and how
to run them are listed in [testing.md](testing.md#live-link-tests).
