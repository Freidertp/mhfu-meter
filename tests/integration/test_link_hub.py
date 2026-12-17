import functools
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import zlib

from mhfu_meter import link as L
from mhfu_meter.config import LinkConfig
from mhfu_meter.linksynth import Plan, views
from mhfu_meter.ramrec import FrameEncoder, open_recording
from mhfu_meter.ramsynth import synthesize
from tests.support import link_v18 as OLD
from tests.support import link_v20 as V20

QUIET = lambda m: None
KEY = "hub-test"
FULL_2 = "link full: the other meter already has 2 partners"


@functools.cache
def frames_for(local, zed, seed=1):
    plan = Plan(names=(local, zed), duration=14.0, hz=50.0, owners=[(0.0, "A")], max_hp=3000, seed=seed)
    a, _b, _per, _hits = views(plan)
    with tempfile.TemporaryDirectory() as d:
        synthesize(a, os.path.join(d, "A"))
        return list(open_recording(os.path.join(d, "A")).frames())


def wait(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Node:
    def __init__(self, local, zed="Zed", listen=False, peer=None, max_peers=16, old=False, key=KEY, allow_legacy=True):
        self.local = local
        self.zed = zed
        extra = {} if allow_legacy is None else {"allow_legacy": allow_legacy}
        lc = LinkConfig(
            listen=listen,
            port=0,
            bind="127.0.0.1" if listen else "",
            peer=f"127.0.0.1:{peer}" if peer else "",
            key=key,
            enabled=True,
            max_peers=max_peers,
            **extra,
        )
        self.old = old
        self.logs: list[str] = []
        self.link = {"v20": V20.Link}.get(str(old), OLD.Link if old else L.Link)(lc, log=self.logs.append)
        self.link.name_fn = lambda: local
        self.count: dict[str, int] = {}
        self.locals: dict[str, set[str]] = {}
        self.gens: dict[str, set[int]] = {}
        self.ctrl: list[tuple[str, dict]] = []
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    @property
    def port(self):
        return self.link.bound_port

    @property
    def mid(self):
        return self.link.mid

    def start(self):
        self.link.start()
        t = threading.Thread(target=self._collect, daemon=True)
        t.start()
        self._threads.append(t)
        if self.link.lc.listen:
            assert wait(lambda: self.link.bound_port, 3)
        return self

    def _collect(self):
        while not self._stop.is_set():
            self.pull()
            time.sleep(0.02)

    def pull(self):
        for item in self.link.drain():
            sid, gen, s, _st = item if len(item) == 4 else ("old", *item)
            self.gens.setdefault(sid, set()).add(gen)
            if s is not None and s.hunters:
                self.count[sid] = self.count.get(sid, 0) + 1
                self.locals.setdefault(sid, set()).update(h.name for h in s.hunters if h.index == s.local)
        self.ctrl += self.link.drain_ctrl()

    def feed(self, rate=400.0):
        def run():
            fr = frames_for(self.local, self.zed)
            step = max(1, int(rate * 0.05))
            for i in range(0, len(fr), step):
                if self._stop.is_set():
                    return
                for f in fr[i : i + step]:
                    self.link.sink.write_frame(f)
                time.sleep(0.05)

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self._threads.append(t)
        return t

    def stop(self):
        self._stop.set()
        self.link.stop()


class Mesh(unittest.TestCase):
    def setUp(self):
        self.nodes: list[Node] = []

    def tearDown(self):
        for n in self.nodes:
            n.stop()

    def add(self, *a, **k):
        n = Node(*a, **k).start()
        self.nodes.append(n)
        return n

    def link_up(self, hub, *dialers, timeout=8.0):
        self.assertTrue(
            wait(lambda: len(hub.link._live()) >= len(dialers) and all(d.link.connected() for d in dialers), timeout),
            [n.link.error for n in (hub, *dialers)],
        )

    def got(self, node, sid, n=40, timeout=10.0):
        return wait(lambda: node.count.get(sid, 0) >= n, timeout)


class HelloTests(unittest.TestCase):
    def test_constants_and_mid(self):
        self.assertEqual((L.PROTO, L.MIN_PROTO, L.KDF_PROTO), (3, 1, 3))
        mid = os.urandom(8).hex()
        d = json.loads(L.make_hello("x", os.urandom(16), mid=mid))
        self.assertEqual(d["mid"], mid)
        self.assertNotIn("mid", json.loads(L.make_hello("x", os.urandom(16))))
        self.assertEqual(L.parse_hello(L.make_hello("x", os.urandom(16), mid=mid))["mid"], mid)
        self.assertIsNone(L.parse_hello(L.make_hello("x", os.urandom(16)))["mid"])

    def test_bad_mid(self):
        for bad in (5, True, [], "abc", "z" * 16, "a" * 17, ""):
            d = json.loads(L.make_hello("x", os.urandom(16)))
            d["mid"] = bad
            with self.assertRaises(L.LinkError) as cm:
                L.parse_hello(json.dumps(d).encode())
            self.assertNotIsInstance(cm.exception, L.LinkVersionError)

    def test_negotiated_proto(self):
        d = json.loads(L.make_hello("x", os.urandom(16)))
        self.assertEqual(L.parse_hello(json.dumps(d).encode())["proto"], 3)
        d.update(proto=2, min_proto=1)
        self.assertEqual(L.parse_hello(json.dumps(d).encode())["proto"], 2)
        d.update(proto=1, min_proto=1)
        self.assertEqual(L.parse_hello(json.dumps(d).encode())["proto"], 1)
        d.update(proto=7, min_proto=1)
        self.assertEqual(L.parse_hello(json.dumps(d).encode())["proto"], 3)
        d.update(proto=7, min_proto=4)
        with self.assertRaises(L.LinkVersionError):
            L.parse_hello(json.dumps(d).encode())

    def test_full_message(self):
        self.assertEqual(L.full_message(3), "link full: the other meter already has 3 partners")
        self.assertEqual(L.full_message(1), "link full: the other meter already has 1 partner")


class NegotiationTests(Mesh):
    def test_new_new(self):
        hub = self.add("Hunter", listen=True)
        d = self.add("Partner", peer=hub.port)
        self.link_up(hub, d)
        self.assertEqual(hub.link._conn.proto, 3)
        self.assertEqual(d.link._conn.proto, 3)
        self.assertEqual(hub.link._conn.mid, d.mid)
        self.assertEqual(d.link._conn.mid, hub.mid)
        st = hub.link.status()
        self.assertEqual(st["peer"], "Partner")
        self.assertEqual(st["partners"], [{"id": d.mid, "name": "Partner", "direct": True, "proto": 3}])
        self.assertFalse(st["full"])

    def test_old_dialer_new_hub(self):
        hub = self.add("Hunter", listen=True)
        old = self.add("Partner", peer=hub.port, old=True)
        self.link_up(hub, old)
        self.assertEqual(hub.link._conn.proto, 1)
        self.assertIsNone(hub.link._conn.mid)
        self.assertEqual(list(hub.link.sources().values()), ["Partner"])

    def test_new_dialer_old_hub(self):
        hub = self.add("Hunter", listen=True, old=True)
        d = self.add("Partner", peer=hub.port)
        self.assertTrue(wait(lambda: d.link.connected() and hub.link.connected()))
        self.assertEqual(d.link._conn.proto, 1)

    def test_v20_dialer_new_hub(self):
        hub = self.add("Hunter", listen=True)
        d = self.add("Partner", peer=hub.port, old="v20")
        self.link_up(hub, d)
        self.assertEqual(hub.link._conn.proto, 2)
        self.assertEqual(d.link._conn.proto, 2)
        self.assertEqual(hub.link._conn.mid, d.mid)

    def test_new_dialer_v20_hub(self):
        hub = self.add("Hunter", listen=True, old="v20")
        d = self.add("Partner", peer=hub.port)
        self.link_up(hub, d)
        self.assertEqual(d.link._conn.proto, 2)
        self.assertEqual(hub.link._conn.proto, 2)

    def test_mixed_hub_relays_between_v20_and_new(self):
        hub = self.add("Hunter", listen=True)
        new = self.add("Partner", peer=hub.port)
        v20 = self.add("Third", peer=hub.port, old="v20")
        self.link_up(hub, new, v20)
        protos = sorted(c.proto for c in hub.link._live())
        self.assertEqual(protos, [2, 3])
        for n in (hub, new, v20):
            n.feed()
        self.assertTrue(wait(lambda: new.count.get(v20.mid, 0) >= 40, 10), new.count)
        self.assertTrue(wait(lambda: v20.count.get(new.mid, 0) >= 40, 10), v20.count)

    def test_refuse_legacy_hub(self):
        hub = self.add("Hunter", listen=True, allow_legacy=False)
        d = self.add("Partner", peer=hub.port)
        v20 = self.add("Third", peer=hub.port, old="v20")
        old = self.add("Fourth", peer=hub.port, old=True)
        self.link_up(hub, d)
        self.assertEqual(hub.link._conn.proto, 3)
        self.assertTrue(wait(lambda: "version mismatch" in v20.link.error and "version mismatch" in old.link.error))
        self.assertTrue(wait(lambda: any("allow_legacy" in m for m in hub.logs)), hub.logs)
        self.assertFalse(hub.link.update_needed)
        self.assertTrue(v20.link.update_needed)
        self.assertFalse(v20.link.connected() or old.link.connected())
        self.assertEqual(len(hub.link._live()), 1)

    def test_refuse_legacy_dialer(self):
        hub = self.add("Hunter", listen=True, old="v20")
        d = self.add("Partner", peer=hub.port, allow_legacy=False)
        self.assertTrue(wait(lambda: "allow_legacy" in d.link.error), d.link.error)
        self.assertFalse(d.link.update_needed)
        self.assertFalse(d.link.connected() or hub.link.connected())

    def _refused_state(self, new, old):
        self.assertTrue(wait(lambda: new.link.status()["legacy_refused"]), new.link.error)
        self.assertTrue(wait(lambda: old.link.update_needed), old.link.error)
        self.assertFalse(new.link.update_needed)
        self.assertFalse(new.link.connected() or old.link.connected())
        st = new.link.status()
        self.assertIn("partner runs an old version", st["error"])
        self.assertIn("update it, or set allow_legacy = true", st["error"])
        self.assertIn("version mismatch", old.link.error)
        self.assertFalse(old.link.status().get("legacy_refused", False))

    def test_default_refuses_old_dialer(self):
        for old in ("v20", True):
            hub = self.add("Hunter", listen=True, allow_legacy=None)
            self.assertFalse(hub.link.lc.allow_legacy)
            d = self.add("Partner", peer=hub.port, old=old)
            self._refused_state(hub, d)

    def test_default_refuses_old_hub(self):
        for old in ("v20", True):
            hub = self.add("Hunter", listen=True, old=old)
            d = self.add("Partner", peer=hub.port, allow_legacy=None)
            self._refused_state(d, hub)

    def test_new_new_default_links(self):
        hub = self.add("Hunter", listen=True, allow_legacy=None)
        d = self.add("Partner", peer=hub.port, allow_legacy=None)
        self.link_up(hub, d)
        self.assertEqual((hub.link._conn.proto, d.link._conn.proto), (3, 3))
        self.assertFalse(hub.link.status()["legacy_refused"])

    def test_legacy_refused_clears_on_connect(self):
        hub = self.add("Hunter", listen=True, old="v20")
        d = self.add("Partner", peer=hub.port, allow_legacy=None)
        self.assertTrue(wait(lambda: d.link.status()["legacy_refused"]))
        d.link.lc.allow_legacy = True
        self.assertTrue(wait(lambda: d.link.connected() and hub.link.connected(), 20))
        self.assertFalse(d.link.status()["legacy_refused"])
        self.assertEqual(d.link._conn.proto, 2)

    def test_self_connection(self):
        a = self.add("Hunter", listen=True)
        a.link.lc.peer = f"127.0.0.1:{a.port}"
        a.link.start()
        self.assertTrue(wait(lambda: "itself" in a.link.error, 6))
        self.assertFalse(a.link.connected())


class OldInteropTests(Mesh):
    def _flow(self, hub, dial, old_is_hub):
        hub.feed()
        dial.feed()
        self.assertTrue(wait(lambda: hub.link.connected() and dial.link.connected()))
        new, old = (dial, hub) if old_is_hub else (hub, dial)
        self.assertTrue(wait(lambda: new.count.get(new.link._conn.sid, 0) >= 40, 10), new.count)
        self.assertTrue(wait(lambda: old.count.get("old", 0) >= 40, 10), old.count)
        self.assertEqual(new.locals[new.link._conn.sid], {old.local})
        self.assertEqual(old.locals["old"], {new.local})
        self.assertTrue(new.link.send_record({"id": "r1"}, 1.0))
        self.assertTrue(old.link.send_want(["k"], 2.0))
        self.assertTrue(wait(lambda: any(k == "record" for k, _ in old.ctrl)))
        self.assertTrue(wait(lambda: any(k == "want" for k, _ in new.ctrl)))
        self.assertEqual(old.ctrl[0][1]["record"], {"id": "r1"})

    def test_old_dialer_new_hub(self):
        hub = self.add("Hunter", listen=True)
        dial = self.add("Partner", peer=hub.port, old=True)
        self._flow(hub, dial, False)

    def test_new_dialer_old_hub(self):
        hub = self.add("Hunter", listen=True, old=True)
        dial = self.add("Partner", peer=hub.port)
        self._flow(hub, dial, True)

    def test_old_meter_gets_no_relay_messages(self):
        hub = self.add("Hunter", listen=True)
        d1 = self.add("Partner", peer=hub.port)
        sock = socket.create_connection(("127.0.0.1", hub.port), timeout=5)
        OLD.handshake(sock, OLD.key_bytes(KEY), b"D", "Old")
        sock.settimeout(None)
        seen: set[int] = set()
        stop = threading.Event()

        def read():
            rd = OLD.MsgReader(sock, 0.2)
            while not stop.is_set():
                try:
                    m = rd.read()
                except OSError:
                    return
                except OLD.LinkError:
                    return
                if m is not None:
                    seen.add(m[0])

        t = threading.Thread(target=read, daemon=True)
        t.start()
        enc = FrameEncoder()
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        hub.feed()
        d1.feed()
        fr = frames_for("Old", "Zed")
        for i in range(0, len(fr), 20):
            raw = b"".join(enc.encode(f) for f in fr[i : i + 20])
            sock.sendall(L.pack_msg(L.T_DATA, z.compress(raw) + z.flush(zlib.Z_SYNC_FLUSH)))
            time.sleep(0.04)
        old_conn = next(c for c in hub.link._conns if c.proto == 1)
        self.assertTrue(wait(lambda: any(r.name == "Old" for r in d1.link._conn.rin.values()), 5))
        time.sleep(0.3)
        stop.set()
        t.join(2)
        sock.close()
        self.assertIn(L.T_DATA, seen)
        self.assertFalse(seen & {L.T_RDATA, L.T_RGAP, L.T_PEERS, L.T_RRECORD, L.T_RWANT}, seen)
        self.assertEqual(old_conn.rslots, {})


class FullHubTests(Mesh):
    def test_refusal_and_existing_partners_untouched(self):
        hub = self.add("Hunter", listen=True, max_peers=2)
        d1 = self.add("Partner", peer=hub.port)
        d2 = self.add("Third", peer=hub.port)
        self.link_up(hub, d1, d2)
        connects = hub.link.connects
        d3 = self.add("Fourth", peer=hub.port)
        self.assertTrue(wait(lambda: d3.link.status()["full"], 6), d3.link.error)
        self.assertEqual(d3.link.error, "refused by the other meter: " + FULL_2)
        self.assertEqual(len([m for m in d3.logs if "link full" in m]), 1)
        time.sleep(1.5)
        self.assertEqual(len([m for m in d3.logs if "link full" in m]), 1)
        self.assertEqual(hub.link.connects, connects)
        self.assertTrue(d1.link.connected() and d2.link.connected())
        self.assertEqual(sorted(hub.link.sources().values()), ["Partner", "Third"])
        self.assertFalse(d3.link.connected())

    def test_old_dialer_refused_with_clear_bye(self):
        hub = self.add("Hunter", listen=True, max_peers=1)
        d1 = self.add("Partner", peer=hub.port)
        self.link_up(hub, d1)
        old = self.add("Old", peer=hub.port, old=True)
        self.assertTrue(wait(lambda: "link full" in old.link.error, 6), old.link.error)
        self.assertIn("the other meter already has 1 partner", old.link.error)
        self.assertTrue(d1.link.connected())
        self.assertEqual(hub.link.connects, 1)

    def test_same_mid_replaces_when_full(self):
        hub = self.add("Hunter", listen=True, max_peers=1)
        d1 = self.add("Partner", peer=hub.port)
        self.link_up(hub, d1)
        first = hub.link._conn
        d2 = self.add("Partner", peer=hub.port)
        d2.link._mid = d1.mid
        d2.stop()
        d2 = self.add("Partner", peer=hub.port)
        d2.link._mid = d1.mid
        self.assertTrue(wait(lambda: hub.link.connects >= 2, 6), hub.link.error)
        self.assertTrue(wait(first.closed.is_set))
        self.assertEqual(list(hub.link.sources()), [d1.mid])
        self.assertEqual(len(hub.link._live()), 1)

    def test_old_reconnect_replaced_by_name_and_ip(self):
        hub = self.add("Hunter", listen=True, max_peers=1)
        o1 = self.add("Old", peer=hub.port, old=True)
        self.link_up(hub, o1)
        first = hub.link._conn
        o2 = self.add("Old", peer=hub.port, old=True)
        self.assertTrue(wait(first.closed.is_set, 6), o2.link.error)
        self.assertTrue(wait(lambda: len(hub.link._live()) == 1 and hub.link.connects >= 2))

    def test_gate_unit(self):
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True, max_peers=1), log=QUIET)
        a, b = socket.socketpair()
        lnk._add_conn(L.Conn(lnk, a, b"A", {"name": "x", "mid": "a" * 16, "proto": 2}, ("127.0.0.1", 1)))
        self.assertIsNone(lnk._gate({"mid": "a" * 16, "name": "y"}, ("192.0.2.2", 2)))
        self.assertEqual(lnk._gate({"mid": "b" * 16, "name": "x"}, ("127.0.0.1", 2)), L.full_message(1))
        self.assertEqual(lnk._gate({"mid": None, "name": "x"}, ("127.0.0.1", 2)), L.full_message(1))
        a.close()
        b.close()


