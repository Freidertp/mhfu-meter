import contextlib
import functools
import itertools
import json
import socket
import struct
import tempfile
import threading
import unittest
import zlib

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import addrs
from mhfu_meter import link as L
from mhfu_meter.config import LinkConfig
from mhfu_meter.linksynth import Plan, views
from mhfu_meter.ramrec import Frame, FrameEncoder, open_recording
from mhfu_meter.ramsynth import synthesize
from tests.support.fuzz_strategies import deep, json_values

HEX = "0123456789abcdef"


def quiet(_msg):
    return None


class ChunkSock:
    def __init__(self, data, cuts):
        points = sorted({c % (len(data) + 1) for c in cuts} | {0, len(data)})
        self.chunks = [data[a:b] for a, b in itertools.pairwise(points) if b > a]

    def recv(self, n):
        if not self.chunks:
            return b""
        head = self.chunks[0]
        out, rest = head[:n], head[n:]
        if rest:
            self.chunks[0] = rest
        else:
            self.chunks.pop(0)
        return out


def reference(data, limit):
    msgs, pos = [], 0
    while True:
        if len(data) - pos < 5:
            return msgs, "closed"
        t, n = struct.unpack_from(">BI", data, pos)
        if n > limit:
            return msgs, "big"
        if len(data) - pos - 5 < n:
            return msgs, "closed"
        msgs.append((t, data[pos + 5 : pos + 5 + n]))
        pos += 5 + n


def kind_of(err):
    return "big" if "too large" in str(err) else "closed"


messages = st.lists(st.tuples(st.integers(0, 255), st.binary(max_size=300)), max_size=12)
streams = st.one_of(
    st.binary(max_size=600),
    messages.map(lambda ms: b"".join(L.pack_msg(t, b) for t, b in ms)),
    st.tuples(messages, st.integers(1, 30)).map(
        lambda p: b"".join(L.pack_msg(t, b) for t, b in p[0])[: -p[1]] if p[0] else b""
    ),
)
cuts = st.lists(st.integers(0, 4000), max_size=8)
limits = st.one_of(st.integers(0, 400), st.just(L.MAX_MSG))


@functools.cache
def corpus():
    tmp = tempfile.mkdtemp(prefix="mhfu-fuzz-")
    plan = Plan(duration=12.0, owners=[(0.0, "A"), (6.0, "B")], max_hp=3000, hz=30.0)
    _a, b, _per, _hits = views(plan)
    synthesize(b, tmp + "/B")
    return tuple(open_recording(tmp + "/B").frames())


def clone(fr):
    return Frame(fr.t, fr.wall, list(fr.events), list(fr.attach_fd))


@st.composite
def mutated_frames(draw, max_frames=40):
    frames = corpus()
    start = draw(st.integers(0, len(frames) - 1))
    count = draw(st.integers(1, max_frames))
    out = [clone(f) for f in frames[start : start + count]]
    for _ in range(draw(st.integers(0, 6))):
        i = draw(st.integers(0, len(out) - 1))
        fr = out[i]
        op = draw(st.sampled_from(["flip", "flip", "flip", "addr", "size", "drop", "dup", "time", "junk"]))
        if op == "drop" and len(out) > 1:
            del out[i]
        elif op == "dup":
            out.insert(i, clone(fr))
        elif op == "time":
            fr.t = draw(st.sampled_from([0.0, -1.0, 1e300, float("inf"), float("nan")]))
            fr.wall = draw(st.sampled_from([0.0, -1.0, 1e300]))
        elif op == "junk":
            fr.events.insert(
                draw(st.integers(0, len(fr.events))),
                draw(st.sampled_from([("alive", False), ("close",), ("attach", "no_game"), ("attach", "ok")])),
            )
        elif fr.events:
            j = draw(st.integers(0, len(fr.events) - 1))
            ev = fr.events[j]
            if ev[0] == "read":
                if op == "flip" and ev[3]:
                    data = bytearray(ev[3])
                    data[draw(st.integers(0, len(data) - 1))] ^= draw(st.integers(1, 255))
                    fr.events[j] = ("read", ev[1], ev[2], bytes(data))
                elif op == "addr":
                    fr.events[j] = ("read", draw(st.integers(0, 0xFFFFFFFF)), ev[2], ev[3])
                elif op == "size":
                    fr.events[j] = ("read", ev[1], draw(st.sampled_from([0, 1, 7, 0x10000, 0x10001, 1 << 30])), None)
            elif ev[0] == "dump":
                if op == "flip" and ev[2]:
                    data = bytearray(ev[2])
                    data[draw(st.integers(0, len(data) - 1))] ^= draw(st.integers(1, 255))
                    fr.events[j] = ("dump", ev[1], bytes(data))
                elif op == "addr":
                    fr.events[j] = ("dump", draw(st.integers(0, 0xFFFFFFFF)), ev[2])
    return out


