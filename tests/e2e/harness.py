import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mhfu_meter import oracle
from mhfu_meter.config import Config
from mhfu_meter.model import Sample
from mhfu_meter.tracker import Tracker
from tests.support import capture_adapter


class Run:
    name = ""
    live_snapshot = None
    live_truth = None
    ended_snapshot = None
    record = None
    truth = None
    tracker = None
    extra = None


def capture_samples(path):
    if os.path.basename(path).startswith("hitlog"):
        return list(capture_adapter.samples(path))
    with open(path) as f:
        return [Sample.from_dict(json.loads(line)) for line in f if line.strip()]


def run_samples(samples, name=""):
    tr, o = Tracker(Config()), oracle.Oracle()
    last_q = max((i for i, s in enumerate(samples) if s.overlay == oracle.OVL_QUEST), default=len(samples) - 1)
    run = Run()
    run.name = name
    for i, s in enumerate(samples):
        tr.feed(s)
        o.observe_sample(s)
        if i == last_q:
            run.live_snapshot = json.loads(json.dumps(tr.snapshot()))
            run.live_truth = o.quests()[-1]
    if tr.q is not None:
        end = Sample(t=samples[-1].t + 1.0, overlay="lobby_task.ovl", wall=samples[-1].wall + 1.0)
        tr.feed(end)
        o.observe_sample(end)
    recs = tr.pop_finished()
    run.record = json.loads(json.dumps(recs[0]))
    run.ended_snapshot = json.loads(json.dumps(tr.snapshot()))
    run.truth = o.quests()[0]
    run.tracker = tr
    return run
