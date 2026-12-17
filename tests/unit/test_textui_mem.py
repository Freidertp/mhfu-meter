import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from mhfu_meter import addrs, mem, textui
from mhfu_meter.demo import DemoEngine


class RenderTests(unittest.TestCase):
    def snap(self, **kw):
        s = {
            "status": "quest",
            "quest": {
                "elapsed_s": 125,
                "timer_left_s": 3000,
                "carts": 1,
                "players": 2,
                "outcome": None,
                "partial": False,
            },
            "monsters": [
                {
                    "name": "Rathian",
                    "large": False,
                    "hp": 1,
                    "max_hp": 2,
                    "pct": 50.0,
                    "enraged": False,
                    "poisoned": False,
                    "dead": False,
                },
                {
                    "name": "Rathalos",
                    "large": True,
                    "hp": 750,
                    "max_hp": 1000,
                    "pct": 75.0,
                    "enraged": True,
                    "poisoned": True,
                    "dead": False,
                },
            ],
            "sources": [
                {
                    "label": "You",
                    "local": True,
                    "damage": 900,
                    "pct": 90.0,
                    "dps": 12.5,
                    "hits": 9,
                    "max_hit": 200,
                    "avg_hit": 100.0,
                },
                {
                    "label": "P2",
                    "local": False,
                    "damage": 100,
                    "pct": 10.0,
                    "dps": 1.5,
                    "hits": 2,
                    "max_hit": 60,
                    "avg_hit": 50.0,
                },
            ],
            "totals": {"damage": 1000, "dps": 14.0, "combat_s": 70},
            "hits": [
                {
                    "t": i,
                    "label": "You",
                    "dmg": 100 + i,
                    "raw": 150,
                    "part": 2 if i == 9 else -1,
                    "crit": 1 if i == 9 else 0,
                }
                for i in range(10)
            ],
        }
        s.update(kw)
        return s

    def test_idle_statuses_use_messages(self):
        for st, text in textui.STATUS_TEXT.items():
            self.assertEqual(textui.render({"status": st, "quest": None}), text + "\n")
        self.assertEqual(textui.render({"status": "weird", "quest": None}), "weird\n")

    def test_mmss(self):
        self.assertEqual(textui._mmss(-5), "00:00")
        self.assertEqual(textui._mmss(3725.9), "62:05")

    def test_large_monster_preferred_with_flags(self):
        lines = textui.render(self.snap()).splitlines()
        self.assertEqual(lines[0], "Rathalos  750/1000 (75.0%) [" + "#" * 15 + "." * 5 + "] ENRAGED POISON")
        self.assertEqual(lines[1], "Quest 02:05  left 50:00  carts 1/3  players 2  [quest]")

    def test_falls_back_to_small_monsters_and_no_target(self):
        s = self.snap()
        s["monsters"] = [dict(s["monsters"][0])]
        s["monsters"][0]["dead"] = True
        self.assertTrue(textui.render(s).startswith("Rathian  1/2 (50.0%)"))
        self.assertIn(" DEAD\n", textui.render(s))
        self.assertTrue(textui.render(self.snap(monsters=[])).startswith("(no target)\n"))

    def test_result_suffix(self):
        s = self.snap()
        s["quest"]["outcome"] = "clear"
        self.assertIn("[quest]  result: clear", textui.render(s))
        s["quest"]["partial"] = True
        self.assertIn("[quest]  result: partial", textui.render(s))

    def test_table_rows_and_last_eight_hits(self):
        out = textui.render(self.snap())
        self.assertIn("You*", out)
        self.assertIn("P2 ", out)
        self.assertNotIn("P2*", out)
        self.assertIn("combat 01:10", out)
        hit_lines = out.split("Last hits\n")[1].splitlines()
        self.assertEqual(len(hit_lines), 8)
        self.assertTrue(hit_lines[0].startswith("00:02 "))
        self.assertIn("109 (raw 150) part 2 CRIT", hit_lines[-1])
        self.assertNotIn("part", hit_lines[0])

    def test_renders_demo_snapshot(self):
        out = textui.render(DemoEngine(skip=160).snapshot())
        self.assertIn("Source", out)
        self.assertIn("Last hits", out)


class RunTextTests(unittest.TestCase):
    def test_run_text_draws_then_restores_cursor(self):
        eng = mock.Mock()
        eng.snapshot.return_value = {"status": "no_game", "quest": None}
        calls = []

        def fake_sleep(s):
            calls.append(s)
            if len(calls) == 2:
                raise KeyboardInterrupt

        buf = io.StringIO()
        with (
            mock.patch.object(textui.signal, "signal") as sig,
            mock.patch.object(textui.time, "sleep", fake_sleep),
            contextlib.redirect_stdout(buf),
        ):
            self.assertEqual(textui.run_text(eng, hz=4), 0)
        self.assertEqual(calls, [0.25, 0.25])
        out = buf.getvalue()
        self.assertTrue(out.startswith("\x1b[?25l\x1b[2J"))
        self.assertEqual(out.count("\x1b[H"), 2)
        self.assertIn("No game loaded in PPSSPP\x1b[K\n", out)
        self.assertTrue(out.endswith("\x1b[?25h\n"))
        self.assertIs(sig.call_args.args[1], textui._raise_interrupt)
        with self.assertRaises(KeyboardInterrupt):
            textui._raise_interrupt(15, None)


