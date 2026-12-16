import unittest
from pathlib import Path

import cairo

from mhfu_meter import analysis, kitchen
from mhfu_meter.ui import app as A
from mhfu_meter.ui import uistate as U
from mhfu_meter.visibility import Visibility
from tests.support.data import CAPTURES

SNAP = Path(CAPTURES) / "kitchen"


def snap(name):
    p = SNAP / (name + ".bin")
    if not p.exists():
        raise unittest.SkipTest("no snapshot " + name)
    return kitchen.SnapshotReader(str(p))


def combo(k, a, b):
    return next(c for c in k["combos"] if c["cats"] == (a, b))["effect"]


class Menu(unittest.TestCase):
    def test_open_states(self):
        self.assertEqual(kitchen.menu_state(snap("menu3")), 1)
        self.assertEqual(kitchen.menu_state(snap("menu1")), 1)
        self.assertEqual(kitchen.menu_state(snap("ate1")), 2)
        for n in ("k1", "k2", "k3", "ate2", "ate3"):
            self.assertEqual(kitchen.menu_state(snap(n)), 0, n)

    def test_open_flag(self):
        d = kitchen.Decoder()
        self.assertTrue(d.read(snap("menu3"))["open"])
        self.assertTrue(d.read(snap("ate1"))["open"])
        self.assertFalse(d.read(snap("k1"))["open"])

    def test_unreadable(self):
        self.assertIsNone(kitchen.Decoder().read(lambda a, n: None))
        self.assertEqual(kitchen.menu_state(lambda a, n: None), 0)
        self.assertIsNone(kitchen.Decoder().read(snap("k2")))


class Menu3(unittest.TestCase):
    def setUp(self):
        self.k = kitchen.Decoder().read(snap("menu3"))

    def test_ingredients_and_chefs(self):
        self.assertEqual(
            [i["name"] for i in self.k["ingredients"]],
            [
                "Sliced Cactus",
                "Spotted Onion",
                "Wild Bacon",
                "Spicy Sausage",
                "Mild Herb",
                "Aged Cheese",
                "Tuna Head",
                "Hardtack",
                "Snake Salmon",
            ],
        )
        self.assertEqual(kitchen.chef_line(self.k["chefs"]), "Samba Lv4  Andore Lv3")
        self.assertEqual(self.k["tier"], 1)

    def test_effects(self):
        k = self.k
        self.assertEqual(combo(k, 0, 0), "HP +20")
        self.assertEqual(combo(k, 0, 3), "Defense +15")
        self.assertEqual(combo(k, 1, 3), "Attack +3")
        self.assertEqual(combo(k, 2, 2), "Attack +3")
        self.assertEqual(combo(k, 0, 2), "Nothing")
        self.assertEqual(combo(k, 0, 5), "HP -20")

    def test_order(self):
        eff = [c["effect"] for c in self.k["combos"]]
        self.assertEqual(eff[0], "Attack +3")
        self.assertEqual(eff[-1], "HP -10, Stamina -25")
        neg = [c["negative"] for c in self.k["combos"]]
        self.assertEqual(neg, sorted(neg))
        self.assertLess(eff.index("HP +20"), eff.index("Defense +15"))
        self.assertLess(eff.index("Defense +15"), eff.index("Nothing"))
        self.assertEqual(self.k["best"], self.k["combos"][0])

    def test_names_and_whims(self):
        rows = [kitchen.combo_names(c) for c in self.k["combos"]]
        self.assertIn("Wild Bacon + Spicy Sausage", rows)
        self.assertIn("Wild Bacon / Spicy Sausage  +  Hardtack", rows)
        self.assertTrue(all("Meat" not in r and "Bran" not in r for r in rows))
        short = kitchen.combo_names(self.k["combos"][0], 30)
        self.assertTrue(short.endswith("...") or len(short) <= 30)
        self.assertEqual(kitchen.whim_text(self.k["chefs"][0]), "Samba: Aim 25%, Frugality 30%, Blunt Force 45%")
        self.assertEqual(kitchen.whim_text({"name": "X", "whims": None}), "X: hidden")


class Eaten(unittest.TestCase):
    def test_ate3(self):
        m = kitchen.Decoder().read(snap("ate3"))["meal"]
        self.assertEqual(m["ingredients"], ["Wild Bacon", "Spicy Sausage"])
        self.assertEqual(m["effect"], "HP +20")
        self.assertEqual(kitchen.meal_line(m), "Meal: Wild Bacon + Spicy Sausage, HP +20")

    def test_ate2_and_none(self):
        self.assertEqual(kitchen.Decoder().read(snap("ate2"))["meal"]["effect"], "Nothing")
        self.assertIsNone(kitchen.Decoder().read(snap("k1"))["meal"])
        self.assertIsNone(kitchen.meal_line(None))

    def test_summary_and_view(self):
        rec = {
            "id": "q",
            "outcome": "clear",
            "duration_s": 60,
            "targets": ["X"],
            "players": [],
            "sources": [],
            "meal": {"ingredients": ["Wild Bacon", "Spicy Sausage"], "effect": "HP +20", "whim": None},
        }
        self.assertIn("Meal: Wild Bacon + Spicy Sausage, HP +20", analysis.summary_text(rec))
        st = U.new_state(A.sanitize({"status": "village"}), None, {})
        st["saved"], st["view"] = rec, "damage"
        A.render(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), st, 336, 0.85, draw=False)


