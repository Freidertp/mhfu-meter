import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mhfu_meter import names, oracle
from mhfu_meter.ramrec import RecordingReader, SparseImage

rec = sys.argv[1]
img, last, t0, lc = SparseImage(), {}, None, {}
step = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
nxt = 0


def sec(p):
    b = img.read(p + 0x29A, 2)
    return struct.unpack("<H", b)[0] if b else None


def show(t, k, v):
    if last.get(k) != v:
        last[k] = v
        print(f"{int(t // 60):02d}:{t % 60:05.2f}  {k:28s} {v}")


for fr in RecordingReader(rec).frames():
    for ev in fr.events:
        if ev[0] == "read" and ev[3] is not None:
            img.apply(ev[1], ev[3])
        elif ev[0] == "dump":
            img.apply(ev[1], ev[2])
    if fr.t < nxt:
        continue
    nxt = fr.t + step
    f = oracle.decode_raw(img, lc)
    if t0 is None:
        t0 = fr.t
    t = fr.t - t0
    show(t, "overlay", f.get("overlay"))
    if f.get("timer") is not None:
        show(t, "quest state", (f["qs0"], f["qs6"]))
    for m in f.get("monsters") or []:
        if not names.is_large(m["species"]):
            continue
        n = names.species_name(m["species"])
        show(t, f"{n} area", sec(m["ptr"]))
        show(t, f"{n} hp", f"{m['hp']}/{m['max_hp']}" if m["hp"] <= 0 or m["hp"] % 50 < 25 else last.get(f"{n} hp"))
        show(t, f"{n} rage", m["rage"])
        show(t, f"{n} sflags", m["sflags"])
        show(t, f"{n} broken", m["broken"])
        show(t, f"{n} target", m["target"])
        show(t, f"{n} cap", m["cap"])
        show(t, f"{n} status", m["status"])
        show(t, f"{n} parts dur", [p[1] for p in m["parts"]] if m["parts"] else None)
    for h in f.get("hunters") or []:
        who = h["name"] or f"felyne{h['index']}"
        show(t, f"{who} state", h["state"])
        show(t, f"{who} hp<=0", h["hp"] <= 0)
