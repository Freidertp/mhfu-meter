import dataclasses
import re

from mhfu_meter import oracle

from . import ui_probe as P

CONFIRMED_AREAS = {
    92: "Area 4",
    93: "Area 5",
    94: "Area 3",
    95: "Area 2",
    96: "Area 7",
    97: "Area 8",
    98: "Camp",
    99: "Area 1",
    100: "Area 6",
    26: "Area 6",
}
CONFIRMED_AREAS.update({k + 9: v for k, v in CONFIRMED_AREAS.items() if 92 <= k <= 100})
SLOT_NAMES = {"ko": "Stun", "s1": "Tranq", "s2": "Sleep", "poison": "Poison", "s4": "Paralysis"}
STATUS_ROW = {"poison": "Poison", "ko": "Stun", "s1": "Tranq", "s2": "Sleep", "s4": "Paralysis"}
BAR_WORD = {"ko": "Stunned", "s1": "Tranquilized", "s2": "Asleep", "poison": "Poisoned", "s4": "Paralyzed"}
WORD_NAME = {BAR_WORD[k]: SLOT_NAMES[k] for k in BAR_WORD}
NUMERIC = re.compile(
    r"^[~+\-]?[\d,]+(\.\d+)?[%ks]?$|^[\d:]+$|^[\d,]+ ?/ ?[\d,]+( +\(.*\))?$|^\([\d,]+\)$|^#\d+$|^[+-]\d+(\.\d)?s$"
)
MAX_ROWS = 8
HP_TEXT = re.compile(r"^([\d,]+) / ([\d,]+)  \(([\d.]+)%\)$")
HP_TEXT_SKADA = re.compile(r"^([\d,]+) / ([\d,]+) \(([\d.]+)%\)$")


def fmt_full(n):
    return f"{round(n):,}"


def fmt_short(n):
    v = abs(n)
    if v < 999.5:
        s = str(round(v))
    elif v < 999500:
        k = v / 1000.0
        s = f"{round(k)}k" if k >= 9.95 else (f"{k:.1f}k").replace(".0k", "k")
    else:
        m = v / 1e6
        s = f"{round(m)}M" if m >= 9.95 else (f"{m:.1f}M").replace(".0M", "M")
    return "-" + s if n < 0 and s != "0" else s


def mmss(s):
    s = int(max(0, s))
    return f"{s // 60}:{s % 60:02d}"


def clock(s):
    s = int(max(0, s))
    return f"{s // 60:02d}:{s % 60:02d}"


def hlabel(h):
    if h.get("felyne"):
        return h["name"] or "Felyne"
    return h["name"] or ("You" if h["local"] else "P{}".format(h["index"] + 1))


def split(key):
    mode, seg, drill = key.split("/", 2)
    return mode, seg, None if drill == "-" else drill


OUTCOME_CHIPS = ("CLEAR", "CAPTURED", "FAIL", "ENDED", "ABANDONED", "PARTIAL")
BANNER_WORDS = ("Quest clear", "Quest failed", "Captured", "Quest ended")
MERGED = re.compile(r"^(~?[\d,]+(?:\.\d)?[kM]?) \((.*)\)$")
RANK = re.compile(r"^\d+\. ")


def _unfold(text):
    m = MERGED.match(text)
    if not m:
        return None
    pct, third = "", ""
    for part in m.group(2).split(", "):
        h = re.fullmatch(r"([\d,]+|-) hits?", part)
        if part.endswith("%"):
            pct = part
        elif h:
            third = h.group(1).replace(",", "").replace("-", "")
        elif re.fullmatch(r"~?[\d,]+(\.\d+)?", part):
            third = part.replace(",", "").lstrip("~")
        else:
            return None
    return [m.group(1), pct, third]


def cells(row):
    out = []
    for t in row.texts:
        if t.role == "num" and t.align == "r":
            u = _unfold(t.text)
            out.extend(u if u is not None else [t.text])
    return out


def label_item(row):
    ls = [t for t in row.texts if t.align == "l" and t.role != "num"]
    if not ls:
        return None
    if RANK.match(ls[0].text) and any(_unfold(t.text) for t in row.texts):
        return dataclasses.replace(ls[0], text=RANK.sub("", ls[0].text))
    return ls[0]


def table(items, header):
    rs = P.rows(items)
    want = [h.lower() for h in header]
    if P.theme() == "skada" and want[0] in ("dmg", "hits"):
        if want == ["hits", "dmg", "%"]:
            return None
        merged = ("dmg", "%", "dps") if want[:3] == ["dmg", "%", "dps"] else tuple(want[:3])
        if merged not in (("dmg", "%", "dps"), ("dmg", "%", "hits")):
            return None
        out = []
        for r2 in rs:
            lab = label_item(r2)
            if lab is None:
                continue
            if lab.text == "Total":
                break
            if any(_unfold(t.text) and t.role == "num" for t in r2.texts) and (merged[2] == "dps") == any(
                re.fullmatch(r"[\d,.k~M]+ \(~?[\d.]+, [\d.]+%\)", t.text) for t in r2.texts
            ):
                out.append(r2)
        return out or None
    for k, r in enumerate(rs):
        if [x.lower() for x in r.strings()] == want:
            out = []
            for r2 in rs[k + 1 :]:
                lab = label_item(r2)
                if lab is None or lab.text == "Total" or not cells(r2):
                    break
                out.append(r2)
            return out
    return None


PART_TAG = re.compile(r"Broken( x\d+)?|\d+ / \d+")


def split_tags(items):
    tags = [i for i in items if i.kind == "text" and PART_TAG.fullmatch(i.text)]
    return [i for i in items if i not in tags], tags


