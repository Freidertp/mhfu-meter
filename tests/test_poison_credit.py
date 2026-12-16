import unittest

import cairo

from mhfu_meter import analysis as A
from mhfu_meter.config import Config
from mhfu_meter.demo import DemoEngine
from mhfu_meter.tracker import Tracker
from mhfu_meter.ui import app as UA
from mhfu_meter.ui import tooltip
from mhfu_meter.ui import uistate as U
from tests.e2e import ui_probe as P
from tests.test_core import smp, src
from tests.test_phase2 import PEND, ST, nd, pm


def poisoned_run(buildups, ticks, tick_in_flag_frame=False):
    tr = Tracker(Config())
    t, hp, acc = 1.0, 1000, [0, 0, 0, 0]
    tr.feed(smp(t, [pm(status=ST)]))
    for h, b in buildups:
        t += 1
        acc[h] += 100
        tr.feed(smp(t, [pm(hp=hp, acc=tuple(acc), pend=PEND, status=ST, st_pend=[0, 0, b, 0, 0], node=nd(h))]))
        t += 0.03
        hp -= 95
        tr.feed(smp(t, [pm(hp=hp, acc=tuple(acc), status=ST)]))
    t += 1
    for k, drop in enumerate(ticks):
        t += 1
        if k == 0 and tick_in_flag_frame:
            hp -= drop
        elif k == 0:
            tr.feed(smp(t, [pm(hp=hp, acc=tuple(acc), status=ST, flags=4)]))
            t += 1
            hp -= drop
        else:
            hp -= drop
        tr.feed(smp(t, [pm(hp=hp, acc=tuple(acc), status=ST, flags=4)]))
    return tr


class PoisonCredit(unittest.TestCase):
    def test_solo_is_exact_and_has_no_poison_source(self):
        tr = poisoned_run([(0, 7)], [10, 10, 10])
        s = tr.snapshot()
        self.assertIsNone(src(s, "poison"))
        h0 = src(s, "h0")
        self.assertEqual(h0["damage"], 95 + 30)
        self.assertEqual(h0["hits"], 1)
        self.assertEqual(h0["est_damage"], 0)
        dots = [h for h in s["log"]["hits"] if h.get("dot")]
        self.assertEqual([(h["src"], h["dmg"], h["est"]) for h in dots], [("h0", 10, False)] * 3)
        self.assertTrue(all(h["syn"] for h in dots))

    def test_first_tick_in_the_frame_the_flag_rises(self):
        tr = poisoned_run([(0, 7)], [10, 10], tick_in_flag_frame=True)
        s = tr.snapshot()
        self.assertIsNone(src(s, "poison"))
        self.assertEqual(src(s, "h0")["damage"], 95 + 20)

    def test_two_hunters_split_by_buildup_and_marked_estimated(self):
        tr = poisoned_run([(0, 30), (1, 10)], [10, 10, 10, 10])
        s = tr.snapshot()
        self.assertIsNone(src(s, "poison"))
        self.assertEqual(src(s, "h0")["damage"], 95 + 30)
        self.assertEqual(src(s, "h1")["damage"], 95 + 10)
        dots = [h for h in s["log"]["hits"] if h.get("dot")]
        self.assertEqual(sum(h["dmg"] for h in dots), 40)
        self.assertTrue(all(h["est"] for h in dots))
        self.assertEqual(src(s, "h1")["est_damage"], 10)
        self.assertEqual(s["totals"]["damage"], 190 + 40)

    def test_no_known_buildup_stays_a_poison_source(self):
        tr = Tracker(Config())
        tr.feed(smp(1, [pm(status=ST)]))
        tr.feed(smp(2, [pm(status=ST, flags=4)]))
        tr.feed(smp(3, [pm(hp=990, status=ST, flags=4)]))
        self.assertEqual(src(tr.snapshot(), "poison")["damage"], 10)

    def test_second_poisoning_uses_its_own_cycle(self):
        tr = poisoned_run([(0, 7)], [10])
        t = 20.0
        tr.feed(smp(t, [pm(hp=895, acc=(100, 0, 0, 0), status=ST)]))
        tr.feed(smp(t + 1, [pm(hp=895, acc=(200, 0, 0, 0), pend=PEND, status=ST, st_pend=[0, 0, 9, 0, 0], node=nd(1))]))
        tr.feed(smp(t + 1.03, [pm(hp=800, acc=(200, 0, 0, 0), status=ST)]))
        tr.feed(smp(t + 2, [pm(hp=800, acc=(200, 0, 0, 0), status=ST, flags=4)]))
        tr.feed(smp(t + 3, [pm(hp=790, acc=(200, 0, 0, 0), status=ST, flags=4)]))
        dots = [(h["src"], h["dmg"]) for h in tr.snapshot()["log"]["hits"] if h.get("dot")]
        self.assertEqual(dots[0], ("h0", 10))
        self.assertEqual(dots[-1], ("h0", 10))


