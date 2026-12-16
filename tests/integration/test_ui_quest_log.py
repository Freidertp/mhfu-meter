import os
import shutil
import tempfile
import unittest

import cairo

from mhfu_meter import analysis, history
from mhfu_meter.config import Config, load_config
from mhfu_meter.engine import Engine
from mhfu_meter.store import TRASH_KEEP, Store
from mhfu_meter.ui import app as A
from mhfu_meter.ui import uistate as U


def rec(i, **kw):
    d = {
        "id": f"20260101-{i:06d}",
        "started": f"2026-01-01T10:{i % 60:02d}:00",
        "duration_s": 100 + i,
        "outcome": "clear",
        "captured": False,
        "carts": 0,
        "targets": ["Rathalos"],
        "target_species": [1],
        "players": [{"label": "You", "local": True, "damage": 1000 + i, "pct": 100.0, "dps": 10.0}],
        "total_damage": 1000 + i,
    }
    d.update(kw)
    return d


class StoreLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.s = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def fill(self, n):
        return [self.s.save(rec(i)) for i in range(1, n + 1)]

    def test_delete_moves_to_trash(self):
        a, b = self.fill(2)
        self.assertTrue(self.s.delete(a))
        self.assertEqual([r["id"] for r in self.s.list(0)], [b])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "trash", a + ".json")))
        self.assertIsNone(self.s.load(a))
        self.assertFalse(self.s.delete(a))
        self.assertFalse(self.s.delete("../etc/passwd"))

    def test_trash_keeps_last_n(self):
        ids = self.fill(TRASH_KEEP + 5)
        for i in ids:
            self.s.delete(i)
        self.assertEqual(len(os.listdir(os.path.join(self.tmp, "trash"))), TRASH_KEEP)

    def test_trash_name_collision(self):
        a = self.fill(1)[0]
        self.s.delete(a)
        self.s.save(rec(1))
        self.assertTrue(self.s.delete(a))
        self.assertEqual(len(os.listdir(os.path.join(self.tmp, "trash"))), 2)

    def test_pin_note_and_listing(self):
        a, b = self.fill(2)
        self.assertTrue(self.s.pin(a))
        self.assertTrue(self.s.set_note(b, "  first   try \n"))
        rows = {r["id"]: r for r in self.s.list(0)}
        self.assertTrue(rows[a]["pinned"])
        self.assertFalse(rows[b]["pinned"])
        self.assertEqual(rows[b]["note"], "first try")
        self.assertFalse(self.s.pin("nope"))
        self.s.pin(a, False)
        self.assertFalse(self.s.is_pinned(a))
        self.assertFalse(any(n.startswith(".tmp") for n in os.listdir(self.tmp)))

    def test_corrupt_meta_ignored(self):
        a = self.fill(1)[0]
        with open(os.path.join(self.tmp, "quest-meta.json"), "w") as f:
            f.write("{nope")
        self.assertEqual(self.s.list(0)[0]["id"], a)
        self.assertTrue(self.s.pin(a))

    def test_delete_all_keeps_pinned(self):
        ids = self.fill(4)
        self.s.pin(ids[1])
        self.assertEqual(self.s.delete_all(), 3)
        self.assertEqual([r["id"] for r in self.s.list(0)], [ids[1]])

    def test_prune_oldest_unpinned(self):
        ids = self.fill(6)
        self.s.pin(ids[0])
        self.assertEqual(self.s.prune(3), 2)
        left = [r["id"] for r in self.s.list(0)]
        self.assertEqual(set(left), {ids[0], ids[3], ids[4], ids[5]})
        self.assertEqual(self.s.prune(0), 0)

    def test_prune_unlimited_and_under_limit(self):
        self.fill(3)
        self.assertEqual(self.s.prune(0), 0)
        self.assertEqual(self.s.prune(10), 0)

    def test_nothing_outside_data_dir(self):
        before = set(os.listdir(os.path.dirname(self.tmp)))
        ids = self.fill(3)
        self.s.delete_all()
        self.s.delete(ids[0])
        self.assertEqual(set(os.listdir(os.path.dirname(self.tmp))), before)

    def test_config_max_quests(self):
        p = os.path.join(self.tmp, "c.toml")
        with open(p, "w") as f:
            f.write("[meter]\nmax_quests = 5\n")
        self.assertEqual(load_config(p).max_quests, 5)
        self.assertEqual(Config().max_quests, 200)


class NoPoller:
    status = "no_emulator"

    def poll(self):
        return None

    def close(self):
        pass


class EngineLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_auto_prune_after_save(self):
        eng = Engine(Config(data_dir=self.tmp, max_quests=2), poller=NoPoller())
        pinned = eng.store.save(rec(1))
        eng.pin_quest(pinned)
        for i in (2, 3, 4):
            eng.store.save(rec(i))
        eng.tracker._finished = [rec(5)]
        eng._save_finished()
        ids = {r["id"] for r in eng.history(0)}
        self.assertEqual(len(ids), 3)
        self.assertIn(pinned, ids)


class ControllerLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.eng = Engine(Config(data_dir=self.tmp), poller=NoPoller())
        self.ids = [self.eng.store.save(rec(i)) for i in range(1, 21)]
        self.t = 0.0
        snap = A.sanitize(self.eng.snapshot())
        st = U.new_state(snap, None, {})
        st["view"] = "history"
        self.ctl = U.Controller(
            self.eng,
            st,
            320,
            0.85,
            render_fn=A.render,
            clock=lambda: self.t,
            pref_file=os.path.join(self.tmp, "ui.json"),
        )
        self.ctl._reload_history()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def layout(self):
        s = self.ctl.state
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 320, 900)
        A.render(cairo.Context(surf), s, 320, 0.85, draw=True)

    def center(self, act):
        self.layout()
        for r in reversed(self.ctl.state["menu_regions"] + self.ctl.state["regions"]):
            if r[4] == act:
                return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        self.fail(f"no region for {act!r}")
        return None

    def click(self, act):
        x, y = self.center(act)
        return self.ctl.click(x, y, 1)

    def test_row_buttons_exist_and_delete_needs_two_clicks(self):
        top = self.ctl.state["history_all"][0]["id"]
        act = ("delete", top)
        self.click(act)
        self.assertEqual(self.ctl.state["confirm"], act)
        self.assertEqual(self.eng.store.count(), 20)
        self.click(act)
        self.assertEqual(self.eng.store.count(), 19)
        self.assertNotIn(top, [h["id"] for h in self.ctl.state["history_all"]])
        self.assertIsNone(self.ctl.state["confirm"])

    def test_other_click_cancels_and_is_swallowed(self):
        row = self.ctl.state["history_all"][1]["id"]
        self.click(("delete", row))
        self.assertEqual(self.click(("open_saved", row)), None)
        self.assertIsNone(self.ctl.state["confirm"])
        self.assertIsNone(self.ctl.state["saved"])
        self.assertEqual(self.eng.store.count(), 20)
        self.click(("delete", row))
        self.ctl.click(5, 5, 3)
        self.assertIsNone(self.ctl.state["confirm"])

    def test_confirm_expires(self):
        row = self.ctl.state["history_all"][0]["id"]
        self.click(("delete", row))
        self.t += 10
        self.ctl.expire_confirm()
        self.assertIsNone(self.ctl.state["confirm"])

    def test_pin_toggles_and_shows(self):
        row = self.ctl.state["history_all"][2]["id"]
        self.click(("pin", row))
        self.assertTrue(self.ctl.state["history_all"][2]["pinned"])
        self.click(("pin", row))
        self.assertFalse(self.ctl.state["history_all"][2]["pinned"])

    def test_paging_and_wheel(self):
        st = self.ctl.state
        self.assertEqual(st["hist_off"], 0)
        self.click(("hist_page", 1))
        self.assertEqual(st["hist_off"], 8)
        self.click(("hist_page", 1))
        self.assertEqual(st["hist_off"], 12)
        self.assertTrue(self.ctl.scroll(-1))
        self.assertEqual(st["hist_off"], 10)
        self.assertTrue(self.ctl.scroll(1))
        self.assertEqual(st["hist_off"], 12)
        st["view"] = "damage"
        self.assertFalse(self.ctl.scroll(1))
        self.assertEqual(history.page_label(12, 20, 8), "13-20 of 20")

    def test_open_row_from_later_page(self):
        self.click(("hist_page", 1))
        qid = self.ctl.state["history_all"][9]["id"]
        self.click(("open_saved", qid))
        self.assertEqual(self.ctl.state["saved"]["id"], qid)

    def test_clear_all_menu_flow_keeps_pinned(self):
        self.eng.pin_quest(self.ids[3])
        self.ctl._reload_history()
        self.ctl.apply(("main_menu",))
        act = ("menu_item", "clear")
        self.layout()
        self.click(act)
        self.assertEqual(self.ctl.state["confirm"], act)
        self.assertEqual(self.ctl.state["menu"], "main")
        self.assertEqual(self.eng.store.count(), 20)
        self.click(act)
        self.assertEqual([r["id"] for r in self.eng.history(0)], [self.ids[3]])
        self.assertIsNone(self.ctl.state["menu"])

    def test_clear_all_cancelled_by_outside_click(self):
        self.ctl.apply(("main_menu",))
        self.click(("menu_item", "clear"))
        self.ctl.click(310, 880, 1)
        self.assertIsNone(self.ctl.state["confirm"])
        self.assertEqual(self.eng.store.count(), 20)

    def test_note_shown_without_error(self):
        self.eng.note_quest(self.ids[-1], "first clear")
        self.ctl._reload_history()
        self.layout()

    def test_session_row_and_total(self):
        st = self.ctl.state
        self.assertNotIn(("open_session",), [r[4] for r in st.get("regions") or []])
        full = [
            dict(
                rec(i),
                log={
                    "hits": [
                        {"t": 1.0, "src": "h0", "dmg": 100, "raw": 100},
                        {"t": 9.0, "src": "h0", "dmg": 50, "raw": 50},
                    ]
                },
            )
            for i in (1, 2)
        ]
        tab = analysis.session_table(full)
        self.assertEqual(tab["quests"], 2)
        line = history.session_line(tab)
        self.assertEqual(line[0], 2)
        self.assertIsNone(history.session_line({"quests": 0, "rows": []}))
        st["session"] = full
        self.center(("open_session",))
        self.click(("open_session",))
        self.assertEqual((st["view"], st["segment"]), ("damage", "session"))


if __name__ == "__main__":
    unittest.main()
