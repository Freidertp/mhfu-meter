from __future__ import annotations

import ntpath
import os
import posixpath
import sys
from collections.abc import Mapping
from pathlib import Path

NAME = "mhfu-meter"

Env = Mapping[str, str]


def _env(env: Env | None) -> Env:
    return os.environ if env is None else env


def _win(platform: str | None) -> bool:
    return str(sys.platform if platform is None else platform).startswith("win")


def _home_for(env: Env, platform: str | None) -> Path:
    value = env.get("USERPROFILE") if _win(platform) else env.get("HOME")
    return Path(value) if value else Path.home()


def _abs(v: str, platform: str | None = None) -> bool:
    if not v:
        return False
    return ntpath.isabs(v) if _win(platform) else posixpath.isabs(v)


def _winbase(env: Env, platform: str | None, var: str, *fallback: str) -> Path:
    v = env.get(var) or ""
    return Path(v) if _abs(v, platform) else _home_for(env, platform).joinpath(*fallback)


def _appdata(env: Env, platform: str | None) -> Path:
    return _winbase(env, platform, "APPDATA", "AppData", "Roaming") / NAME


def _local(env: Env, platform: str | None) -> Path:
    return _winbase(env, platform, "LOCALAPPDATA", "AppData", "Local") / NAME


def config_dir(env: Env | None = None, platform: str | None = None) -> Path:
    env = _env(env)
    return _appdata(env, platform) if _win(platform) else _home_for(env, platform) / ".config" / NAME


def config_file(env: Env | None = None, platform: str | None = None) -> Path:
    return config_dir(env, platform) / "config.toml"


def data_dir(env: Env | None = None, platform: str | None = None) -> Path:
    env = _env(env)
    return _appdata(env, platform) if _win(platform) else _home_for(env, platform) / ".local" / "share" / NAME


def state_dir(env: Env | None = None, platform: str | None = None) -> Path:
    env = _env(env)
    if _win(platform):
        return _local(env, platform) / "state"
    base = env.get("XDG_STATE_HOME") or ""
    root = Path(base) if _abs(base, platform) else _home_for(env, platform) / ".local" / "state"
    return root / NAME


def cache_dir(env: Env | None = None, platform: str | None = None) -> Path:
    env = _env(env)
    if _win(platform):
        return _local(env, platform) / "cache"
    base = env.get("XDG_CACHE_HOME")
    return (Path(base) if base else _home_for(env, platform) / ".cache") / NAME


def pictures_dir(env: Env | None = None, platform: str | None = None) -> Path:
    return _home_for(_env(env), platform) / "Pictures" / NAME


def ppsspp_ini_candidates(env: Env | None = None, platform: str | None = None) -> list[Path]:
    env = _env(env)
    home = _home_for(env, platform)
    if _win(platform):
        return [
            home / "Documents" / "PPSSPP" / "PSP" / "SYSTEM" / "ppsspp.ini",
            home / "Documents" / "PPSSPP" / "memstick" / "PSP" / "SYSTEM" / "ppsspp.ini",
        ]
    return [home / ".config" / "ppsspp" / "PSP" / "SYSTEM" / "ppsspp.ini"]
