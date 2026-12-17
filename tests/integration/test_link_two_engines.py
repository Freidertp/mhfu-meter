import contextlib
import hashlib
import json
import os
import random
import socket
import struct
import tempfile
import threading
import time
import unittest
import zlib
from dataclasses import replace

from mhfu_meter import addrs
from mhfu_meter import link as L
from mhfu_meter.config import Config, LinkConfig, load_config
from mhfu_meter.engine import Engine
from mhfu_meter.linksynth import Plan, views
from mhfu_meter.mem_replay import ReplayMemory
from mhfu_meter.merge import LinkMerger, check_record
from mhfu_meter.ramrec import Frame, encode_frames, open_recording
from mhfu_meter.ramsynth import synthesize
from mhfu_meter.tracker import Tracker
from tests.support import link_v18 as V18
from tests.support import link_v20 as V20
from tests.support.data import RECORDINGS
from tests.support.slow import slow

QUIET = lambda m: None
LEGACY = {"allow_legacy": True}


def _pair():
    a, b = socket.socketpair()
    a.settimeout(5)
    b.settimeout(5)
    return a, b


def newer_hello():
    d = json.loads(L.make_hello("x", os.urandom(16)))
    d.update(proto=L.PROTO + 1, min_proto=L.PROTO + 1)
    return json.dumps(d, sort_keys=True).encode()


def _hs(sock, key, role, name, out, mod=L, **kw):
    try:
        keys = L.LinkKeys(key) if mod is L else mod.key_bytes(key)
        out[role] = mod.handshake(sock, keys, role, name, **kw)
    except Exception as e:
        out[role] = e


def run_handshake(key_a="k", key_b="k", hello_b=None, mod_a=L, mod_b=L, kw_a=None, kw_b=None):
    a, b = _pair()
    out = {}
    ta = threading.Thread(target=_hs, args=(a, key_a, b"D", "Hunter", out, mod_a), kwargs=kw_a or {})
    ta.start()
    if hello_b is None:
        _hs(b, key_b, b"A", "Partner", out, mod_b, **(kw_b or {}))
    else:
        hello_b(b, out)
    ta.join(5)
    a.close()
    b.close()
    return out


class ConfigTests(unittest.TestCase):
    def test_defaults_and_parse(self):
        self.assertEqual(Config().link.port, 47290)
        self.assertFalse(Config().link.enabled)
        self.assertFalse(Config().link.allow_legacy)
        self.assertFalse(LinkConfig().allow_legacy)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.toml")
            with open(p, "w") as f:
                f.write('[link]\nlisten = true\nkey = "pass phrase"\nport = 47291\n')
            c = load_config(p)
            self.assertTrue(c.link.enabled and c.link.listen)
            self.assertEqual(c.link.port, 47291)
            with open(p, "w") as f:
                f.write('[link]\npeer = "1.2.3.4"\n')
            c = load_config(p)
            self.assertFalse(c.link.enabled)
            self.assertIn("key", c.link.problem())
            self.assertFalse(c.link.allow_legacy)
            for text, want in (("true", True), ("false", False)):
                with open(p, "w") as f:
                    f.write(f'[link]\npeer = "1.2.3.4"\nkey = "k"\nallow_legacy = {text}\n')
                self.assertEqual(load_config(p).link.allow_legacy, want)
            with open(p, "w") as f:
                f.write('[link]\npeer = "1.2.3.4"\nkey = "k"\nallow_legacy = "yes"\n')
            self.assertFalse(load_config(p).link.allow_legacy)

    def test_peer_addr(self):
        lc = LinkConfig(peer="example.org:1234")
        self.assertEqual(lc.peer_addr(), ("example.org", 1234))
        self.assertEqual(LinkConfig(peer="10.0.0.2").peer_addr(), ("10.0.0.2", 47290))
        self.assertEqual(LinkConfig(peer="[::1]:5").peer_addr(), ("::1", 5))
        self.assertIsNone(LinkConfig(peer="h:x").peer_addr())
        self.assertIsNone(LinkConfig(peer="h:70000").peer_addr())


class KeyTests(unittest.TestCase):
    def test_kdf_is_scrypt_with_fixed_salt(self):
        want = hashlib.scrypt(b"k", salt=L.KDF_SALT, n=1 << 15, r=8, p=1, maxmem=64 << 20, dklen=32)
        self.assertEqual(L.derive_key("k"), want)
        self.assertNotEqual(L.derive_key("k"), L.derive_key("K"))
        self.assertEqual(L.legacy_key("k"), hashlib.sha256(b"k").digest())
        self.assertNotEqual(L.derive_key("k"), L.legacy_key("k"))

    def test_kdf_is_fast_enough(self):
        t = time.perf_counter()
        L.derive_key("a long shared passphrase")
        self.assertLess(time.perf_counter() - t, 1.0)

    def test_key_per_protocol_is_cached(self):
        keys = L.LinkKeys("k")
        self.assertEqual(keys.for_proto(1), L.legacy_key("k"))
        self.assertEqual(keys.for_proto(2), L.legacy_key("k"))
        self.assertEqual(keys.for_proto(3), L.derive_key("k"))
        self.assertEqual(keys.for_proto(9), L.derive_key("k"))
        self.assertIs(keys.for_proto(3), keys.for_proto(L.PROTO))

    def test_refuse_legacy_hello(self):
        d = json.loads(L.make_hello("x", os.urandom(16), min_proto=L.own_min_proto(False)))
        self.assertEqual((d["proto"], d["min_proto"]), (L.PROTO, L.KDF_PROTO))
        for proto in (1, 2):
            d.update(proto=proto, min_proto=1)
            with self.assertRaises(L.LinkLegacyRefused) as cm:
                L.parse_hello(json.dumps(d).encode(), L.KDF_PROTO)
            self.assertIn("allow_legacy", str(cm.exception))
            self.assertEqual(L.parse_hello(json.dumps(d).encode())["proto"], proto)
        d.update(proto=L.PROTO, min_proto=1)
        self.assertEqual(L.parse_hello(json.dumps(d).encode(), L.KDF_PROTO)["proto"], L.PROTO)


