# Engine, snapshots, analysis and quest storage

The engine, the snapshot and log schemas, the analysis functions and the quest storage format, for contributors who
consume snapshots or records. Sources: `mhfu_meter/engine.py`, `tracker.py`, `analysis.py`, `store.py`, `history.py`.
Memory layout and the attribution algorithm are in [memory-map.md](memory-map.md) and
[damage-attribution.md](damage-attribution.md). The UI that renders snapshots is in [ui.md](ui.md), the kitchen decoder
in [kitchen.md](kitchen.md).

## Engine

`Engine(config=None, poller=None, store=None, clock=time.monotonic, link=None)`

| Method | Meaning |
|---|---|
| `start()` / `stop()` | Start the daemon thread `mhfu-poll` (also starts the link) / stop it, call `finish()`, stop the link. |
| `step()` | One poll, fed to the tracker; saves finished quests; returns the period to wait. Never raises (errors go to `last_error`). Tests and replays call it directly. |
| `finish()` | What `stop()` does after the thread ended: close a running quest as cut (partial), flush the merger, save, close memory. |
| `snapshot()` | Thread-safe dict for the UI (schema below). Adds `link` and `kitchen` to the tracker's snapshot. |
| `session()` | Full records finished since this engine was created (newest last, at most 50; partial ones included, the UI leaves them out). |
| `history(limit)` | Quest summaries from the store, newest first. |
| `load_quest(id)` | Full record, or `{}`. |
| `delete_quest`, `delete_all_quests`, `pin_quest`, `note_quest`, `prune_quests` | Quest-log management, all through the store; the tracker's history is refreshed afterwards. |
| `local_name()` | In-game name of the local hunter once seen (announced to the link partner). |
| `link_info()` | The `snapshot()["link"]` dict. |

### Quest lifecycle

