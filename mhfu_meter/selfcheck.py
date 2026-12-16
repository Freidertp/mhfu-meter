from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import sys
import threading
import time
from typing import TYPE_CHECKING, Any

from . import oracle, paths
from .config import Config, load_config
from .engine import Engine, Poller
from .mem import MemoryBackend, make_memory
from .ramrec import RecordingMemory, SparseImage

if TYPE_CHECKING:
    from collections.abc import Callable

STATE = str(paths.state_dir())
DEFAULT_LOG = os.path.join(STATE, "selfcheck.log")
DEFAULT_DATA = os.path.join(STATE, "selfcheck")
REPEAT_S = 10.0


class SelfCheck:
    def __init__(
        self,
        inner: MemoryBackend | None = None,
        interval: float = 2.0,
        log_path: str = DEFAULT_LOG,
        data_dir: str = DEFAULT_DATA,
        out: Callable[[str], object] = print,
        cfg: Config | None = None,
        time_fn: Callable[[], float] = time.monotonic,
        wall_fn: Callable[[], float] = time.time,
    ) -> None:
        self.inner = inner if inner is not None else make_memory()
        self.interval, self.log_path, self.out = interval, log_path, out
        self.shadow = SparseImage()
        self.rec = RecordingMemory(
            self.inner, None, image=self.shadow, dump_every_s=0, time_fn=time_fn, wall_fn=wall_fn
        )
        cfg = dataclasses.replace(cfg or load_config(), data_dir=data_dir)
        self.eng = Engine(
            cfg, poller=Poller(self.rec, clock=self.rec.clock, wall_clock=self.rec.wall_clock), clock=self.rec.now
        )
        self.oracle = oracle.Oracle()
        self.view = oracle.MixedImage(self.shadow, self.inner)
        self.was = False
        self.n_quest = 0
        self.next_check = 0.0
        self.seen: dict[tuple[str, str, str], tuple[tuple[str, str], float]] = {}
        self.passed: set[str] = set()
        self.bad: set[str] = set()
        self.skipped: set[str] = set()
        self.logged = 0
        self.summaries: list[str] = []
        if log_path:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)

    def _emit(self, line: str) -> None:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}"
        if self.log_path:
            with contextlib.suppress(OSError), open(self.log_path, "a") as f:
                f.write(line + "\n")
        self.out(line)

    def _report(self, res: Any, phase: str, now: float) -> None:
        for m in res.mismatches:
            key = (m.where, m.id, m.detail.split(":")[0][:40])
            sig = (repr(m.expected), repr(m.actual))
            old = self.seen.get(key)
            if old is not None and (old[0] == sig or now - old[1] < REPEAT_S):
                continue
            self.seen[key] = (sig, now)
            self.logged += 1
            where = "" if m.where == "record" else f"({m.where})"
            self._emit(
                f"[quest {self.n_quest} {phase}] MISMATCH {m.id}{where}"
                f" expected={sig[0]} actual={sig[1]} detail={m.detail}"
            )
        self.passed |= set(res.passed)
        self.bad |= {("snapshot:" if m.where == "snapshot" else "") + m.id for m in res.mismatches}
        self.skipped |= set(res.skipped)

    def step(self) -> float:
        period = self.eng.step()
        t = self.rec.now()
        self.oracle.observe(self.view, t)
        inq = self.eng.tracker.q is not None
        if inq and not self.was:
            self.n_quest += 1
            self.seen, self.passed, self.bad, self.skipped = {}, set(), set(), set()
            self.next_check = t + self.interval
            self._emit(f"[quest {self.n_quest}] started")
        if inq and t >= self.next_check:
            self.next_check = t + self.interval
            self._check_live(t)
        if self.was and not inq:
            self._check_end(t)
        self.was = inq
        return period

    def _check_live(self, t: float) -> None:
        qs = self.oracle.quests()
        if not qs or qs[-1]["ended"]:
            return
        self._report(oracle.compare(qs[-1], None, self.eng.snapshot()), "live", t)

    def _check_end(self, t: float) -> None:
        qs = self.oracle.quests()
        recs = self.eng.session()
        if not qs or not qs[-1]["ended"] or not recs:
            self._emit(f"[quest {self.n_quest}] ended (nothing to compare)")
            return
        snap = self.eng.snapshot()
        ended = (
            snap
            if snap.get("status") == "ended" and (snap.get("quest") or {}).get("id") == recs[-1].get("id")
            else None
        )
        self._report(oracle.compare(qs[-1], recs[-1], ended), "end", t)
        line = (
            f"[quest {self.n_quest}] done: {len(self.passed - self.bad)} checks passed,"
            f" {len(self.skipped)} skipped, {len(self.bad)} mismatching ({', '.join(sorted(self.bad)) or 'none'})"
        )
        self.summaries.append(line)
        self._emit(line)

    def finish(self) -> None:
        self.eng.finish()
        self.oracle.close()
        if self.was:
            self._check_end(self.rec.now())
            self.was = False
        self.rec.end()

    def run(self, stop: threading.Event) -> None:
        fast = 1.0 / self.eng.cfg.poll_hz
        nxt = time.monotonic()
        while not stop.is_set():
            period = self.step()
            nxt += period
            if period != fast and nxt < time.monotonic():
                nxt = time.monotonic()
            slack = nxt - time.monotonic()
            if slack > 0:
                stop.wait(slack)
            elif slack < -1.0:
                nxt = time.monotonic()


def main(interval: float = 2.0, log: str = DEFAULT_LOG, record: bool = False) -> int:
    if record:
        print("selfcheck: --record is not supported here; run tools/record_ram.py next to it", file=sys.stderr)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    sc = SelfCheck(interval=interval, log_path=log)
    cpu0, wall0 = time.process_time(), time.monotonic()
    print(f"selfcheck: read-only, log {log}, history untouched (data dir {DEFAULT_DATA})")
    try:
        sc.run(stop)
    finally:
        sc.finish()
    wall = time.monotonic() - wall0
    cpu_pct = 100 * (time.process_time() - cpu0) / max(wall, 1e-9)
    print(f"selfcheck: stopped; {sc.logged} mismatches logged, cpu {cpu_pct:.1f}% of one core over {wall:.0f} s")
    return 0
