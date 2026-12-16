import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mhfu_meter import version as V
from mhfu_meter.config import load_config
from mhfu_meter.update import controller as C
from mhfu_meter.update import github as G
from mhfu_meter.update import install as I

TOKEN = "ghp_SECRETTOKEN123"
API = "https://api.github.com/repos/" + G.REPO


def make_build(folder, tag, extra=None):
    folder = Path(folder)
    (folder / "_internal").mkdir(parents=True, exist_ok=True)
    (folder / I.EXE).write_text("exe " + tag)
    (folder / "_internal" / "lib.dat").write_text("lib " + tag)
    (folder / "_internal" / ("only-" + tag + ".dat")).write_text("x")
    for k, v in (extra or {}).items():
        (folder / k).write_text(v)
    return folder


def make_zip(path, tag, top="mhfu-meter"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(top + "/" + I.EXE, "exe " + tag)
        z.writestr(top + "/_internal/lib.dat", "lib " + tag)
    return Path(path)


def make_release_folder(folder, build):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    zp = make_zip(folder / G.ASSET, f"v{build}")
    data = zp.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    (folder / G.SUM_ASSET).write_text(f"{sha}  {G.ASSET}\n")
    rel = {
        "tag_name": f"v{build}",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"id": 11, "name": G.ASSET, "size": len(data), "state": "uploaded"},
            {"id": 12, "name": G.SUM_ASSET, "size": 90, "state": "uploaded"},
        ],
    }
    (folder / "release.json").write_text(json.dumps(rel))
    return folder


def release_json(tag="v13", **kw):
    d = {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": [
            {"id": 11, "name": G.ASSET, "size": 1000, "state": "uploaded"},
            {"id": 12, "name": G.SUM_ASSET, "size": 90, "state": "uploaded"},
        ],
    }
    d.update(kw)
    return d


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers, sink=None, limit=0):
        self.calls.append((url, dict(headers)))
        status, hdrs, body = self.routes[url]
        if sink is not None and status == 200:
            sink(body)
            return status, hdrs, b""
        return status, hdrs, body


class FakeClient:
    def __init__(self, build=13, error=None):
        self.build, self.error = build, error

    def latest(self):
        if self.error:
            raise G.UpdateError(self.error)
        return G.Release(f"v{self.build}", self.build, 11, 1, 12)


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)


class TestVersion(unittest.TestCase):
    def test_parse_tag(self):
        self.assertEqual(V.parse_tag("v13"), 13)
        self.assertEqual(V.parse_tag("v1"), 1)
        for bad in ("dev", "v0", "v1.2", "13", None, "v013", "V13", "v-1", "v13 ", " v13", "", 13, "v1234567890"):
            self.assertIsNone(V.parse_tag(bad), repr(bad))

    def test_parse_tag_trailing_newline(self):
        self.assertIsNone(V.parse_tag("v13\n"))

    def test_tag_of(self):
        self.assertEqual(V.tag_of(13), "v13")
        self.assertEqual(V.tag_of(None), "dev")
        self.assertEqual(V.tag_of(0), "dev")

    def test_is_newer(self):
        self.assertTrue(V.is_newer(13, 12))
        self.assertFalse(V.is_newer(12, 12))
        self.assertFalse(V.is_newer(11, 12))
        self.assertFalse(V.is_newer(13, None))
        self.assertFalse(V.is_newer(None, 12))
        self.assertFalse(V.is_newer("13", 12))


