import os
import tempfile
import unittest

from mhfu_meter.ui import settings


class InvalidFile(unittest.TestCase):
    def test_invalid_utf8_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.toml")
            with open(p, "wb") as f:
                f.write(b'[ui]\nmonitor = "\xff\xfe"\nwidth = 400\n')
            self.assertEqual(settings.load(p), settings.load(os.path.join(d, "missing.toml")))
            self.assertEqual(settings.load(p).theme, "skada")


if __name__ == "__main__":
    unittest.main()
