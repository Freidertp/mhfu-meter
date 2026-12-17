# Memory map (ULUS10391, PPSSPP 1.20.x)

Addresses, offsets and structures of the supported game build, for contributors who read or extend the decoder. All
addresses are PSP addresses ([memory-access.md](memory-access.md) explains how they are read). Values are little-endian.
The constants live in `mhfu_meter/addrs.py` (`addrs.NAME` below) and, for the kitchen, `mhfu_meter/kitchen.py`.
`mhfu_meter/oracle.py` keeps its own copy of the offsets on purpose, so a typo in `addrs.py` is caught by the end-to-end
checks.

Verification status used in the tables:

| Tag | Meaning |
|---|---|
| VERIFIED | Checked against the live game (a real 2-player hunt and later recordings). |
| STATIC | Read from disassembly (`game_task.ovl`, EBOOT) and consistent with a RAM image; not confirmed by watching it change live. |
| UNVERIFIED | A hypothesis, a single source, or only seen in a RAM image. |
| HIGH / MED / LOW | Kitchen research confidence (see [kitchen.md](kitchen.md)). |

## Where the first addresses came from

Public CWCheat "HP Display" cheat codes (CWCheat database "CWCheat-Database-Plus", the PPSSPP forum thread on MHFU HP
display, and the MHP3rd damage-number project as a reference for another game) gave the monster table and HP offsets;
they were decoded and then verified live. Everything else was found by watching RAM change during quests and by reading
the MIPS code of the EBOOT and of the game overlay `game_task.ovl` (see [research-tools.md](research-tools.md)).

## Globals

