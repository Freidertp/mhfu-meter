from __future__ import annotations

import signal
import sys
import time
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from types import FrameType

STATUS_TEXT = {
    "no_emulator": "PPSSPP not running",
    "no_game": "No game loaded in PPSSPP",
    "unsupported": "Unsupported game (need ULUS10391)",
    "village": "Waiting for quest...",
}


class _SnapshotSource(Protocol):
    def snapshot(self) -> dict[str, Any]: ...


def _mmss(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 60:02d}:{s % 60:02d}"


def render(snap: dict[str, Any]) -> str:
    out: list[str] = []
    st = snap["status"]
    q = snap["quest"]
    if q is None:
        return STATUS_TEXT.get(st, st) + "\n"
    mons = [m for m in snap["monsters"] if m["large"]] or snap["monsters"]
    if mons:
        m = mons[0]
        bar = round(20 * m["pct"] / 100)
        flags = (
            (" ENRAGED" if m["enraged"] else "") + (" POISON" if m["poisoned"] else "") + (" DEAD" if m["dead"] else "")
        )
        out.append(f"{m['name']}  {m['hp']}/{m['max_hp']} ({m['pct']:.1f}%) [{'#' * bar}{'.' * (20 - bar)}]{flags}")
    else:
        out.append("(no target)")
    res = "  result: partial" if q.get("partial") else (f"  result: {q['outcome']}" if q["outcome"] else "")
    out.append(
        f"Quest {_mmss(q['elapsed_s'])}  left {_mmss(q['timer_left_s'])}  carts {q['carts']}/3  "
        f"players {q['players']}  [{st}]{res}"
    )
    out.append("")
    out.append(f"{'Source':<12}{'Damage':>8}{'%':>7}{'DPS':>8}{'Hits':>6}{'Max':>6}{'Avg':>7}")
    out.extend(
        f"{(s['label'] + ('*' if s['local'] else '')):<12}{s['damage']:>8}{s['pct']:>7.1f}"
        f"{s['dps']:>8.1f}{s['hits']:>6}{s['max_hit']:>6}{s['avg_hit']:>7.1f}"
        for s in snap["sources"]
    )
    t = snap["totals"]
    out.append(f"{'Total':<12}{t['damage']:>8}{'':>7}{t['dps']:>8.1f}   combat {_mmss(t['combat_s'])}")
    out.append("")
    out.append("Last hits")
    for h in snap["hits"][-8:]:
        crit = " CRIT" if h["crit"] == 1 else ""
        part = f" part {h['part']}" if h["part"] >= 0 else ""
        out.append(f"{_mmss(h['t'])} {h['label']:<10}{h['dmg']:>5} (raw {h['raw']}){part}{crit}")
    return "\n".join(out) + "\n"


def _raise_interrupt(signum: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def run_text(engine: _SnapshotSource, hz: float = 5) -> int:
    signal.signal(signal.SIGTERM, _raise_interrupt)
    w = sys.stdout
    w.write("\x1b[?25l\x1b[2J")
    try:
        while True:
            body = render(engine.snapshot())
            w.write("\x1b[H" + "".join(line + "\x1b[K\n" for line in body.splitlines()) + "\x1b[J")
            w.flush()
            time.sleep(1.0 / hz)
    except KeyboardInterrupt:
        pass
    finally:
        w.write("\x1b[?25h\n")
        w.flush()
    return 0
