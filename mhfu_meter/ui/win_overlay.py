from __future__ import annotations

import ctypes
import sys
from typing import Any

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0001, 0x0002, 0x0010, 0x0200

_WinDLL: Any = getattr(ctypes, "WinDLL", None)
_user32: list[Any] = []


def _u32() -> Any:
    if not _user32:
        u = _WinDLL("user32", use_last_error=True)
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        _user32.append(u)
    return _user32[0]


def exstyle_with_noactivate(style: int) -> int:
    return (style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) & 0xFFFFFFFF


def no_activate(hwnd: int, user32: Any = None) -> bool:
    if user32 is None and not sys.platform.startswith("win"):
        return False
    u = user32 or _u32()
    old = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    new = exstyle_with_noactivate(old)
    if new != old:
        u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new)
    return True


def topmost(hwnd: int, user32: Any = None) -> bool:
    if user32 is None and not sys.platform.startswith("win"):
        return False
    u = user32 or _u32()
    return bool(
        u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
    )
