# Weapon icons extracted from the user's ISO

How the meter reads weapon-class icons from the player's own game image, for contributors. Users: see `[icons]` in
[configuration.md](../configuration.md).

`mhfu_meter/isoicons.py` reads the 11 weapon-class icons (12x12 pixels) from the user's own game image and caches
them as PNGs. No Capcom data is stored in the repository or shipped with the program: the extraction happens at
runtime on the user's machine, and every failure only means the meter keeps its built-in vector icons.

The `DATA.BIN` block cipher and its decode table follow the `mhef` project by Seth VanHeulen (GPLv3); the code
re-implements it from its description. (The formal licence notice is maintained elsewhere in the repository.)

## Pipeline

```
ISO9660 image
  -> /PSP_GAME/USRDIR/DATA.BIN        (encrypted archive; first sector(s) = table of contents)
  -> file index 5355                   (a TMH texture bank)
  -> TMH image 0                       (256x256, CLUT8, swizzled)
  -> 12x12 cells                       (one per weapon class)
  -> PNGs + manifest.json in the cache
```

### 1. Find the ISO

Candidate order (`candidate_isos`): `[icons] iso_path` from the meter's `config.toml`; the most recent game in PPSSPP's
`ppsspp.ini` (`[Recent] FileName0`, read-only, only if it ends in `.iso` and exists; the file locations are
`paths.ppsspp_ini_candidates()`). If neither gives an ISO, set `[icons] iso_path`.
`python3 -m mhfu_meter extract-icons [--iso ISO]` runs the extraction and prints the result (exit status 1 on failure).
It always re-extracts, even when the cache is valid (`force=True`); `--iso` names the image to read, otherwise the
candidates above apply. The meter calls `ensure_cache()` then `load_sprites()` at startup.

### 2. ISO9660

The code walks the primary volume descriptor (sector 16, magic `\x01CD001`, root directory record at byte 156:
extent at +158, size at +166, 2048-byte sectors) and directory records (extent at +2, size at +10, name at +33 with
any `;version` suffix removed, case-insensitive).

Product check (`check_product`): the volume id (bytes 40..72 of the descriptor) must start with `MHFU`;
`UMD_DATA.BIN` must exist and its first 10 bytes must be `ULUS-10391` or `ULES-01213` (`PRODUCTS`). Otherwise
"unsupported game id".

### 3. DATA.BIN cipher

`decrypt(buf, lba)`:

1. Substitute every byte through a fixed 256-byte decode table (`bytes.translate`).
2. Treat the result as little-endian u32 words and XOR each word with a stream:
   `k0 = (lba >> 16) or 0x2345`, `k1 = (lba & 0xFFFF) or 0x7F8D`, then per word
   `k0 = k0 * 0x2345 % 0xFFD9`, `k1 = k1 * 0x7F8D % 0xFFF1`, key = `((k0 << 16) + k1) & 0xFFFFFFFF`.
3. Trailing bytes that do not fill a word are left as substituted.

The seed `lba` is the sector offset relative to `DATA.BIN` (0 for the table of contents), and one stream runs
across the whole buffer being decrypted (it is not restarted per sector).

Table of contents (`read_toc`): decrypt the first 4 bytes of the first sector with seed 0; that u32 `n` is the TOC
size in sectors (accepted range 1..256). Decrypt the next `n` sectors from the start of `DATA.BIN` with seed 0:
a u32 array of sector offsets. File `i` occupies sectors `toc[i] .. toc[i+1]` relative to `DATA.BIN` and is
decrypted with seed `toc[i]`. Sanity limit: an entry must be 1..4095 sectors.

The icon bank is file index `ICON_FILE_INDEX = 5355`.

### 4. TMH texture bank

- Header magic `.TMH0.14`; u32 image count at offset 8 (must be at least 1); first image header at `0x10`.
- Image header (little-endian u32s unless noted): size, ?, ?, has-CLUT flag, pixel-block size `pbs`, ?, format, then
  u16 width and u16 height. Required: 256 x 256, format 5 (CLUT8, 8 bits per pixel) and a CLUT.
- Pixel data starts at `0x10 + 0x20` and spans up to `0x10 + pbs`. It is PSP-swizzled: blocks of 16 bytes x 8 rows,
  left to right then top to bottom (`unswizzle`).
- The CLUT block follows at `0x10 + pbs`: u32 block size, ?, format (must be 3 = ABGR8888), entry count (must be
  256), then 256 u32 colours from `+16`: `r = v & 255`, `g = (v >> 8) & 255`, `b = (v >> 16) & 255`, `a = v >> 24`.

### 5. Cells

Each weapon class icon is a 12x12 cell at a fixed top-left position in the 256x256 atlas (`ICON_CELLS`, measured by
inspecting the decoded atlas):

| Key | x, y | Key | x, y |
|---|---|---|---|
| gs | 0, 194 | ls | 208, 226 |
| sns | 12, 194 | hh | 220, 226 |
| lbg | 24, 194 | hbg | 232, 226 |
| hammer | 36, 194 | gl | 244, 226 |
| lance | 48, 194 | bow | 208, 242 |
| | | db | 220, 242 |

A cell with fewer than 20 non-transparent pixels is rejected as empty. A SHA-256 over the 144 palette indices of the
11 cells in `WEAPON_KEYS` order is compared with `EXPECTED_CELLS_SHA256` for the known ULUS10391 file (a mismatch
means a different layout or a corrupted read; set it to `None` to disable). `render_atlas_png(iso, out.png)` writes
the full decoded atlas with the cells outlined, to validate or re-measure cells.

## Cache

- Directory: `icons/` under `paths.cache_dir()` (locations per platform in [configuration.md](../configuration.md)),
  written atomically.
- Files: `<key>.png` (12x12 ARGB32) for each key, and
  `manifest.json` with `version` (`MANIFEST_VERSION = 2`), `source` ISO path, `iso_size`, `iso_mtime`, `cells_sha256`
  and the `cells` positions.
- The cache is considered valid (`_cache_ok`) when the manifest version, cell positions and digest match and all 11
  PNGs exist; otherwise it is rebuilt from the first candidate ISO that works. Errors are reported once on stderr:
  `mhfu-meter: icon extraction failed: ...`.
- `load_sprites()` returns `{key: ImageSurface}` or `{}` if anything is missing or malformed.

## Display

`[icons] style = "tint" | "original" | "vector"` (default `tint`: sprite grey level times the player colour;
`original`: as in game; `vector`: built-in drawings). Sprites are drawn pixel-crisp at integer scale.
