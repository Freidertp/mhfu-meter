from __future__ import annotations

from typing import Any

_SNOWY_MOUNTAINS = {
    92: "Area 4",
    93: "Area 5",
    94: "Area 3",
    95: "Area 2",
    96: "Area 7",
    97: "Area 8",
    98: "Camp",
    99: "Area 1",
    100: "Area 6",
}
_FOREST_AND_HILLS = {26: "Area 6"}
_JUNGLE = {1: "Camp", 2: "Area 1", 4: "Area 3", 19: "Area 9"}

_DESERT = {140: "Camp", 141: "Area 2", 147: "Area 4"}

_SNOWY_NIGHT = {k + 9: v for k, v in _SNOWY_MOUNTAINS.items()}

_SWAMP = {151: "Camp", 154: "Area 3", 156: "Area 8", 157: "Area 6", 158: "Area 5", 160: "Area 4"}

AREA_LABELS: dict[int, str] = {**_SWAMP, **_SNOWY_NIGHT, **_DESERT, **_SNOWY_MOUNTAINS, **_FOREST_AND_HILLS, **_JUNGLE}


def area_label(sec: Any) -> str | None:
    try:
        return AREA_LABELS.get(int(sec))
    except (TypeError, ValueError):
        return None
