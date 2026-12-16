from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

from .. import version as V
from . import install as I
from .github import ASSET, SUM_ASSET, GitHubClient, UpdateError, parse_checksum, parse_release

CHECK_EVERY_S = 3 * 3600
FIRST_CHECK_S = 20.0
RETRY_S = 15 * 60
BUSY_STATUSES = ("quest", "ended")


def _log(msg):
    print("mhfu-meter update: " + msg, file=sys.stderr, flush=True)


class Offer:
    def __init__(self, current, bad=()):
        self.current = current
        self.bad = set(bad)
        self.ready = None
        self.later_for = None
        self.installing = False
        self.failed = False

    def found(self, build):
        self.failed = False
        return V.is_newer(build, self.current) and build not in self.bad and build != self.ready

    def staged(self, build):
        if V.is_newer(build, self.current) and build not in self.bad and (self.ready is None or build > self.ready):
            self.ready = build

    def offer(self, status):
        if self.ready is None or self.installing or status in BUSY_STATUSES:
            return None
        if self.later_for is not None and self.ready <= self.later_for:
            return None
        return self.ready

    def later(self):
        if self.ready is not None:
            self.later_for = self.ready

    def start_install(self, status):
        if self.ready is None or self.installing or status in BUSY_STATUSES:
            return None
        self.installing = True
        return self.ready

    def install_failed(self):
        self.installing = False
        self.failed = True


def enabled(cfg_update, platform=None):
    plat = platform or sys.platform
    return (
        plat.startswith("win")
        and getattr(sys, "frozen", False)
        and V.BUILD is not None
        and bool(getattr(cfg_update, "enabled", True))
    )


class Updater:
    def __init__(
        self, cfg_update, current=None, install=None, dirs=None, client=None, clock=time.monotonic, spawn_fn=I.spawn
    ):
        self.current = V.BUILD if current is None else current
        self.install_dir = Path(install) if install else I.install_dir()
        self.dirs = dirs or I.Dirs()
        self.client = client or GitHubClient(getattr(cfg_update, "token", ""))
        self.clock = clock
        self.spawn_fn = spawn_fn
        st = I.load_state(self.dirs)
        self.state = Offer(self.current, st["bad"])
        self.staged_dir = {}
        self.backup = None
        self.error = ""
        self._lock = threading.Lock()
        self._files = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="mhfu-update", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def offer(self, status):
        with self._lock:
            return self.state.offer(status)

    def offer_tag(self, status):
        b = self.offer(status)
        return V.tag_of(b) if b else None

    def later(self):
        with self._lock:
            self.state.later()

    def note(self):
        with self._lock:
            return "Update check failed" if self.state.failed else ""

    def install(self, status, args=()):
        if not self._files.acquire(blocking=False):
            return False
        try:
            return self._install(status, args)
        finally:
            self._files.release()

    def _install(self, status, args):
        with self._lock:
            build = self.state.start_install(status)
        if build is None:
            return False
        try:
            if not (Path(self.staged_dir[build]) / I.EXE).is_file() or not (Path(self.backup) / I.EXE).is_file():
                raise ValueError("staged files are gone")
            plan = {
                "wait_pid": os.getpid(),
                "install": str(self.install_dir),
                "new_dir": str(self.staged_dir[build]),
                "new_build": build,
                "prev_dir": str(self.backup),
                "prev_build": self.current,
                "args": list(args),
            }
            I.launch_apply(self.dirs, plan, Path(self.backup) / I.EXE, spawn_fn=self.spawn_fn)
            _log(f"installing {V.tag_of(build)}; restarting")
            return True
        except (OSError, KeyError, TypeError, ValueError) as e:
            _log(f"cannot start the installer: {e}")
            with self._lock:
                self.state.install_failed()
            return False

    def _loop(self):
        delay = FIRST_CHECK_S
        while not self._stop.is_set():
            self._wake.wait(delay)
            self._wake.clear()
            if self._stop.is_set():
                break
            ok = self.check_once()
            delay = CHECK_EVERY_S if ok else RETRY_S

    def check_once(self):
        try:
            with self._files:
                self._check()
            with self._lock:
                self.state.failed = False
            self.error = ""
            return True
        except Exception as e:
            self.error = str(e) if isinstance(e, (UpdateError, I.InstallError)) else type(e).__name__
            _log(f"check failed: {self.error}")
            with self._lock:
                self.state.failed = True
            return False

    def _check(self):
        if self.install_dir is None:
            raise I.InstallError("not a packaged build")
        try:
            self.install_dir.relative_to(self.dirs.local)
            raise I.InstallError("running from the updater's own folder")
        except ValueError:
            pass
        rel = self.client.latest()
        with self._lock:
            want = self.state.found(rel.build)
        if not want:
            return
        if not I.writable(self.install_dir):
            raise I.InstallError("the meter's folder is not writable")
        sha = self.client.checksum(rel)
        self.dirs.updates.mkdir(parents=True, exist_ok=True)
        self._clean_updates(keep=rel.tag)
        zp = self.dirs.updates / (rel.tag + ".zip")
        if not zp.is_file() or zp.stat().st_size != rel.zip_size or _sha256(zp) != sha:
            self.client.download(rel, str(zp), sha)
        build_dir = I.safe_extract(zp, self.dirs.updates / rel.tag)
        self.backup = I.backup_running(self.install_dir, self.dirs, V.tag_of(self.current))
        try:
            zp.unlink()
        except OSError:
            pass
        self.staged_dir[rel.build] = build_dir
        with self._lock:
            self.state.staged(rel.build)
        _log(f"{rel.tag} downloaded and verified")

    def _clean_updates(self, keep):
        for c in self.dirs.updates.iterdir():
            if c.name not in (keep, keep + ".zip", "apply.json"):
                I.rmtree(c)