| Name | Address | Type | Meaning | Status |
|---|---|---|---|---|
| `GAME_ID_ADDR` | `0x0899A2A8` | 9 bytes | ASCII `ULUS10391`; mismatch = unsupported game | VERIFIED |
| `OVERLAY_ADDR` | `0x09A5F300` | header | Starts with magic `MWo3` (`OVERLAY_MAGIC`); NUL-terminated game overlay name at `+0x20` (`OVERLAY_NAME_OFF`, i.e. `0x09A5F320`). `game_task.ovl` = in a quest (`OVERLAY_QUEST`); `lobby_task.ovl` = village / gathering hall. **Every quest address below is valid only while the name is `game_task.ovl`.** | VERIFIED |
| `MONSTER_TABLE` | `0x09C12240` | `u32[20]` (`MONSTER_TABLE_LEN`) | Entity pointers of monsters, 0 = empty. Small monsters come and go on area change and a pointer can be reused by a different monster. Empty in the village. | VERIFIED |
| `HUNTER_MGR_PTR` | `0x09A4F204` | u32 | Pointer to the hunter manager; hunter entity pointers are `u32[6]` at `mgr + 0x0C` (`HUNTER_LIST_OFF`, `HUNTER_LIST_LEN`), 0 = empty. A 2-player hunt used slots 0 and 1. | VERIFIED |
| `LOCAL_PTR_ADDR` | `0x089CC558` | u32 | Pointer to the player/save structure `P` (value `0x09999DA0` in all kitchen captures). `u8 [P + 0x28]` (`LOCAL_IDX_OFF`) = hunter index of the local player (0 when this console created the quest or plays solo). | VERIFIED |
| `QUEST_TIMER` | `0x09A05F10` | u32 | Frames left, 30 per second (`FRAMES_PER_SEC`); 90000 = 50 min. Counts down during the quest and stops by itself when the target dies. 0 outside a quest. | VERIFIED |
| `QUEST_STATE` | `0x09A05F00` | u8 | Became 2 during the clear sequence (about 74 s after the kill). Before that 1 in one quest and 0 in another; stayed 0 on a failed quest. Only a hint. | VERIFIED (as a hint) |
| `QUEST_END` | `0x09A05F06` | u8 | Set when the quest ends: 4 = clear, 5 = fail (e.g. 3 faints), 7 = abandoned; 0 while running. The tracker uses 5 and 7; the oracle cross-checks 4, 5 and 7. | VERIFIED for 4 and 5; 7 not confirmed live |
| `QUEST_REWARD` | `0x09A05F14` | u32 | Zenny reward. Dropped 2700 -> 1800 on a faint but also 1800 -> 900 at completion (split between 2 players). Do not derive carts from it after the quest started; it is only stored. | VERIFIED |
| `QUEST_PENALTY` | `0x09A05F18` | u32 | Initial reward / 3 (900 for 2700, 1400 for 4200). While the quest runs, faints so far = `(3*penalty - reward) / penalty`; used only to seed the cart count when the meter starts mid-quest. | VERIFIED |
| `HUNTER_VTABLE` | `0x089BB3CC` | vtable | Vtable of player hunter entities. Any other valid vtable on a hunter slot is the Felyne comrade (one observed value: `0x089BB450`, hunter index 1 in a solo quest). | VERIFIED |
| `VTABLE_MIN/MAX` | `0x089B0000 .. 0x089C8000` | range | Valid entity vtables. | VERIFIED |
| `PARTY_BASE` | `0x09A1FFD8` | 4 x `0xC8` | Party table, see below. Survives (stale) back in the village. | VERIFIED (2 players) |
| `LOCAL_CHAR` | `0x0999A240` | struct | The local character (save data in RAM): name at +0, equipment at `+0x20` (`LOCAL_CHAR_EQUIP_OFF`). | VERIFIED |
| `COMRADE_NAME` | `0x09A03FB0` | 0x14 bytes ASCII | Felyne comrade record: NUL-padded name, its title (e.g. "Tea Tiger") follows at `+0x14`. Same in all 14 snapshots of one quest. Only one comrade was ever seen, so it is unknown whether this is the active or the first comrade. A UTF-16 copy at `0x09994104` is a menu text cache and is not used. | VERIFIED (one comrade) |
| `SPECIES_TABLE` | `0x09BB8AB0` | stride `0x1D0` per species id | Per-species data: f32 limp ratio at `+0x108` (`SPECIES_LIMP_OFF`; 0 = never captured), s16 base KO threshold at `+0x11A` (research only, no code reads it). The meter accepts a limp ratio only in `0.0..1.0`. | STATIC, values consistent (Rathalos 0.3, Giadrome 0.2, KO 80 = live `+0x566`) |

Observation (arithmetic on the numbers above, not a separate verification): `LOCAL_CHAR = P + 0x4A0` for
`P = 0x09999DA0`, and the save-file money offset `0x69250` plus `0x4A0` equals the RAM money offset `P + 0x696F0`, so
`P` is the save structure with the character record starting at `P + 0x4A0`.

Early probe values that are not used by the product (single source, UNVERIFIED): a mission timer at `0x09A05DD0` (u32, 0
outside missions, from the cheat database) and a "local player base" `0x090B3580` (+0x2E4 HP = 100/100, +0x298 u16
animation changed while moving) with candidates `+0x327` (u8), `0x090B4672`, `0x090B3B8C` (u16; maybe sharpness or
ammo). They predate the hunter-manager discovery.

## Entity layout (monsters and hunters share it)

Offsets are from the entity pointer. Monsters are listed in `MONSTER_TABLE`, hunters via the manager.