def deflate_stream(frames, cut_every):
    enc = FrameEncoder()
    z = zlib.compressobj(6, zlib.DEFLATED, -15)
    bodies, raw = [], bytearray()
    for n, fr in enumerate(frames, 1):
        raw += enc.encode(fr)
        if n % cut_every == 0:
            bodies.append(z.compress(bytes(raw)) + z.flush(zlib.Z_SYNC_FLUSH))
            raw = bytearray()
    if raw:
        bodies.append(z.compress(bytes(raw)) + z.flush(zlib.Z_SYNC_FLUSH))
    return bodies


class Framing(unittest.TestCase):
    @fuzz.budget(250)
    @given(streams, cuts, limits)
    def test_recv_msg_matches_reference(self, data, cut, limit):
        want, why = reference(data, limit)
        sock = ChunkSock(data, cut)
        got = []
        try:
            while True:
                got.append(L.recv_msg(sock, limit))
        except L.LinkError as e:
            self.assertEqual(kind_of(e), why)
        self.assertEqual(got, want)

    @fuzz.budget(150)
    @given(messages, cuts)
    def test_pack_msg_round_trip(self, msgs, cut):
        data = b"".join(L.pack_msg(t, b) for t, b in msgs)
        sock = ChunkSock(data, cut)
        got = [L.recv_msg(sock) for _ in msgs]
        self.assertEqual(got, msgs)
        with self.assertRaises(L.LinkError):
            L.recv_msg(sock)

    @fuzz.budget(120)
    @given(streams, cuts, limits)
    def test_msg_reader_matches_reference(self, data, cut, limit):
        want, why = reference(data, limit)
        a, b = socket.socketpair()
        try:
            rd = L.MsgReader(b, wait_s=0)
            points = sorted({c % (len(data) + 1) for c in cut} | {0, len(data)})
            got = []
            err = None
            for lo, hi in itertools.pairwise(points):
                a.sendall(data[lo:hi])
                try:
                    while (m := rd.read(limit)) is not None:
                        got.append(m)
                except L.LinkError as e:
                    err = e
                    break
            if err is None:
                a.shutdown(socket.SHUT_WR)
                try:
                    while (m := rd.read(limit)) is not None:
                        got.append(m)
                except L.LinkError as e:
                    err = e
            self.assertIsNotNone(err)
            self.assertEqual(kind_of(err), why)
            self.assertEqual(got, want)
        finally:
            a.close()
            b.close()


def hello_fields():
    nonce = st.binary(min_size=16, max_size=16).map(bytes.hex)
    mid = st.binary(min_size=8, max_size=8).map(bytes.hex)
    return {
        "magic": st.one_of(st.just("MHFU-LINK"), json_values()),
        "proto": st.one_of(st.integers(-2, 6), json_values()),
        "min_proto": st.one_of(st.integers(-2, 6), json_values()),
        "game": st.one_of(st.just(addrs.GAME_ID.decode()), json_values()),
        "name": st.one_of(st.text(max_size=60), json_values()),
        "nonce": st.one_of(nonce, nonce.map(str.upper), st.text(alphabet=HEX, max_size=40), json_values()),
        "mid": st.one_of(mid, mid.map(str.upper), st.text(alphabet=HEX, max_size=20), json_values()),
        "app": json_values(),
        "ver": json_values(),
    }


@st.composite
def hello_bodies(draw):
    base = json.loads(L.make_hello("Hunter", bytes(range(16)), mid="0123456789abcdef"))
    for key, strat in hello_fields().items():
        if draw(st.integers(0, 3)) == 0:
            base[key] = draw(strat)
        elif draw(st.integers(0, 15)) == 0:
            base.pop(key, None)
    return json.dumps(base).encode()


hello_inputs = st.one_of(
    hello_bodies(),
    st.binary(max_size=200),
    json_values().map(lambda v: json.dumps(v).encode()),
    deep(1, 25000),
)


