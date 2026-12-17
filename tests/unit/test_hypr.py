import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from mhfu_meter.ui import hypr as H

MON = {
    "id": 0,
    "name": "DP-1",
    "x": 100,
    "y": 50,
    "width": 3840,
    "height": 2160,
    "scale": 2.0,
    "transform": 0,
    "activeWorkspace": {"id": 3, "name": "3"},
    "specialWorkspace": {"id": 0, "name": ""},
}


def client(**kw):
    c = {
        "class": H.GAME_CLASS,
        "mapped": True,
        "hidden": False,
        "monitor": 0,
        "at": [200, 150],
        "size": [960, 544],
        "workspace": {"id": 3, "name": "3"},
    }
    c.update(kw)
    return c


class PureTests(unittest.TestCase):
    def test_int_rejects_bad_values(self):
        self.assertEqual(H._int(True, 7), 7)
        self.assertEqual(H._int("5", 7), 7)
        self.assertEqual(H._int(float("nan"), 7), 7)
        self.assertEqual(H._int(2.6), 3)

    def test_pair(self):
        self.assertEqual(H._pair([1, 2.4]), (1, 2))
        self.assertIsNone(H._pair([1]))
        self.assertIsNone(H._pair("ab"))

    def test_monitor_logical_rect(self):
        self.assertEqual(H.monitor_logical_rect(MON), (100, 50, 1920, 1080))
        self.assertEqual(H.monitor_logical_rect({**MON, "transform": 1}), (100, 50, 1080, 1920))
        self.assertEqual(H.monitor_logical_rect({**MON, "scale": 0}), (100, 50, 3840, 2160))
        self.assertEqual(H.monitor_logical_rect({**MON, "scale": "x"}), (100, 50, 3840, 2160))
        self.assertIsNone(H.monitor_logical_rect({**MON, "width": 0}))
        self.assertIsNone(H.monitor_logical_rect({**MON, "height": True}))
        self.assertIsNone(H.monitor_logical_rect({**MON, "width": "1"}))
        self.assertIsNone(H.monitor_logical_rect([]))

    def test_workspace_visibility(self):
        self.assertTrue(H.window_on_visible_workspace(client(), MON))
        self.assertFalse(H.window_on_visible_workspace(client(workspace={"id": 4, "name": "4"}), MON))
        self.assertFalse(H.window_on_visible_workspace(client(workspace={"name": "x"}), MON))
        self.assertFalse(H.window_on_visible_workspace(client(workspace="bad"), MON))
        sp = {"id": -98, "name": "special:magic"}
        self.assertFalse(H.window_on_visible_workspace(client(workspace=sp), MON))
        shown = {**MON, "specialWorkspace": sp}
        self.assertTrue(H.window_on_visible_workspace(client(workspace=sp), shown))
        other = {**MON, "specialWorkspace": {"id": -99, "name": "special:other"}}
        self.assertFalse(H.window_on_visible_workspace(client(workspace=sp), other))

    def test_find_game_client_prefers_biggest_mapped(self):
        small = client(size=[100, 100])
        big = client(size=[500, 400])
        hidden = client(size=[2000, 2000], mapped=False)
        foreign = client(**{"class": "kitty"}, size=[3000, 3000])
        self.assertIs(H.find_game_client([small, hidden, foreign, big, "x"]), big)
        self.assertIsNone(H.find_game_client([foreign]))
        self.assertIsNone(H.find_game_client("nope"))
        self.assertEqual(H.find_game_client([client(**{"class": "x"})], "x")["class"], "x")

    def test_game_state_ok_and_local_rect(self):
        g = H.game_state([client()], [MON])
        self.assertEqual(g, H.GameState(True, 200, 150, 960, 544, "DP-1", 100, 50, 1920, 1080))
        self.assertEqual(g.local_rect(), (100, 100, 960, 544))

    def test_game_state_invisible_cases(self):
        self.assertFalse(H.game_state([client(hidden=True)], [MON]).visible)
        self.assertFalse(H.game_state([client(workspace={"id": 9, "name": "9"})], [MON]).visible)
        self.assertFalse(H.game_state([client()], [{**MON, "disabled": True}]).visible)

    def test_game_state_none_cases(self):
        self.assertIsNone(H.game_state([], [MON]))
        self.assertIsNone(H.game_state([client(at="bad")], [MON]))
        self.assertIsNone(H.game_state([client(size=[0, 5])], [MON]))
        self.assertIsNone(H.game_state([client(monitor=7)], [MON]))
        self.assertIsNone(H.game_state([client()], "bad"))
        self.assertIsNone(H.game_state([client()], [{**MON, "width": -1}]))

    def test_visibility_rules(self):
        vis = H.game_state([client()], [MON])
        gone = H.game_state([client(hidden=True)], [MON])
        self.assertTrue(H.overlay_visible(True, vis))
        self.assertFalse(H.overlay_visible(True, gone))
        self.assertFalse(H.overlay_visible(True, None))
        self.assertFalse(H.overlay_visible(False, vis))
        self.assertTrue(H.overlay_visible(1, None, hypr_ok=False))
        self.assertTrue(H.demo_visible(None))
        self.assertTrue(H.demo_visible(gone, hypr_ok=False))
        self.assertFalse(H.demo_visible(gone))
        self.assertTrue(H.demo_visible(vis))

    def test_events(self):
        self.assertEqual(H.parse_event("openwindow>>a,b\r\n"), ("openwindow", "a,b"))
        self.assertEqual(H.parse_event(b"workspace>>2\n"), ("workspace", "2"))
        self.assertEqual(H.parse_event("nodata"), ("nodata", ""))
        self.assertTrue(H.is_relevant("movewindowv2>>1"))
        self.assertTrue(H.is_relevant(b"layoutchanged>>x"))
        self.assertFalse(H.is_relevant("urgent>>1"))

    def test_to_window_state(self):
        self.assertIsNone(H.to_window_state(None))
        ws = H.to_window_state(H.game_state([client()], [MON]))
        self.assertEqual((ws.x, ws.y, ws.w, ws.h, ws.monitor), (200, 150, 960, 544, "DP-1"))


class SocketDirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_signature_wins(self):
        env = {"XDG_RUNTIME_DIR": self.tmp, "HYPRLAND_INSTANCE_SIGNATURE": "abc"}
        self.assertEqual(H.socket_dir(env), Path(self.tmp) / "hypr" / "abc")

    def test_scans_newest_instance_with_socket(self):
        base = Path(self.tmp) / "hypr"
        for name, age in (("old", 100), ("new", 0), ("dead", -100)):
            d = base / name
            d.mkdir(parents=True)
            if name != "dead":
                (d / ".socket.sock").touch()
            os.utime(d, (time.time() - age, time.time() - age))
        self.assertEqual(H.socket_dir({"XDG_RUNTIME_DIR": self.tmp}), base / "new")

    def test_none_without_instances(self):
        self.assertIsNone(H.socket_dir({"XDG_RUNTIME_DIR": self.tmp}))
        (Path(self.tmp) / "hypr").mkdir()
        self.assertIsNone(H.socket_dir({"XDG_RUNTIME_DIR": self.tmp}))

    def test_default_runtime_dir(self):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "", "HYPRLAND_INSTANCE_SIGNATURE": "s"}):
            self.assertEqual(H.socket_dir(), Path(f"/run/user/{os.getuid()}/hypr/s"))


class FakeHypr:
    def __init__(self, sdir):
        self.sdir = Path(sdir)
        self.answers = {"clients": [client()], "monitors": [MON]}
        self.requests = []
        self.events = []
        self.stop = threading.Event()
        self.srv = self._bind(".socket.sock")
        self.srv2 = self._bind(".socket2.sock")
        self.event_conns = []
        self.threads = [
            threading.Thread(target=self._serve, daemon=True),
            threading.Thread(target=self._accept_events, daemon=True),
        ]
        for t in self.threads:
            t.start()

    def _bind(self, name):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(str(self.sdir / name))
        s.listen(8)
        s.settimeout(0.05)
        return s

    def _serve(self):
        while not self.stop.is_set():
            try:
                c, _ = self.srv.accept()
            except (TimeoutError, OSError):
                continue
            with c:
                cmd = c.recv(1024).decode()
                self.requests.append(cmd)
                what = cmd.removeprefix("j/")
                if what in self.answers:
                    c.sendall(json.dumps(self.answers[what]).encode())

    def _accept_events(self):
        while not self.stop.is_set():
            try:
                c, _ = self.srv2.accept()
            except (TimeoutError, OSError):
                continue
            self.event_conns.append(c)

    def send_event(self, line):
        for c in self.event_conns:
            c.sendall(line.encode())

    def drop_event_clients(self):
        for c in self.event_conns:
            c.close()
        self.event_conns.clear()

    def close(self):
        self.stop.set()
        for t in self.threads:
            t.join(2)
        self.drop_event_clients()
        self.srv.close()
        self.srv2.close()


class SocketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hy")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hypr = FakeHypr(self.tmp)
        self.addCleanup(self.hypr.close)

    def test_request_json_over_socket(self):
        self.assertEqual(H.request_json("monitors", self.tmp), [MON])
        self.assertEqual(self.hypr.requests, ["j/monitors"])

    def test_request_json_falls_back_to_hyprctl(self):
        out = mock.Mock(returncode=0, stdout='[{"a": 1}]')
        with mock.patch.object(H.subprocess, "run", return_value=out) as run:
            self.assertEqual(H.request_json("windows", self.tmp), [{"a": 1}])
        self.assertEqual(run.call_args.args[0], ["hyprctl", "windows", "-j"])
        with mock.patch.object(H.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")):
            self.assertIsNone(H.request_json("windows", self.tmp))
        with mock.patch.object(H.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(H.request_json("windows", self.tmp))
        with mock.patch.object(H.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="not json")):
            self.assertIsNone(H.request_json("windows", self.tmp))

    def test_request_json_without_socket_dir(self):
        with (
            mock.patch.object(H, "socket_dir", return_value=None),
            mock.patch.object(H.subprocess, "run", side_effect=OSError),
        ):
            self.assertIsNone(H.request_json("clients"))

    def test_query_state(self):
        ok, game = H.query_state(self.tmp)
        self.assertTrue(ok)
        self.assertTrue(game.visible)
        self.assertEqual((game.x, game.y), (200, 150))
        self.hypr.answers["clients"] = []
        self.assertEqual(H.query_state(self.tmp), (True, None))
        self.hypr.answers["monitors"] = {"error": 1}
        self.assertEqual(H.query_state(self.tmp), (False, None))

    def test_watcher_refresh_calls_back_only_on_change(self):
        seen = []
        w = H.Watcher(lambda ok, g: seen.append((ok, g)), self.tmp)
        w.refresh()
        w.refresh()
        self.assertEqual(len(seen), 1)
        self.hypr.answers["clients"] = [client(hidden=True)]
        w.refresh()
        self.assertEqual(len(seen), 2)
        self.assertFalse(seen[1][1].visible)

    def test_watcher_survives_callback_error(self):
        def boom(ok, g):
            raise RuntimeError

        w = H.Watcher(boom, self.tmp)
        self.assertTrue(w.refresh()[0])

    def test_periodic_interval(self):
        w = H.Watcher(lambda *a: None, self.tmp)
        vis = H.game_state([client()], [MON])
        gone = H.game_state([client(hidden=True)], [MON])
        self.assertEqual(w._periodic((True, vis)), H.FAST_REFRESH_S)
        self.assertEqual(w._periodic((True, gone)), H.SLOW_REFRESH_S)
        self.assertEqual(w._periodic((False, None)), H.SLOW_REFRESH_S)

    def test_connect_without_dir_or_socket(self):
        with mock.patch.object(H, "socket_dir", return_value=None):
            self.assertIsNone(H.Watcher(lambda *a: None)._connect())
        with tempfile.TemporaryDirectory() as empty:
            self.assertIsNone(H.Watcher(lambda *a: None, empty)._connect())
        s = H.Watcher(lambda *a: None, self.tmp)._connect()
        self.assertIsNotNone(s)
        s.close()

    def wait_for(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_watcher_reacts_to_events(self):
        seen = []
        w = H.Watcher(lambda ok, g: seen.append((ok, g)), self.tmp)
        w.start()
        self.addCleanup(w.join, 5)
        self.addCleanup(w.stop)
        self.assertTrue(self.wait_for(lambda: seen and self.hypr.event_conns))
        self.assertTrue(seen[0][1].visible)
        self.hypr.answers["clients"] = [client(hidden=True)]
        self.hypr.send_event("urgent>>1\n")
        time.sleep(0.3)
        self.assertEqual(len(seen), 1)
        self.hypr.send_event("closewindow>>abc\n")
        self.assertTrue(self.wait_for(lambda: len(seen) == 2))
        self.assertFalse(seen[1][1].visible)

    def test_watcher_reconnects_after_socket_drop_and_polls_without_socket(self):
        seen = []
        w = H.Watcher(lambda ok, g: seen.append((ok, g)), self.tmp)
        w.start()
        self.addCleanup(w.join, 5)
        self.addCleanup(w.stop)
        self.assertTrue(self.wait_for(lambda: self.hypr.event_conns))
        self.hypr.drop_event_clients()
        self.hypr.answers["clients"] = []
        self.assertTrue(self.wait_for(lambda: len(seen) == 2, 8.0))
        self.assertIsNone(seen[1][1])
        self.assertTrue(self.wait_for(lambda: self.hypr.event_conns, 8.0))

    def test_watcher_polls_when_no_event_socket(self):
        with tempfile.TemporaryDirectory() as empty:
            seen = []
            w = H.Watcher(lambda ok, g: seen.append((ok, g)), empty)
            with (
                mock.patch.object(H, "query_state", side_effect=[(False, None), (True, None)] + [(True, None)] * 50),
                mock.patch.object(H, "POLL_S", 0.01),
            ):
                w.start()
                end = time.monotonic() + 5
                while len(seen) < 2 and time.monotonic() < end:
                    time.sleep(0.01)
                w.stop()
                w.join(5)
            self.assertEqual(seen[:2], [(False, None), (True, None)])


if __name__ == "__main__":
    unittest.main()