| Offset | Type | Name in `addrs.py` | Meaning | Status |
|---|---|---|---|---|
| `0x000` | u32 | `O_VTABLE` | Vtable. Hunters in a quest: `0x089BB3CC`. | VERIFIED |
| `0x1E6` | u16 | `O_HIDX` | Hunter index 0..3 (hunters only). | VERIFIED |
| `0x1E8` | u8 | `O_SPECIES` / `O_WEAPON` | Monsters: species id (table in [game-data.md](game-data.md#monsters-namespy)). Hunters: weapon class 0..10. | VERIFIED |
| `0x1E9` | u8 | `O_CLASS` | Entity class: 0 = hunter, 1 = monster. Read with `0x1E6` as one 4-byte read (u16 index, u8 weapon/species, u8 class). | VERIFIED |
| `0x274` | ? | | Size (from the cheat database). | UNVERIFIED |
| `0x285` | u8 | `O_HITFLAG` | Hit-pending flag: 2 from the moment a hit lands until the monster's next update (about 1 game frame, 33 ms). | VERIFIED |
| `0x298` | u8 | `O_STATE` | Main state. Hunters: 3 = fainted. (Early probes logged this as a u16 animation id.) | VERIFIED |
| `0x29A` | u16 | `O_SECTION` | Map area ("section") the entity is in; equal for hunter and monster sharing an area. Not the number shown in game (see [game-data.md](game-data.md#areas-areaspy)). | VERIFIED |
| `0x2E4` | s16 | `O_HP` | Current HP. | VERIFIED |
| `0x2F0` | u32 | `O_NODE` | Pointer to the attack node of the last hit; non-zero only during the pending window. For a hunter it is the node of the last hit the hunter took. | VERIFIED (monster side); hunter side seen in use |
| `0x2F4` | u32 | | Entity pointer of the hunter the monster targets. | STATIC |
| `0x384` | f32 | `O_DEFMULT` | Damage-taken multiplier ("defense"; 0.95 on the test quest). The meter accepts `0 < v < 4`, else 1.0. | VERIFIED |
| `0x388` | s16 | | Poison accumulator (see status table). | STATIC |
| `0x38C` `0x38E` `0x390` `0x392` `0x394` | s16 x5 | `O_PEND_S2` (first word; the rest follow in `ST_ORDER`) | Pending status buildup for slots s2, s1, poison, s4, KO (`ST_ORDER`), added by the hit function (`0x09C43558`) and applied+zeroed by `0x09AC85A8` on the monster's next update (same life cycle as pending damage). | STATIC (poison growth used live) |
| `0x3B8` | s16[8] | `O_PENDING` | Pending damage per body part, added by each hit, zeroed when applied. | VERIFIED |
| `0x41C` | s16 | `O_HUNTER_REDHP` | Hunters: red / recoverable HP cap. | STATIC (RAM image) |
| `0x41E` | s16 | `O_MAXHP` / `O_HUNTER_MAXHP` | Max HP (hunters too: 100 at quest start; the meter accepts 50..300 and >= current HP). | VERIFIED |
| `0x440` / `0x566` | s16 | | KO (stun) accumulator / threshold. | STATIC |
| `0x444` / `0x446` | s16 | | s2 threshold / accumulator. | STATIC |
| `0x44A` / `0x44C` | s16 | | s1 threshold / accumulator. | STATIC |
| `0x450` | s16 | | Poison threshold. | STATIC |
| `0x456` / `0x458` | s16 | | s4 threshold / accumulator. | STATIC |
| `0x482` | u16[4] | `O_ACC` | Cumulative raw damage dealt to this monster by hunter index 0..3. The game's own per-hunter tally; includes remote players' hits when this console simulates the monster. Read as u16 with wraparound. | VERIFIED |
| `0x4BC` | s8 | `O_CAP_BYTE` | Modifier selector for the limp / capture ratio. | STATIC |
| `0x4C2` | u8 | `O_PART_MODE` | 1 = one shared flinch counter, 8 = per part, 9 = per part plus a 9th special counter. | STATIC |
| `0x4E8` | 6 x 12 B | `O_EQUIP` (`EQUIP_LEN = 0x48`) | Hunters: equipment records `{u8 used, u8 kind, u16 id, ...}`: weapon (kind 5 = blademaster, 6 = gunner), then 5 armor pieces (kind 0..4). Byte-identical copy of the party slot's equipment. `+0x4E9` = weapon kind, `u16 +0x4EA` = weapon id within that kind (neither has a constant in `addrs.py`; the meter does not use them). | VERIFIED |
| `0x50E` / `0x511` | u16 / u8 | `O_TARGET` | Hunter index chosen by the monster AI (function `0x09AD10E0`); `0x511` is the u8 copy, 255 = none (this is what the meter reads, valid 0..3). Felyne target 1 shows `-> Felyne`. | STATIC, UNVERIFIED live |
| `0x522` | u8 | `O_STATUS` | Status flags: `0x01` s1 (tranquilize), `0x02` s2 (sleep), `0x04` poisoned (`POISON_BIT`; poison ticks subtract HP directly), `0x08` s4 (paralysis), `0x10` KO (stunned). | VERIFIED (poison, tranq, sleep, paralysis, stun confirmed live) |
| `0x55C` | u8 | | Gunner ammo-menu cursor. Not used. | VERIFIED as "not the loaded ammo" |
| `0x56C` | s16 | `O_RAGE` | Rage frames left (30 fps); the meter shows it rounded up in seconds. | VERIFIED |
| `0x577` | u8 | `O_BROKEN` | Bitmask of parts depleted at least once (first depletion of a breakable part = break). | STATIC |
| `0x57C + 8*i` | 8 B x 8 | `O_PART_BASE`, `PART_STRIDE`, `PART_N` | Part i: u8 `+0` active, s16 `+4` durability (falls by applied part damage), u8 `+6` depletion count (max 15). Durability is refilled from the species table after each depletion (`0x09AD3C10`). | STATIC |
| around `0x580` | | | The CWCheat notes put status accumulation and part counters "around `+0x580`". Superseded by the `+0x38C..` / `+0x440..` / `+0x57C` offsets above. | UNVERIFIED |
| `0x612` | u8 | `O_DRAWN` | Hunters: weapon drawn (1) / sheathed (0). 4 was seen on a gunner in a RAM image. | partly verified |
| `0x638` | u32 | `O_FLAGS` | Flags; `0x20` (`ENRAGED_BIT`) = enraged. | VERIFIED |
| `0x689` | u8 | `O_AMMO` | Gunners: loaded ammo id (HUD-confirmed), valid 0..63 (`AMMO_MAX`), larger = garbage. Read only for Heavy and Light Bowguns, for every hunter. | VERIFIED |
| `0x6D8` | u8 | | Bitmask of hunters the monster has noticed. | STATIC |
| `0x6DB` | u8 | `O_OWNED` | Ownership: non-zero = this console simulates the monster (hits applied locally); 0 = the other console does. See [damage-attribution.md](damage-attribution.md#monster-ownership-multiplayer). | VERIFIED |

Notes on the entity:

- Monster entity filter used by the Poller: pointer in range and aligned, vtable in `VTABLE_MIN..VTABLE_MAX`,
  `+0x1E9 == 1`, max HP > 0. Hunter filter: vtable valid and hunter index <= 3; a hunter is a "player" when its vtable
  is `0x089BB3CC` and its class byte is 0.
- Monster bulk read window `BULK_START..BULK_END` = `0x280..0x4A0`; "slow block" `SLOW_START..SLOW_END` =
  `0x4BC..0x63C`.
- Hunters hit by monsters: the same node-pointer (`+0x2F0`) / hit-flag (`+0x285`) pipeline is expected on hunters
  (`0x09C448E8` stores the node on the hit entity). The tracker uses it to name the monster that hit a hunter.

### Status slots

| Slot | Pending (`+`) | Accumulator | Threshold | Flag bit in `+0x522` | Meaning | Status |
|---|---|---|---|---|---|---|
| `s1` | `0x38E` | `0x44C` | `0x44A` | `0x01` | Tranquilizer: +80 per tranq shot; the flag rises only when the monster is trapped/capturable (shown TRANQUILIZED); buildup capped at the threshold | confirmed live |
| `s2` | `0x38C` | `0x446` | `0x444` | `0x02` | Sleep (threshold 30 on Bulldrome) | confirmed live |
| `poison` | `0x390` | `0x388` | `0x450` | `0x04` | Poison | VERIFIED live |
| `s4` | `0x392` | `0x458` | `0x456` | `0x08` | Paralysis (threshold 150) | confirmed live |
| `ko` | `0x394` | `0x440` | `0x566` | `0x10` | Stun | confirmed live |

A threshold of 0 or less means immune. `addrs.ST_PAIRS` is `{slot: (accumulator, threshold, bit)}`;
`addrs.ST_ORDER = ("s2", "s1", "poison", "s4", "ko")` is the order of the five pending words starting at `0x38C`.
(Before they were confirmed live, which of s1/s2/s4 was paralysis or sleep was UNVERIFIED; the status-animation code at
`0x521` mapped 1 -> bit 0x01, 2 -> 0x02, 4 -> 0x08, 5 -> 0x10.)

KO per hit = node KO value (`+0x30`) x hit-zone stun percent / 100 (x1.1 with a skill), added to `+0x394` (hit function
`0x09C44D48`). Status accumulate/threshold/proc is handled by functions `0x09ACC170..0x09ACC434`.

### Capture and limp

Species limp ratio `r` (species table, `+0x108`) and modifier `m` from s8 `+0x4BC`: `< 8` -> 1.0, `8..15` -> 0.5,
`16..23` -> 0.6, `>= 24` -> 0.5. Limp when HP below `r*m` of max HP; capturable when
`HP <= trunc(maxHP * (r + 0.1) * m)`; never for species 54, 59, 60, 64, 65, 76, 79, 80, 88 (`addrs.NOT_CAPTURABLE`).
Code `0x09AD8458`, `0x09AD85C0`. STATIC; consistent with community data (Rathalos `m = 0.5` -> limp 15 %, capture 20 %).
`tracker.capture_info` implements the formula; the UI reads its result.

## Attack node

Pointer from `monster + 0x2F0`; the meter reads `NODE_READ = 0x40` bytes.

| Offset | Type | Name | Meaning | Status |
|---|---|---|---|---|
| `0x10` | u32 | `N_OWNER` | Owner entity (the attacker): a hunter (class 0) or a monster (class 1). | VERIFIED |
| `0x1E` | u8 | `N_MOTION` | Motion value of the attack in percent (the same numbers community damage FAQs list). Hammer 52 / 20 / 100 seen. 0 = item or other, no damage. | VERIFIED |
| `0x1F` | u8 | `N_DTYPE` | "Damage type" byte (1, 2, 3 seen; 10 / 19 / 30 with motion 0 = items). **Not** cut/impact/shot: hammer hits carry 1, 2 and 3. Hypothesis: the reaction inflicted on allies (1 flinch, 2 trip, 3 launch; hammer upswing 100 = 3, spin finisher 40 = 2). Never shown in the UI. | UNVERIFIED |
| `0x28` | u16 | | Status flags: bit `0x01` -> s2, `0x02` -> poison, `0x04` -> s4, `0x08` -> s1 (applied at `0x09C45008`). | STATIC |
| `0x2A` | u8 | | Status amount. | STATIC |
| `0x2B` | u8 | `N_CRIT` | Bit `0x80` = critical hit, `0x40` = negative critical (low bits: 1 on all hammer hits, 7..28 on bowgun shots; meaning unknown). | VERIFIED (bits) |
| `0x30` | u8 | `N_KO` | KO/stun value. | VERIFIED |

A Felyne's special attack was seen as node motion 12, dtype 2 (whether power 12 is a bomb is not verifiable).

## Hunter name sources

Names are UTF-16LE, max 8 characters, NUL-padded when shorter (HIGH confidence for the 2-player case).

| Place | Layout |
|---|---|
| Party table `PARTY_BASE = 0x09A1FFD8`, `PARTY_SLOTS = 4` x `PARTY_STRIDE = 0xC8` (the code loops at `0x088AF0A8` / `0x088AF7F4` walk 4 x `0xC8` from here) | slot + `0x08` = name (`PARTY_NAME_OFF`, `PARTY_NAME_LEN = 0x10` bytes); slot + `0x40` = equipment (`PARTY_EQUIP_OFF`), `0x48` bytes byte-identical to the hunter entity's `+0x4E8`. Slot i = hunter index i in the quest RAM image. |
| Local character `LOCAL_CHAR = 0x0999A240` | name at +0, equipment at `+0x20`. |

`Poller._hunter_name` reads slot `hunter_index` and accepts its name only if that slot's equipment equals the entity's;
otherwise it tries the other slots, then the local character, else `None`. This guards against the slot order differing
from the hunter index when the local player joins another player's quest (UNVERIFIED case: local index != 0) or with 3-4
players. The Felyne comrade has no name or weapon in these tables; its name comes from `COMRADE_NAME`.

### Hunter weapon class (`+0x1E8`, hunter vtable only), HIGH confidence

0 Great Sword, 1 Heavy Bowgun, 2 Hammer, 3 Lance, 4 Sword & Shield, 5 Light Bowgun, 6 Dual Blades, 7 Long Sword, 8
Hunting Horn, 9 Gunlance, 10 Bow (`weapons.RAW_TO_KEY`; the game's own order). Evidence:

- 14 `lbu 0x1E8; sltiu 11; jr table` switches in EBOOT / `game_task` (11 classes). The sheathe switches at `0x088D5B6C`
  (table `0x08932538`) and `0x088D4534` (table `0x0893250C`) group 0+7 (GS/LS), 1+5 (HBG/LBG), 4+6 (SnS/DB).
- Gunner-only helpers `0x088D27F4` / `0x088D2830` require equip kind 6 and class 5 / 1.
- The ammo menu at `0x088D7B58` has 25 entries for class 10 (bow coatings) vs 24 for bowguns.
- The save file's weapon-usage counters use the same permutation (see `game-data.md`).
- Live: in a 2-player recording the partner (hunter 1), whose hits had hammer motion values 52 / 20 / 100, has class 2;
  the local player has class 1 with equip kind 6 (gunner). The value is read for every hunter entity, so remote players
  work the same way.

## How the game applies damage (disassembly plus live data)

The hit function adds `raw` to `pending[part]` and to `acc[attacker.hunter_index]` (only if the attacker is a hunter),
sets `+0x285 = 2` and stores the node pointer in `+0x2F0`. On the monster's next update, for each part:
`HP -= max(1, trunc(pending[part] * defmult))`; then pending, the flag and the node are cleared. Observed: raw 22 -> HP
-20, 43 -> -40, 102 -> -96 with `defmult` 0.95; over a whole hunt `sum(acc) * 0.95` matched the HP lost within 1 %.
`pending` slot index = body part index (parts are shown by index; see [game-data.md](game-data.md#body-parts)).

When this console does not own the monster (`+0x6DB == 0`) the local hit function stops early for all hunters: it only
stores the node in `+0x2F0` for one frame, and HP arrives later as bare drops.

## Felyne Kitchen addresses

See [kitchen.md](kitchen.md) for the layouts and confidence levels (`P` = `u32 @ 0x089CC558`, `K` = `u32 @ 0x09CFB998`,
tables at `0x09CCFAD0`, `0x09CCFB20`, `0x09CCFB30`, `0x09CCF628`, message tables at `0x0966A698` and `0x089CC5C4`).

## Not found

Still not found: a per-hit damage log and any per-player damage record other than the `acc[]` tally. The first research
round also listed rage and the limp threshold as missing; both were found later (`+0x56C` / `+0x638` and the species
table `+0x108`).