class Hello(unittest.TestCase):
    @fuzz.budget(120)
    @given(hello_inputs, st.integers(1, 4))
    def test_parse_hello_only_raises_link_errors(self, body, own_min):
        try:
            peer = L.parse_hello(body, own_min)
        except L.LinkError:
            return
        self.assertEqual(set(peer), {"name", "nonce", "mid", "proto"})
        self.assertEqual(len(peer["nonce"]), 16)
        self.assertTrue(peer["mid"] is None or (len(peer["mid"]) == 16 and set(peer["mid"]) <= set(HEX)))
        self.assertLessEqual(len(peer["name"]), 32)
        self.assertTrue(peer["name"].isprintable())
        self.assertEqual(peer["name"], peer["name"].strip())
        self.assertTrue(L.MIN_PROTO <= peer["proto"] <= L.PROTO)

    @fuzz.budget(200)
    @given(
        st.one_of(st.none(), st.text(max_size=80)),
        st.binary(min_size=16, max_size=16),
        st.one_of(st.none(), st.binary(min_size=8, max_size=8).map(bytes.hex)),
        st.one_of(st.none(), st.text(max_size=60), st.integers()),
        st.integers(1, L.PROTO),
    )
    def test_make_hello_round_trip(self, name, nonce, mid, ver, min_proto):
        body = L.make_hello(name, nonce, ver, mid, min_proto)
        peer = L.parse_hello(body, min_proto)
        want = "".join(c for c in (name or "")[:32] if c.isprintable())[:32].strip()
        self.assertEqual(peer["name"], want)
        self.assertEqual(peer["nonce"], nonce)
        self.assertEqual(peer["mid"], mid)
        self.assertEqual(peer["proto"], L.PROTO)
        self.assertLessEqual(len(body), L.MAX_HELLO)


class HostilePeer(unittest.TestCase):
    keys = None

    @classmethod
    def setUpClass(cls):
        cls.keys = L.LinkKeys("fuzz")

    @staticmethod
    def stream(draw_hello, tail, magic):
        out = magic
        if draw_hello is not None:
            out += L.pack_msg(L.T_HELLO, draw_hello)
        return out + tail

    @fuzz.budget(120)
    @given(
        st.one_of(st.just(L.MAGIC), st.binary(max_size=12)),
        st.one_of(st.none(), hello_inputs),
        st.one_of(st.binary(max_size=80), st.binary(min_size=32, max_size=32).map(lambda m: L.pack_msg(L.T_AUTH, m))),
        st.sampled_from([b"A", b"D"]),
        st.booleans(),
    )
    def test_handshake_only_fails_cleanly(self, magic, hello, tail, role, legacy):
        a, b = socket.socketpair()
        try:
            b.sendall(self.stream(hello, tail, magic))
            b.shutdown(socket.SHUT_WR)
            with contextlib.suppress(L.LinkError, OSError):
                L.handshake(a, self.keys, role, "Me", "ab" * 8, None, legacy)
        finally:
            a.close()
            b.close()


class JsonZ(unittest.TestCase):
    @fuzz.budget(300)
    @given(st.binary(max_size=400))
    def test_unpack_raw_bytes_never_raises(self, body):
        L.unpack_json_z(body)

    @fuzz.budget(300)
    @given(json_values(), st.integers(0, 30), st.integers(0, 255))
    def test_unpack_damaged_stream_never_raises(self, obj, cut, flip):
        body = bytearray(L.pack_json_z(obj))
        if body and flip:
            body[cut % len(body)] ^= flip
        L.unpack_json_z(bytes(body[: len(body) - cut % 5]))

    @fuzz.budget(200)
    @given(json_values())
    def test_round_trip(self, obj):
        self.assertEqual(L.unpack_json_z(L.pack_json_z(obj)), obj)

    def test_inflate_limit_holds(self):
        def pack(payload):
            z = zlib.compressobj(6, zlib.DEFLATED, -15)
            return z.compress(payload) + z.flush()

        limit = L.MAX_RECORD_INFLATE
        self.assertEqual(L.unpack_json_z(pack(b"1" + b" " * (limit - 1000))), 1)
        self.assertIsNone(L.unpack_json_z(pack(b"1" + b" " * (limit + 1000))))
        self.assertIsNone(L.unpack_json_z(pack(b"[" * (limit + 1000))))


def peer_entries():
    entry = st.fixed_dictionaries(
        {
            "slot": st.integers(1, 6),
            "id": st.text(alphabet=HEX + "x\x00", min_size=1, max_size=8),
            "name": st.text(max_size=6),
            "epoch": st.integers(0, 5),
        }
    )
    mutated = st.dictionaries(st.sampled_from(["slot", "id", "name", "epoch", "extra"]), json_values(), max_size=5)
    return st.one_of(entry, mutated, json_values())


