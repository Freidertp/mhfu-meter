import unittest

from mhfu_meter.ui import fonts


class BundledFontsPango(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
