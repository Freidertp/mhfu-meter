from __future__ import annotations

import shutil
import tempfile
import weakref
from collections import deque
from dataclasses import dataclass

from .config import Config
from .engine import Engine, Poller
from .mem import MemoryBase
from .ramrec import SparseImage, open_recording


class ReplayMemory(MemoryBase):
    def __init__(self, rec_dir=None, frames=None, meta=None):
        if frames is not None:
            self.reader = None
            self.meta = dict(meta or {})
            self._it = iter(frames)
        else:
            self.reader = open_recording(rec_dir)
            self.meta = self.reader.meta
            self._it = self.reader.frames()
        self.fd = None
        self.image = SparseImage()
        self.exhausted = False
        self.frame_index = -1
        self._t = 0.0
        self._wall = 0.0
        self._reads = {}
        self._alive = deque()
        self._attach = deque()
        self._has_alive = False
        self._attached_ok = False
        self.stats = {"exact": 0, "fallback": 0, "misses": 0}

    def clock(self):
        fr = next(self._it, None)
        if fr is None:
            self.exhausted = True
            return self._t
        self.frame_index += 1
        self._t, self._wall = fr.t, fr.wall
        self._reads = {}
        self._alive = deque()
        self._attach = deque()
        img = self.image
        fds = iter(fr.attach_fd)
        for ev in fr.events:
            k = ev[0]
            if k == "read":
                self._reads.setdefault((ev[1], ev[2]), deque()).append(ev[3])
                if ev[3] is not None:
                    img.apply(ev[1], ev[3])
            elif k == "dump":
                img.apply(ev[1], ev[2])
            elif k == "attach":
                self._attach.append((ev[1], next(fds, ev[1] == "ok")))
            elif k == "alive":
                self._alive.append(ev[1])
        return self._t

    def wall_clock(self):
        return self._wall

    def now(self):
        return self._t

    def attach(self):
        if self._attach:
            res, fd_open = self._attach.popleft()
        else:
            res = "ok" if self._attached_ok else "no_emulator"
            fd_open = res == "ok"
        if res == "ok":
            self._attached_ok = True
        self.fd = 0 if fd_open else None
        return res

    def alive(self):
        if self._alive:
            return self._alive.popleft()
        return not self.exhausted

    def close(self):
        self.fd = None

    def read(self, addr, n):
        q = self._reads.get((addr, n))
        if q:
            self.stats["exact"] += 1
            return q.popleft()
        b = self.image.read(addr, n)
        self.stats["fallback" if b is not None else "misses"] += 1
        return b


@dataclass
class ReplayResult:
    engine: Engine
    records: list
    snapshots: list
    final_snapshot: dict
    frames: int
    mem: ReplayMemory


def replay(rec_dir, cfg=None, data_dir=None, on_frame=None, snapshot_every_s=None, frames=None):
    tmp = None
    if data_dir is None:
        tmp = data_dir = tempfile.mkdtemp(prefix="mhfu-replay-")
    cfg = cfg or Config()
    cfg.data_dir = data_dir
    rm = ReplayMemory(rec_dir, frames=frames)
    eng = Engine(cfg, poller=Poller(mem=rm, clock=rm.clock, wall_clock=rm.wall_clock), clock=rm.now)
    snaps = []
    last_snap_t = None
    was_quest = False
    frames = 0
    while True:
        eng.step()
        if rm.exhausted:
            break
        frames += 1
        t = rm.now()
        if on_frame is not None:
            on_frame(rm.image, t, eng)
        if snapshot_every_s is not None:
            in_quest = eng.tracker.q is not None
            if in_quest and (last_snap_t is None or t - last_snap_t >= snapshot_every_s):
                snaps.append((t, eng.snapshot()))
                last_snap_t = t
            elif was_quest and not in_quest:
                snaps.append((t, eng.snapshot()))
            was_quest = in_quest
    eng.finish()
    final = eng.snapshot()
    snaps.append((rm.now(), final))
    res = ReplayResult(engine=eng, records=eng.session(), snapshots=snaps, final_snapshot=final, frames=frames, mem=rm)
    if tmp is not None:
        weakref.finalize(res, shutil.rmtree, tmp, True)
    return res
