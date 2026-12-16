from __future__ import annotations

import ctypes
import ctypes.util
import sys
from pathlib import Path
from typing import Any

FR_PRIVATE = 0x10
_EXTS = {".ttf", ".otf", ".ttc"}


def _font_dir() -> Path:
    if getattr(sys, "frozen", False):
        mei = getattr(sys, "_MEIPASS", None)
        if mei and (Path(mei) / "mhfu_meter" / "assets" / "fonts").is_dir():
            return Path(mei) / "mhfu_meter" / "assets" / "fonts"
    return Path(__file__).resolve().parents[1] / "assets" / "fonts"


FONT_DIR = _font_dir()
_WinDLL: Any = getattr(ctypes, "WinDLL", None)
_done: list[bool] = []


def font_files() -> list[Path]:
    try:
        return sorted(p for p in FONT_DIR.iterdir() if p.suffix.lower() in _EXTS and p.is_file())
    except OSError:
        return []


def _load_gdi32() -> Any:
    return _WinDLL("gdi32")


def _register_windows(gdi32: Any) -> bool:
    g = gdi32 if gdi32 is not None else _load_gdi32()
    fn = g.AddFontResourceExW
    try:
        fn.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p]
        fn.restype = ctypes.c_int
    except Exception:
        pass
    added = 0
    for p in font_files():
        if fn(str(p), FR_PRIVATE, None) > 0:
            added += 1
    return added > 0


def register(platform: str | None = None, gdi32: Any = None) -> bool:
    if _done:
        return _done[0]
    ok = False
    try:
        if str(sys.platform if platform is None else platform).startswith("win"):
            ok = _register_windows(gdi32)
        else:
            name = ctypes.util.find_library("fontconfig")
            if name and FONT_DIR.is_dir():
                fc = ctypes.CDLL(name)
                fc.FcConfigAppFontAddDir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
                fc.FcConfigAppFontAddDir.restype = ctypes.c_int
                ok = bool(fc.FcConfigAppFontAddDir(None, str(FONT_DIR).encode()))
    except Exception:
        ok = False
    _done.append(ok)
    return ok