class HandshakeMatrixTests(unittest.TestCase):
    def check_ok(self, out, proto):
        self.assertIsInstance(out[b"D"], dict, out)
        self.assertIsInstance(out[b"A"], dict, out)
        self.assertEqual(out[b"D"]["name"], "Partner")
        self.assertEqual(out[b"A"]["name"], "Hunter")
        self.assertEqual({out[r]["proto"] for r in out if "proto" in out[r]}, {proto})

    def test_new_new_uses_the_kdf_key(self):
        self.check_ok(run_handshake(), L.KDF_PROTO)

    def test_new_new_refusing_legacy(self):
        out = run_handshake(kw_a={"allow_legacy": False}, kw_b={"allow_legacy": False})
        self.check_ok(out, L.KDF_PROTO)
        self.check_ok(run_handshake(kw_a={"allow_legacy": False}), L.KDF_PROTO)

    def test_new_with_v20(self):
        self.check_ok(run_handshake(mod_b=V20, kw_a=LEGACY), 2)
        self.check_ok(run_handshake(mod_a=V20, kw_b=LEGACY), 2)

    def test_new_with_v18(self):
        self.check_ok(run_handshake(mod_b=V18, kw_a=LEGACY), 1)
        self.check_ok(run_handshake(mod_a=V18, kw_b=LEGACY), 1)

    def test_new_new_any_legacy_setting(self):
        for a in (True, False):
            for b in (True, False):
                self.check_ok(run_handshake(kw_a={"allow_legacy": a}, kw_b={"allow_legacy": b}), L.KDF_PROTO)

    def test_default_refuses_legacy_in_both_roles(self):
        for mod in (V20, V18):
            for new_role in (b"D", b"A"):
                old_role = b"A" if new_role == b"D" else b"D"
                kw = {"mod_b": mod} if new_role == b"D" else {"mod_a": mod}
                out = run_handshake(**kw)
                self.assertIsInstance(out[new_role], L.LinkLegacyRefused, out)
                self.assertIn("update it, or set allow_legacy = true", str(out[new_role]))
                self.assertIsInstance(out[old_role], mod.LinkVersionError, out)
                self.assertIn("version mismatch", str(out[old_role]))

    def test_bye_reason_for_old_peer(self):
        a, b = _pair()
        out = {}
        t = threading.Thread(target=_hs, args=(a, "k", b"D", "Hunter", out))
        t.start()
        d = json.loads(L.make_hello("x", os.urandom(16)))
        d.update(proto=2, min_proto=1)
        b.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, json.dumps(d, sort_keys=True).encode()))
        self.assertEqual(L._recv_exact(b, len(L.MAGIC)), L.MAGIC)
        L.recv_msg(b)
        kind, body = L.recv_msg(b)
        t.join(5)
        a.close()
        b.close()
        self.assertEqual(kind, L.T_BYE)
        reason = body.decode()
        self.assertTrue(reason.startswith("version mismatch"))
        self.assertTrue(V20._is_version_refusal(body))
        self.assertTrue(V18._is_version_refusal(body))
        self.assertIn("partner runs an old version", reason)
        self.assertIn("update it, or set allow_legacy = true on the newer meter", reason)

    def test_wrong_key_with_legacy_peer(self):
        for mod in (V20, V18):
            out = run_handshake(key_b="other", mod_b=mod, kw_a=LEGACY)
            self.assertIsInstance(out[b"D"], L.LinkError)
            self.assertIn("key", str(out[b"D"]))

    def test_new_refuses_v20_and_v18(self):
        for mod in (V20, V18):
            out = run_handshake(mod_b=mod, kw_a={"allow_legacy": False})
            self.assertIsInstance(out[b"D"], L.LinkLegacyRefused)
            self.assertIn("allow_legacy", str(out[b"D"]))
            self.assertIsInstance(out[b"A"], mod.LinkVersionError)
            self.assertIn("version mismatch", str(out[b"A"]))

    def test_kdf_peer_with_legacy_key_fails(self):
        def legacy_mac(sock, out):
            nonce = os.urandom(16)
            hello = L.make_hello("Partner", nonce)
            sock.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, hello))
            sock.recv(len(L.MAGIC))
            _t, body = L.recv_msg(sock)
            peer = L.parse_hello(body)
            sock.sendall(L.pack_msg(L.T_AUTH, L.auth_mac(L.legacy_key("k"), b"A", nonce, peer["nonce"], hello)))
            with contextlib.suppress(OSError, L.LinkError):
                L.recv_msg(sock)

        out = run_handshake(hello_b=legacy_mac)
        self.assertIsInstance(out[b"D"], L.LinkError)
        self.assertIn("authentication failed", str(out[b"D"]))