class TestGitHub(Tmp):
    def client(self, routes, token=TOKEN):
        http = FakeHttp(routes)
        return G.GitHubClient(token, http=http), http

    def test_latest_happy_and_auth_header(self):
        c, http = self.client({API + "/releases/latest": (200, {}, json.dumps(release_json()).encode())})
        rel = c.latest()
        self.assertEqual((rel.tag, rel.build, rel.zip_id, rel.zip_size, rel.sum_id), ("v13", 13, 11, 1000, 12))
        url, h = http.calls[0]
        self.assertTrue(url.startswith("https://api.github.com/"))
        self.assertEqual(h["Authorization"], "Bearer " + TOKEN)

    def test_no_token_no_header(self):
        c, http = self.client({API + "/releases/latest": (200, {}, json.dumps(release_json()).encode())}, token="")
        c.latest()
        self.assertNotIn("Authorization", http.calls[0][1])

    def test_redirect_drops_token(self):
        cdn = "https://objects.githubusercontent.com/blob/abc?sig=1"
        c, http = self.client({API + "/releases/assets/11": (302, {"location": cdn}, b""), cdn: (200, {}, b"payload")})
        data = bytearray()
        c._get("/releases/assets/11", accept="application/octet-stream", sink=data.extend)
        self.assertEqual(bytes(data), b"payload")
        self.assertIn("Authorization", http.calls[0][1])
        self.assertEqual(http.calls[1][0], cdn)
        self.assertNotIn("Authorization", http.calls[1][1])

    def test_rejects_http_redirect(self):
        c, _ = self.client({API + "/releases/assets/11": (302, {"location": "http://evil.example/x"}, b"")})
        with self.assertRaises(G.UpdateError):
            c._get("/releases/assets/11")

    def test_redirect_loop(self):
        u = API + "/releases/latest"
        c, _ = self.client({u: (302, {"location": u}, b"")})
        with self.assertRaises(G.UpdateError):
            c.latest()

    def test_http_errors_never_leak_token(self):
        cases = [(401, {}), (404, {}), (403, {"x-ratelimit-remaining": "0"}), (403, {}), (500, {})]
        for status, hdrs in cases:
            c, _ = self.client({API + "/releases/latest": (status, hdrs, b"")})
            with self.assertRaises(G.UpdateError) as cm:
                c.latest()
            self.assertNotIn(TOKEN, str(cm.exception))
            self.assertNotIn(TOKEN, repr(cm.exception))
        c, _ = self.client({API + "/releases/latest": (403, {"x-ratelimit-remaining": "0"}, b"")})
        with self.assertRaisesRegex(G.UpdateError, "rate"):
            c.latest()

    def test_bad_json(self):
        c, _ = self.client({API + "/releases/latest": (200, {}, b"not json")})
        with self.assertRaises(G.UpdateError):
            c.latest()

    def test_parse_release_rejects(self):
        for d in (
            release_json(draft=True),
            release_json(prerelease=True),
            release_json(tag="dev"),
            release_json(tag="v1.2"),
            release_json(tag=None),
            [],
            None,
            release_json(assets="x"),
            release_json(assets=[]),
            release_json(assets=[{"id": 11, "name": G.ASSET, "size": 10}]),
            release_json(assets=[{"id": 12, "name": G.SUM_ASSET, "size": 10}]),
            release_json(
                assets=[{"id": 11, "name": G.ASSET, "size": G.MAX_ZIP + 1}, {"id": 12, "name": G.SUM_ASSET, "size": 9}]
            ),
            release_json(
                assets=[
                    {"id": 11, "name": G.ASSET, "size": 10, "state": "starter"},
                    {"id": 12, "name": G.SUM_ASSET, "size": 9},
                ]
            ),
            release_json(
                assets=[{"id": True, "name": G.ASSET, "size": 10}, {"id": 12, "name": G.SUM_ASSET, "size": 9}]
            ),
        ):
            with self.assertRaises(G.UpdateError, msg=repr(d)[:80]):
                G.parse_release(d)

    def test_parse_checksum(self):
        h = "ab" * 32
        self.assertEqual(G.parse_checksum((f"{h}  {G.ASSET}\n").encode()), h)
        self.assertEqual(G.parse_checksum(h.encode()), h)
        self.assertEqual(G.parse_checksum(h.upper().encode()), h)
        self.assertEqual(G.parse_checksum((f"{h} *{G.ASSET}").encode()), h)
        for bad in (
            (f"{h}  other.zip").encode(),
            b"garbage",
            b"",
            b"ab" * 31,
            (h + "00").encode(),
            b"\xff\xfe",
            ("zz" * 32).encode(),
        ):
            with self.assertRaises(G.UpdateError, msg=repr(bad)):
                G.parse_checksum(bad)

    def test_download_ok(self):
        data = b"zipdata" * 100
        rel = G.Release("v13", 13, 11, len(data), 12)
        c, _ = self.client({API + "/releases/assets/11": (200, {}, data)})
        dest = str(self.tmp / "v13.zip")
        c.download(rel, dest, hashlib.sha256(data).hexdigest())
        self.assertEqual(Path(dest).read_bytes(), data)
        self.assertFalse(os.path.exists(dest + ".part"))

    def test_download_mismatch_leaves_nothing(self):
        data = b"zipdata" * 100
        good = hashlib.sha256(data).hexdigest()
        for size, sha in ((len(data), "0" * 64), (len(data) + 5, good), (len(data) - 5, good)):
            rel = G.Release("v13", 13, 11, size, 12)
            c, _ = self.client({API + "/releases/assets/11": (200, {}, data)})
            dest = str(self.tmp / "x.zip")
            with self.assertRaises(G.UpdateError):
                c.download(rel, dest, sha)
            self.assertFalse(os.path.exists(dest))
            self.assertFalse(os.path.exists(dest + ".part"))

    def test_checksum_fetch(self):
        h = "cd" * 32
        c, _ = self.client({API + "/releases/assets/12": (200, {}, (f"{h}  {G.ASSET}").encode())})
        self.assertEqual(c.checksum(G.Release("v13", 13, 11, 1, 12)), h)

    def test_repr_hides_token(self):
        c, _ = self.client({})
        self.assertNotIn(TOKEN, repr(c))
        self.assertNotIn(TOKEN, str(c))


