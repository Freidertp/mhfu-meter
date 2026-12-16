from __future__ import annotations

import contextlib
import ctypes
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from typing import Any, Protocol

from . import addrs
from .mem import MemoryBase

WM_APP = 0x8000
WM_USER_GET_BASE_POINTER = WM_APP + 0x3118
WM_USER_GET_EMULATION_STATE = WM_APP + 0x3119
WM_USER_GET_CURRENT_GAMEID = WM_APP + 0x311A
WINDOW_CLASS = "PPSSPPWnd"

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x2
SMTO_ABORTIFHUNG = 0x2
SMTO_ERRORONEXIT = 0x20
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
MSG_TIMEOUT_MS = 200

RAM_SPAN = 0x04000000
BASE_RECHECK_S = 1.0

ADMIN_HINT = "PPSSPP runs as administrator; run the meter as administrator too"


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _sig(fn: Any, argtypes: list[Any], restype: Any) -> None:
    with contextlib.suppress(AttributeError):
        fn.argtypes, fn.restype = argtypes, restype


def _enum_cb_type() -> Any:
    factory = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    return factory(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)


Rect = tuple[int, int, int, int]
WindowInfo = tuple[int, str, bool]


def _load_dll(name: str) -> ctypes.CDLL:
    if sys.platform != "win32":
        raise OSError("Win32 libraries are only available on Windows")
    return ctypes.WinDLL(name, use_last_error=True)


class WindowsApi(Protocol):
    last_error: int

    def list_processes(self) -> list[tuple[int, str]]: ...

    def top_windows(self, pid: int) -> list[WindowInfo]: ...

    def is_window(self, hwnd: int) -> bool: ...

    def send_message_timeout(self, hwnd: int, msg: int, wparam: int, lparam: int, timeout_ms: int) -> int | None: ...

    def open_process(self, pid: int) -> int | None: ...

    def close_handle(self, handle: int) -> None: ...

    def read(self, handle: int, address: int, n: int) -> bytes | None: ...

    def exit_code(self, handle: int) -> int | None: ...

    def window_rect(self, hwnd: int) -> Rect | None: ...


class Win32Api:
    def __init__(self, kernel32: ctypes.CDLL | None = None, user32: ctypes.CDLL | None = None) -> None:
        self._k = kernel32
        self._u = user32
        self._ready = False
        self.last_error = 0

    def _libs(self) -> tuple[ctypes.CDLL, ctypes.CDLL]:
        if self._k is None:
            self._k = _load_dll("kernel32")
        if self._u is None:
            self._u = _load_dll("user32")
        if not self._ready:
            self._declare(self._k, self._u)
            self._ready = True
        return self._k, self._u

    def _declare(self, k: ctypes.CDLL, u: ctypes.CDLL) -> None:
        vp, dw, sz = ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t
        _sig(k.CreateToolhelp32Snapshot, [dw, dw], vp)
        _sig(k.Process32FirstW, [vp, ctypes.c_void_p], wintypes.BOOL)
        _sig(k.Process32NextW, [vp, ctypes.c_void_p], wintypes.BOOL)
        _sig(k.CloseHandle, [vp], wintypes.BOOL)
        _sig(k.OpenProcess, [dw, wintypes.BOOL, dw], vp)
        _sig(k.ReadProcessMemory, [vp, vp, vp, sz, ctypes.c_void_p], wintypes.BOOL)
        _sig(k.GetExitCodeProcess, [vp, ctypes.c_void_p], wintypes.BOOL)
        _sig(u.EnumWindows, [_enum_cb_type(), ctypes.c_ssize_t], wintypes.BOOL)
        _sig(u.GetWindowThreadProcessId, [vp, ctypes.c_void_p], dw)
        _sig(u.GetClassNameW, [vp, ctypes.c_void_p, ctypes.c_int], ctypes.c_int)
        _sig(u.IsWindowVisible, [vp], wintypes.BOOL)
        _sig(u.IsWindow, [vp], wintypes.BOOL)
        _sig(
            u.SendMessageTimeoutW,
            [vp, wintypes.UINT, sz, ctypes.c_ssize_t, wintypes.UINT, wintypes.UINT, ctypes.c_void_p],
            sz,
        )
        _sig(u.GetWindowRect, [vp, ctypes.c_void_p], wintypes.BOOL)

    def _err(self) -> int:
        if sys.platform != "win32":
            return 0
        return ctypes.get_last_error()

    def list_processes(self) -> list[tuple[int, str]]:
        try:
            k, _ = self._libs()
            snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if snap is None or snap == (1 << (8 * ctypes.sizeof(ctypes.c_void_p))) - 1:
                return []
            out: list[tuple[int, str]] = []
            try:
                entry = PROCESSENTRY32W()
                entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                ok = k.Process32FirstW(snap, ctypes.byref(entry))
                while ok:
                    out.append((entry.th32ProcessID, entry.szExeFile))
                    ok = k.Process32NextW(snap, ctypes.byref(entry))
            finally:
                k.CloseHandle(snap)
            return out
        except Exception:
            return []

    def top_windows(self, pid: int) -> list[WindowInfo]:
        out: list[WindowInfo] = []
        try:
            _, u = self._libs()

            def cb(hwnd: int, _lparam: int) -> int:
                try:
                    owner = wintypes.DWORD(0)
                    u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                    if owner.value == pid:
                        buf = ctypes.create_unicode_buffer(256)
                        u.GetClassNameW(hwnd, buf, 256)
                        out.append((hwnd, buf.value, bool(u.IsWindowVisible(hwnd))))
                except Exception:
                    pass
                return 1

            enum_proc = _enum_cb_type()(cb)
            u.EnumWindows(enum_proc, 0)
        except Exception:
            pass
        return out

    def is_window(self, hwnd: int) -> bool:
        try:
            return bool(self._libs()[1].IsWindow(hwnd))
        except Exception:
            return False

    def send_message_timeout(self, hwnd: int, msg: int, wparam: int, lparam: int, timeout_ms: int) -> int | None:
        try:
            result = ctypes.c_size_t(0)
            sent = self._libs()[1].SendMessageTimeoutW(
                hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT, timeout_ms, ctypes.byref(result)
            )
            return result.value if sent else None
        except Exception:
            return None

    def open_process(self, pid: int) -> int | None:
        try:
            handle = self._libs()[0].OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                self.last_error = self._err()
                return None
            self.last_error = 0
            return int(handle)
        except Exception:
            return None

    def close_handle(self, handle: int) -> None:
        with contextlib.suppress(Exception):
            self._libs()[0].CloseHandle(handle)

    def read(self, handle: int, address: int, n: int) -> bytes | None:
        try:
            buf = ctypes.create_string_buffer(n)
            got = ctypes.c_size_t(0)
            ok = self._libs()[0].ReadProcessMemory(handle, ctypes.c_void_p(address), buf, n, ctypes.byref(got))
            if not ok or got.value != n:
                return None
            return bytes(buf.raw)
        except Exception:
            return None

    def exit_code(self, handle: int) -> int | None:
        try:
            code = wintypes.DWORD(0)
            if not self._libs()[0].GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            return code.value
        except Exception:
            return None

    def window_rect(self, hwnd: int) -> Rect | None:
        try:
            rect = RECT()
            if not self._libs()[1].GetWindowRect(hwnd, ctypes.byref(rect)):
                return None
            return (rect.left, rect.top, rect.right, rect.bottom)
        except Exception:
            return None


