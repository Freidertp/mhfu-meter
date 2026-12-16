from __future__ import annotations

import configparser
import hashlib
import json
import os
import struct
import sys
import tomllib
from array import array
from collections.abc import Iterable
from pathlib import Path
from typing import Any, BinaryIO

import cairo

from . import paths
from .weapons import WEAPON_KEYS

MANIFEST_VERSION = 2
SECTOR = 2048
ICON_FILE_INDEX = 5355
CELL = 12
EXPECTED_CELLS_SHA256 = "c89248f8969de6033e494d45252df7c0e2bed293a5455d774413e117d045c005"

ICON_CELLS = {
    "gs": (0, 194),
    "sns": (12, 194),
    "lbg": (24, 194),
    "hammer": (36, 194),
    "lance": (48, 194),
    "ls": (208, 226),
    "hh": (220, 226),
    "hbg": (232, 226),
    "gl": (244, 226),
    "bow": (208, 242),
    "db": (220, 242),
}

CONFIG_PATH = str(paths.config_file())
_hint_shown: set[str] = set()
PRODUCTS = (b"ULUS-10391", b"ULES-01213")

_DEC = bytes.fromhex(
    "cb9685a65f3eab0350b79c5cb240eff6ff611529a2f1ec523528d9682436c474"
    "26e2d58c474d2cfa8666c14f0b815b1bc00afd17a4a96d63adf3f46e8d8914dd"
    "59874a30cefe3f7e0649a5045ed0dee80fd4131fbab969713de4dc5890343a3c"
    "ca1076c7c84533c3921d2b1c8f6f0507385751d6da2db3c62e64321e43b15de1"
    "bb8e9d7277f227c97f9eaa6a2f6cf948e7a00956b8bd2041cd9580d7230c42e5"
    "ae8b7dbc5439bf650188e07bb616184bcc225ab5ebfcf89b4ee6a8be67739794"
    "0062b4d221251182db9302847cd3b0a391a7f755707a08758a5379fb9f46f583"
    "d80ee9ed12d1dff0372a44199a31cfa1afe33b1a4c78c260ee986b0d99eac5ac"
)


class IconError(Exception):
    pass


