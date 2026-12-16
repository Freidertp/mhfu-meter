from __future__ import annotations

from collections.abc import Callable
from typing import Literal

Mode = Literal["food", "live", "history"]

GONE = ("no_emulator", "no_game", "unsupported")


def food_open(snap: object) -> bool:
    if not isinstance(snap, dict):
        return False
    kitchen = snap.get("kitchen")
    return bool(isinstance(kitchen, dict) and kitchen.get("open")) and snap.get("status") not in (*GONE, "quest")


def has_boss(snap: object) -> bool:
    if not isinstance(snap, dict):
        return False
    return any(isinstance(m, dict) and m.get("large") for m in snap.get("monsters") or [])


class Visibility:
    def __init__(
        self,
        linger_s: float = 30.0,
        idle_history: bool = False,
        has_history: Callable[[], object] | None = None,
    ) -> None:
        self.linger_s = float(linger_s)
        self.idle_history = bool(idle_history)
        self.has_history = has_history or (lambda: False)
        self.visible = False
        self.mode: Mode | None = None
        self._leave_at: float | None = None

    def update(self, snap: object, now: float) -> bool:
        status = snap.get("status") if isinstance(snap, dict) else None
        if food_open(snap):
            self.visible, self.mode, self._leave_at = True, "food", None
            return True
        if self.mode == "food":
            self.visible, self.mode = False, None
            if status in GONE or status is None or status == "quest":
                return self.update(snap, now)
            self._idle()
            return self.visible
        if status == "quest" and has_boss(snap):
            self.visible, self.mode = True, "live"
            self._leave_at = None
        elif status in GONE or status is None:
            self.visible, self.mode, self._leave_at = False, None, None
        elif self.mode == "history":
            if status == "quest" or not self._history():
                self.visible, self.mode = False, None
        elif self.visible:
            if status == "quest":
                self._leave_at = None
            else:
                if self._leave_at is None:
                    self._leave_at = now
                if now - self._leave_at >= self.linger_s:
                    self._leave_at = None
                    self._idle()
        elif status != "quest":
            self._idle()
        return self.visible

    def _history(self) -> bool:
        try:
            return bool(self.has_history())
        except Exception:
            return False

    def _idle(self) -> None:
        if self.idle_history and self._history():
            self.visible, self.mode = True, "history"
        else:
            self.visible, self.mode = False, None
