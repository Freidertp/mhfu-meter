from __future__ import annotations

import contextlib
import ctypes
import functools
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, TypeVar

from .. import paths

T = TypeVar("T")
State = dict[str, Any]
Plan = dict[str, Any]
Outcome = Literal["failed", "installed", "rolled_back", "blocked"]
AliveFn = Callable[[int], bool]
SleepFn = Callable[[float], object]
ClockFn = Callable[[], float]
SpawnFn = Callable[..., int]
ShellFn = Callable[[str | Path, Sequence[object], str | Path | None], object]
NotifyFn = Callable[[str], object]

EXE = "mhfu-meter.exe"
TOP = "mhfu-meter"
HEALTHY_S = 15.0
WAIT_OLD_S = 60.0
WATCH_S = 45.0
ATTEMPTS = 2
MAX_UNZIPPED = 1 << 30
TITLE = "MHFU Meter"
_OLD, _NEW = ".mhfu-update-old", ".mhfu-update-new"


class InstallError(Exception):
    pass


def log(msg: str) -> None:
    print("mhfu-meter update: " + msg, file=sys.stderr, flush=True)


class Dirs:
    def __init__(
        self, local: str | Path | None = None, env: Mapping[str, str] | None = None, platform: str | None = None
    ) -> None:
        self.local = Path(local) if local else paths.state_dir(env, platform).parent
        self.updates = self.local / "updates"
        self.versions = self.local / "versions"
        self.state_file = self.local / "state" / "update.json"


def install_dir() -> Path | None:
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve().parent


def load_state(d: Dirs) -> State:
    try:
        with open(d.state_file, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError, RecursionError):
        s = {}
    if not isinstance(s, dict):
        s = {}
    bad = s.get("bad")
    s["bad"] = (
        sorted({b for b in bad if isinstance(b, int) and not isinstance(b, bool)}) if isinstance(bad, list) else []
    )
    for k in ("boot", "installed"):
        if not isinstance(s.get(k), dict):
            s[k] = {}
    return s


def save_state(d: Dirs, s: State) -> bool:
    p = d.state_file
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".tmp-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(s, f)
        _retry(lambda: os.replace(tmp, p))
        return True
    except OSError as e:
        log(f"cannot save state: {e}")
        return False


def mark_bad(d: Dirs, build: int) -> None:
    s = load_state(d)
    if build not in s["bad"]:
        s["bad"] = sorted(s["bad"] + [build])
    save_state(d, s)


def _retry(fn: Callable[[], T], tries: int = 10, wait: float = 0.5) -> T:
    for _ in range(tries - 1):
        try:
            return fn()
        except OSError:
            time.sleep(wait)
    return fn()


def _rm_readonly(func: Callable[[str], object], path: str, _exc: object) -> None:
    with contextlib.suppress(OSError):
        os.chmod(path, stat.S_IWRITE)
        func(path)


def rmtree(p: str | Path) -> None:
    p = Path(p)
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p, onerror=_rm_readonly)
    elif p.exists() or p.is_symlink():
        with contextlib.suppress(OSError):
            p.unlink()


def _copy_item(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)


ITEMS = (EXE, "_internal")


def build_items(folder: str | Path) -> list[str]:
    folder = Path(folder)
    if not (folder / EXE).is_file():
        raise InstallError(f"{folder} has no {EXE}")
    return [n for n in ITEMS if (folder / n).exists()]


def writable(folder: str | Path) -> bool:
    try:
        fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".mhfu-write-test-")
        os.close(fd)
        os.unlink(tmp)
        return True
    except OSError:
        return False


def safe_extract(zip_path: str | Path, dest: str | Path) -> Path:
    dest = Path(dest)
    rmtree(dest)
    dest.mkdir(parents=True)
    total = 0
    try:
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            for i in infos:
                name = i.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p]
                if (
                    not parts
                    or name.startswith("/")
                    or ":" in parts[0]
                    or ".." in parts
                    or parts[0] != TOP
                    or stat.S_ISLNK(i.external_attr >> 16)
                ):
                    raise InstallError(f"unexpected file in the update: {i.filename[:80]!r}")
                total += i.file_size
                if total > MAX_UNZIPPED:
                    raise InstallError("update too large")
            for i in infos:
                parts = [p for p in i.filename.replace("\\", "/").split("/") if p]
                target = dest.joinpath(*parts)
                if i.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as e:
        raise InstallError(f"bad update archive ({type(e).__name__})") from None
    build = dest / TOP
    build_items(build)
    if not (build / "_internal").is_dir():
        raise InstallError("update has no _internal folder")
    return build


def backup_running(install: str | Path, d: Dirs, tag: str) -> Path:
    install = Path(install)
    d.versions.mkdir(parents=True, exist_ok=True)
    dst = d.versions / tag
    if not (dst / EXE).is_file():
        tmp = d.versions / (".tmp-" + tag)
        rmtree(tmp)
        tmp.mkdir()
        for name in build_items(install):
            _copy_item(install / name, tmp / name)
        rmtree(dst)
        _retry(lambda: os.replace(tmp, dst))
    for c in d.versions.iterdir():
        if c.name != tag:
            rmtree(c)
    return dst


