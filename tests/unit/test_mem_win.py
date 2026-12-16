import ctypes
import unittest

from mhfu_meter import addrs, mem, mem_win
from mhfu_meter.engine import Poller
from mhfu_meter.mem_win import (
    BASE_RECHECK_S,
    PROCESSENTRY32W,
    RAM_SPAN,
    STILL_ACTIVE,
    WM_USER_GET_BASE_POINTER,
    Win32Api,
    WindowsMemory,
)

GID = addrs.GAME_ID_ADDR


class FakeApi:
    def __init__(self, procs=None, bases=None, ram=None):
        self.procs = procs or {}
        self.bases = bases or {}
        self.ram = ram if ram is not None else bytearray(0x2000000)
        self.deny = set()
        self.last_error = 0
        self.exit = STILL_ACTIVE
        self.windows = set(self.bases)
        self.opened, self.closed, self.reads, self.queries = [], [], [], []

    def list_processes(self):
        return [(p, v[0]) for p, v in self.procs.items()]

    def top_windows(self, pid):
        return list(self.procs[pid][1])

    def is_window(self, hwnd):
        return hwnd in self.windows

    def send_message_timeout(self, hwnd, msg, wparam, lparam, timeout_ms):
        self.queries.append((hwnd, msg, lparam))
        b = self.bases.get(hwnd)
        if b is None:
            return None
        return (b >> 32 if lparam == 1 else b) & 0xFFFFFFFF

    def open_process(self, pid):
        self.opened.append(pid)
        if pid in self.deny:
            self.last_error = 5
            return None
        return 1000 + pid

    def close_handle(self, h):
        self.closed.append(h)

    def read(self, handle, address, n):
        self.reads.append((handle, address, n))
        base = self.bases_for(handle)
        off = address - base - addrs.RAM_BASE
        if off < 0 or off + n > len(self.ram):
            return None
        return bytes(self.ram[off : off + n])

    def bases_for(self, handle):
        pid = handle - 1000
        for hwnd, _cls, _vis in self.procs[pid][1]:
            if self.bases.get(hwnd):
                return self.bases[hwnd]
        return None

    def exit_code(self, handle):
        return self.exit

    def window_rect(self, hwnd):
        return (0, 0, 10, 10)

    def put(self, addr, data):
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        self.ram[off : off + len(data)] = data


def ppsspp(hwnd_base=0x7F0000000000, game=True, hwnd=11, pid=100):
    api = FakeApi({pid: ("PPSSPPWindows64.exe", [(hwnd, "PPSSPPWnd", True)])}, {hwnd: hwnd_base})
    if game:
        api.put(GID, addrs.GAME_ID)
    return api