class FoodView(unittest.TestCase):
    def test_render_menu3_and_message(self):
        k = kitchen.Decoder().read(snap("menu3"))
        for kk in (k, None):
            st = U.new_state(A.sanitize({"status": "village", "kitchen": kk}), None, {"mode": "food"})
            h = A.render(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), st, 336, 0.85, draw=False)
            self.assertGreater(h, 40)
        self.assertIn("food", U.MODE_IDS)

    def test_minimal_styles(self):
        for name in ("menu3", "menu1"):
            k = kitchen.Decoder().read(snap(name))
            for style in ("a", "b", "c"):
                for more in (False, True):
                    st = U.new_state(A.sanitize({"status": "village", "kitchen": k}), None, {"mode": "food"})
                    st["food_style"], st["food_more"] = style, more
                    h = A.render(
                        cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), st, 336, 0.85, draw=False
                    )
                    self.assertGreater(h, 100, (name, style))
                    self.assertEqual(st["_clipped"], [], (name, style, more))

    def test_pick_and_tips(self):
        k = kitchen.Decoder().read(snap("menu3"))
        c = k["combos"][0]
        self.assertEqual(kitchen.pick(c), ("Sliced Cactus", 2, "Hardtack", 0))
        self.assertEqual(
            kitchen.options_tip(c), ("Sliced Cactus, Spotted Onion or Mild Herb", "with Hardtack   Attack +3")
        )
        from mhfu_meter.ui import food

        lines = food.avoid_lines([c for c in k["combos"] if c["negative"]])
        self.assertEqual(
            [t for t, _ in lines],
            ["Aged Cheese with Wild Bacon, Tuna Head, Sliced Cactus", "Wild Bacon + Sliced Cactus"],
        )


class Auto(unittest.TestCase):
    def test_food_mode(self):
        v = Visibility(idle_history=True, has_history=lambda: True)
        village = {"status": "village", "kitchen": {"open": True}}
        self.assertTrue(v.update(village, 0))
        self.assertEqual(v.mode, "food")
        self.assertTrue(v.update({"status": "village", "kitchen": {"open": False}}, 1))
        self.assertEqual(v.mode, "history")
        v2 = Visibility()
        v2.update(village, 0)
        self.assertFalse(v2.update({"status": "village", "kitchen": None}, 1))
        self.assertIsNone(v2.mode)

    def test_never_in_quest(self):
        v = Visibility()
        v.update({"status": "quest", "monsters": [{"large": True}], "kitchen": {"open": True}}, 0)
        self.assertEqual(v.mode, "live")


if __name__ == "__main__":
    unittest.main()


class EngineMeal(unittest.TestCase):
    def test_meal_goes_into_next_record_once(self):
        from mhfu_meter.engine import Engine

        class P:
            kitchen = None
            status = "ok"

        class T:
            def __init__(s):
                s._finished = [{"id": "a"}]
                s.offline = None

            def pop_finished(s):
                d, s._finished = s._finished, []
                return d

            def set_history(s, h):
                pass

            def snapshot(s):
                return {"status": "village"}

        import tempfile

        from mhfu_meter.store import Store

        e = Engine(poller=P(), store=Store(tempfile.mkdtemp()))
        e.tracker = T()
        meal = {"ingredients": ["Wild Bacon", "Spicy Sausage"], "effect": "HP +20", "whim": None}
        e._note_meal({"meal": meal})
        e._save_finished()
        self.assertEqual(e.history(5)[0]["id"], "a")
        self.assertEqual(e.load_quest("a")["meal"], meal)
        e._note_meal({"meal": meal})
        e.tracker._finished = [{"id": "b"}]
        e._save_finished()
        self.assertNotIn("meal", e.load_quest("b"))
        e._note_meal({"meal": None})
        e._note_meal({"meal": meal})
        e.tracker._finished = [{"id": "c"}]
        e._save_finished()
        self.assertEqual(e.load_quest("c")["meal"], meal)
        self.assertEqual(e.snapshot()["kitchen"], None)


class MessageCache(unittest.TestCase):
    def test_reloaded_table_is_read_again_and_garbage_is_rejected(self):
        from mhfu_meter import kitchen as k

        mem = {"off": 8, "txt": b"Frozen Apples\0"}

        class M:
            def u32(self, a):
                return mem["off"]

            def cstr(self, a):
                return mem["txt"].split(b"\0")[0].decode("latin1")

        d, cache = k.Decoder(), {}
        self.assertEqual(d._msg(M(), 0, 1, cache), "Frozen Apples")
        mem.update(off=40, txt=b"\xa7\xdf\xe0\xe1\0")
        with self.assertRaises(k.KitchenError):
            d._msg(M(), 0, 1, cache)
        mem.update(txt=b"Frozen Apples\0")
        self.assertEqual(d._msg(M(), 0, 1, cache), "Frozen Apples")


class TranslatedNames(unittest.TestCase):
    def test_spanish_utf8_names_are_accepted(self):
        from mhfu_meter.kitchen import _clean_text

        for t in ("Salmón serpiente", "Menú del día", "Patata nueva", "Cabeza de atún"):
            self.assertTrue(_clean_text(t), t)

    def test_garbage_is_rejected(self):
        from mhfu_meter.kitchen import _clean_text

        for t in ("ẞàá…", "\x89\x9a", "ab\x01c"):
            self.assertFalse(_clean_text(t), repr(t))
