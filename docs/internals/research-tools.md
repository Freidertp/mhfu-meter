# Research tools and reverse-engineering workflow

For contributors who research new memory fields or maintain the decoders. Scripts for exploring PPSSPP memory live or
from snapshots and recordings. They are research aids, not part of the product: they live in `tools/research/` (plus
`tools/record_ram.py` for recordings) and run from the repository root with the system Python (
`python3 tools/research/<script>.py`). Everything is read-only: the live ones open the same read-only shm fd as the
meter (`memory-access.md`), the offline ones only read files. Snapshots (`captures/`) and recordings (`recordings/`)
hold game memory and are local files, not distributed.

## Scripts

| Script | Input | What it does |
|---|---|---|
| `ramsnap.py <out.bin>` | live PPSSPP | Saves the whole 32 MB of PSP RAM (`0x08000000..0x0A000000`, read in 1 MB chunks) to a file. A snapshot's file offset for PSP address `a` is `(a & 0x3FFFFFFF) - 0x08000000`. |
| `zonewatch.py` | live PPSSPP, in a quest | Polls with the real `Poller`; whenever the local hunter's area id (`+0x29A`) or any large monster's area id changes, prints a line (`you=<id> boss=[(name, area, hp)]`) and, for the first two visits of each hunter area, waits 1.5 s and saves a RAM snapshot to `captures/zones/sec<id>_<unix time>.bin`. Used to learn area ids for `areas.py`; compare the printed ids with the in-game minimap. Runs until interrupted. |
| `framerate.py [seconds]` | live PPSSPP | Finds a per-frame u32 counter in PSP RAM and reports emulated frames per second. It takes three 32 MB snapshots 0.5 s apart, keeps u32 words that rose by 10..40 each time (up to 400 candidates), then samples them once per second and drops those that jump or go backwards or outside 0..90 per second; the median rate of the survivors is the emulated fps. It assumes the shm file name `ppsspp_0.ram` and offset `0x204000`. |
| `rec_timeline.py <recording dir> [step_s]` | recording from `record_ram.py` | Replays the bytes of a recording through the oracle's raw decoder (`oracle.decode_raw`) and prints a change log: overlay, quest state bytes (`0x09A05F00`, `0x09A05F06`), and per large monster its area, HP (coarsely, every 50 HP, or when dead), rage, status flags, broken mask, target, capture byte, status accumulators and part durabilities, plus each hunter's state and `hp <= 0`. Works on unfinished recordings. Default step 0.5 s. |
| `kitchen_state.py <snapshot>...` | RAM snapshots | Decodes everything about the Felyne Kitchen from snapshots (game overlay name, `P`, `K`, chefs and their whims and odds, order list and ingredient names, menu fields, buff fields, the predicted effect of the chosen pair). Layouts in `kitchen.md`. |
| `kitchen_tables.py [snapshot]` | lobby snapshot | Dumps the counts, categories per tier and the full effect table with flavour texts. |
| `kitchen_diff.py [dir]` | `k1 menu1 menu2 ate1 ate2 .bin` snapshots in a directory (default `captures/kitchen`) | Lists byte runs that are equal in the "closed" and "after" snapshots, equal in the two "menu" snapshots, and differ between the two groups: candidate "menu open" bytes. Prints only runs below `0x09F00000`. |
| `mips.py` | library | Tiny Allegrex (MIPS) disassembler over a snapshot: `Mem(path).listing(addr, n)` and `Mem.abs_refs(lo, hi, code_lo, code_hi)`, which finds `lui` plus `addiu` / load / store pairs that compose an absolute address in a range, i.e. cross-references to a global. Subset only; unknown encodings print as `.word`. |
| `tools/record_ram.py` | live PPSSPP | Records the exact RAM bytes the meter's Poller reads while quests run (see `recordings.md` and `memory-access.md`); replay with `mhfu_meter.mem_replay.replay(dir)`. |

## Workflow that produced the memory map

1. **Find a first handle.** Public CWCheat "HP Display" codes gave the monster pointer table and the HP, max HP and
   species offsets; verify them by watching HP fall during a quest (a first logger polled the table every 0.5 s and
   wrote changes to a JSON-lines file; a faster one polled at 60 Hz to see per-hit values).
2. **Sample at the right rate.** HP-only logs at 2 Hz merge hits; per-hit work needs per-frame sampling (the game
   updates at 30 fps, one frame is about 33 ms).
3. **Snapshot plus screenshot.** Dump the whole RAM (`ramsnap.py`) right when something changes on screen, together
   with a screenshot of the game window only, and name them by state (`closed`, `menu`, `ate`...). Then diff the
   snapshots (`kitchen_diff.py` style) to find the bytes that flip. Watchers that took such pairs automatically
   triggered on game overlay name changes, on area-id changes (minimap crop) and on HUD ammo-name changes (HUD crop).
4. **Read the code.** Disassemble the EBOOT and the loaded game overlay (`game_task.ovl` in quests, `lobby_task.ovl` in
   the village) from a snapshot with `mips.py`; find which function writes a field (`abs_refs`) and what it does
   with it. PPSSPP's JIT overwrites the first instruction of compiled blocks with `0x68xxxxxx` words, so code in a
   snapshot has holes; expect to infer them.
5. **Cross-check with the oracle.** Once a field is understood, put it into `oracle.py` with its own constants and
   run `selfcheck` or the end-to-end tests over recordings (`damage-attribution.md`).
6. **Record the status.** Mark every new offset VERIFIED (seen live), STATIC (read from code) or UNVERIFIED in
   `memory-map.md`.

Practical notes:

- Game-overlay-dependent addresses move: `lobby_task.ovl` is reloaded after every quest at a different place, so message
  tables inside it must be re-read, never cached by address.
- Entities are only readable while their pointer is in the monster table / hunter list; pointers are reused.
- Do not use the WebSocket debugger or cheats for research either; snapshots and the shm fd are enough.
- In-game screenshots help to confirm ids (areas, ammo names, kitchen pages) because RAM holds ids, not labels.
