from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class HunterS:
    index: int
    ptr: int
    vtable: int
    hp: int
    state: int
    section: int = 0
    weapon: str | None = None
    name: str | None = None
    drawn: int | None = None
    max_hp: int | None = None
    hit_by: int | None = None
    ammo: int | None = None


@dataclass
class NodeS:
    owner_ptr: int
    owner_class: int
    owner_hunter_index: int
    motion: int
    dtype: int
    crit_bits: int
    ko: int
    ptr: int = 0


@dataclass
class MonsterS:
    ptr: int
    species: int
    hp: int
    max_hp: int
    defmult: float = 0.95
    pending: list[int] = field(default_factory=lambda: [0] * 8)
    hit_flag: int = 0
    acc: list[int] = field(default_factory=lambda: [0] * 4)
    node: NodeS | None = None
    status_flags: int = 0
    rage: int = 0
    flags: int = 0
    section: int = 0
    owned: int = 1
    st_pend: list[int] = field(default_factory=lambda: [0] * 5)
    status: dict[str, list[int]] = field(default_factory=dict)
    part_mode: int = 0
    parts: list[list[int]] = field(default_factory=list)
    broken: int = 0
    limp_r: float | None = None
    cap_byte: int = 0
    target: int | None = None


@dataclass
class Sample:
    t: float
    overlay: str = ""
    timer: int = 0
    reward: int = 0
    local: int = 0
    hunters: list[HunterS] = field(default_factory=list)
    monsters: list[MonsterS] = field(default_factory=list)
    quest_state: int = 0
    quest_end: int = 0
    penalty: int = 0
    wall: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Sample:
        mons = []
        for raw in d.get("monsters", []):
            fields = dict(raw)
            node = fields.get("node")
            fields["node"] = NodeS(**node) if node else None
            mons.append(MonsterS(**fields))
        return Sample(
            t=d["t"],
            overlay=d.get("overlay", ""),
            timer=d.get("timer", 0),
            reward=d.get("reward", 0),
            quest_state=d.get("quest_state", 0),
            penalty=d.get("penalty", 0),
            local=d.get("local", 0),
            wall=d.get("wall", 0.0),
            hunters=[HunterS(**h) for h in d.get("hunters", [])],
            monsters=mons,
        )

    def key(self) -> dict[str, Any]:
        d = self.to_dict()
        for volatile in ("t", "timer", "wall"):
            d.pop(volatile)
        return d
