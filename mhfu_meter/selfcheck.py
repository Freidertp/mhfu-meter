from __future__ import annotations

import dataclasses
import os
import signal
import sys
import threading
import time

from . import oracle, paths
from .config import load_config
from .engine import Engine, Poller
from .mem import make_memory
from .ramrec import RecordingMemory, SparseImage

STATE = str(paths.state_dir())
DEFAULT_LOG = os.path.join(STATE, "selfcheck.log")
DEFAULT_DATA = os.path.join(STATE, "selfcheck")
REPEAT_S = 10.0


class SelfCheck:
    def __init__(
        self,
        inner=None,
        interval=2.0,
        log_path=DEFAULT_LOG,
        data_dir=DEFAULT_DATA,
        out=print,
        cfg=None,
        time_fn=time.monotonic,
        wall_fn=time.time,
    ):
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
        self.seen = {}
        self.passed, self.bad, self.skipped = set(), set(), set()
        self.logged = 0
        self.summaries = []
        if log_path:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)

    def _emit(self, line):
        line = "{} {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), line)
        if self.log_path:
            try:
                with open(self.log_path, "a") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        self.out(line)

    def _report(self, res, phase, now):
        for m in res.mismatches:
            key = (m.where, m.id, m.detail.split(":")[0][:40])
            sig = (repr(m.expected), repr(m.actual))
            old = self.seen.get(key)
            if old is not None and (old[0] == sig or now - old[1] < REPEAT_S):
                continue
            self.seen[key] = (sig, now)
            self.logged += 1
            self._emit(
                "[quest %d %s] MISMATCH %s%s expected=%s actual=%s detail=%s"
                % (self.n_quest, phase, m.id, "" if m.where == "record" else f"({m.where})", sig[0], sig[1], m.detail)
            )
        self.passed |= set(res.passed)
        self.bad |= {("snapshot:" if m.where == "snapshot" else "") + m.id for m in res.mismatches}
        self.skipped |= set(res.skipped)

    def step(self):
        period = self.eng.step()
        t = self.rec.now()
        self.oracle.observe(self.view, t)
        inq = self.eng.tracker.q is not None
        if inq and not self.was:
            self.n_quest += 1
            self.seen, self.passed, self.bad, self.skipped = {}, set(), set(), set()
            self.next_check = t + self.interval
            self._emit("[quest %d] started" % self.n_quest)
        if inq and t >= self.next_check:
            self.next_check = t + self.interval
            self._check_live(t)
        if self.was and not inq:
            self._check_end(t)
        self.was = inq
        return period

    def _check_live(self, t):
        qs = self.oracle.quests()
        if not qs or qs[-1]["ended"]:
            return
        self._report(oracle.compare(qs[-1], None, self.eng.snapshot()), "live", t)

    def _check_end(self, t):
        qs = self.oracle.quests()
        recs = self.eng.session()
        if not qs or not qs[-1]["ended"] or not recs:
            self._emit("[quest %d] ended (nothing to compare)" % self.n_quest)
            return
        snap = self.eng.snapshot()
        ended = (
            snap
            if snap.get("status") == "ended" and (snap.get("quest") or {}).get("id") == recs[-1].get("id")
            else None
        )
        self._report(oracle.compare(qs[-1], recs[-1], ended), "end", t)
        line = "[quest %d] done: %d checks passed, %d skipped, %d mismatching (%s)" % (
            self.n_quest,
            len(self.passed - self.bad),
            len(self.skipped),
            len(self.bad),
            ", ".join(sorted(self.bad)) or "none",
        )
        self.summaries.append(line)
        self._emit(line)

    def finish(self):
        self.eng.finish()
        self.oracle.close()
        if self.was:
            self._check_end(self.rec.now())
            self.was = False
        self.rec.end()

    def run(self, stop):
        fast = 1.0 / self.eng.cfg.poll_hz
        nxt = time.monotonic()
        while not stop.is_set():
            period = self.step()
            nxt += period
            if period != fast and nxt < time.monotonic():
                nxt = time.monotonic()
            d = nxt - time.monotonic()
            if d > 0:
                stop.wait(d)
            elif d < -1.0:
                nxt = time.monotonic()


def main(interval=2.0, log=DEFAULT_LOG, record=False):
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
    print(
        "selfcheck: stopped; %d mismatches logged, cpu %.1f%% of one core over %.0f s"
        % (sc.logged, 100 * (time.process_time() - cpu0) / max(wall, 1e-9), wall)
    )
    return 0