class TestOffer(unittest.TestCase):
    def test_quest_blocks(self):
        o = C.Offer(12)
        self.assertTrue(o.found(13))
        o.staged(13)
        for st in ("quest", "ended"):
            self.assertIsNone(o.offer(st))
        for st in ("village", "no_game", "no_emulator"):
            self.assertEqual(o.offer(st), 13)

    def test_later(self):
        o = C.Offer(12)
        o.staged(13)
        o.later()
        self.assertIsNone(o.offer("village"))
        o.staged(14)
        self.assertEqual(o.offer("village"), 14)
        self.assertEqual(C.Offer(12, ()).offer("village"), None)

    def test_next_start_offers_again(self):
        o = C.Offer(12)
        o.staged(13)
        o.later()
        o2 = C.Offer(12)
        o2.staged(13)
        self.assertEqual(o2.offer("village"), 13)

    def test_bad_and_old_never(self):
        o = C.Offer(12, bad=[13])
        self.assertFalse(o.found(13))
        o.staged(13)
        self.assertIsNone(o.offer("village"))
        self.assertTrue(o.found(14))
        for b in (12, 11):
            self.assertFalse(o.found(b))
            o.staged(b)
        self.assertIsNone(o.offer("village"))
        self.assertFalse(C.Offer(None).found(13))

    def test_found_skips_already_staged(self):
        o = C.Offer(12)
        o.staged(13)
        self.assertFalse(o.found(13))
        self.assertTrue(o.found(14))

    def test_install_flow(self):
        o = C.Offer(12)
        o.staged(13)
        self.assertIsNone(o.start_install("quest"))
        self.assertFalse(o.installing)
        self.assertEqual(o.start_install("village"), 13)
        self.assertTrue(o.installing)
        self.assertIsNone(o.offer("village"))
        self.assertIsNone(o.start_install("village"))
        o.install_failed()
        self.assertFalse(o.installing)
        self.assertTrue(o.failed)
        self.assertEqual(o.offer("village"), 13)
        o.found(13)
        self.assertFalse(o.failed)

    def test_nothing_ready(self):
        o = C.Offer(12)
        self.assertIsNone(o.offer("village"))
        self.assertIsNone(o.start_install("village"))


class TestUpdater(Tmp):
    def setUp(self):
        super().setUp()
        self.install = make_build(self.tmp / "install", "v12")
        self.dirs = I.Dirs(local=self.tmp / "local")
        self.rel = make_release_folder(self.tmp / "rel", 13)
        self.spawned = []

    def spawn(self, exe, args=(), cwd=None):
        self.spawned.append((str(exe), list(args), cwd))
        return 4242

    def updater(self, client=None, current=12):
        return C.Updater(
            SimpleNamespace(token=""),
            current=current,
            install=self.install,
            dirs=self.dirs,
            client=client or C.DirClient(self.rel),
            spawn_fn=self.spawn,
        )

    def test_stage_offer_install(self):
        up = self.updater()
        self.assertTrue(up.check_once())
        self.assertEqual(up.note(), "")
        staged = self.dirs.updates / "v13" / "mhfu-meter"
        self.assertTrue((staged / I.EXE).is_file())
        self.assertTrue((staged / "_internal" / "lib.dat").is_file())
        self.assertEqual((self.dirs.versions / "v12" / I.EXE).read_text(), "exe v12")
        self.assertTrue((self.dirs.versions / "v12" / "_internal").is_dir())
        self.assertEqual(up.offer_tag("village"), "v13")
        self.assertIsNone(up.offer_tag("quest"))
        self.assertFalse(up.install("quest"))
        self.assertEqual(self.spawned, [])
        self.assertTrue(up.install("village", args=["--x"]))
        exe, args, _cwd = self.spawned[0]
        self.assertEqual(Path(exe), self.dirs.versions / "v12" / I.EXE)
        self.assertEqual(args[0], "--apply-update")
        self.assertEqual(Path(args[1]), self.dirs.updates / "apply.json")
        plan = json.loads(Path(args[1]).read_text())
        self.assertEqual(plan["wait_pid"], os.getpid())
        self.assertEqual(plan["install"], str(self.install))
        self.assertEqual(plan["new_dir"], str(staged))
        self.assertEqual(plan["new_build"], 13)
        self.assertEqual(plan["prev_dir"], str(self.dirs.versions / "v12"))
        self.assertEqual(plan["prev_build"], 12)
        self.assertEqual(plan["args"], ["--x"])
        self.assertIsNone(up.offer_tag("village"))

    def test_later_hides(self):
        up = self.updater()
        up.check_once()
        up.later()
        self.assertIsNone(up.offer_tag("village"))

    def test_same_release_stages_nothing(self):
        up = self.updater(client=C.DirClient(make_release_folder(self.tmp / "rel12", 12)))
        self.assertTrue(up.check_once())
        self.assertIsNone(up.offer_tag("village"))
        self.assertFalse((self.dirs.updates / "v12").exists())
        self.assertFalse((self.dirs.versions / "v12").exists())

    def test_failing_client_note_then_recovers(self):
        up = self.updater(client=FakeClient(error="offline (URLError)"))
        self.assertFalse(up.check_once())
        self.assertEqual(up.note(), "Update check failed")
        self.assertIn("offline", up.error)
        up.client = C.DirClient(self.rel)
        self.assertTrue(up.check_once())
        self.assertEqual(up.note(), "")
        self.assertEqual(up.offer_tag("village"), "v13")

    def test_corrupt_download_rejected(self):
        (self.rel / G.SUM_ASSET).write_text("0" * 64 + "\n")
        up = self.updater()
        self.assertFalse(up.check_once())
        self.assertIsNone(up.offer_tag("village"))
        self.assertFalse((self.dirs.updates / "v13.zip").exists())

    def test_running_from_updater_folder_refused(self):
        inside = make_build(self.dirs.local / "versions" / "v11", "v11")
        up = C.Updater(
            SimpleNamespace(token=""),
            current=12,
            install=inside,
            dirs=self.dirs,
            client=C.DirClient(self.rel),
            spawn_fn=self.spawn,
        )
        self.assertFalse(up.check_once())

    def test_bad_version_from_state_not_staged(self):
        I.mark_bad(self.dirs, 13)
        up = self.updater()
        self.assertTrue(up.check_once())
        self.assertIsNone(up.offer_tag("village"))
        self.assertFalse((self.dirs.updates / "v13").exists())

    def test_spawn_failure_resets(self):
        up = self.updater()
        up.check_once()

        def boom(*a, **k):
            raise OSError("nope")

        up.spawn_fn = boom
        self.assertFalse(up.install("village"))
        self.assertEqual(up.note(), "Update check failed")
        self.assertEqual(up.offer_tag("village"), "v13")