class _CaseSensitiveParser(configparser.ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def cache_dir_default() -> Path:
    return paths.cache_dir() / "icons"


def _load_toml_icons(cfg_path: str | Path | None) -> dict[str, Any]:
    try:
        with open(os.path.expanduser(str(cfg_path or CONFIG_PATH)), "rb") as f:
            t = tomllib.load(f).get("icons", {})
        return t if isinstance(t, dict) else {}
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return {}


def config_iso_path(cfg_path: str | Path | None = None) -> str | None:
    v = _load_toml_icons(cfg_path).get("iso_path")
    return os.path.expanduser(v.strip()) if isinstance(v, str) and v.strip() else None


def ppsspp_recent_iso(ini_path: str | Path | None = None) -> str | None:
    for ini in [ini_path] if ini_path else paths.ppsspp_ini_candidates():
        try:
            cp = _CaseSensitiveParser(strict=False, interpolation=None)
            with open(os.path.expanduser(str(ini)), encoding="utf-8", errors="replace") as f:
                cp.read_file(f)
            v = cp.get("Recent", "FileName0", fallback="").strip()
        except (OSError, configparser.Error):
            continue
        if v.lower().endswith(".iso") and os.path.isfile(v):
            return v
    return None


def candidate_isos(cfg_path: str | Path | None = None, ppsspp_ini: str | Path | None = None) -> list[str]:
    out: list[str] = []
    for p in (config_iso_path(cfg_path), ppsspp_recent_iso(ppsspp_ini)):
        if p and p not in out:
            out.append(p)
    return out


def _read_sectors(f: BinaryIO, lba: int, n: int = 1) -> bytes:
    f.seek(lba * SECTOR)
    d = f.read(n * SECTOR)
    if len(d) != n * SECTOR:
        raise IconError("ISO truncated")
    return d


def _find_in_dir(f: BinaryIO, lba: int, size: int, name: str) -> tuple[int, int] | None:
    d = _read_sectors(f, lba, (size + SECTOR - 1) // SECTOR)[:size]
    o = 0
    want = name.upper()
    while o < len(d):
        ln = d[o]
        if ln == 0:
            o = (o // SECTOR + 1) * SECTOR
            continue
        if o + 34 > len(d):
            break
        ext, sz = struct.unpack_from("<I", d, o + 2)[0], struct.unpack_from("<I", d, o + 10)[0]
        nm = d[o + 33 : o + 33 + d[o + 32]].decode("ascii", "replace").split(";")[0].upper()
        if nm == want:
            return ext, sz
        o += ln
    return None


def _root(f: BinaryIO) -> tuple[bytes, int, int]:
    pvd = _read_sectors(f, 16)
    if pvd[:6] != b"\x01CD001":
        raise IconError("not an ISO9660 image")
    return pvd, struct.unpack_from("<I", pvd, 158)[0], struct.unpack_from("<I", pvd, 166)[0]


def _walk(f: BinaryIO, root: tuple[int, int], path: tuple[str, ...]) -> tuple[int, int]:
    lba, size = root
    for comp in path:
        r = _find_in_dir(f, lba, size, comp)
        if r is None:
            raise IconError(f"{comp} not found in ISO")
        lba, size = r
    return lba, size


def check_product(f: BinaryIO) -> tuple[int, int]:
    pvd, rl, rs = _root(f)
    if not pvd[40:72].decode("ascii", "replace").strip().upper().startswith("MHFU"):
        raise IconError("ISO volume is not Monster Hunter Freedom Unite")
    ud = _find_in_dir(f, rl, rs, "UMD_DATA.BIN")
    if ud is None:
        raise IconError("UMD_DATA.BIN missing: not a PSP game ISO")
    head = _read_sectors(f, ud[0])[:10]
    if head not in PRODUCTS:
        raise IconError(f"unsupported game id {head!r} (need ULUS-10391 or ULES-01213)")
    return rl, rs


def decrypt(buf: bytes, lba: int) -> bytes:
    b = bytes(buf).translate(_DEC)
    n = len(b) // 4
    words = array("I")
    words.frombytes(b[: n * 4])
    if sys.byteorder != "little":
        words.byteswap()
    k0 = (lba >> 16) or 0x2345
    k1 = (lba & 0xFFFF) or 0x7F8D
    for i in range(n):
        k0 = k0 * 0x2345 % 0xFFD9
        k1 = k1 * 0x7F8D % 0xFFF1
        words[i] ^= ((k0 << 16) + k1) & 0xFFFFFFFF
    if sys.byteorder != "little":
        words.byteswap()
    return words.tobytes() + b[n * 4 :]


def read_toc(f: BinaryIO, base: int) -> array[int]:
    n = struct.unpack("<I", decrypt(_read_sectors(f, base)[:4], 0))[0]
    if not 1 <= n <= 256:
        raise IconError("DATA.BIN table of contents not recognised")
    raw = decrypt(_read_sectors(f, base, n), 0)
    toc = array("I")
    toc.frombytes(raw)
    if sys.byteorder != "little":
        toc.byteswap()
    return toc


def read_data_file(f: BinaryIO, base: int, toc: array[int], index: int) -> bytes:
    if index + 1 >= len(toc):
        raise IconError("DATA.BIN index out of range")
    s, e = toc[index], toc[index + 1]
    if not 0 < e - s < 4096:
        raise IconError("DATA.BIN entry has an implausible size")
    return decrypt(_read_sectors(f, base + s, e - s), s)


def unswizzle(data: bytes, width_bytes: int, height: int) -> list[bytearray]:
    bw = width_bytes // 16
    bh = (height + 7) // 8
    need = bw * bh * 128
    if len(data) < need:
        raise IconError("texture data too short")
    rows = [bytearray(width_bytes) for _ in range(bh * 8)]
    for b in range(bw * bh):
        band, bx = divmod(b, bw)
        base = b * 128
        for r in range(8):
            rows[band * 8 + r][bx * 16 : bx * 16 + 16] = data[base + r * 16 : base + r * 16 + 16]
    return rows[:height]


def parse_tmh_first(buf: bytes) -> tuple[int, int, list[bytearray], list[tuple[int, int, int, int]]]:
    if buf[:8] != b".TMH0.14":
        raise IconError("icon bank has no TMH header")
    if struct.unpack_from("<I", buf, 8)[0] < 1:
        raise IconError("icon bank is empty")
    o = 0x10
    _, _, _, has_clut, pbs, _, fmt, w, h = struct.unpack_from("<IIIIIIIHH", buf, o)
    if (w, h, fmt) != (256, 256, 5) or not has_clut:
        raise IconError(f"unexpected icon atlas layout {w}x{h} fmt {fmt}")
    rows = unswizzle(buf[o + 0x20 : o + 0x10 + pbs], w, h)
    c = o + 0x10 + pbs
    _, _, cfmt, cnt = struct.unpack_from("<IIII", buf, c)
    if cfmt != 3 or cnt != 256:
        raise IconError(f"unexpected CLUT format {cfmt} x{cnt}")
    pal: list[tuple[int, int, int, int]] = []
    for i in range(256):
        v = struct.unpack_from("<I", buf, c + 16 + i * 4)[0]
        pal.append((v & 255, (v >> 8) & 255, (v >> 16) & 255, v >> 24))
    return w, h, rows, pal


def crop_cells(
    rows: list[bytearray], pal: list[tuple[int, int, int, int]], cells: dict[str, tuple[int, int]] | None = None
) -> tuple[dict[str, bytes], str]:
    cells = ICON_CELLS if cells is None else cells
    out: dict[str, bytes] = {}
    h = hashlib.sha256()
    for k in WEAPON_KEYS:
        x, y = cells[k]
        idx = bytearray()
        for r in range(CELL):
            idx += rows[y + r][x : x + CELL]
        if sum(1 for i in idx if pal[i][3]) < 20:
            raise IconError(f"icon cell {k!r} looks empty")
        out[k] = bytes(idx)
        h.update(idx)
    return out, h.hexdigest()


def _argb_surface(pixels: Iterable[tuple[int, int, int, int]], w: int, h: int) -> cairo.ImageSurface:
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, w)
    data = bytearray(stride * h)
    for n, (r, g, b, a) in enumerate(pixels):
        y, x = divmod(n, w)
        struct.pack_into(
            "=I", data, y * stride + x * 4, (a << 24) | ((r * a // 255) << 16) | ((g * a // 255) << 8) | (b * a // 255)
        )
    return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, w, h, stride)


def _open_bank(iso_path: str) -> bytes:
    with open(iso_path, "rb") as f:
        rl, rs = check_product(f)
        lba, _size = _walk(f, (rl, rs), ("PSP_GAME", "USRDIR", "DATA.BIN"))
        toc = read_toc(f, lba)
        return read_data_file(f, lba, toc, ICON_FILE_INDEX)


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _extract_one(iso_path: str | Path, cache_dir: Path) -> None:
    iso_path = os.path.expanduser(str(iso_path))
    if not os.path.isfile(iso_path):
        raise IconError(f"ISO not found: {iso_path}")
    _w, _h, rows, pal = parse_tmh_first(_open_bank(iso_path))
    cells, digest = crop_cells(rows, pal)
    if EXPECTED_CELLS_SHA256 is not None and digest != EXPECTED_CELLS_SHA256:
        raise IconError("extracted icons do not match the expected digest")
    cache_dir.mkdir(parents=True, exist_ok=True)
    for k in WEAPON_KEYS:
        surf = _argb_surface((pal[i] for i in cells[k]), CELL, CELL)
        tmp = cache_dir / (k + ".png.tmp")
        surf.write_to_png(str(tmp))
        os.replace(tmp, cache_dir / (k + ".png"))
    st = os.stat(iso_path)
    man = {
        "version": MANIFEST_VERSION,
        "source": iso_path,
        "iso_size": st.st_size,
        "iso_mtime": int(st.st_mtime),
        "cells_sha256": digest,
        "cells": {k: list(v) for k, v in ICON_CELLS.items()},
    }
    _atomic_write(cache_dir / "manifest.json", json.dumps(man, indent=1).encode())


def extract(
    iso_path: str | Path | None = None,
    cache_dir: str | Path | None = None,
    force: bool = False,
    cfg_path: str | Path | None = None,
) -> tuple[bool, str]:
    try:
        cache = Path(cache_dir) if cache_dir else cache_dir_default()
        if not force and _cache_ok(cache):
            return True, f"icons already cached in {cache}"
        cands = [iso_path] if iso_path else candidate_isos(cfg_path)
        if not cands:
            return False, "icon extraction failed: " + _no_iso_text(cfg_path)
        errs: list[str] = []
        for c in cands:
            try:
                _extract_one(c, cache)
                return True, f"extracted {len(WEAPON_KEYS)} icons from {c} into {cache}"
            except (IconError, OSError, struct.error, cairo.Error) as e:
                errs.append(f"{c}: {_reason(e)}")
        return False, "icon extraction failed: " + "; ".join(errs)
    except Exception as e:
        return False, f"icon extraction failed: {_reason(e)}"


def _reason(e: BaseException) -> str:
    text = str(e).strip()
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def _no_iso_text(cfg_path: str | Path | None) -> str:
    where = os.path.expanduser(str(cfg_path or CONFIG_PATH))
    return (
        "no game ISO found, so weapon icons are drawn instead. To show the game icons, set iso_path "
        f"(the path to your ISO) under [icons] in {where}"
    )


def _cache_ok(cache: Path) -> bool:
    try:
        man = json.loads((cache / "manifest.json").read_text())
        if man.get("version") != MANIFEST_VERSION:
            return False
        if man.get("cells") != {k: list(v) for k, v in ICON_CELLS.items()}:
            return False
        if EXPECTED_CELLS_SHA256 is not None and man.get("cells_sha256") != EXPECTED_CELLS_SHA256:
            return False
        return all((cache / (k + ".png")).is_file() for k in WEAPON_KEYS)
    except (OSError, ValueError, AttributeError):
        return False


def _hint_no_iso(cfg_path: str | Path | None) -> None:
    if _hint_shown:
        return
    _hint_shown.add("no_iso")
    print(f"mhfu-meter: {_no_iso_text(cfg_path)}", file=sys.stderr)


def ensure_cache(
    cache_dir: str | Path | None = None, cfg_path: str | Path | None = None, iso_path: str | Path | None = None
) -> bool:
    try:
        cache = Path(cache_dir) if cache_dir else cache_dir_default()
        if _cache_ok(cache):
            return True
        if not iso_path and not candidate_isos(cfg_path):
            _hint_no_iso(cfg_path)
            return False
        ok, msg = extract(iso_path, cache, cfg_path=cfg_path)
        if not ok:
            print(f"mhfu-meter: {msg}", file=sys.stderr)
        return ok
    except Exception as e:
        print(f"mhfu-meter: icon extraction failed: {_reason(e)}", file=sys.stderr)
        return False


def load_sprites(cache_dir: str | Path | None = None) -> dict[str, cairo.ImageSurface]:
    try:
        cache = Path(cache_dir) if cache_dir else cache_dir_default()
        out: dict[str, cairo.ImageSurface] = {}
        for k in WEAPON_KEYS:
            s = cairo.ImageSurface.create_from_png(str(cache / (k + ".png")))
            if (s.get_width(), s.get_height()) != (CELL, CELL):
                return {}
            if s.get_format() != cairo.FORMAT_ARGB32:
                c = cairo.ImageSurface(cairo.FORMAT_ARGB32, CELL, CELL)
                cc = cairo.Context(c)
                cc.set_source_surface(s, 0, 0)
                cc.paint()
                s = c
            out[k] = s
        return out
    except Exception:
        return {}


def render_atlas_png(iso_path: str | Path, out_png: str | Path, scale: int = 3) -> None:
    iso_path = os.path.expanduser(str(iso_path))
    w, h, rows, pal = parse_tmh_first(_open_bank(iso_path))
    atlas = _argb_surface((pal[i] for r in rows for i in r), w, h)
    s = max(1, int(scale))
    img = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * s, h * s)
    cr = cairo.Context(img)
    cr.set_source_rgb(0.3, 0.3, 0.35)
    cr.paint()
    cr.scale(s, s)
    cr.set_source_surface(atlas, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.paint()
    cr.identity_matrix()
    cr.set_font_size(9)
    for k, (x, y) in ICON_CELLS.items():
        cr.set_source_rgb(1, 0.2, 0.2)
        cr.set_line_width(1)
        cr.rectangle(x * s - 0.5, y * s - 0.5, CELL * s + 1, CELL * s + 1)
        cr.stroke()
        cr.set_source_rgb(1, 1, 0.3)
        cr.move_to(x * s, y * s - 3)
        cr.show_text(k)
    img.write_to_png(str(out_png))
