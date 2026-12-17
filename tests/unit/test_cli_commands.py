import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

from mhfu_meter import __main__ as M
from mhfu_meter.config import Config


def rec(i, **kw):
    d = {
        "id": f"20260101-{i:06d}",
        "started": f"2026-01-01T10:{i % 60:02d}:00",
        "duration_s": 125,
        "outcome": "clear",
        "captured": False,
        "carts": i % 3,
        "targets": ["Rathalos"],
        "target_species": [1],
        "players": [
            {"label": "You", "local": True, "damage": 1000 + i, "pct": 60.0, "dps": 10.5},
            {"label": "P2", "local": False, "damage": 500, "pct": 40.0, "dps": 5.0},
        ],
        "total_damage": 1500 + i,
        "sources": [
            {
                "label": "You",
                "damage": 1000 + i,
                "pct": 60.0,
                "dps": 10.5,
                "hits": 7,
                "max_hit": 300,
                "avg_hit": 142.0,
                "crits": 2,
            }
        ],
        "hits": [
            {"t": 5 + k, "label": "You", "dmg": 100, "raw": 120, "monster": "Rathalos", "pre": k == 0}
            for k in range(12)
        ],
    }
    d.update(kw)
    return d


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = M.main(argv)
    return code, out.getvalue(), err.getvalue()


class CliStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = Config(data_dir=self.tmp)
        p = mock.patch.object(M, "load_config", return_value=cfg)
        p.start()
        self.addCleanup(p.stop)
        self.cfg = cfg
        self.eng = M._store_engine()

    def save(self, *recs):
        return [self.eng.store.save(r) for r in recs]

    def test_history_empty(self):
        code, out, _ = run(["history"])
        self.assertEqual((code, out), (0, "no saved quests\n"))

    def test_history_rows_pin_note_and_partial(self):
        a, b = self.save(rec(1), rec(2, partial=True, outcome=None, duration_s=61))
        self.eng.store.pin(a)
        self.eng.store.set_note(a, "first")
        code, out, _ = run(["history", "5"])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        row_b, row_a = lines[1], lines[2]
        self.assertIn(b, row_b)
        self.assertIn("1:01", row_b)
        self.assertIn("partial", row_b)
        self.assertIn(a, row_a)
        self.assertIn("2:05", row_a)
        self.assertIn("You 1001 (60%), P2 500 (40%)", row_a)
        self.assertIn("[pinned]", row_a)
        self.assertIn('"first"', row_a)

    def test_history_limit(self):
        self.save(rec(1), rec(2), rec(3))
        _, out, _ = run(["history", "2"])
        self.assertEqual(len(out.splitlines()), 3)

    def test_show_known_and_unknown(self):
        (a,) = self.save(rec(1))
        code, out, _ = run(["show", a])
        self.assertEqual(code, 0)
        self.assertIn("Rathalos", out)
        self.assertIn("2:05", out)
        self.assertIn("11 hits; last 10:", out)
        self.assertEqual(sum(1 for line in out.splitlines() if "raw 120" in line), 10)
        code, out, err = run(["show", "nope"])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("'nope' not found", err)

    def test_pin_unpin_and_unknown(self):
        (a,) = self.save(rec(1))
        code, out, _ = run(["pin", a])
        self.assertEqual((code, out), (0, f"pinned {a}\n"))
        self.assertTrue(self.eng.store.is_pinned(a))
        code, out, _ = run(["unpin", a])
        self.assertEqual((code, out), (0, f"unpinned {a}\n"))
        self.assertFalse(self.eng.store.is_pinned(a))
        code, _, err = run(["pin", "missing"])
        self.assertEqual(code, 1)
        self.assertIn("'missing' not found", err)

    def test_note_and_unknown(self):
        (a,) = self.save(rec(1))
        self.assertEqual(run(["note", a, "hello"])[0], 0)
        self.assertEqual(self.eng.history(0)[0]["note"], "hello")
        code, _, err = run(["note", "missing", "x"])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_delete_moves_to_trash(self):
        (a,) = self.save(rec(1))
        code, out, _ = run(["delete", a])
        self.assertEqual(code, 0)
        self.assertIn(a, out)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "trash", a + ".json")))
        self.assertEqual(self.eng.history(0), [])
        code, _, err = run(["delete", a])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_prune_respects_max_quests_and_pins(self):
        ids = self.save(rec(1), rec(2), rec(3), rec(4))
        self.eng.store.pin(ids[0])
        self.cfg.max_quests = 2
        code, out, _ = run(["prune"])
        self.assertEqual(code, 0)
        self.assertIn("max_quests = 2", out)
        left = {r["id"] for r in self.eng.history(0)}
        self.assertIn(ids[0], left)
        self.assertIn(ids[3], left)
        self.assertLessEqual(len(left), 3)
        self.assertIn(f"moved {4 - len(left)} old quest(s)", out)

    def test_prune_unlimited_prints_label(self):
        self.save(rec(1))
        self.cfg.max_quests = 0
        _, out, _ = run(["prune"])
        self.assertEqual(out, "moved 0 old quest(s) to trash (max_quests = unlimited)\n")

    def test_compare_table_and_best_clear(self):
        self.save(
            rec(1, duration_s=300),
            rec(2, duration_s=200),
            rec(3, outcome="fail", duration_s=50),
            rec(4, targets=["Tigrex"]),
        )
        code, out, _ = run(["compare", "rathalos"])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 5)
        self.assertIn("You", lines[0])
        self.assertIn("P2", lines[0])
        self.assertIn("fail", out)
        self.assertIn("1002 10.5/s", out)
        self.assertIn("best clear 3:20 over 2 clear(s)", out)
        self.assertNotIn("Tigrex", out)

    def test_compare_marks_missing_player(self):
        self.save(rec(1, players=[{"label": "You", "damage": 5, "dps": 1.0, "pct": 100.0}]), rec(2))
        _, out, _ = run(["compare", "Rath"])
        self.assertIn("-", out.splitlines()[-2] + out.splitlines()[-3])

    def test_compare_without_runs(self):
        code, out, _ = run(["compare", "Tigrex"])
        self.assertEqual((code, out), (1, "no saved quests against 'Tigrex'\n"))