class TestSafeExtract(Tmp):
    def zip_with(self, entries):
        p = self.tmp / "a.zip"
        with zipfile.ZipFile(p, "w") as z:
            for name, data in entries:
                z.writestr(name, data)
        return p

    def test_ok(self):
        build = I.safe_extract(make_zip(self.tmp / "ok.zip", "v13"), self.tmp / "out")
        self.assertEqual(build, self.tmp / "out" / "mhfu-meter")
        self.assertEqual((build / I.EXE).read_text(), "exe v13")
        self.assertTrue((build / "_internal" / "lib.dat").is_file())

    def test_rejects_unsafe(self):
        good = [("mhfu-meter/mhfu-meter.exe", "x"), ("mhfu-meter/_internal/a", "x")]
        for evil in (
            "../x",
            "/abs/x",
            "mhfu-meter/../../x",
            "mhfu-meter/../x",
            "other/file.txt",
            "C:/x/y",
            "..\\x",
            "loose.txt",
        ):
            p = self.zip_with([*good, (evil, "bad")])
            out = self.tmp / "out"
            with self.assertRaises(I.InstallError, msg=evil):
                I.safe_extract(p, out)
            self.assertFalse((self.tmp / "x").exists())
            self.assertFalse((self.tmp.parent / "x").exists())

    def test_missing_pieces(self):
        for entries in ([("mhfu-meter/_internal/a", "x")], [("mhfu-meter/mhfu-meter.exe", "x")], []):
            with self.assertRaises(I.InstallError):
                I.safe_extract(self.zip_with(entries), self.tmp / "out")

    def test_not_a_zip(self):
        p = self.tmp / "junk.zip"
        p.write_bytes(b"this is not a zip")
        with self.assertRaises(I.InstallError):
            I.safe_extract(p, self.tmp / "out")