class HandshakeTests(unittest.TestCase):
    def test_ok(self):
        out = run_handshake()
        self.assertEqual(out[b"D"]["name"], "Partner")
        self.assertEqual(out[b"A"]["name"], "Hunter")

    def test_wrong_key(self):
        out = run_handshake(key_b="other")
        for r in (b"D", b"A"):
            self.assertIsInstance(out[r], L.LinkError)
        self.assertTrue(any("key" in str(out[r]) for r in out))

    def test_version_mismatch_is_clear(self):
        def newer(sock, out):
            hello = newer_hello()
            sock.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, hello))
            with contextlib.suppress(OSError):
                sock.recv(4096)

        out = run_handshake(hello_b=newer)
        self.assertIn("version mismatch", str(out[b"D"]))
        self.assertIn(f"protocol {L.PROTO + 1}", str(out[b"D"]))

    def test_proto_compatible_ranges(self):
        P, M = L.PROTO, L.MIN_PROTO
        self.assertTrue(L.proto_compatible(P))
        self.assertTrue(L.proto_compatible(P, P))
        self.assertTrue(L.proto_compatible(P + 3, M))
        self.assertFalse(L.proto_compatible(P + 1, P + 1))
        self.assertFalse(L.proto_compatible(P + 1))
        self.assertFalse(L.proto_compatible(M - 1, M - 1))

    def test_hello_keys(self):
        import json

        d = json.loads(L.make_hello("x", os.urandom(16)))
        self.assertEqual(d["min_proto"], L.MIN_PROTO)
        self.assertEqual(d["ver"], L.APP_VERSION)

    def test_old_build_hello_accepted(self):
        import json

        nonce = os.urandom(16)
        old = json.dumps(
            {
                "magic": "MHFU-LINK",
                "proto": 1,
                "game": addrs.GAME_ID.decode(),
                "name": "old",
                "nonce": nonce.hex(),
                "app": "mhfu-meter",
            },
            sort_keys=True,
        ).encode()
        self.assertEqual(L.parse_hello(old)["name"], "old")

    def test_bad_min_proto(self):
        import json

        for mp in (0, 5, True, "1", 1.5):
            d = json.loads(L.make_hello("x", os.urandom(16)))
            d["min_proto"] = mp
            with self.assertRaises(L.LinkError) as cm:
                L.parse_hello(json.dumps(d).encode())
            self.assertNotIsInstance(cm.exception, L.LinkVersionError)

    def test_newer_peer_is_version_error(self):
        def newer(sock, out):
            hello = newer_hello()
            sock.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, hello))
            with contextlib.suppress(OSError):
                sock.recv(4096)

        out = run_handshake(hello_b=newer)
        self.assertIsInstance(out[b"D"], L.LinkVersionError)
        self.assertTrue(str(out[b"D"]).startswith("version mismatch: "))

    def test_bye_version_mismatch_is_version_error(self):
        def refuser(sock, out):
            sock.sendall(
                L.MAGIC + L.pack_msg(L.T_BYE, b"version mismatch: the other meter speaks link protocol 9, this one 1")
            )
            with contextlib.suppress(OSError):
                sock.recv(4096)

        out = run_handshake(hello_b=refuser)
        self.assertIsInstance(out[b"D"], L.LinkVersionError)
        self.assertIn("refused by the other meter", str(out[b"D"]))

    def test_bye_other_reason_is_plain_error(self):
        def refuser(sock, out):
            sock.sendall(L.MAGIC + L.pack_msg(L.T_BYE, b"busy"))
            with contextlib.suppress(OSError):
                sock.recv(4096)

        out = run_handshake(hello_b=refuser)
        self.assertNotIsInstance(out[b"D"], L.LinkVersionError)

    def test_not_a_meter(self):
        def scanner(sock, out):
            sock.sendall(b"GET / HTTP/1.1\r\n\r\n")

        out = run_handshake(hello_b=scanner)
        self.assertIsInstance(out[b"D"], L.LinkError)

    def test_role_tag(self):
        k = L.LinkKeys("k").for_proto(L.PROTO)
        n1, n2, h = os.urandom(16), os.urandom(16), b"{}"
        self.assertNotEqual(L.auth_mac(k, b"A", n1, n2, h), L.auth_mac(k, b"D", n1, n2, h))

    def test_message_cap(self):
        a, b = _pair()
        a.sendall(struct.pack(">BI", L.T_DATA, L.MAX_MSG + 1))
        with self.assertRaises(L.LinkError):
            L.MsgReader(b).read()
        a.close()
        b.close()

    def test_reader_keeps_partial_message_over_timeout(self):
        a, b = _pair()
        msg = L.pack_msg(L.T_PING, b"12345678")
        rd = L.MsgReader(b, wait_s=0.05)
        a.sendall(msg[:3])
        self.assertIsNone(rd.read())
        a.sendall(msg[3:])
        self.assertEqual(rd.read(), (L.T_PING, b"12345678"))
        a.close()
        b.close()


def _synth_dirs(d, plan):
    a, b, per, _hits = views(plan)
    synthesize(a, os.path.join(d, "A"))
    synthesize(b, os.path.join(d, "B"))
    return per


SHORT = {"duration": 40.0, "owners": [(0.0, "A"), (10.0, "B"), (20.0, "A"), (30.0, "B")], "max_hp": 3000, "hz": 50.0}


class PeerPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.per = _synth_dirs(cls.tmp.name, Plan(**SHORT))
        cls.frames = list(open_recording(os.path.join(cls.tmp.name, "B")).frames())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_mid_stream_start(self):
        pipe = L.PeerPipeline()
        start = next(i for i, f in enumerate(self.frames) if f.t - self.frames[0].t > 16.0)
        first = None
        for fr in self.frames[start : start + 200]:
            s = pipe.push(fr)
            if s is not None and s.overlay == addrs.OVERLAY_QUEST and s.monsters and first is None:
                first = s.t - self.frames[start].t
        self.assertIsNotNone(first)
        self.assertLess(first, 1.0)

    def test_sender_offline(self):
        pipe = L.PeerPipeline()
        for fr in self.frames[:300]:
            pipe.push(fr)
        t = self.frames[299].t
        got = []
        for k in range(1, 800):
            ev = [("close",)] if k == 1 else ([("attach", "no_emulator")] if k % 500 == 0 else [])
            got.append(pipe.push(Frame(t + 0.004 * k, 0.0, ev, [False] * len(ev))))
        self.assertIsNone(got[-1])
        self.assertEqual(pipe.poller.status, "no_emulator")

    def test_frame_limits(self):
        self.assertTrue(L.frame_ok(Frame(1.0, 2.0, [("read", 0x09A05F10, 4, b"\0" * 4)])))
        self.assertTrue(L.frame_ok(Frame(1.0, 2.0, [("read", 0x01000000, 4, b"\0" * 4)])))
        self.assertFalse(L.frame_ok(Frame(1.0, 2.0, [("read", 0x09A00000, L.MAX_EVENT_N + 1, None)])))
        self.assertFalse(L.frame_ok(Frame(1.0, 2.0, [("dump", 0x09A00000, b"\0" * (L.MAX_EVENT_N + 1))])))
        self.assertFalse(L.frame_ok(Frame(float("nan"), 2.0, [])))

    def test_sanitize_drops_out_of_range_events(self):
        top = L.RAM_HI
        evs = [
            ("attach", "ok"),
            ("read", 0x09A05F10, 4, b"\1" * 4),
            ("read", 0x00000010, 4, None),
            ("read", 0x01000000, 4, b"\0" * 4),
            ("read", 0x09A05F10, 0, None),
            ("read", 0x09A05F10, -4, None),
            ("read", top - 4, 0x800, None),
            ("read", top - 4, 0x800, b"\0" * 0x800),
            ("read", 0x0A000000 - 4, 8, b"\2" * 8),
            ("dump", top - 0x10, b"\0" * 0x800),
            ("dump", 0x09A00000, b"\3" * 8),
            ("dump", 0x09A00000, b""),
            ("close",),
        ]
        fr = Frame(1.0, 2.0, evs, [True])
        self.assertTrue(L.frame_ok(fr))
        out = L.sanitize_frame(fr)
        self.assertEqual(
            out.events,
            [
                ("attach", "ok"),
                ("read", 0x09A05F10, 4, b"\1" * 4),
                ("read", 0x00000010, 4, None),
                ("read", top - 4, 0x800, None),
                ("read", 0x0A000000 - 4, 8, b"\2" * 8),
                ("dump", 0x09A00000, b"\3" * 8),
                ("close",),
            ],
        )
        self.assertEqual(out.attach_fd, [True])
        ok = Frame(1.0, 2.0, [("read", 0x09A05F10, 4, b"\1" * 4)])
        self.assertIs(L.sanitize_frame(ok), ok)
        self.assertIs(L.sanitize_frame(ok, send=True), ok)
        sent = L.sanitize_frame(fr, send=True)
        self.assertEqual(
            sent.events,
            [
                ("attach", "ok"),
                ("read", 0x09A05F10, 4, b"\1" * 4),
                ("dump", 0x09A00000, b"\3" * 8),
                ("close",),
            ],
        )

    def test_sent_frames_pass_the_old_receiver_check(self):
        def old_frame_ok(fr):
            for ev in fr.events:
                if ev[0] == "read":
                    addr, n = ev[1] & 0x3FFFFFFF, ev[2]
                elif ev[0] == "dump":
                    addr, n = ev[1] & 0x3FFFFFFF, len(ev[2])
                else:
                    continue
                if not (0 < n <= L.MAX_EVENT_N and addr >= 0x08000000 and addr + n <= 0x0A000000):
                    return False
            return True

        evs = [
            ("read", 0x00000000, 4, None),
            ("read", 0x09FFFFFC, 8, None),
            ("read", 0x09FFFFFC, 8, b"\0" * 8),
            ("read", 0x0A100000, 4, b"\0" * 4),
            ("dump", 0x09FFFF00, b"\0" * 0x800),
            ("read", 0x09A05F10, 0, None),
            ("read", 0x89A05F10, 4, None),
            ("read", 0x09A05F10, 4, b"\1" * 4),
        ]
        self.assertFalse(old_frame_ok(Frame(1.0, 2.0, evs)))
        sent = L.sanitize_frame(Frame(1.0, 2.0, evs), send=True)
        self.assertTrue(old_frame_ok(sent))
        self.assertEqual(sent.events, [("read", 0x89A05F10, 4, None), ("read", 0x09A05F10, 4, b"\1" * 4)])