def swap_in(install: str | Path, src: str | Path) -> None:
    install, src = Path(install), Path(src)
    names = build_items(src)
    old_names = build_items(install) if (install / EXE).is_file() else []
    new_tmp, old_tmp = install / _NEW, install / _OLD
    rmtree(new_tmp)
    rmtree(old_tmp)
    new_tmp.mkdir()
    for n in names:
        _copy_item(src / n, new_tmp / n)
    old_tmp.mkdir()
    moved_old: list[str] = []
    placed: list[str] = []
    try:
        for n in sorted(set(names) | set(old_names)):
            if (install / n).exists():
                _retry(functools.partial(os.replace, install / n, old_tmp / n))
                moved_old.append(n)
        for n in names:
            _retry(functools.partial(os.replace, new_tmp / n, install / n))
            placed.append(n)
    except OSError as e:
        for n in placed:
            with contextlib.suppress(OSError):
                rmtree(install / n)
        for n in moved_old:
            with contextlib.suppress(OSError):
                os.replace(old_tmp / n, install / n)
        rmtree(new_tmp)
        rmtree(old_tmp)
        raise InstallError(f"swap failed: {e}") from None
    rmtree(new_tmp)
    rmtree(old_tmp)


def pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform.startswith("win"):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_exit(
    pid: int, timeout: float, alive: AliveFn = pid_alive, sleep: SleepFn = time.sleep, clock: ClockFn = time.monotonic
) -> bool:
    end = clock() + timeout
    while alive(pid):
        if clock() >= end:
            return False
        sleep(0.2)
    return True