peers_bodies = st.one_of(
    st.lists(peer_entries(), max_size=8).map(lambda es: json.dumps({"peers": es}).encode()),
    st.integers(L.MAX_ROSTER - 1, L.MAX_ROSTER + 2).map(
        lambda n: json.dumps(
            {"peers": [{"slot": i + 1, "id": f"i{i}", "name": "n", "epoch": i} for i in range(n)]}
        ).encode()
    ),
    json_values().map(lambda v: json.dumps(v).encode()),
    st.binary(max_size=100),
    deep(1, 25000),
)


class Roster(unittest.TestCase):
    @fuzz.budget(200)
    @given(peers_bodies)
    def test_parse_peers_only_raises_protocol_errors(self, body):
        try:
            out = L.parse_peers(body)
        except L.LinkProtocolError:
            return
        self.assertLessEqual(len(out), L.MAX_ROSTER)
        self.assertEqual(len({e[0] for e in out}), len(out))
        self.assertEqual(len({e[1] for e in out}), len(out))
        for slot, sid, name, epoch in out:
            self.assertTrue(1 <= slot <= L.MAX_SLOT)
            self.assertTrue(1 <= len(sid) <= L.ID_MAX and sid.isprintable())
            self.assertTrue(len(name) <= L.ID_MAX and name.isprintable())
            self.assertTrue(0 <= epoch < 1 << 31)


def frame_events():
    addr = st.one_of(
        st.integers(0, 0xFFFFFFFF), st.integers(L.RAM_LO - 8, L.RAM_LO + 8), st.integers(L.RAM_HI - 8, L.RAM_HI + 8)
    )
    size = st.one_of(st.integers(-2, 70), st.integers(L.MAX_EVENT_N - 2, L.MAX_EVENT_N + 2), st.just(1 << 40))
    data = st.binary(max_size=40)
    read = st.tuples(st.just("read"), addr, size, st.one_of(st.none(), data))
    dump = st.tuples(st.just("dump"), addr, data)
    other = st.one_of(
        st.tuples(st.just("attach"), st.sampled_from(["ok", "no_game"])),
        st.tuples(st.just("alive"), st.booleans()),
        st.just(("close",)),
    )
    return st.lists(st.one_of(read, dump, other), max_size=6)


floats = st.one_of(st.floats(), st.just(0.0))


def event_ok(ev, hi):
    if ev[0] == "read":
        n = ev[2]
        if not 0 < n <= L.MAX_EVENT_N:
            return False
    elif ev[0] == "dump":
        n = len(ev[2])
        if not 0 < n <= L.MAX_EVENT_N:
            return False
    else:
        return True
    a = ev[1] & 0x3FFFFFFF
    return a >= L.RAM_LO and a + n <= hi


class Sanitizer(unittest.TestCase):
    @fuzz.budget(400)
    @given(floats, floats, frame_events(), st.booleans())
    def test_frame_ok_and_sanitize(self, t, wall, events, send):
        fr = Frame(t, wall, list(events), [])
        ok = L.frame_ok(fr)
        self.assertIsInstance(ok, bool)
        out = L.sanitize_frame(fr, send)
        hi = L.SEND_RAM_HI if send else L.RAM_HI
        for ev in out.events:
            if ev[0] == "read" and ev[3] is None and not send and ev[2] > 0 and ev[2] <= L.MAX_EVENT_N:
                continue
            self.assertTrue(event_ok(ev, hi), ev)
        self.assertLessEqual(len(out.events), len(events))
        self.assertEqual((out.t, out.wall) == (t, wall) or t != t or wall != wall, True)
        again = L.sanitize_frame(out, send)
        self.assertEqual(again.events, out.events)


class Inbound(unittest.TestCase):
    @fuzz.budget(300)
    @given(st.lists(st.binary(max_size=300), max_size=4))
    def test_decode_raw_chunks(self, chunks):
        inb = L.Inbound(quiet)
        try:
            for c in chunks:
                for fr in inb.decode(c):
                    L.frame_ok(fr)
        except (zlib.error, L.StreamError, L.LinkError):
            pass

    @fuzz.budget(80, deadline_ms=6000)
    @given(mutated_frames(), st.integers(1, 12))
    def test_mutated_frames_through_the_peer_pipeline(self, frames, cut_every):
        inb = L.Inbound(quiet)
        try:
            for body in deflate_stream(frames, cut_every):
                for fr in inb.decode(body):
                    if not L.frame_ok(fr):
                        raise L.LinkError("frame outside the limits")
                    inb.push(L.sanitize_frame(fr))
        except L.LinkError:
            pass

    @fuzz.budget(150)
    @given(
        mutated_frames(10),
        st.integers(1, 6),
        st.lists(st.tuples(st.integers(0, 4000), st.integers(0, 255)), max_size=5),
    )
    def test_damaged_compressed_stream(self, frames, cut_every, damage):
        bodies = deflate_stream(frames, cut_every)
        inb = L.Inbound(quiet)
        try:
            for body in bodies:
                data = bytearray(body)
                for pos, x in damage:
                    if data and x:
                        data[pos % len(data)] ^= x
                for fr in inb.decode(bytes(data)):
                    L.frame_ok(fr)
        except (zlib.error, L.StreamError, L.LinkError):
            pass

    def test_inflate_bomb_is_refused(self):
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        body = z.compress(b"\0" * (L.MAX_INFLATE + 4096)) + z.flush()
        with self.assertRaises(L.LinkError):
            L.Inbound(quiet).decode(body)