class UI:
    def __init__(self, views, truth, pipeline, kind, numbers="full"):
        self.v, self.t, self.p, self.kind = views, truth, pipeline, kind
        self.live = kind == "live"
        self.res = oracle.Result()
        self.where = "ui-" + kind
        self.n = fmt_full if numbers == "full" else fmt_short
        self.mons = truth["monsters"]
        self.log = pipeline.get("log") or {}
        self.sources = pipeline.get("sources") or []

    def ck(self, cid, ok, expected, actual, key, why=""):
        self.res.check(cid, ok, expected, actual, f"view={key} {why}", self.where)
        return ok

    def sk(self, cid, why):
        self.res.skip(cid, why, self.where)

    def items(self, mode, seg="quest", drill=None):
        return self.v.get("{}/{}/{}".format(mode, seg, drill or "-"))

    def hunter_dmg(self, i, synced=True, pre=True):
        lo = hi = 0.0
        for m in self.mons:
            a, b = oracle.hunter_bounds(m, i, synced, pre)
            lo, hi = lo + a, hi + b
        h = self.t["hunters"].get(i)
        if h is not None and not h["player"]:
            hi = max(hi, sum(m["hp_lost"] for m in self.mons))
        return lo, hi

    def window(self):
        w0, w1 = self.t["win"]
        return w0, w1

    def win_taken(self, i):
        w0, w1 = self.window()
        ev = [e for e in self.t["taken_events"] if e[1] == i and w0 - 0.011 <= e[0] <= w1 + 0.011]
        hit = [-e[2] for e in ev if e[2] < 0]
        return {
            "taken": sum(hit),
            "hits": len(hit),
            "max": max(hit or [0]),
            "heal": sum(e[2] for e in ev if e[2] > 0),
            "faints": sum(1 for f in self.t["faints"] if f["index"] == i and w0 - 0.011 <= f["t"] <= w1 + 0.011),
        }

    def run(self):
        self.chrome()
        self.numbers_not_clipped()
        if self.live:
            self.hp_blocks()
        self.damage()
        self.attacks()
        self.parts()
        self.taken()
        self.carts()
        self.stun_status()
        self.timeline()
        self.hits_view()
        self.compare_view()
        self.segments_consistency()
        return self.res.finish()

    def chrome(self):
        t = self.t
        carts = t["carts"]
        for key, items in self.v.items():
            mode, _seg, drill = split(key)
            rs = P.rows(items)
            top = rs[0].strings() if rs else []
            want = clock(round(t["elapsed_s"], 1))
            tm = [s for s in top if re.fullmatch(r"\d\d:\d\d", s)]
            if mode != "history" or self.live:
                self.ck(
                    "ui.title.time",
                    tm == [want],
                    [want],
                    tm,
                    key,
                    "oracle elapsed {:.2f}s (timer {} -> {})".format(t["elapsed_s"], t["timer_start"], t["timer_last"]),
                )
            title = {
                "damage": "Damage",
                "attacks": "My attacks",
                "parts": "Parts",
                "taken": "Taken",
                "carts": "Carts",
                "ko": "Stun",
                "status": "Status",
                "activity": "Activity",
                "areas": "Areas",
                "timeline": "Timeline",
                "hits": "Hits",
                "compare": "Compare",
                "history": "History",
            }[mode]
            if not drill:
                self.ck("ui.title.mode", bool(top) and top[0].lower() == title.lower(), title, top[:1], key)
                if mode not in ("history", "hits"):
                    self.ck("ui.title.segment", len(top) > 1 and top[1] != "", "a segment label", top[1:2], key)
            summary = self.live and self.p.get("status") == "ended" and mode == "damage" and not drill
            chips = [i.text for i in items if i.chip]
            if summary and _seg != "session":
                self.banner(items, key)
                continue
            in_title = self.live
            pool = top if in_title else chips
            cart_chips = [c for c in pool if c.startswith("Carts ")]
            want_chip = [f"Carts {carts}"] if carts > 0 and not drill else []
            self.ck(
                "ui.chip.carts",
                cart_chips == want_chip,
                [f"Carts {carts}"] if carts > 0 else [],
                cart_chips,
                key,
                "oracle faint edges {} + seed {}".format(
                    [(f["index"], round(f["t"], 1)) for f in t["faints"]], t["carts_seed"]
                ),
            )
            oc = [c for c in pool if c in OUTCOME_CHIPS]
            word = ("CAPTURED" if t.get("captured") else t["outcome"].upper()) if t.get("outcome") else None
            if word and (self.p.get("partial") or (self.p.get("quest") or {}).get("partial")):
                word = "PARTIAL"
            ended = (not self.live) or self.p.get("status") == "ended"
            show = ended
            self.ck(
                "ui.chip.outcome",
                oc == ([word] if show else []),
                [word] if show else [],
                oc,
                key,
                "oracle outcome rules (SPEC 4): carts={} qs0={} dead={}".format(
                    carts, t["qs0_cleared"], [m["dead"] for m in self.mons]
                ),
            )
            if not self.live:
                lead = [
                    i.text
                    for i in items
                    if i.kind == "text" and not i.chip and re.match(r"^\d\d-\d\d \d\d:\d\d", i.text)
                ]
                names = ", ".join(m["name"] for m in self.mons)
                self.ck("ui.chip.lead", len(lead) == 1 and lead[0].endswith(names), "mm-dd HH:MM  " + names, lead, key)

    def banner(self, items, key):
        t = self.t
        words = {"clear": "Quest clear", "fail": "Quest failed"}
        word = words.get(t.get("outcome"), "Quest ended")
        if t.get("captured") and t.get("outcome") == "clear":
            word = "Captured"
        if self.p.get("partial") or (self.p.get("quest") or {}).get("partial"):
            word = "Quest ended"
        found = [i.text for i in items if i.kind == "text" and i.text in BANNER_WORDS]
        self.ck("ui.banner.word", found == [word], [word], found, key, "oracle outcome {}".format(t.get("outcome")))
        carts = t["carts"]
        info = [i.text for i in items if i.kind == "text" and not i.chip and re.fullmatch(r"Carts \d+", i.text)]
        self.ck(
            "ui.banner.carts",
            info == ([f"Carts {carts}"] if carts > 0 else []),
            [f"Carts {carts}"] if carts > 0 else [],
            info,
            key,
            "oracle faint edges",
        )

    def numbers_not_clipped(self):
        for key, items in self.v.items():
            bad = [
                i.text
                for i in items
                if i.kind == "text" and i.ellipsized and (i.role == "num" or NUMERIC.match(i.text))
            ]
            self.ck("ui.clipped", not bad, [], bad, key, "numbers must never be ellipsized")

    def hp_blocks(self):
        for key, items in self.v.items():
            mode, _seg, drill = split(key)
            if mode in ("history", "timeline", "hits") or drill:
                continue
            if self.live and self.p.get("status") == "ended" and mode == "damage" and _seg != "session":
                hp_text = [
                    i.text for i in items if i.kind == "text" and (HP_TEXT.match(i.text) or HP_TEXT_SKADA.match(i.text))
                ]
                self.ck("ui.hp.count", not hp_text, 0, len(hp_text), key, "no HP block in the end-of-quest summary")
                continue
            sk = P.theme() == "skada"
            hp_items = [
                i
                for i in items
                if i.kind == "text"
                and (
                    (i.role == "num" and i.align == "r" and (HP_TEXT_SKADA.match(i.text) or i.text == "Dead"))
                    if sk
                    else HP_TEXT.match(i.text)
                )
            ]
            shown = self.mons[:2]
            self.ck(
                "ui.hp.count",
                len(hp_items) == len(shown),
                len(shown),
                len(hp_items),
                key,
                "large monsters shown (max 2)",
            )
            rs = P.rows(items)
            for tm, hi in zip(shown, hp_items):
                pct = round(100.0 * tm["hp_final"] / tm["max_hp"], 1)
                want = "{} / {}  ({:.1f}%)".format(fmt_full(tm["hp_final"]), fmt_full(tm["max_hp"]), pct)
                if sk:
                    want = "Dead" if tm["dead"] else want.replace("  (", " (")
                self.ck(
                    "ui.hp.line",
                    hi.text == want,
                    want,
                    hi.text,
                    key,
                    "oracle hp={} max={} (s16 +0x2E4 / +0x41E)".format(tm["hp_final"], tm["max_hp"]),
                )
                if sk:
                    name_row = next((r for r in rs if abs(r.y - hi.y) < 0.6), None)
                    small = next(
                        (
                            r
                            for r in rs
                            if 0 < r.y - hi.y < 24
                            and r.strings()
                            and r.strings()[0] not in SLOT_NAMES.values()
                            and r.strings()[0] not in WORD_NAME
                        ),
                        None,
                    )
                    strs = (name_row.strings() if name_row else []) + [
                        x for t in (small.strings() if small else []) for x in t.split("   ")
                    ]
                else:
                    name_row = next((r for r in rs if abs(r.y - (hi.y - 18)) < 0.6), None)
                    strs = name_row.strings() if name_row else []
                    strs += [x for r in rs if r is not name_row and abs(r.y - (hi.y - 18)) < 4 for x in r.strings()]
                nm = name_row.texts[0] if name_row and name_row.texts else None
                self.ck(
                    "ui.hp.name",
                    nm is not None and nm.text == tm["name"] and nm.bold,
                    tm["name"],
                    strs,
                    key,
                    "species {}".format(tm["species"]),
                )
                want_area = (
                    None if tm["dead"] or not tm.get("present", True) else CONFIRMED_AREAS.get(tm.get("section"))
                )
                got_area = next((x for x in strs[1:] if re.fullmatch(r"Area \d|Camp", x)), None)
                self.ck(
                    "ui.hp.area",
                    got_area == want_area,
                    want_area,
                    got_area,
                    key,
                    "entity u16 +0x29A = {} (confirmed table)".format(tm.get("section")),
                )
                dead_word = "Dead" if sk else "DEAD"
                self.ck("ui.hp.dead", (dead_word in strs) == tm["dead"], tm["dead"], dead_word in strs, key)
                if sk:
                    chips = [
                        i.text
                        for i in items
                        if i.kind == "text"
                        and 0 < i.y - hi.y < 24
                        and (i.text in ("Capture", "Poison") or i.text.startswith("Enraged"))
                    ]
                else:
                    chips = [
                        i.text
                        for i in items
                        if i.kind == "text"
                        and abs(i.y - hi.y) < 0.6
                        and (i.text in ("Capture", "Poison") or i.text.startswith("Enraged"))
                    ]
                dead = tm["dead"]
                enr = next((c for c in chips if c.startswith("Enraged")), None)
                self.ck(
                    "ui.hp.enraged",
                    bool(enr) == (tm["enraged"] and not dead),
                    tm["enraged"] and not dead,
                    bool(enr),
                    key,
                    "flags & 0x20 on the last frame",
                )
                rl = tm.get("rage_left")
                if tm["enraged"] and not dead and isinstance(rl, int) and 0 < rl <= 1 << 14:
                    rc = enr
                    mm = re.fullmatch(r"Enraged (\d+):(\d\d)", rc or "")
                    secs = int(mm.group(1)) * 60 + int(mm.group(2)) if mm else None
                    self.ck(
                        "ui.hp.ragetime",
                        secs is not None and abs(secs - rl / 30.0) <= 1.5,
                        f"Enraged {rl / 30.0:.0f}s",
                        rc,
                        key,
                        "s16 +0x56C frames / 30",
                    )
                elif not tm["enraged"] or dead:
                    self.ck("ui.hp.ragetime", enr in (None, "Enraged"), "no rage time", chips, key)
                if tm["capture_data"]:
                    self.ck(
                        "ui.hp.capture",
                        ("Capture" in chips) == (tm["capturable"] and not dead),
                        tm["capturable"] and not dead,
                        "Capture" in chips,
                        key,
                        "limp/capture rule SPEC 2b: {}".format((tm["limp_pct"], tm["capture_pct"])),
                    )
                bars = self.bar_pairs(rs, hi.y, sk)
                trig_poison = any(s == "Poison" and v == "Poisoned" for s, v in bars)
                if tm["status_data"] and not dead:
                    self.ck(
                        "ui.hp.poison",
                        ("Poison" in chips) == (tm["poisoned"] and not trig_poison),
                        tm["poisoned"] and not trig_poison,
                        "Poison" in chips,
                        key,
                        "+0x522 & 0x04",
                    )
                if tm["target_data"]:
                    tgt = tm["target"]
                    want_t = hlabel(self.t["hunters"][tgt]) if tgt is not None and tgt in self.t["hunters"] else None
                    got = next(
                        (
                            i.text
                            for i in items
                            if i.kind == "text"
                            and i.bold
                            and i.text not in SLOT_NAMES.values()
                            and i.text not in WORD_NAME
                            and ((0 < i.y - hi.y < 24 and i.left < 60) if sk else (-17 < i.y - hi.y < -14))
                        ),
                        None,
                    )
                    self.ck("ui.hp.target", got == want_t, want_t, got, key, f"u8 +0x511 = {tgt}")
                if tm["status_data"]:
                    for slot, name in SLOT_NAMES.items():
                        acc, thr = tm["status"].get(slot) or [0, 0]
                        got = dict(bars).get(name)
                        if got is not None:
                            word = BAR_WORD[slot]
                            shown = min(acc, thr) if slot == "s1" else acc
                            ok = (word is not None and got == word and bool(tm["sflags"] & oracle.STATUS[slot][2])) or (
                                thr > 0 and got == f"{fmt_full(shown)} / {fmt_full(thr)}"
                            )
                            self.ck(
                                "ui.hp.bars",
                                ok,
                                f"{acc} / {thr} or {word}",
                                got,
                                key,
                                f"{slot} final buildup/threshold",
                            )
                        elif thr > 0 and acc > 0:
                            self.ck(
                                "ui.hp.bars",
                                False,
                                f"{acc} / {thr}",
                                None,
                                key,
                                f"{slot} building but not shown",
                            )
                else:
                    self.sk("ui.hp.bars", "no status accumulators in this data")

    @staticmethod
    def bar_pairs(rs, hp_y, skip_small=False):
        out = []
        for r in rs:
            if r.y <= hp_y + 1:
                continue
            ss = r.strings()
            row = []
            i = 0
            while i < len(ss):
                if ss[i] in WORD_NAME:
                    row.append((WORD_NAME[ss[i]], ss[i]))
                    i += 1
                elif ss[i] in SLOT_NAMES.values() and i + 1 < len(ss) and re.fullmatch(r"[\d,]+ / [\d,]+", ss[i + 1]):
                    row.append((ss[i], ss[i + 1]))
                    i += 2
                else:
                    row = None
                    break
            if not ss or row is None:
                if skip_small and not out:
                    skip_small = False
                    continue
                break
            out.extend(row)
        return out

    def damage_rows(self, items):
        rs = table(items, ("Dmg", "%", "DPS"))
        if rs is None:
            return None
        out = []
        for r in rs:
            lab = label_item(r)
            c = cells(r)
            out.append({"label": lab.text, "bold": lab.bold, "cells": c, "icons": [i.text for i in r.icons], "row": r})
        return out

    def damage(self):
        t = self.t
        pipe_src = {s["label"]: s for s in self.sources}
        for key, items in self.v.items():
            mode, seg, drill = split(key)
            if mode != "damage" or drill or seg != "quest":
                continue
            rows = self.damage_rows(items)
            if rows is None:
                self.ck(
                    "ui.damage.rows",
                    any(h["player"] for h in t["hunters"].values()) is False or not self.sources,
                    "damage table",
                    [r.strings() for r in P.rows(items)][:6],
                    key,
                )
                continue
            players = [r for r in rows if not r["icons"] or not r["icons"][0].startswith("_")]
            if self.n is fmt_full:
                hunt = [int(r["cells"][0].replace(",", "").lstrip("~")) for r in rows if r in players]
                rest = [int(r["cells"][0].replace(",", "").lstrip("~")) for r in rows if r not in players]
                order = [int(r["cells"][0].replace(",", "").lstrip("~")) for r in rows]
                self.ck(
                    "ui.damage.order",
                    hunt == sorted(hunt, reverse=True) and rest == sorted(rest, reverse=True) and order == hunt + rest,
                    "hunters descending, then other sources descending",
                    order,
                    key,
                )
            want_names = {hlabel(h) for i, h in t["hunters"].items() if h["player"] and self.hunter_dmg(i)[0] >= 1}
            got_names = {r["label"] for r in players}
            self.ck(
                "ui.damage.names",
                want_names <= got_names
                and got_names
                <= {hlabel(h) for h in t["hunters"].values()} | {"Monsters", "Poison", "Other", "Others", "Felyne"},
                sorted(want_names),
                sorted(got_names),
                key,
                "hunters with damage by oracle: {}".format({i: round(self.hunter_dmg(i)[0]) for i in t["hunters"]}),
            )
            total = 0
            for r in rows:
                lab = r["label"]
                h = next((h for h in t["hunters"].values() if hlabel(h) == lab), None)
                dmg = (
                    int(r["cells"][0].replace(",", "").lstrip("~").replace("k", "000").replace("M", "000000"))
                    if self.n is fmt_full
                    else None
                )
                if h is not None:
                    self.ck(
                        "ui.damage.bold",
                        r["bold"] == h["local"],
                        h["local"],
                        r["bold"],
                        key,
                        "{}: local index {} (u8 [0x089CC558]+0x28)".format(lab, t["local"]),
                    )
                    if h["weapon"]:
                        self.ck(
                            "ui.damage.weapon",
                            r["icons"] == [h["weapon"]],
                            [h["weapon"]],
                            r["icons"],
                            key,
                            f"{lab}: weapon class u8 +0x1E8",
                        )
                    if dmg is not None:
                        lo, hi = self.hunter_dmg(h["index"])
                        self.ck(
                            "ui.damage.value",
                            lo <= dmg <= hi,
                            f"{lo:.0f}..{hi:.0f}",
                            dmg,
                            key,
                            f"{lab}: oracle sum(acc growth * defmult), tolerance +-(hits+2), overkill",
                        )
                src = pipe_src.get(lab) or next((s for s in self.sources if s.get("name") == lab), None)
                if src is not None and self.n is fmt_short:
                    got = r["cells"][0].lstrip("~")
                    self.ck(
                        "ui.damage.short",
                        got == fmt_short(src["damage"]),
                        fmt_short(src["damage"]),
                        got,
                        key,
                        "{}: Numbers pref 1.2k, pipeline damage {}".format(lab, src["damage"]),
                    )
                if src is not None and self.n is fmt_full:
                    want = ["{}".format(fmt_full(src["damage"])), "{:.1f}%".format(src["pct"])]
                    got = [c.lstrip("~") for c in r["cells"][:2]]
                    self.ck(
                        "ui.damage.cells",
                        got == want,
                        want,
                        got,
                        key,
                        "{} vs pipeline source {}".format(lab, src["id"]),
                    )
                if h is not None and self.n is fmt_full:
                    lo, hi = self.hunter_dmg(h["index"], True, False)
                    w0, w1 = self.window()
                    w = max(w1 - w0, 1.0)
                    dps = float(r["cells"][2].lstrip("~"))
                    self.ck(
                        "ui.damage.dps",
                        lo / w - 0.06 <= dps <= hi / w + 0.06,
                        f"{lo / w:.2f}..{hi / w:.2f}",
                        dps,
                        key,
                        f"{lab}: live damage / window {w1 - w0:.1f}s (first damaging frame .. all dead / quest end)",
                    )
                    if src is not None and src["dps"] > 0:
                        self.ck(
                            "ui.dps.same",
                            abs(dps - src["dps"]) <= 0.051,
                            src["dps"],
                            dps,
                            key,
                            f"{lab}: Damage view DPS vs sources[].dps (tracker combat clock)",
                        )
                if dmg is not None:
                    total += dmg
            tot_row = next((r for r in P.rows(items) if r.strings() and r.strings()[0] == "Total"), None)
            if tot_row is not None and self.n is fmt_full:
                shown = int(cells(tot_row)[0].replace(",", ""))
                n_pre = sum(sum(1 for a in m["acc"] if a["pre"] > 0) for m in self.mons if m["lost_before"])
                lost = sum(m["hp_lost"] + m["lost_before"] for m in self.mons)
                pend = 0 if t["ended"] else sum(int(m["recent_est"]) + 2 for m in self.mons)
                self.ck(
                    "ui.damage.total",
                    lost - n_pre <= shown <= lost + pend,
                    lost,
                    shown,
                    key,
                    "oracle HP lost on large monsters ({} before the first frame)".format(
                        sum(m["lost_before"] for m in self.mons)
                    ),
                )
                if len(rows) <= MAX_ROWS:
                    self.ck("ui.damage.total_sum", total == shown, shown, total, key, "sum of the rows")
            loc = next((h for h in t["hunters"].values() if h["local"]), None)
            tips = (getattr(self.v, "tips", None) or {}).get(key) or {}
            if loc is not None and self.n is fmt_full:
                src = pipe_src.get(hlabel(loc))
                tip = next((v for act, v in tips.items() if v[0] == hlabel(loc) and act[0] == "drill"), None)
                if src and src.get("hits"):
                    trows = dict(tip[1]) if tip else {}
                    self.ck(
                        "ui.tooltip.hits",
                        tip is not None and trows.get("Hits") == fmt_full(src["hits"]),
                        fmt_full(src["hits"]),
                        trows.get("Hits"),
                        key,
                        "local player's source hits (hover tooltip)",
                    )
                    frames = sum(m["acc"][loc["index"]]["hits"] for m in self.mons)
                    if not any(m["remote_drop"] for m in self.mons):
                        self.ck(
                            "ui.tooltip.hits_oracle",
                            src["hits"] == frames,
                            frames,
                            src["hits"],
                            key,
                            "frames in which acc[{}] grew while the monster lived".format(loc["index"]),
                        )
                    mx = max([m["acc"][loc["index"]]["max_dmg"] for m in self.mons] or [0])
                    want = re.fullmatch(r"([\d,]+) / ([\d,]+)", trows.get("Min / max hit", ""))
                    self.ck(
                        "ui.tooltip.max",
                        bool(want) and abs(int(want.group(2).replace(",", "")) - mx) <= 2,
                        mx,
                        trows.get("Min / max hit"),
                        key,
                        "biggest single-frame acc growth * defmult",
                    )
                    self.ck(
                        "ui.tooltip.rows",
                        all(k in trows for k in ("Damage", "DPS", "Percent", "Avg hit", "Crits")),
                        "Damage DPS Percent Avg hit Crits",
                        sorted(trows),
                        key,
                        "tooltip rows",
                    )

    def attacks(self):
        for key, items in self.v.items():
            mode, seg, drill = split(key)
            if mode != "damage" or not drill or not drill.startswith("attacks:") or seg != "quest":
                continue
            src = drill.split(":", 1)[1]
            idx = int(src[1:]) if src[:1] == "h" and src[1:].isdigit() else None
            rs = table(items, ("Hits", "Dmg", "%"))
            ci_h, ci_d = 0, 1
            if rs is None:
                rs = table(items, ("Dmg", "%", "Hits", "Avg"))
                ci_h, ci_d = 2, 0
            top = P.rows(items)[0].strings()
            lab = None
            if idx is not None and idx in self.t["hunters"]:
                lab = hlabel(self.t["hunters"][idx])
                self.ck("ui.attacks.title", top[:1] == ["\u2039 " + lab], "\u2039 " + lab, top[:1], key)
            if rs is None:
                self.ck("ui.attacks.rows", False, "attack rows", [r.strings() for r in P.rows(items)][:5], key)
                continue
            tot, hits_live, hits_sync = 0, 0, 0
            for r in rs:
                c = cells(r)
                tot += int(c[ci_d].lstrip("~").replace(",", ""))
                if label_item(r).text.startswith("Before meter started"):
                    pass
                elif label_item(r).text.startswith("Estimated"):
                    hits_sync += int(c[ci_h])
                else:
                    hits_live += int(c[ci_h]) if c[ci_h].isdigit() else 0
            srow = next((s for s in self.sources if s["id"] == src), None)
            if srow and self.n is fmt_full:
                self.ck(
                    "ui.attacks.sum",
                    tot == srow["damage"],
                    srow["damage"],
                    tot,
                    key,
                    "rows are shown up to 12; sum of attack rows == the player's damage",
                )
            if idx is not None:
                frames = sum(m["acc"][idx]["hits"] for m in self.mons)
                syn = sum(
                    1
                    for h in self.log.get("hits", [])
                    if h.get("src") == src and h.get("syn") and not h.get("pre") and not h.get("dot")
                )
                self.ck(
                    "ui.attacks.hits",
                    hits_live + hits_sync == frames + syn,
                    f"{frames} + {syn} synced",
                    hits_live + hits_sync,
                    key,
                    f"attack-row hits (excl. pre-start) vs frames where acc[{idx}] grew + synced log hits",
                )
                if self.t["hunters"].get(idx, {}).get("player", True):
                    drops = sum(m.get("remote_drops", 0) for m in self.mons)
                    self.ck(
                        "ui.attacks.synced",
                        syn <= drops,
                        f"<= {drops}",
                        syn,
                        key,
                        "a player's synced hits vs frames with an HP drop while +0x6DB == 0 (one per drop at most)",
                    )
                lo, hi = self.hunter_dmg(idx)
                self.ck(
                    "ui.attacks.value",
                    lo <= tot <= hi,
                    f"{lo:.0f}..{hi:.0f}",
                    tot,
                    key,
                    f"oracle damage of hunter {idx}",
                )

    def parts(self):
        for key, items in self.v.items():
            mode, seg, drill = split(key)
            if mode != "parts" or seg != "quest":
                continue
            items, tags = split_tags(items)
            if drill:
                rs = table(items, ("Dmg", "%", "Hits"))
                part = drill.split(":")[-1]
                base = split_tags(self.items("parts"))[0]
                prow = [
                    r
                    for r in table(base, ("Dmg", "%", "Hits")) or []
                    if label_item(r).text
                    == (f"Part {part}" if part.lstrip("-").isdigit() and int(part) >= 0 else "Other")
                ]
                if rs is not None and prow and self.n is fmt_full:
                    s = sum(int(cells(r)[0].replace(",", "")) for r in rs)
                    want = int(cells(prow[0])[0].replace(",", ""))
                    self.ck("ui.parts.who", s == want, want, s, key, "who-hit-it rows sum to the part's damage")
                continue
            rs = table(items, ("Dmg", "%", "Hits"))
            if rs is None:
                continue
            tm = self.mons[0] if len(self.mons) == 1 else None
            for r in rs:
                lab = label_item(r).text
                m = re.fullmatch(r"Part (\d+)", lab)
                if not m:
                    continue
                i = int(m.group(1))
                if tm is None or not tm["parts_data"]:
                    continue
                pt = tm["parts"].get(i)
                li = label_item(r)
                subs = [
                    x.text
                    for x in tags
                    if x.text.startswith("Broken") and li.y <= x.y < li.y + li.h and x.left > li.left
                ]
                if pt is None:
                    continue
                want = ["Broken" + (" x{}".format(pt["count"]) if pt["count"] > 1 else "")] if pt["broken"] else []
                self.ck(
                    "ui.parts.broken",
                    subs == want,
                    want,
                    subs,
                    key,
                    f"part {i}: bit {i} of u8 +0x577, depletions u8 +0x{0x57C + 8 * i + 6:X}",
                )
            if tm is None or not tm["parts_data"]:
                self.sk("ui.parts.broken", "no part blocks in this data")

    def taken(self):
        t = self.t
        for key, items in self.v.items():
            mode, seg, drill = split(key)
            if mode != "taken" or seg != "quest" or self.n is not fmt_full:
                continue
            if not drill:
                rs = table(items, ("Taken", "DPS", "Hits", "Carts"))
                if rs is None:
                    self.ck(
                        "ui.taken.rows",
                        all(h["taken"] == 0 and h["healed"] == 0 for h in t["hunters"].values()),
                        "no damage taken",
                        [r.strings() for r in P.rows(items)][:5],
                        key,
                    )
                    continue
                w0, w1 = self.window()
                for r in rs:
                    lab = label_item(r).text
                    h = next((h for h in t["hunters"].values() if hlabel(h) == lab), None)
                    if h is None:
                        self.ck("ui.taken.name", False, "a hunter", lab, key)
                        continue
                    c = cells(r)
                    w = self.win_taken(h["index"])
                    self.ck(
                        "ui.taken.value",
                        c[0] == fmt_full(w["taken"]),
                        fmt_full(w["taken"]),
                        c[0],
                        key,
                        f"{lab}: sum of HP drops while up inside the quest window {w0:.1f}..{w1:.1f}s (s16 +0x2E4)",
                    )
                    self.ck("ui.taken.hits", c[2] == str(w["hits"]), str(w["hits"]), c[2], key, lab)
                    self.ck(
                        "ui.taken.carts",
                        (c[3] if len(c) > 3 else "") == (str(w["faints"]) if w["faints"] else ""),
                        str(w["faints"] or ""),
                        c[3:],
                        key,
                        f"{lab}: faint edges in the window",
                    )
                    if w["taken"]:
                        self.ck(
                            "ui.taken.dps",
                            abs(float(c[1]) - w["taken"] / max(w1 - w0, 1.0)) <= 0.11,
                            "{:.2f}".format(w["taken"] / max(w1 - w0, 1.0)),
                            c[1],
                            key,
                            lab,
                        )
                loc = next((h for h in t["hunters"].values() if h["local"]), None)
                tip = next(
                    (
                        v
                        for v in ((getattr(self.v, "tips", None) or {}).get(key) or {}).values()
                        if loc is not None and v[0] == hlabel(loc)
                    ),
                    None,
                )
                if tip is not None:
                    w = self.win_taken(loc["index"])
                    got = dict(tip[1])
                    want = (fmt_full(w["max"]), fmt_full(w["heal"]))
                    self.ck(
                        "ui.taken.tooltip",
                        (got.get("Max hit"), got.get("Healed")) == want,
                        want,
                        (got.get("Max hit"), got.get("Healed")),
                        key,
                        "local player's biggest hit / healing (hover tooltip)",
                    )
            else:
                src = drill.split(":", 1)[1]
                idx = int(src[1:])
                evs = [e for e in t["taken_events"] if e[1] == idx]
                rs = [r for r in P.rows(items) if len(r.strings()) >= 4 and re.fullmatch(r"[+-]\d+", r.strings()[-2])]
                got = [(int(r.strings()[-2]), int(r.strings()[-1])) for r in rs]
                neg = [(d, hp) for _t, _i, d, hp in evs if d < 0]
                k = len([g for g in got if g[0] < 0])
                if k:
                    self.ck(
                        "ui.taken.drill",
                        [g for g in got if g[0] < 0] == neg[-k:],
                        neg[-k:],
                        [g for g in got if g[0] < 0],
                        key,
                        f"last HP drops of hunter {idx} (change, HP after)",
                    )

    def carts(self):
        t = self.t
        for key, items in self.v.items():
            mode, seg, drill = split(key)
            if mode != "carts" or seg != "quest":
                continue
            fs = t["faints"]
            if not drill:
                rs = [r for r in P.rows(items) if len(r.strings()) == 3 and re.fullmatch(r"\d\d:\d\d", r.strings()[1])]
                want = [(hlabel(t["hunters"][f["index"]]), clock(f["t"])) for f in fs]
                got = [(r.strings()[0], r.strings()[1]) for r in rs]
                if not fs:
                    self.ck(
                        "ui.carts.rows",
                        "No carts" in [s for r in P.rows(items) for s in r.strings()],
                        "No carts",
                        got,
                        key,
                    )
                else:
                    self.ck("ui.carts.rows", got == want, want, got, key, "faint edges of the oracle (hunter, time)")
            else:
                n = int(drill.split(":")[1])
                if n < len(fs):
                    f = fs[n]
                    line = "{} fainted at {}".format(hlabel(t["hunters"][f["index"]]), clock(f["t"]))
                    strs = [s for r in P.rows(items) for s in r.strings()]
                    self.ck("ui.carts.drill", line in strs, line, strs[:6], key, "faint at {:.2f}s".format(f["t"]))
                    ev = [e for e in t["taken_events"] if e[1] == f["index"] and e[0] <= f["t"] + 0.011 and e[2] < 0]
                    rs = [
                        r for r in P.rows(items) if len(r.strings()) >= 4 and re.fullmatch(r"[+-]\d+", r.strings()[-2])
                    ]
                    if ev and rs and ev[-1][3] == 0:
                        last = rs[-1].strings()
                        self.ck(
                            "ui.carts.fatal",
                            (last[-2], last[-1]) == (f"{ev[-1][2]:+d}", "0"),
                            (f"{ev[-1][2]:+d}", "0"),
                            (last[-2], last[-1]),
                            key,
                            "the hit that took hunter {} to 0 HP".format(f["index"]),
                        )

    def stun_status(self):
        if len(self.mons) != 1:
            return
        tm = self.mons[0]
        if not tm["status_data"]:
            self.sk("ui.stun", "no status accumulators in this data")
            self.sk("ui.status.rows", "no status accumulators in this data")
            return
        key = "ko/quest/-"
        items = self.items("ko")
        if items is not None:
            acc, thr = tm["status"].get("ko", [0, 0])
            strs = [s for r in P.rows(items) for s in r.strings()]
            if thr > 0:
                want = f"{acc} / {thr}"
                self.ck(
                    "ui.stun.buildup", want in strs, want, strs, key, "KO acc +0x440 / thr +0x566 on the last frame"
                )
            stuns = [e for e in tm["events"] if e[1] == "stun"]
            if stuns:
                got = next((s for s in strs if re.match(r"^\d+   ", s)), None)
                want = "{}   {}".format(len(stuns), ", ".join(mmss(e[0]) for e in stuns[:5]))
                self.ck(
                    "ui.stun.procs",
                    got == want,
                    want,
                    got,
                    key,
                    f"rising edges of +0x522 & 0x10 at {[round(e[0], 1) for e in stuns]}",
                )
            else:
                self.ck("ui.stun.procs", "0" in strs or thr <= 0, "Stuns 0", strs, key)
        items = self.items("status")
        if items is not None:
            rows = {label_item(r).text: r for r in P.rows(items) if label_item(r) is not None}
            for slot, name in STATUS_ROW.items():
                if slot not in tm["status"]:
                    continue
                r = rows.get(name)
                acc, thr = tm["status"][slot]
                if r is None:
                    self.ck("ui.status.rows", False, name, list(rows), "status/quest/-", f"{slot} row missing")
                    continue
                c = cells(r)
                tq = slot == "s1"
                want = ["immune" if thr <= 0 else f"{min(acc, thr) if tq else acc}/{thr}"] + (
                    [str(tm["procs"][slot])] if tm["procs"].get(slot) else []
                )
                self.ck(
                    "ui.status.rows",
                    c == want,
                    want,
                    c,
                    "status/quest/-",
                    f"{slot} acc/thr and proc count (+0x522 edges)",
                )
                active = bool(tm["sflags"] & oracle.STATUS[slot][2])
                self.ck(
                    "ui.status.active",
                    ("ACTIVE" in r.strings()) == active,
                    active,
                    "ACTIVE" in r.strings(),
                    "status/quest/-",
                    slot,
                )

    def timeline(self):
        key = "timeline/quest/-"
        items = self.items("timeline")
        if items is None or len(self.mons) != 1:
            return
        tm = self.mons[0]
        if not tm["rage_data"]:
            self.sk("ui.timeline.rage", "no +0x638 flags in this data")
            return
        txt = next(
            (
                i.text
                for i in items
                if i.kind == "text" and (re.match(r"Enraged \d+%", i.text) or i.text == "Never enraged")
            ),
            None,
        )
        ends = [tm["death_t"]] if tm["death_t"] is not None else [self.t["t_end"] - self.t["t0"]]
        if not tm["rage"]:
            self.ck("ui.timeline.rage", txt == "Never enraged", "Never enraged", txt, key, "no +0x638 & 0x20 edge")
            return
        m = re.fullmatch(r"Enraged (\d+)%   (\d+)x   avg (\d+)s", txt or "")
        means, ups = [], []
        for end in ends:
            durs = [((b if b is not None else end) - a) for a, b in tm["rage"]]
            means.append(sum(durs) / len(durs))
            ups.append(100.0 * sum(durs) / max(1e-9, end - (tm["first_dmg_t"] or 0.0)))
        ok = (
            bool(m)
            and int(m.group(2)) == len(tm["rage"])
            and min(means) - 1.6 <= int(m.group(3)) <= max(means) + 1.6
            and min(ups) - 3.0 <= int(m.group(1)) <= max(ups) + 3.0
        )
        self.ck(
            "ui.timeline.rage",
            ok,
            "Enraged {}%   {}x   avg {}s".format(
                f"{min(ups):.0f}..{max(ups):.0f}", len(tm["rage"]), f"{min(means):.0f}..{max(means):.0f}"
            ),
            txt,
            key,
            "oracle intervals {}".format([[round(a, 1), None if b is None else round(b, 1)] for a, b in tm["rage"]]),
        )

    def hits_view(self):
        key = "hits/quest/-"
        items = self.items("hits")
        if items is None:
            return
        rs = [r for r in P.rows(items) if r.y > 20]
        got = []
        for r in rs:
            s = r.strings()
            lab = next((x for x in s if x in {hlabel(h) for h in self.t["hunters"].values()}), None)
            m = next((re.fullmatch(r"\((\d+)\)", x) for x in s if re.fullmatch(r"\((\d+)\)", x)), None)
            if lab and m:
                got.append((lab, int(m.group(1))))
        want = []
        for tm in self.mons:
            for t_, i, d in tm["hit_log"]:
                want.append((t_, hlabel(self.t["hunters"][i]), d))
        want.sort(key=lambda x: x[0])
        w = [(a, b) for _t, a, b in want]
        if got and len(self.mons) == 1:
            self.ck(
                "ui.hits.raw",
                w[-len(got) :] == got if len(got) <= len(w) else False,
                w[-len(got) :],
                got,
                key,
                "raw damage (acc growth) of the last hunter hits, oldest first",
            )

    def compare_view(self):
        items = self.items("compare")
        if items is None:
            return
        key = "compare/quest/-"
        loc = next((h for h in self.t["hunters"].values() if h["local"]), None)
        oth = [h for h in self.t["hunters"].values() if not h["local"] and h["player"]]
        if loc is None or not oth:
            return
        o = oth[0]
        rows = {r.strings()[0]: r for r in P.rows(items) if r.strings()}
        wl, wo = self.win_taken(loc["index"]), self.win_taken(o["index"])
        for name, fa, fb in (("Taken", wl["taken"], wo["taken"]), ("Carts", wl["faints"], wo["faints"])):
            r = rows.get(name)
            if r is not None and self.n is fmt_full:
                got = r.strings()[1:]
                want = [fmt_full(fa), fmt_full(fb)]
                self.ck(f"ui.compare.{name.lower()}", got == want, want, got, key, f"{hlabel(loc)} vs {hlabel(o)}")

    def segments_consistency(self):
        segs = sorted({split(k)[1] for k in self.v if split(k)[0] == "damage"})
        per = {}
        for seg in segs:
            items = self.items("damage", seg)
            rows = self.damage_rows(items) if items else None
            tot_row = next((r for r in P.rows(items or []) if r.strings() and r.strings()[0] == "Total"), None)
            per[seg] = ({r["label"]: r["cells"][0] for r in rows} if rows else {}, tot_row)
        if self.n is not fmt_full:
            return

        def num(s):
            return int(s.replace(",", "").lstrip("~"))

        mons = [s for s in segs if s.startswith("m:")]
        if mons:
            tot = sum(num(cells(per[s][1])[0]) for s in mons if per[s][1])
            q = per["quest"][1]
            if q:
                self.ck(
                    "ui.segments.sum",
                    num(cells(q)[0]) == tot,
                    num(cells(q)[0]),
                    tot,
                    "damage/m:*",
                    "quest total vs the sum of the monster segments",
                )
        for s in mons:
            phases = [p for p in segs if p.startswith("p:" + s[2:] + ":")]
            if not phases or not per[s][1]:
                continue
            tot = sum(num(cells(per[p][1])[0]) for p in phases if per[p][1])
            self.ck(
                "ui.segments.phases",
                num(cells(per[s][1])[0]) == tot,
                num(cells(per[s][1])[0]),
                tot,
                "damage/" + s,
                f"monster total vs the sum of its HP phases {phases}",
            )


def check_ui(views, truth, pipeline, kind, numbers="full"):
    return UI(views, truth, pipeline, kind, numbers).run()


def check_record_chip(views_fn, truth, best_s):
    res = oracle.Result()
    round(truth["elapsed_s"], 1)
    sp = truth["monsters"][0]["species"]
    hist = [
        {
            "id": "old",
            "outcome": "clear",
            "duration_s": best_s,
            "target_species": [sp],
            "targets": ["x"],
            "started": "2026-01-01T00:00:00",
            "players": [],
        }
    ]
    for label, h, want in (("with history", hist, None), ("no history", [], [])):
        views = views_fn(h)
        items = views["damage/quest/-"]
        rs = P.rows(items)
        chips = [t for t in (rs[0].strings() if rs else []) if t.startswith("best ")]
        if want is None:
            want = [f"best {clock(best_s)}"]
        res.check(
            "ui.title.best",
            chips == want,
            want,
            chips,
            f"view=damage/quest/- {label}: oracle best clear {best_s:.1f}s",
            "ui-live",
        )
        recs = [i.text for i in items if i.text.startswith("Record")]
        res.check("ui.chip.record_gone", not recs, [], recs, f"view=damage/quest/- {label}", "ui-live")
    return res.finish()
