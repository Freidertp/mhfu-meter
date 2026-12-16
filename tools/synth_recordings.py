#!/usr/bin/env python3
import argparse
import glob
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from mhfu_meter.model import Sample
from mhfu_meter.ramsynth import synthesize
from tests.support.capture_adapter import samples as hitlog_samples


def load(path):
    if os.path.basename(path).startswith("hitlog"):
        return list(hitlog_samples(path))
    with open(path) as f:
        return [Sample.from_dict(json.loads(line)) for line in f if line.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Write synthetic raw recordings of every capture in captures/ (one directory per capture)"
    )
    ap.add_argument("--out", default=os.path.join(ROOT, "recordings", "synthetic"))
    args = ap.parse_args(argv)
    for path in sorted(glob.glob(os.path.join(ROOT, "captures", "*.jsonl"))):
        name = os.path.basename(path)[: -len(".jsonl")]
        d = os.path.join(args.out, name)
        shutil.rmtree(d, ignore_errors=True)
        out = synthesize(load(path), d, source=os.path.relpath(path, ROOT))
        size = os.path.getsize(os.path.join(d, "frames.bin.gz"))
        print(f"{name}: {len(out)} frames, {size / 1e3:.1f} kB -> {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
