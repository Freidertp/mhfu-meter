import unittest

from mhfu_meter.ui import fonts


class BundledFonts(unittest.TestCase):
    def test_family_resolves(self):
        if not fonts.FONT_DIR.is_dir():
            self.skipTest("no assets/fonts")
        import gi

        gi.require_version("PangoCairo", "1.0")
        from gi.repository import PangoCairo

        from mhfu_meter.ui import themes

        self.assertTrue(fonts.register())
        names = {f.get_name() for f in PangoCairo.FontMap.get_default().list_families()}
        self.assertIn("Archivo Meter Condensed", names)
        th = themes.get("skada")
        self.assertTrue(th.font.startswith("Archivo Meter Condensed, "))
        self.assertEqual(th.text_condense, 1.0)

    def test_only_font_files_picked_up(self):
        files = fonts.font_files()
        self.assertGreaterEqual(len(files), 2)
        self.assertTrue(all(p.suffix.lower() in (".ttf", ".otf", ".ttc") for p in files))
        self.assertTrue((fonts.FONT_DIR / "OFL.txt").is_file())


class _FakeFn:
    def __init__(self, ret=1, exc=None):
        self.calls, self.ret, self.exc = [], ret, exc

    def __call__(self, path, flags, res):
        if self.exc:
            raise self.exc
        self.calls.append((path, flags, res))
        return self.ret


class _FakeGdi:
    def __init__(self, **kw):
        self.AddFontResourceExW = _FakeFn(**kw)


class WindowsRegistration(unittest.TestCase):
    def setUp(self):
        self._saved = list(fonts._done)
        fonts._done.clear()

    def tearDown(self):
        fonts._done[:] = self._saved

    def test_private_per_file(self):
        files = fonts.font_files()
        self.assertGreaterEqual(len(files), 2)
        g = _FakeGdi()
        self.assertTrue(fonts.register(platform="win32", gdi32=g))
        calls = g.AddFontResourceExW.calls
        self.assertEqual([c[0] for c in calls], [str(p) for p in files])
        self.assertTrue(all(c[1] == 0x10 and c[2] is None for c in calls))
        self.assertTrue(fonts.register(platform="win32", gdi32=_FakeGdi(ret=0)))
        self.assertEqual(len(calls), len(files))

    def test_zero_return_is_false(self):
        self.assertFalse(fonts.register(platform="win32", gdi32=_FakeGdi(ret=0)))

    def test_exception_is_false(self):
        self.assertFalse(fonts.register(platform="win32", gdi32=_FakeGdi(exc=OSError("x"))))


if __name__ == "__main__":
    unittest.main()