def ctrl_json():
    record = st.dictionaries(
        st.sampled_from(["id", "started", "players", "span", "monsters", "partial", "log", "link", "meal"]),
        json_values(),
        max_size=6,
    )
    return st.one_of(record, json_values())


def message_for(draw_slot):
    return st.one_of(
        st.tuples(st.sampled_from([L.T_RECORD, L.T_WANT, L.T_RRECORD, L.T_RWANT]), ctrl_json().map(L.pack_json_z)),
        st.tuples(st.sampled_from([L.T_RECORD, L.T_WANT, L.T_RRECORD, L.T_RWANT]), st.binary(max_size=60)),
        st.tuples(st.just(L.T_PEERS), peers_bodies),
        st.tuples(
            st.just(L.T_PEERS),
            st.just(json.dumps({"peers": [{"slot": 1, "id": "p1", "name": "P", "epoch": 1}]}).encode()),
        ),
        st.tuples(st.just(L.T_RDATA), st.tuples(draw_slot, st.binary(max_size=60)).map(lambda p: bytes([p[0]]) + p[1])),
        st.tuples(st.just(L.T_RGAP), st.one_of(draw_slot.map(lambda s: bytes([s])), st.binary(max_size=3))),
        st.tuples(
            st.just(L.T_INFO), st.one_of(json_values().map(lambda v: json.dumps(v).encode()), st.binary(max_size=40))
        ),
        st.tuples(st.sampled_from([L.T_PING, L.T_PONG]), st.binary(max_size=12)),
        st.tuples(st.sampled_from([L.T_GAP, L.T_HELLO, L.T_AUTH, L.T_DATA]), st.binary(max_size=30)),
        st.tuples(st.integers(0, 255), st.binary(max_size=30)),
    )


reader_messages = st.lists(message_for(st.integers(0, 3)), max_size=10)


def feed(sock, data):
    with contextlib.suppress(OSError):
        sock.sendall(data)
        sock.shutdown(socket.SHUT_WR)


def run_reader(msgs, proto, tail=b""):
    reasons = []
    lnk = L.Link(LinkConfig(listen=True, port=0, key="k", enabled=True), log=reasons.append)
    a, b = socket.socketpair()
    try:
        conn = L.Conn(lnk, a, b"A", {"name": "x", "mid": "a" * 16, "proto": proto}, ("127.0.0.1", 1))
        lnk._add_conn(conn)
        data = b"".join(L.pack_msg(t, body) for t, body in msgs) + tail
        writer = threading.Thread(target=feed, args=(b, data), daemon=True)
        writer.start()
        conn._reader()
        writer.join(5)
        assert conn.closed.is_set()
    finally:
        a.close()
        b.close()
    return reasons


class ConnReader(unittest.TestCase):
    @fuzz.budget(150, deadline_ms=6000)
    @given(reader_messages, st.sampled_from([1, 2, 3]), st.binary(max_size=8))
    def test_reader_dispatch_never_hits_the_catch_all(self, msgs, proto, tail):
        reasons = run_reader(msgs, proto, tail)
        self.assertFalse([r for r in reasons if "receiver error" in r], reasons)

    @fuzz.budget(60, deadline_ms=8000)
    @given(mutated_frames(30), st.integers(1, 8), st.booleans())
    def test_relayed_and_direct_frames(self, frames, cut_every, relayed):
        peers = (L.T_PEERS, json.dumps({"peers": [{"slot": 1, "id": "p1", "name": "P", "epoch": 1}]}).encode())
        msgs = [peers] if relayed else []
        msgs.extend(
            (L.T_RDATA, b"\x01" + body) if relayed else (L.T_DATA, body) for body in deflate_stream(frames, cut_every)
        )
        reasons = run_reader(msgs, 3)
        self.assertFalse([r for r in reasons if "receiver error" in r], reasons)


if __name__ == "__main__":
    unittest.main()
