from __future__ import annotations

import struct

BASE = 0x08000000
OVERLAY_ADDR, OVERLAY_NAME_OFF = 0x09A5F300, 0x20
LOBBY_OVERLAY = "lobby_task.ovl"
SAVE_PTR = 0x089CC558
KITCHEN_PTR = 0x09CFB998
UI_ID_ADDR, UI_ID_KITCHEN = 0x09B100C0, 0x27
FELYNE_NAMES = 0x089B3724
EBOOT_MSG = 0x089CC5C4
LOBBY_MSG = 0x0966A698
CATS, COUNTS, EFF, WHIM_PROB = 0x09CCFAD0, 0x09CCFB20, 0x09CCFB30, 0x09CCF628
CHEF_BASE, CHEF_STRIDE, CHEF_SLOTS = 0x696FC, 0x70, 5
FIRST_CHEF_LEVEL = 0x696FF
ATE_FLAG = 0x69936
BUFF_HP = 0x6993C
WHIM_FIRED = 0x69942

CATEGORIES = ("Meat", "Vegetable", "Fish", "Bran", "Fruit", "Milk", "Drink")
EFFECT_NAMES = {
    1: "Attack",
    2: "Defense",
    3: "HP",
    4: "Stamina",
    5: "Fire res",
    6: "Water res",
    7: "Thunder res",
    8: "Dragon res",
    9: "Ice res",
}
ELEMENTS = (5, 6, 7, 8, 9)

WHIM_NOTE = "Whether a chef triggers is rolled when cooking."


class Mem:
    def __init__(self, rd):
        self.rd = rd

    def raw(self, addr, n):
        b = self.rd(addr, n)
        if b is None or len(b) != n:
            raise KitchenError(f"unreadable {addr:#x}")
        return b

    def u8(self, a):
        return self.raw(a, 1)[0]

    def s8(self, a):
        return struct.unpack("<b", self.raw(a, 1))[0]

    def u32(self, a):
        return struct.unpack("<I", self.raw(a, 4))[0]

    def s32(self, a):
        return struct.unpack("<i", self.raw(a, 4))[0]

    def cstr(self, a, limit=96):
        out = b""
        while len(out) < limit:
            chunk = None
            for n in (32, 8, 1):
                chunk = self.rd(a + len(out), n)
                if chunk:
                    break
            if not chunk:
                break
            i = chunk.find(b"\0")
            if i >= 0:
                raw = out + chunk[:i]
                try:
                    return raw.decode("utf-8")
                except UnicodeDecodeError:
                    return raw.decode("latin1")
            out += chunk
        raise KitchenError(f"unterminated string at {a:#x}")


def _clean_text(txt):
    if all(32 <= ord(ch) < 127 for ch in txt):
        return True
    try:
        txt.encode("latin1")
        latin = True
    except UnicodeEncodeError:
        latin = False
    if latin and not all(ch.isalpha() or 32 <= ord(ch) < 127 for ch in txt):
        return False
    return txt.isprintable() and all(ch.isalpha() or ch.isspace() or 32 <= ord(ch) < 127 for ch in txt)


class KitchenError(Exception):
    pass


def _ptr_ok(p):
    return 0x08800000 <= p < 0x0A000000 and p % 4 == 0


def overlay_name(rd):
    b = rd(OVERLAY_ADDR, 0x40)
    if not b or b[:4] != b"MWo3":
        return ""
    return b[OVERLAY_NAME_OFF:].split(b"\0", 1)[0].decode("ascii", "replace")


def menu_state(rd, overlay=None):
    try:
        if (overlay_name(rd) if overlay is None else overlay) != LOBBY_OVERLAY:
            return 0
        m = Mem(rd)
        k = m.u32(KITCHEN_PTR)
        if not _ptr_ok(k):
            return 0
        s = m.s32(k + 0x6C)
        if s in (1, 2) and m.u32(UI_ID_ADDR) == UI_ID_KITCHEN:
            return s
    except KitchenError:
        pass
    return 0


def pair_index(a, b):
    a, b = min(a, b), max(a, b)
    return sum(7 - i for i in range(a)) + (b - a)


def effect_text(effects):
    if not effects:
        return "Nothing"
    return ", ".join("%s %+d" % (EFFECT_NAMES.get(t, "Effect %d" % t), v) for t, v in effects)


