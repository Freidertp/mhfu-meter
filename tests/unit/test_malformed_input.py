import json
import os
import socket
import tempfile
import unittest

from mhfu_meter import link as L
from mhfu_meter import questsync, ramrec
from mhfu_meter.config import LinkConfig
from mhfu_meter.store import Store
from mhfu_meter.ui import settings, themes
from mhfu_meter.update import github as G
from mhfu_meter.update import install as I


def deep(n):
    return b"[" * n + b"]" * n


class DeepJson(unittest.TestCase):
    def test_hello_with_deeply_nested_json_is_not_a_meter(self):
        with self.assertRaises(L.LinkError):
            L.parse_hello(deep(100000))

    def test_info_message_with_deeply_nested_json_keeps_the_link(self):
        reasons = []
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=reasons.append)
        a, b = socket.socketpair()
        try:
            conn = L.Conn(lnk, a, b"A", {"name": "x", "mid": "a" * 16, "proto": 3}, ("127.0.0.1", 1))
            lnk._add_conn(conn)
            b.sendall(L.pack_msg(L.T_INFO, deep(100000)))
            b.sendall(L.pack_msg(L.T_INFO, json.dumps({"name": "Renamed"}).encode()))
            b.shutdown(socket.SHUT_WR)
            conn._reader()
        finally:
            a.close()
            b.close()
        self.assertEqual(conn.peer_name, "Renamed")
        self.assertEqual([r for r in reasons if "receiver error" in r], [])


class WallClockOverflow(unittest.TestCase):
    def test_oversized_wall_clock_delta_is_a_stream_error(self):
        body = bytearray(b"\0" * 8)
        zigzag = (1 << 2000) << 1
        while zigzag >= 0x80:
            body.append((zigzag & 0x7F) | 0x80)
            zigzag >>= 7
        body.append(zigzag)
        body.append(0)
        data = bytearray()
        ramrec._put_varint(data, len(body))
        data += body
        with self.assertRaises(ramrec.StreamError):
            ramrec.StreamDecoder().feed(bytes(data))


def record(**extra):
    base = {
        "id": "20260101-120000",
        "started": "2026-01-01 12:00",
        "players": [],
        "span": {"wall0": 1.8e9, "wall1": 1.8e9 + 60, "timer0": 0, "timer1": 3600},
    }
    return {**base, **extra}


class QuestRecords(unittest.TestCase):
    def test_non_finite_and_huge_numbers_are_ignored(self):
        for bad in (float("nan"), float("inf"), -float("inf"), 10**400, 1e300):
            mon = {"large": True, "species": 1, "max_hp": bad}
            self.assertEqual(questsync.quest_key(record(monsters=[mon]))["mons"], [])
            span = dict(record()["span"], timer0=bad)
            self.assertIsNone(questsync.quest_key(record(span=span)))
        key = questsync.quest_key(record())
        self.assertFalse(questsync.same_quest(key, key, float("nan")))

    def test_non_list_fields_do_not_raise(self):
        for bad in (5, 1.5, True, "text", {"a": 1}):
            questsync.quest_key(record(monsters=bad, players=bad))
        partial = record(id="20260101-110000", partial=True, players=5)
        got = questsync.adopt(record(sources=5, players=[{"name": "a", "local": True}]), [partial], "a", None)
        self.assertEqual(got["supersedes"], ["20260101-110000"])
        self.assertEqual(got["sources"], 5)


class Settings(unittest.TestCase):
    def test_nan_numbers_fall_back_to_defaults(self):
        try:
            themes.get("skada")
        except KeyError:
            self.skipTest("the UI themes need cairo")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.toml")
            with open(path, "w") as f:
                f.write("[ui]\nmargin_x = nan\nopacity = nan\nscale = nan\nwidth = 400\n")
            got = settings.load(path)
        self.assertEqual(got.margin_x, 24)
        self.assertEqual(got.opacity, 0.85)
        self.assertEqual(got.width, 400)


class UpdateData(unittest.TestCase):
    def test_asset_names_that_are_not_strings(self):
        rel = {
            "tag_name": "v5",
            "assets": [{"name": ["a"], "id": 1}, {"name": {"b": 1}}, {"name": None}, 7],
        }
        with self.assertRaises(G.UpdateError):
            G.parse_release(rel)

    def test_deeply_nested_documents_are_refused(self):
        class Http:
            def get(self, url, headers, sink=None, limit=0):
                return 200, {}, deep(100000)

        with self.assertRaises(G.UpdateError):
            G.GitHubClient(http=Http()).latest()
        with tempfile.TemporaryDirectory() as d:
            dirs = I.Dirs(d)
            dirs.state_file.parent.mkdir(parents=True)
            dirs.state_file.write_bytes(deep(100000))
            self.assertEqual(I.load_state(dirs)["bad"], [])


class Files(unittest.TestCase):
    def test_quest_files_with_odd_content(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(d)
            os.makedirs(store.dir)
            for name, data in (
                ("20260101-120000", b'{"id": ["x"]}'),
                ("20260101-130000", deep(100000)),
                ("20260101-140000", b'{"id": "20260101-140000"}'),
            ):
                with open(os.path.join(store.dir, name + ".json"), "wb") as f:
                    f.write(data)
            with open(store.meta_path, "wb") as f:
                f.write(deep(100000))
            self.assertEqual([r["id"] for r in store.list(0)], ["20260101-140000"])

    def test_recording_meta_is_always_a_dict(self):
        for data in (b"[]", b"5", b"null", b'"x"', deep(100000), b"\xff"):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "meta.json"), "wb") as f:
                    f.write(data)
                self.assertEqual(ramrec.open_recording(d).meta, {})


if __name__ == "__main__":
    unittest.main()
