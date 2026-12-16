from __future__ import annotations

from typing import Any

GUNNERS = frozenset({"lbg", "hbg", "bow"})
_IMPACT = frozenset({"hammer", "hh"})

TABLE: dict[str, dict[Any, str]] = {
    "gs": {
        48: "Overhead Slash / Draw Attack",
        36: "Side Slash",
        46: "Upswing",
        65: "Charged Slash Lv1",
        80: "Charged Slash Lv2",
        110: "Charged Slash Lv3",
    },
    "ls": {
        33: "Vertical Slash / Draw Attack",
        28: "Vertical Slash 2 / Downward Slash",
        20: "Thrust",
        30: "Sweeping Slash",
        23: "Rising Slash",
        16: "Spirit Slash (empty gauge)",
        35: "Spirit Combo 1",
        36: "Spirit Combo 2",
        18: "Spirit Combo 3",
        40: "Spirit Combo Finisher",
    },
    "sns": {
        14: "Combo Slash 1 / Guard Slash 2",
        12: "Combo Slash 2 / 4",
        8: "Combo Slash 3",
        27: "Round Slash",
        18: "Jumping Slash / Draw Attack",
        15: "Rolling Slash / Guard Slash",
    },
    "db": {
        18: "Combo Slash",
        19: "Rolling Slash",
        15: "Spinning Slash",
        11: "Lunging Slash / Draw Attack",
        12: "Combo / Lunging Slash / Draw Attack",
        10: "Combo / Spinning Slash",
        6: "Combo / Spinning Slash",
        8: "Demon Dance / Combo / Spin",
        13: "Demon Combo / Demon Spin",
        14: "Demon Lunging Slash",
        16: "Demon Combo / Demon Lunge",
        20: "Demon Spin / Demon Dance end",
        24: "Demon Combo",
        25: "Demon Rolling Slash",
        33: "Demon Dance (opener)",
        40: "Demon Dance (finisher)",
    },
    "hammer": {
        52: "Overhead Smash",
        20: "Smash 2 / Draw / Spin / Superpound 1st",
        100: "Upswing (combo finisher)",
        15: "Side Swing",
        10: "Spin (each turn)",
        40: "Spin Finisher",
        45: "Charge Lv1 / Lv2 1st",
        35: "Charge Lv2 2nd hit",
        76: "Superpound",
    },
    "hh": {
        27: "Swing / Draw Attack",
        12: "Poke",
        15: "Overhead Smash (1st hit)",
        48: "Overhead Smash",
        26: "Recital Start / End",
        38: "Recital Note 1",
        43: "Recital Note 2",
        41: "Recital Note 3",
    },
    "lance": {
        23: "Mid Thrust",
        28: "High Thrust / Draw Attack",
        30: "Thrust 3 (combo end)",
        20: "Charge / Guard Thrust",
        40: "Charge Finisher",
    },
    "gl": {
        26: "Thrust",
        30: "Thrust 3 / Upswing",
        18: "Rising Thrust",
        34: "Lunging Thrust / Draw Attack",
    },
}

NO_POWER = "Item / other (no power)"


def _lookup(weapon: str | None, motion: int, dtype: Any) -> str | None:
    t = TABLE.get(weapon) if weapon else None
    if not t:
        return None
    if dtype is not None:
        n = t.get((motion, dtype))
        if n:
            return n
    return t.get(motion)


def _mot(motion: Any) -> int:
    try:
        return int(motion)
    except (TypeError, ValueError):
        return 0


def is_known(weapon: str | None, motion: Any, dtype: Any = None) -> bool:
    m = _mot(motion)
    return m == 0 or _lookup(weapon, m, dtype) is not None


def attack_name(weapon: str | None, motion: Any, dtype: Any = None) -> str:
    m = _mot(motion)
    if m == 0:
        return NO_POWER
    n = _lookup(weapon, m, dtype)
    if n:
        return n
    return f"Shot (power {m})" if weapon in GUNNERS else f"Unknown attack (power {m})"


def damage_kind(weapon: str) -> str | None:
    if weapon in _IMPACT:
        return "Impact"
    if weapon in GUNNERS:
        return "Shot"
    if weapon in ("gs", "ls", "sns", "db", "lance", "gl"):
        return "Cut"
    return None