def sort_key(effects, pair=(0, 0)):
    if any(v < 0 for _, v in effects):
        return (5, -sum(v for _, v in effects), pair)
    val = lambda *types: sum(v for t, v in effects if t in types)
    if val(1) > 0:
        return (0, -val(1), -(val(3, 4) + val(2) + val(*ELEMENTS)), pair)
    if val(3, 4) > 0:
        return (1, -val(3, 4), -(val(2) + val(*ELEMENTS)), pair)
    if val(2) > 0:
        return (2, -val(2), -val(*ELEMENTS), pair)
    if val(*ELEMENTS) > 0:
        return (3, -val(*ELEMENTS), 0, pair)
    return (4, 0, 0, pair)


def is_negative(effects):
    return any(v < 0 for _, v in effects)


def _effects(mem, tier, pair):
    t1, v1, t2, v2, _flav = struct.unpack("<BbBbH", mem.raw(EFF + 6 * (tier * 28 + pair), 6))
    return [(t, v) for t, v in ((t1, v1), (t2, v2)) if t]


class Decoder:
    def __init__(self):
        self._eboot = {}
        self._lobby = {}

    def _msg(self, mem, table, i, cache):
        off = mem.u32(table + 4 * i)
        key = (i, off)
        if key not in cache:
            txt = mem.cstr(table + off)
            if not txt or not _clean_text(txt):
                raise KitchenError("unreadable message %d" % i)
            cache[key] = txt
        return cache[key]

    def chefs(self, mem, p):
        out = []
        for i in range(CHEF_SLOTS):
            a = p + CHEF_BASE + CHEF_STRIDE * i
            rec = mem.raw(a, 0x0E)
            status = struct.unpack_from("<b", rec, 0)[0]
            if not status:
                continue
            level = struct.unpack_from("<b", rec, 3)[0]
            name = None
            try:
                name = mem.cstr(mem.u32(FELYNE_NAMES + 4 * rec[1]))
            except KitchenError:
                pass
            band = rec[0x0A + (0 if level < 4 else 1 if level < 7 else 2)]
            odds = list(mem.raw(WHIM_PROB + 3 * band, 3)) if band < 15 else None
            whims = []
            for j in range(3):
                sid = rec[7 + j]
                try:
                    wname = self._msg(mem, EBOOT_MSG, 1124 + sid, self._eboot)
                except KitchenError:
                    wname = None
                if wname and wname.startswith("Felyne "):
                    wname = wname[7:]
                whims.append({"id": sid, "name": wname, "pct": odds[j] if odds else None})
            readable = odds is not None and all(w["name"] for w in whims)
            out.append(
                {
                    "slot": i,
                    "name": name or "Chef %d" % (i + 1),
                    "level": level,
                    "on_duty": status == 3,
                    "whims": whims if readable else None,
                }
            )
        return out

    def read(self, rd, overlay=None):
        try:
            return self._read(rd, overlay)
        except (KitchenError, struct.error, IndexError):
            return None

    def _read(self, rd, overlay):
        if (overlay_name(rd) if overlay is None else overlay) != LOBBY_OVERLAY:
            self._lobby = {}
            return None
        mem = Mem(rd)
        p, k = mem.u32(SAVE_PTR), mem.u32(KITCHEN_PTR)
        if not (_ptr_ok(p) and _ptr_ok(k)):
            return None
        chefs = self.chefs(mem, p)
        duty = [c for c in chefs if c["on_duty"]]
        tier = len(duty) - 1
        if tier < 0 or tier > 4:
            return None
        level = mem.s8(p + FIRST_CHEF_LEVEL)
        if not 1 <= level <= 9:
            return None
        count = mem.u8(COUNTS - 1 + level)
        order = struct.unpack("<16I", mem.raw(k + 0x8C, 64))
        cats = mem.raw(CATS + 16 * tier, 16)
        ingredients = []
        for iid in order[:count]:
            if iid > 15:
                return None
            name = self._msg(mem, LOBBY_MSG, 172 + 16 * tier + iid, self._lobby)
            ingredients.append({"id": iid, "name": name, "cat": cats[iid]})
        state = {
            "open": menu_state(rd, LOBBY_OVERLAY),
            "tier": tier,
            "chefs": chefs,
            "ingredients": ingredients,
            "combos": self.combos(mem, tier, ingredients),
            "meal": self.meal(mem, p, k, cats, tier),
        }
        state["open"] = bool(state["open"])
        if state["combos"]:
            state["best"] = state["combos"][0]
        return state

    def combos(self, mem, tier, ingredients):
        by_cat = {}
        for ing in ingredients:
            by_cat.setdefault(ing["cat"], []).append(ing["name"])
        out = []
        for a in sorted(by_cat):
            for b in sorted(by_cat):
                if b < a or (a == b and len(by_cat[a]) < 2):
                    continue
                eff = _effects(mem, tier, pair_index(a, b))
                out.append(
                    {
                        "cats": (a, b),
                        "left": by_cat[a],
                        "right": by_cat[b],
                        "same": a == b,
                        "effects": eff,
                        "effect": effect_text(sorted(eff, key=_rank)),
                        "negative": is_negative(eff),
                    }
                )
        out.sort(key=lambda c: sort_key(c["effects"], c["cats"]))
        return out

    def meal(self, mem, p, k, cats, tier):
        if mem.u8(p + ATE_FLAG) != 1:
            return None
        a, b = mem.s32(k + 0x74), mem.s32(k + 0x78)
        t = mem.s32(k + 0x80)
        if not (0 <= a <= 15 and 0 <= b <= 15 and 0 <= t <= 4):
            return None
        names = [self._msg(mem, LOBBY_MSG, 172 + 16 * t + i, self._lobby) for i in (a, b)]
        tcats = mem.raw(CATS + 16 * t, 16)
        eff = _effects(mem, t, pair_index(tcats[a], tcats[b]))
        fired = [x for x in mem.raw(p + WHIM_FIRED, CHEF_SLOTS) if x]
        whim = None
        if fired:
            try:
                whim = self._msg(mem, EBOOT_MSG, 1124 + fired[0], self._eboot)
                whim = whim.removeprefix("Felyne ")
            except KitchenError:
                whim = None
        return {"ingredients": names, "effect": effect_text(eff), "whim": whim, "ids": [a, b], "tier": t}


