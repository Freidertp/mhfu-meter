from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

GAME_CLASS = "PPSSPPSDL"

RELEVANT_EVENTS = frozenset(
    (
        "openwindow",
        "closewindow",
        "movewindow",
        "movewindowv2",
        "workspace",
        "workspacev2",
        "focusedmon",
        "focusedmonv2",
        "fullscreen",
        "changefloatingmode",
        "windowtitle",
        "windowtitlev2",
        "activespecial",
        "activespecialv2",
        "moveworkspace",
        "moveworkspacev2",
        "createworkspace",
        "createworkspacev2",
        "destroyworkspace",
        "destroyworkspacev2",
        "monitoradded",
        "monitoraddedv2",
        "monitorremoved",
        "monitorremovedv2",
        "configreloaded",
        "minimized",
        "activewindowv2",
        "togglegroup",
        "moveintogroup",
        "moveoutofgroup",
        "swapwindow",
        "pin",
        "layoutchanged",
    )
)
DEBOUNCE_S = 0.04
FAST_REFRESH_S = 0.5
SLOW_REFRESH_S = 3.0
POLL_S = 0.25


@dataclass(frozen=True)
class GameState:
    visible: bool
    x: int
    y: int
    w: int
    h: int
    monitor: str
    mon_x: int
    mon_y: int
    mon_w: int
    mon_h: int

    def local_rect(self):
        return (self.x - self.mon_x, self.y - self.mon_y, self.w, self.h)


def _int(v, default=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return round(v)


def _pair(v):
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return _int(v[0]), _int(v[1])
    return None


def monitor_logical_rect(m):
    if not isinstance(m, dict):
        return None
    w, h = m.get("width"), m.get("height")
    scale = m.get("scale")
    if any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in (w, h)) or w <= 0 or h <= 0:
        return None
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or scale <= 0:
        scale = 1.0
    if _int(m.get("transform")) % 2 == 1:
        w, h = h, w
    return _int(m.get("x")), _int(m.get("y")), _int(w / scale), _int(h / scale)


def _ws(v):
    return v if isinstance(v, dict) else {}


def window_on_visible_workspace(client, monitor) -> bool:
    ws = _ws(client.get("workspace"))
    ws_id, ws_name = ws.get("id"), str(ws.get("name") or "")
    if ws_id is None:
        return False
    special = _ws(monitor.get("specialWorkspace"))
    if ws_name.startswith("special") or (isinstance(ws_id, int) and ws_id < 0):
        return bool(special.get("name")) and (special.get("id") == ws_id or special.get("name") == ws_name)
    return _ws(monitor.get("activeWorkspace")).get("id") == ws_id


def find_game_client(clients, cls=GAME_CLASS):
    best, best_area = None, -1
    for c in clients if isinstance(clients, list) else []:
        if not isinstance(c, dict) or c.get("class") != cls or c.get("mapped") is False:
            continue
        sz = _pair(c.get("size")) or (0, 0)
        if sz[0] * sz[1] > best_area:
            best, best_area = c, sz[0] * sz[1]
    return best


def game_state(clients, monitors, cls=GAME_CLASS):
    c = find_game_client(clients, cls)
    if c is None:
        return None
    at, size = _pair(c.get("at")), _pair(c.get("size"))
    if at is None or size is None or size[0] <= 0 or size[1] <= 0:
        return None
    mon = (
        next((m for m in monitors if isinstance(m, dict) and m.get("id") == c.get("monitor")), None)
        if isinstance(monitors, list)
        else None
    )
    rect = monitor_logical_rect(mon) if mon else None
    if rect is None:
        return None
    visible = (
        c.get("mapped") is not False
        and not c.get("hidden")
        and not mon.get("disabled")
        and window_on_visible_workspace(c, mon)
    )
    return GameState(bool(visible), at[0], at[1], size[0], size[1], str(mon.get("name") or ""), *rect)


def overlay_visible(boss_ok, game, hypr_ok=True) -> bool:
    if not hypr_ok:
        return bool(boss_ok)
    return bool(boss_ok) and game is not None and game.visible


