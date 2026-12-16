import os
import unittest
from pathlib import Path
from types import MappingProxyType

from mhfu_meter import paths

H = Path.home()


class Linux(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(paths.config_dir({}, "linux"), H / ".config" / "mhfu-meter")
        self.assertEqual(paths.config_file({}, "linux"), H / ".config/mhfu-meter/config.toml")
        self.assertEqual(paths.data_dir({}, "linux"), H / ".local/share/mhfu-meter")
        self.assertEqual(paths.state_dir({}, "linux"), H / ".local/state/mhfu-meter")
        self.assertEqual(paths.cache_dir({}, "linux"), H / ".cache/mhfu-meter")
        self.assertEqual(paths.pictures_dir({}, "linux"), H / "Pictures/mhfu-meter")
        self.assertEqual(paths.ppsspp_ini_candidates({}, "linux"), [H / ".config/ppsspp/PSP/SYSTEM/ppsspp.ini"])

    def test_xdg_config_ignored(self):
        self.assertEqual(paths.config_dir({"XDG_CONFIG_HOME": "/c"}, "linux"), H / ".config/mhfu-meter")

    def test_state_xdg(self):
        self.assertEqual(paths.state_dir({"XDG_STATE_HOME": "/x/y"}, "linux"), Path("/x/y/mhfu-meter"))
        self.assertEqual(paths.state_dir({"XDG_STATE_HOME": "rel"}, "linux"), H / ".local/state/mhfu-meter")
        self.assertEqual(paths.state_dir({"XDG_STATE_HOME": ""}, "linux"), H / ".local/state/mhfu-meter")

    def test_cache_xdg(self):
        self.assertEqual(paths.cache_dir({"XDG_CACHE_HOME": "/c"}, "linux"), Path("/c/mhfu-meter"))

    def test_home_from_env(self):
        self.assertEqual(paths.config_dir({"HOME": "/h"}, "linux"), Path("/h/.config/mhfu-meter"))

    def test_defaults_use_process_env(self):
        self.assertEqual(paths.state_dir(), paths.state_dir(os.environ, None))


class Windows(unittest.TestCase):
    ENV = MappingProxyType({"APPDATA": "/u/AppData/Roaming", "LOCALAPPDATA": "/u/AppData/Local", "USERPROFILE": "/u"})

    def test_set(self):
        e = self.ENV
        self.assertEqual(paths.config_dir(e, "win32"), Path("/u/AppData/Roaming/mhfu-meter"))
        self.assertEqual(paths.config_file(e, "win32"), Path("/u/AppData/Roaming/mhfu-meter/config.toml"))
        self.assertEqual(paths.data_dir(e, "win32"), paths.config_dir(e, "win32"))
        self.assertEqual(paths.state_dir(e, "win32"), Path("/u/AppData/Local/mhfu-meter/state"))
        self.assertEqual(paths.cache_dir(e, "win32"), Path("/u/AppData/Local/mhfu-meter/cache"))
        self.assertEqual(paths.pictures_dir(e, "win32"), Path("/u/Pictures/mhfu-meter"))
        self.assertEqual(
            paths.ppsspp_ini_candidates(e, "win32"),
            [
                Path("/u/Documents/PPSSPP/PSP/SYSTEM/ppsspp.ini"),
                Path("/u/Documents/PPSSPP/memstick/PSP/SYSTEM/ppsspp.ini"),
            ],
        )

    def test_xdg_ignored(self):
        e = dict(self.ENV, XDG_STATE_HOME="/s")
        self.assertEqual(paths.state_dir(e, "win32"), Path("/u/AppData/Local/mhfu-meter/state"))

    def test_missing_or_relative(self):
        for e in ({"USERPROFILE": "/u"}, {"USERPROFILE": "/u", "APPDATA": "rel", "LOCALAPPDATA": ""}):
            self.assertEqual(paths.config_dir(e, "win32"), Path("/u/AppData/Roaming/mhfu-meter"))
            self.assertEqual(paths.state_dir(e, "win32"), Path("/u/AppData/Local/mhfu-meter/state"))
            self.assertEqual(paths.cache_dir(e, "win32"), Path("/u/AppData/Local/mhfu-meter/cache"))


if __name__ == "__main__":
    unittest.main()
