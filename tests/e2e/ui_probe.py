import contextlib
import json
import os
import re
from dataclasses import dataclass, field

import cairo

from mhfu_meter.ui import app as A
from mhfu_meter.ui import paint, tooltip, views
from mhfu_meter.ui import uistate as U

WIDTH = 320


class _Cfg:
    numbers = "full"
    rank_numbers = False
    theme = "glassmin_a"


def theme():
    return _Cfg.theme


@contextlib.contextmanager
def use_theme(name):
    old, _Cfg.theme = _Cfg.theme, name
    try:
        yield
    finally:
        _Cfg.theme = old


@dataclass
class Item:
    kind: str
    text: str
    left: float
    y: float
    h: float
    w: float = None
    align: str = "l"
    bold: bool = False
    size: float = 11
    role: str = None
    ellipsized: bool = False
    chip: bool = False
    view: str = ""

    def __repr__(self):
        return "{}({!r} @{:.0f},{:.0f}{}{})".format(
            self.kind,
            self.text,
            self.left,
            self.y,
            " bold" if self.bold else "",
            " CLIPPED" if self.ellipsized else "",
        )


@dataclass
class Row:
    y: float
    items: list = field(default_factory=list)

    @property
    def texts(self):
        return sorted((i for i in self.items if i.kind == "text"), key=lambda i: i.left)

    @property
    def icons(self):
        return [i for i in self.items if i.kind == "icon"]

    def strings(self):
        return [i.text for i in self.texts]

    def __repr__(self):
        return "Row(y={:.0f} {}{})".format(
            self.y,
            self.strings(),
            " icons=%s" % [i.text for i in self.icons] if self.icons else "",
        )


def rows(items):
    by = {}
    for it in items:
        by.setdefault(round(it.y, 1), Row(round(it.y, 1))).items.append(it)
    return [by[k] for k in sorted(by)]


def row_with(items, label, exact=True, nth=0):
    n = 0
    for r in rows(items):
        for t in r.texts:
            if t.text == label or (not exact and label in t.text):
                if n == nth:
                    return r
                n += 1
    return None


def find(items, pred):
    return [i for i in items if pred(i)]


def strings(items):
    return [i.text for i in items if i.kind == "text"]


class _Capture:
    def __init__(self):
        self.items = []
        self.view = ""
        self.on = False
        self._chip = False


@contextlib.contextmanager
def capturing():
    cap = _Capture()
    P = paint.Painter
    o_text, o_icon, o_chip = P.text, P.icon, P.chip

    def text(self, s, x, y, h, size=11, bold=False, color=None, alpha=1.0, w=None, align="l", role=None, spacing=0.0):
        before = len(self.clipped)
        o_text(self, s, x, y, h, size, bold, color, alpha, w, align, role, spacing)
        if cap.on:
            width = w if w is not None else self.measure(s, size, bold, role, spacing) + 2
            left = x - width if align == "r" else x
            if align == "c" and w is not None:
                left = x
            cap.items.append(
                Item(
                    "text",
                    str(s),
                    left,
                    y,
                    h,
                    w,
                    align,
                    bool(bold),
                    size,
                    role,
                    len(self.clipped) > before,
                    cap._chip,
                    cap.view,
                )
            )

    def icon(self, key, x, y, h, color, alpha=0.95, size=None):
        if cap.on and key:
            cap.items.append(Item("icon", str(key), x, y, h, view=cap.view))
        return o_icon(self, key, x, y, h, color, alpha, size)

    def chip(self, x, y, h, s, color, bold=True, size=9.5, alpha=None):
        cap._chip = True
        try:
            return o_chip(self, x, y, h, s, color, bold, size, alpha)
        finally:
            cap._chip = False

    P.text, P.icon, P.chip = text, icon, chip
    try:
        yield cap
    finally:
        P.text, P.icon, P.chip = o_text, o_icon, o_chip


def _ctx():
    return cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


def _png(state, width, path):
    h = A.render(_ctx(), state, width, 0.85, draw=False)
    sc = 2
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * sc, int(h + 2) * sc)
    cr = cairo.Context(surf)
    cr.scale(sc, sc)
    A.render(cr, state, width, 0.85, draw=True)
    surf.write_to_png(path)


class _StubEngine:
    def __init__(self, records):
        self.records = {r["id"]: r for r in records}

    def load_quest(self, qid):
        return self.records.get(qid) or {}

    def history(self, limit=20):
        return []


def make_state(snapshot=None, saved=None, session=(), history=(), numbers="full", rank_numbers=False, layout="full"):
    cfg = _Cfg()
    cfg.numbers, cfg.rank_numbers = numbers, rank_numbers
    if layout == "full":
        cfg.drill_cols, cfg.status_inline, cfg.show_total = "full", True, True
    snap = A.sanitize(snapshot if snapshot is not None else {"status": "village"})
    st = U.new_state(snap, cfg, {})
    st["history_all"] = [dict(h) for h in history]
    st["history"] = st["history_all"][: U.HISTORY_ROWS]
    st["session"] = list(session)
    if saved is not None:
        rec = json.loads(json.dumps(saved))
        ctl = U.Controller(
            _StubEngine([rec]),
            st,
            WIDTH,
            0.85,
            render_fn=A.render,
            runner=lambda *a: True,
            pref_file=os.devnull,
            pictures_dir="/nonexistent",
        )
        assert ctl.open_saved(rec["id"])
    return st


def _slug(s):
    return re.sub(r"[^A-Za-z0-9_.#-]+", "_", s)


class Views(dict):
    tips = None


def _tips_of(st):
    out = {}
    for act in st.get("tips") or {}:
        tip = tooltip.content(dict(st, menu=None), act)
        if tip is not None:
            out[act] = tip
    return out


def render_views(state_factory, out_dir=None, width=WIDTH, modes=None, drills=True):
    st = state_factory()
    out = Views()
    out.tips = {}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with capturing() as cap:

        def one(mode, seg, drill):
            st["view"], st["segment"], st["drill"], st["menu"] = mode, seg, drill, None
            key = "{}/{}/{}".format(mode, seg, ":".join(str(x) for x in drill) if drill else "-")
            cap.view, cap.items, cap.on = key, [], True
            try:
                A.render(_ctx(), st, width, 0.85, draw=False)
            finally:
                cap.on = False
            out[key] = cap.items
            out.tips[key] = _tips_of(st)
            cap.items = []
            if out_dir:
                _png(st, width, os.path.join(out_dir, _slug(key) + ".png"))
            return st

        for mode in modes or tuple(m for m in U.MODE_IDS if m != "food"):
            segs = ["quest"]
            if mode not in U.NO_SEGMENT_MODES:
                st["view"], st["segment"], st["drill"] = mode, "quest", None
                segs = [s["id"] for s in views.Ctx(st).segs]
                if st.get("session") and not st.get("saved"):
                    segs.append("session")
            for seg in segs:
                one(mode, seg, None)
                if not drills:
                    continue
                acts = []
                for r in st["regions"]:
                    a = r[4]
                    if a[0] == "drill" and A.DRILL_MODE.get(a[1][0]) == mode and a[1] not in acts:
                        acts.append(a[1])
                for d in acts:
                    one(mode, seg, tuple(d))
    return out
