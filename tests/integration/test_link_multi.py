import tempfile
import unittest

from mhfu_meter.config import Config
from mhfu_meter.engine import Engine
from mhfu_meter.ui import tooltip
from tests.integration.test_link_ui_status import ON, link_region, render


class FakeLink:
    def __init__(self, partners=(), full=False, items=()):
        self.partners = list(partners)
        self.is_full = full
        self.items = list(items)
        self.connects = 0
        self.srcs = {f"s{i}": n for i, n in enumerate(self.partners)}

    def start(self):
        pass

    def stop(self):
        pass

    def log(self, m):
        pass

    def connected(self):
        return bool(self.partners)

    def sources(self):
        return dict(self.srcs)

    def drain(self):
        out, self.items = self.items, []
        return out

    def drain_ctrl(self):
        return []

    def status(self):
        return {
            "state": "on" if self.partners else "off",
            "peer": ", ".join(self.partners) or None,
            "partners": [{"id": f"s{i}", "name": n, "direct": True, "proto": 2} for i, n in enumerate(self.partners)],
            "full": self.is_full,
            "error": None,
        }


class FakeMerger:
    def __init__(self, names=()):
        self.stats = {"peer_names": set(names)}
        self.calls = []
        self.sources_set = None
        self.done_info = {}

    def set_connected(self, up, name=None):
        pass

    def set_sources(self, srcs):
        self.sources_set = srcs

    def add_peer(self, gen, s, now, src="p"):
        self.calls.append((src, gen, s))

    def push_local(self, *a):
        pass

    def pump(self, now):
        pass

    def active(self):
        return True


class _Poller:
    status = "ok"

    def poll(self):
        return None


def engine(link, merged=()):
    cfg = Config()
    cfg.data_dir = tempfile.mkdtemp()
    e = Engine(cfg, poller=_Poller(), link=link, clock=lambda: 100.0)
    e.merger = FakeMerger(merged)
    return e


class LinkLabels(unittest.TestCase):
    def info(self, partners, merged=(), full=False):
        return engine(FakeLink(partners, full), merged).link_info()

    def test_one(self):
        i = self.info(["Partner"], ["Partner"])
        self.assertEqual((i["label"], i["count"], i["peers"]), ("Link: Partner", 1, ["Partner"]))

    def test_merged_names_win(self):
        i = self.info(["Third", "Partner", "Other"], ["Partner", "Third"])
        self.assertEqual((i["label"], i["count"]), ("Link: Partner, Third", 2))

    def test_connected_none_merged(self):
        i = self.info(["Third", "Partner"])
        self.assertEqual((i["label"], i["count"]), ("Link: Partner, Third", 1))

    def test_more(self):
        i = self.info(list("ABCDE"))
        self.assertEqual(i["label"], "Link: A, B, C and 2 more")
        self.assertEqual(i["count"], 1)

    def test_three_merged_squares_cap(self):
        i = self.info(list("ABCDE"), list("ABCD"))
        self.assertEqual((i["label"], i["count"]), ("Link: A, B, C and 1 more", 3))

    def test_full(self):
        i = self.info([], full=True)
        self.assertEqual((i["label"], i["state"], i["full"]), ("Link: full", "off", True))

    def test_not_full_when_connected(self):
        self.assertEqual(self.info(["Partner"], full=True)["label"], "Link: Partner")

    def test_off(self):
        self.assertEqual(self.info([])["label"], "Link: off")


class LinkRouting(unittest.TestCase):
    def test_src_and_sources(self):
        lk = FakeLink(["Partner"], items=[("a", 3, "x", "ok"), ("b", 1, "y", "ok")])
        e = engine(lk)
        e._link_step(None)
        self.assertEqual(e.merger.calls, [("a", 3, "x"), ("b", 1, "y")])
        self.assertEqual(e.merger.sources_set, {"s0": "Partner"})

    def test_three_tuples(self):
        lk = FakeLink(["Partner"], items=[(2, "x", "ok")])
        e = engine(lk)
        e._link_step(None)
        self.assertEqual(e.merger.calls, [("p", 2, "x")])

    def test_record_link_peers(self):
        e = engine(FakeLink(["Third", "Partner"]), ["Third", "Partner"])
        e.merger.done_info["q"] = {"with_peer": False, "est_risk": True}
        rec = e._choose(e.merger, {"id": "q"}, {})
        self.assertEqual(rec["link"]["peers"], ["Partner", "Third"])
        self.assertEqual(rec["link"]["peer"], "Partner, Third")


class LinkChipUi(unittest.TestCase):
    def width(self, n):
        x0, _y0, x1, _y1, _a = link_region(render(dict(ON, count=n))[0])[0]
        return x1 - x0

    def test_squares_widen(self):
        w = [self.width(n) for n in (1, 2, 3)]
        self.assertLess(w[0], w[1])
        self.assertLess(w[1], w[2])

    def test_full_chip(self):
        st, txt = render(dict(ON, state="off", peer=None, peers=[], count=0, merged=False, label="Link: full"))
        self.assertIn("Link lost", txt)
        self.assertEqual(tooltip.content(st, ("link",))[0], "Link: full")


if __name__ == "__main__":
    unittest.main()
