from __future__ import annotations

_TABLE: list[tuple[str, str, str | None]] = []
_TABLE.extend(
    (f"{kind} S Lv{lv}", f"{kind} {lv}", None)
    for kind in ("Normal", "Pierce", "Pellet", "Crag", "Clust")
    for lv in (1, 2, 3)
)
_TABLE.extend((f"{kind} S", kind, None) for kind in ("Flaming", "Water", "Thunder", "Freeze", "Dragon"))
_TABLE.extend((f"Recov S Lv{lv}", f"Recov {lv}", None) for lv in (1, 2))
_TABLE.extend(
    (f"{kind} S Lv{lv}", f"{kind} {lv}", status)
    for kind, status in (("Poison", "poison"), ("Para", "s4"), ("Sleep", "s2"))
    for lv in (1, 2)
)

KNOWN = len(_TABLE)


def name(a: int | None) -> str | None:
    if a is None:
        return None
    return _TABLE[a][0] if 0 <= a < KNOWN else f"Ammo #{a}"


def short(a: int | None) -> str | None:
    if a is None:
        return None
    return _TABLE[a][1] if 0 <= a < KNOWN else f"Ammo {a}"


def status(a: int | None) -> str | None:
    return _TABLE[a][2] if a is not None and 0 <= a < KNOWN else None


def plausible(a: int | None, slot: str) -> bool:
    if a is None:
        return False
    if a >= KNOWN:
        return True
    return status(a) == slot
