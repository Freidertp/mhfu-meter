from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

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


def _sig(fn, argtypes, restype):
    try:
        fn.argtypes, fn.restype = argtypes, restype
    except AttributeError:
        pass


def _enum_cb_type():
    factory = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    return factory(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)


class Win32Api:
    def __init__(self, kernel32=None, user32=None):
        self._k, self._u = kernel32, user32
        self._ready = False
        self.last_error = 0

    def _libs(self):
        if not self._ready:
            if self._k is None:
                self._k = ctypes.WinDLL("kernel32", use_last_error=True)
            if self._u is None:
                self._u = ctypes.WinDLL("user32", use_last_error=True)
            self._declare()
            self._ready = True
        return self._k, self._u

    def _declare(self):
        k, u = self._k, self._u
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

    def _err(self):
        try:
            return ctypes.get_last_error()
        except AttributeError:
            return 0

    def list_processes(self):
        try:
            k, _ = self._libs()
            snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if snap is None or snap == (1 << (8 * ctypes.sizeof(ctypes.c_void_p))) - 1:
                return []
            out = []
            try:
                e = PROCESSENTRY32W()
                e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                ok = k.Process32FirstW(snap, ctypes.byref(e))
                while ok:
                    out.append((e.th32ProcessID, e.szExeFile))
                    ok = k.Process32NextW(snap, ctypes.byref(e))
            finally:
                k.CloseHandle(snap)
            return out
        except Exception:
            return []

    def top_windows(self, pid):
        out = []
        try:
            k, u = self._libs()

            def cb(hwnd, _lparam):
                try:
                    p = wintypes.DWORD(0)
                    u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
                    if p.value == pid:
                        buf = ctypes.create_unicode_buffer(256)
                        u.GetClassNameW(hwnd, buf, 256)
                        out.append((hwnd, buf.value, bool(u.IsWindowVisible(hwnd))))
                except Exception:
                    pass
                return 1

            fn = _enum_cb_type()(cb)
            u.EnumWindows(fn, 0)
        except Exception:
            pass
        return out

    def is_window(self, hwnd):
        try:
            return bool(self._libs()[1].IsWindow(hwnd))
        except Exception:
            return False

    def send_message_timeout(self, hwnd, msg, wparam, lparam, timeout_ms):
        try:
            res = ctypes.c_size_t(0)
            r = self._libs()[1].SendMessageTimeoutW(
                hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT, timeout_ms, ctypes.byref(res)
            )
            return res.value if r else None
        except Exception:
            return None

    def open_process(self, pid):
        try:
            h = self._libs()[0].OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                self.last_error = self._err()
                return None
            self.last_error = 0
            return h
        except Exception:
            return None

    def close_handle(self, h):
        try:
            self._libs()[0].CloseHandle(h)
        except Exception:
            pass

    def read(self, handle, address, n):
        try:
            buf = ctypes.create_string_buffer(n)
            got = ctypes.c_size_t(0)
            ok = self._libs()[0].ReadProcessMemory(handle, ctypes.c_void_p(address), buf, n, ctypes.byref(got))
            if not ok or got.value != n:
                return None
            return buf.raw
        except Exception:
            return None

    def exit_code(self, handle):
        try:
            c = wintypes.DWORD(0)
            if not self._libs()[0].GetExitCodeProcess(handle, ctypes.byref(c)):
                return None
            return c.value
        except Exception:
            return None

    def window_rect(self, hwnd):
        try:
            r = RECT()
            if not self._libs()[1].GetWindowRect(hwnd, ctypes.byref(r)):
                return None
            return (r.left, r.top, r.right, r.bottom)
        except Exception:
            return None


class WindowsMemory(MemoryBase):
    def __init__(self, api=None, clock=time.monotonic):
        self.api = api or Win32Api()
        self.clock = clock
        self.pid = self.fd = self.base = self.hwnd = None
        self.detail = ""
        self._checked = 0.0

    def _query_base(self, hwnd):
        send = self.api.send_message_timeout
        lo = send(hwnd, WM_USER_GET_BASE_POINTER, 0, 0, MSG_TIMEOUT_MS)
        hi = send(hwnd, WM_USER_GET_BASE_POINTER, 0, 1, MSG_TIMEOUT_MS)
        if lo is None or hi is None:
            return None
        return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)

    def _windows(self, pid):
        wins = [w for w in self.api.top_windows(pid) if w[1] == WINDOW_CLASS]
        return sorted(wins, key=lambda w: not w[2])

    def attach(self) -> str:
        self.close()
        self.detail = ""
        pids = [p for p, name in self.api.list_processes() if name.lower().startswith("ppsspp")]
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
                h = self.api.open_process(pid)
                if not h:
                    self.detail = (
                        ADMIN_HINT
                        if self.api.last_error == ERROR_ACCESS_DENIED
                        else f"cannot open PPSSPP (error {self.api.last_error})"
                    )
                    continue
                self.pid, self.fd, self.base, self.hwnd = pid, h, base, hwnd
                self._checked = self.clock()
                return self.check_game()
        if saw_empty:
            return "no_game"
        if not self.detail:
            self.detail = "PPSSPP main window not found or not answering"
        return "no_emulator"

    def read(self, addr, n):
        if self.fd is None or n <= 0:
            return None
        off = addr & 0x3FFFFFFF
        if off < addrs.RAM_BASE or off + n > addrs.RAM_BASE + RAM_SPAN:
            return None
        return self.api.read(self.fd, self.base + off, n)

    def alive(self) -> bool:
        if self.fd is None:
            return False
        if self.api.exit_code(self.fd) != STILL_ACTIVE:
            return False
        now = self.clock()
        if now - self._checked < BASE_RECHECK_S:
            return True
        self._checked = now
        if not self.api.is_window(self.hwnd):
            return False
        b = self._query_base(self.hwnd)
        if b is None:
            return True
        return b != 0 and b == self.base

    def close(self):
        if self.fd is not None:
            self.api.close_handle(self.fd)
        self.pid = self.fd = self.base = self.hwnd = None

    def window_rect(self):
        if self.hwnd is not None:
            return self.api.window_rect(self.hwnd)
        for pid, name in self.api.list_processes():
            if name.lower().startswith("ppsspp"):
                for hwnd, cls, _vis in self._windows(pid):
                    if cls == WINDOW_CLASS:
                        return self.api.window_rect(hwnd)
        return None


def ppsspp_window_rect(mem=None):
    return (mem or WindowsMemory()).window_rect()