class TestSwap(Tmp):
    def setUp(self):
        super().setUp()
        self.install = make_build(self.tmp / "install", "old")
        self.new = make_build(self.tmp / "new", "new")

    def leftovers(self):
        return [c.name for c in self.install.iterdir() if c.name.startswith(".mhfu-update")]

    def test_swap_replaces(self):
        I.swap_in(self.install, self.new)
        self.assertEqual((self.install / I.EXE).read_text(), "exe new")
        self.assertEqual((self.install / "_internal" / "lib.dat").read_text(), "lib new")
        self.assertFalse((self.install / "_internal" / "only-old.dat").exists())
        self.assertTrue((self.install / "_internal" / "only-new.dat").exists())
        self.assertEqual(self.leftovers(), [])
        self.assertEqual((self.new / I.EXE).read_text(), "exe new")

    def test_swap_failure_restores(self):
        real = os.replace
        seen = []

        def fake(src, dst, *a, **k):
            if Path(src).parent.name == I._NEW:
                seen.append(Path(dst).name)
                if len(set(seen)) >= 2:
                    raise OSError("disk says no")
            return real(src, dst, *a, **k)

        with (
            mock.patch.object(I.os, "replace", fake),
            mock.patch.object(I.time, "sleep", lambda s: None),
            self.assertRaises(I.InstallError),
        ):
            I.swap_in(self.install, self.new)
        self.assertEqual((self.install / I.EXE).read_text(), "exe old")
        self.assertEqual((self.install / "_internal" / "lib.dat").read_text(), "lib old")
        self.assertTrue((self.install / "_internal" / "only-old.dat").exists())
        self.assertFalse((self.install / "_internal" / "only-new.dat").exists())

    def test_swap_failure_leaves_no_temp_folder(self):
        self.test_swap_failure_restores()
        self.assertEqual(self.leftovers(), [])

    def test_swap_keeps_unrelated_files(self):
        (self.install / "notes.txt").write_text("keep me")
        I.swap_in(self.install, self.new)
        self.assertEqual((self.install / "notes.txt").read_text(), "keep me")

    def test_backup_ignores_unrelated_files(self):
        (self.install / "notes.txt").write_text("keep me")
        d = I.Dirs(local=self.tmp / "local")
        dst = I.backup_running(self.install, d, "v12")
        self.assertFalse((dst / "notes.txt").exists())

    def test_build_items_needs_exe(self):
        (self.tmp / "empty").mkdir()
        with self.assertRaises(I.InstallError):
            I.build_items(self.tmp / "empty")
        self.assertEqual(I.build_items(self.new), [I.EXE, "_internal"])

    def test_backup_running(self):
        d = I.Dirs(local=self.tmp / "local")
        (d.versions / "v1").mkdir(parents=True)
        (d.versions / "v1" / "junk").write_text("x")
        dst = I.backup_running(self.install, d, "v12")
        self.assertEqual(dst, d.versions / "v12")
        self.assertEqual((dst / I.EXE).read_text(), "exe old")
        self.assertEqual([c.name for c in d.versions.iterdir()], ["v12"])


