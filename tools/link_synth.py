#!/usr/bin/env python3
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mhfu_meter.linksynth import Plan, views
from mhfu_meter.ramsynth import synthesize


def main():
    ap = argparse.ArgumentParser(
        description="Write two synthetic recordings of one 2-player quest, as seen by each console, for a local two-meter live link test"
    )
    ap.add_argument("out")
    ap.add_argument("--duration", type=float, default=100.0)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    plan = Plan(duration=a.duration, seed=a.seed)
    sa, sb, per, _hits = views(plan)
    os.makedirs(a.out, exist_ok=True)
    synthesize(sa, os.path.join(a.out, "A"), source="linksynth A")
    synthesize(sb, os.path.join(a.out, "B"), source="linksynth B")
    lines = ["%s %d" % (plan.names[i], per[i]) for i in range(2)]
    with open(os.path.join(a.out, "expected.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote {}/A and {}/B; expected exact damage:\n  {}".format(a.out, a.out, "\n  ".join(lines)))


if __name__ == "__main__":
    main()
