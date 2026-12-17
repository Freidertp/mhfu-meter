#!/usr/bin/env python3
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mhfu_meter.linksynth import Plan, views_n
from mhfu_meter.ramsynth import synthesize


def main():
    ap = argparse.ArgumentParser(
        description="Write synthetic recordings of one multiplayer quest (2 to 4 consoles), as seen by each console, for a local live link test"
    )
    ap.add_argument("out")
    ap.add_argument("--duration", type=float, default=100.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--consoles", type=int, default=2, choices=(2, 3, 4))
    a = ap.parse_args()
    names = ("Hunter", "Partner", "Third", "Fourth")[: a.consoles]
    owners = [(0.0, "A"), (25.0, "B"), (55.0, "A"), (70.0, "B")]
    if a.consoles > 2:
        owners = [(0.0, "A"), (20.0, "B"), (40.0, "C"), (60.0, "A"), (75.0, "C")]
    plan = Plan(duration=a.duration, seed=a.seed, names=names, owners=owners)
    ss, per, _hits = views_n(plan)
    os.makedirs(a.out, exist_ok=True)
    for c, s in zip("ABCD", ss, strict=False):
        synthesize(s, os.path.join(a.out, c), source=f"linksynth {c}")
    lines = [f"{plan.names[i]} {per[i]}" for i in range(a.consoles)]
    with open(os.path.join(a.out, "expected.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote {} consoles to {}; expected exact damage:\n  {}".format(a.consoles, a.out, "\n  ".join(lines)))


if __name__ == "__main__":
    main()
