from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from typing import Any

from . import paths

CONFIG_PATH = str(paths.config_file())
DEFAULT_DATA_DIR = str(paths.data_dir())


LINK_PORT = 47290


@dataclass
class LinkConfig:
    enabled: bool = False
    listen: bool = False
    port: int = LINK_PORT
    bind: str = ""
    peer: str = ""
    key: str = ""
    name: str = ""
    merge: bool = True
    max_peers: int = 16
    allow_legacy: bool = False

    def peer_addr(self) -> tuple[str, int] | None:
        peer = (self.peer or "").strip()
        if not peer:
            return None
        if peer.startswith("["):
            host, _, rest = peer[1:].partition("]")
            port_text = rest[1:] if rest.startswith(":") else ""
        elif peer.count(":") == 1:
            host, port_text = peer.split(":")
        else:
            host, port_text = peer, ""
        try:
            port = int(port_text) if port_text else self.port
        except ValueError:
            return None
        if not host or not 0 < port < 65536:
            return None
        return host, port

    def problem(self) -> str:
        if not (self.listen or self.peer):
            return ""
        if not self.key:
            return "set [link] key (the same passphrase on both meters)"
        if self.peer and self.peer_addr() is None:
            return f"bad [link] peer {self.peer!r} (want host:port)"
        return ""


@dataclass
class UpdateConfig:
    enabled: bool = True
    token: str = ""

    def __repr__(self) -> str:
        return f"UpdateConfig(enabled={self.enabled!r}, token={'set' if self.token else 'unset'})"


@dataclass
class Config:
    poll_hz: int = 250
    include_small: bool = False
    max_hits: int = 50
    linger_s: int = 30
    max_quests: int = 200
    auto_show: bool = True
    idle_history: bool = True
    data_dir: str = DEFAULT_DATA_DIR
    names: dict[str, str] = field(default_factory=lambda: {"you": "You", "p2": "P2", "p3": "P3", "p4": "P4"})
    link: LinkConfig = field(default_factory=LinkConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)


def _int(value: object, lo: int, hi: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        return default
    return value


def load_config(path: str = CONFIG_PATH) -> Config:
    cfg = Config()
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return cfg
    meter = raw.get("meter")
    if isinstance(meter, dict):
        cfg.poll_hz = _int(meter.get("poll_hz"), 5, 1000, cfg.poll_hz)
        cfg.max_hits = _int(meter.get("max_hits"), 1, 1000, cfg.max_hits)
        cfg.linger_s = _int(meter.get("linger_s"), 0, 86400, cfg.linger_s)
        cfg.max_quests = _int(meter.get("max_quests"), 0, 100000, cfg.max_quests)
        if isinstance(meter.get("auto_show"), bool):
            cfg.auto_show = meter["auto_show"]
        if isinstance(meter.get("idle_history"), bool):
            cfg.idle_history = meter["idle_history"]
        if isinstance(meter.get("include_small"), bool):
            cfg.include_small = meter["include_small"]
        data_dir = meter.get("data_dir")
        if isinstance(data_dir, str) and data_dir.strip():
            cfg.data_dir = os.path.expanduser(data_dir.strip())
    names = raw.get("names")
    if isinstance(names, dict):
        for slot in ("you", "p2", "p3", "p4"):
            name = names.get(slot)
            if isinstance(name, str) and name.strip():
                cfg.names[slot] = name.strip()
    link = raw.get("link")
    if isinstance(link, dict):
        _load_link(cfg.link, link)
    update = raw.get("update")
    if isinstance(update, dict):
        if isinstance(update.get("enabled"), bool):
            cfg.update.enabled = update["enabled"]
        if isinstance(update.get("token"), str):
            cfg.update.token = update["token"].strip()
    return cfg


def _load_link(lc: LinkConfig, t: dict[str, Any]) -> None:
    if isinstance(t.get("listen"), bool):
        lc.listen = t["listen"]
    lc.port = _int(t.get("port"), 1, 65535, lc.port)
    lc.max_peers = _int(t.get("max_peers"), 1, 64, lc.max_peers)
    for attr in ("bind", "peer", "key", "name"):
        text = t.get(attr)
        if isinstance(text, str):
            setattr(lc, attr, text.strip())
    if isinstance(t.get("merge"), bool):
        lc.merge = t["merge"]
    if isinstance(t.get("allow_legacy"), bool):
        lc.allow_legacy = t["allow_legacy"]
    lc.enabled = bool((lc.listen or lc.peer) and not lc.problem())
    if isinstance(t.get("enabled"), bool) and not t["enabled"]:
        lc.enabled = False