def demo_visible(game, hypr_ok=True) -> bool:
    if not hypr_ok or game is None:
        return True
    return game.visible


def parse_event(line):
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    name, _, data = line.rstrip("\r\n").partition(">>")
    return name, data


def is_relevant(line) -> bool:
    return parse_event(line)[0] in RELEVANT_EVENTS


def socket_dir(env=None):
    env = os.environ if env is None else env
    rt = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    sig = env.get("HYPRLAND_INSTANCE_SIGNATURE")
    base = Path(rt) / "hypr"
    if sig:
        return base / sig
    try:
        dirs = [d for d in base.iterdir() if (d / ".socket.sock").exists()]
        return max(dirs, key=lambda d: d.stat().st_mtime) if dirs else None
    except OSError:
        return None


def _request_socket(path, cmd, timeout=1.0):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(cmd.encode())
        chunks = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
    return json.loads(b"".join(chunks).decode("utf-8", "replace"))


def request_json(what, sdir=None):
    sdir = sdir if sdir is not None else socket_dir()
    if sdir is not None:
        try:
            return _request_socket(Path(sdir) / ".socket.sock", f"j/{what}")
        except (OSError, ValueError):
            pass
    try:
        out = subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=1.5)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def query_state(sdir=None):
    clients, monitors = request_json("clients", sdir), request_json("monitors", sdir)
    if not isinstance(clients, list) or not isinstance(monitors, list):
        return False, None
    return True, game_state(clients, monitors)


class Watcher(threading.Thread):
    def __init__(self, callback, sdir=None):
        super().__init__(name="hypr-watch", daemon=True)
        self.callback = callback
        self.sdir = sdir if sdir is not None else socket_dir()
        self._stop_evt = threading.Event()
        self._last = None

    def stop(self):
        self._stop_evt.set()

    def refresh(self):
        cur = query_state(self.sdir)
        if cur != self._last:
            self._last = cur
            try:
                self.callback(*cur)
            except Exception:
                pass
        return cur

    def _connect(self):
        if self.sdir is None:
            return None
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(str(Path(self.sdir) / ".socket2.sock"))
        except OSError:
            s.close()
            return None
        return s

    def _periodic(self, cur):
        return FAST_REFRESH_S if cur[1] is not None and cur[1].visible else SLOW_REFRESH_S

    def run(self):
        retry_at = 0.0
        while not self._stop_evt.is_set():
            sock = self._connect() if time.monotonic() >= retry_at else None
            self.refresh()
            if sock is None:
                retry_at = time.monotonic() + 2.0
                self._poll_until(retry_at)
                continue
            try:
                self._listen(sock)
            except OSError:
                pass
            finally:
                sock.close()
            retry_at = time.monotonic() + 1.0
            self._stop_evt.wait(1.0)

    def _poll_until(self, until):
        while not self._stop_evt.is_set() and time.monotonic() < until:
            self._stop_evt.wait(POLL_S)
            self.refresh()

    def _listen(self, sock):
        buf = b""
        cur = self._last or (False, None)
        next_periodic = time.monotonic() + self._periodic(cur)
        debounce_at = None
        while not self._stop_evt.is_set():
            now = time.monotonic()
            due = min(next_periodic, debounce_at if debounce_at is not None else next_periodic)
            sock.settimeout(max(0.01, min(due - now, 1.0)))
            try:
                data = sock.recv(65536)
                if not data:
                    return
                buf += data
                lines = buf.split(b"\n")
                buf = lines.pop()
                if debounce_at is None and any(is_relevant(ln) for ln in lines):
                    debounce_at = time.monotonic() + DEBOUNCE_S
            except TimeoutError:
                pass
            now = time.monotonic()
            if (debounce_at is not None and now >= debounce_at) or now >= next_periodic:
                debounce_at = None
                cur = self.refresh()
                next_periodic = time.monotonic() + self._periodic(cur)


def to_window_state(game):
    from .anchor import WindowState

    if game is None:
        return None
    return WindowState(
        game.visible, game.x, game.y, game.w, game.h, game.mon_x, game.mon_y, game.mon_w, game.mon_h, game.monitor
    )