class CliMiscTests(unittest.TestCase):
    def test_fmt_time(self):
        self.assertEqual(M._fmt_time(None), "0:00")
        self.assertEqual(M._fmt_time(61.9), "1:01")
        self.assertEqual(M._fmt_time(3599), "59:59")

    def test_kbps(self):
        self.assertEqual(M._kbps(2048, 2.0), "1.0 KB/s")
        self.assertEqual(M._kbps(2048, 0), "-")

    def test_pick_host(self):
        with mock.patch.dict(os.environ, {"MHFU_HOST": ""}):
            self.assertEqual(M.pick_host(None, "linux"), "gtk")
            self.assertEqual(M.pick_host(None, "win32"), "qt")
            self.assertEqual(M.pick_host(" QT ", "linux"), "qt")
            self.assertEqual(M.pick_host("bogus", "linux"), "gtk")
        with mock.patch.dict(os.environ, {"MHFU_HOST": "qt"}):
            self.assertEqual(M.pick_host(None, "linux"), "qt")
            self.assertEqual(M.pick_host("gtk", "win32"), "gtk")

    def test_default_cmd(self):
        self.assertEqual(M.default_cmd("linux"), "overlay")
        self.assertEqual(M.default_cmd("win32"), "auto")

    def test_replay_file_skips_blank_lines_and_applies_offline(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.jsonl")
            with open(path, "w") as f:
                f.write("\n" + json.dumps({"offline": "no_emulator", "t": 1.0}) + "\n\n")
            snap = M.replay_file(path, Config(data_dir=d))
        self.assertEqual(snap["status"], "no_emulator")

    def test_replay_command_prints_json(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.jsonl")
            with open(path, "w") as f:
                f.write(json.dumps({"offline": "no_game", "t": 1.0}) + "\n")
            with mock.patch.object(M, "load_config", return_value=Config(data_dir=d)):
                code, out, _ = run(["replay", path])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "no_game")

    def test_link_test_requires_peer_or_listen(self):
        with mock.patch.object(M, "load_config", return_value=Config()):
            code, out, err = run(["link-test"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("nothing to do", err)

    def test_link_test_requires_key(self):
        with mock.patch.object(M, "load_config", return_value=Config()):
            code, _, err = run(["link-test", "--listen"])
        self.assertEqual(code, 2)
        self.assertIn("set [link] key", err)

    def test_link_test_rejects_bad_peer(self):
        with mock.patch.object(M, "load_config", return_value=Config()):
            code, _, err = run(["link-test", "--peer", "host:notaport", "--key", "k"])
        self.assertEqual(code, 2)
        self.assertIn("bad [link] peer", err)

    def test_link_flag_without_command_runs_link_test(self):
        with mock.patch.object(M, "load_config", return_value=Config()):
            code, _, err = run(["--link-test"])
        self.assertEqual(code, 2)
        self.assertIn("nothing to do", err)

    def test_engine_demo_selects_demo_engine(self):
        from mhfu_meter.demo import DemoEngine

        ns = mock.Mock(demo=True)
        self.assertIsInstance(M._engine(ns), DemoEngine)

    def test_extract_icons_reports_failure(self):
        with mock.patch("mhfu_meter.isoicons.extract", return_value=(False, "no iso")):
            code, out, err = run(["extract-icons", "--iso", "x.iso"])
        self.assertEqual((code, out, err), (1, "", "no iso\n"))
        with mock.patch("mhfu_meter.isoicons.extract", return_value=(True, "done")):
            code, out, err = run(["extract-icons"])
        self.assertEqual((code, out, err), (0, "done\n", ""))


class RunLiveTests(unittest.TestCase):
    def setUp(self):
        self.eng = mock.Mock()
        self.eng.store = None
        p = mock.patch.object(M, "_engine", return_value=self.eng)
        p.start()
        self.addCleanup(p.stop)
        self.cfg = Config()
        p = mock.patch.object(M, "load_config", return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def fake_host(self, name, result):
        fake = types.ModuleType("mhfu_meter.ui." + name)
        fake.run_overlay = mock.Mock(return_value=result)

        @contextlib.contextmanager
        def ctx():
            with mock.patch.dict(sys.modules, {"mhfu_meter.ui." + name: fake}):
                yield fake.run_overlay

        return ctx()

    def test_text_view_runs_text_loop_and_stops_engine(self):
        with mock.patch("mhfu_meter.textui.run_text", return_value=7) as rt:
            self.assertEqual(M.main(["text"]), 7)
        rt.assert_called_once_with(self.eng)
        self.eng.start.assert_called_once_with()
        self.eng.stop.assert_called_once_with()

    def test_engine_stops_when_view_raises(self):
        with mock.patch("mhfu_meter.textui.run_text", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            M.main(["text"])
        self.eng.stop.assert_called_once_with()

    def test_overlay_uses_gtk_host_on_request(self):
        with self.fake_host("app", 3) as ro:
            self.assertEqual(M.main(["--host", "gtk", "overlay"]), 3)
        self.assertEqual(ro.call_args.args, (self.eng,))
        self.assertIsNone(ro.call_args.kwargs["vis"])

    def test_overlay_subcommand_flags_reach_host_choice(self):
        with self.fake_host("app", 0), mock.patch.object(M, "pick_host", return_value="gtk") as ph:
            M.main(["overlay", "--host", "gtk"])
        ph.assert_called_once_with("gtk")

    def test_qt_host_receives_update_config_unless_demo(self):
        with self.fake_host("qt_app", 5) as rq:
            self.assertEqual(M.main(["--host", "qt", "overlay"]), 5)
        self.assertTrue(rq.call_args.kwargs["single"])
        self.assertIs(rq.call_args.kwargs["update_cfg"], self.cfg.update)
        with self.fake_host("qt_app", 5) as rq:
            M.main(["--demo", "--host", "qt", "overlay"])
        self.assertFalse(rq.call_args.kwargs["single"])
        self.assertIsNone(rq.call_args.kwargs["update_cfg"])

    def test_missing_gtk_falls_back_to_qt_and_missing_qt_fails(self):
        with (
            mock.patch.dict("sys.modules", {"mhfu_meter.ui.app": None, "mhfu_meter.ui.qt_app": None}),
        ):
            code, _, err = run(["--host", "gtk", "overlay"])
        self.assertEqual(code, 1)
        self.assertIn("GTK overlay unavailable", err)
        self.assertIn("Qt overlay unavailable", err)

    def test_auto_builds_visibility_from_history(self):
        self.cfg.auto_show = True
        self.cfg.linger_s = 12
        self.eng.store = mock.Mock()
        self.eng.store.count.return_value = 2
        with self.fake_host("app", 0) as ro:
            M.main(["--host", "gtk", "auto"])
        vis = ro.call_args.kwargs["vis"]
        self.assertIsNotNone(vis)
        self.assertEqual(vis.linger_s, 12)
        self.assertTrue(vis.has_history())
        self.eng.store.count.return_value = 0
        self.assertTrue(vis.has_history())

    def test_auto_without_auto_show_has_no_visibility(self):
        self.cfg.auto_show = False
        with self.fake_host("app", 0) as ro:
            M.main(["--host", "gtk", "auto"])
        self.assertIsNone(ro.call_args.kwargs["vis"])


if __name__ == "__main__":
    unittest.main()