def join_names(names, limit=None):
    s = " / ".join(names)
    if limit and len(s) > limit:
        s = s[: max(1, limit - 3)].rstrip(" /") + "..."
    return s


def combo_names(c, limit=None):
    if c["same"]:
        s = " + ".join(c["left"]) if len(c["left"]) == 2 else join_names(c["left"]) + ", any two"
        return join_names([s], limit) if limit else s
    half = (limit - 5) // 2 if limit else None
    return "{}  +  {}".format(join_names(c["left"], half), join_names(c["right"], half))


def meal_line(meal):
    if not isinstance(meal, dict) or not meal.get("ingredients"):
        return None
    s = "Meal: {}, {}".format(" + ".join(meal["ingredients"]), meal.get("effect") or "Nothing")
    if meal.get("whim"):
        s += ", " + str(meal["whim"])
    return s


def chef_line(chefs):
    return "  ".join("%s Lv%d" % (c["name"], c["level"]) for c in chefs if c["on_duty"])


def whim_text(chef):
    if not chef.get("whims"):
        return "{}: hidden".format(chef["name"])
    return "{}: {}".format(chef["name"], ", ".join("%s %d%%" % (w["name"], w["pct"]) for w in chef["whims"]))


class SnapshotReader:
    def __init__(self, path_or_bytes):
        if isinstance(path_or_bytes, (bytes, bytearray)):
            self.d = path_or_bytes
        else:
            with open(path_or_bytes, "rb") as f:
                self.d = f.read()

    def __call__(self, addr, n):
        o = (addr & 0x3FFFFFFF) - BASE
        if o < 0 or n <= 0 or o + n > len(self.d):
            return None
        return bytes(self.d[o : o + n])


def pick(c):
    if c["same"]:
        return c["left"][0], 0, c["left"][1], max(0, len(c["left"]) - 2)
    return c["left"][0], len(c["left"]) - 1, c["right"][0], len(c["right"]) - 1


def _or(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def options_tip(c):
    if c["same"]:
        if len(c["left"]) == 2:
            return " + ".join(c["left"]), c["effect"]
        return "Any two of " + ", ".join(c["left"][:-1]) + " and " + c["left"][-1], c["effect"]
    return _or(c["left"]), "with " + _or(c["right"]) + "   " + c["effect"]


def _rank(e):
    t, v = e
    return (v < 0, 0 if t == 1 else 1 if t in (3, 4) else 2 if t == 2 else 3)


def ordered_effects(c):
    return sorted(c["effects"], key=_rank)


def main_effect(c):
    e = ordered_effects(c)
    return e[0] if e else None


def one_effect(e):
    return effect_text([e])


def whim_list(chef):
    if not chef.get("whims"):
        return "Skills unknown"
    return "   ".join("%s %d%%" % (w["name"], w["pct"]) for w in chef["whims"])