def hit(t, src_, dmg, **kw):
    d = {
        "t": t,
        "src": src_,
        "m": "m",
        "part": 0,
        "raw": dmg,
        "dmg": dmg,
        "mot": 20,
        "dt": 1,
        "crit": 0,
        "ko": 0,
        "pre": False,
        "syn": False,
        "est": False,
        "sec": 0,
        "hpb": 500,
    }
    d.update(kw)
    return d


def log_of(hits, felyne=False):
    return {
        "v": 1,
        "hits": hits,
        "monsters": {"m": {"name": "Rathian", "large": True, "max_hp": 1000, "species": 1}},
        "hunters": {
            "0": {"weapon": "hbg", "name": "Hunter", "local": True, "felyne": False},
            "1": {"weapon": None, "name": "Palico", "local": False, "felyne": True},
        },
        "taken": [],
        "faints": [],
        "shots": [],
    }


LABELS = {
    "h0": {"label": "Hunter", "local": True, "kind": "player", "weapon": "hbg"},
    "h1": {"label": "Palico", "local": False, "kind": "comrade", "weapon": None},
}


class PoisonRows(unittest.TestCase):
    def setUp(self):
        self.log = log_of(
            [
                hit(1, "h0", 47, ammo=22, st={"poison": 30}),
                hit(2, "h0", 20, ammo=22),
                hit(5, "h0", 10, syn=True, dot=1, raw=0, mot=0, dt=0, ammo=None),
                hit(8, "h0", 10, syn=True, dot=1, raw=0, mot=0, dt=0, est=True),
            ]
        )

    def test_damage_row_includes_dot_without_counting_hits(self):
        t = A.damage_table(self.log, "quest", LABELS)
        self.assertEqual([r["id"] for r in t["rows"]], ["h0"])
        r = t["rows"][0]
        self.assertEqual((r["damage"], r["hits"], r["est"]), (87, 2, True))
        self.assertEqual(r["max_hit"], 47)
        self.assertEqual(r["avg_hit"], 33.5)

    def test_drill_down_has_a_separate_poison_row(self):
        rows = A.attacks(self.log, "quest", "h0")
        by = {r["name"]: r for r in rows}
        self.assertEqual(set(by), {"Poison S Lv1", "Poison"})
        self.assertEqual((by["Poison S Lv1"]["damage"], by["Poison S Lv1"]["hits"]), (67, 2))
        self.assertEqual(
            (by["Poison"]["damage"], by["Poison"]["hits"], by["Poison"]["dot"], by["Poison"]["est"]),
            (20, 0, True, True),
        )
        self.assertAlmostEqual(sum(r["pct"] for r in rows), 100.0, delta=0.2)

    def test_melee_weapon_gets_the_same_poison_row(self):
        log = log_of([hit(1, "h0", 30, mot=48), hit(3, "h0", 10, syn=True, dot=1, raw=0, mot=0, dt=0)])
        log["hunters"]["0"]["weapon"] = "gs"
        rows = A.attacks(log, "quest", "h0")
        self.assertEqual(sorted(r["name"] for r in rows), ["Overhead Slash / Draw Attack", "Poison"])


