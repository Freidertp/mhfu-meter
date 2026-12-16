import struct
import tempfile
import unittest
from array import array
from pathlib import Path
from unittest import mock

import cairo

from mhfu_meter import isoicons as I
from mhfu_meter.ui import icons, settings
from mhfu_meter.weapons import WEAPON_KEYS

INV = bytes(I._DEC.index(i) for i in range(256))


def encrypt(plain, lba):
    n = len(plain) // 4
    w = array("I")
    w.frombytes(plain[: n * 4])
    k0 = (lba >> 16) or 0x2345
    k1 = (lba & 0xFFFF) or 0x7F8D
    for i in range(n):
        k0 = k0 * 0x2345 % 0xFFD9
        k1 = k1 * 0x7F8D % 0xFFF1
        w[i] ^= ((k0 << 16) + k1) & 0xFFFFFFFF
    return w.tobytes().translate(INV)


def dirrec(name, lba, size):
    nm = name.encode()
    ln = 33 + len(nm)
    ln += ln % 2
    r = bytearray(ln)
    r[0] = ln
    struct.pack_into("<I", r, 2, lba)
    struct.pack_into("<I", r, 10, size)
    r[32] = len(nm)
    r[33 : 33 + len(nm)] = nm
    return bytes(r)


def build_iso(path, product=b"ULUS-10391", volid=b"MHFU"):
    sec = [bytearray(2048) for _ in range(24)]
    p = sec[16]
    p[:6] = b"\x01CD001"
    p[40:72] = volid.ljust(32)
    struct.pack_into("<I", p, 158, 17)
    struct.pack_into("<I", p, 166, 2048)
    sec[17][:] = (dirrec("UMD_DATA.BIN;1", 20, 10) + dirrec("PSP_GAME", 18, 2048)).ljust(2048, b"\0")
    sec[18][:] = (dirrec("USRDIR", 19, 2048)).ljust(2048, b"\0")
    sec[19][:] = (dirrec("DATA.BIN;1", 21, 2048)).ljust(2048, b"\0")
    sec[20][: len(product)] = product
    path.write_bytes(b"".join(bytes(s) for s in sec))


