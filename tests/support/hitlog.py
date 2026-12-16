def hit(
    t,
    src="h0",
    m="A#1",
    dmg=100,
    mot=52,
    dt=1,
    crit=0,
    ko=0,
    pre=False,
    syn=False,
    est=False,
    part=1,
    sec=0,
    hpb=None,
    raw=None,
):
    return {
        "t": t,
        "src": src,
        "m": m,
        "part": part,
        "raw": dmg if raw is None else raw,
        "dmg": dmg,
        "mot": mot,
        "dt": dt,
        "crit": crit,
        "ko": ko,
        "pre": pre,
        "syn": syn,
        "est": est,
        "sec": sec,
        "hpb": hpb,
    }


def mon(name="Rathalos", species=1, max_hp=1000, large=True, first_t=None, death_t=None, rage=None, hp=None):
    return {
        "name": name,
        "species": species,
        "large": large,
        "max_hp": max_hp,
        "first_t": first_t,
        "death_t": death_t,
        "rage": rage or [],
        "hp": hp or [],
    }


def mk(hits=(), monsters=None, hunters=None, taken=(), faints=()):
    return {
        "v": 1,
        "hits": list(hits),
        "monsters": monsters if monsters is not None else {"A#1": mon()},
        "hunters": hunters or {},
        "taken": list(taken),
        "faints": list(faints),
    }


LAB = {
    "h0": {"label": "Hunter", "local": True, "kind": "player", "weapon": "hammer"},
    "h1": {"label": "Mel", "local": False, "kind": "player", "weapon": "lbg"},
    "poison": {"label": "Poison", "local": False, "kind": "poison", "weapon": None},
}