class FelyneRows(unittest.TestCase):
    def test_felyne_attacks_grouped_by_power(self):
        log = log_of(
            [
                hit(1, "h1", 6, mot=10, dt=1),
                hit(2, "h1", 7, mot=10, dt=1),
                hit(3, "h1", 12, mot=12, dt=2, syn=True, raw=0),
                hit(4, "h1", 13, mot=12, dt=2, syn=True, raw=0),
            ]
        )
        rows = A.attacks(log, "quest", "h1")
        self.assertEqual(
            [(r["name"], r["damage"], r["hits"]) for r in rows],
            [("Attack (power 12)", 25, 2), ("Attack (power 10)", 13, 2)],
        )
        self.assertTrue(all(not r["known"] for r in rows))

    def test_old_felyne_synced_hit_without_power(self):
        log = log_of([hit(1, "h1", 12, mot=0, dt=0, syn=True, raw=0)])
        self.assertEqual(A.attacks(log, "quest", "h1")[0]["name"], "Attack (unknown power)")


class Cfg:
    numbers = "full"
    rank_numbers = False
    theme = "glassmin_a"

    def __init__(self, **kw):
        self.__dict__.update(kw)


def painted(log, drill=None, hover=None, **opts):
    e = DemoEngine(skip=160)
    e.force_status("quest")
    e.start()
    snap = UA.sanitize(e.snapshot())
    snap["log"] = log
    snap["quest"]["carts"] = 2
    snap["sources"] = [
        {
            "id": "h0",
            "kind": "player",
            "label": "Hunter",
            "local": True,
            "weapon": "hbg",
            "name": "Hunter",
            "damage": 1,
            "pct": 100.0,
            "dps": 1.0,
            "hits": 1,
            "max_hit": 1,
            "avg_hit": 1.0,
            "est_damage": 0,
        },
        {
            "id": "h1",
            "kind": "comrade",
            "label": "Palico",
            "local": False,
            "weapon": None,
            "name": None,
            "damage": 1,
            "pct": 0.0,
            "dps": 0.0,
            "hits": 1,
            "max_hit": 1,
            "avg_hit": 1.0,
            "est_damage": 0,
        },
    ]
    st = U.new_state(snap, Cfg(**opts), {})
    st["view"], st["drill"] = "damage", drill
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    UA.render(cr, st, 380, 0.85, draw=False)
    if hover is not None:
        st["hover"] = next(r[4] for r in st["regions"] if hover(r[4]))
    with P.capturing() as cap:
        cap.on = True
        UA.render(cr, st, 380, 0.85, draw=True)
        cap.on = False
    return [i.text for i in cap.items if i.kind == "text"], st


GUN = log_of(
    [
        hit(1, "h0", 47, ammo=22, st={"poison": 30}),
        hit(2, "h0", 20, ammo=24, st={"s4": 25}),
        hit(5, "h0", 10, syn=True, dot=1, raw=0, mot=0, dt=0),
        hit(8, "h0", 10, syn=True, dot=1, raw=0, mot=0, dt=0),
        hit(9, "h1", 6, mot=10, dt=1),
    ]
)


FULL = {"drill_cols": "full", "status_inline": True, "show_total": True}


def tip_of(st, act):
    return tooltip.content(st, act)


