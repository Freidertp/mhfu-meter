from __future__ import annotations

WEAPON_KEYS = ("gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "lbg", "hbg", "bow")
WEAPON_NAMES = {
    "gs": "Great Sword",
    "ls": "Long Sword",
    "sns": "Sword & Shield",
    "db": "Dual Blades",
    "hammer": "Hammer",
    "hh": "Hunting Horn",
    "lance": "Lance",
    "gl": "Gunlance",
    "lbg": "Light Bowgun",
    "hbg": "Heavy Bowgun",
    "bow": "Bow",
}
RAW_TO_KEY: dict = {
    0: "gs",
    1: "hbg",
    2: "hammer",
    3: "lance",
    4: "sns",
    5: "lbg",
    6: "db",
    7: "ls",
    8: "hh",
    9: "gl",
    10: "bow",
}


def decode(raw) -> str | None:
    try:
        return RAW_TO_KEY.get(raw)
    except TypeError:
        return None


def valid(key) -> bool:
    return isinstance(key, str) and key in WEAPON_NAMES