def _sha256(p):
    import hashlib

    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def boot(cfg_update=None, args=()):
    if not (sys.platform.startswith("win") and getattr(sys, "frozen", False) and V.BUILD is not None):
        return False
    d = I.Dirs()
    try:
        if I.boot_start(d, V.BUILD, os.getpid()) != "rollback":
            _start_health_timer(d)
            return False
        plan = I.rollback_plan(d, I.install_dir(), args)
        _log("v%d failed to start twice; going back to v%s" % (V.BUILD, plan.get("prev_build")))
        I.launch_apply(d, plan, Path(plan["prev_dir"]) / I.EXE)
        return True
    except Exception as e:
        _log(f"boot record failed: {e!r}")
        return False


def _start_health_timer(d):
    pid = os.getpid()
    t = threading.Timer(I.HEALTHY_S, lambda: I.boot_healthy(d, pid))
    t.daemon = True
    t.start()


def clean_exit():
    if sys.platform.startswith("win") and getattr(sys, "frozen", False) and V.BUILD is not None:
        try:
            I.boot_healthy(I.Dirs(), os.getpid())
        except Exception:
            pass


class DirClient:
    def __init__(self, folder):
        self.folder = Path(folder)

    def latest(self):
        import json

        try:
            return parse_release(json.loads((self.folder / "release.json").read_text("utf-8")))
        except (OSError, ValueError):
            raise UpdateError("bad test release") from None

    def checksum(self, rel):
        return parse_checksum((self.folder / SUM_ASSET).read_bytes())

    def download(self, rel, dest, expect_sha):
        import shutil

        shutil.copyfile(self.folder / ASSET, dest)
        if os.path.getsize(dest) != rel.zip_size or _sha256(dest) != expect_sha:
            os.unlink(dest)
            raise UpdateError("checksum mismatch")


def selftest(folder):
    from types import SimpleNamespace

    up = Updater(SimpleNamespace(token=""), client=DirClient(folder))
    if not up.check_once():
        print("selftest: check failed: " + up.error, file=sys.stderr)
        return 1
    if up.offer("village") is None:
        print("selftest: nothing to offer", file=sys.stderr)
        return 1
    if up.offer("quest") is not None:
        print("selftest: offered mid-quest", file=sys.stderr)
        return 1
    if not up.install("village"):
        print("selftest: install did not start", file=sys.stderr)
        return 1
    print("selftest: helper started for v%d" % up.state.ready, file=sys.stderr)
    return 0