def spawn(exe: str | Path, args: Sequence[object] = (), cwd: str | Path | None = None) -> int:
    kw: dict[str, Any] = {"cwd": str(cwd or Path(exe).parent), "close_fds": True}
    if sys.platform.startswith("win"):
        kw["creationflags"] = 0x00000008 | 0x00000200
    else:
        kw.update(
            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    return subprocess.Popen([str(exe), *(str(a) for a in args)], **kw).pid


def shell_open(exe: str | Path, args: Sequence[object] = (), cwd: str | Path | None = None) -> None:
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise OSError("no shell launch on this platform")
    startfile(
        str(exe), "open", arguments=subprocess.list2cmdline([str(a) for a in args]), cwd=str(cwd or Path(exe).parent)
    )


def message_box(text: str) -> None:
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return
    windll.user32.MessageBoxW(None, text, TITLE, 0x00000040)


def blocked_text(what: str) -> str:
    return f"{what} Windows blocked the automatic restart. Open MHFU Meter again."


def start(
    exe: str | Path,
    args: Sequence[object],
    spawn_fn: SpawnFn = spawn,
    shell_fn: ShellFn = shell_open,
    cwd: str | Path | None = None,
) -> int | None:
    try:
        return spawn_fn(exe, args) if cwd is None else spawn_fn(exe, args, cwd)
    except OSError as e:
        log(f"cannot start {Path(exe).name} directly (winerror {getattr(e, 'winerror', None)}): {e}")
    try:
        shell_fn(exe, args, cwd)
    except OSError as e:
        log(f"cannot start {Path(exe).name} through the shell either (winerror {getattr(e, 'winerror', None)}): {e}")
        return None
    log("started through the shell")
    return 0


def boot_start(d: Dirs, build: int, pid: int, alive: AliveFn = pid_alive) -> str:
    s = load_state(d)
    b = s["boot"]
    fails = 0
    if b.get("build") == build and not b.get("healthy") and not alive(b.get("pid")):
        fails = int(b.get("fails") or 0) + 1
    inst = s["installed"]
    if (
        fails >= ATTEMPTS
        and inst.get("build") == build
        and inst.get("prev_dir")
        and (Path(inst["prev_dir"]) / EXE).is_file()
    ):
        return "rollback"
    s["boot"] = {"build": build, "pid": pid, "healthy": False, "fails": fails, "t": time.time()}
    save_state(d, s)
    return "ok"


def boot_healthy(d: Dirs, pid: int) -> None:
    s = load_state(d)
    if s["boot"].get("pid") == pid and not s["boot"].get("healthy"):
        s["boot"]["healthy"] = True
        s["boot"]["fails"] = 0
        inst = s["installed"]
        announce = (
            inst.get("build") == s["boot"].get("build")
            and inst.get("prev_build") is not None
            and "rolled_back_from" not in inst
            and not inst.get("announced")
        )
        if announce:
            inst["announced"] = True
        save_state(d, s)
        if announce:
            log(f"updated to v{inst['build']}")


def is_healthy(d: Dirs, pid: int) -> bool:
    b = load_state(d)["boot"]
    return b.get("pid") == pid and bool(b.get("healthy"))


def write_plan(d: Dirs, plan: Plan) -> Path:
    d.updates.mkdir(parents=True, exist_ok=True)
    p = d.updates / "apply.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(plan, f)
    return p


def launch_apply(
    d: Dirs, plan: Plan, helper_exe: str | Path, spawn_fn: SpawnFn = spawn, shell_fn: ShellFn = shell_open
) -> int:
    p = write_plan(d, plan)
    pid = start(helper_exe, ["--apply-update", str(p)], spawn_fn, shell_fn, Path(helper_exe).parent)
    if pid is None:
        raise OSError("the update helper could not be started")
    return pid


def apply(
    plan: Plan,
    d: Dirs,
    *,
    spawn_fn: SpawnFn = spawn,
    alive: AliveFn = pid_alive,
    healthy: AliveFn | None = None,
    sleep: SleepFn = time.sleep,
    clock: ClockFn = time.monotonic,
    wait_old_s: float = WAIT_OLD_S,
    watch_s: float = WATCH_S,
    kill_fn: Callable[[int], object] | None = None,
    shell_fn: ShellFn = shell_open,
    notify_fn: NotifyFn = message_box,
) -> Outcome:
    healthy = healthy or (lambda pid: is_healthy(d, pid))
    install = Path(plan["install"])
    if plan.get("wait_pid") and not wait_exit(plan["wait_pid"], wait_old_s, alive, sleep, clock):
        log("the old meter did not exit; update cancelled")
        return "failed"
    args = list(plan.get("args") or [])
    exe = install / EXE
    new_build = plan.get("new_build")
    if new_build is not None:
        try:
            swap_in(install, plan["new_dir"])
        except (InstallError, OSError) as e:
            log(f"install of v{new_build} failed: {e}")
            if start(exe, args, spawn_fn, shell_fn) is None:
                notify_fn(blocked_text("MHFU Meter could not be updated."))
                return "blocked"
            return "failed"
        s = load_state(d)
        s["installed"] = {
            "build": new_build,
            "prev_build": plan.get("prev_build"),
            "prev_dir": plan.get("prev_dir"),
            "t": time.time(),
        }
        save_state(d, s)
        log(f"installed v{new_build:d}")
        for _ in range(ATTEMPTS):
            pid = start(exe, args, spawn_fn, shell_fn)
            if pid is None:
                s = load_state(d)
                s["boot"] = {}
                save_state(d, s)
                rmtree(Path(plan["new_dir"]).parent)
                notify_fn(blocked_text(f"MHFU Meter was updated to v{new_build:d}."))
                return "blocked"
            if pid == 0:
                log(f"v{new_build:d} started through the shell; not watched")
                rmtree(Path(plan["new_dir"]).parent)
                return "installed"
            if _watch(pid, healthy, alive, sleep, clock, watch_s, kill_fn or kill):
                rmtree(Path(plan["new_dir"]).parent)
                return "installed"
            log(f"v{new_build:d} exited during startup")
        bad = new_build
    else:
        bad = plan.get("bad_build")
    prev: Any = plan.get("prev_dir")
    if bad is not None:
        mark_bad(d, bad)
    try:
        swap_in(install, prev)
    except (InstallError, OSError, TypeError) as e:
        log(f"rollback failed: {e}")
        return "failed"
    s = load_state(d)
    s["installed"] = {"build": plan.get("prev_build"), "t": time.time(), "rolled_back_from": bad}
    s["boot"] = {}
    save_state(d, s)
    log(f"rolled back to v{plan.get('prev_build')}")
    if start(exe, args, spawn_fn, shell_fn) is None:
        notify_fn(blocked_text(f"MHFU Meter went back to v{plan.get('prev_build')}."))
    return "rolled_back"


def _watch(
    pid: int,
    healthy: AliveFn,
    alive: AliveFn,
    sleep: SleepFn,
    clock: ClockFn,
    watch_s: float,
    kill: Callable[[int], object],
) -> bool:
    end = clock() + watch_s
    while clock() < end:
        if healthy(pid):
            return True
        if not alive(pid):
            return healthy(pid)
        sleep(0.5)
    if healthy(pid):
        return True
    kill(pid)
    return False


def kill(pid: int) -> None:
    with contextlib.suppress(OSError):
        os.kill(pid, 9 if not sys.platform.startswith("win") else 15)


def helper_main(plan_path: str | Path, d: Dirs | None = None) -> int:
    d = d or Dirs()
    try:
        with open(plan_path, encoding="utf-8") as f:
            plan = json.load(f)
    except (OSError, ValueError) as e:
        log(f"bad plan: {e}")
        return 2
    if not isinstance(plan, dict) or not plan.get("install"):
        log("bad plan")
        return 2
    r = apply(plan, d, spawn_fn=spawn, alive=pid_alive, shell_fn=shell_open, notify_fn=message_box)
    with contextlib.suppress(OSError):
        os.unlink(plan_path)
    return 1 if r == "failed" else 0


def rollback_plan(d: Dirs, install: str | Path, args: Sequence[str] = ()) -> Plan:
    s = load_state(d)
    inst = s["installed"]
    return {
        "wait_pid": os.getpid(),
        "install": str(install),
        "new_build": None,
        "bad_build": inst.get("build"),
        "prev_dir": inst.get("prev_dir"),
        "prev_build": inst.get("prev_build"),
        "args": list(args),
    }