class BadReadOverConnTests(unittest.TestCase):
    def test_out_of_range_reads_keep_the_link_up(self):
        from tests.support.frames import rand_frames

        top = L.RAM_HI
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=QUIET)
        a, b = socket.socketpair()
        conn = L.Conn(lnk, a, b"D", {"name": "x"}, ("127.0.0.1", 1))
        lnk._add_conn(conn)
        frames = rand_frames(40)
        for i in (5, 15, 25):
            frames[i].events += [
                ("read", 0x00000010, 4, None),
                ("read", 0x09A00000, 0, None),
                ("read", top - 4, 0x800, b"\0" * 0x800),
                ("dump", top - 0x10, b"\0" * 0x800),
            ]
        enc = L.FrameEncoder()
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        conn.start()
        for fr in frames[:-1]:
            chunk = z.compress(enc.encode(fr)) + z.flush(zlib.Z_SYNC_FLUSH)
            b.sendall(L.pack_msg(L.T_DATA, chunk))
        for _ in range(500):
            if conn.frames_in >= len(frames) - 1:
                break
            time.sleep(0.01)
        self.assertEqual(conn.frames_in, len(frames) - 1)
        self.assertFalse(conn.closed.is_set())
        self.assertEqual(len(lnk.peer_q), len(frames) - 1)
        c2, d2 = socket.socketpair()
        idle = L.Conn(lnk, c2, b"D", {"name": "y"}, ("127.0.0.1", 2))
        idle.push(Frame(1.0, 2.0, list(frames[5].events)))
        sent = [(e[0], e[1]) for e in idle.outq[-1].events]
        self.assertNotIn(("dump", top - 0x10), sent)
        self.assertNotIn(("read", 0x00000010), sent)
        c2.close()
        d2.close()
        conn.close("test done")
        b.close()


def merge_run(plan, delay=0.1, keep=None, side="A", mod_b=None, connected=True, bump=None):
    a, b, per, _hits = views(plan)
    if mod_b:
        b = mod_b(b)
    ta, tb = plan.t_a, plan.t_b
    if side == "B":
        a, b, ta, tb = b, a, tb, ta
    off = tb - ta
    ev = [(s.t, 0, s) for s in a] + [(s.t - off + delay, 1, s) for s in b if not keep or keep(s.t - tb)]
    ev.sort(key=lambda e: (e[0], e[1]))
    mg = LinkMerger(Config(), log=QUIET)
    mg.set_connected(connected, "x")
    loc = Tracker(Config())
    for t, k, s in ev:
        if k == 0:
            loc.feed(s)
            mg.push_local(s.t, s)
            mg.pump(s.t)
        else:
            mg.add_peer(1 if bump is not None and s.t - tb >= bump else 0, s, t)
    mg.finish(ev[-1][0])
    loc.set_offline("no_emulator")
    rec, lrec = mg.tracker.pop_finished()[0], loc.pop_finished()[0]
    exp = {plan.names[i]: per[i] for i in range(2)}
    return exp, rec, lrec, mg


def by_name(rec):
    return {p["name"]: p["damage"] for p in rec["players"]}


