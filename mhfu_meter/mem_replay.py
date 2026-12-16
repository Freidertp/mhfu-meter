from __future__ import annotations

import shutil
import tempfile
import weakref
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from .config import Config
from .engine import Engine, Poller
from .mem import MemoryBase
from .ramrec import Event, Frame, RecordingReader, SparseImage, open_recording


class ReplayMemory(MemoryBase):
    def __init__(
        self,
        rec_dir: str | None = None,
        frames: Iterable[Frame] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        self.reader: RecordingReader | None
        self.meta: dict[str, Any]
        self._it: Iterator[Frame]
        if frames is not None:
            self.reader = None
            self.meta = dict(meta or {})
            self._it = iter(frames)
        else:
            assert rec_dir is not None
            self.reader = open_recording(rec_dir)
            self.meta = self.reader.meta
            self._it = self.reader.frames()
        self.fd: int | None = None
        self.image = SparseImage()
        self.exhausted = False
        self.frame_index = -1
        self._t = 0.0
        self._wall = 0.0
        self._reads: dict[tuple[int, int], deque[bytes | None]] = {}
        self._alive: deque[bool] = deque()
        self._attach: deque[tuple[str, bool]] = deque()
        self._attached_ok = False
        self.stats = {"exact": 0, "fallback": 0, "misses": 0}

    def clock(self) -> float:
        fr = next(self._it, None)
        if fr is None:
            self.exhausted = True
            return self._t
        self.frame_index += 1
        self._t, self._wall = fr.t, fr.wall
        self._reads = {}
        self._alive = deque()
        self._attach = deque()
        fds = iter(fr.attach_fd)
        for ev in fr.events:
            self._apply_event(ev, fds)
        return self._t

    def _apply_event(self, ev: Event, fds: Iterator[bool]) -> None:
        if ev[0] == "read":
            self._reads.setdefault((ev[1], ev[2]), deque()).append(ev[3])
            if ev[3] is not None:
                self.image.apply(ev[1], ev[3])
        elif ev[0] == "dump":
            self.image.apply(ev[1], ev[2])
        elif ev[0] == "attach":
            self._attach.append((ev[1], next(fds, ev[1] == "ok")))
        elif ev[0] == "alive":
            self._alive.append(ev[1])

    def wall_clock(self) -> float:
        return self._wall

    def now(self) -> float:
        return self._t

    def attach(self) -> str:
        if self._attach:
            res, fd_open = self._attach.popleft()
        else:
            res = "ok" if self._attached_ok else "no_emulator"
            fd_open = res == "ok"
        if res == "ok":
            self._attached_ok = True
        self.fd = 0 if fd_open else None
        return res

    def alive(self) -> bool:
        if self._alive:
            return self._alive.popleft()
        return not self.exhausted

    def close(self) -> None:
        self.fd = None

    def read(self, addr: int, n: int) -> bytes | None:
        queued = self._reads.get((addr, n))
        if queued:
            self.stats["exact"] += 1
            return queued.popleft()
        data = self.image.read(addr, n)
        self.stats["fallback" if data is not None else "misses"] += 1
        return data


@dataclass
class ReplayResult:
    engine: Engine
    records: list[dict[str, Any]]
    snapshots: list[tuple[float, dict[str, Any]]]
    final_snapshot: dict[str, Any]
    frames: int
    mem: ReplayMemory


def replay(
    rec_dir: str | None,
    cfg: Config | None = None,
    data_dir: str | None = None,
    on_frame: Callable[[SparseImage, float, Engine], None] | None = None,
    snapshot_every_s: float | None = None,
    frames: Iterable[Frame] | None = None,
) -> ReplayResult:
    tmp = None
    if data_dir is None:
        tmp = data_dir = tempfile.mkdtemp(prefix="mhfu-replay-")
    cfg = cfg or Config()
    cfg.data_dir = data_dir
    replay_mem = ReplayMemory(rec_dir, frames=frames)
    engine = Engine(
        cfg,
        poller=Poller(mem=replay_mem, clock=replay_mem.clock, wall_clock=replay_mem.wall_clock),
        clock=replay_mem.now,
    )
    snapshots: list[tuple[float, dict[str, Any]]] = []
    last_snap_t: float | None = None
    was_quest = False
    frame_count = 0
    while True:
        engine.step()
        if replay_mem.exhausted:
            break
        frame_count += 1
        t = replay_mem.now()
        if on_frame is not None:
            on_frame(replay_mem.image, t, engine)
        if snapshot_every_s is not None:
            in_quest = engine.tracker.q is not None
            if in_quest and (last_snap_t is None or t - last_snap_t >= snapshot_every_s):
                snapshots.append((t, engine.snapshot()))
                last_snap_t = t
            elif was_quest and not in_quest:
                snapshots.append((t, engine.snapshot()))
            was_quest = in_quest
    engine.finish()
    final = engine.snapshot()
    snapshots.append((replay_mem.now(), final))
    result = ReplayResult(
        engine=engine,
        records=engine.session(),
        snapshots=snapshots,
        final_snapshot=final,
        frames=frame_count,
        mem=replay_mem,
    )
    if tmp is not None:
        weakref.finalize(result, shutil.rmtree, tmp, True)
    return result