class T(unittest.TestCase):
    def test_cipher_roundtrip(self):
        plain = bytes(range(256)) * 9
        for lba in (0, 5, 0x12345):
            self.assertEqual(I.decrypt(encrypt(plain, lba), lba), plain)

    def test_unswizzle(self):
        w, h = 32, 16
        data = bytearray()
        for band in range(2):
            for bx in range(2):
                for r in range(8):
                    data += bytes([band * 8 + r]) * 16 if bx == 0 else bytes([100 + band * 8 + r]) * 16
        rows = I.unswizzle(bytes(data), w, h)
        self.assertEqual(rows[9][0], 9)
        self.assertEqual(rows[9][20], 109)
        self.assertEqual(len(rows), 16)

    def test_tmh(self):
        bytes(range(256)) * 256
        rows = [bytes([(x + y) & 255 for x in range(256)]) for y in range(256)]
        sw = bytearray()
        for band in range(32):
            for bx in range(16):
                for r in range(8):
                    sw += rows[band * 8 + r][bx * 16 : bx * 16 + 16]
        pbs = len(sw) + 16
        img = struct.pack("<IIIIIIIHH", 0, 0, 1, 1, pbs, 1, 5, 256, 256) + b"\0\0\0\0" * 0
        img = img[:0x20] + bytes(sw)
        clut = struct.pack("<IIII", 16 + 1024, 2, 3, 256) + b"".join(
            struct.pack("<I", (200 << 24) | (i << 16) | (i << 8) | i) for i in range(256)
        )
        img += clut
        img = struct.pack("<I", len(img)) + img[4:]
        buf = b".TMH0.14" + struct.pack("<I", 1) + b"\0\0\0\0" + img
        w, h, got, pal = I.parse_tmh_first(buf)
        self.assertEqual((w, h), (256, 256))
        self.assertEqual(bytes(got[3]), rows[3])
        self.assertEqual(pal[7], (7, 7, 7, 200))
        with self.assertRaises(I.IconError):
            I.parse_tmh_first(b"nope" * 20)
        cells, dig = I.crop_cells(got, pal)
        self.assertEqual(len(cells), 11)
        self.assertEqual(len(dig), 64)
        pal[0:256] = [(0, 0, 0, 0)] * 256
        with self.assertRaises(I.IconError):
            I.crop_cells(got, pal)

    def test_iso_walk_and_product(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.iso"
            build_iso(p)
            with open(p, "rb") as f:
                rl, rs = I.check_product(f)
                self.assertEqual(I._walk(f, (rl, rs), ("PSP_GAME", "USRDIR", "data.bin")), (21, 2048))
                with self.assertRaises(I.IconError):
                    I._walk(f, (rl, rs), ("NOPE",))
            build_iso(p, product=b"ULUS-99999")
            with open(p, "rb") as f, self.assertRaises(I.IconError):
                I.check_product(f)
            ok, msg = I.extract(str(p), Path(d) / "c")
            self.assertFalse(ok)
            self.assertIn("unsupported", msg)
            self.assertFalse(I.extract(str(Path(d) / "missing.iso"), Path(d) / "c")[0])
            self.assertEqual(I.load_sprites(Path(d) / "c"), {})

    def test_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            iso = Path(d) / "x.ISO"
            iso.write_bytes(b"x")
            ini = Path(d) / "ppsspp.ini"
            ini.write_text(f"[Recent]\nFileName0 = {iso}\nFileName1 = /y.iso\n[Other]\nFileName0 = zz\n")
            cfg = Path(d) / "c.toml"
            cfg.write_text('[icons]\niso_path = "/cfg/my.iso"\nstyle = "original"\n')
            c = I.candidate_isos(cfg, ini)
            self.assertEqual(c, ["/cfg/my.iso", str(iso)])
            ini.write_text(f"[Recent]\nFileName0 = {iso}.txt\n")
            self.assertEqual(I.candidate_isos(Path(d) / "none.toml", ini), [])
            self.assertEqual(settings.load(cfg).icon_style, "original")
            cfg.write_text('[icons]\nstyle = "bogus"\n')
            self.assertEqual(settings.load(cfg).icon_style, "tint")

    def test_missing_iso_hint_logged_once(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "none.toml"
            ini = Path(d) / "none.ini"
            old = set(I._hint_shown)
            I._hint_shown.clear()
            try:
                buf = io.StringIO()
                with (
                    contextlib.redirect_stderr(buf),
                    mock.patch.object(I.paths, "ppsspp_ini_candidates", return_value=[ini]),
                ):
                    self.assertFalse(I.ensure_cache(Path(d) / "c", cfg))
                    self.assertFalse(I.ensure_cache(Path(d) / "c", cfg))
                out = buf.getvalue()
                self.assertEqual(out.count("iso_path"), 1)
                self.assertIn("[icons]", out)
                self.assertIn(str(cfg), out)
                I._hint_shown.clear()
                cfg.write_text('[icons]\niso_path = "/nope/x.iso"\n')
                buf = io.StringIO()
                with (
                    contextlib.redirect_stderr(buf),
                    mock.patch.object(I.paths, "ppsspp_ini_candidates", return_value=[ini]),
                ):
                    I.ensure_cache(Path(d) / "c", cfg)
                self.assertNotIn("no game ISO found", buf.getvalue())
            finally:
                I._hint_shown.clear()
                I._hint_shown.update(old)

    def test_failure_always_has_a_reason(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "none.toml"
            ini = Path(d) / "none.ini"
            with mock.patch.object(I.paths, "ppsspp_ini_candidates", return_value=[ini]):
                ok, msg = I.extract(None, Path(d) / "c", cfg_path=cfg)
            self.assertFalse(ok)
            self.assertIn("no game ISO found", msg)
            self.assertIn(str(cfg), msg)
            with mock.patch.object(I, "_extract_one", side_effect=OSError()):
                ok, msg = I.extract(str(Path(d) / "x.iso"), Path(d) / "c")
            self.assertFalse(ok)
            self.assertTrue(msg.endswith("x.iso: OSError"), msg)
            with mock.patch.object(I, "_extract_one", side_effect=I.IconError("ISO truncated")):
                ok, msg = I.extract(str(Path(d) / "x.iso"), Path(d) / "c")
            self.assertIn("IconError: ISO truncated", msg)
            with mock.patch.object(I, "candidate_isos", side_effect=RuntimeError()):
                ok, msg = I.extract(None, Path(d) / "c")
            self.assertEqual(msg, "icon extraction failed: RuntimeError")
            buf = io.StringIO()
            with (
                contextlib.redirect_stderr(buf),
                mock.patch.object(I, "_cache_ok", side_effect=ValueError("bad cache")),
            ):
                self.assertFalse(I.ensure_cache(Path(d) / "c", cfg))
            self.assertIn("icon extraction failed: ValueError: bad cache", buf.getvalue())

    def test_cache_roundtrip_and_draw(self):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d)
            pal = [(0, 0, 0, 0)] * 255 + [(255, 255, 255, 255)]
            idx = bytes([255] * 144)
            for k in WEAPON_KEYS:
                I._argb_surface((pal[i] for i in idx), 12, 12).write_to_png(str(cache / f"{k}.png"))
            sp = I.load_sprites(cache)
            self.assertEqual(set(sp), set(WEAPON_KEYS))
            for style in ("tint", "original", "vector"):
                icons.set_sprites(sp, style)
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 40, 40)
                cr = cairo.Context(surf)
                icons.draw_weapon(cr, "gs", 4, 4, 14, (1, 0, 0), 1.0)
                icons.draw_weapon(cr, "gs", 28, 28, 8, (1, 0, 0), 0.5)
                icons.draw_weapon(cr, None, 24, 4, 14, (1, 0, 0))
                if style == "tint":
                    surf.flush()
                    px = struct.unpack_from("=I", surf.get_data(), 10 * surf.get_stride() + 10 * 4)[0]
                    self.assertEqual(px, 0xFFFF0000)
                if style == "original":
                    px = struct.unpack_from("=I", surf.get_data(), 10 * surf.get_stride() + 10 * 4)[0]
                    self.assertEqual(px, 0xFFFFFFFF)
            icons.set_sprites({}, "tint")
            cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 20, 20))
            icons.draw_weapon(cr, "gs", 0, 0, 14, (1, 0, 0))
            icons.draw_weapon(cr, "bad", 0, 0, 14, (1, 0, 0))
            icons.set_sprites({}, "tint")


if __name__ == "__main__":
    unittest.main()