class TestApply(Tmp):
    OLD_PID = 999

    def setUp(self):
        super().setUp()
        self.install = make_build(self.tmp / "install", "v12")
        self.d = I.Dirs(local=self.tmp / "local")
        self.new = make_build(self.d.updates / "v13" / "mhfu-meter", "v13")
        self.prev = make_build(self.d.versions / "v12", "v12")
        self.plan = {
            "wait_pid": self.OLD_PID,
            "install": str(self.install),
            "new_dir": str(self.new),
            "new_build": 13,
            "prev_dir": str(self.prev),
            "prev_build": 12,
            "args": ["--a"],
        }
        self.t = [0.0]
        self.spawns = []
        self.killed = []
        self.old_alive = False

    def clock(self):
        return self.t[0]

    def sleep(self, s):
        self.t[0] += s

    def spawn(self, exe, args=()):
        self.spawns.append((str(exe), list(args), (self.install / I.EXE).read_text()))
        return 100 + len(self.spawns)

    def run_apply(self, behaviours, plan=None):
        order = list(behaviours)

        def kind(pid):
            i = pid - 101
            return order[i] if i < len(order) else "ok"

        def alive(pid):
            if pid == self.OLD_PID:
                return self.old_alive
            return kind(pid) == "hang" and pid not in self.killed

        return I.apply(
            plan or self.plan,
            self.d,
            spawn_fn=self.spawn,
            alive=alive,
            healthy=lambda pid: kind(pid) == "ok",
            sleep=self.sleep,
            clock=self.clock,
            wait_old_s=60,
            watch_s=45,
            kill_fn=self.killed.append,
        )

    def test_happy(self):
        self.assertEqual(self.run_apply(["ok"]), "installed")
        self.assertEqual((self.install / I.EXE).read_text(), "exe v13")
        self.assertEqual(len(self.spawns), 1)
        self.assertEqual(self.spawns[0][1], ["--a"])
        st = I.load_state(self.d)
        self.assertEqual(st["installed"]["build"], 13)
        self.assertEqual(st["installed"]["prev_build"], 12)
        self.assertEqual(st["installed"]["prev_dir"], str(self.prev))
        self.assertEqual(st["bad"], [])
        self.assertFalse((self.d.updates / "v13").exists())

    def test_crash_twice_rolls_back(self):
        self.assertEqual(self.run_apply(["crash", "crash"]), "rolled_back")
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")
        self.assertEqual((self.install / "_internal" / "lib.dat").read_text(), "lib v12")
        self.assertFalse((self.install / "_internal" / "only-v13.dat").exists())
        self.assertIn(13, I.load_state(self.d)["bad"])
        self.assertEqual(len(self.spawns), 3)
        self.assertEqual([s[2] for s in self.spawns], ["exe v13", "exe v13", "exe v12"])
        st = I.load_state(self.d)
        self.assertEqual(st["installed"]["build"], 12)
        self.assertEqual(st["installed"]["rolled_back_from"], 13)
        self.assertEqual(st["boot"], {})

    def test_crash_once_then_ok(self):
        self.assertEqual(self.run_apply(["crash", "ok"]), "installed")
        self.assertEqual(len(self.spawns), 2)
        self.assertEqual((self.install / I.EXE).read_text(), "exe v13")
        self.assertEqual(I.load_state(self.d)["bad"], [])

    def test_hang_is_killed_and_counts(self):
        self.assertEqual(self.run_apply(["hang", "hang"]), "rolled_back")
        self.assertEqual(self.killed, [101, 102])
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")
        self.assertEqual(len(self.spawns), 3)

    def test_hang_then_ok(self):
        self.assertEqual(self.run_apply(["hang", "ok"]), "installed")
        self.assertEqual(self.killed, [101])

    def test_old_never_exits(self):
        self.old_alive = True
        self.assertEqual(self.run_apply(["ok"]), "failed")
        self.assertEqual(self.spawns, [])
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")
        self.assertGreaterEqual(self.t[0], 60)

    def test_swap_failure_restarts_old_and_does_not_mark_bad(self):
        self.plan["new_dir"] = str(self.tmp / "missing")
        self.assertEqual(self.run_apply(["ok"]), "failed")
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")
        self.assertNotIn(13, I.load_state(self.d)["bad"])
        self.assertEqual(len(self.spawns), 1)

    def test_pure_rollback_plan(self):
        I.mark_bad(self.d, 99)
        s = I.load_state(self.d)
        s["installed"] = {"build": 13, "prev_build": 12, "prev_dir": str(self.prev)}
        I.save_state(self.d, s)
        (self.install / I.EXE).write_text("exe v13")
        plan = I.rollback_plan(self.d, self.install, ["--a"])
        plan["wait_pid"] = self.OLD_PID
        self.assertEqual(self.run_apply([], plan=plan), "rolled_back")
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")
        self.assertEqual(I.load_state(self.d)["bad"], [13, 99])
        self.assertEqual(len(self.spawns), 1)

    def test_wait_exit(self):
        n = [0]

        def alive(pid):
            n[0] += 1
            return n[0] < 4

        self.assertTrue(I.wait_exit(1, 10, alive, self.sleep, self.clock))
        self.assertFalse(I.wait_exit(1, 1, lambda p: True, self.sleep, self.clock))

    def run_blocked(self, shell, plan=None):
        self.notes = []
        self.shells = []

        def spawn(exe, args=()):
            self.spawns.append(str(exe))
            raise OSError(0, "An Application Control policy has blocked this file", None, 4551)

        def shell_fn(exe, args, cwd):
            self.shells.append((str(exe), list(args)))
            return shell()

        return I.apply(
            plan or self.plan,
            self.d,
            spawn_fn=spawn,
            alive=lambda pid: False,
            healthy=lambda pid: False,
            sleep=self.sleep,
            clock=self.clock,
            shell_fn=shell_fn,
            notify_fn=self.notes.append,
        )

    def test_blocked_spawn_falls_back_to_shell(self):
        self.assertEqual(self.run_blocked(lambda: None), "installed")
        self.assertEqual(self.shells, [(str(self.install / I.EXE), ["--a"])])
        self.assertEqual(self.notes, [])
        self.assertEqual(self.spawns, [str(self.install / I.EXE)])
        self.assertEqual((self.install / I.EXE).read_text(), "exe v13")
        self.assertFalse((self.d.updates / "v13").exists())

    def test_blocked_everywhere_shows_message_and_keeps_update(self):
        def refuse():
            raise OSError(0, "blocked", None, 4551)

        self.assertEqual(self.run_blocked(refuse), "blocked")
        self.assertEqual(
            self.notes,
            ["MHFU Meter was updated to v13. Windows blocked the automatic restart. Open MHFU Meter again."],
        )
        self.assertEqual(len(self.spawns), 1)
        self.assertEqual((self.install / I.EXE).read_text(), "exe v13")
        st = I.load_state(self.d)
        self.assertEqual(st["installed"]["build"], 13)
        self.assertEqual(st["boot"], {})
        self.assertEqual(st["bad"], [])
        self.assertFalse((self.d.updates / "v13").exists())
        self.assertTrue((self.prev / I.EXE).is_file())
        logs = io.StringIO()
        with contextlib.redirect_stderr(logs):
            self.assertEqual(I.boot_start(self.d, 13, 5001, lambda p: False), "ok")
            I.boot_healthy(self.d, 5001)
            self.assertEqual(I.boot_start(self.d, 13, 5002, lambda p: False), "ok")
            I.boot_healthy(self.d, 5002)
            I.boot_healthy(self.d, 5002)
        self.assertEqual(logs.getvalue().count("update: updated to v13"), 1)
        self.assertEqual(I.load_state(self.d)["boot"]["fails"], 0)

    def test_helper_main_blocked_exits_cleanly(self):
        plan_path = I.write_plan(self.d, self.plan)
        notes = []
        with (
            mock.patch.object(I, "spawn", side_effect=OSError(0, "blocked", None, 4551)),
            mock.patch.object(I, "shell_open", side_effect=OSError("no")),
            mock.patch.object(I, "message_box", notes.append),
            mock.patch.object(I, "pid_alive", return_value=False),
        ):
            self.assertEqual(I.helper_main(str(plan_path), self.d), 0)
        self.assertEqual(len(notes), 1)
        self.assertFalse(plan_path.exists())

    def test_blocked_restart_after_rollback_still_rolls_back(self):
        self.assertEqual(self.run_apply(["crash", "crash"]), "rolled_back")
        self.assertEqual(I.load_state(self.d)["bad"], [13])

    def test_swap_failure_with_blocked_restart_notifies(self):
        plan = dict(self.plan, new_dir=str(self.tmp / "gone"))

        def refuse():
            raise OSError("blocked")

        self.assertEqual(self.run_blocked(refuse, plan), "blocked")
        self.assertEqual(len(self.notes), 1)
        self.assertIn("could not be updated", self.notes[0])

    def test_helper_cannot_start_raises_and_keeps_old_install(self):
        def refuse(exe, args, cwd):
            raise OSError("blocked")

        def boom(*a, **k):
            raise OSError(0, "blocked", None, 4551)

        with self.assertRaises(OSError):
            I.launch_apply(self.d, self.plan, self.prev / I.EXE, spawn_fn=boom, shell_fn=refuse)
        self.assertEqual((self.install / I.EXE).read_text(), "exe v12")

    def test_helper_falls_back_to_shell(self):
        got = []

        def boom(*a, **k):
            raise OSError(0, "blocked", None, 4551)

        pid = I.launch_apply(
            self.d, self.plan, self.prev / I.EXE, spawn_fn=boom, shell_fn=lambda e, a, c: got.append((e, a, c))
        )
        self.assertEqual(pid, 0)
        self.assertEqual(Path(got[0][0]), self.prev / I.EXE)

    def test_launch_apply_and_helper_main(self):
        calls = []
        pid = I.launch_apply(
            self.d,
            {"install": str(self.install)},
            self.prev / I.EXE,
            spawn_fn=lambda exe, args, cwd=None: calls.append((exe, args, cwd)) or 7,
        )
        self.assertEqual(pid, 7)
        exe, args, cwd = calls[0]
        self.assertEqual(Path(exe), self.prev / I.EXE)
        self.assertEqual(args[0], "--apply-update")
        self.assertEqual(Path(args[1]), self.d.updates / "apply.json")
        self.assertEqual(Path(cwd), self.prev)
        bad = self.tmp / "bad.json"
        bad.write_text("{nope")
        self.assertEqual(I.helper_main(str(bad), self.d), 2)
        bad.write_text("[]")
        self.assertEqual(I.helper_main(str(bad), self.d), 2)
        self.assertEqual(I.helper_main(str(self.tmp / "none.json"), self.d), 2)