class AttachTests(unittest.TestCase):
    def test_no_process(self):
        m = WindowsMemory(FakeApi({1: ("explorer.exe", [])}))
        self.assertEqual(m.attach(), "no_emulator")
        self.assertIsNone(m.fd)

    def test_process_without_window(self):
        m = WindowsMemory(FakeApi({1: ("PPSSPPWindows.exe", [])}))
        self.assertEqual(m.attach(), "no_emulator")
        self.assertTrue(m.detail)

    def test_base_zero_is_no_game(self):
        m = WindowsMemory(FakeApi({1: ("ppssppwindows64.exe", [(5, "PPSSPPWnd", True)])}, {5: 0}))
        self.assertEqual(m.attach(), "no_game")
        self.assertIsNone(m.fd)

    def test_timeouts(self):
        api = FakeApi({1: ("PPSSPPWindows64.exe", [(5, "PPSSPPWnd", True)])}, {5: None})
        m = WindowsMemory(api)
        self.assertEqual(m.attach(), "no_emulator")
        self.assertIn("not answering", m.detail)
        self.assertEqual(api.opened, [])

    def test_ok_and_queries(self):
        api = ppsspp(0x1_2345_6000)
        m = WindowsMemory(api)
        self.assertEqual(m.attach(), "ok")
        self.assertEqual((m.pid, m.hwnd, m.base, m.fd), (100, 11, 0x1_2345_6000, 1100))
        self.assertEqual(api.queries[:2], [(11, WM_USER_GET_BASE_POINTER, 0), (11, WM_USER_GET_BASE_POINTER, 1)])

    def test_game_ids(self):
        api = ppsspp(game=False)
        self.assertEqual(WindowsMemory(api).attach(), "no_game")
        api.put(GID, b"ULES01213")
        self.assertEqual(WindowsMemory(api).attach(), "unsupported")

    def test_prefers_ppssppwnd(self):
        api = FakeApi(
            {1: ("PPSSPPWindows64.exe", [(7, "Other", True), (8, "PPSSPPWnd", False), (9, "PPSSPPWnd", True)])},
            {7: 0x1000_0000, 8: 0x2000_0000, 9: 0x3000_0000},
        )
        m = WindowsMemory(api)
        m.attach()
        self.assertEqual(m.hwnd, 9)
        self.assertEqual(api.queries[0][0], 9)

    def test_only_main_window_is_queried(self):
        api = FakeApi(
            {1: ("PPSSPPWindows64.exe", [(7, "Other", True), (8, "PPSSPPDebugger", True)])},
            {7: 0x1000_0000, 8: 0x2000_0000},
        )
        m = WindowsMemory(api)
        self.assertEqual(m.attach(), "no_emulator")
        self.assertEqual(api.queries, [])
        self.assertIsNone(m.fd)
        self.assertIn("main window", m.detail)

    def test_second_process(self):
        api = FakeApi(
            {1: ("PPSSPPWindows64.exe", [(5, "PPSSPPWnd", True)]), 2: ("PPSSPPWindows.exe", [(6, "PPSSPPWnd", True)])},
            {5: 0x10000000, 6: 0x20000000},
        )
        api.deny.add(1)
        api.put(GID, addrs.GAME_ID)
        m = WindowsMemory(api)
        self.assertEqual(m.attach(), "ok")
        self.assertEqual(m.pid, 2)

    def test_access_denied(self):
        api = ppsspp()
        api.deny.add(100)
        m = WindowsMemory(api)
        self.assertEqual(m.attach(), "no_emulator")
        self.assertIn("administrator", m.detail)
        self.assertIsNone(m.fd)

    def test_32bit_python_high_base(self):
        api = ppsspp(0x1_0000_0000)
        m = WindowsMemory(api)
        mem_win.ctypes = type("C", (), {"sizeof": staticmethod(lambda t: 4), "c_void_p": ctypes.c_void_p})
        try:
            self.assertEqual(m.attach(), "no_emulator")
        finally:
            mem_win.ctypes = ctypes
        self.assertIn("64-bit", m.detail)
        self.assertEqual(api.opened, [])


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.api = ppsspp(0x1_0000_0000)
        self.m = WindowsMemory(self.api)
        self.assertEqual(self.m.attach(), "ok")
        self.api.reads.clear()

    def test_math_and_mirror(self):
        self.api.put(0x08001000, b"hello")
        self.assertEqual(self.m.read(0x08001000, 5), b"hello")
        self.assertEqual(self.api.reads[-1], (1100, 0x1_0000_0000 + 0x08001000, 5))
        self.assertEqual(self.m.read(0x48001000, 5), b"hello")
        self.assertEqual(self.m.u8(0x08001000), ord("h"))

    def test_out_of_range(self):
        for a, n in (
            (0x07FFFFFF, 1),
            (0x08000000 + RAM_SPAN, 1),
            (0x08000000 + RAM_SPAN - 2, 4),
            (0x08001000, 0),
            (0x08001000, -1),
        ):
            self.assertIsNone(self.m.read(a, n))
        self.assertEqual(self.api.reads, [])
        self.m.close()
        self.assertIsNone(self.m.read(0x08001000, 4))
        self.assertEqual(self.api.reads, [])