class MeshTests(Mesh):
    def _party(self, hub, dialers):
        everyone = [hub, *dialers]
        for n in everyone:
            n.feed()
        for n in everyone:
            for m in everyone:
                if m is n:
                    continue
                self.assertTrue(
                    self.got(n, m.mid, 30, 15),
                    (n.local, m.local, n.count, [x.link.error for x in everyone]),
                )
                self.assertEqual(n.locals[m.mid], {m.local})
        for n in everyone:
            self.assertEqual(set(n.link.sources()), {m.mid for m in everyone if m is not n})

    def test_three_meters(self):
        hub = self.add("Hunter", listen=True)
        d1 = self.add("Partner", peer=hub.port)
        d2 = self.add("Third", peer=hub.port)
        self.link_up(hub, d1, d2)
        self._party(hub, [d1, d2])
        self.assertEqual(sorted(d1.link.status()["peer"].split(", ")), ["Hunter", "Third"])
        by_id = {p["id"]: p for p in d1.link.status()["partners"]}
        self.assertTrue(by_id[hub.mid]["direct"])
        self.assertFalse(by_id[d2.mid]["direct"])

    def test_four_meters(self):
        hub = self.add("Hunter", listen=True)
        ds = [self.add(n, peer=hub.port) for n in ("Partner", "Third", "Fourth")]
        self.link_up(hub, *ds)
        self._party(hub, ds)

    def test_drop_and_rejoin(self):
        hub = self.add("Hunter", listen=True)
        d1 = self.add("Partner", peer=hub.port)
        d2 = self.add("Third", peer=hub.port)
        self.link_up(hub, d1, d2)
        hub.feed()
        d1.feed()
        d2.feed()
        self.assertTrue(self.got(d1, d2.mid))
        rin = next(iter(d1.link._conn.rin.values())) if d1.link._conn.rin else None
        self.assertIsNotNone(rin)
        epoch0 = max(r.epoch for r in d1.link._conn.rin.values())
        d2.stop()
        self.assertTrue(wait(lambda: d2.mid not in d1.link.sources(), 6))
        self.assertEqual(list(hub.link.sources().values()), ["Partner"])
        d3 = self.add("Third", peer=hub.port)
        self.assertTrue(wait(d3.link.connected))
        d3.feed()
        self.assertTrue(self.got(d1, d3.mid, 30, 12), d1.count)
        self.assertEqual(d1.locals[d3.mid], {"Third"})
        self.assertGreater(max(r.epoch for r in d1.link._conn.rin.values()), epoch0)
        self.assertEqual(set(d1.link.sources()), {hub.mid, d3.mid})
        self.assertNotEqual(d3.mid, d2.mid)

    def test_idle_meter_gets_only_hub(self):
        hub = self.add("Hunter", listen=True)
        d1 = self.add("Partner", peer=hub.port)
        idle = self.add("Idle", peer=hub.port)
        self.link_up(hub, d1, idle)
        hub.feed()
        d1.feed()
        self.assertTrue(self.got(idle, hub.mid))
        self.assertTrue(self.got(d1, hub.mid))
        self.assertTrue(self.got(hub, d1.mid))
        time.sleep(0.5)
        self.assertEqual(idle.count.get(d1.mid, 0), 0)
        self.assertEqual(d1.count.get(idle.mid, 0), 0)
        self.assertEqual(next(c for c in hub.link._conns if c.sid == idle.mid).rslots, {})

    def test_two_parties_idle_and_ctrl(self):
        hub = self.add("Hunter", zed="ZA", listen=True)
        a1 = self.add("Partner", zed="ZA", peer=hub.port)
        a2 = self.add("Third", zed="ZA", peer=hub.port)
        b1 = self.add("Fourth", zed="ZB", peer=hub.port)
        b2 = self.add("Fifth", zed="ZB", peer=hub.port)
        idle = self.add("Idle", peer=hub.port)
        self.link_up(hub, a1, a2, b1, b2, idle)
        for n in (hub, a1, a2, b1, b2):
            n.feed()
        for n, want in (
            (hub, {a1, a2, b1, b2}),
            (a1, {hub, a2}),
            (a2, {hub, a1}),
            (b1, {hub, b2}),
            (b2, {hub, b1}),
            (idle, {hub}),
        ):
            for m in want:
                self.assertTrue(self.got(n, m.mid, 30, 15), (n.local, m.local, n.count))
        time.sleep(0.4)
        for n, want in (
            (a1, {hub, a2}),
            (a2, {hub, a1}),
            (b1, {hub, b2}),
            (b2, {hub, b1}),
            (idle, {hub}),
        ):
            seen = {m.mid for m in (hub, a1, a2, b1, b2, idle) if n.count.get(m.mid, 0) > 0}
            self.assertEqual(seen, {m.mid for m in want}, n.local)
        self.assertEqual(set(idle.link.sources()), {hub.mid})
        self.assertEqual(set(a1.link.sources()), {hub.mid, a2.mid})
        self.assertTrue(b1.link.send_record({"id": "q1"}, 1.0))
        for n in (hub, b2, a1, a2, idle):
            self.assertTrue(wait(lambda n=n: any(k == "record" for k, _ in n.ctrl)), n.local)
        self.assertEqual(sum(1 for k, _ in b1.ctrl if k == "record"), 0)
        self.assertEqual(sum(1 for k, _ in a1.ctrl if k == "record"), 1)
        a1.ctrl.clear()
        self.assertTrue(a2.link.send_want(["k"], 3.0))
        self.assertTrue(wait(lambda: any(k == "want" for k, _ in b2.ctrl)))
        self.assertTrue(wait(lambda: any(k == "want" for k, _ in a1.ctrl)))


