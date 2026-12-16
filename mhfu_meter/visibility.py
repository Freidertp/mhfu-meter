from __future__ import annotations

GONE = ("no_emulator", "no_game", "unsupported")


def food_open(snap) -> bool:
    k = snap.get("kitchen") if isinstance(snap, dict) else None
    return bool(isinstance(k, dict) and k.get("open")) and snap.get("status") not in (*GONE, "quest")


def has_boss(snap) -> bool:
    if not isinstance(snap, dict):
        return False
    return any(isinstance(m, dict) and m.get("large") for m in snap.get("monsters") or [])


class Visibility:
    def __init__(self, linger_s=30.0, idle_history=False, has_history=None):
        self.linger_s = float(linger_s)
        self.idle_history = bool(idle_history)
        self.has_history = has_history or (lambda: False)
        self.visible = False
        self.mode = None
        self._leave_at = None

    def update(self, snap, now) -> bool:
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

    def _history(self):
        try:
            return bool(self.has_history())
        except Exception:
            return False

    def _idle(self):
        if self.idle_history and self._history():
            self.visible, self.mode = True, "history"
        else:
            self.visible, self.mode = False, None