class MergeTests(unittest.TestCase):
    def assertExact(self, exp, rec):
        self.assertEqual(by_name(rec), exp)
        ok, exact, det = check_record(rec)
        self.assertTrue(ok, det)
        self.assertTrue(exact, det)
        self.assertEqual(sum(exp.values()), det["lost"])

    def test_exact_both_sides(self):
        plan = Plan(**SHORT)
        for side in ("A", "B"):
            exp, rec, lrec, mg = merge_run(plan, side=side)
            self.assertExact(exp, rec)
            self.assertGreater(mg.stats["peer_src"], 0)
            self.assertNotEqual(by_name(lrec), exp)
            self.assertFalse(check_record(lrec)[1])

    def test_index_mapping_by_name(self):
        exp, rec, _l, _m = merge_run(Plan(swap_b_index=True, **SHORT))
        self.assertExact(exp, rec)

    def test_handover_gaps(self):
        plan = Plan(
            **dict(SHORT, owners=[(0.0, "A"), (10.0, None), (10.2, "B"), (20.0, None), (20.1, "A"), (30.0, "B")])
        )
        exp, rec, _l, _m = merge_run(plan)
        self.assertExact(exp, rec)

    def test_link_latency_and_timer_skew(self):
        for kw, delay in (({}, 1.0), ({"timer_skew_b": 2}, 0.1), ({"latency": 0.4, "sync_every": 1.0}, 0.3)):
            exp, rec, _l, _m = merge_run(Plan(**dict(SHORT, **kw)), delay=delay)
            self.assertExact(exp, rec)

    def assertHandoverExact(self, offsets):
        for first, second in (("A", "B"), ("B", "A")):
            for t in offsets:
                plan = Plan(**dict(SHORT, owners=[(0.0, first), (t, second)]))
                for side in ("A", "B"):
                    with self.subTest(owners=f"{first}->{second}", t=t, side=side):
                        exp, rec, _l, mg = merge_run(plan, side=side)
                        self.assertExact(exp, rec)
                        self.assertNotIn("other", [s["kind"] for s in rec["sources"]])
                        self.assertEqual(mg.stats["acq_sync"], 0)

    def test_handover_in_the_frame_of_a_hit(self):
        self.assertHandoverExact((13.0, 12.98, 12.995, 13.005, 13.02, 13.265, 13.28, 13.3))

    @slow
    def test_handover_sweep_around_hits(self):
        self.assertHandoverExact([round(12.7 + k * 0.005, 3) for k in range(121)])

    @slow
    def test_random_handovers(self):
        rnd = random.Random(11)
        for _ in range(40):
            who = rnd.choice("AB")
            owners = [(0.0, who)]
            for f in sorted(rnd.uniform(2, 38) for _ in range(rnd.randrange(1, 6))):
                who = "B" if who == "A" else "A"
                owners.append((round(f, 3), who))
            kw = dict(
                SHORT,
                owners=owners,
                hz=rnd.choice((50.0, 60.0)),
                seed=rnd.randrange(1000),
                latency=rnd.choice((0.05, 0.15, 0.4)),
                sync_every=rnd.choice((0.0, 0.5, 1.0)),
                hit_every=rnd.choice((0.2, 0.55)),
            )
            side, delay = rnd.choice("AB"), rnd.choice((0.05, 0.1, 0.5, 1.0))
            with self.subTest(plan=kw, side=side, delay=delay):
                exp, rec, _l, _m = merge_run(Plan(**kw), side=side, delay=delay)
                self.assertExact(exp, rec)

    def test_acc_resync_on_takeover_is_ignored(self):
        def jump(b):
            out = []
            for s in b:
                if s.monsters and s.t - Plan.t_b >= 10.0:
                    m = s.monsters[0]
                    out.append(replace(s, monsters=[replace(m, acc=[m.acc[0] + 500 & 65535, *m.acc[1:]])]))
                else:
                    out.append(s)
            return out

        exp, rec, _l, mg = merge_run(Plan(**SHORT), mod_b=jump)
        self.assertExact(exp, rec)
        self.assertEqual(mg.stats["acq_sync"], 1)

    def test_degrades_to_local_only(self):
        plan = Plan(**SHORT)
        cases = [
            {"connected": False},
            {"delay": 4.0},
            {"keep": lambda tq: not 12 <= tq < 18},
            {"keep": lambda tq: tq < 5},
            {"mod_b": lambda b: [replace(s, wall=s.wall + 7200) for s in b]},
        ]
        for kw in cases:
            _exp, rec, lrec, _m = merge_run(plan, **kw)
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, (kw, det))
            self.assertEqual(
                sum(p["damage"] for p in rec["players"])
                + sum(s["damage"] for s in rec["sources"] if s["kind"] not in ("player", "comrade")),
                det["lost"],
            )
        _exp, rec, lrec, _m = merge_run(plan, connected=False)
        self.assertEqual(by_name(rec), by_name(lrec))

    def test_partner_drop_does_not_double_count_pending_hp(self):
        cases = (
            ({"owners": [(0.0, "B"), (27.757, "A")], "seed": 503, "hit_every": 0.55}, 25.92, 26.88, "A"),
            ({"owners": [(0.0, "B"), (4.261, "A")], "seed": 453, "hit_every": 0.2}, 10.39, 17.88, "B"),
        )
        for kw, drop, back, side in cases:
            with self.subTest(side=side, drop=drop):
                plan = Plan(**dict(SHORT, **kw))
                _exp, rec, _l, _m = merge_run(
                    plan, side=side, keep=lambda tq, d=drop, b=back: not d <= tq < b, bump=back
                )
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)

    def test_random_partner_drops_pass_the_check(self):
        rnd = random.Random(5)
        for _ in range(40):
            who = rnd.choice("AB")
            owners = [(0.0, who)]
            for f in sorted(rnd.uniform(2, 38) for _ in range(rnd.randrange(0, 4))):
                who = "B" if who == "A" else "A"
                owners.append((round(f, 3), who))
            drop = rnd.uniform(3, 35)
            back = drop + rnd.uniform(0.05, 10)
            kw = dict(SHORT, owners=owners, seed=rnd.randrange(1000), hit_every=rnd.choice((0.2, 0.55)))
            side = rnd.choice("AB")
            with self.subTest(plan=kw, drop=drop, back=back, side=side):
                _exp, rec, _l, _m = merge_run(
                    Plan(**kw), side=side, keep=lambda tq, d=drop, b=back: not d <= tq < b, bump=back
                )
                ok, _exact, det = check_record(rec)
                self.assertTrue(ok, det)

    def test_different_party_not_merged(self):
        plan = Plan(**SHORT)

        def other(b):
            return [replace(s, hunters=[replace(h, name=h.name.upper()) for h in s.hunters]) for s in b]

        _exp, rec, lrec, mg = merge_run(plan, mod_b=other)
        self.assertEqual(by_name(rec), by_name(lrec))
        self.assertEqual(mg.stats["peer_src"], 0)


def _engine(rec_dir, lc, data_dir):
    cfg = Config()
    cfg.data_dir = data_dir
    lnk = L.Link(lc, log=QUIET)
    lnk.flush_s = 0.01
    rm = ReplayMemory(rec_dir)
    eng = Engine(cfg, poller=L.wrap_poller(lnk, rm, time_fn=rm.clock, wall_fn=rm.wall_clock), link=lnk, clock=rm.now)
    lnk.name_fn = eng.local_name
    return eng, lnk, rm


