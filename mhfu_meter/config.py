from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field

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

    def peer_addr(self):
        p = (self.peer or "").strip()
        if not p:
            return None
        if p.startswith("["):
            host, _, rest = p[1:].partition("]")
            port = rest[1:] if rest.startswith(":") else ""
        elif p.count(":") == 1:
            host, port = p.split(":")
        else:
            host, port = p, ""
        try:
            port = int(port) if port else self.port
        except ValueError:
            return None
        if not host or not 0 < port < 65536:
            return None
        return host, port

    def problem(self):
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

    def __repr__(self):
        return "UpdateConfig(enabled={!r}, token={})".format(self.enabled, "set" if self.token else "unset")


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
    names: dict = field(default_factory=lambda: {"you": "You", "p2": "P2", "p3": "P3", "p4": "P4"})
    link: LinkConfig = field(default_factory=LinkConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)


def _int(v, lo, hi, default):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        return default
    return v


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
        dd = meter.get("data_dir")
        if isinstance(dd, str) and dd.strip():
            cfg.data_dir = os.path.expanduser(dd.strip())
    names = raw.get("names")
    if isinstance(names, dict):
        for k in ("you", "p2", "p3", "p4"):
            v = names.get(k)
            if isinstance(v, str) and v.strip():
                cfg.names[k] = v.strip()
    link = raw.get("link")
    if isinstance(link, dict):
        _load_link(cfg.link, link)
    upd = raw.get("update")
    if isinstance(upd, dict):
        if isinstance(upd.get("enabled"), bool):
            cfg.update.enabled = upd["enabled"]
        if isinstance(upd.get("token"), str):
            cfg.update.token = upd["token"].strip()
    return cfg


def _load_link(lc, t):
    if isinstance(t.get("listen"), bool):
        lc.listen = t["listen"]
    lc.port = _int(t.get("port"), 1, 65535, lc.port)
    for k in ("bind", "peer", "key", "name"):
        v = t.get(k)
        if isinstance(v, str):
            setattr(lc, k, v.strip())
    if isinstance(t.get("merge"), bool):
        lc.merge = t["merge"]
    lc.enabled = bool((lc.listen or lc.peer) and not lc.problem())
    if isinstance(t.get("enabled"), bool) and not t["enabled"]:
        lc.enabled = False
