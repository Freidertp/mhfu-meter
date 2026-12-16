from __future__ import annotations

_TABLE = []
for _lv in (1, 2, 3):
    _TABLE.append(("Normal S Lv%d" % _lv, "Normal %d" % _lv, None))
for _lv in (1, 2, 3):
    _TABLE.append(("Pierce S Lv%d" % _lv, "Pierce %d" % _lv, None))
for _lv in (1, 2, 3):
    _TABLE.append(("Pellet S Lv%d" % _lv, "Pellet %d" % _lv, None))
for _lv in (1, 2, 3):
    _TABLE.append(("Crag S Lv%d" % _lv, "Crag %d" % _lv, None))
for _lv in (1, 2, 3):
    _TABLE.append(("Clust S Lv%d" % _lv, "Clust %d" % _lv, None))
for _n in ("Flaming", "Water", "Thunder", "Freeze", "Dragon"):
    _TABLE.append((f"{_n} S", _n, None))
for _lv in (1, 2):
    _TABLE.append(("Recov S Lv%d" % _lv, "Recov %d" % _lv, None))
for _n, _st in (("Poison", "poison"), ("Para", "s4"), ("Sleep", "s2")):
    for _lv in (1, 2):
        _TABLE.append(("%s S Lv%d" % (_n, _lv), "%s %d" % (_n, _lv), _st))

KNOWN = len(_TABLE)


def name(a):
    if a is None:
        return None
    return _TABLE[a][0] if 0 <= a < KNOWN else "Ammo #%d" % a


def short(a):
    if a is None:
        return None
    return _TABLE[a][1] if 0 <= a < KNOWN else "Ammo %d" % a


def status(a):
    return _TABLE[a][2] if a is not None and 0 <= a < KNOWN else None


def plausible(a, slot):
    if a is None:
        return False
    if a >= KNOWN:
        return True
    return status(a) == slot
