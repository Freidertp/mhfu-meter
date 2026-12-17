from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol

from .. import version
from . import install as installer
from .github import ASSET, SUM_ASSET, GitHubClient, Release, UpdateError, parse_checksum, parse_release

CHECK_EVERY_S = 3 * 3600
FIRST_CHECK_S = 20.0
RETRY_S = 15 * 60
BUSY_STATUSES = ("quest", "ended")


class UpdateClient(Protocol):
    def latest(self) -> Release: ...

    def checksum(self, rel: Release) -> str: ...

    def download(self, rel: Release, dest: str, expect_sha: str) -> None: ...


class Offer:
    def __init__(self, current: int | None, bad: Sequence[int] = ()) -> None:
        self.current = current
        self.bad = set(bad)
        self.ready: int | None = None
        self.later_for: int | None = None
        self.installing = False
        self.failed = False

    def found(self, build: int) -> bool:
        self.failed = False
        return version.is_newer(build, self.current) and build not in self.bad and build != self.ready

    def staged(self, build: int) -> None:
        if (
            version.is_newer(build, self.current)
            and build not in self.bad
            and (self.ready is None or build > self.ready)
        ):
            self.ready = build

    def offer(self, status: str) -> int | None:
        if self.ready is None or self.installing or status in BUSY_STATUSES:
            return None
        if self.later_for is not None and self.ready <= self.later_for:
            return None
        return self.ready

    def later(self) -> None:
        if self.ready is not None:
            self.later_for = self.ready

    def start_install(self, status: str) -> int | None:
        if self.ready is None or self.installing or status in BUSY_STATUSES:
            return None
        self.installing = True
        return self.ready

    def install_failed(self) -> None:
        self.installing = False
        self.failed = True


def enabled(cfg_update: object, platform: str | None = None) -> bool:
    plat = platform or sys.platform
    return (
        plat.startswith("win")
        and getattr(sys, "frozen", False)
        and version.BUILD is not None
        and bool(getattr(cfg_update, "enabled", True))
    )


class Updater:
    def __init__(
        self,
        cfg_update: object,
        current: int | None = None,
        install: str | Path | None = None,
        dirs: installer.Dirs | None = None,
        client: UpdateClient | None = None,
        clock: Callable[[], float] = time.monotonic,
        spawn_fn: installer.SpawnFn = installer.spawn,
        shell_fn: installer.ShellFn = installer.shell_open,
    ) -> None:
        self.current = version.BUILD if current is None else current
        self.install_dir = Path(install) if install else installer.install_dir()
        self.dirs = dirs or installer.Dirs()
        self.client = client or GitHubClient(getattr(cfg_update, "token", ""))
        self.clock = clock
        self.spawn_fn = spawn_fn
        self.shell_fn = shell_fn
        st = installer.load_state(self.dirs)
        self.state = Offer(self.current, st["bad"])
        self.staged_dir: dict[int, Path] = {}
        self.labels: dict[int, str] = {}
        self.backup: Path | None = None
        self.error = ""
        self._lock = threading.Lock()
        self._files = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="mhfu-update", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def offer(self, status: str) -> int | None:
        with self._lock:
            return self.state.offer(status)

    def offer_tag(self, status: str) -> str | None:
        b = self.offer(status)
        return version.tag_of(b) if b else None

    def offer_label(self, status: str) -> tuple[str, int] | None:
        with self._lock:
            b = self.state.offer(status)
            return (self.labels.get(b) or version.label_of(None, b), b) if b else None

    def later(self) -> None:
        with self._lock:
            self.state.later()

    def note(self) -> str:
        with self._lock:
            return "Update check failed" if self.state.failed else ""

    def install(self, status: str, args: Sequence[str] = ()) -> bool:
        if not self._files.acquire(blocking=False):
            return False
        try:
            return self._install(status, args)
        finally:
            self._files.release()

    def _install(self, status: str, args: Sequence[str]) -> bool:
        with self._lock:
            build = self.state.start_install(status)
        if build is None:
            return False
        try:
            backup = self.backup
            if backup is None:
                raise ValueError("staged files are gone")
            if not (self.staged_dir[build] / installer.EXE).is_file() or not (backup / installer.EXE).is_file():
                raise ValueError("staged files are gone")
            plan = {
                "wait_pid": os.getpid(),
                "install": str(self.install_dir),
                "new_dir": str(self.staged_dir[build]),
                "new_build": build,
                "prev_dir": str(backup),
                "prev_build": self.current,
                "args": list(args),
            }
            installer.launch_apply(
                self.dirs, plan, backup / installer.EXE, spawn_fn=self.spawn_fn, shell_fn=self.shell_fn
            )
            installer.log(f"installing {version.tag_of(build)}; restarting")
            return True
        except (OSError, KeyError, TypeError, ValueError) as e:
            installer.log(f"cannot start the installer: {e}")
            with self._lock:
                self.state.install_failed()
            return False

    def _loop(self) -> None:
        delay = FIRST_CHECK_S
        while not self._stop.is_set():
            self._wake.wait(delay)
            self._wake.clear()
            if self._stop.is_set():
                break
            ok = self.check_once()
            delay = CHECK_EVERY_S if ok else RETRY_S

    def check_once(self) -> bool:
        try:
            with self._files:
                self._check()
            with self._lock:
                self.state.failed = False
            self.error = ""
            return True
        except Exception as e:
            self.error = str(e) if isinstance(e, (UpdateError, installer.InstallError)) else type(e).__name__
            installer.log(f"check failed: {self.error}")
            with self._lock:
                self.state.failed = True
            return False

    def _check(self) -> None:
        if self.install_dir is None:
            raise installer.InstallError("not a packaged build")
        if self.install_dir.is_relative_to(self.dirs.local):
            raise installer.InstallError("running from the updater's own folder")
        rel = self.client.latest()
        with self._lock:
            want = self.state.found(rel.build)
        if not want:
            return
        if not installer.writable(self.install_dir):
            raise installer.InstallError("the meter's folder is not writable")
        sha = self.client.checksum(rel)
        self.dirs.updates.mkdir(parents=True, exist_ok=True)
        self._clean_updates(keep=rel.tag)
        zp = self.dirs.updates / (rel.tag + ".zip")
        if not zp.is_file() or zp.stat().st_size != rel.zip_size or _sha256(zp) != sha:
            self.client.download(rel, str(zp), sha)
        build_dir = installer.safe_extract(zp, self.dirs.updates / rel.tag)
        self.backup = installer.backup_running(self.install_dir, self.dirs, version.tag_of(self.current))
        with contextlib.suppress(OSError):
            zp.unlink()
        self.staged_dir[rel.build] = build_dir
        with self._lock:
            self.labels[rel.build] = rel.label
            self.state.staged(rel.build)
        installer.log(f"{rel.tag}{f' ({rel.semver})' if rel.semver else ''} downloaded and verified")

    def _clean_updates(self, keep: str) -> None:
        for c in self.dirs.updates.iterdir():
            if c.name not in (keep, keep + ".zip", "apply.json"):
                installer.rmtree(c)


