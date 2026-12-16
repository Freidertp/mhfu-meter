import json

from mhfu_meter.model import HunterS, MonsterS, NodeS, Sample

VT = 0x089BB3CC


def _node(info):
    b = bytes.fromhex(info["b1e_30"])
    cls, hidx, _ = info["own_cls_hidx"]
    return NodeS(
        owner_ptr=int(info["own"], 16),
        owner_class=cls,
        owner_hunter_index=hidx or 0,
        motion=b[0],
        dtype=b[1],
        crit_bits=b[13],
        ko=b[18],
    )


def samples(path, faint_reward=True):
    with open(path, encoding="utf-8") as fh:
        yield from _samples(fh, faint_reward)


def _samples(lines, faint_reward):
    overlay = ""
    game_t = None
    hptrs = []
    hun = {}
    mons = {}
    lastinfo = {}
    faint_t = None
    for line in lines:
        e = json.loads(line)
        t = e["t"] / 1000.0
        ev = e["ev"]
        if ev == "ovl":
            overlay = e["name"]
            game_t = t if overlay == "game_task.ovl" else None
            mons.clear()
        elif ev == "hunters":
            hptrs = [(int(p, 16), h) for p, h in zip(e["ptrs"], e["hidx"]) if int(p, 16)]
        elif ev == "hun":
            hun.setdefault(e["i"], {}).update(hp=e["d"]["hp"], st=e["d"]["st"][0])
            if e["d"]["hp"] <= 0 and faint_t is None:
                faint_t = t
        elif ev == "mon":
            m = mons.setdefault(e["p"], {})
            m.update(e["ch"])
            m["sp"] = e["sp"]
            if "nodeinfo" in e:
                lastinfo[e["p"]] = _node(e["nodeinfo"])
            if not m.get("node"):
                lastinfo.pop(e["p"], None)
        else:
            continue
        in_quest = overlay == "game_task.ovl"
        timer = int(90000 - 30 * (t - game_t)) if in_quest else 0
        reward = 2700 if not (faint_reward and faint_t is not None and t >= faint_t) else 1800
        hunters = []
        for slot, (ptr, idx) in enumerate(hptrs):
            h = hun.get(slot, {})
            hunters.append(HunterS(index=idx, ptr=ptr, vtable=VT, hp=h.get("hp", 100), state=h.get("st", 0)))
        ms = []
        if in_quest:
            for p, m in mons.items():
                if "max" not in m or "hp" not in m:
                    continue
                ms.append(
                    MonsterS(
                        ptr=int(p, 16),
                        species=m["sp"],
                        hp=m["hp"],
                        max_hp=m["max"],
                        defmult=0.95,
                        pending=list(m["pend"]),
                        hit_flag=m["hit"],
                        acc=[a & 0xFFFF for a in m["acc"]],
                        node=lastinfo.get(p) if m.get("node") else None,
                    )
                )
        yield Sample(
            t=t,
            overlay=overlay,
            timer=timer,
            reward=reward,
            local=0,
            hunters=hunters if in_quest else [],
            monsters=ms,
            wall=1_800_000_000 + t,
        )