class TestBoot(Tmp):
    def setUp(self):
        super().setUp()
        self.d = I.Dirs(local=self.tmp / "local")
        self.prev = make_build(self.d.versions / "v12", "v12")

    def record_install(self, build=13):
        s = I.load_state(self.d)
        s["installed"] = {"build": build, "prev_build": 12, "prev_dir": str(self.prev)}
        I.save_state(self.d, s)

    def test_state_roundtrip_and_corruption(self):
        self.assertEqual(I.load_state(self.d), {"bad": [], "boot": {}, "installed": {}})
        I.mark_bad(self.d, 14)
        I.mark_bad(self.d, 13)
        I.mark_bad(self.d, 14)
        self.assertEqual(I.load_state(self.d)["bad"], [13, 14])
        self.d.state_file.write_text("[1,2]")
        self.assertEqual(I.load_state(self.d)["bad"], [])
        self.d.state_file.write_text('{"bad": [1, "x", true, 3], "boot": 5}')
        st = I.load_state(self.d)
        self.assertEqual((st["bad"], st["boot"]), ([1, 3], {}))

    def test_third_unhealthy_start_rolls_back(self):
        self.record_install()
        dead = lambda p: False
        self.assertEqual(I.boot_start(self.d, 13, 1001, dead), "ok")
        self.assertEqual(I.boot_start(self.d, 13, 1002, dead), "ok")
        self.assertEqual(I.boot_start(self.d, 13, 1003, dead), "rollback")

    def test_healthy_resets(self):
        self.record_install()
        dead = lambda p: False
        I.boot_start(self.d, 13, 1001, dead)
        I.boot_start(self.d, 13, 1002, dead)
        I.boot_healthy(self.d, 1002)
        self.assertTrue(I.is_healthy(self.d, 1002))
        self.assertFalse(I.is_healthy(self.d, 1001))
        self.assertEqual(I.boot_start(self.d, 13, 1003, dead), "ok")
        self.assertEqual(I.load_state(self.d)["boot"]["fails"], 0)
        self.assertEqual(I.boot_start(self.d, 13, 1004, dead), "ok")

    def test_healthy_wrong_pid_ignored(self):
        I.boot_start(self.d, 13, 1001, lambda p: False)
        I.boot_healthy(self.d, 555)
        self.assertFalse(I.is_healthy(self.d, 1001))

    def test_alive_previous_pid_not_a_failure(self):
        self.record_install()
        alive = lambda p: True
        for pid in range(1001, 1007):
            self.assertEqual(I.boot_start(self.d, 13, pid, alive), "ok")
        self.assertEqual(I.load_state(self.d)["boot"]["fails"], 0)

    def test_no_rollback_without_install_record_or_prev(self):
        dead = lambda p: False
        for pid in range(1001, 1005):
            self.assertEqual(I.boot_start(self.d, 13, pid, dead), "ok")
        self.record_install(build=14)
        for pid in range(1005, 1009):
            self.assertEqual(I.boot_start(self.d, 13, pid, dead), "ok")
        self.record_install(build=13)
        I.rmtree(self.prev)
        self.assertEqual(I.boot_start(self.d, 13, 1010, dead), "ok")

    def test_different_build_resets_count(self):
        self.record_install()
        dead = lambda p: False
        I.boot_start(self.d, 12, 1001, dead)
        I.boot_start(self.d, 12, 1002, dead)
        self.assertEqual(I.boot_start(self.d, 13, 1003, dead), "ok")
        self.assertEqual(I.load_state(self.d)["boot"]["fails"], 0)

    def test_rollback_plan(self):
        self.record_install()
        plan = I.rollback_plan(self.d, self.tmp / "inst", ["--q"])
        self.assertEqual(
            plan,
            {
                "wait_pid": os.getpid(),
                "install": str(self.tmp / "inst"),
                "new_build": None,
                "bad_build": 13,
                "prev_dir": str(self.prev),
                "prev_build": 12,
                "args": ["--q"],
            },
        )

    def test_pid_alive(self):
        self.assertTrue(I.pid_alive(os.getpid()))
        self.assertFalse(I.pid_alive(None))
        self.assertFalse(I.pid_alive(0))
        self.assertFalse(I.pid_alive(-5))