def _sha256(p: str | Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def boot(cfg_update: object = None, args: Sequence[str] = ()) -> bool:
    if not (sys.platform.startswith("win") and getattr(sys, "frozen", False) and version.BUILD is not None):
        return False
    d = installer.Dirs()
    try:
        if installer.boot_start(d, version.BUILD, os.getpid()) != "rollback":
            _start_health_timer(d)
            return False
        plan = installer.rollback_plan(d, installer.install_dir(), args)
        installer.log(f"v{version.BUILD} failed to start twice; going back to v{plan.get('prev_build')}")
        installer.launch_apply(d, plan, Path(plan["prev_dir"]) / installer.EXE)
        return True
    except Exception as e:
        installer.log(f"boot record failed: {e!r}")
        return False


def _start_health_timer(d: installer.Dirs) -> None:
    pid = os.getpid()
    t = threading.Timer(installer.HEALTHY_S, lambda: installer.boot_healthy(d, pid))
    t.daemon = True
    t.start()


def clean_exit() -> None:
    if sys.platform.startswith("win") and getattr(sys, "frozen", False) and version.BUILD is not None:
        with contextlib.suppress(Exception):
            installer.boot_healthy(installer.Dirs(), os.getpid())


class DirClient:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def latest(self) -> Release:
        try:
            return parse_release(json.loads((self.folder / "release.json").read_text("utf-8")))
        except (OSError, ValueError):
            raise UpdateError("bad test release") from None

    def checksum(self, rel: Release) -> str:
        return parse_checksum((self.folder / SUM_ASSET).read_bytes())

    def download(self, rel: Release, dest: str, expect_sha: str) -> None:
        shutil.copyfile(self.folder / ASSET, dest)
        if os.path.getsize(dest) != rel.zip_size or _sha256(dest) != expect_sha:
            os.unlink(dest)
            raise UpdateError("checksum mismatch")


def selftest(folder: str | Path) -> int:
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
    print(f"selftest: helper started for v{up.state.ready}", file=sys.stderr)
    return 0