class OwnerTests(unittest.TestCase):
    def _link(self):
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=QUIET)
        self.socks = []

        def conn(mid, name="x", proto=2):
            a, b = socket.socketpair()
            self.socks += [a, b]
            c = L.Conn(lnk, a, b"A", {"name": name, "mid": mid, "proto": proto}, ("127.0.0.1", 1))
            lnk._add_conn(c)
            return c

        return lnk, conn

    def tearDown(self):
        for s in getattr(self, "socks", []):
            s.close()

    def test_direct_wins_over_relayed(self):
        lnk, conn = self._link()
        a, b = conn("a" * 16, "A"), conn("b" * 16, "B")
        lnk._peers_update(a, [(1, "b" * 16, "B relayed", 1), (2, "c" * 16, "C", 1)])
        self.assertEqual(lnk.sources(), {"a" * 16: "A", "b" * 16: "B", "c" * 16: "C"})
        self.assertIs(lnk._owner["b" * 16], b)
        lnk._peers_update(b, [(3, "c" * 16, "C again", 4), (4, lnk.mid, "me", 1)])
        self.assertEqual(lnk.sources()["c" * 16], "C")
        self.assertNotIn(lnk.mid, lnk.sources())
        b.close("test")
        self.assertEqual(set(lnk.sources()), {"a" * 16, "b" * 16, "c" * 16})
        self.assertIs(lnk._owner["b" * 16], a.rin[1])
        self.assertIs(lnk._owner["c" * 16], a.rin[2])

    def test_gen_changes_on_restart(self):
        lnk, conn = self._link()
        a = conn("a" * 16)
        lnk._peers_update(a, [(1, "c" * 16, "C", 1)])
        g1 = lnk._gens["c" * 16]
        lnk._peers_update(a, [(1, "c" * 16, "C2", 1)])
        self.assertEqual(lnk._gens["c" * 16], g1)
        lnk._peers_update(a, [(1, "c" * 16, "C2", 2)])
        self.assertNotEqual(lnk._gens["c" * 16], g1)
        g2 = lnk._gens["c" * 16]
        lnk._peer_gap(a.rin[1])
        self.assertNotEqual(lnk._gens["c" * 16], g2)

    def test_midless_ids_are_unique(self):
        lnk, conn = self._link()
        a, b = conn(None, "o"), conn(None, "o")
        self.assertNotEqual(a.sid, b.sid)
        self.assertTrue(a.sid.startswith("c"))
        self.assertTrue(a.rid.startswith(lnk.mid + "."))