def run_pair(dir_a, dir_b, speed=6.0, cut=None):
    tmp = tempfile.TemporaryDirectory()
    la = LinkConfig(listen=True, port=0, bind="127.0.0.1", key="test", enabled=True)
    ea, lka, rma = _engine(dir_a, la, os.path.join(tmp.name, "a"))
    lka.start()
    for _ in range(200):
        if lka.bound_port:
            break
        time.sleep(0.01)
    lb = LinkConfig(peer=f"127.0.0.1:{lka.bound_port}", key="test", enabled=True)
    eb, lkb, rmb = _engine(dir_b, lb, os.path.join(tmp.name, "b"))
    lkb.start()
    for _ in range(500):
        if lka.connected() and lkb.connected():
            break
        time.sleep(0.01)
    assert lka.connected() and lkb.connected(), (lka.error, lkb.error)
    snaps = {}
    go = threading.Barrier(2)

    def drive(eng, rm, name):
        go.wait()
        base = None
        cut_done = False
        while not rm.exhausted:
            eng.step()
            t = rm.now()
            if base is None:
                base = (time.monotonic(), t)
            el = t - base[1]
            if cut and name == "a" and not cut_done and el >= cut[0]:
                cut_done = True
                c = lka._conn
                if c is not None:
                    c.close("test cut")
            if name == "a" and el >= 15.0 and "mid" not in snaps:
                snaps["mid"] = eng.snapshot()
            d = base[0] + el / speed - time.monotonic()
            if d > 0:
                time.sleep(d)
        eng.finish()

    ts = [threading.Thread(target=drive, args=(ea, rma, "a")), threading.Thread(target=drive, args=(eb, rmb, "b"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    lka.stop()
    lkb.stop()
    out = (ea.session(), eb.session(), snaps, lka, lkb)
    tmp.cleanup()
    return out


class EnginePairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mhfu_meter import merge

        cls._saved = (merge.MAX_WAIT_S, merge.PEER_LIVE_S)
        merge.MAX_WAIT_S = merge.PEER_LIVE_S = 12.0
        cls.tmp = tempfile.TemporaryDirectory()
        cls.per = _synth_dirs(cls.tmp.name, Plan(**SHORT))
        cls.exp = {Plan.names[i]: cls.per[i] for i in range(2)}

    @classmethod
    def tearDownClass(cls):
        from mhfu_meter import merge

        merge.MAX_WAIT_S, merge.PEER_LIVE_S = cls._saved
        cls.tmp.cleanup()

    def test_both_meters_save_the_same_exact_record(self):
        ra, rb, snaps, _lka, _lkb = run_pair(os.path.join(self.tmp.name, "A"), os.path.join(self.tmp.name, "B"))
        self.assertEqual(len(ra), 1)
        self.assertEqual(len(rb), 1)
        for rec in (ra[0], rb[0]):
            self.assertTrue(rec["link"]["merged"], rec.get("link"))
            self.assertTrue(rec["link"]["exact"], rec.get("link"))
            self.assertEqual(by_name(rec), self.exp)
        self.assertEqual(ra[0]["link"]["peer"], "Partner")
        self.assertEqual(rb[0]["link"]["peer"], "Hunter")
        mid = snaps["mid"]["link"]
        self.assertEqual(mid["label"], "Link: Partner")
        self.assertTrue(mid["merged"])

    def test_connection_cut_degrades_and_recovers(self):
        ra, rb, _s, _lka, lkb = run_pair(
            os.path.join(self.tmp.name, "A"), os.path.join(self.tmp.name, "B"), cut=(12.0, 0)
        )
        self.assertGreaterEqual(lkb.connects, 2)
        for rec in (ra[0], rb[0]):
            ok, _exact, det = check_record(rec)
            self.assertTrue(ok, det)
            tot = sum(p["damage"] for p in rec["players"])
            self.assertLessEqual(abs(tot - sum(self.exp.values())), 2 * L.MAX_EVENT_N)

    def test_sender_never_blocks(self):
        lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=QUIET)
        a, b = socket.socketpair()
        conn = L.Conn(lnk, a, b"D", {"name": "x"}, ("127.0.0.1", 1))
        lnk._add_conn(conn)
        fr = Frame(1.0, 2.0, [("read", 0x09A05F10, 0x800, b"\1" * 0x800)])
        t0 = time.perf_counter()
        for _ in range(L.OUT_MAX_FRAMES * 3):
            lnk.sink.write_frame(fr)
        self.assertLess(time.perf_counter() - t0, 1.0)
        self.assertLessEqual(len(conn.outq), L.OUT_MAX_FRAMES)
        self.assertGreater(conn.dropped, 0)
        a.close()
        b.close()


class EngineLinkInfoTests(unittest.TestCase):
    def test_label_off_and_snapshot_without_link(self):
        cfg = Config()
        cfg.data_dir = tempfile.mkdtemp()
        eng = Engine(
            cfg,
            poller=type(
                "P",
                (),
                {"poll": lambda self: None, "status": "no_emulator", "close": lambda self: None, "kitchen": None},
            )(),
        )
        snap = eng.snapshot()
        self.assertEqual(snap["link"]["label"], "Link: off")
        self.assertFalse(snap["link"]["configured"])


@slow
class RealRecordingTests(unittest.TestCase):
    REC = os.path.join(RECORDINGS, "20261212-145047")

    def test_merge_with_itself_equals_local(self):
        if not os.path.isdir(self.REC):
            self.skipTest("recording missing")
        frames = []
        for fr in open_recording(self.REC).frames():
            frames.append(fr)
            if fr.t > 54700:
                break
        data = encode_frames(frames)
        from mhfu_meter.ramrec import decode_frames

        pipe_l, pipe_p = L.PeerPipeline(), L.PeerPipeline()
        mg = LinkMerger(Config(), log=QUIET)
        mg.set_connected(True, "self")
        loc = Tracker(Config())
        for fr in decode_frames(data):
            s = pipe_l.push(fr)
            p = pipe_p.push(fr)
            mg.add_peer(0, p, fr.t)
            mg.push_local(fr.t, s, pipe_l.poller.status)
            if s is None:
                loc.set_offline(pipe_l.poller.status, fr.t)
            else:
                loc.feed(s)
            mg.pump(fr.t)
        mg.finish(frames[-1].t)
        loc.set_offline("no_emulator")
        rec, lrec = mg.tracker.pop_finished()[0], loc.pop_finished()[0]
        self.assertEqual(by_name(rec), by_name(lrec))
        self.assertGreater(mg.stats["with_peer"], 0)


if __name__ == "__main__":
    unittest.main()


class UpdateNeededTests(unittest.TestCase):
    def _link(self, logs):
        lk = L.Link(LinkConfig(peer="1.2.3.4", key="k", enabled=True), log=logs.append)
        lk._name = lambda: "me"
        return lk

    def _try(self, lk, hello_b):
        a, b = _pair()
        out = {}
        t = threading.Thread(target=hello_b, args=(b, out))
        t.start()
        try:
            return lk._try_handshake(a, b"D", ("127.0.0.1", 1))
        finally:
            t.join(5)
            a.close()
            b.close()

    @staticmethod
    def _newer(sock, out):
        hello = newer_hello()
        sock.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, hello))
        with contextlib.suppress(OSError):
            sock.recv(4096)

    def test_flag_label_logging_and_clear(self):
        logs = []
        lk = self._link(logs)
        self.assertFalse(lk.status()["update_needed"])
        for _ in range(3):
            self.assertIsNone(self._try(lk, self._newer))
        self.assertTrue(lk.status()["update_needed"])
        self.assertEqual(len([m for m in logs if "version mismatch" in m]), 1)
        eng = Engine.__new__(Engine)
        eng.cfg = Config()
        eng.cfg.link = LinkConfig(peer="1.2.3.4", key="k")
        eng.link = lk
        eng.merger = None
        info = Engine.link_info(eng)
        self.assertEqual(info["label"], "Link: update needed")
        self.assertTrue(info["update_needed"])
        lk._activate = lambda sock, role, peer, addr: (setattr(lk, "update_needed", False), "ok")[1]
        a, b = _pair()
        out = {}
        t = threading.Thread(target=_hs, args=(b, "k", b"A", "Partner", out))
        t.start()
        self.assertEqual(lk._try_handshake(a, b"D", ("127.0.0.1", 1)), "ok")
        t.join(5)
        a.close()
        b.close()
        self.assertFalse(lk.status()["update_needed"])


