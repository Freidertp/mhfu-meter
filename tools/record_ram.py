#!/usr/bin/env python3
import argparse
import dataclasses
import os
import signal
import sys
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from mhfu_meter import addrs
from mhfu_meter.config import load_config
from mhfu_meter.engine import Engine, Poller
from mhfu_meter.mem import PSPMemory
from mhfu_meter.ramrec import RecordingMemory, RecordingWriter, default_meta

CANDIDATE_S = 5.0
TAIL_S = 10.0


class Segment:
    def __init__(self, cfg, inner, meta, dump_every, out):
        self.t0 = time.monotonic()
        self.inner = inner
        inner.close()
        self.writer = RecordingWriter(None, meta)
        self.rec = RecordingMemory(inner, self.writer, dump_every_s=dump_every)
        self.cfg = dataclasses.replace(cfg, data_dir=os.path.join(out, ".candidate"))
        self.eng = Engine(
            self.cfg, poller=Poller(self.rec, clock=self.rec.clock, wall_clock=self.rec.wall_clock), clock=self.rec.now
        )
        self.dir = None
        self.last_quest = None

    @property
    def poller(self):
        return self.eng.poller

    def commit(self, out):
        base = os.path.join(out, datetime.now().strftime("%Y%m%d-%H%M%S"))
        d, n = base, 1
        while os.path.exists(d):
            n += 1
            d = f"{base}-{n}"
        self.dir = d
        self.eng.store.dir = os.path.join(d, "live", "quests")
        self.writer.commit(d)

    def finish(self, why):
        self.eng.finish()
        self.rec.end()
        if self.dir is None:
            return None
        recs = self.eng.session()
        rec = recs[-1] if recs else None
        summary = {"stopped": why, "quests_saved": len(recs)}
        if rec:
            summary.update(
                outcome=rec.get("outcome"),
                targets=rec.get("targets"),
                target_species=rec.get("target_species"),
                quest_id=rec.get("id"),
                quest_duration_s=rec.get("duration_s"),
                players=len(rec.get("players", [])),
                total_damage=rec.get("total_damage"),
            )
        self.writer.close(summary)
        dur = (self.writer.last_t - self.writer.first_t) if self.writer.frames else 0.0
        return (
            f"{os.path.basename(self.dir)}: {self.writer.frames} frames, {dur:.0f} s, "
            f"{self.writer.bytes / 1e6:.2f} MB, {summary.get('outcome') or 'no result'}"
            + (f", {', '.join(summary['targets'])}" if summary.get("targets") else "")
            + f" ({why})"
        )


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record the RAM bytes the meter reads (read-only).")
    ap.add_argument("--out", default=os.path.join(ROOT, "recordings"))
    ap.add_argument("--once", action="store_true", help="stop after one recording")
    ap.add_argument("--max-min", type=float, default=90, help="longest recording in minutes")
    ap.add_argument("--dump-every", type=float, default=0.5, help="seconds between structure dumps (0 = off)")
    ap.add_argument("--poll-hz", type=int, default=None, help="quest poll rate (default: the meter's config)")
    args = ap.parse_args(argv)

    cfg = load_config()
    if args.poll_hz:
        cfg.poll_hz = args.poll_hz
    out = os.path.abspath(args.out)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    inner = PSPMemory()
    meta = default_meta(poll_hz=cfg.poll_hz, source="live", recorder=dict(vars(args).items()))
    cpu0, wall0 = time.process_time(), time.monotonic()
    seg = Segment(cfg, inner, meta, args.dump_every, out)
    nxt = time.monotonic()
    done = False
    while not stop.is_set() and not done:
        period = seg.eng.step()
        now = time.monotonic()
        p = seg.poller
        in_quest = p.overlay == addrs.OVERLAY_QUEST and p.status == "ok"
        if seg.dir is None:
            if in_quest:
                seg.commit(out)
                seg.last_quest = now
                print(f"recording to {seg.dir}", flush=True)
            elif now - seg.t0 >= CANDIDATE_S:
                seg.finish("discarded")
                seg = Segment(cfg, inner, meta, args.dump_every, out)
        else:
            if in_quest:
                seg.last_quest = now
            why = None
            if p.status != "ok":
                why = "emulator gone"
            elif now - seg.last_quest >= TAIL_S:
                why = "quest over"
            elif now - seg.t0 >= args.max_min * 60:
                why = "max length"
            if why:
                print(seg.finish(why), flush=True)
                if args.once:
                    done = True
                else:
                    seg = Segment(cfg, inner, meta, args.dump_every, out)
        nxt += period
        if nxt < time.monotonic():
            nxt = time.monotonic()
        stop.wait(max(0.0, nxt - time.monotonic()))
    if not done:
        line = seg.finish("interrupted" if seg.dir else "discarded")
        if line:
            print(line, flush=True)
    wall = time.monotonic() - wall0
    cpu = time.process_time() - cpu0
    print(f"exit: {wall:.1f} s, cpu {100 * cpu / max(wall, 1e-9):.2f} %", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
