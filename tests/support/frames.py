import random

from mhfu_meter.ramrec import Frame


def rand_frames(n, seed=1):
    rnd = random.Random(seed)
    base = {
        a: bytes(rnd.randrange(256) for _ in range(sz))
        for a, sz in ((0x09000000, 4), (0x09000100, 0x220), (0x09000400, 40))
    }
    frames = []
    for i in range(n):
        ev = []
        if i == 0:
            ev += [("attach", "ok"), ("alive", True)]
        for a, v in list(base.items()):
            if rnd.random() < 0.3:
                v = bytearray(v)
                v[rnd.randrange(len(v))] ^= rnd.randrange(1, 256)
                base[a] = bytes(v)
            ev.append(("read", a, len(v), None if rnd.random() < 0.05 else base[a]))
        if i % 7 == 0:
            ev.append(("dump", 0x09000100, base[0x09000100]))
        if i == n - 1:
            ev.append(("close",))
        frames.append(Frame(1000.0 + i * 0.004, 1.8e9 + i * 0.004 + 0.000001, ev, [True] if i == 0 else []))
    return frames
