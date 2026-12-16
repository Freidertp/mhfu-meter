import os
import struct
import sys
import time
from pathlib import Path


def attach():
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                if "PPSSPP" in Path(f"/proc/{p}/comm").read_text():
                    for fd in os.listdir(f"/proc/{p}/fd"):
                        if "ppsspp_0.ram" in os.readlink(f"/proc/{p}/fd/{fd}"):
                            return os.open(f"/proc/{p}/fd/{fd}", os.O_RDONLY)
            except OSError:
                pass
    sys.exit("PPSSPP not running")


fd = attach()
OFF = 0x204000
N = 0x2000000
snap = lambda: os.pread(fd, N, OFF)


def u32s(b):
    return struct.unpack(f"<{len(b) // 4}I", b)


a = u32s(snap())
time.sleep(0.5)
b = u32s(snap())
time.sleep(0.5)
c = u32s(snap())
cand = [i for i in range(len(a)) if 10 <= b[i] - a[i] <= 40 and 10 <= c[i] - b[i] <= 40]
if not cand:
    sys.exit("no frame counter found")
idx = cand[:400]
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 10
rd = lambda: [struct.unpack("<I", os.pread(fd, 4, OFF + 4 * i))[0] for i in idx]
good = set(range(len(idx)))
t0 = time.monotonic()
prev, tp = rd(), t0
while time.monotonic() - t0 < secs:
    time.sleep(1)
    v, tn = rd(), time.monotonic()
    d = {k: (v[k] - prev[k]) / (tn - tp) for k in good}
    good = {k for k in good if 0 <= d[k] <= 90}
    r = sorted(d[k] for k in good) or [0]
    print(f"{tn - t0:5.1f}s  emulated fps ~ {r[len(r) // 2]:.1f}  ({len(good)} counters)", flush=True)
    prev, tp = v, tn