class Views(unittest.TestCase):
    def test_default_layout(self):
        txt, _ = painted(GUN)
        self.assertNotIn("Poison", txt)
        self.assertNotIn("Total", txt)
        txt, _ = painted(GUN, drill=("attacks", "h0"))
        self.assertTrue({"Dmg", "%"} <= set(txt))
        self.assertFalse({"Hits", "Avg"} & set(txt))
        self.assertIn("Poison S Lv1", txt)
        self.assertFalse([t for t in txt if t.startswith("Poison ") and t[7:].isdigit()])
        self.assertFalse([t for t in txt if t.startswith("Carts")])
        self.assertTrue([t for t in painted(GUN)[0] if t.startswith("Carts")])

    def test_full_layout_still_available(self):
        txt, _ = painted(GUN, **FULL)
        self.assertIn("Total", txt)
        txt, _ = painted(GUN, drill=("attacks", "h0"), **FULL)
        self.assertTrue({"Dmg", "%", "Hits", "Avg"} <= set(txt))
        self.assertIn("Poison 30", txt)

    def test_no_fixed_footer(self):
        _, st = painted(GUN, drill=("attacks", "h0"))
        _, st2 = painted(GUN, drill=("attacks", "h0"), hover=lambda a: a[0] == "row")
        cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        self.assertEqual(UA.render(cr, st, 380, 0.85, draw=False), UA.render(cr, st2, 380, 0.85, draw=False))

    def test_palico_is_clickable_and_has_a_tooltip(self):
        txt, st = painted(GUN)
        self.assertIn("Palico", txt)
        self.assertIn(("drill", ("attacks", "h1")), [r[4] for r in st["regions"]])
        txt, st = painted(GUN, drill=("attacks", "h1"), hover=lambda a: a[0] == "row")
        self.assertIn("Attack (power 10)", txt)
        title, rows, _ = tip_of(st, st["hover"])
        self.assertEqual(title, "Attack (power 10)")
        self.assertEqual(dict(rows)["Min / max hit"], "6 / 6")
        self.assertEqual(dict(rows)["Avg hit"], "6.0")
        self.assertEqual(dict(rows)["Crits"], "0.0%")

    def test_header_tooltip(self):
        _, st = painted(GUN, drill=("attacks", "h0"), hover=lambda a: a == ("hdr", "Avg"), **FULL)
        self.assertEqual(st["tips"][("hdr", "Avg")], ("Avg", "Damage per hit"))
        self.assertEqual(tip_of(st, ("hdr", "Avg")), ("Avg", [], "Damage per hit"))

    def test_status_buildup_and_poison_in_tooltip(self):
        _, st = painted(GUN, drill=("attacks", "h0"), hover=lambda a: a == ("row", "a:22"))
        rows = dict(tip_of(st, st["hover"])[1])
        self.assertEqual(rows["Poison buildup"], "30")
        self.assertEqual(rows["Hits"], "1")
        poison = next(a for a in st["tips"] if a[0] == "row" and st["tips"][a][0] == "Poison")
        title, rows, note = tip_of(st, poison)
        self.assertEqual(note, "Damage over time, not hits")
        self.assertEqual(dict(rows)["Damage"], "20")

    def test_total_in_title_tooltip(self):
        txt, st = painted(GUN)
        self.assertNotIn("Total", txt)
        title, rows, _ = tip_of(st, ("mode_menu",))
        self.assertEqual(title, "Total")
        self.assertTrue({"Damage", "Group DPS", "Hits", "Quest time"} <= {a for a, _ in rows})
        txt, st = painted(GUN, show_total=True)
        self.assertIn("Total", txt)
        self.assertNotIn(("mode_menu",), st["tips"])

    def test_tooltip_hidden_while_a_menu_is_open(self):
        _, st = painted(GUN)
        self.assertIsNotNone(tip_of(st, ("mode_menu",)))
        self.assertIsNone(tip_of(dict(st, menu="mode"), ("mode_menu",)))
        self.assertIsNone(tip_of(st, None))

    def test_tooltip_placement_stays_inside_and_flips(self):
        self.assertEqual(tooltip.place(100, 50, 10, 10, 500, 500), (24, 26))
        x, y = tooltip.place(100, 50, 480, 480, 500, 500)
        self.assertTrue(x + 100 <= 500 and y + 50 <= 500 and x < 480 and y < 480)

    def test_inpanel_fallback_draws_inside_the_panel(self):
        _, st = painted(GUN, hover=lambda a: a[0] == "drill")
        st.update(tip_inpanel=True, pointer=(300, 200))
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 380, 400)
        UA.render(cairo.Context(surf), st, 380, 0.85, draw=True)
        st2 = dict(st, tip_inpanel=False)
        surf2 = cairo.ImageSurface(cairo.FORMAT_ARGB32, 380, 400)
        UA.render(cairo.Context(surf2), st2, 380, 0.85, draw=True)
        self.assertNotEqual(bytes(surf.get_data()), bytes(surf2.get_data()))

    def test_options_short_columns_no_inline_status_no_total(self):
        txt, _ = painted(GUN, drill=("attacks", "h0"), drill_cols="short", status_inline=False)
        self.assertNotIn("Hits", txt)
        self.assertNotIn("Avg", txt)
        self.assertIn("Dmg", txt)

    def test_defaults(self):
        self.assertEqual(U.new_state({"status": "village"}, None, {})["numbers"], "full")
        from mhfu_meter.ui import settings

        d = settings.UiSettings()
        self.assertEqual((d.numbers, d.drill_cols, d.status_inline, d.show_total), ("full", "short", False, False))
        st = U.new_state({"status": "village"}, None, {})
        self.assertEqual((st["drill_cols"], st["status_inline"], st["show_total"]), ("short", False, False))


if __name__ == "__main__":
    unittest.main()