class AliveTests(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.api = ppsspp()
        self.m = WindowsMemory(self.api, clock=lambda: self.t[0])
        self.m.attach()
        self.api.queries.clear()

    def test_exit_code(self):
        self.api.exit = 1
        self.assertFalse(self.m.alive())
        self.api.exit = None
        self.assertFalse(self.m.alive())
        self.assertFalse(WindowsMemory(self.api).alive())

    def test_rate_limit(self):
        self.assertTrue(self.m.alive())
        self.t[0] = 0.5
        self.api.bases[11] = 0
        self.assertTrue(self.m.alive())
        self.assertEqual(self.api.queries, [])
        self.t[0] = BASE_RECHECK_S + 0.1
        self.assertFalse(self.m.alive())

    def test_changes(self):
        self.t[0] = 2.0
        self.assertTrue(self.m.alive())
        self.t[0] = 4.0
        self.api.bases[11] += 0x1000
        self.assertFalse(self.m.alive())
        self.api.bases[11] -= 0x1000
        self.t[0] = 6.0
        self.api.windows.clear()
        self.assertFalse(self.m.alive())

    def test_hung_keeps_alive(self):
        self.t[0] = 2.0
        self.api.bases[11] = None
        self.assertTrue(self.m.alive())

    def test_close_idempotent(self):
        self.m.close()
        self.m.close()
        self.assertEqual(self.api.closed, [1100])
        self.assertEqual((self.m.fd, self.m.pid, self.m.base, self.m.hwnd), (None,) * 4)

    def test_window_rect(self):
        self.assertEqual(self.m.window_rect(), (0, 0, 10, 10))


class FakeK32:
    def __init__(self):
        self.calls = []
        self.procs = [(4, "System"), (77, "PPSSPPWindows64.exe")]
        self.ram = b"abcdef"

    def CreateToolhelp32Snapshot(self, flags, pid):
        self.calls.append(("snap", flags))
        self._i = 0
        return 99

    def _fill(self, ref):
        e = ref._obj
        if self._i >= len(self.procs):
            return 0
        e.th32ProcessID, e.szExeFile = self.procs[self._i]
        self._i += 1
        return 1

    def Process32FirstW(self, snap, ref):
        assert ref._obj.dwSize == ctypes.sizeof(PROCESSENTRY32W)
        return self._fill(ref)

    Process32NextW = Process32FirstW

    def CloseHandle(self, h):
        self.calls.append(("close", h))
        return 1

    def OpenProcess(self, access, inherit, pid):
        self.calls.append(("open", access, inherit, pid))
        return 555

    def ReadProcessMemory(self, h, addr, buf, n, ref):
        self.calls.append(("rpm", h, addr.value, n))
        data = self.ram[:n]
        ctypes.memmove(buf, data, len(data))
        ref._obj.value = len(data)
        return 1

    def GetExitCodeProcess(self, h, ref):
        ref._obj.value = 259
        return 1


class FakeU32:
    def __init__(self):
        self.sent = []
        self.wins = [(1, 77, "PPSSPPWnd", 1), (2, 5, "X", 1)]

    def EnumWindows(self, cb, lparam):
        for h, _, _, _ in self.wins:
            cb(h, lparam)
        return 1

    def GetWindowThreadProcessId(self, hwnd, ref):
        ref._obj.value = next(w for w in self.wins if w[0] == hwnd)[1]
        return 1

    def GetClassNameW(self, hwnd, buf, n):
        buf.value = next(w for w in self.wins if w[0] == hwnd)[2]
        return 1

    def IsWindowVisible(self, hwnd):
        return 1

    def IsWindow(self, hwnd):
        return 1

    def SendMessageTimeoutW(self, hwnd, msg, wp, lp, flags, timeout, ref):
        self.sent.append((hwnd, msg, wp, lp, flags, timeout))
        ref._obj.value = 0xAABBCCDD if lp == 0 else 0x7F
        return 1

    def GetWindowRect(self, hwnd, ref):
        r = ref._obj
        r.left, r.top, r.right, r.bottom = 1, 2, 3, 4
        return 1


class Win32ApiTests(unittest.TestCase):
    def setUp(self):
        self.k, self.u = FakeK32(), FakeU32()
        self.api = Win32Api(self.k, self.u)

    def test_import_without_windows(self):
        self.assertIsNotNone(mem_win.WindowsMemory)

    def test_processes(self):
        self.assertEqual(self.api.list_processes(), [(4, "System"), (77, "PPSSPPWindows64.exe")])
        self.assertEqual(self.k.calls, [("snap", 2), ("close", 99)])

    def test_windows(self):
        self.assertEqual(self.api.top_windows(77), [(1, "PPSSPPWnd", True)])

    def test_send_message(self):
        self.assertEqual(self.api.send_message_timeout(1, WM_USER_GET_BASE_POINTER, 0, 0, 200), 0xAABBCCDD)
        self.api.send_message_timeout(1, WM_USER_GET_BASE_POINTER, 0, 1, 200)
        self.assertEqual([(s[1], s[3]) for s in self.u.sent], [(0xB118, 0), (0xB118, 1)])
        self.assertEqual(self.u.sent[0][4], 0x2 | 0x20)
        self.u.SendMessageTimeoutW = lambda *a: 0
        self.assertIsNone(self.api.send_message_timeout(1, 0xB118, 0, 0, 200))

    def test_open_read_only(self):
        self.assertEqual(self.api.open_process(77), 555)
        call = next(c for c in self.k.calls if c[0] == "open")
        self.assertEqual(call[1], 0x1010)
        self.assertEqual(call[3], 77)

    def test_read(self):
        self.assertEqual(self.api.read(555, 0x7F00_0000_1000, 4), b"abcd")
        self.assertEqual(self.k.calls[-1], ("rpm", 555, 0x7F00_0000_1000, 4))
        self.assertIsNone(self.api.read(555, 0x1000, 10))

    def test_misc(self):
        self.assertEqual(self.api.exit_code(555), 259)
        self.assertEqual(self.api.window_rect(1), (1, 2, 3, 4))
        self.assertTrue(self.api.is_window(1))

    def test_never_raises(self):
        api = Win32Api(object(), object())
        self.assertEqual(api.list_processes(), [])
        self.assertEqual(api.top_windows(1), [])
        self.assertIsNone(api.open_process(1))
        self.assertIsNone(api.read(1, 1, 1))
        self.assertFalse(api.is_window(1))


class IntegrationTests(unittest.TestCase):
    def test_poller_attaches(self):
        api = ppsspp(0x7FF0_0000_0000)
        api.put(addrs.OVERLAY_ADDR, addrs.OVERLAY_MAGIC + bytes(0x3C))
        api.put(addrs.OVERLAY_ADDR + addrs.OVERLAY_NAME_OFF, b"lobby.ovl" + bytes(0x17))
        p = Poller(WindowsMemory(api))
        p.poll()
        self.assertEqual(p.status, "ok")
        self.assertIsNotNone(p.mem.fd)
        p.close()
        self.assertIsNone(p.mem.fd)

    def test_make_memory(self):
        self.assertIsInstance(mem.make_memory("win32"), WindowsMemory)
        self.assertIs(type(mem.make_memory("linux")), mem.PSPMemory)
        self.assertIs(mem.LinuxShmMemory, mem.PSPMemory)


if __name__ == "__main__":
    unittest.main()
