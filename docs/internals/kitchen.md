# Felyne Kitchen: RAM layout and decoder (ULUS10391)

For contributors researching or maintaining the Felyne Kitchen ("Order Food") support: research findings and
implementation notes for `mhfu_meter/kitchen.py`. The decoder is read-only and pure: everything goes through
`rd(addr, n) -> bytes | None` (`PSPMemory.read`, or a snapshot file in tests and tools via `SnapshotReader`). It only
runs in the village (`lobby_task.ovl` loaded); the engine (`Poller._kitchen`) does a cheap menu check every poll and the
full decode when the menu is open, nothing has been decoded yet, or every 8th poll (`KITCHEN_EVERY`). A kitchen failure
never affects the damage meter.

All addresses are PSP addresses (file offset = address - `0x08000000`). Confidence: HIGH = confirmed by code and
data, MED = consistent with data but one sample, LOW = guess.

Tools used for the research (scratch scripts in `tools/research/`, see `research-tools.md`): `kitchen_state.py` decodes
a RAM snapshot, `kitchen_tables.py` dumps the effect tables, `kitchen_diff.py` diffs snapshots for candidate bytes,
`mips.py` is a tiny disassembler. `tools/render_food.py` draws the Food view from a snapshot (see
[testing.md](testing.md#offscreen-preview-tools)); the view itself is described in [ui.md](ui.md#views). PPSSPP's JIT
overwrites the first instruction of compiled blocks with `0x68xxxxxx` "emuhack" words, so code read from RAM has holes.

## Research status

| Feature | Status |
|---|---|
| (a) "Order Food" menu open | Decoded, medium confidence: `K+0x6C` = 1 while the menu is open, 2 while cooking, 0 otherwise; `K+0x74/0x78` = -1 until a meal is picked. More captures needed to rule out false positives (open questions below). |
| (b) today's ingredients | Decoded, high confidence: order list `K+0x8C`, count from a static table plus the first chef's level, names from the lobby message table. |
| (c) predict each pair | Decoded, high confidence: the game's own effect table is always in RAM at `0x09CCFB30`; the 2-chef tier matches a community guide ("TwoFelyne" page by Almar) on all 28 pairs, including Meat + Fish = nothing. |
| (d) chefs, level, whims | Decoded, high confidence for name, level, whim skill ids and odds; medium for experience and colour. |
| (e) record what was eaten | Decoded, medium confidence: pair index and chosen ids stay in `K`; buffs are written to the save struct at `P+0x69936..`. Field meanings beyond HP/stamina need a capture of a meal that actually does something. |

All five are implemented in `kitchen.py`.

## Base pointers

| Name | How to get it | Value in all captures | Conf. |
|---|---|---|---|
| `P` (player save struct) | `u32 @ 0x089CC558` (`SAVE_PTR`; the same pointer the damage meter uses for the local hunter index) | `0x09999DA0` | HIGH |
| `K` (kitchen menu object) | `u32 @ 0x09CFB998` (`KITCHEN_PTR`; an EBOOT global, loaded by code at `0x0883932C` and by the lobby game overlay) | `0x09CFB8B0` | HIGH |

`K` exists in quests too (same address, menu fields zero). Money is `u32 P+0x696F0`. Both pointers must pass
`0x08800000 <= p < 0x0A000000` and 4-byte alignment.

## (a) Menu-open signal

`K = 0x09CFB8B0` in the captures; one snapshot per state (closed, menu page 1/2, page 2/2, cooking, after eating):

| Field | Closed | Page 1 | Page 2 | Cooking | After | Meaning |
|---|---|---|---|---|---|---|
| `s32 K+0x6C` | 0 | 1 | 1 | 2 | 0 | Menu state (its writer was not found; MED) |
| `s32 K+0x70` | 0 | 0 | 0 | 0 | 0 | Step: 0 = picking Meal A, 1 = Meal B, 2/3 = confirm (from code, HIGH) |
| `s32 K+0x74` / `K+0x78` | 0/0 | -1/-1 | -1/-1 | 7/0 | 7/0 | Meal A / Meal B ingredient id, -1 = none; set to -1 by menu init `0x09C1CBF0` (HIGH) |
| `s32 K+0x7C` | 0 | 0 | 1 | 0 | 0 | Page (HIGH) |
| `s32 K+0x80` | 0 | 1 | 1 | 1 | 1 | Tier = on-duty chefs - 1, set on menu init (HIGH) |
| `s32 K+0x84` | 0 | 0 | 0 | 7 | 7 | Cursor row 0..7 (HIGH) |
| `s32 K+0x88` | | | | | | Yes/no toggle in the confirm step (from code) |
| `u32 0x09B100C0` | 0 | 0x27 | 0x27 | 0x27 | 0 | Lobby game overlay UI id (generic; valid only with `lobby_task.ovl`) |
| `u8 0x09B100C8` | 0 | 1 | 1 | 1 | 0 | Same block, "dialog open" |
| `u32 0x09A0D400` | 0 | 1 | 1 | 1 | 0 | Generic "in a menu" (not kitchen-specific) |

Detector in `kitchen.menu_state`: game overlay name == `lobby_task.ovl` and `K+0x6C` in {1, 2} and
`u32 0x09B100C0 == 0x27` (`UI_ID_ADDR`, `UI_ID_KITCHEN`). Returns 1 (menu open), 2 (cooking) or 0. The text buffer
hits ("Today's Meals" at `0x09FFE440`) are not needed.

Risk: the writer of `K+0x6C` was not found, so it could be a generic kitchen-task state that is also non-zero in the
Kitchen Board / BBQ menus, or might not reset after "Quit".

## (b) Today's menu

- `u32 K+0x8C [16]`: a permutation of ingredient ids 0..15, reshuffled when the menu refreshes. The first N are
  offered, in screen order, 8 per page. HIGH (matched the on-screen list exactly). Valid already with the menu
  closed. Any id above 15 aborts the decode.
- N = `u8 COUNTS[level - 1]`, `COUNTS = 0x09CCFB20` = 5, 6, 8, 9, 10, 12, 13, 14, 16, with level = `s8 P+0x696FF`
  (the kitchen level of chef slot 0, the "highest ranking" chef; accepted range 1..9). Code `0x09C1CC38`. Level 4 -> 9.
  HIGH.
- Tier = number of chef records with status 3 ("Chef", on duty) - 1 (code `0x09C1C0A0`). HIGH. Valid 0..4.
- Name: the lobby game overlay message table at `0x0966A698` (`u32` offsets from the table start, 1963 entries, only
  present while `lobby_task.ovl` is loaded): ingredient name = message `172 + 16*tier + id` (172..251 = 5 tiers
  x 16). HIGH.
- Category: `u8 CATS[tier][id]`, `CATS = 0x09CCFAD0` (5 x 16). Category ids: 0 Meat, 1 Vegetable, 2 Fish, 3 Bran,
  4 Fruit, 5 Milk (dairy), 6 Drink (same order as messages 842..848). HIGH.

## (c) Effect table (always in RAM, also during quests)

`EFF = 0x09CCFB30`: 5 tiers x 28 entries x 6 bytes `{u8 type1, s8 val1, u8 type2, s8 val2, u16 flavour}`.

- Entry index for categories `a <= b`: `sum(7 - i for i < a) + (b - a)` (upper triangle, row-major); the game computes
  it at `0x09C1D720` and stores it in `K+0xD0`. Entry address = `EFF + 6 * (tier * 28 + index)`.
- Types: 1 Attack (value 3 = Attack Up S, 5 = L), 2 Defense, 3 Health, 4 Stamina, 5 Fire, 6 Water, 7 Thunder,
  8 Dragon, 9 Ice resistance; 0 = none.
- Flavour text = lobby message `252 + flavour` (252 = "It tasted... normal."). Messages 153..163 are the
  "X Increased! / Decreased..." lines in the same type order.
- Cross-check, tier 1 (2 chefs) vs the community guide: all 28 pairs match (for example Meat + Meat HP +20,
  Meat + Bran Def +15, Meat + Fish nothing, Meat + Fruit Fire +3, Meat + Veg Sta -25, Meat + Dairy HP -20, Meat +
  Drink HP +10, Bran + Veg Atk S, Bran + Drink HP +10 and Thunder +3, Dairy + Dairy Sta +25 and Atk S, Dairy + Drink
  Ice +3). In the "after eating" capture `K+0xD0 = 2` (Meat + Fish) and the game said "It tasted... normal." HIGH.
  Full dump: `python3 tools/research/kitchen_tables.py <snapshot>`.
- Open: is the table really indexed by the number of chefs (as the guides say) and not by something else? The code
  uses `K+0x80` = on-duty chefs - 1; confirmed only for 2 chefs.

## (d) Chefs

5 records at `P + 0x696FC + 0x70 * i` (`CHEF_BASE`, `CHEF_STRIDE`, `CHEF_SLOTS`; `0x09A0349C`, `0x09A0350C`, ...).
Slot order = the "Change Order" ranking.

| Offset | Type | Meaning | Conf. |
|---|---|---|---|
| `+0x00` | s8 | Status: 0 empty, 3 = on duty ("Chef"); other non-zero = hired but on break (guess) | HIGH (3) / LOW (rest) |
| `+0x01` | u8 | Name id -> `u32 ptr[192] @ 0x089B3724` (EBOOT, ASCII names) | HIGH |
| `+0x02` | s8 | Coloration (message `793 + n` in the lobby table? one chef had 11 = "Tea Tiger") | LOW |
| `+0x03` | s8 | Kitchen level | HIGH |
| `+0x04` | s16 | Experience (+10 per meal for every chef) | MED |
| `+0x06` | s8 | Unknown (main ingredient? info level?) | LOW |
| `+0x07..0x09` | u8[3] | The 3 whim skill ids | HIGH |
| `+0x0A..0x0C` | u8[3] | Whim odds row for level < 4 / 4..6 / >= 7 (value >= 15 = none) | HIGH |
| `+0x0E` | s8 | Bit flags (set / clear / test helpers at `0x09C1C360` / `0x09C1C3E0` / `0x09C1C460`) | LOW |
| `+0x4E` | u16[] | UTF-16 owner hunter name | MED |
| `+0x60` | 8 B | Owner hunter id | LOW |
| `+0x68` | 8 B | Felyne unique id | LOW |

- Whim skill name = EBOOT message table `0x089CC5C4` (`EBOOT_MSG`), message `1124 + id` (1124 = "No Kitchen Skills",
  1125 "FelyneDismantle[Hi]" ... 1173 "Crazy Lucky Cat"). MED: the names are right, the 1124 base is inferred. The
  decoder strips a leading "Felyne " from skill names.
- Whim odds: `WHIM_PROB = 0x09CCF628`, 15 rows x 3 u8 percentages (each row sums to 100): which of the 3 skills fires
  once the chef triggers. Example: a level-4 chef (row 4) = 25 / 30 / 45 %; a level-3 chef (row 8) = 15 / 40 / 45 %.
  Code `0x09C1DF50`. HIGH. Whether a chef triggers at all is decided per meal (flags `K+0xD8+i`, random chef
  `K+0xD4 = rand % chefs`, functions `0x09C1DED0` / `0x09C1DE50`); the trigger chance itself is not decoded.
  The game decides everything with its RNG at cook time, so the meter can only show odds, never the outcome
  (`WHIM_NOTE`).
- There is no separate "kitchen level": the first chef's level drives the ingredient count.
- The decoder shows chefs with non-zero status; `on_duty = status == 3`; whims are hidden if the odds row is >= 15
  or a skill name cannot be read.

## (e) What was eaten

- After cooking: `K+0x74` / `K+0x78` keep the two ingredient ids, `K+0x80` the tier and `K+0xD0` the pair index
  until the next menu open; `u8 P+0x69936` (`ATE_FLAG`) goes 0 -> 1 ("has eaten"). HIGH for the ids, MED for the
  flag. The decoder returns a meal only when the flag is 1 and ids are in range (0..15, tier 0..4).
- Buffs, all cleared together by `0x09C1AF30` (probably after a quest): `P+0x69936 .. P+0x69946`.

| Field | Meaning | Conf. |
|---|---|---|
| `s16 P+0x69938` | Stamina bonus; quest setup `0x088277E0` sets max stamina = 300 + value (clamp 75..450) | MED |
| `s8 P+0x6993A` | Copied to hunter `+0x38A` (attack-up level?) | LOW |
| `s8 P+0x6993B` | Read by the same setup code (defense?) | LOW |
| `s8 P+0x6993C` | Health bonus; max HP = 100 + value (cap 150) (`BUFF_HP`) | HIGH (from code) |
| `s8 P+0x6993D..0x69941` | Probably the 5 resistances (Fire..Ice) | LOW |
| `u8 P+0x69942 + i` (and a copy at `P+0xA9 + i`) | Whim skill id that fired for chef slot i, 0 = none (`WHIM_FIRED`) | HIGH (code `0x09C1E070`) |

  All zero in the "after eating" capture, which fits a "nothing" meal with no whim.
- `u32 P+0x696F8` went 4 -> 5 and `u8 P+0x380` `0x17` -> `0x18` on eating; meaning unknown.

## Decoder API (`kitchen.py`)

| Function | Purpose |
|---|---|
| `menu_state(rd, overlay=None)` | 0 closed, 1 open, 2 cooking (see (a)). |
| `Decoder.read(rd, overlay=None)` | Full state dict or `None` (wrong game overlay, unreadable data): `open`, `tier`, `chefs`, `ingredients` (`id`, `name`, `cat`), `combos`, `best`, `meal`. |
| `pair_index(a, b)` | Effect-table index for two categories. |
| `Decoder.combos` | Every category pair today's ingredients can make, sorted best first; each row has `cats`, `left`, `right`, `same`, `effects`, `effect` text, `negative`. A same-category pair needs two ingredients of that category. |
| `sort_key` | Fixed display order: Attack (bigger first), HP + Stamina, Defense, resistances, nothing, negative effects last; ties keep category order. |
| `Decoder.meal` | What was eaten: ingredient names, effect text, whim skill, ids, tier. |
| text helpers | `effect_text`, `combo_names`, `meal_line`, `chef_line`, `whim_text`, `whim_list`, `options_tip`, `pick`, `main_effect`. |

Implementation details worth knowing:

- Strings are read as UTF-8 first (translated games use UTF-8), falling back to latin1; a
  message that is not clean text (ASCII or letters with accents) raises and is never cached, so a half-loaded
  message table cannot leave garbage on screen.
- Message caches are keyed by `(index, offset)`: the village game overlay is reloaded after every quest at a different
  place, so a moved table is read again. EBOOT strings are cached forever; lobby strings only while the game overlay
  stays.
- Menu detection is deliberately isolated in `menu_state` because it is the only part with open false-positive
  questions.

## Open captures

Each is a RAM snapshot plus a screenshot taken at the same moment (see `research-tools.md`).

1. A meal that does something, with 2 chefs: Carefree Yogurt + Aged Cheese (expected Stamina +25, Attack Up S),
   snapped right after the result text; then Hardtack + Furahiya Cola another time (Health +10, Thunder res +3). Then
   one snapshot in the next quest's base camp. This pins the `P+0x6993x` fields and checks the hunter's HP/stamina. If
   a "X has activated Y" message appears, snapshot that too.
2. Menu false-positive checks: Order Food at the "Meal B" step and at the confirm question; right after backing out
   with Quit/cancel; the Kitchen Board open (also screenshot each chef's page: Kitchen Lv, Main Ingrd, Info Level,
   Coloration, skills, which is the ground truth for `+0x02` / `+0x04` / `+0x06`); item box open; talking to another
   village NPC.
3. A different chef count: put one chef on Break (Shift Chart) and reopen Order Food. Confirms status values,
   tier = on-duty count - 1 and the 1-chef names.
4. One snapshot after restarting PPSSPP and reloading the save (kitchen, menu closed), to confirm that the `P` / `K`
   pointers and the static tables keep their addresses.
