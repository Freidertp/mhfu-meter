import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mhfu_meter import names
from mhfu_meter.engine import Poller
from mhfu_meter.mem import PSPMemory

out = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "captures", "zones")
os.makedirs(out, exist_ok=True)
p = Poller()
m = PSPMemory()
m.attach()
seen = {}
last = None
t0 = time.time()


def snap(tag):
    data = bytearray()
    for a in range(0x08000000, 0x0A000000, 0x100000):
        data += m.read(a, 0x100000)
    fn = f"{out}/{tag}.bin"
    Path(fn).write_bytes(data)
    return fn


while True:
    s = p.poll()
    if s is None or not getattr(s, "hunters", None):
        time.sleep(0.5)
        continue
    me = [h for h in s.hunters if h.name][:1]
    boss = [(names.species_name(x.species), x.section, x.hp) for x in s.monsters if names.is_large(x.species)]
    cur = (me[0].section if me else None, tuple(b[1] for b in boss))
    if cur != last:
        last = cur
        line = f"{time.time() - t0:7.1f}s  you={cur[0]}  boss={boss}"
        if me and seen.get(cur[0], 0) < 2:
            time.sleep(1.5)
            seen[cur[0]] = seen.get(cur[0], 0) + 1
            line += "  snap=" + os.path.basename(snap(f"sec{cur[0]}_{int(time.time())}"))
        print(line, flush=True)
    time.sleep(0.25)