class TestConfig(Tmp):
    def load(self, text):
        p = self.tmp / "config.toml"
        p.write_text(text, encoding="utf-8")
        return load_config(str(p))

    def test_defaults(self):
        cfg = self.load("")
        self.assertTrue(cfg.update.enabled)
        self.assertEqual(cfg.update.token, "")

    def test_parsed_and_repr_hides_token(self):
        cfg = self.load(f'[update]\nenabled = false\ntoken = "  {TOKEN}  "\n')
        self.assertFalse(cfg.update.enabled)
        self.assertEqual(cfg.update.token, TOKEN)
        self.assertNotIn(TOKEN, repr(cfg.update))
        self.assertNotIn(TOKEN, repr(cfg))
        self.assertIn("set", repr(cfg.update))
        self.assertIn("unset", repr(self.load("").update))

    def test_bad_types_ignored(self):
        cfg = self.load('[update]\nenabled = "no"\ntoken = 5\n')
        self.assertTrue(cfg.update.enabled)
        self.assertEqual(cfg.update.token, "")

    def test_enabled(self):
        on, off = SimpleNamespace(enabled=True), SimpleNamespace(enabled=False)
        self.assertFalse(C.enabled(on, platform="linux"))
        self.assertFalse(C.enabled(on, platform="win32"))
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(V, "BUILD", 13):
            self.assertTrue(C.enabled(on, platform="win32"))
            self.assertFalse(C.enabled(off, platform="win32"))
            self.assertFalse(C.enabled(on, platform="linux"))
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(V, "BUILD", None):
            self.assertFalse(C.enabled(on, platform="win32"))


class TestNoop(Tmp):
    def test_boot_noop_when_not_frozen(self):
        env = {
            "HOME": str(self.tmp),
            "LOCALAPPDATA": str(self.tmp),
            "USERPROFILE": str(self.tmp),
            "XDG_STATE_HOME": str(self.tmp),
            "XDG_DATA_HOME": str(self.tmp),
        }
        with mock.patch.dict(os.environ, env):
            self.assertFalse(C.boot(SimpleNamespace(enabled=True, token="")))
            self.assertFalse(C.boot())
            C.clean_exit()
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_boot_noop_on_linux_even_if_frozen(self):
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(V, "BUILD", 13),
            mock.patch.object(sys, "platform", "linux"),
            mock.patch.dict(os.environ, {"HOME": str(self.tmp)}),
        ):
            self.assertFalse(C.boot())
        self.assertEqual(list(self.tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
