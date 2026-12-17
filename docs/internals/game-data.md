# Game data tables

The lookup tables that translate RAM values into names, and where their contents come from, for contributors who add or
correct entries. RAM holds ids, not labels (the Felyne Kitchen strings are the exception, see [kitchen.md](kitchen.md)),
so the tables are maintained by hand in `mhfu_meter/`. They come from observation of the running game, disassembly of
the EBOOT and overlays, decoding of the game's own data files, and public community guides, as listed per table. Nothing
from the game's data is bundled.

| Module | Maps | Source of truth |
|---|---|---|
| `names.py` | entity species id (`+0x1E8`) to monster name, large vs small | observed live, per id |
| `areas.py` | entity section id (`+0x29A`) to area label | rebuilt from the minimap textures, validated against ids seen live |
| `weapons.py` | hunter weapon class byte (`+0x1E8`) to canonical key / name | disassembly plus live (see [memory-map.md](memory-map.md#hunter-weapon-class-0x1e8-hunter-vtable-only-high-confidence)) |
| `ammo.py` | loaded ammo id (`+0x689`) to name, short name, status | HUD-confirmed order, partly confirmed live |
| `attacks.py` | (weapon, motion value, dtype) to attack name | community damage FAQs, partly confirmed live |

## Monsters (`names.py`)

`LARGE` and `SMALL` map species id to name; `species_name(id)` returns `Monster #<id>` for an unknown id and
`is_large(id)` is true only for ids in `LARGE`, so unknown monsters are treated as small (and are not counted by
default).

Large: 1 Rathian, 2 Fatalis, 6 Yian Kut-Ku, 7 Lao-Shan Lung, 8 Cephadrome, 11 Rathalos, 14 Diablos, 15 Khezu, 17
Gravios, 20 Gypceros, 21 Plesioth, 22 Basarios, 26 Monoblos, 27 Velocidrome, 28 Gendrome, 31 Iodrome, 33 Kirin, 36
Crimson Fatalis, 37 Pink Rathian, 38 Blue Yian Kut-Ku, 39 Purple Gypceros, 40 Yian Garuga, 41 Silver Rathalos, 42 Gold
Rathian, 43 Black Diablos, 44 White Monoblos, 45 Red Khezu, 46 Green Plesioth, 47 Black Gravios, 48 Daimyo Hermitaur, 49
Azure Rathalos, 50 Ashen Lao-Shan Lung, 51 Blangonga, 52 Congalala, 53 Rajang, 54 Kushala Daora, 55 Shen Gaoren, 58 Yama
Tsukami, 59 Chameleos, 60 Rusted Kushala Daora, 64 Lunastra, 65 Teostra, 67 Shogun Ceanataur, 68 Bulldrome, 71 White
Fatalis, 72 Yama Tsukami, 75 Tigrex, 76 Akantor, 77 Giadrome, 78 Yian Garuga, 79 King Shakalaka, 80 Vespoid Queen, 81
Nargacuga, 82 Hypnocatrice, 83 Lavasioth, 84 Copper Blangonga, 85 Emerald Congalala, 86 Plum Daimyo Hermitaur, 87 Terra
Shogun Ceanataur, 88 Ukanlos, 89 Furious Rajang.

Small: 3 Kelbi, 4 Mosswine, 5 Bullfango, 9 Felyne, 12 Aptonoth, 13 Genprey, 16 Velociprey, 19 Vespoid, 23 Melynx, 24
Hornetaur, 25 Apceros, 30 Ioprey, 34 Cephalos, 35 Giaprey, 56 Great Thunderbug, 57 Shakalaka, 61 Blango, 62 Conga, 63
Remobra, 66 Hermitaur, 69 Anteka, 70 Popo, 73 Ceanataur.

Notes:

- Ids 58 and 72 are both named "Yama Tsukami", and ids 40 and 78 both "Yian Garuga"; the sources do not say why
  (presumably variants that share a name). Both tables keep the duplicates as they were observed.
- First live ids: Daimyo Hermitaur = 48 (2640 HP, low rank); small monsters seen with 44 / 55 / 110 / 220 / 330 max HP
  had ids 19, 23, 13, 25, 34.
- The species table in RAM (`0x09BB8AB0`, stride `0x1D0` per species id) holds per-species numbers such as the limp
  ratio and base KO threshold (see [memory-map.md](memory-map.md#globals)). The never-capturable set is ids 54, 59, 60,
  64, 65, 76, 79, 80, 88 (`addrs.NOT_CAPTURABLE`).

To add or correct a monster: read `+0x1E8` of its entity while it is in a quest (class byte `+0x1E9 == 1`), note its
name in the game, and add the id to `LARGE` or `SMALL`. Keep `oracle.py`'s independent `LARGE` copy in sync (the
end-to-end checks compare the two).

## Areas (`areas.py`)

The entity u16 `+0x29A` is an internal area id. It does not follow the number shown in game, and no table in RAM or in
the game files maps it to that number. Each map's minimap is a 160x160 texture (DATA.BIN files 5360..5386, TMH, CLUT8,
swizzled) with the area numbers drawn into it, and the game only keeps a position per id on that texture.

The table in `areas.py` was rebuilt from those textures: the digits were read with exact glyph templates, a per-map
scale and offset was fitted from the area centres (per-id position table at `0x09CDF040`, 32 bytes per id: f32 x, y, ?,
?, w, h) to texture pixels, and each number was matched to the nearest area, the unnumbered one being the camp. The
per-map id lists at `0x09CE480C` (32 entries, indexed by the map index at struct `+0x284`) always start with the camp.

Validation: every id confirmed on screen during play matched (27 ids on Snowy Mountains, Swamp, Desert and Jungle), and
on six maps whose id lists are stored in area order the fitted numbers reproduce that order exactly.

`area_label(id)` returns the label, or `None`. `MAPS` (name to `{id: label}`) is the source; `AREA_LABELS` and
`AREA_MAPS` are derived from it. In v19 the table covers every map with a numbered minimap, including the three Tower
variants and Snowy Mountains Peak (v18 covered the other 24 maps).

- `MAPS` has 28 maps and 221 distinct ids (`len(MAPS)`, and the size of the union of the id sets). `AREA_LABELS` has 220
  entries.
- Ids shared between maps: Jungle 120 (Area 10) and Volcano 169 (Area 8) by their day and night versions; 89 (Camp) by
  Great Arena, Arena and Moat Arena; 121 to 123 and 127 to 130 by Tower 2 and Tower 3. Id 127 is Area 6 in Tower 2 and
  Area 7 in Tower 3, so it gets no label (`None`). The other shared ids have the same label in every map.
- Ids present in a map's list but without a number on the minimap (probably the secret areas, for example Desert 7,
  Swamp 9, Snowy Mountains 6) return `None`.
- Tower (three variants, map index 13 to 15, minimaps 5374 to 5376) has a two-panel minimap: each panel is squeezed to
  half the texture width, so the fit uses one scale per axis and one offset per panel. In Tower 2 and 3, ids 122 (Area
  1) and 129 (Area 4) sit almost at the same spot; if the game ever shows the opposite, swap them.
- Snowy Mountains Peak (map index 23, minimap 5381): 81 Camp, 80 Area 1.
- The town is not covered; its ids return `None`.
- The names of the older maps (Old Jungle, Old Desert, Old Swamp, Old Volcano) and Great Forest were inferred from the
  texture colours and area counts; the numbers are reliable, the names may need a check in game.
- Where a label is `None`, the HP block shows no area and the Areas view shows `Area <id>`, or "Unknown" when the id is
  0.

## Weapons (`weapons.py`)

Canonical keys: `gs ls sns db hammer hh lance gl lbg hbg bow` with display names Great Sword, Long Sword, Sword &
Shield, Dual Blades, Hammer, Hunting Horn, Lance, Gunlance, Light Bowgun, Heavy Bowgun, Bow. The raw class byte of a
hunter entity (`+0x1E8`) is the game's own order, in the order the classes were introduced in the series:

| Raw | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Key | gs | hbg | hammer | lance | sns | lbg | db | ls | hh | gl | bow |

Evidence is listed in [memory-map.md](memory-map.md#hunter-weapon-class-0x1e8-hunter-vtable-only-high-confidence). The
save file's usage counters use the same permutation: the on-screen order (GS, LS, SnS, DB, Hammer, HH, Lance, GL, LBG,
HBG, Bow) maps to raw indices `[0, 7, 4, 6, 2, 8, 3, 9, 5, 1, 10]`. `decode(raw)` returns `None` for unknown values. The
weapon id (`u16 +0x4EA`) is not used.

## Ammo (`ammo.py`)

The id is the u8 at hunter entity `+0x689` (HUD-confirmed; `+0x55C` is the ammo-menu cursor and is not used), read only
for Heavy and Light Bowguns. Ids 0..27 follow this order; the ones confirmed live are 1, 6, 9, 20, 22, 24, 26. Ids from
28 are unknown and are shown as `Ammo #N` (never guessed). Values above 63 are treated as garbage.

| Ids | Ammo |
|---|---|
| 0-2 | Normal S Lv1-3 |
| 3-5 | Pierce S Lv1-3 |
| 6-8 | Pellet S Lv1-3 |
| 9-11 | Crag S Lv1-3 |
| 12-14 | Clust S Lv1-3 |
| 15-19 | Flaming S, Water S, Thunder S, Freeze S, Dragon S |
| 20-21 | Recov S Lv1-2 |
| 22-23 | Poison S Lv1-2 (status slot `poison`) |
| 24-25 | Para S Lv1-2 (status slot `s4`) |
| 26-27 | Sleep S Lv1-2 (status slot `s2`) |

Short names are used in dense views ("Normal 2", "Clust 3", "Flaming"). `status(a)` returns the status slot a known ammo
adds; `plausible(a, slot)` says whether ammo `a` can have caused buildup of `slot` (unknown ids may have caused
anything). To extend: change ammo in game while watching `+0x689` next to the HUD name, then append rows in the same
order (the id order is positional, built in `_TABLE`).

Published ammo powers (Normal S Lv1/2/3 = 6/12/10, Pierce 10/9/8, Pellet 5, Crag 3 plus a fixed blast, Cluster 6 plus
32-damage bomblets) do not match the attack-node motion bytes seen on the local Heavy Bowgun, so shots are not named by
power.

## Attacks (`attacks.py`)

`attack_name(weapon, motion, dtype=None)`:

- `TABLE[weapon_key][motion] = name`, or `TABLE[weapon_key][(motion, dtype)] = name` (checked first).
- Motion 0 -> "Item / other (no power)". Unknown melee motion -> "Unknown attack (power N)". Gunner shot without a known
  ammo -> "Shot (power N)". The UI never shows raw "MV" or damage-type numbers.
- Values shared by several moves are joined with " / " (the meter cannot tell them apart), for example hammer 20 =
  "Smash 2 / Draw / Spin / Superpound 1st".
- `damage_kind(weapon)`: Impact for hammer and hunting horn, Shot for gunners, Cut for the other melee weapons.
- `is_known(...)` is true for motion 0 or a table hit.

The node's motion byte (`+0x1E`) is the move's motion value in percent, the same numbers community damage FAQs list.
Sources:

- Primary: "Monster Hunter Portable 2nd G - Melee Damage Formula FAQ" v1.01 by Deathslayer31 (GameFAQs, MHFU board),
  section 3b "Attack Percentages", all 8 melee classes.
- Dual Blades cross-check: "Dual Sword Guide" by mazereon (GameFAQs, MHFU): same values, except it lists the Demon Dance
  end as 20 x2 where Deathslayer31 lists one 40 hit; both are mapped.
- Hammer cross-check: a community wiki sandbox page "SecondGenMV" (combo 52 / 20 / 100, Superpound 20 + 76).
- Live validation: partner hammer hits recorded in a real 2-player hunt were 52, 20, 10, 40, 100, all in the table
  (combo, spin turns, spin finisher).

Confidence: hammer HIGH (live plus two sources); other melee MEDIUM (one FAQ, numbers not yet seen live; move names are
the community's English descriptions, not the game's).

Not covered (fall back to "Unknown attack"): Gunlance shells / Wyvern's Fire (fixed damage), kicks, Lance counters, and
any move missing from the FAQ. Note: a later recording also showed hammer node values 25 and 65, which are not in the
hammer table.

Gunners (lbg / hbg / bow) have no table. Power bytes seen on the local Heavy Bowgun (6, 9, 11, 13, 22, 23, 29, 32, 43)
do not match published ammo or arrow powers (Bowgun Damage Guide by VampireCosmonaut; Bow Damage Guide by Boldrin,
arrows 2..12); only 32 matches a Cluster bomblet's fixed 32 (raw = 32). Bowguns are therefore grouped by the loaded ammo
(`ammo.py`, `analysis.attacks`), the Bow by "Shot (power N)".

To add an attack: observe `(weapon, motion[, dtype])` in the Hits view or a recording; look the value up in the FAQ; add
it to the weapon's dict with a plain-English name; add `(motion, dtype)` only when the same motion needs two names.

## Body parts

Parts are tracked by index 0..7 (pending damage slots and part blocks); the game's own part names were not mapped and
the UI shows indices.

## Save file (research only, not used by the meter)

PPSSPP writes saves to `SAVEDATA/ULUS10391*` in its memstick folder. With PPSSPP's `EncryptSave = True` they are
encrypted in two layers; a decrypted copy contains totals only (quests per weapon, monsters hunted, play time, money),
no damage and no quest times.

- PSP layer: the PSP savedata cipher (AES-128-CBC based, per-game key; the hash is also stored in `PARAM.SFO`
  `SAVEDATA_PARAMS`), as documented by the `mhef` project (svanheulen). Output is `MHP2NDG.BIN` of 1,483,008 bytes.
- Game layer: a byte-substitution table, then each little-endian u32 word is XORed with a stream from two multiplicative
  generators (`k0 = k0 * a % m0`, `k1 = k1 * b % m1`, key = `(k0 << 16) + k1`), seeded from the last 4 bytes (after the
  substitution twice for the seed). For the US build the body ends at `0x16A0FC`, the multipliers are `0x215F % 0xFF8F`
  and `0xDFA3 % 0xFFEF` (defaults used when a half of the seed is 0), and a 20-byte SHA-1 of the body plus a fixed salt
  validates the result. The substitution table comes from the community save viewer `Daigo829/mhfu-save-viewer` and the
  key schedule from `HenryEx`'s `MHFU_SaveDecrypter.bms`.
- Layout of the decrypted body: three character slots at `0x1000`, `0x6C100`, `0xD7200`, each `0x6B100` long. Inside a
  slot: UTF-16 name in the first 20 bytes, play time (seconds) u32 `+0x3FC8`, pokke points u32 `+0x69248`, guild points
  u32 `+0x6924C`, zenny u32 `+0x69250`, quest-completion counts (u16 each, then a u32) from `+0x672D8` (chief, low rank,
  high rank, treasure, training, "nekoht" (meaning not stated in the sources), G), awards bitset at `+0x67400`,
  weapon-usage u16 array at `+0x678E0` indexed by raw class permutation (above), per-monster slain / captured / size
  counters at offsets taken from the viewer's table. The in-RAM copy of the character starts at `P + 0x4A0` (see
  [memory-map.md](memory-map.md#globals)).
