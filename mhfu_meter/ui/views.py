from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from .. import analysis as A
from .. import history, kitchen
from ..ammo import short as ammo_short
from ..areas import area_label
from . import food as food_ui
from .paint import (
    BLACK,
    WHITE,
    K,
    fmt_time,
    fnum,
    hp_color,
    lerp,
    set_rgba,
    src_color,
)
from .uistate import HISTORY_ROWS, MODE_TITLES, MODES, NO_SEGMENT_MODES, Action, State

if TYPE_CHECKING:
    from .paint import Painter

HITS_ROWS = 12
MAX_ROWS = 8
NO_HP_MODES = ("history", "timeline", "hits", "food")


def _as_dict(v: Any) -> dict[Any, Any]:
    return v if isinstance(v, dict) else {}


def _as_list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


class Ctx:
    def __init__(self, st: State) -> None:
        self.st = st
        self.saved = bool(st.get("saved"))
        self.obj = st["saved"] if self.saved else st["snap"]
        lg = self.obj.get("log") if isinstance(self.obj.get("log"), dict) else {}
        mons = _as_dict(lg.get("monsters"))
        extra = sum(
            len(_as_list(m.get("hp"))) + len(_as_list(m.get("rage"))) + len(_as_list(m.get("events")))
            for m in mons.values()
            if isinstance(m, dict)
        )
        q = _as_dict(self.obj.get("quest"))
        sess = st.get("session") or []
        base = (
            self.obj.get("id") if self.saved else q.get("id"),
            self.obj.get("status"),
            len(_as_list(lg.get("hits"))),
            len(_as_list(lg.get("taken"))),
            len(_as_list(lg.get("faints"))),
            extra,
            len(_as_list(self.obj.get("hits"))),
            bool(lg),
            len(sess),
            id(sess[-1]) if sess else 0,
            tuple((s.get("id"), s.get("label")) for s in _as_list(self.obj.get("sources")) if isinstance(s, dict)),
            0 if self.saved else int(time.monotonic() // 5),
            st.get("now_bucket", 0),
        )
        c = st["cache"]
        if c.get("base") != base:
            c.clear()
            c["base"] = base
            c["v"] = {}
        self.vals = c["v"]
        self.log = self.memo("log", lambda: A.log_of(self.obj))
        self.labels = self.memo("labels", lambda: A.labels_of(self.obj))
        self.segs = self.memo("segs", lambda: A.segments(self.log))
        self.session = [] if self.saved else sess
        seg = st.get("segment") or "quest"
        ok = {s["id"] for s in self.segs}
        if seg == "session":
            if not self.session:
                seg = "quest"
        elif seg not in ok:
            seg = "quest"
        st["segment"] = seg
        self.seg = seg
        self.is_session = seg == "session"
        self.local = next((k for k, v in self.labels.items() if v.get("local") and v.get("kind") == "player"), None)
        if self.local is None:
            self.local = next((k for k, v in self.labels.items() if v.get("local")), None)
        st["local_src"] = self.local
        self.numbers = st.get("numbers", "full")
        self.short_cols = st.get("drill_cols", "short") == "short"
        self.status_inline = st.get("status_inline", False) is True
        self.show_total = st.get("show_total", False) is True

    def memo(self, name: str, fn: Callable[..., Any], *extra: Any) -> Any:
        k = (name, extra)
        if k not in self.vals:
            try:
                self.vals[k] = fn()
            except Exception:
                self.vals[k] = None
        return self.vals[k]

    def n(self, v: Any) -> str:
        return A.fmt_num(v, self.numbers)

    def label(self, src: Any) -> str:
        return _as_dict(self.labels.get(src)).get("label") or str(src)

    def mon_name(self, key: Any) -> str | None:
        return _as_dict(_as_dict(self.log.get("monsters")).get(key)).get("name")

    def seg_key(self) -> str | None:
        kind = self.seg.split(":")[0]
        mons = _as_dict(self.log.get("monsters"))
        if kind in ("m", "p"):
            key = self.seg[2:] if kind == "m" else self.seg[2:].rpartition(":")[0]
            return key if key in mons else None
        for k, m in mons.items():
            if isinstance(m, dict) and m.get("large"):
                return k
        return None


def seg_label(cx: Ctx) -> str:
    if cx.is_session:
        return "Session"
    for s in cx.segs:
        if s["id"] == cx.seg:
            return s["label"]
    return "Quest"


GEAR_HALF = 6.2


def _link_item(p: Painter, st: State, rx: float) -> float:
    lk = _as_dict(st["snap"].get("link"))
    if not lk.get("configured"):
        return rx
    th = K.title_h
    label = str(lk.get("label") or "Link")
    if lk.get("state") == "on":
        n = max(1, min(3, int(lk.get("count") or 1)))
        for i in range(n):
            p.rect(rx - 6 - i * 8, th / 2 - 3, 6, 6, K.green, 1.0, 0)
        x0 = rx - 6 - (n - 1) * 8
    else:
        s = "Link lost"
        w = p.measure(s, 10.5, True) + 2
        p.text(s, rx, 0, th, 10.5, True, K.amber, align="r")
        x0 = rx - w
    p.region(x0 - 3, 0, min(rx + 4, p.W - K.pad - 20), th, ("link",))
    p.tip(("link",), label, str(lk.get("error") or "") if lk.get("legacy_refused") else "")
    return x0 - 10


def _best_text(st: State, cx: Ctx) -> str | None:
    vb = _vs_best(st, cx)
    if vb and vb.get("best_s"):
        return "best " + fmt_time(vb["best_s"])
    return None


def _left_need(p: Painter, st: State, cx: Ctx) -> tuple[float, float]:
    view = st["view"]
    if st.get("drill"):
        return K.pad + p.measure("‹ " + drill_title(st, cx), K.title_size, True, role="title") + 8, 0.0
    label = MODE_TITLES.get(view, "Damage")
    if K.title_upper:
        label = label.upper()
    mode = K.pad + p.measure(label, K.title_size, True, role="title", spacing=K.title_spacing) + 14 + 8
    seg = 0.0 if view in NO_SEGMENT_MODES else p.measure(seg_label(cx), 10.5, False) + 14
    return mode, seg


def title_bar(p: Painter, st: State, cx: Ctx, live: bool) -> dict[str, Any]:
    W = p.W
    th = K.title_h
    p.call("draw_titlebar", W, th)
    view, drill = st["view"], st.get("drill")
    snap = st["snap"]
    q = _as_dict(snap.get("quest"))
    gear = W - K.pad
    p.region(gear - 20, 0, W, th, ("main_menu",))
    p.menu_glyph(gear - 8, th / 2, K.txt, 0.95 if st.get("menu") == "main" else 0.7)
    lv = live and not cx.saved
    if lv:
        rx = _link_item(p, st, gear - 8 - GEAR_HALF - 8)
        if rx > gear - 8 - GEAR_HALF - 18:
            rx = gear - 24
    else:
        rx = gear - 24
    if st.get("locked"):
        p.lock_glyph(rx - 4, th / 2 - 1)
        rx -= 14
    up = st.get("update_offer")
    if up:
        txt = "Update " + str(up)
        cw = p.measure(txt, 9.5, True) + 10
        cy = (th - 18) / 2
        p.chip(rx - cw, cy, 18, txt, K.green)
        p.region(rx - cw - 2, 0, rx + 2, th, ("update",))
        build = st.get("update_build")
        p.tip(("update",), txt, f"Build {build}" if build and not str(up).startswith("build") else "")
        rx -= cw + 8
    mode_need, seg_need = _left_need(p, st, cx)
    carts_t = outcome = None
    best = None
    if cx.saved:
        tm = fmt_time(_as_dict(st["saved"]).get("duration_s"))
    elif live:
        tm = fmt_time(q.get("elapsed_s"))
        summary = view == "damage" and quest_summary(st, cx)
        if view != "food" and not summary:
            carts = int(fnum(q.get("carts")))
            if carts > 0 and not drill:
                carts_t = f"Carts {carts}"
            if snap.get("status") == "ended" and q.get("outcome"):
                o, ow = A.outcome_word(q)
                outcome = (ow, K.outcome_colors.get(o, K.dim))
            best = _best_text(st, cx)
    else:
        tm = ""
    if tm:
        tw = p.measure(tm, 10.5, True, role="num") + 2
        cw_ = p.measure(carts_t, 10.5, True) + 12 if carts_t else 0
        ow_ = p.measure(outcome[0], 10.5, True) + 12 if outcome else 0
        bw = p.measure(best, 10.5, False, role="num") + 8 if best else 0
        fixed = tw + 10 + cw_
        share = 1.0 if drill or view in NO_SEGMENT_MODES else 0.55
        label_w = mode_need - K.pad - 20
        if best and (
            rx - fixed - ow_ - bw < mode_need + seg_need or (rx - fixed - ow_ - bw - K.pad) * share - 12 < label_w
        ):
            best = None
            bw = 0
        if outcome and rx - fixed - bw - ow_ < mode_need:
            outcome = None
        if best:
            p.text(best, rx, 0, th, 10.5, False, K.dim, align="r", role="num")
            p.region(rx - bw + 6, 0, rx + 2, th, ("best",))
            p.tip(("best",), "Best clear", "Your fastest clear of this monster")
            rx -= bw
        p.text(tm, rx, 0, th, 10.5, True, K.txt, align="r", role="num")
        rx -= tw + (10 if carts_t or outcome else 8)
        if carts_t:
            p.text(carts_t, rx, 0, th, 10.5, True, K.red, align="r")
            rx -= cw_
        if outcome:
            p.text(outcome[0], rx, 0, th, 10.5, True, outcome[1], align="r")
            rx -= ow_
    x = K.pad
    avail = rx - x
    if drill:
        name = drill_title(st, cx)
        lab = "‹ " + name
        w = p.fit(lab, K.title_size, True, avail * 0.6, role="title")
        p.text(lab, x, 0, K.title_h, K.title_size, True, K.accent, w=w, role="title")
        p.region(x - 2, 0, x + w + 4, K.title_h, ("back",))
        mode_w = w
        mx = x
        x += w + 6
        mt = MODE_TITLES.get(view, "")
        mw = p.measure(mt, 9.5) + 2
        if view not in NO_SEGMENT_MODES and x + mw + 6 + 48 < rx:
            p.text(mt, x, 0, K.title_h, 9.5, False, K.dim)
            x += mw + 8
    else:
        label = MODE_TITLES.get(view, "Damage")
        if K.title_upper:
            label = label.upper()
        has_seg = view not in NO_SEGMENT_MODES
        w = (
            min(
                avail * (0.55 if has_seg else 1.0) - 12,
                p.measure(label, K.title_size, True, role="title", spacing=K.title_spacing) + 2,
            )
            + 12
        )
        p.text(
            label,
            x,
            0,
            K.title_h,
            K.title_size,
            True,
            K.accent if st.get("menu") == "mode" else K.txt,
            w=w - 12,
            role="title",
            spacing=K.title_spacing,
        )
        p.tri(x + w - 5, K.title_h / 2, K.dim)
        p.region(x - 2, 0, x + w + 2, K.title_h, ("mode_menu",))
        mx, mode_w = x, w
        x += w + 8
        if view == "food" and st.get("food_style") == "a" and st["snap"].get("status") != "quest":
            food_ui.title_chefs(p, _as_dict(st["snap"].get("kitchen")), x + 4, rx, K.title_h)
    seg_x = seg_w = None
    note = _notice(st)
    if note and rx - x > 24:
        text, color = note
        p.text(text, x, 0, K.title_h, 10.5, True, color, w=p.fit(text, 10.5, True, rx - x - 6, role=None))
    elif view not in NO_SEGMENT_MODES and rx - x > 40:
        sl = seg_label(cx)
        sw = p.fit(sl, 10.5, False, rx - x - 12) + 12
        p.text(sl, x, 0, K.title_h, 10.5, False, K.accent if st.get("menu") == "seg" else K.dim, w=sw - 12)
        p.tri(x + sw - 5, K.title_h / 2, K.dim, 0.7, 2.6)
        p.region(x - 2, 0, x + sw + 2, K.title_h, ("seg_menu",))
        seg_x, seg_w = x, sw
    return {"mode_x": mx, "mode_w": mode_w, "seg_x": seg_x, "seg_w": seg_w}


def drill_title(st: State, cx: Ctx) -> str:
    d = st.get("drill")
    if not d:
        return ""
    kind, arg = d[0], d[1] if len(d) > 1 else None
    if kind in ("attacks", "taken", "koattacks"):
        return cx.label(arg)
    if kind == "part":
        part = str(arg).rpartition(":")[2]
        return f"Part {part}"
    if kind == "cart":
        return "Cart"
    return str(arg)


def _vs_best(st: State, cx: Ctx) -> dict[str, Any] | None:
    snap = st["snap"]
    if cx.saved or snap.get("status") != "quest":
        return None
    q = _as_dict(snap.get("quest"))
    mons = [m for m in _as_list(snap.get("monsters")) if m.get("large", True)]
    if not mons:
        return None
    hist = st.get("history_all") or st.get("history") or []
    return A.best_delta(fnum(q.get("elapsed_s")), hist, mons[0].get("species"))


def _notice(st: State) -> tuple[str, Any] | None:
    now = st.get("now") or time.monotonic()
    live_chips = {}
    for text, exp in list(st["chips"].items()):
        if exp < now:
            del st["chips"][text]
        else:
            live_chips[text] = exp
    if not live_chips:
        return None
    text = max(live_chips, key=lambda t: live_chips[t])
    return text, K.green if "missing" not in text and "fail" not in text.lower() else K.amber


def chips_row(p: Painter, st: State, cx: Ctx, live: bool, y: float) -> float:
    if live and not cx.saved:
        return 0
    chips: list[tuple[str, Any]] = []
    lead = None
    if cx.saved:
        rec = st["saved"]
        try:
            when = datetime.fromisoformat(str(rec.get("started"))).strftime("%m-%d %H:%M")
        except ValueError:
            when = str(rec.get("id", ""))[:11]
        tg = ", ".join(str(t) for t in _as_list(rec.get("targets"))) or ""
        lead = when + ("  " + tg if tg else "")
        o, ow = A.outcome_word(rec)
        if o:
            chips.append((ow, K.outcome_colors.get(o, K.dim)))
        if fnum(rec.get("carts")) > 0 and not st.get("drill"):
            chips.append((f"Carts {int(fnum(rec['carts']))}", K.red))
    if not chips and not lead:
        return 0
    h = 18
    right = p.W - K.pad
    used = 0.0
    placed: list[tuple[str, Any, float]] = []
    for text, color in chips:
        w = p.measure(text, 9.5, True) + 10
        if used + w + 6 > p.W - 2 * K.pad - (60 if lead else 0) and placed:
            continue
        placed.append((text, color, w))
        used += w + 6
    x = right
    for text, color, w in placed:
        x -= w
        p.chip(x, y, h, text, color)
        x -= 6
    if lead:
        p.text(lead, K.pad + 2, y, h, 10, False, K.dim, w=max(20, x - K.pad - 6))
    return h + 2


def _mmss(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 60}:{s % 60:02d}"


def dropdown(p: Painter, st: State, cx: Ctx, geo: dict[str, Any]) -> float:
    menu = st.get("menu")
    if not menu:
        return 0
    W = p.W
    items = []
    if menu == "mode":
        w, x = 150, K.pad
        items = [(t, ("set_mode", m), m == st["view"]) for m, t in MODES]
    elif menu == "seg":
        segs = [(s["label"], ("set_seg", s["id"]), s["id"] == cx.seg) for s in cx.segs]
        if (cx.session or st.get("session")) and not cx.saved:
            segs.append((f"Session ({len(st.get('session') or [])})", ("set_seg", "session"), cx.is_session))
        w = 176
        x = min(max(K.pad, (geo.get("seg_x") or K.pad) - 4), W - K.pad - w)
        items = segs
    else:
        w = 170
        x = W - K.pad - w
        items = [
            ("Copy summary", ("menu_item", "copy"), False),
            ("Save PNG", ("menu_item", "png"), False),
            ("Unlock position" if st.get("locked") else "Lock position", ("menu_item", "lock"), st.get("locked")),
            ("Compact mode", ("menu_item", "compact"), st.get("compact")),
            ("Numbers: " + ("1.2k" if st.get("numbers") == "short" else "1,234"), ("menu_item", "numbers"), False),
            ("Rank numbers: " + ("on" if st.get("rank_numbers") else "off"), ("menu_item", "ranks"), False),
        ]
        armed = st.get("confirm") == ("menu_item", "clear")
        items.append(("Click again to clear" if armed else "Clear history", ("menu_item", "clear"), armed))
        if st.get("version"):
            items.append(("Version " + str(st["version"]), ("menu_item", "version"), False))
    rh = 21
    y0 = K.title_h + 3
    h = len(items) * rh + 6
    p.sub_regions = p.menu_regions
    p.call("draw_menu", x, y0, w, h)
    y = y0 + 3
    for label, act, cur in items:
        if act == p.hover:
            p.call("draw_menu_hover", x + 3, y, w - 6, rh)
        p.text(label, x + 10, y, rh, 10.5, bool(cur), K.accent if cur else K.txt, w=w - 20)
        p.region(x, y, x + w, y + rh, act)
        y += rh
    p.sub_regions = p.regions
    return y0 + h


def _not_session(p: Painter, y: float) -> float:
    return y + p.message("Not available for Session", y + 2, 26)


def _spec(cx: Ctx, r: dict[str, Any], **kw: Any) -> dict[str, Any]:
    d = {
        "label": r.get("label"),
        "local": r.get("local"),
        "color": src_color(r.get("id")),
        "weapon": r.get("weapon") or _as_dict(cx.labels.get(r.get("id"))).get("weapon"),
        "rank": r.get("rank"),
    }
    d.update(kw)
    return d


_KIND_GLYPH: dict[Any, str] = {"monster": "_monster", "poison": "_poison", "remote": "_remote", "other": "_other"}


def _glyph(r: dict[str, Any]) -> str | None:
    return _KIND_GLYPH.get(r.get("kind")) or _KIND_GLYPH.get(r.get("id"))


def _top(vals: Sequence[float]) -> float:
    return max([v for v in vals if v] or [0])


def _agg_session(cx: Ctx, fn: Callable[..., Any]) -> dict[Any, dict[str, Any]]:
    out: dict[Any, dict[str, Any]] = {}
    for rec in cx.session:
        try:
            lab = A.labels_of(rec)
            log = A.log_of(rec)
            for ident, vals in fn(log, lab).items():
                o = out.setdefault(ident, {})
                for k, v in vals.items():
                    o[k] = (
                        (o.get(k, 0) or 0) + v
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                        else (o.get(k) or v)
                    )
        except Exception:
            continue
    return out


def _ident(lab: dict[str, Any], src: str) -> str:
    e = _as_dict(lab.get(src))
    return e.get("name") or e.get("label") or src


def quest_summary(st: State, cx: Ctx) -> bool:
    return st["snap"].get("status") == "ended" and not cx.saved and not cx.is_session and not st.get("drill")


def _banner_word(q: dict[str, Any]) -> str:
    if q.get("outcome") == "clear" and q.get("captured"):
        return "Captured"
    return {"clear": "Quest clear", "fail": "Quest failed"}.get(str(q.get("outcome")), "Quest ended")


def _summary_head(p: Painter, st: State, cx: Ctx, y: float) -> float:
    snap = st["snap"]
    q = _as_dict(snap.get("quest"))
    outcome = q.get("outcome")
    if outcome == "clear":
        fill, fa = K.tag_green, 0.9
    elif outcome == "fail":
        fill, fa = K.tag_red, 0.9
    else:
        fill, fa = K.track, K.track_alpha
    W = p.W
    p.rect(K.pad, y, W - 2 * K.pad, K.row_h, fill, fa, 0)
    p.text(_banner_word(q), K.pad + 4, y, K.row_h, 13, True, WHITE)
    elapsed = fnum(q.get("elapsed_s"))
    p.text(_mmss(elapsed), W - K.pad - 4, y, K.row_h, 13, True, WHITE, align="r")
    y += K.row_h + K.row_gap
    mons = [m for m in _as_list(snap.get("monsters")) if m.get("large", True)] or _as_list(snap.get("monsters"))
    names = ", ".join(str(m.get("name") or "?") for m in mons)
    x = K.pad + 4
    right = W - K.pad - 4
    vb = None
    if mons and outcome == "clear":
        vb = A.best_delta_excluding(
            elapsed,
            st.get("history_all") or st.get("history") or [],
            mons[0].get("species"),
            q.get("id"),
            q.get("started"),
        )
    msg, mcol, mbold = "", K.dim, False
    if vb:
        d = vb["delta_s"]
        if d < 0:
            msg, mcol, mbold = f"New best - {_mmss(abs(d))} faster", K.accent, True
        else:
            msg = f"{_mmss(d)} slower than best {_mmss(vb['best_s'])}"
    mw = p.measure(msg, 10.5, mbold) + 2 if msg else 0
    carts = int(fnum(q.get("carts")))
    ctxt = f"Carts {carts}" if carts > 0 else ""
    cw = p.measure(ctxt, 10.5, True) + 8 if ctxt else 0
    nmax = right - x - mw - cw - (8 if msg else 0)
    p.text(names, x, y, 14, 10.5, False, K.txt, w=max(20, nmax))
    x += min(p.measure(names, 10.5, False) + 2, max(20, nmax)) + 8
    if ctxt:
        p.text(ctxt, x, y, 14, 10.5, True, K.red)
    if msg:
        p.text(msg, right, y, 14, 10.5, mbold, mcol, align="r")
    return y + 14 + 4


def _summary_highlights(p: Painter, st: State, cx: Ctx, y: float, rows: list[dict[str, Any]]) -> float:
    ns = len(A.stuns(cx.log, None) or [])
    nb = sum(1 for r in (A.parts(cx.log, cx.seg) or []) if r.get("broken"))
    x = K.pad + 4
    y += 3
    for lab, val, who in A.quest_highlights(rows, cx.labels, ns, nb):
        text = cx.n(val) + (f" ({who})" if who else "")
        p.text(lab, x, y, 16, 10.5, False, K.dim)
        x += p.measure(lab, 10.5, False) + 4
        p.text(text, x, y, 16, 10.5, True, K.txt)
        x += p.measure(text, 10.5, True) + 12
    return y + 16


def _damage_row(
    p: Painter, cx: Ctx, y: float, r: dict[str, Any], top: float, cols: Sequence[float], any_icon: bool
) -> float:
    t = "~" if r["est"] else ""
    extra: dict[str, Any] = {}
    if not r.get("rank"):
        extra = {"dim": True, "color": lerp(src_color(r.get("id")), K.track, 0.45)}
    y += p.row(
        y,
        _spec(
            cx,
            r,
            weapon=r.get("weapon") or _glyph(r),
            frac=r["damage"] / top if top else 0,
            act=("drill", ("attacks", r["id"])),
            cells=[t + cx.n(r["damage"]), "{:.1f}%".format(r["pct"]), "{}{:.1f}".format(t, r["dps"])],
            **extra,
        ),
        cols,
        any_icon=any_icon,
    )
    _player_tip(p, cx, r)
    return y


def view_damage(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _damage_session(p, st, cx, y)
    summary = quest_summary(st, cx)
    if summary:
        y = _summary_head(p, st, cx, y)
    tbl = cx.memo("damage", lambda: A.damage_table(cx.log, cx.seg, cx.labels), cx.seg) or {"rows": [], "total": {}}
    all_rows = A.hunters_first(tbl["rows"], cx.labels)
    rows = all_rows[:MAX_ROWS]
    if not rows:
        return y + p.message("No damage yet", y + 2)
    cols = (54, 42, 38)
    top = _top([r["damage"] for r in rows])
    any_icon = any(r.get("weapon") or _glyph(r) for r in rows)
    y += p.header(y, ["Dmg", "%", "DPS"], cols)
    for r in rows:
        y = _damage_row(p, cx, y, r, top, cols, any_icon)
    tot = tbl["total"]
    if cx.show_total or summary:
        p.row(
            y,
            {
                "label": "Total",
                "bar": False,
                "dim": True,
                "cells": [cx.n(tot.get("damage", 0)), "", "{:.1f}".format(fnum(tot.get("dps")))],
            },
            cols,
            any_icon=any_icon,
        )
        y += K.row_h
    else:
        qt = (
            fmt_time(fnum(_as_dict(st["snap"].get("quest")).get("elapsed_s")))
            if not cx.saved
            else fmt_time(_as_dict(st["saved"]).get("duration_s"))
        )
        p.tip(
            ("mode_menu",),
            "Total",
            "",
            rows=[
                ("Damage", cx.n(tot.get("damage", 0))),
                ("Group DPS", "{:.1f}".format(fnum(tot.get("dps")))),
                ("Hits", cx.n(tot.get("hits", 0))),
                ("Quest time", qt if qt not in ("", "0:00") else None),
                ("Link", _link_value(st, cx)),
            ],
        )
    if summary:
        y = _summary_highlights(p, st, cx, y, all_rows)
    return y


def _link_value(st: State, cx: Ctx) -> str | None:
    if cx.saved:
        lk = _as_dict(_as_dict(st.get("saved")).get("link"))
        return "merged with %s" % (lk.get("peer") or "partner") if lk.get("merged") else None
    lk = st["snap"].get("link")
    if not isinstance(lk, dict):
        return None
    if lk.get("state") == "on":
        return str(lk.get("peer") or "partner")
    return "partner outdated" if lk.get("legacy_refused") else "off"


def _player_tip(p: Painter, cx: Ctx, r: dict[str, Any]) -> None:
    t = "~" if r["est"] else ""
    rows = [
        ("Damage", t + cx.n(r["damage"])),
        ("DPS", "{}{:.1f}".format(t, r["dps"])),
        ("Percent", "{:.1f}%".format(r["pct"])),
        ("Hits", cx.n(r["hits"])),
    ]
    if r["hits"]:
        rows += [
            ("Min / max hit", "{} / {}".format(cx.n(r.get("min_hit", 0)), cx.n(r["max_hit"]))),
            ("Avg hit", "{:.1f}".format(r["avg_hit"])),
            ("Crits", "{:.1f}%".format(r["crit_pct"])),
        ]
        if r.get("neg_pct"):
            rows.append(("Weak hits", "{:.0f}%".format(r["neg_pct"])))
        if r.get("ko"):
            rows.append(("Stun", cx.n(r["ko"])))
    note = "~ = estimated from partner's console" if r["est"] else ""
    if r.get("hits_low"):
        note = note + "; hit count may be low" if note else "Hit count may be low (partner's console)"
    p.tip(("drill", ("attacks", r["id"])), r["label"], note, rows=rows)


def _hit_rows(cx: Ctx, r: dict[str, Any], t: str = "") -> list[tuple[str, str]]:
    rows = [("Damage", t + cx.n(r["damage"])), ("Percent", "{:.1f}%".format(r["pct"])), ("Hits", cx.n(r["hits"]))]
    if r["hits"]:
        rows += [
            ("Min / max hit", "{} / {}".format(cx.n(r["min"]), cx.n(r["max"]))),
            ("Avg hit", "{}{:.1f}".format(t, r["avg"])),
            ("Crits", "{:.1f}%".format(r["crit_pct"])),
        ]
        if r.get("neg_pct"):
            rows.append(("Weak hits", "{:.0f}%".format(r["neg_pct"])))
        if r.get("ko"):
            rows.append(("Stun", cx.n(r["ko"])))
        if r.get("asleep_hits"):
            rows.append(("Hits while asleep", str(r["asleep_hits"])))
        if r.get("para_hits"):
            rows.append(("Hits while paralyzed", str(r["para_hits"])))
    for k, v in sorted(_as_dict(r.get("status")).items()):
        rows.append((f"{A.STATUS_NAMES.get(k, k)} buildup", cx.n(v)))
    return rows


def _damage_session(p: Painter, st: State, cx: Ctx, y: float) -> Any:
    tbl = cx.memo("sess_damage", lambda: A.session_table(cx.session)) or {"rows": []}
    rows = tbl["rows"][:MAX_ROWS]
    if not rows:
        return y + p.message("No finished quests yet", y + 2)
    cols = (54, 42, 38)
    top = _top([r["damage"] for r in rows])
    y += p.header(y, ["Dmg", "%", "DPS"], cols)
    for i, r in enumerate(rows):
        act = ("row", r["label"])
        y += p.row(
            y,
            {
                "label": r["label"],
                "local": r["local"],
                "rank": i + 1,
                "color": K.src_colors["h0"] if r["local"] else K.src_colors["h1"],
                "frac": r["damage"] / top if top else 0,
                "act": act,
                "cells": [cx.n(r["damage"]), "{:.1f}%".format(r["pct"]), "{:.1f}".format(r["dps"])],
            },
            cols,
        )
        p.tip(act, r["label"], "", rows=[("Quests", r["quests"]), ("Carts", r["carts"])])
    return y


def _power(r: dict[str, Any]) -> str:
    mots = [m for m in _as_list(r.get("mots")) if m]
    return "/".join(str(m) for m in mots) if r.get("known") and mots else ""


def view_attacks(p: Painter, st: State, cx: Ctx, y: float, src: str | None, ko_only: bool = False) -> float:
    if not src:
        return y + p.message("No local player", y + 2)
    allr = cx.memo("attacks", lambda: A.attacks(cx.log, cx.seg, src), cx.seg, src) or []
    rows = allr
    if ko_only:
        rows = sorted([r for r in rows if r["ko"] > 0], key=lambda r: -r["ko"])
    rows = rows[: MAX_ROWS + 4]
    if not rows:
        return y + p.message("No stun damage" if ko_only else "No attacks yet", y + 2)
    color = src_color(src)
    if not ko_only and any(r.get("ammo") is not None for r in rows):
        return _view_ammo(p, st, cx, y, rows, allr, color)
    cols = (54, 42) if cx.short_cols else (34, 54, 42)
    dmg_t = "Stun" if ko_only else "Dmg"
    y += p.header(y, [dmg_t, "%"] if cx.short_cols else ["Hits", dmg_t, "%"], cols, tips=_HDR_TIPS)
    key = "ko" if ko_only else "damage"
    top = _top([r[key] for r in rows])
    tot = sum(r["ko"] for r in rows) if ko_only else None
    for r in rows:
        t = "~" if r["est"] else ""
        act = ("row", r["key"])
        pct = (100.0 * r["ko"] / tot) if ko_only and tot else r["pct"]
        cells = [t + cx.n(r[key]), f"{pct:.1f}%"]
        if not cx.short_cols:
            cells.insert(0, "-" if r.get("dot") else str(r["hits"]))
        y += p.row(
            y,
            {"label": r["name"], "color": color, "act": act, "frac": r[key] / top if top else 0, "cells": cells},
            cols,
        )
        if r.get("dot"):
            p.tip(
                act,
                r["name"],
                "Damage over time, not hits",
                rows=[("Damage", t + cx.n(r[key])), ("Percent", f"{pct:.1f}%")],
            )
            continue
        pw = _power(r)
        rows = ([("Power", pw)] if pw else []) + _hit_rows(cx, r, t)
        if ko_only:
            rows.insert(0, ("Stun", cx.n(r["ko"])))
        p.tip(act, r["name"], "~ = estimated from partner's console" if r["est"] else "", rows=rows)
    return y


_HDR_TIPS = {
    "Hits": ("Hits", "Shots or attacks that hurt the monster"),
    "Avg": ("Avg", "Damage per hit"),
    "Dmg": ("Dmg", "Total damage dealt"),
    "Stun": ("Stun", "Damage that builds up the monster's stun"),
    "%": ("%", "Share of this hunter's damage"),
}


def _ammo_status(r: dict[str, Any]) -> str:
    return "   ".join(f"{A.STATUS_NAMES.get(k, k)} {v}" for k, v in sorted(_as_dict(r.get("status")).items()))


def _view_ammo(
    p: Painter,
    st: State,
    cx: Ctx,
    y: float,
    rows: list[dict[str, Any]],
    allr: list[dict[str, Any]],
    color: Sequence[float],
) -> Any:
    short = cx.short_cols
    cols = (52, 40) if short else (52, 40, 32, 32)
    y += p.header(y, ["Dmg", "%"] if short else ["Dmg", "%", "Hits", "Avg"], cols, tips=_HDR_TIPS)
    top = _top([r["damage"] for r in rows])
    for r in rows:
        t = "~" if r["est"] else ""
        act = ("row", r["key"])
        has = r["hits"] > 0
        sub = _ammo_status(r)
        cells = [t + cx.n(r["damage"]), "{:.0f}%".format(r["pct"])]
        if not short:
            cells += [
                str(r["hits"]) if has else "-",
                (str(round(r["avg"])) if r["avg"] is not None else "-") if has else "-",
            ]
        y += p.row(
            y,
            {
                "label": r["name"],
                "color": color,
                "act": act,
                "sub": (sub or None) if cx.status_inline else None,
                "frac": r["damage"] / top if top else 0,
                "cells": cells,
            },
            cols,
        )
        if r.get("dot"):
            p.tip(
                act,
                r["name"],
                "Damage over time, not hits",
                rows=[("Damage", t + cx.n(r["damage"])), ("Percent", "{:.1f}%".format(r["pct"]))],
            )
            continue
        p.tip(act, r["name"], "" if has else "No damage, status only", rows=_hit_rows(cx, r, t))
    return y


def _part_name(r: dict[str, Any], multi: bool) -> str:
    part = r["part"]
    n = f"Part {part}" if isinstance(part, int) and part >= 0 else "Other"
    return "{} {}".format(r["monster"][:10], n) if multi else n


def _cells_left(p: Painter, cols: Sequence[float], cells: Sequence[str]) -> float:
    ws = [c * K.col_scale for c in cols]
    if K.merge_cells and cells and p._header_titles and len(p._header_titles) == len(cells):
        m = K.merge_cells(p._header_titles, cells)
        if m is not None:
            ws = [p.measure(m, K.cell_text_size, True, role="num") + 6]
    return p.W - K.pad - 4 - sum(ws)


def view_parts(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    rows = cx.memo("parts", lambda: A.parts(cx.log, cx.seg), cx.seg) or []
    if not rows:
        return y + p.message("No hits yet", y + 2)
    multi = len({r["species"] for r in rows}) > 1
    cols = (54, 42, 30)
    top = _top([r["damage"] for r in rows])
    y += p.header(y, ["Dmg", "%", "Hits"], cols)
    for r in rows[: MAX_ROWS + 2]:
        act = ("drill", ("part", r["key"]))
        broken = r.get("broken")
        cnt = int(r.get("count") or 0)
        label = _part_name(r, multi)
        mx = fnum(r.get("max"))
        tag_s = None
        tag_fill = BLACK
        tag_a = 0.55
        if broken:
            tag_s = "Broken" + (f" x{int(cnt)}" if cnt > 1 else "")
            tag_fill, tag_a = K.tag_green, 0.95
        elif mx > 0 and fnum(r.get("dur")) < mx:
            tag_s = f"{int(fnum(r.get('dur')))} / {int(mx)}"
        cells = [cx.n(r["damage"]), "{:.1f}%".format(r["pct"]), str(r["hits"])]
        spec = {
            "label": label,
            "color": K.part_color or K.accent,
            "frac": r["damage"] / top if top else 0,
            "act": act,
            "cells": cells,
        }
        ry = y
        y += p.row(y, spec, cols)
        if tag_s:
            tx = K.pad + 7 + p.measure(label, K.row_text_size, False) + 6
            if tx + p.tag_w(tag_s, 10) <= _cells_left(p, cols, cells) - 6:
                p.tag(tx, ry + K.row_h / 2, tag_s, tag_fill, tag_a, 10)
        if mx > 0:
            frac = max(0.0, min(1.0, fnum(r.get("dur")) / mx))
            p.call("draw_dur", K.pad, ry, p.W - 2 * K.pad, K.row_h, frac)
        p.tip(
            act,
            label,
            "Click to see who hit it",
            rows=[
                ("Damage", cx.n(r["damage"])),
                ("Percent", "{:.1f}%".format(r["pct"])),
                ("Hits", cx.n(r["hits"])),
                ("Avg hit", cx.n(r["avg"])),
                ("Durability", f"{int(fnum(r.get('dur')))} / {int(mx)}" if mx > 0 else None),
                ("Broken", str(int(cnt)) if broken else None),
            ],
        )
    return y


def view_part_who(p: Painter, st: State, cx: Ctx, y: float, key: str | None) -> float:
    tbl = cx.memo("damage", lambda: A.damage_table(cx.log, cx.seg, cx.labels), cx.seg) or {"rows": []}
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for r in tbl["rows"]:
        pr = cx.memo("parts_src", lambda s=r["id"]: A.parts(cx.log, cx.seg, s), cx.seg, r["id"]) or []
        out.extend((r, x) for x in pr if x["key"] == key)
    if not out:
        return y + p.message("No hits on this part", y + 2)
    total = sum(x["damage"] for _, x in out)
    top = _top([x["damage"] for _, x in out])
    cols = (54, 42, 30)
    y += p.header(y, ["Dmg", "%", "Hits"], cols)
    for r, x in out:
        act = ("row", r["id"])
        y += p.row(
            y,
            _spec(
                cx,
                r,
                frac=x["damage"] / top if top else 0,
                act=act,
                cells=[cx.n(x["damage"]), "%.1f%%" % (100.0 * x["damage"] / total if total else 0), str(x["hits"])],
            ),
            cols,
            any_icon=any(o[0].get("weapon") for o in out),
        )
        p.tip(
            act,
            r["label"],
            "",
            rows=[("Damage", cx.n(x["damage"])), ("Hits", cx.n(x["hits"])), ("Avg hit", cx.n(x["avg"]))],
        )
    return y


def view_taken(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:

        def per(log: dict[str, Any], lab: dict[str, Any]) -> dict[str, dict[str, Any]]:
            return {
                _ident(lab, r["id"]): {
                    "taken": r["taken"],
                    "hits": r["hits"],
                    "heal": r["heal"],
                    "faints": r["faints"],
                    "max_hit": r["max_hit"],
                }
                for r in A.taken_table(log, "quest", lab)
            }

        agg = cx.memo("sess_taken", lambda: _agg_session(cx, per)) or {}
        rows = [dict(label=k, id="", local=False, dtps=0.0, **v) for k, v in agg.items()]
        local_names = {
            _ident(A.labels_of(r), s) for r in cx.session for s, v in A.labels_of(r).items() if v.get("local")
        }
        for r in rows:
            r["local"] = r["label"] in local_names
    else:
        rows = cx.memo("taken", lambda: A.taken_table(cx.log, cx.seg, cx.labels), cx.seg) or []
    rows = sorted(rows, key=lambda r: -r["taken"])
    if not rows or not any(r["taken"] or r["faints"] or r["heal"] for r in rows):
        return y + p.message("No damage taken", y + 2)
    cols = (50, 38, 28, 26)
    y += p.header(y, ["Taken", "DPS", "Hits", "Carts"], cols)
    top = _top([r["taken"] for r in rows])
    for r in rows:
        act = ("drill", ("taken", r["id"])) if r["id"] else ("row", r["label"])
        c = r["faints"]
        y += p.row(
            y,
            {
                "label": r["label"],
                "local": r["local"],
                "color": K.red if not r["local"] else K.src_colors["h0"],
                "frac": r["taken"] / top if top else 0,
                "act": act,
                "weapon": _as_dict(cx.labels.get(r["id"])).get("weapon") if r["id"] else None,
                "cells": [
                    cx.n(r["taken"]),
                    "{:.1f}".format(r["dtps"]) if r["dtps"] else "",
                    str(r["hits"]),
                    str(c) if c else "",
                ],
            },
            cols,
            any_icon=any(_as_dict(cx.labels.get(x["id"])).get("weapon") for x in rows if x["id"]),
        )
        p.tip(
            act,
            r["label"],
            "DPS = damage taken per second",
            rows=[
                ("Taken", cx.n(r["taken"])),
                ("Hits", cx.n(r["hits"])),
                ("Max hit", cx.n(r["max_hit"])),
                ("Healed", cx.n(r["heal"])),
                ("Carts", str(r["faints"]) if r["faints"] else None),
            ],
        )
    return y


def _ev_rows(p: Painter, y: float, evs: list[dict[str, Any]], cx: Ctx, rel: float | None = None) -> float:
    if not evs:
        return y + p.message("No events", y + 2)
    W = p.W
    right = W - K.pad - 4
    p.label("Time", K.pad + 6, y, 12)
    p.label("Monster", K.pad + 54, y, 12)
    p.label("Change", right - 40, y, 12, w=46, align="r")
    p.label("HP", right, y, 12, w=36, align="r")
    y += 13
    for e in evs:
        t = fnum(e.get("t"))
        ts = (("%+.1fs" % (t - rel)) if abs(t - rel) >= 0.05 else "0.0s") if rel is not None else fmt_time(t)
        d = fnum(e.get("d"))
        heal = e.get("kind") == "heal" or d > 0
        mname = cx.mon_name(e.get("m")) or "?"
        rh = 18
        p.rect(K.pad, y, W - 2 * K.pad, rh, K.ink, 0.05, 3)
        p.text(ts, K.pad + 6, y, rh, 10, False, K.dim, w=44)
        p.text(mname, K.pad + 54, y, rh, 10.5, False, K.txt if mname != "?" else K.dim, w=right - 90 - K.pad - 60)
        p.text(f"{int(d):+d}", right - 40, y, rh, 10.5, True, K.green if heal else K.red, w=46, align="r")
        p.text(str(int(fnum(e.get("hp")))), right, y, rh, 10.5, False, K.txt, w=36, align="r")
        y += rh + 2
    return y


def view_taken_drill(p: Painter, st: State, cx: Ctx, y: float, src: str | None) -> float:
    try:
        idx = int(str(src)[1:])
    except ValueError:
        return y + p.message("No events", y + 2)
    evs = [e for e in _as_list(cx.log.get("taken")) if isinstance(e, dict) and e.get("h") == idx][-12:]
    return _ev_rows(p, y, evs, cx)


def view_carts(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    rows = cx.memo("carts", lambda: A.carts(cx.log, cx.labels)) or []
    key = cx.seg_key() if cx.seg != "quest" else None
    rows = [(i, r) for i, r in enumerate(rows) if key is None or r.get("m") == key]
    if not rows:
        return y + p.message("No carts", y + 2)
    p.W - K.pad - 4
    for i, r in rows[: MAX_ROWS + 2]:
        act = ("drill", ("cart", i))
        mon = r.get("monster") or "?"
        y += p.row(
            y,
            {
                "label": r["label"],
                "local": r["local"],
                "color": K.red,
                "frac": 0.0,
                "act": act,
                "cells": [fmt_time(r["t"]), mon],
            },
            (46, 96),
        )
    return y


def view_cart_drill(p: Painter, st: State, cx: Ctx, y: float, idx: int | None) -> float:
    rows = cx.memo("carts", lambda: A.carts(cx.log, cx.labels)) or []
    if not isinstance(idx, int) or not 0 <= idx < len(rows):
        return y + p.message("No events", y + 2)
    r = rows[idx]
    evs = [e for e in _as_list(r.get("log")) if isinstance(e, dict)][-8:]
    p.text(
        "{} fainted at {}".format(r["label"], fmt_time(r["t"])),
        K.pad + 4,
        y,
        16,
        10,
        False,
        K.dim,
        w=p.W - 2 * K.pad - 8,
    )
    y += 18
    return _ev_rows(p, y, evs, cx, rel=r["t"])


def view_ko(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:

        def per(log: dict[str, Any], lab: dict[str, Any]) -> dict[str, dict[str, Any]]:
            return {_ident(lab, r["id"]): {"ko": r["ko"]} for r in A.ko_table(log, "quest", lab)}

        agg = cx.memo("sess_ko", lambda: _agg_session(cx, per)) or {}
        tot = sum(v["ko"] for v in agg.values())
        rows = sorted(
            [
                {
                    "id": "",
                    "label": k,
                    "local": False,
                    "ko": v["ko"],
                    "pct": round(100.0 * v["ko"] / tot, 1) if tot else 0,
                }
                for k, v in agg.items()
            ],
            key=lambda r: -r["ko"],
        )
    else:
        rows = cx.memo("ko", lambda: A.ko_table(cx.log, cx.seg, cx.labels), cx.seg) or []
    top = _top([r["ko"] for r in rows])
    cols = (54, 42)
    if rows:
        y += p.header(y, ["Stun", "%"], cols)
    else:
        y += p.message("No stun damage", y + 2, 24)
    for r in rows[:MAX_ROWS]:
        act = ("drill", ("koattacks", r["id"])) if r["id"] else ("row", r["label"])
        y += p.row(
            y,
            _spec(
                cx,
                r,
                label=r["label"],
                frac=r["ko"] / top if top else 0,
                act=act,
                color=src_color(r["id"]) if r["id"] else K.accent,
                cells=[cx.n(r["ko"]), "{:.1f}%".format(r["pct"])],
            ),
            cols,
            any_icon=any(_as_dict(cx.labels.get(x["id"])).get("weapon") for x in rows if x["id"]),
        )
        p.tip(act, r["label"], "Click for the attacks that stun")
    if not cx.is_session:
        key = cx.seg_key()
        stuns = cx.memo("stuns", lambda: A.stuns(cx.log, key if cx.seg != "quest" else None), cx.seg) or []
        stat = _as_dict(_as_dict(_as_dict(cx.log.get("monsters")).get(key)).get("status")).get("ko") if key else None
        y += 4
        if stat and fnum(stat.get("thr")) > 0:
            y += p.kv(y, "Buildup", f"{int(fnum(stat.get('acc')))} / {int(fnum(stat.get('thr')))}", 16)
        if stuns:
            times = ", ".join(_mmss(s["t"]) for s in stuns[:5])
            y += p.kv(y, "Stuns", f"{len(stuns)}   {times}", 16, K.txt)
        elif stat is not None:
            y += p.kv(y, "Stuns", "0", 16, K.dim)
    return y


def view_status(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    data = cx.memo("statuses", lambda: A.statuses(cx.log, cx.seg, cx.labels), cx.seg) or {"monster": {}, "rows": []}
    mon, rows = data.get("monster") or {}, data.get("rows") or []
    if not mon and not rows:
        return y + p.message("No status data", y + 2)
    key = cx.seg_key()
    if mon and cx.saved:
        p.text(cx.mon_name(key) or "Monster", K.pad + 2, y, 16, 10.5, True, K.txt)
        y += 18
    if any(mon.get(k) for k in ("poison", "ko", "s1", "s2", "s4")):
        y += p.header(y, ["Buildup", "Procs"], (60, 30))
    for slot in ("poison", "ko", "s1", "s2", "s4"):
        s = mon.get(slot)
        if not s:
            continue
        thr, acc = fnum(s.get("thr")), fnum(s.get("acc"))
        name = s.get("name") or A.STATUS_NAMES.get(slot, slot)
        color = K.status_colors.get(slot, K.accent)
        act = ("row", "st:" + slot)
        immune = thr <= 0
        cnt = int(fnum(s.get("count")))
        y += p.row(
            y,
            {
                "label": name,
                "color": color,
                "frac": 0 if immune else min(1.0, acc / thr),
                "act": act,
                "sub": "ACTIVE" if s.get("active") else None,
                "cells": ["immune" if immune else f"{int(acc)}/{int(thr)}", str(cnt) if cnt else ""],
            },
            (60, 30),
        )
        p.tip(act, name, f"Triggers at {int(thr)} buildup" if thr > 0 else "Immune")
    if rows:
        y += 4
        p.text("Buildup by hunter", K.pad + 2, y, 14, 9, False, K.dim)
        y += 14
        top = _top([sum(r.get(k, 0) for k in ("poison", "s2", "s4", "ko")) for r in rows])
        for r in rows[:6]:
            tot = sum(r.get(k, 0) for k in ("poison", "s2", "s4", "ko"))
            act = ("row", "sth:" + r["id"])
            y += p.row(
                y,
                _spec(cx, r, frac=tot / top if top else 0, act=act, cells=[cx.n(tot)]),
                (54,),
                any_icon=any(x.get("weapon") for x in [_as_dict(cx.labels.get(q["id"])) for q in rows]),
            )
            bits = [f"{A.STATUS_NAMES.get(k, k)} {cx.n(r[k])}" for k in ("poison", "ko", "s2", "s4") if r.get(k)]
            p.tip(act, r["label"], "  ".join(bits))
    return y


def view_activity(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    rows = cx.memo("activity", lambda: A.activity(cx.log, cx.seg, cx.labels), cx.seg) or []
    if not rows:
        return y + p.message("No hits yet", y + 2)
    cols = (46, 62)
    y += p.header(y, ["Active", "Weapon out"], cols)
    any_icon = any(_as_dict(cx.labels.get(r["id"])).get("weapon") for r in rows)
    for r in rows:
        act = ("row", r["id"])
        drawn = r.get("drawn_pct")
        w = _as_dict(cx.labels.get(r["id"])).get("weapon")
        y += p.row(
            y,
            _spec(
                cx,
                r,
                weapon=w,
                frac=r["active_pct"] / 100.0,
                act=act,
                cells=["{:.0f}%".format(r["active_pct"]), f"{drawn:.0f}%" if drawn is not None else "-"],
            ),
            cols,
            any_icon=any_icon,
        )
        t0, t1 = cx.memo("win", lambda: A.seg_window(cx.log, cx.seg), cx.seg)
        p.tip(act, r["label"], "", rows=[("Active", f"{int(r['active_s'])}s of {int(max(0, t1 - t0))}s")])
    y += 4
    key = cx.seg_key() if cx.seg != "quest" else None
    fh = cx.memo("first_hit", lambda: A.first_hit(cx.log, key), cx.seg)
    if fh:
        y += p.kv(y, "First hit", "{}   {}".format(cx.label(fh["src"]), _mmss(fh["t"])), 16)
    kb = cx.memo("kb", lambda: A.killing_blows(cx.log)) or []
    for k in kb[:3]:
        if key is None or k["m"] == key:
            y += p.kv(y, "Killing blow", "{}   {}".format(cx.label(k["src"]), k.get("name") or "?"), 16)
    return y


def view_areas(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    rows = cx.memo("areas", lambda: A.areas(cx.log, cx.seg), cx.seg) or []
    if not rows:
        return y + p.message("No hits yet", y + 2)
    cols = (54, 42, 30)
    y += p.header(y, ["Dmg", "%", "Hits"], cols)
    top = _top([r["damage"] for r in rows])
    for r in rows[:MAX_ROWS]:
        act = ("row", "a{}".format(r["sec"]))
        lab = area_label(r["sec"]) or (f"Area {int(r['sec'])}" if r["sec"] else "Unknown")
        y += p.row(
            y,
            {
                "label": lab,
                "color": K.accent,
                "frac": r["damage"] / top if top else 0,
                "act": act,
                "cells": [cx.n(r["damage"]), "{:.1f}%".format(r["pct"]), str(r["hits"])],
            },
            cols,
        )
    return y


def _graph(p: Painter, x: float, y: float, w: float, h: float) -> None:
    p.rect(x, y, w, h, K.track, 0.35, 0)
    for f in (0.25, 0.5, 0.75):
        p.line(x, y + h * f, x + w, y + h * f, K.ink, 0.10, 0.6)


def _event_mark(p: Painter, kind: str, x: float, y: float, color: Any) -> None:
    if not p.draw:
        return
    cr = p.cr
    cr.new_path()
    if kind == "break":
        cr.move_to(x, y - 4)
        cr.line_to(x + 4, y)
        cr.line_to(x, y + 4)
        cr.line_to(x - 4, y)
        cr.close_path()
    elif kind == "stun":
        cr.rectangle(x - 3, y - 3, 6, 6)
    else:
        cr.arc(x, y, 3.2, 0, 2 * math.pi)
    set_rgba(cr, color, 1.0)
    cr.fill_preserve()
    set_rgba(cr, BLACK, 0.8)
    cr.set_line_width(1)
    cr.stroke()


LEGEND_KINDS = (
    ("break", "Break"),
    ("stun", "Stun"),
    ("poison", "Poison"),
    ("s2", "Sleep"),
    ("s4", "Paralysis"),
    ("s1", "Tranq"),
)


def _timeline_legend(p: Painter, x: float, y: float, present: set[str], cart: bool, rage: bool) -> None:
    items = [(k, n) for k, n in LEGEND_KINDS if k in present]
    if cart:
        items.append(("cart", "Cart"))
    if rage:
        items.append(("rage", "Enraged"))
    lx = x
    cy = y + 7
    limit = p.W - K.pad
    for k, name in items:
        gw = {"break": 8, "stun": 6, "cart": 8, "rage": 8}.get(k, 6.4)
        nw = p.measure(name, 10, False)
        if lx + gw + 4 + nw > limit:
            break
        if k in K.event_colors:
            _event_mark(p, k, lx + gw / 2, cy, K.event_colors[k])
        elif k == "cart":
            p.tri(lx + 4, cy - 0.5, K.red, 1.0, 4)
        else:
            p.rect(lx, cy - 4, 8, 8, K.red, 0.35, 0)
        lx += gw + 4
        p.text(name, lx, y, 14, 10, False, K.dim)
        lx += nw + 12


def view_timeline(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    key = cx.seg_key()
    tl = cx.memo("timeline", lambda: A.timeline(cx.log, key, cx.labels), key) if key else None
    if not tl or not tl["hp"] or not key:
        return y + p.message("No timeline data", y + 2)
    W = p.W
    gx, gw = K.pad + 26, W - 2 * K.pad - 30
    t0, t1 = tl["t0"], max(tl["t1"], tl["t0"] + 1.0)
    span = t1 - t0

    def tx(t: float) -> float:
        return gx + gw * max(0.0, min(1.0, (t - t0) / span))

    mon = _as_dict(_as_dict(cx.log.get("monsters")).get(key))
    p.text(str(mon.get("name") or "Monster"), K.pad + 2, y, 16, 10.5, True, K.txt, w=W - 2 * K.pad - 100)
    rs = cx.memo("rage", lambda: A.rage_stats(cx.log, key), key) or {}
    rtxt = (
        f"Enraged {rs['uptime_pct']:.0f}%   {int(rs['count'])}x   avg {rs['mean_s']:.0f}s"
        if rs.get("count")
        else "Never enraged"
    )
    p.text(rtxt, W - K.pad - 2, y, 16, 9.5, False, K.red if rs.get("count") else K.dim, align="r")
    y += 18
    h1 = 104
    _graph(p, gx, y, gw, h1)

    def yv(v: float, y0: float = y) -> float:
        return y0 + h1 - 6 - (h1 - 12) * max(0.0, min(100.0, v)) / 100.0

    for lab, v in (("100%", 100), ("50%", 50), ("0%", 0)):
        p.text(lab, gx - 3, yv(v) - 5, 10, 9, False, K.dim, 1.0, align="r")
    for a, b in tl["rage"]:
        p.rect(tx(a), y, max(1.0, tx(b) - tx(a)), h1, K.red, 0.22, 0)
    ticks = cx.memo(
        "ticks",
        lambda: sorted(
            {
                (round(tx(fnum(h.get("t")))), h.get("src"))
                for h in _as_list(cx.log.get("hits"))
                if h.get("m") == key and not h.get("pre")
            },
            key=lambda a: a[0],
        ),
        key,
        int(gw),
    )
    for px, s in ticks:
        p.line(px, y + h1 - 5, px, y + h1 - 1, src_color(s), 0.5, 1)
    if p.draw:
        cr = p.cr
        pts = [(tx(t), yv(v)) for t, v in tl["hp"]]
        cr.move_to(pts[0][0], y + h1 - 6)
        for q in pts:
            cr.line_to(*q)
        cr.line_to(pts[-1][0], y + h1 - 6)
        cr.close_path()
        set_rgba(cr, hp_color(tl["hp"][-1][1]), 0.14)
        cr.fill()
        p.cumulative_line(pts, hp_color(max(15, tl["hp"][-1][1])), 0.95, 1.5)
    faints = [ft for ft in tl["faints"] if t0 <= ft <= t1]
    for ft in faints:
        p.line(tx(ft), y + 2, tx(ft), y + h1 - 2, K.red, 0.8, 1)
        p.tri(tx(ft), y + 4, K.red, 1.0, 3)
    if tl.get("death_t") is not None:
        p.line(tx(tl["death_t"]), y + 2, tx(tl["death_t"]), y + h1 - 2, K.green, 0.9, 1.2)
    present: set[str] = set()
    for e in _as_list(mon.get("events")):
        if isinstance(e, (list, tuple)) and len(e) >= 2 and e[1] in K.event_colors and t0 <= fnum(e[0]) <= t1:
            _event_mark(p, e[1], tx(fnum(e[0])), yv(_hp_at(tl["hp"], fnum(e[0]))), K.event_colors[e[1]])
            present.add(e[1])
    y += h1 + 5
    _timeline_legend(p, gx, y, present, bool(faints), bool(tl["rage"]))
    y += 20
    h2 = 56
    _graph(p, gx, y, gw, h2)
    hunters = [s for s in tl["cum"] if tl["cum"][s] and _as_dict(cx.labels.get(s)).get("kind") in ("player", "comrade")]
    mx = max([tl["cum"][s][-1][1] for s in hunters] or [1])
    order = sorted(hunters, key=lambda s: -tl["cum"][s][-1][1])
    for s in order:
        pts = [(gx, y + h2 - 2)]
        last = 0
        for t, v in tl["cum"][s]:
            pts.append((tx(t), y + h2 - 2 - (h2 - 6) * last / mx))
            pts.append((tx(t), y + h2 - 2 - (h2 - 6) * v / mx))
            last = v
        pts.append((gx + gw, pts[-1][1]))
        loc = bool(_as_dict(cx.labels.get(s)).get("local"))
        p.cumulative_line(pts, src_color(s), 1.0, 1.8 if loc else 1.2)
    y += h2 + 2
    for i, t in enumerate((t0, t0 + span / 2, t1)):
        lx = gx if i == 0 else (gx + gw / 2 - 20 if i == 1 else gx + gw - 40)
        p.text(
            _mmss(t),
            lx if i != 2 else gx + gw,
            y,
            12,
            9.5,
            False,
            K.dim,
            w=40 if i != 2 else None,
            align="l" if i == 0 else ("c" if i == 1 else "r"),
        )
    y += 14
    qt = cx.memo("qtimes", lambda: A.quest_times(cx.log), "q")
    if qt:
        p.text(
            "Search {}   Fight {}".format(_mmss(qt["search_s"]), _mmss(qt["fight_s"])),
            K.pad + 2,
            y,
            16,
            9.5,
            False,
            K.dim,
        )
        y += 18
    lx = K.pad + 2
    for s in order[:4]:
        lab = cx.label(s)
        tot = cx.n(tl["cum"][s][-1][1])
        lw = p.measure(lab, 10, False)
        vw = p.measure(tot, 10, True)
        if lx + 11 + lw + 4 + vw > W - K.pad:
            break
        p.rect(lx, y + 4.5, 7, 7, src_color(s), 1.0, 0)
        p.text(lab, lx + 11, y, 16, 10, False, K.txt, 0.85)
        p.text(tot, lx + 11 + lw + 4, y, 16, 10, True, K.txt)
        lx += 11 + lw + 4 + vw + 12
    y += 18
    return y


def _hp_at(hp: list[Any], t: float) -> float:
    last = hp[0][1]
    for pt, v in hp:
        if pt > t:
            break
        last = v
    return last


def view_hits(p: Painter, st: State, cx: Ctx, y: float, live: bool) -> float:
    snap = st["snap"]
    W = p.W
    hits: list[dict[str, Any]]
    if cx.saved:
        hs = [h for h in _as_list(cx.log.get("hits")) if isinstance(h, dict) and not h.get("pre")][-HITS_ROWS:]
        hits = [
            {
                "t": h.get("t"),
                "source": h.get("src"),
                "label": cx.label(h.get("src")),
                "weapon": _as_dict(cx.labels.get(h.get("src"))).get("weapon"),
                "raw": h.get("raw"),
                "dmg": h.get("dmg"),
                "crit": h.get("crit"),
                "synced": h.get("syn"),
                "part": h.get("part"),
                "ammo": h.get("ammo"),
            }
            for h in hs
        ]
        local_ids = {k for k, v in cx.labels.items() if v.get("local")}
    else:
        if snap["status"] in ("no_emulator", "no_game", "unsupported"):
            return y + p.message(
                {"no_emulator": "PPSSPP not running", "no_game": "No game loaded", "unsupported": "Unsupported game"}[
                    snap["status"]
                ],
                y + 2,
                30,
            )
        hits = snap["hits"][-HITS_ROWS:]
        local_ids = {s.get("id") for s in snap["sources"] if s.get("local")}
    hdr = 14
    right = W - K.pad - 4
    p.text("Time", K.pad + 4, y, hdr, 9, False, K.dim)
    p.text("Source", K.pad + 52, y, hdr, 9, False, K.dim)
    p.text("Raw", right - 88, y, hdr, 9, False, K.dim, w=44, align="r")
    p.text("Dmg", right - 34, y, hdr, 9, False, K.dim, w=50, align="r")
    p.text("Part", right, y, hdr, 9, False, K.dim, w=24, align="r")
    y += hdr
    rh = 17
    for j, h in enumerate(hits):
        ry = y + j * rh
        sid = h.get("source")
        c = src_color(sid)
        crit = h.get("crit") == 1 or (h.get("crit") not in (0, -1, None, False) and bool(h.get("crit")))
        p.text(fmt_time(h.get("t")), K.pad + 4, ry, rh, 10.5, False, K.dim)
        if h.get("weapon"):
            p.icon(h["weapon"], K.pad + 50, ry, rh, c, 1.0)
        else:
            p.rect(K.pad + 55, ry + 5, 4, 7, c, 1.0, 1)
        am = ammo_short(h.get("ammo")) if isinstance(h.get("ammo"), int) else None
        p.name(str(h.get("label", "?")), K.pad + 68, ry, rh, 10.5, sid in local_ids, 60 if am else 90)
        if am:
            p.text(am, right - 118, ry, rh, 9, False, K.dim, w=52, align="r")
        raw_txt = "est." if h.get("synced") else (f"({int(fnum(h.get('raw')))})" if fnum(h.get("raw")) else "")
        p.text(raw_txt, right - 88, ry, rh, 9.5, False, K.dim, w=44, align="r")
        p.text(
            str(int(fnum(h.get("dmg")))), right - 34, ry, rh, 10.5, True, K.amber if crit else K.txt, w=50, align="r"
        )
        part = h.get("part")
        p.text(
            f"#{int(part)}" if isinstance(part, (int, float)) and part >= 0 else "-",
            right,
            ry,
            rh,
            10,
            False,
            K.dim,
            w=24,
            align="r",
        )
    if not hits:
        p.text("No hits yet" if live else "-", K.pad + 4, y, 22, 10.5, False, K.dim)
        return y + 22
    return y + len(hits) * rh


SHORT = {"Damage": "Dmg", "Avg hit": "Avg", "Max hit": "Max", "Crit %": "Crit", "Active %": "Active"}


def view_compare(p: Painter, st: State, cx: Ctx, y: float) -> float:
    if cx.is_session:
        return _not_session(p, y)
    players = [k for k, v in cx.labels.items() if v.get("kind") == "player"]
    a = cx.local
    others = [k for k in players if k != a]
    if a is None or not others:
        return y + p.message("Needs two players", y + 2)
    b = cast(str, st.get("compare_with"))
    if b not in others:
        b = cast(str, others[0])
        st["compare_with"] = b
    nxt = others[(others.index(b) + 1) % len(others)]
    rows = cx.memo("compare", lambda: A.compare(cx.log, cx.seg, a, b, cx.labels), cx.seg, a, b) or []
    act = ("cycle_compare", nxt)
    W = p.W
    cw = 72
    xb = W - K.pad - 4
    xa = xb - cw - 12
    p.rect(K.pad, y, W - 2 * K.pad, 22, K.ink, 0.11 if act == p.hover else 0.05, 3)
    p.region(K.pad, y, W - K.pad, y + 22, act)
    p.text("vs", K.pad + 8, y, 22, 10, False, K.dim)
    p.text(cx.label(a), xa, y, 21, 10.5, True, K.txt, w=cw, align="r")
    p.text(cx.label(b), xb - (12 if len(others) > 1 else 0), y, 21, 10.5, True, K.txt, w=cw - 8, align="r")
    if len(others) > 1:
        p.text("\u21bb", xb, y, 21, 10.5, True, K.dim, w=12, align="r")
    p.rect(xa - cw, y + 19, cw, 2, src_color(a), 0.95, 1)
    p.rect(xb - cw, y + 19, cw, 2, src_color(b), 0.95, 1)
    p.tip(act, f"Click to compare with {cx.label(nxt)}" if len(others) > 1 else "Only one other player", "")
    y += 26
    lower_better = ("Taken", "Carts")
    fmts = {
        "Damage": cx.n,
        "Hits": cx.n,
        "Max hit": cx.n,
        "Stun": cx.n,
        "Taken": cx.n,
        "Carts": lambda v: str(int(v)),
        "DPS": lambda v: f"{v:.1f}",
        "Avg hit": lambda v: f"{v:.1f}",
        "Crit %": lambda v: f"{v:.0f}%",
        "Active %": lambda v: f"{v:.0f}%",
    }
    for name, va, vb in rows:
        f = fmts.get(name, str)
        better = 0
        if va != vb:
            better = (1 if va > vb else 2) if name not in lower_better else (1 if va < vb else 2)
        p.rect(K.pad, y, W - 2 * K.pad, 17, K.ink, 0.04, 3)
        p.text(SHORT.get(name, name), K.pad + 8, y, 17, 10.5, False, K.dim)
        p.text(
            f(va),
            xa,
            y,
            17,
            10.5,
            better == 1,
            K.txt if better != 2 else K.dim,
            1.0 if better == 1 else 0.75,
            w=cw,
            align="r",
        )
        p.text(
            f(vb),
            xb,
            y,
            17,
            10.5,
            better == 2,
            K.txt if better != 1 else K.dim,
            1.0 if better == 2 else 0.75,
            w=cw,
            align="r",
        )
        y += 19
    return y


def _spark(p: Painter, x: float, y: float, w: float, h: float, vals: Sequence[float], color: tuple[float, ...]) -> None:
    if len(vals) < 2:
        return
    lo, hi = min(vals), max(vals)
    rng = max(hi - lo, 1e-6)
    pts = [(x + w * i / (len(vals) - 1), y + h - 2 - (h - 4) * (v - lo) / rng) for i, v in enumerate(vals)]
    p.cumulative_line(pts, color, 0.9, 1.3)
    p.rect(pts[-1][0] - 2, pts[-1][1] - 2, 4, 4, color, 1.0, 2)


def _species_name(st: State, cx: Ctx, sp: str | None) -> str:
    for m in _as_list(st["snap"].get("monsters")):
        if m.get("species") == sp and m.get("name"):
            return m["name"]
    for h in st.get("history_all") or st.get("history") or []:
        ts, tn = _as_list(h.get("target_species")), _as_list(h.get("targets"))
        if sp in ts and len(tn) > ts.index(sp):
            return tn[ts.index(sp)]
    return "Target"


def view_history(p: Painter, st: State, cx: Ctx, y: float, live: bool) -> float:
    W = p.W
    full = st.get("history_all") or st.get("history") or []
    allh = [h for h in full if isinstance(h, dict)]
    off = history.clamp_off(st.get("hist_off", 0), len(allh), HISTORY_ROWS)
    hist = allh[off : off + HISTORY_ROWS]
    sp = None
    for m in _as_list(st["snap"].get("monsters")):
        if m.get("large", True) and m.get("species") is not None:
            sp = m["species"]
            break
    if sp is None and full:
        ts = _as_list(full[0].get("target_species"))
        sp = ts[0] if ts else None
    if sp is not None:
        runs = cx.memo("runs", lambda: A.species_runs(full, sp), sp, len(full), id(full[0]) if full else 0) or []
        if runs:
            clears = [
                r["duration_s"]
                for r in runs
                if r.get("outcome") == "clear" and not r.get("partial") and r["duration_s"] > 0
            ]
            name = _species_name(st, cx, sp)
            bits = [f"{len(runs)} run{'' if len(runs) == 1 else 's'}"]
            if clears:
                bits.append(f"best {_mmss(min(clears))}")
            bits.append("last {}".format(_mmss(runs[-1]["duration_s"])))
            p.text("{}   {}".format(name, "   ".join(bits)), K.pad + 4, y, 16, 10, False, K.txt, w=W - 2 * K.pad - 8)
            y += 17
            if len(clears) >= 2:
                _spark(p, K.pad + 4, y, W - 2 * K.pad - 8, 16, clears[-12:], K.accent)
                y += 20
            y += 3
    rh = 32
    best = cx.memo("hist_best", lambda: history.best_clear_ids(allh), len(allh), id(full[0]) if full else 0) or {}
    icons_on = any(isinstance(x, dict) and x.get("weapon") for h in hist for x in (h.get("players") or []))
    for i, h in enumerate(hist):
        ry = y + i * rh
        act = ("open_saved", h.get("id"))
        if act == p.hover:
            p.rect(K.pad, ry, W - 2 * K.pad, rh - 1, K.ink, 0.08, 0)
        p.region(K.pad, ry, W - K.pad, ry + rh, act)
        try:
            when = datetime.fromisoformat(str(h.get("started"))).strftime("%b %d %H:%M")
        except ValueError:
            when = str(h.get("id", ""))[:11]
        tg = ", ".join(str(t) for t in (h.get("targets") or [])) or "?"
        qid = h.get("id")
        arm = st.get("confirm") == ("delete", qid)
        o, _ = A.outcome_word(
            {"outcome": h.get("outcome") or "ended", "captured": h.get("captured"), "partial": h.get("partial")}
        )
        part = bool(h.get("partial"))
        ocol = K.outcome_colors.get(o, K.dim)
        p.rect(K.pad, ry, 3, rh - 1, ocol, 0.95, 0)
        ds = _mmss(fnum(h.get("duration_s")))
        dw = p.measure(ds, 12, True) + 2
        right = W - K.pad - 4
        p.text(ds, right, ry, 16, 12, True, K.txt, align="r")
        left_lim = right - dw
        hw = history.history_word(h, best)
        if hw:
            ww = p.measure(hw[1], 9.5, True) + 2
            wcol = K.accent if hw[0] == "best" else K.outcome_colors.get(hw[0], K.dim)
            p.text(hw[1], right - dw - 8, ry, 16, 9.5, True, wcol, align="r")
            left_lim = right - dw - 8 - ww
        tgw = left_lim - 8 - (K.pad + 9)
        if h.get("note"):
            tw = p.measure(tg, 11, True) + 8
            if tgw - tw > 40:
                p.text(str(h["note"]), K.pad + 9 + tw, ry, 16, 9.5, False, K.dim, 0.9, w=tgw - tw)
                tgw = tw
        p.text(tg, K.pad + 9, ry, 16, 11, True, alpha=0.55 if part else 1.0, w=tgw)
        me = _my_player([x for x in (h.get("players") or []) if isinstance(x, dict)], st)
        bx = K.pad + 9
        wk = me.get("weapon") if me else None
        if wk:
            p.icon(wk, bx, ry + 15, 15, src_color("h0"), 1.0, 13)
        if icons_on:
            bx += 17
        limit = W - K.pad - (58 if arm else 40)
        p.text(when, bx, ry + 15, 15, 10, False, K.dim, w=max(0, limit - bx))
        bx += p.measure(when, 10, False) + 10
        parts: list[tuple[str, Any, float]] = []
        if me:
            stats = "{} dmg ({:.0f}%)   {:.1f} DPS".format(
                cx.n(me.get("damage")), fnum(me.get("pct")), fnum(me.get("dps"))
            )
            parts.append((stats, K.txt, 0.55 if part else 0.85))
        nc = int(fnum(h.get("carts")))
        if nc > 0:
            parts.append((f"{nc} cart" + ("" if nc == 1 else "s"), K.red, 1.0))
        gap = p.measure("   ", 10, False)
        for j, (txt, col, al) in enumerate(parts):
            if j:
                bx += gap
            tw = p.measure(txt, 10, False)
            if bx + tw > limit:
                break
            p.text(txt, bx, ry + 15, 15, 10, False, col, al)
            bx += tw
        _history_buttons(p, st, h, ry, arm)
        p.rect(K.pad, ry + rh - 1, W - 2 * K.pad, 1, K.dim, 0.15, 0)
    y += len(hist) * rh
    if not hist:
        p.text("No saved quests", K.pad + 4, y, 26, 11, False, K.dim)
        y += 26
    if len(allh) > HISTORY_ROWS:
        y = _history_pager(p, y, off, len(allh))
    line = history.session_line(
        cx.memo("sess_tab", lambda: A.session_table(st.get("session") or []), len(st.get("session") or []))
    )
    if line:
        n, dmg, dps, carts = line
        session_act = ("open_session",)
        if session_act == p.hover:
            p.rect(K.pad, y, W - 2 * K.pad, 22, K.ink, 0.08, 3)
        p.region(K.pad, y, W - K.pad, y + 22, session_act)
        p.text("Session", K.pad + 4, y, 22, 10.5, True, K.accent)
        bits = [f"{int(n)} quest{'' if n == 1 else 's'}", f"{cx.n(dmg)} dmg", f"{fnum(dps):.1f} DPS"]
        if carts:
            bits.append(f"{int(carts)} cart{'' if carts == 1 else 's'}")
        p.text("   ".join(bits), K.pad + 4 + 52, y, 22, 10, False, K.txt, 0.85, w=W - 2 * K.pad - 8 - 52)
        y += 22
    return y


def _history_buttons(p: Painter, st: State, h: dict[str, Any], ry: float, arm: bool) -> None:
    W, qid = p.W, h.get("id")
    r, by = W - K.pad, ry + 14
    if arm:
        act = ("delete", qid)
        p.text("Delete?", r - 4, ry + 15, 15, 9.5, True, K.outcome_colors.get("fail", K.accent), align="r")
        p.region(r - 56, by, r, ry + 31, act)
        return
    pin = ("pin", qid)
    pinned = bool(h.get("pinned"))
    cx_, cy_ = r - 29, ry + 22.5
    if pin == p.hover:
        p.rect(cx_ - 8, by, 16, 17, K.ink, 0.1, 0)
    p.rect(cx_ - 3.5, cy_ - 3.5, 7, 7, K.accent if pinned else K.dim, 1.0 if pinned else 0.35, 0)
    p.region(cx_ - 9, by, cx_ + 9, ry + 31, pin)
    p.tip(pin, "Keep" if not pinned else "Kept", "Never deleted" if pinned else "Protect from delete and cleanup")
    d = ("delete", qid)
    dx, dy = r - 10, ry + 22.5
    if d == p.hover:
        p.rect(dx - 8, by, 16, 17, K.ink, 0.1, 0)
    p.line(dx - 3, dy - 3, dx + 3, dy + 3, K.dim, 0.7, 1.2)
    p.line(dx - 3, dy + 3, dx + 3, dy - 3, K.dim, 0.7, 1.2)
    p.region(dx - 9, by, dx + 9, ry + 31, d)
    p.tip(d, "Delete", "Moves it to the trash folder")


def _history_pager(p: Painter, y: float, off: int, total: int) -> float:
    W = p.W
    h = 20
    prev, nxt = ("hist_page", -1), ("hist_page", 1)
    for act, cxp, sign, ok in ((prev, K.pad + 18, -1, off > 0), (nxt, W - K.pad - 18, 1, off + HISTORY_ROWS < total)):
        if not ok:
            continue
        if act == p.hover:
            p.rect(cxp - 16, y + 1, 32, h - 2, K.ink, 0.1, 3)
        yc = y + h / 2
        p.line(cxp - 2 * sign, yc - 4, cxp + 2 * sign, yc, K.txt, 0.8, 1.4)
        p.line(cxp + 2 * sign, yc, cxp - 2 * sign, yc + 4, K.txt, 0.8, 1.4)
        p.region(cxp - 16, y, cxp + 16, y + h, act)
    p.text(history.page_label(off, total, HISTORY_ROWS), 0, y, h, 9.5, False, K.dim, w=W, align="c")
    return y + h


def _my_player(players: list[dict[str, Any]], state: State) -> dict[str, Any] | None:
    for x in players:
        if x.get("local") is True:
            return x
    if any("local" in x for x in players):
        return None
    lab = state.get("local_label")
    for x in players:
        if x.get("label") in (lab, "You"):
            return x
    return players[0] if players else None


def _cut(p: Painter, s: str, size: float, bold: bool, maxw: float) -> str:
    if p.measure(s, size, bold) <= maxw:
        return s
    while len(s) > 1 and p.measure(s + "...", size, bold) > maxw:
        s = s[:-1]
    return s.rstrip(" /+,") + "..."


def _effect_color(c: dict[str, Any]) -> tuple[float, ...]:
    if c["negative"]:
        return K.dim
    if not c["effects"]:
        return K.dim
    return K.green if c["effects"][0][0] != 2 and c["effects"][0][0] < 5 else K.txt


def _food_tip(p: Painter, act: Action, c: dict[str, Any]) -> None:
    if c["same"]:
        p.tip(act, kitchen.combo_names(c), c["effect"])
    else:
        p.tip(act, " / ".join(c["left"]) + "  +", " / ".join(c["right"]) + "   " + c["effect"])


def view_food(p: Painter, st: State, cx: Ctx, y: float) -> float:
    W = p.W
    k = st["snap"].get("kitchen") if isinstance(st["snap"].get("kitchen"), dict) else None
    if st["snap"].get("status") == "quest":
        return y + p.message("Not available during a quest", y + 2, 26)
    if not k or not k.get("combos"):
        return y + p.message("Open the Felyne Kitchen in the village", y + 2, 26)
    if st.get("food_style") in food_ui.VIEWS:
        return food_ui.VIEWS[st["food_style"]](p, st, k, y)
    inner = W - 2 * K.pad - 8
    x0 = K.pad + 4
    p.text(_cut(p, kitchen.chef_line(k["chefs"]), 11.5, True, inner), x0, y, 18, 11.5, True, K.txt)
    y += 19
    for c in k["chefs"]:
        if c.get("on_duty"):
            p.text(_cut(p, kitchen.whim_text(c), 9, False, inner), x0, y, 14, 9, False, K.dim)
            y += 14
    y += 3
    best = k["combos"][0]
    bw = p.measure("Best", 10, True) + 10
    eff_w = 118
    p.text("Best", x0, y, 20, 10, True, K.accent)
    p.text(best["effect"], W - K.pad - 4, y, 20, 11, True, _effect_color(best), w=eff_w, align="r")
    p.text(
        _cut(p, kitchen.combo_names(best), 10.5, False, inner - bw - p.measure(best["effect"], 11, True) - 14),
        x0 + bw,
        y,
        20,
        10.5,
        False,
        K.txt,
    )
    p.region(K.pad, y, W - K.pad, y + 20, ("food", 0))
    _food_tip(p, ("food", 0), best)
    y += 22
    p.rect(K.pad, y, W - 2 * K.pad, 1, K.dim, 0.18, 0)
    y += 4
    rh = 18
    for i, c in enumerate(k["combos"]):
        act = ("food", i + 1)
        if act == p.hover:
            p.rect(K.pad, y, W - 2 * K.pad, rh, K.ink, 0.08, 3)
        a = 0.5 if c["negative"] else 1.0
        p.text(
            _cut(p, kitchen.combo_names(c), 10.5, False, inner - p.measure(c["effect"], 10.5, True) - 14),
            x0,
            y,
            rh,
            10.5,
            False,
            K.dim if c["negative"] else K.txt,
            a,
        )
        p.text(c["effect"], W - K.pad - 4, y, rh, 10.5, True, _effect_color(c), a, w=eff_w, align="r")
        p.region(K.pad, y, W - K.pad, y + rh, act)
        _food_tip(p, act, c)
        y += rh
    return y + 2
