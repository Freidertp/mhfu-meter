import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mhfu_meter import addrs, selfcheck, tracker
from mhfu_meter.config import Config
from mhfu_meter.mem import MemoryBase
from mhfu_meter.model import Sample
from tests.e2e import scenario as SC


class FakeMem(MemoryBase):
    def __init__(self):
        self.ram = SC.Ram()
        self.ram.wb(addrs.GAME_ID_ADDR, addrs.GAME_ID)
        self.fd = None

    def attach(self):
        self.fd = 0
        return "ok"

    def alive(self):
        return True

    def close(self):
        self.fd = None

    def read(self, addr, n):
        return self.ram.read(addr, n)


def drive(samples, **kw):
    clk = [0.0]
    fm = FakeMem()
    d = tempfile.mkdtemp()
    lines = []
    sc = selfcheck.SelfCheck(
        fm,
        interval=2.0,
        log_path=os.path.join(d, "x.log"),
        data_dir=os.path.join(d, "data"),
        out=lines.append,
        cfg=Config(),
        time_fn=lambda: clk[0],
        wall_fn=lambda: 1.9e9 + clk[0],
    )
    for s in [*samples, Sample(t=samples[-1].t + 1, overlay="lobby_task.ovl")]:
        SC.to_ram(fm.ram, s)
        clk[0] = s.t
        sc.step()
    sc.finish()
    return sc, lines, d


class SelfCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples = SC.build()

    def test_clean_run_logs_nothing(self):
        _sc, lines, d = drive(self.samples)
        self.assertEqual([l for l in lines if "MISMATCH" in l], [], "\n".join(lines))
        self.assertTrue(any(("done" in l and "0 mismatching" in l) or "none" in l for l in lines), lines)
        self.assertTrue(os.path.exists(os.path.join(d, "x.log")))

    def test_injected_error_is_logged(self):
        orig = tracker.Tracker._add

        def bad(q, h):
            if h.source == "h0" and not h.pre:
                h.dmg += 7
            orig(q, h)

        with mock.patch.object(tracker.Tracker, "_add", staticmethod(bad)):
            _sc, lines, d = drive(self.samples)
        bad_lines = [l for l in lines if "MISMATCH" in l]
        self.assertTrue(any("dmg.total" in l for l in bad_lines), lines[-5:])
        self.assertEqual(
            len([l for l in bad_lines if "] MISMATCH dmg.total expected" in l]),
            len({l.split("expected=")[1] for l in bad_lines if "MISMATCH dmg.total " in l}),
        )
        self.assertIn("dmg.total", Path(d, "x.log").read_text())


if __name__ == "__main__":
    unittest.main()