class LegacyRefusedTests(unittest.TestCase):
    @staticmethod
    def _old_hello(sock, out):
        d = json.loads(L.make_hello("x", os.urandom(16)))
        d.update(proto=2, min_proto=1)
        sock.sendall(L.MAGIC + L.pack_msg(L.T_HELLO, json.dumps(d, sort_keys=True).encode()))
        sock.settimeout(2)
        with contextlib.suppress(OSError):
            sock.recv(4096)

    def _engine(self, lk):
        eng = Engine.__new__(Engine)
        eng.cfg = Config()
        eng.cfg.link = LinkConfig(peer="1.2.3.4", key="k")
        eng.link = lk
        eng.merger = None
        return eng

    def test_flag_label_error_and_clear(self):
        logs = []
        lk = L.Link(LinkConfig(peer="1.2.3.4", key="k", enabled=True), log=logs.append)
        lk._name = lambda: "me"
        self.assertFalse(lk.status()["legacy_refused"])
        for _ in range(3):
            a, b = _pair()
            t = threading.Thread(target=self._old_hello, args=(b, {}))
            t.start()
            self.assertIsNone(lk._try_handshake(a, b"D", ("127.0.0.1", 1)))
            t.join(5)
            a.close()
            b.close()
        st = lk.status()
        self.assertTrue(st["legacy_refused"])
        self.assertFalse(st["update_needed"])
        self.assertEqual(len([m for m in logs if "old version" in m]), 1)
        info = Engine.link_info(self._engine(lk))
        self.assertEqual(info["label"], "Link: partner outdated")
        self.assertTrue(info["legacy_refused"])
        self.assertFalse(info["update_needed"] or info["full"])
        self.assertIn("update it, or set allow_legacy = true", info["error"])
        lk._activate = lambda sock, role, peer, addr: (setattr(lk, "legacy_refused", False), "ok")[1]
        lk.lc.allow_legacy = True
        a, b = _pair()
        out = {}
        t = threading.Thread(target=_hs, args=(b, "k", b"A", "Partner", out, V20))
        t.start()
        self.assertEqual(lk._try_handshake(a, b"D", ("127.0.0.1", 1)), "ok")
        t.join(5)
        a.close()
        b.close()
        self.assertFalse(lk.status()["legacy_refused"])

    def test_link_info_without_link(self):
        eng = Engine.__new__(Engine)
        eng.cfg = Config()
        eng.link = None
        eng.merger = None
        info = Engine.link_info(eng)
        self.assertFalse(info["legacy_refused"])
        self.assertEqual(info["label"], "Link: off")