class WindowsMemory(MemoryBase):
    def __init__(self, api: WindowsApi | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.api: WindowsApi = api or Win32Api()
        self.clock = clock
        self.pid: int | None = None
        self.fd: int | None = None
        self.base: int | None = None
        self.hwnd: int | None = None
        self.detail = ""
        self._checked = 0.0

    def _query_base(self, hwnd: int) -> int | None:
        send = self.api.send_message_timeout
        lo = send(hwnd, WM_USER_GET_BASE_POINTER, 0, 0, MSG_TIMEOUT_MS)
        hi = send(hwnd, WM_USER_GET_BASE_POINTER, 0, 1, MSG_TIMEOUT_MS)
        if lo is None or hi is None:
            return None
        return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)

    def _windows(self, pid: int) -> list[WindowInfo]:
        wins = [w for w in self.api.top_windows(pid) if w[1] == WINDOW_CLASS]
        return sorted(wins, key=lambda w: not w[2])

    def attach(self) -> str:
        self.close()
        self.detail = ""
        pids = [pid for pid, name in self.api.list_processes() if name.lower().startswith("ppsspp")]
        if not pids:
            return "no_emulator"
        saw_empty = False
        for pid in pids:
            for hwnd, _cls, _vis in self._windows(pid):
                base = self._query_base(hwnd)
                if base is None:
                    continue
                if base == 0:
                    saw_empty = True
                    continue
                if ctypes.sizeof(ctypes.c_void_p) == 4 and base >= 1 << 32:
                    self.detail = "PPSSPP memory is above 4 GB; use 64-bit Python"
                    continue
                handle = self.api.open_process(pid)
                if not handle:
                    self.detail = (
                        ADMIN_HINT
                        if self.api.last_error == ERROR_ACCESS_DENIED
                        else f"cannot open PPSSPP (error {self.api.last_error})"
                    )
                    continue
                self.pid, self.fd, self.base, self.hwnd = pid, handle, base, hwnd
                self._checked = self.clock()
                return self.check_game()
        if saw_empty:
            return "no_game"
        if not self.detail:
            self.detail = "PPSSPP main window not found or not answering"
        return "no_emulator"

    def read(self, addr: int, n: int) -> bytes | None:
        if self.fd is None or self.base is None or n <= 0:
            return None
        off = addr & 0x3FFFFFFF
        if off < addrs.RAM_BASE or off + n > addrs.RAM_BASE + RAM_SPAN:
            return None
        return self.api.read(self.fd, self.base + off, n)

    def alive(self) -> bool:
        if self.fd is None or self.hwnd is None:
            return False
        if self.api.exit_code(self.fd) != STILL_ACTIVE:
            return False
        now = self.clock()
        if now - self._checked < BASE_RECHECK_S:
            return True
        self._checked = now
        if not self.api.is_window(self.hwnd):
            return False
        base = self._query_base(self.hwnd)
        if base is None:
            return True
        return base != 0 and base == self.base

    def close(self) -> None:
        if self.fd is not None:
            self.api.close_handle(self.fd)
        self.pid = self.fd = self.base = self.hwnd = None

    def window_rect(self) -> Rect | None:
        if self.hwnd is not None:
            return self.api.window_rect(self.hwnd)
        for pid, name in self.api.list_processes():
            if name.lower().startswith("ppsspp"):
                for hwnd, cls, _vis in self._windows(pid):
                    if cls == WINDOW_CLASS:
                        return self.api.window_rect(hwnd)
        return None


def ppsspp_window_rect(mem: WindowsMemory | None = None) -> Rect | None:
    return (mem or WindowsMemory()).window_rect()
