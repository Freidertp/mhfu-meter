# Damage attribution and quest tracking

How the meter turns raw RAM bytes into hits, sources, statuses, carts and quest outcomes. Code: `Poller` in
`mhfu_meter/engine.py` (RAM to `Sample`), `mhfu_meter/tracker.py` (pure logic, no I/O; time comes only from
`Sample.t`), `mhfu_meter/model.py` (dataclasses), `attacks.py` / `ammo.py` (names), `oracle.py` and `selfcheck.py`
(independent verification). Offsets are in `memory-map.md`.

## Data flow

```
PPSSPP RAM --Poller--> Sample (HunterS[], MonsterS[], NodeS) --Tracker.feed--> Quest/Track state
                                                          snapshot() / build_record() --> UI, store, history
```

- `model.Sample`: `t` (monotonic seconds, the tracker's only clock), `overlay`, `timer` (frames left), `reward`,
  `local` hunter index, `quest_state` (`0x09A05F00`), `quest_end` (`0x09A05F06`), `penalty`, `wall` (epoch seconds,
  used only for ids and timestamps), `hunters`, `monsters`.
- `HunterS`: index, ptr, vtable, hp, state, section, weapon (canonical key), name, drawn, max_hp, `hit_by`
  (pointer of the monster entity that last hit this hunter), ammo.
- `MonsterS`: ptr, species, hp, max_hp, defmult, `pending[8]`, `hit_flag`, `acc[4]`, `node` (`NodeS`),
  status flags, rage, flags, section, `owned`, pending status buildup (`st_pend`), status accumulators/thresholds,
  part mode / parts / broken mask, species limp ratio, cap byte, target.
- `NodeS`: owner pointer, owner class, owner hunter index, motion, dtype, crit bits, KO, own pointer.
- By default only large monsters count (`include_small = false`); hits on small monsters are dropped.
- The Poller reads fields at different rates (see `memory-access.md`): the attack node and each monster's bulk
  window every iteration, hunter fields (HP, state, section, name) about every 0.1 s.

## How hits are detected

Facts about the game (details in `memory-map.md`): the game keeps its own cumulative per-hunter damage tally
`acc[0..3]` (`+0x482`) on each monster, a pending per-part damage array `pending[8]` (`+0x3B8`), and applies
`HP -= max(1, trunc(pending[part] * defmult))` on the monster's next update. So per hunter, raw damage is exact and
`dmg = max(1, int(raw * defmult))`; over a whole hunt `sum(acc) * 0.95` matched the HP lost within 1 %.

### Monster identity (a `Track`)

A track is identified by pointer + species + max HP. A change of species or max HP at the same pointer is a new
monster (pointers are reused when small monsters change area). So is a "rebirth": HP back at or above max HP, higher
than before, with every `acc[]` back to 0 while the old track had non-zero `acc[]`. Keys are `<ptr hex>#<generation>`.
On first sight of a monster the meter seeds pre-existing damage (see "Joining mid-hunt").

### Per sample, per monster (tracker `_monster`)

Keep a running balance per monster, because hits often land in consecutive frames, so one sample can show the HP drop
of hit A together with the pending/acc delta of hit B. State: `credit` (damage already emitted for hunter hits that
has not yet been seen as HP loss), `unexplained` (raw pending growth not covered by hunter deltas) and markers
`nonhunter_node` / `unexpl_owner`.

A. Hunter hits from `acc` deltas. For each hunter i: `d = (new - old) & 0xFFFF`; if `d >= 0x8000` treat as a reset
   (`d = new`). If `d > 0`, emit a hit by hunter i with `raw = d`, `dmg = max(1, int(d * defmult))`, capped at
   `max(0, previous_hp - credit)` (no overkill), then `credit += dmg`. Metadata is attached when the attack node
   read in the same iteration is owned by that hunter (motion, dtype, crit, KO). The body part is the `pending[]`
   slot that grew most.
B. Pending growth not explained by hunter deltas: `unexplained += max(0, growth of pending[] - sum of acc deltas)`.
   A node owned by a non-hunter sets `nonhunter_node`. If there is fresh unexplained pending and the node is owned
   by a hunter index 0..3, remember `unexpl_owner` and the node's (motion, dtype) (see "Felyne comrade").
C. HP drop `X`: `matched = min(X, credit)`, `credit -= matched`, `rest = X - matched`. If `rest > 0`:
   1. remote-owned monster with unconsumed node events, not poisoned, no pending: split the drop between hunters
      (see "Remote-owned monsters");
   2. `rest <= 2`, `matched > 0`, nothing unexplained, not poisoned: it is rounding, add it to the latest hunter hit;
   3. otherwise emit one non-hunter hit of `rest`, choosing the source in this order: `monster` (a non-hunter
      node was seen), the Felyne rule (hunter-owned node with pending but no `acc[]` growth, locally owned monster,
      not poisoned), `monster` (other unexplained pending), `poison` (flag `0x522 & 4`, then credited to hunters, see
      below), the remote-ownership rule, `other`.
   HP increases (sleep, regeneration) are not damage. Zero-damage hits (flag set, no pending) are ignored.
D. If the hit flag is 0 and every pending slot is 0, `credit = 0` and the unexplained owner is cleared.

Totals per source = sum of `dmg`. Source ids: `h0..h3` (players or the comrade), `poison`, `monster` (other monsters
hitting it), `remote` (unattributable synced damage), `other`.

### Monster ownership (multiplayer)

`monster + 0x6DB` says whether this console simulates the monster.

- Non-zero (owned): every hit from every hunter takes the normal path (pending + `acc[i]`) and attribution is exact.
- Zero (remote-owned): the other console simulates it. The local hit function stops early for all hunters, the
  local one included. The meter records a "node event" `(t, hunter, motion, dtype, crit)` whenever a hunter-owned
  node pointer shows up in `+0x2F0` that differs from the previous sample (events are kept 4 s). HP then arrives as
  bare drops that bundle hits of both players. A bare drop `X` (no pending, not poison) is split between the
  hunters with unconsumed events, weighted by `sum(max(motion, 1) * W[i])`, where `W[i]` is that hunter's raw
  damage per motion point measured on its exact hits earlier in the same quest (unknown: the mean of the known
  ones, else 1). Integer split with largest remainder. These hits are flagged `synced`, and `est` when more than
  one hunter shares the drop. With no events: 2 players -> the non-local player; 3 or more players -> source
  `remote` (label "Others"); solo -> `other`. A bare drop on a locally owned monster is `poison` or `other`, never
  remote.
- Observed live: locally owned for a whole hunt (exact), and in the next hunt remote-owned from the local player's
  first faint on (589 raw via `acc`, about 2200 HP as drops). In another recording the partner console simulated a
  monster for about 3 minutes: `acc[]` and pending stayed 0 for both hunters on every frame, hunter attack nodes
  still appeared in `+0x2F0` (owner class 0), and 597 HP came as 25 bare drops, each real damage.
- Hit counts on a remote-owned monster (no link): a synced hit is one hunter's share of one drop, and one drop can
  bundle several hits of the same hunter, so hit counts are a lower bound while the damage totals stay exact. Node
  events cannot fix this: two hits in a row can reuse the same node pointer or land between two samples, so counting
  events would still miss hits and would invent a damage value for each one. The damage table marks a player with any
  synced hit (`hits_low`), and the player tooltip says "Hit count may be low". Min, max and average hit skip synced
  hits, so they stay exact. With the live link the owning console's `acc[]` is used and counts are exact again.
- When two meters are linked (`docs/link.md`) the merge layer rebuilds exact `acc[]` from the owning console, so
  these estimates disappear; unverified with two real consoles: `acc[]` re-sync on takeover, identical hunter
  indices on both consoles, timer drift between consoles.

### Felyne comrade

The comrade is a hunter-slot entity with a vtable other than `0x089BB3CC` (seen: `0x089BB450`, index 1 in a solo
quest). It has no name or weapon in the party tables; its name is an ASCII record at `0x09A03FB0`, fallback label
"Felyne". Its attacks apply pending damage without growing `acc[]`: the node is owned by the comrade (class 0, hunter
index 1, motion 12, dtype 2 for its special attack). Rule: pending damage with no `acc[]` growth whose latest attack
node belongs to a hunter is attributed to that hunter (exact, only while the monster is owned, i.e. owner != 0). A
node owned by a monster (class 1) stays `Monsters`. Its hits are stored as `synced` with the node's motion/dtype and
are grouped in the UI by node power ("Attack (power N)"). A comrade fainting is not a cart. Source kind `comrade`.

### Poison credit (Skada style)

HP lost to poison ticks (flag `0x522 & 4`, no hunter hit in the frame) is credited to whoever poisoned the monster,
not to a `Poison` source:

- At the proc edge (flag rises) the tracker keeps the poison buildup per hunter of the cycle that caused it
  (`Track.pshare`, from the growth of pending `+0x390` attributed to the hunter whose hit was in the same sample).
  A tick in the very frame the flag rises uses the same cycle (`pedge`).
- Each tick is handed out one HP at a time to the hunter furthest below their share
  (`share * cumulative_hp / total - given`), exact when one hunter did it all.
- Credited ticks are log hits flagged `dot: 1`, `syn: 1`, `src` = the hunter, `est` when more than one hunter shares
  the poisoning (shown `~`). They add damage, DPS and percent but are not hits (no hit count, average, max or crit).
- Without any known buildup, the tick stays a `poison` source (old records too).

### Status buildup, KO and gunner shots

For each sample with hunter hits (owned monster), `_attribute` shares the growth of the pending status words
(`g = cur - prev`, or `cur` if it went down, because pending is zeroed when applied):

- KO (`+0x394`): split between the hits of the sample proportional to each node's KO value (largest remainder), or
  all to the hit that carries node data if the weights are all 0. Stored as the hit's `kov` ("effective KO").
- poison / s1 / s2 / s4: added to the node hit's `st` dict and to the per-slot buildup of that hunter since the last
  proc.
- Proc detection (`_p2`): the flag bit in `+0x522` going from False to True. The proc is credited to the hunter with
  the largest buildup since the previous proc ("who"); KO procs are logged as `stun`. Event: `[t, kind, part|None,
  src]`.
- Buildup with no HP loss and a gunner's node (sleep or tranq shots) is a zero-damage entry in `log.shots`
  (`{t, src, m, ammo, st}`), never a hit. Buildup that does not fit the loaded ammo (a thrown tranq bomb while
  Normal S is loaded) is dropped (`ammo.plausible`: a known ammo can only cause its own status; unknown ids may do
  anything).
- Tranq (s1): +80 per tranq shot; the flag rises only when the monster is trapped or capturable; excluded from
  "Buildup by hunter".

### Ammo ("flight time")

A shot's damage lands a moment after the trigger. Each hunter hit carries the ammo id loaded at hit time, unless
the loaded ammo changed less than `Tracker.AMMO_FLIGHT_S = 0.5` s before it; then it carries the previous ammo
(switching ammo takes longer than a bullet's flight). Known limitation: a shot fired within 0.5 s after a switch that
lands that fast gets the old ammo. `Hit.ms` records the monster's status flags at the hit (2 asleep, 8 paralyzed).
Bowguns are grouped by ammo in the Attacks view; Crag/Clust explosion sub-hits count in their ammo row.

### Parts

`part_mode` 8 or 9: per part, one entry for every part with the `active` byte set; mode 1: one shared flinch counter
reported as part index -1 (first block). Per part the tracker keeps max durability seen, depletion count and the
broken bit. The first depletion time and the hunter who last hit that part (`part_last`) are recorded; a rise of the
broken bit emits a `break` event. A part already depleted or broken when first seen gets no time. A hit's part is
the `pending[]` slot that grew most.

### Rage and HP curve

`flags & 0x20` edges give rage intervals `[t0, t1|None]` (an interval still open when the monster dies, the quest ends
or the snapshot is taken closes at that moment: `death_t`, else quest end / now). `+0x56C` is the countdown in
frames (30 fps) shown as "Rage m:ss". The HP curve keeps a point on change at least 0.5 s apart (plus the death
point), decimated by 2 beyond 1500 points.

### Capture and limp

`tracker.capture_info(species, r, cap_byte, hp, max_hp)` implements the formula in `memory-map.md`. A quest is
"captured" when it was a clear with a large monster still alive and every surviving large monster had a tranq proc
(s1 flag) seen: outcome stays `clear` (best times), the UI shows CAPTURED.

## Hunters taken damage, carts

Per hunter the tracker watches HP (`+0x2E4`) and state (`+0x298`):

- HP drop while up = `hit` event; the monster is `HunterS.hit_by` if latched from the hunter's attack node
  (`src: "node"`), else the only live, present large monster in the hunter's section (`src: "infer"`), else None.
- HP rise while up = `heal`, merged with the previous heal of that hunter if less than 1.5 s old; nothing counts
  while fainted, and the respawn refill is not a heal.
- Faint = `hp <= 0` or `state == 3`. Carts count faints of **players only** (vtable `0x089BB3CC`); a Felyne comrade
  is not a cart. The faint record keeps up to the last 8 events of that hunter from the last 60 s and the fatal
  monster if the same-time hit took HP to 0.
- Starting mid-quest: carts are seeded from `round((3 * penalty - reward) / penalty)` when in 0..3 (reward drops by
  one penalty per faint while the quest runs). Do not use the reward later; it also halves at completion.

## Quest lifecycle

Status values: `no_emulator`, `no_game`, `unsupported`, `village` (overlay != `game_task.ovl`), `quest`, `ended`.

- **Start**: overlay is `game_task.ovl` and the hunter list is non-empty. Remember `timer_start`, `reward_start` and
  wall time (the quest id is the wall time `YYYYmmdd-HHMMSS`). A timer that goes up by more than 3 s (90 frames)
  with the overlay unchanged is a new quest. `elapsed = (timer_start - timer) / 30`.
- The timer stops by itself when the target dies, so `elapsed` freezes at the kill. The hunter list goes all-zero a
  few seconds before the overlay changes; that is not the end.
- **End**: the overlay stops being `game_task.ovl`, PPSSPP goes away, or a new quest is detected. The finished
  quest is saved if it has hits, faints or a large monster, and shown until the next quest starts.
- **Outcome** (tracker order): `abandoned` if `0x09A05F06 == 7`; `fail` if carts >= 3, the timer reached 0 or
  `0x09A05F06 == 5`; `clear` if the quest-state byte was ever 2 or every large monster seen is dead; else `ended`.
  Earlier versions only had the heuristic without `0x09A05F06`. (The oracle's own truth does not use
  `0x09A05F06 == 5` as a fail trigger; it uses carts and timer.)
- **Joining mid-hunt**: quest time limits are whole multiples of 5 minutes, so a quest first seen with a timer more
  than 5 s away from such a multiple was already running (`joined_mid_quest`); the record gets `partial = "start"`
  (and `"end"` if the meter closed mid-quest, `"both"` for both). Only the first quest seen after the meter started
  can be marked this way. Pre-existing `acc[]` values at first sight are seeded as one aggregated hit per hunter
  with `pre = True` (damage `max(1, int(a * defmult))`, scaled down by integer division so the total does not
  exceed `max_hp - hp`); these count in totals but not in DPS, hit counts or max.
- **Combat clock** (single definition used everywhere: snapshot, records, UI, history, summaries): from the first
  damaging hit (a hit on a counted monster) until all large monsters died, else until the quest ended / now.
  `log.combat = [start, end]` in seconds since quest start; records without it fall back to first hit .. death /
  last event. Per-monster and per-phase segments use their own window (that monster's first hit to its death).
  `search_s` = quest start to first hit. Weapon-drawn time (`+0x612`) is integrated only inside the combat window.
- Source DPS = live damage / max(combat, 1). Total DPS the same way.

## Labels

Player sources `h0..h3`: the hunter's in-game name if known (latest non-None per hunter), else the `[names]` config
value (`you` for the local hunter, `p2..p4` = index + 1; defaults `You` / `P2..P4`; the in-game name wins). A hunter
whose vtable is not `0x089BB3CC` is the comrade: label = its name, else "Felyne". Others: `Poison`, `Monsters`,
`Other`, `Others`. The local player is identified by the `local` flag (hunter index from `[0x089CC558] + 0x28`),
never by label text.

## Combat log schema

`snapshot()["log"]` (None outside a quest) and the saved record's `"log"` share one shape so every analysis works on
live and saved quests. Times are seconds since quest start.

```
"log": {"v": 1,
  "hits": [ {"t", "src": "h0", "m": monster key, "part", "raw", "dmg", "mot", "dt", "crit": 1|0|-1, "ko",
             "pre", "syn", "est", "sec": monster section, "hpb": monster HP before the hit,
             "ammo", "ms", "dot": 1, "kov": effective KO (absent for remote-owned),
             "st": {"poison"|"s1"|"s2"|"s4": effective buildup}} ],
  "shots": [ {"t", "src", "m", "ammo", "st"} ],
  "monsters": {key: {"name", "species", "large", "max_hp", "first_t", "death_t",
                     "rage": [[t0, t1|None]], "hp": [[t, hp]],
                     "limp_pct", "capture_pct", "capturable",
                     "status": {slot: {"acc", "thr", "count", "active"}},
                     "parts": [{"i", "dur", "max", "count", "broken", "t", "src"}],   # i = -1: shared flinch counter
                     "events": [[t, "break"|"stun"|"poison"|"s1"|"s2"|"s4", part|None, src|None]]}},
  "hunters": {"0": {"weapon", "name", "local", "felyne", "hp_max", "drawn_s"}},
  "taken": [ {"t", "h", "kind": "hit"|"heal", "d", "hp", "sec", "m": monster key|None, "src": "infer"|"node"} ],
  "faints": [ {"t", "index", "m", "log": [last <= 8 taken events of that hunter]} ],
  "end", "combat": [start, end] }
```

Serialized hits are cached; dicts handed out are never mutated afterwards (a changed hit is replaced). Pure
analysis lives in `mhfu_meter/analysis.py` (`log_of` converts old records without `log`).

## Verification: oracle and selfcheck

`oracle.py` derives what really happened in a quest from raw RAM (or a `Sample`) with its own offsets table and its
own simpler rules; it imports none of the tracker, analysis, engine, store or UI code. Per monster it sums
`acc` growth times that frame's `defmult`, HP lost, drop frames, poison ticks, rage edges, status procs, part
changes; per quest it derives carts, outcome, combat window, hunters taken. `oracle.compare(truth, record,
snapshot)` returns mismatches for check ids such as `time.elapsed`, `carts.count`, `dmg.total`, `dmg.pre`,
`dmg.hits`, `dmg.synced`, `rage.intervals`, `status.procs`, `parts.state`, `capture.log`, `ammo.hits`, `taken.total`,
`src.sum`, `src.dps`, `poison.credit`, `poison.share`. Tolerances account for integer rounding (+-1 per hit),
overkill (damage capped at HP left, so the killing blows within 0.5 s of death may differ) and hits waiting to be
applied (about one frame, `RECENT_S`).

`python3 -m mhfu_meter selfcheck [--interval 2] [--log PATH]` runs the real Engine (private data directory, history
untouched) next to the game at the real cadence, decodes the same bytes with the oracle after every poll and compares
the running snapshot every `interval` seconds and the saved record at the end of each quest. Mismatches go to a log,
once per check unless values change (repeat limit 10 s).

## Observed data points and known edge cases

- A full low-rank hunt (2640 HP target, about 14 minutes, 154 HP drops sampled at 2 Hz) gave the modal drop 6 for a
  Heavy Bowgun Normal S Lv2 on hard parts; sampling at 2 Hz merges several hits, which is why exact per-hunter
  attribution needs the `acc[]` tally and per-frame sampling.
- The attack-node KO byte and motion value belong to the latest hit only; two hits in one sample share the last node
  (hence `node_hit` selection and weighted splits).
- Gunners have no attack-name table: shot power bytes (43, 29, 23, 22, 13, 11, 9, 6, 32 seen on a Heavy Bowgun)
  do not match published ammo powers (only 32 matches a Cluster bomblet's fixed damage), so shots are named by ammo.
- A remote-owned monster gives estimates (`synced`, `est`), never exact per-hit data.
- Hunter HP is sampled about every 0.1 s, so damage taken is coarser than monster damage.
- Early-version idea that was dropped: attributing by animation or ammo/sharpness consumption (needs 60 Hz sampling
  and breaks for bowguns); the `acc[]` tally made it unnecessary.