class FakeProc:
    def __init__(self, root):
        self.root = root

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def make_pid(self, pid, comm="PPSSPPSDL\n", fds=(), maps=None):
        os.makedirs(self.path(str(pid), "fd"), exist_ok=True)
        with open(self.path(str(pid), "comm"), "w") as f:
            f.write(comm)
        for name, target in fds:
            os.symlink(target, self.path(str(pid), "fd", name))
        if maps is not None:
            with open(self.path(str(pid), "maps"), "w") as f:
                f.write(maps)


class ProcScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proc = FakeProc(self.tmp.name)
        real_listdir, real_readlink, real_open = os.listdir, os.readlink, open

        def fix(p):
            p = str(p)
            return self.tmp.name + p[len("/proc") :] if p == "/proc" or p.startswith("/proc/") else p

        self.patches = [
            mock.patch("os.listdir", lambda p: real_listdir(fix(p))),
            mock.patch("os.readlink", lambda p: real_readlink(fix(p))),
            mock.patch("builtins.open", lambda p, *a, **k: real_open(fix(p), *a, **k)),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_find_pids_filters_by_comm(self):
        self.proc.make_pid(10, "PPSSPPSDL\n")
        self.proc.make_pid(11, "bash\n")
        os.makedirs(self.proc.path("self"))
        self.assertEqual(mem._find_pids(), [10])

    def test_find_ram_fds_matches_shm_names(self):
        self.proc.make_pid(
            10,
            fds=[("5", "/dev/shm/ppsspp_123.ram"), ("6", "/dev/shm/other"), ("7", "/dev/shm/ppsspp_9.ram (deleted)")],
        )
        self.assertEqual(
            sorted(mem._find_ram_fds(10)), [(5, "/dev/shm/ppsspp_123.ram"), (7, "/dev/shm/ppsspp_9.ram (deleted)")]
        )
        self.assertEqual(mem._find_ram_fds(99), [])

    def test_ram_offset_from_big_mapping(self):
        maps = (
            "10000000-10001000 rw-s 00000000 00:01 5 /dev/shm/ppsspp_1.ram\n"
            "20000000-22000000 rw-s 00204000 00:01 5 /dev/shm/ppsspp_1.ram (deleted)\n"
            "garbage\n"
        )
        self.proc.make_pid(10, maps=maps)
        self.assertEqual(mem._ram_offset(10, "/dev/shm/ppsspp_1.ram (deleted)"), 0x204000)
        self.proc.make_pid(11, maps="20000000-22000000 rw-s 00300000 00:01 5 /dev/shm/ppsspp_1.ram\n")
        self.assertEqual(mem._ram_offset(11, "/dev/shm/ppsspp_1.ram"), 0x300000)

    def test_ram_offset_fallbacks(self):
        self.assertEqual(mem._ram_offset(404, "x"), addrs.RAM_FILE_OFFSET_FALLBACK)
        self.proc.make_pid(12, maps="10000000-10001000 rw-s 00000000 00:01 5 /dev/shm/ppsspp_1.ram\n")
        self.assertEqual(mem._ram_offset(12, "/dev/shm/ppsspp_1.ram"), addrs.RAM_FILE_OFFSET_FALLBACK)
        self.proc.make_pid(13, maps="zz-yy rw-s 00000000 00:01 5 /dev/shm/ppsspp_1.ram\n")
        self.assertEqual(mem._ram_offset(13, "/dev/shm/ppsspp_1.ram"), addrs.RAM_FILE_OFFSET_FALLBACK)

    def test_attach_without_emulator(self):
        m = mem.PSPMemory()
        self.assertEqual(m.attach(), "no_emulator")
        self.assertFalse(m.alive())

    def test_attach_without_ram_fd_or_failing_open(self):
        self.proc.make_pid(10)
        m = mem.PSPMemory()
        self.assertEqual(m.attach(), "no_game")
        self.proc.make_pid(11, fds=[("5", "/dev/shm/ppsspp_1.ram")])
        real_open = os.open
        with mock.patch("os.open", side_effect=OSError):
            self.assertEqual(m.attach(), "no_game")
        self.assertIs(os.open, real_open)


class MemoryReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "ppsspp_t.ram")
        self.off = 0x1000
        self.ram = bytearray(0x1000000)
        self.ram[0x100:0x104] = (0xDEADBEEF).to_bytes(4, "little")
        self.ram[0x200] = 0x7F
        with open(self.path, "wb") as f:
            f.write(bytes(self.off) + bytes(self.ram))
        self.m = mem.PSPMemory()
        self.m.fd = os.open(self.path, os.O_RDONLY)
        self.m.ram_off = self.off
        self.addCleanup(self.m.close)

    def test_read_translates_psp_addresses(self):
        base = addrs.RAM_BASE
        self.assertEqual(self.m.u32(base + 0x100), 0xDEADBEEF)
        self.assertEqual(self.m.u32(0x40000000 + base + 0x100), 0xDEADBEEF)
        self.assertEqual(self.m.u8(base + 0x200), 0x7F)

    def test_read_rejects_bad_requests(self):
        self.assertIsNone(self.m.read(addrs.RAM_BASE, 0))
        self.assertIsNone(self.m.read(addrs.RAM_BASE - 4, 4))
        self.assertIsNone(self.m.read(addrs.RAM_BASE + 0xFFFFFE, 8))
        self.assertIsNone(self.m.u32(addrs.RAM_BASE + 0xFFFFFE))
        self.assertIsNone(self.m.u8(addrs.RAM_BASE + 0x2000000))

    def test_read_closed_or_broken_fd(self):
        os.close(self.m.fd)
        self.assertIsNone(self.m.read(addrs.RAM_BASE, 4))
        self.m.fd = None
        self.assertIsNone(self.m.read(addrs.RAM_BASE, 4))

    def test_check_game_states(self):
        gid = addrs.GAME_ID_ADDR - addrs.RAM_BASE
        self.assertEqual(self.m.check_game(), "no_game")
        self.ram[gid : gid + len(addrs.GAME_ID)] = b"ULES99999"
        self.write_ram()
        self.assertEqual(self.m.check_game(), "unsupported")
        self.ram[gid : gid + len(addrs.GAME_ID)] = addrs.GAME_ID
        self.write_ram()
        self.assertEqual(self.m.check_game(), "ok")

    def write_ram(self):
        with open(self.path, "r+b") as f:
            f.seek(self.off)
            f.write(self.ram)

    def test_check_game_without_data(self):
        self.m.fd = None
        self.assertEqual(self.m.check_game(), "no_game")

    def test_same_file(self):
        self.assertTrue(mem.same_file(self.path, self.m.fd))
        other = os.path.join(self.tmp.name, "other")
        open(other, "w").close()
        self.assertFalse(mem.same_file(other, self.m.fd))
        self.assertFalse(mem.same_file(os.path.join(self.tmp.name, "gone"), self.m.fd))

    def test_close_is_idempotent(self):
        self.m.pid = 5
        self.m.close()
        self.assertEqual((self.m.fd, self.m.pid), (None, None))
        self.m.close()

    def test_alive_follows_process_and_fd(self):
        self.m.pid = 4242
        proc = FakeProc(self.tmp.name)
        proc.make_pid(4242, "PPSSPPSDL\n")
        os.symlink(self.path, proc.path("4242", "fd", "9"))

        def fix(p):
            p = str(p)
            return self.tmp.name + p[len("/proc") :] if p.startswith("/proc/") else p

        real_open, real_stat, real_listdir, real_readlink = open, os.stat, os.listdir, os.readlink
        with (
            mock.patch("builtins.open", lambda p, *a, **k: real_open(fix(p), *a, **k)),
            mock.patch("os.stat", lambda p, *a, **k: real_stat(fix(p), *a, **k)),
            mock.patch("os.listdir", lambda p: real_listdir(fix(p))),
            mock.patch("os.readlink", lambda p: real_readlink(fix(p))),
        ):
            self.assertEqual(mem._find_ram_fds(4242), [(9, self.path)])
            self.assertTrue(self.m.alive())
            os.unlink(proc.path("4242", "fd", "9"))
            os.symlink("/dev/shm/ppsspp_77.ram", proc.path("4242", "fd", "11"))
            self.assertFalse(self.m.alive())
            with open(proc.path("4242", "comm"), "w") as f:
                f.write("other\n")
            self.assertFalse(self.m.alive())
            self.m.pid = 31337
            self.assertFalse(self.m.alive())


class MakeMemoryTests(unittest.TestCase):
    def test_platform_selects_backend(self):
        self.assertIsInstance(mem.make_memory("linux"), mem.PSPMemory)
        from mhfu_meter.mem_win import WindowsMemory

        self.assertIsInstance(mem.make_memory("win32"), WindowsMemory)
        self.assertIs(mem.LinuxShmMemory, mem.PSPMemory)


if __name__ == "__main__":
    unittest.main()