Start, end, outcome, carts, combat clock and partial quests are defined in
[damage-attribution.md](damage-attribution.md#quest-lifecycle). Two facts matter here. `Engine` sets
`tracker.detect_join = True`, so a quest first seen mid-run is flagged partial. `Engine.finish()` (the meter closing)
closes a running quest as cut. A record is built only if the quest had hits, faints or a large monster. Records flagged
`partial` do not count in the session table, in `analysis.species_runs` and `best_delta`, or in the best-clear marks of
the quest log. The `snapshot()["compare"]` block is computed by `Tracker._compare` from the history summaries and does
not exclude partial clears.

### Saving (`Engine._save_finished`)

1. `Tracker.pop_finished()`; with a link, `_pick_records` chooses merged or local per quest (see the link doc).
2. If a meal was eaten in the village (kitchen decode, armed until the "has eaten" flag clears) it is stored once in the
   next saved record as `meal`.
3. The record is appended to `session()` and `Store.save`d. A failed write is kept in `last_error`.
4. After saving: `Store.prune(max_quests)` and the tracker's history (`Store.list(100)`) is refreshed. With a link,
   `_after_save` offers the record to the partner or asks for a complete one (see the link doc).

## Snapshot schema

`Engine.snapshot()` returns a JSON-serialisable dict. Times are seconds, damage is HP.

```python
{
    "status": "no_emulator" | "no_game" | "unsupported" | "village" | "quest" | "ended",
    "quest": None
    | {
        "id": "20261211-184345",  # local start time, also the record id
        "elapsed_s": 312.4,
        "timer_left_s": 2687.0,
        "carts": 1,
        "outcome": None | "clear" | "fail" | "ended" | "abandoned",
        "captured": False,
        "players": 2,
        "owned": None | bool,  # does this console simulate the first living large monster
        "partial": None | "start" | "end" | "both",  # only once the quest has ended
    },
    "monsters": [  # large first, then by slot; small ones only with include_small
        {
            "key": "090c7ae0#1",
            "species": 8,
            "name": "Cephadrome",
            "large": True,
            "hp": 645,
            "max_hp": 1679,
            "pct": 38.4,
            "enraged": False,
            "poisoned": False,
            "dead": False,
            "rage_s": None | int,
            "limp_pct": None | float,
            "capture_pct": None | float,
            "capturable": False,
            "area": None | str,  # area label while present and alive
            "target": None | int,
            "target_label": None | str,
        }
    ],  # hunter the monster AI targets
    "sources": [  # damage desc; only sources with damage > 0
        {
            "id": "h1",
            "kind": "player|comrade|poison|monster|remote|other",
            "label": "Partner",
            "local": False,
            "damage": 670,
            "pct": 64.1,
            "dps": 3.2,
            "hits": 26,
            "max_hit": 96,
            "avg_hit": 25.8,
            "crits": 4,
            "est_damage": 0,
            "name": None | str,  # raw in-game name (players only)
            "weapon": None | str,
        }
    ],  # canonical weapon key (players and comrades)
    "totals": {"damage": 1045, "dps": 5.1, "combat_s": 205.0, "est_damage": 0},
    "hits": [  # most recent last, at most max_hits (50), pre-start hits excluded
        {
            "t": 201.3,
            "source": "h1",
            "label": "Partner",
            "monster": "Cephadrome",
            "part": 5,
            "raw": 102,
            "dmg": 96,
            "motion": 100,
            "dtype": 3,
            "crit": 0,
            "ko": 45,
            "synced": False,
            "est": False,
            "weapon": "lbg",
            "ammo": None | int,
        }
    ],
    "compare": None | {"best_time_s": 402.0, "last_time_s": 455.0, "runs": 3},
    "log": None | {...},  # combat log, see below
    "link": {...},  # added by the Engine
    "kitchen": None | {...},  # added by the Engine; village only, see kitchen.py
}
```

Source ids: `h0`..`h3` are hunters by in-game index (including Felyne comrades), `poison`, `monster` (label "Monsters"),
`remote` (label "Others": damage on a monster simulated by the other console that could not be attributed), `other`
(label "Other"). Hunter labels: in-game name, else the `[names]` config (`you` for the local hunter, `p2`..`p4`), else
"You" / "P<n>". `est` / `est_damage` mark inferred damage, shown with a `~` prefix. `compare` uses saved `clear` runs
against the first target species.

`snapshot()["link"]` (from `Engine.link_info`):

| Key | Meaning |
|---|---|
| `configured` | `[link]` has `listen` or `peer`. |
| `state` | `"on"` or `"off"`. |
| `peer` | Names of the connected partners while up (at most three, then "and N more"), else `None`. |
| `peers` | List of those names. |
| `count` | While up, the number of merged partners capped at 3 (at least 1); else 0. |
| `merged` | The merged view is currently the one shown. |
| `label` | `"Link: <peer>"`, `"Link: on"`, `"Link: update needed"`, `"Link: full"` or `"Link: off"`. |
| `update_needed` | The meters have no link protocol in common. |
| `full` | The hub refused the connection because it has `max_peers` partners. |
| `error` | Last connection error, or the config problem when no link is built. |
| `rtt_ms`, `listening` | Only when a link exists. |

`state` is `"on"` while a connection is up and `"off"` otherwise, including while a link waits for a partner. The wire
side (`Link.status()`) is described in [live-link-protocol.md](live-link-protocol.md).

## Combat log (`log`)

`snapshot()["log"]` (`None` before the first quest) and the saved record's `"log"` have the same shape, so every
analysis works on live and saved quests. Times are seconds since quest start. Serialized hits are cached and never
mutated after being handed out.

```python
"log": {"v": 1,
  "hits": [{"t", "src": "h0", "m": monster key, "part", "raw", "dmg", "mot", "dt", "crit": 1|0|-1, "ko",
            "pre", "syn", "est", "sec", "hpb",
            "ammo"?, "ms"?, "dot"?: 1, "kov"?, "st"?: {"poison"|"s1"|"s2"|"s4": n}}],
  "shots": [{"t", "src", "m", "ammo", "st"}],       # zero-damage status shots of gunners
  "monsters": {key: {"name", "species", "large", "max_hp", "first_t", "death_t",
                     "rage": [[t0, t1|None]], "hp": [[t, hp]],        # >= 0.5 s apart, decimated past 1500 points
                     "limp_pct", "capture_pct", "capturable",
                     "status"?: {slot: {...}}, "parts"?: [...], "events"?: [[t, kind, detail, src]]}},
  "hunters": {"0": {"weapon", "name", "local", "felyne", "hp_max", "drawn_s"}},
  "taken": [{"t", "h", "kind": "hit"|"heal", "d", "hp", "sec", "m", "src": "infer"|"node"}],
  "faints": [{"t", "index", "m", "log": [last <= 8 taken events of that hunter within 60 s]}],
  "end": seconds, "combat": [start, end]}           # combat only once someone hit a large monster
```

Hit fields: `pre` = damage dealt before the meter joined (seeded from the per-hunter tally, one aggregated hit per
hunter), `syn` = relayed/synced hit with no per-hit detail, `est` = inferred, `dot` = poison damage over time credited
to the hunter who poisoned the monster, `kov` = effective stun buildup, `st` = effective status buildup, `ms` = monster
status flags at the hit (2 asleep, 8 paralyzed), `hpb` = monster HP before the hit. Hunter HP rules: a drop is a `hit`
(monster from the hunter's latched attack node, else the only live large monster in the hunter's section, else None); a
rise is a `heal`, merged with the previous heal of that hunter if under 1.5 s old; nothing is logged while fainted, and
the respawn refill is not a heal. `drawn_s` integrates time with the weapon drawn inside the combat window.

## Analysis (`analysis.py`)

Pure: no I/O, and it imports only small data modules of the package (`ammo`, `attacks`, `kitchen` for `meal_line`,
`weapons`). It does not raise on odd data (a bad value yields an empty table). Input is the `log` plus a `labels` dict
`{src_id: {label, local, kind, weapon, name}}` built by `labels_of(obj)` from a snapshot or record (`log_of` converts
old records that have no `log`).

| Function | Result |
|---|---|
| `segments(log)` | `quest`, then per large monster `m:<key>` and, for each of the three HP phases that have hits, `p:<key>:<0-2>` (labels `100-50%`, `50-20%`, `<20%`). Duplicate monster names are numbered. |
| `seg_hits`, `seg_window` | Hits of a segment and its time window. Quest window = the combat clock; a monster window = its first hit to its death; a phase = first to last hit. |
| `quest_times(log)` | `{search_s, fight_s}`: quest start to first hit, then the combat clock. |
| `damage_table(log, seg, labels)` | Rows per source: damage, pct, dps (live damage / window, min 1 s), hits (poison ticks are not hits), max/min/avg hit (synced hits are excluded from the hit statistics), crit and weak-hit percentages, stun total, `est` flag, rank; plus totals and `combat_s`. |
| `attacks(log, seg, src)` | Rows per attack name (or per motion value when unknown), plus `pre` and `sync` rows. Bowgun gunners get one row per loaded ammo with status buildup. A Felyne's moves are told apart by the node's power and damage type. |
| `parts`, `ko_table`, `statuses`, `status_bars` | Per-part damage, stun buildup, per-source status buildup, and the live buildup bars of one monster. |
| `breaks`, `stuns` | Part breaks and stun procs. |
| `taken_table`, `carts`, `rage_stats`, `first_hit`, `killing_blows`, `activity`, `areas`, `timeline`, `compare` | The other views' data. |
| `session_table(records)` | Rows per player name across non-partial records: damage, pct, dps (live damage over the summed combat windows), quests, carts; plus `quests` and `total`. |
| `species_runs(history, species)`, `best_delta(elapsed, history, species)` | Runs against a species (partial records excluded) and the delta against the best clear. |
| `outcome_word(rec)` | Chip text: `PARTIAL`, `CAPTURED` (a captured clear), else the outcome upper-cased. |
| `fmt_num(n, style)` | `full` `1,234` or `short` `1.2k` / `1.2M`. |
| `summary_text(obj, seg, mode)` | The Discord / CLI summary text; returns `"MHFU"` on any error. |

## Quest storage (`store.py`)

`Store(data_dir)` layout:

```
<data_dir>/quests/<id>.json      one record per quest
<data_dir>/trash/<id>.json       deleted quests (<id>.2.json, ... on a name clash)
<data_dir>/quest-meta.json       {"<id>": {"pinned": true, "note": "..."}}
```

- **Ids** are `YYYYMMDD-HHMMSS` of the quest start (local time) and must match `[A-Za-z0-9_.-]+`. `save()` appends `-2`,
  `-3`, ... on a collision unless `replace=True`.
- **Atomic writes**: temp file in the same directory, `fsync`, `os.replace`. Corrupt or malformed files are skipped by
  `list()`; a failed write leaves no temp file behind.
- **`list(limit)`** returns summaries newest first (0 = all) with `pinned` and `note` merged in. Summaries are cached
  per file by `(mtime_ns, size)` because records carry the whole log. Summary keys:
  `id, started, duration_s, outcome, captured, carts, targets, target_species, players, total_damage, partial, span`.
- **Pin / note**: stored only in `quest-meta.json`; an entry is dropped when it has neither. Notes are whitespace-
  normalised and cut to 60 characters.
- **Delete** moves the file to `trash/` (never unlinks a quest), stamps the trash file's mtime, drops its metadata, then
  trims `trash/` to the 20 newest files. `delete_all(keep_pinned=True)` moves everything except pinned quests.
- **Prune** (`[meter] max_quests`, default 200, 0 = unlimited): when the quest count exceeds the limit, the oldest
  unpinned quests beyond the newest `max_quests` unpinned ones go to `trash/`. Pinned quests are never pruned. It runs
  after every save and via `prune`.
- A record file is JSON with these keys (all produced by `Tracker.build_record`):

| Key | Content |
|---|---|
| `id`, `started` (ISO local time), `duration_s`, `combat_s`, `search_s` | Identity and times. |
| `outcome`, `captured`, `carts`, `carts_seed`, `faints`, `quest_state`, `reward_start`, `reward_end` | Result. |
| `targets`, `target_species` | Distinct large monsters, in order of appearance. |
| `players` | Per player/comrade: `label, name, local, damage, pct, dps, hits, max_hit, weapon`. |
| `total_damage`, `sources`, `monsters`, `hits`, `log` | Full detail; `hits` is the snapshot hit-dict list including `pre`; `log` is the combat log. |
| `span` | `{wall0, wall1, timer0, timer1}`: wall clock and quest timer at first and last sample (used to match partial records). |
| `partial` | Only present when partial: `"start"`, `"end"` or `"both"`. |
| `meal` | Added by the Engine: the meal eaten in the village before the quest. |
| `link` | Added by the Engine when a link was configured: see below. |
| `supersedes` | Ids of partial records replaced by this adopted record. |

- `link` is `{merged: true, exact, peer, peers, est_damage, hp_lost, peer_frames, acq_sync, offset_s}` for a merged
  record, `{merged: false, peer, peers, reason}` when the merge was not used, and `{from_peer: true, peer, ...}` on a
  record adopted from the partner.
- Old files lack `name`, `local`, `weapon`, `span`; readers use `.get`.

### `history.py`

`clamp_off`, `page_label` (`"9-16 of 37"`), `best_clear_ids`, `history_word` and `session_line(table)` (quest count,
local damage, local dps, carts of the session row; with no local row the top damage dealer is used). `ROWS = 2` rows
move per mouse-wheel notch.

## Command line management

`history [N]`, `show <id>`, `compare <species>`, `pin|unpin <id>`, `note <id> <text>`, `delete <id>`, `prune` all work
on the store directly through an `Engine` without a poller thread. `record <file>` writes raw `Sample` JSON lines
(`replay <file>` runs the tracker over them); this is the older sample-level format, distinct from RAM recordings (see
[recordings.md](recordings.md)).