class MalformedTests(unittest.TestCase):
    def _run(self, msgs, proto=2, wait_s=3.0):
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=QUIET)
        a, b = socket.socketpair()
        b.settimeout(5)
        conn = L.Conn(lnk, a, b"A", {"name": "x", "mid": "a" * 16, "proto": proto}, ("127.0.0.1", 1))
        lnk._add_conn(conn)
        conn.start()
        for t, body in msgs:
            b.sendall(L.pack_msg(t, body))
        rd = L.MsgReader(b, 0.2)
        bye = None
        end = time.monotonic() + wait_s
        try:
            while time.monotonic() < end:
                m = rd.read()
                if m is not None and m[0] == L.T_BYE:
                    bye = m[1]
                    break
        except (L.LinkError, OSError):
            pass
        time.sleep(0.1)
        closed = conn.closed.is_set()
        conn.close("done")
        b.close()
        return closed, bye

    @staticmethod
    def peers(lst):
        return (L.T_PEERS, json.dumps({"peers": lst}).encode())

    def test_bad_rosters_close_with_bye(self):
        ok = {"slot": 1, "id": "c" * 16, "name": "C", "epoch": 1}
        bad = [
            (L.T_PEERS, b"not json"),
            (L.T_PEERS, b"[]"),
            (L.T_PEERS, json.dumps({"peers": "x"}).encode()),
            self.peers([dict(ok, slot=0)]),
            self.peers([dict(ok, slot=256)]),
            self.peers([dict(ok, slot=True)]),
            self.peers([dict(ok, slot="1")]),
            self.peers([dict(ok, id="")]),
            self.peers([dict(ok, id="x" * 33)]),
            self.peers([dict(ok, id=5)]),
            self.peers([dict(ok, id="a\x00b")]),
            self.peers([dict(ok, name="n" * 33)]),
            self.peers([dict(ok, name="a\nb")]),
            self.peers([dict(ok, name=None)]),
            self.peers([dict(ok, epoch=-1)]),
            self.peers([dict(ok, epoch=1.5)]),
            self.peers([ok, dict(ok, id="d" * 16)]),
            self.peers([ok, dict(ok, slot=2)]),
            self.peers([dict(ok, slot=i + 1, id=f"i{i}") for i in range(L.MAX_ROSTER + 1)]),
            self.peers([5]),
        ]
        for msg in bad:
            closed, bye = self._run([msg])
            self.assertTrue(closed, msg)
            self.assertIsNotNone(bye, msg)
            self.assertIn(b"corrupt data", bye)

    def test_bad_relay_data_closes_with_bye(self):
        good = self.peers([{"slot": 1, "id": "c" * 16, "name": "C", "epoch": 1}])
        cases = [
            [(L.T_RDATA, b"")],
            [(L.T_RDATA, b"\x00abc")],
            [(L.T_RGAP, b"")],
            [(L.T_RGAP, b"\x01\x02")],
            [(L.T_RGAP, b"\x00")],
            [good, (L.T_RDATA, b"\x01not deflate")],
            [good, (L.T_RDATA, b"\x01" + zlib.compressobj(6, zlib.DEFLATED, -15).compress(b"x") + b"\xff\xff\xff")],
        ]
        for msgs in cases:
            closed, bye = self._run(msgs)
            self.assertTrue(closed, msgs)
            self.assertIsNotNone(bye, msgs)

    def test_valid_and_ignored_messages_keep_the_link(self):
        good = self.peers([{"slot": 1, "id": "c" * 16, "name": "C", "epoch": 1}])
        for msgs, proto in (
            ([good, (L.T_RGAP, b"\x01"), (L.T_RDATA, b"\x09abc")], 2),
            ([good, (L.T_RDATA, b"\x01" + b"")], 2),
            ([(L.T_PEERS, b"garbage"), (L.T_RDATA, b""), (L.T_RGAP, b"")], 1),
            ([self.peers([])], 2),
        ):
            closed, bye = self._run(msgs, proto, 0.5)
            self.assertFalse(closed, msgs)
            self.assertIsNone(bye)


if __name__ == "__main__":
    unittest.main()
