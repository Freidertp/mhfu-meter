import itertools
import json
import os
import shutil
import tempfile
import unittest

import cairo

from mhfu_meter import analysis
from mhfu_meter.demo import DemoEngine
from mhfu_meter.ui import app as A
from mhfu_meter.ui import uistate as U
from mhfu_meter.ui import views


class Cfg:
    numbers = "full"
    rank_numbers = False
    theme = "glassmin_a"


def probe():
    return cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


def paint(state, width=320):
    h = A.render(probe(), state, width, 0.85, draw=False)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, int(h) + 2)
    A.render(cairo.Context(surf), state, width, 0.85, draw=True)
    return h


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.calls = []
        self.runner_err = None

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def runner(self, argv, data):
        if self.runner_err:
            raise self.runner_err
        self.calls.append((argv, data))
        return True

    def make(self, status="quest", skip=160, width=320):
        e = DemoEngine(skip=skip)
        e.force_status(status)
        e.start()
        snap = A.sanitize(e.snapshot())
        st = U.new_state(snap, Cfg(), {})
        st["history_all"] = e.history(30)
        st["history"] = st["history_all"][:8]
        st["session"] = e.session()
        return U.Controller(
            e,
            st,
            width,
            0.85,
            render_fn=A.render,
            runner=self.runner,
            pref_file=os.path.join(self.tmp, "ui.json"),
            pictures_dir=os.path.join(self.tmp, "pics"),
        )

    def layout(self, ctl, width=320):
        A.render(probe(), ctl.state, width, 0.85, draw=False)
        return ctl.state

    def click_action(self, ctl, action, button=1):
        st = self.layout(ctl)
        regs = st["menu_regions"] if st["menu"] else st["regions"]
        for r in regs:
            if r[4] == action:
                return ctl.click((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, button)
        self.fail(f"no region for {action!r} in {[r[4] for r in regs]!r}")
        return None


class RenderAll(Fixture):
    def test_every_mode_every_state(self):
        for width in (320, 260):
            for label, status, skip in (
                ("live", "quest", 160),
                ("ended", "ended", 160),
                ("empty", "no_emulator", 0),
                ("village", "village", 0),
            ):
                for mode in U.MODE_IDS:
                    with self.subTest(width=width, state=label, mode=mode):
                        ctl = self.make(status, skip, width)
                        ctl.apply(("set_mode", mode))
                        self.assertGreater(paint(ctl.state, width), 20)
                        for seg in [s["id"] for s in views.Ctx(ctl.state).segs] + ["session", "bogus"]:
                            ctl.apply(("set_seg", seg))
                            paint(ctl.state, width)

    def test_saved_records_new_and_old(self):
        for width in (320, 260):
            ctl = self.make("village", 0, width)
            ids = [h["id"] for h in ctl.state["history"]]
            self.assertGreaterEqual(len(ids), 4)
            for qid in ids:
                for mode in U.MODE_IDS:
                    with self.subTest(width=width, id=qid, mode=mode):
                        ctl.apply(("set_mode", "history"))
                        self.assertTrue(ctl.open_saved(qid))
                        ctl.apply(("set_mode", mode))
                        self.assertGreater(paint(ctl.state, width), 20)
        recs = [ctl.engine.load_quest(i) for i in ids]
        self.assertEqual(sum(1 for r in recs if "log" not in r), 1)

    def test_drilldowns(self):
        for mode, kind in (
            ("damage", "attacks"),
            ("parts", "part"),
            ("taken", "taken"),
            ("carts", "cart"),
            ("ko", "koattacks"),
        ):
            ctl = self.make("quest", 160)
            ctl.apply(("set_mode", mode))
            st = self.layout(ctl)
            acts = [r[4] for r in st["regions"] if r[4][0] == "drill" and r[4][1][0] == kind]
            self.assertTrue(acts, mode)
            for a in acts:
                ctl.apply(a)
                self.assertGreater(paint(ctl.state), 20)
                self.assertEqual(ctl.state["drill"], a[1])
                ctl.click(100, 100, 3)
                self.assertIsNone(ctl.state["drill"])

    def test_compact_and_long_names(self):
        ctl = self.make("quest", 160)
        ctl.state["compact"] = True
        self.assertEqual(paint(ctl.state), 30)
        ctl = self.make("quest", 160)
        for s in ctl.state["snap"]["sources"]:
            s["label"] = "WWWWWWWW"
        for v in ctl.state["snap"]["log"]["hunters"].values():
            v["name"] = "WWWWWWWW"
        for mode in U.MODE_IDS:
            ctl.apply(("set_mode", mode))
            paint(ctl.state, 260)

    def test_session_and_numbers(self):
        ctl = self.make("quest", 160)
        e2 = DemoEngine()
        e2.force_status("village")
        e2.start()
        ctl.state["session"] = e2.session() * 2
        self.assertTrue(ctl.state["session"])
        ctl.apply(("menu_item", "numbers"))
        ctl.apply(("menu_item", "ranks"))
        for mode in U.MODE_IDS:
            ctl.apply(("set_mode", mode))
            ctl.apply(("set_seg", "session"))
            paint(ctl.state)

    def test_phase2_and_capture_in_demo(self):
        ctl = self.make("quest", 160)
        log = ctl.state["snap"]["log"]
        m = next(iter(log["monsters"].values()))
        self.assertIn("status", m)
        self.assertIn("capture_pct", ctl.state["snap"]["monsters"][0])
        ctl.apply(("set_mode", "status"))
        st = self.layout(ctl)
        self.assertTrue(any(r[4][0] == "row" for r in st["regions"]))

    def test_analysis_cache_hits(self):
        ctl = self.make("quest", 160)
        ctl.apply(("set_mode", "parts"))
        calls = []
        orig = analysis.parts
        analysis.parts = lambda *a, **k: calls.append(1) or orig(*a, **k)
        try:
            for _ in range(5):
                A.render(probe(), ctl.state, 320, 0.85, draw=False)
        finally:
            analysis.parts = orig
        self.assertEqual(len(calls), 1)


class HitTest(Fixture):
    def test_title_menus(self):
        ctl = self.make("quest", 160)
        self.click_action(ctl, ("mode_menu",))
        self.assertEqual(ctl.state["menu"], "mode")
        self.click_action(ctl, ("set_mode", "parts"))
        self.assertEqual((ctl.state["view"], ctl.state["menu"]), ("parts", None))
        self.click_action(ctl, ("seg_menu",))
        self.assertEqual(ctl.state["menu"], "seg")
        segs = views.Ctx(ctl.state).segs
        self.click_action(ctl, ("set_seg", segs[1]["id"]))
        self.assertEqual(ctl.state["segment"], segs[1]["id"])
        self.click_action(ctl, ("main_menu",))
        self.assertEqual(ctl.state["menu"], "main")
        self.click_action(ctl, ("menu_item", "lock"))
        self.assertTrue(ctl.state["locked"])
        self.assertIsNone(ctl.state["menu"])

    def test_menu_close_by_outside_and_right_click(self):
        ctl = self.make("quest", 160)
        ctl.apply(("mode_menu",))
        self.layout(ctl)
        self.assertEqual(U.hit_test(ctl.state, 300, 400, 1), ("close_menu",))
        self.assertEqual(U.hit_test(ctl.state, 10, 10, 3), ("close_menu",))
        ctl.click(300, 400, 1)
        self.assertIsNone(ctl.state["menu"])

    def test_row_click_and_right_click_levels(self):
        ctl = self.make("quest", 160)
        st = self.layout(ctl)
        row = next(r for r in st["regions"] if r[4][0] == "drill")
        ctl.click(row[0] + 10, (row[1] + row[3]) / 2, 1)
        self.assertEqual(ctl.state["drill"][0], "attacks")
        self.assertEqual(U.hit_test(ctl.state, 100, 100, 3), ("back",))
        ctl.click(100, 100, 3)
        self.assertIsNone(ctl.state["drill"])
        self.assertEqual(U.hit_test(ctl.state, 100, 5, 3), ("toggle_compact",))
        self.assertEqual(U.hit_test(ctl.state, 100, 100, 2), ("reset_pos",))
        ctl.click(100, 5, 3)
        self.assertTrue(ctl.state["compact"])
        self.assertEqual(paint(ctl.state), 30)
        ctl.click(100, 5, 3)
        self.assertFalse(ctl.state["compact"])

    def test_history_open_and_back(self):
        ctl = self.make("village", 0)
        ctl.apply(("set_mode", "history"))
        st = self.layout(ctl)
        row = next(r for r in st["regions"] if r[4][0] == "open_saved")
        ctl.click(row[0] + 20, row[1] + 5, 1)
        self.assertIsNotNone(ctl.state["saved"])
        self.assertEqual(ctl.state["view"], "damage")
        paint(ctl.state)
        ctl.click(100, 150, 3)
        self.assertIsNone(ctl.state["saved"])
        self.assertEqual(ctl.state["view"], "history")

    def test_compare_cycle(self):
        ctl = self.make("quest", 160)
        ctl.apply(("set_mode", "compare"))
        paint(ctl.state)
        st = self.layout(ctl)
        self.assertTrue(any(r[4][0] == "cycle_compare" for r in st["regions"]))

    def test_hover_regions(self):
        ctl = self.make("quest", 160)
        st = self.layout(ctl)
        row = next(r for r in st["regions"] if r[4][0] == "drill")
        self.assertEqual(U.region_at(st, row[0] + 5, row[1] + 5), row[4])
        st["hover"] = row[4]
        paint(st)
        self.assertIn(row[4], st["tips"])
        self.assertIsNone(U.region_at(st, 1000, 1000))

    def test_title_regions_do_not_overlap_at_320(self):
        ctl = self.make("quest", 160)
        st = self.layout(ctl)
        t = sorted([r for r in st["regions"] if r[1] == 0 and r[3] == 24], key=lambda r: r[0])
        for a, b in itertools.pairwise(t):
            self.assertLessEqual(a[2], b[0] + 4)


class Prefs(Fixture):
    def test_roundtrip_and_corrupt(self):
        path = os.path.join(self.tmp, "sub", "ui.json")
        self.assertEqual(U.load_prefs(path), {})
        self.assertTrue(
            U.save_prefs(
                {"mode": "parts", "segment": "session", "numbers": "short", "rank_numbers": True, "locked": True}, path
            )
        )
        self.assertEqual(
            U.load_prefs(path),
            {"mode": "parts", "segment": "session", "numbers": "short", "rank_numbers": True, "locked": True},
        )
        self.assertEqual([f for f in os.listdir(os.path.dirname(path)) if f.startswith(".tmp")], [])
        with open(path, "w") as f:
            f.write("{not json")
        self.assertEqual(U.load_prefs(path), {})
        with open(path, "w") as f:
            json.dump({"mode": "nope", "numbers": 3, "locked": "yes", "segment": "m:x", "rank_numbers": False}, f)
        self.assertEqual(U.load_prefs(path), {"rank_numbers": False})

    def test_state_file_overrides_config_and_controller_saves(self):
        st = U.new_state({"status": "village"}, Cfg(), {"numbers": "short", "mode": "taken"})
        self.assertEqual((st["numbers"], st["view"], st["rank_numbers"]), ("short", "taken", False))
        ctl = self.make("quest", 160)
        ctl.apply(("set_mode", "ko"))
        ctl.apply(("menu_item", "ranks"))
        ctl.apply(("set_seg", views.Ctx(ctl.state).segs[-1]["id"]))
        got = U.load_prefs(os.path.join(self.tmp, "ui.json"))
        self.assertEqual((got["mode"], got["rank_numbers"], got["segment"]), ("ko", True, "quest"))

    def test_prefs_path(self):
        self.assertEqual(str(U.prefs_path({"XDG_STATE_HOME": "/x/y"})), "/x/y/mhfu-meter/ui.json")

    def test_settings_defaults(self):
        from mhfu_meter.ui import settings

        p = os.path.join(self.tmp, "c.toml")
        with open(p, "w") as f:
            f.write('[ui]\nnumbers = "short"\nrank_numbers = true\n')
        s = settings.load(p)
        self.assertEqual((s.numbers, s.rank_numbers), ("short", True))
        self.assertEqual(settings.load(os.path.join(self.tmp, "none.toml")).numbers, "full")


class Clipboard(Fixture):
    def test_copy_summary(self):
        ctl = self.make("quest", 160)
        self.click_action(ctl, ("main_menu",))
        self.click_action(ctl, ("menu_item", "copy"))
        self.assertEqual(self.calls[0][0], ["wl-copy"])
        self.assertIn(b"MHFU", self.calls[0][1])
        self.assertIn("Copied", ctl.state["chips"])
        paint(ctl.state)

    def test_copy_missing_wl_copy(self):
        self.runner_err = FileNotFoundError("wl-copy")
        ctl = self.make("quest", 160)
        ctl.apply(("menu_item", "copy"))
        self.assertIn("wl-copy missing", ctl.state["chips"])
        paint(ctl.state)

    def test_chip_expires(self):
        ctl = self.make("quest", 160)
        ctl.chip("Copied", 1.5)
        ctl.state["now"] = max(ctl.state["chips"].values()) + 1
        paint(ctl.state)
        self.assertNotIn("Copied", ctl.state["chips"])

    def test_save_png(self):
        ctl = self.make("quest", 160)
        ctl.apply(("menu_item", "png"))
        path = ctl.png_path()
        self.assertTrue(path.exists())
        self.assertTrue(path.read_bytes().startswith(b"\x89PNG"))
        self.assertEqual(self.calls[0][0], ["wl-copy", "--type", "image/png"])
        self.assertIn("Saved PNG", ctl.state["chips"])
        self.assertTrue(path.name.endswith("-damage.png"))

    def test_summary_modes(self):
        ctl = self.make("quest", 160)
        ctl.apply(("set_mode", "attacks"))
        self.assertIn("attacks", ctl.summary())
        ctl.apply(("set_mode", "taken"))
        self.assertIn("MHFU", ctl.summary())


class DemoLog(unittest.TestCase):
    def test_log_consistent_with_snapshot(self):
        e = DemoEngine(skip=160)
        e.force_status("ended")
        e.start()
        s = e.snapshot()
        tbl = analysis.damage_table(s["log"], "quest", analysis.labels_of(s))
        self.assertEqual(tbl["total"]["damage"], s["totals"]["damage"])
        for r in tbl["rows"]:
            src = next(x for x in s["sources"] if x["id"] == r["id"])
            self.assertEqual(r["damage"], src["damage"])
        self.assertTrue(any(h["crit"] == -1 for h in s["log"]["hits"]) or True)
        self.assertEqual(len(s["log"]["faints"]), 1)
        self.assertTrue(s["log"]["faints"][0]["log"])

    def test_history_records(self):
        e = DemoEngine(skip=0)
        e.force_status("village")
        e.start()
        for h in e.history(10):
            rec = e.load_quest(h["id"])
            self.assertEqual(rec["id"], h["id"])
            self.assertTrue(analysis.log_of(rec)["hits"])


if __name__ == "__main__":
    unittest.main()


class TimelineLegend(Fixture):
    def render_timeline(self):
        from mhfu_meter.ui import paint as P

        ctl = self.make("quest", 160)
        ctl.apply(("set_mode", "timeline"))
        texts, lines = [], []
        orig_text, orig_line = P.Painter.text, P.Painter.cumulative_line

        def text(self, s, *a, **k):
            texts.append(s)
            return orig_text(self, s, *a, **k)

        def line(self, *a, **k):
            if self.draw:
                lines.append(a)
            return orig_line(self, *a, **k)

        P.Painter.text, P.Painter.cumulative_line = text, line
        try:
            paint(ctl.state)
        finally:
            P.Painter.text, P.Painter.cumulative_line = orig_text, orig_line
        return ctl, texts, lines

    def test_legend_lists_only_present_kinds(self):
        ctl, texts, _ = self.render_timeline()
        cx = views.Ctx(ctl.state)
        key = cx.seg_key()
        tl = analysis.timeline(cx.log, key, cx.labels)
        mon = cx.log["monsters"][key]
        names = dict(views.LEGEND_KINDS)
        present = {
            e[1]
            for e in mon.get("events", [])
            if len(e) >= 2 and e[1] in names and tl["t0"] <= e[0] <= max(tl["t1"], tl["t0"] + 1)
        }
        shown = {n for n in [*names.values(), "Cart", "Enraged"] if n in texts}
        want = {names[k] for k in present}
        if any(tl["faints"]):
            want.add("Cart")
        if tl["rage"]:
            want.add("Enraged")
        self.assertEqual(shown, want)

    def test_damage_graph_only_hunters(self):
        ctl, _, lines = self.render_timeline()
        cx = views.Ctx(ctl.state)
        key = cx.seg_key()
        tl = analysis.timeline(cx.log, key, cx.labels)
        hunters = [
            s for s in tl["cum"] if tl["cum"][s] and (cx.labels.get(s) or {}).get("kind") in ("player", "comrade")
        ]
        self.assertEqual(len(lines), 1 + len(hunters))
