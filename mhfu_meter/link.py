from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import random
import select
import socket
import struct
import sys
import threading
import time
import zlib
from collections import deque

from . import addrs
from . import version as _ver
from .engine import Poller
from .mem_replay import ReplayMemory
from .ramrec import FrameEncoder, StreamDecoder, StreamError

MAGIC = b"MHFULINK"
PROTO = 1
MIN_PROTO = 1
APP_VERSION = _ver.TAG
APP = "mhfu-meter"

T_HELLO, T_AUTH, T_DATA, T_GAP, T_PING, T_PONG, T_BYE, T_INFO, T_RECORD, T_WANT = range(1, 11)

MAX_HELLO = 4096
MAX_MSG = 1 << 20
MAX_INFLATE = 16 << 20
MAX_PENDING = 4 << 20
MAX_EVENT_N = 0x10000
MAX_PAGES = 2048
OUT_MAX_FRAMES = 2500
PEER_MAX_SAMPLES = 2500
MAX_RECORD_INFLATE = 8 << 20
CTRL_MAX = 64
FLUSH_S = 0.1
PING_S = 2.0
TIMEOUT_S = 15.0
HANDSHAKE_S = 8.0
BACKOFF_S = (1.0, 2.0, 4.0, 8.0, 15.0, 30.0)
RAM_LO, RAM_HI = addrs.RAM_BASE, addrs.RAM_BASE + 0x2000000


def _log(msg):
    print("mhfu-meter link: " + msg, file=sys.stderr, flush=True)


def key_bytes(passphrase):
    return hashlib.sha256(passphrase.encode("utf-8")).digest()


def auth_mac(key, role, own_nonce, peer_nonce, own_hello):
    msg = b"mhfu-link-auth|" + role + b"|" + own_nonce + b"|" + peer_nonce + b"|" + own_hello
    return hmac.new(key, msg, hashlib.sha256).digest()


class LinkError(Exception):
    pass


class LinkVersionError(LinkError):
    pass


def proto_compatible(peer_proto, peer_min_proto=None):
    if peer_min_proto is None:
        peer_min_proto = peer_proto
    return max(MIN_PROTO, peer_min_proto) <= min(PROTO, peer_proto)


def _is_version_refusal(body):
    return body.decode("utf-8", "replace").startswith("version mismatch")


def pack_msg(t, body=b""):
    return struct.pack(">BI", t, len(body)) + body


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except TimeoutError:
            raise
        if not chunk:
            raise LinkError("connection closed")
        buf += chunk
    return bytes(buf)


def recv_msg(sock, limit=MAX_MSG):
    hdr = _recv_exact(sock, 5)
    t, n = struct.unpack(">BI", hdr)
    if n > limit:
        raise LinkError("message too large (%d bytes)" % n)
    return t, _recv_exact(sock, n) if n else b""


class MsgReader:
    def __init__(self, sock, wait_s=1.0):
        self.sock = sock
        self.wait_s = wait_s
        self.buf = bytearray()

    def read(self, limit=MAX_MSG):
        while True:
            if len(self.buf) >= 5:
                t, n = struct.unpack_from(">BI", self.buf)
                if n > limit:
                    raise LinkError("message too large (%d bytes)" % n)
                if len(self.buf) >= 5 + n:
                    body = bytes(self.buf[5 : 5 + n])
                    del self.buf[: 5 + n]
                    return t, body
            try:
                r, _, _ = select.select([self.sock], [], [], self.wait_s)
                if not r:
                    return None
                chunk = self.sock.recv(1 << 16)
            except TimeoutError:
                return None
            if not chunk:
                raise LinkError("connection closed")
            self.buf += chunk


def make_hello(name, nonce, ver=None):
    d = {
        "magic": "MHFU-LINK",
        "proto": PROTO,
        "min_proto": MIN_PROTO,
        "game": addrs.GAME_ID.decode(),
        "name": (name or "")[:32],
        "nonce": nonce.hex(),
        "app": APP,
        "ver": str(APP_VERSION if ver is None else ver)[:32],
    }
    return json.dumps(d, sort_keys=True).encode()


def parse_hello(body):
    try:
        d = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise LinkError("not a meter (bad hello)") from None
    if not isinstance(d, dict) or d.get("magic") != "MHFU-LINK":
        raise LinkError("not a meter (bad hello)")
    proto = d.get("proto")
    if not isinstance(proto, int) or isinstance(proto, bool):
        raise LinkError("not a meter (bad hello)")
    min_proto = d.get("min_proto", proto)
    if not isinstance(min_proto, int) or isinstance(min_proto, bool) or not 1 <= min_proto <= proto:
        raise LinkError("not a meter (bad hello)")
    if not proto_compatible(proto, min_proto):
        raise LinkVersionError(
            "version mismatch: the other meter speaks link protocol %d, this one %d; "
            "update both meters to the same release" % (proto, PROTO)
        )
    game = d.get("game")
    if game != addrs.GAME_ID.decode():
        raise LinkError(f"the other meter is for game {game!r}, this one for {addrs.GAME_ID.decode()}")
    name = d.get("name")
    nonce = d.get("nonce")
    if not isinstance(name, str) or not isinstance(nonce, str) or len(nonce) != 32:
        raise LinkError("not a meter (bad hello)")
    try:
        nb = bytes.fromhex(nonce)
    except ValueError:
        raise LinkError("not a meter (bad hello)") from None
    clean = "".join(c for c in name if c.isprintable())[:32].strip()
    return {"name": clean, "nonce": nb}


def _refused(body):
    msg = "refused by the other meter: " + body.decode("utf-8", "replace")[:200]
    raise (LinkVersionError if _is_version_refusal(body) else LinkError)(msg)


def handshake(sock, key, role, name):
    sock.settimeout(HANDSHAKE_S)
    nonce = os.urandom(16)
    hello = make_hello(name, nonce)
    sock.sendall(MAGIC + pack_msg(T_HELLO, hello))
    if _recv_exact(sock, len(MAGIC)) != MAGIC:
        raise LinkError("not a meter (bad magic)")
    t, body = recv_msg(sock, MAX_HELLO)
    if t == T_BYE:
        _refused(body)
    if t != T_HELLO:
        raise LinkError("not a meter (no hello)")
    try:
        peer = parse_hello(body)
    except LinkError as e:
        _bye(sock, str(e))
        raise
    if peer["nonce"] == nonce:
        raise LinkError("connected to itself")
    sock.sendall(pack_msg(T_AUTH, auth_mac(key, role, nonce, peer["nonce"], hello)))
    t, mac = recv_msg(sock, 64)
    if t == T_BYE:
        _refused(mac)
    other = b"A" if role == b"D" else b"D"
    want = auth_mac(key, other, peer["nonce"], nonce, body)
    if t != T_AUTH or not hmac.compare_digest(mac, want):
        _bye(sock, "authentication failed: check that [link] key is the same on both meters")
        raise LinkError("authentication failed: check that [link] key is the same on both meters")
    return peer


def pack_json_z(obj):
    z = zlib.compressobj(6, zlib.DEFLATED, -15)
    return z.compress(json.dumps(obj, separators=(",", ":")).encode()) + z.flush()


def unpack_json_z(body):
    try:
        dz = zlib.decompressobj(-15)
        data = dz.decompress(body, MAX_RECORD_INFLATE)
        if dz.unconsumed_tail:
            return None
        return json.loads(data.decode("utf-8"))
    except (zlib.error, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _bye(sock, reason):
    try:
        sock.sendall(pack_msg(T_BYE, reason.encode("utf-8")[:400]))
    except OSError:
        pass


class _Feed:
    def __init__(self):
        self.q = deque()

    def __iter__(self):
        return self

    def __next__(self):
        if self.q:
            return self.q.popleft()
        raise StopIteration


class PeerMemory(ReplayMemory):
    def __init__(self):
        self.feed = _Feed()
        super().__init__(frames=self.feed, meta={"source": "link"})
        self.sender_ok = True

    def attach(self):
        self.fd = 0 if self.sender_ok else None
        return "ok" if self.sender_ok else "no_emulator"

    def alive(self):
        return self.sender_ok

    def check_game(self):
        b = self.read(addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        if b is None:
            return "ok"
        return super().check_game()


def frame_ok(fr):
    if not (math.isfinite(fr.t) and math.isfinite(fr.wall)):
        return False
    for ev in fr.events:
        k = ev[0]
        if k == "read" or k == "dump":
            addr = ev[1] & 0x3FFFFFFF
            val = ev[3] if k == "read" else ev[2]
            n = ev[2] if k == "read" else len(val)
            if not (0 < n <= MAX_EVENT_N and addr >= RAM_LO and addr + n <= RAM_HI):
                return False
    return True


class PeerPipeline:
    def __init__(self):
        self.mem = PeerMemory()
        self.poller = Poller(mem=self.mem, clock=self.mem.clock, wall_clock=self.mem.wall_clock)

    def push(self, fr):
        ok = self.mem.sender_ok
        for ev in fr.events:
            k = ev[0]
            if k == "attach":
                ok = ev[1] == "ok"
            elif k == "alive":
                ok = ok and ev[1]
            elif k == "close":
                ok = False
            elif k == "read" and ev[3] is not None:
                ok = True
        self.mem.sender_ok = ok
        self.mem.feed.q.append(fr)
        return self.poller.poll()

    @property
    def pages(self):
        return len(self.mem.image.pages)


class Conn:
    def __init__(self, link, sock, role, peer, addr):
        self.link = link
        self.sock = sock
        self.role = role
        self.peer_name = peer["name"]
        self.addr = addr
        self.outq = deque()
        self.ctrlq = deque(maxlen=CTRL_MAX)
        self.gap = False
        self.closed = threading.Event()
        self.reason = None
        self.t_up = time.monotonic()
        self.last_rx = time.monotonic()
        self.tx = self.rx = 0
        self.frames_in = self.frames_out = self.dropped = 0
        self.rtt = None
        self._wake = threading.Event()

    def start(self):
        self.sock.settimeout(None)
        threading.Thread(target=self._reader, name="mhfu-link-rx", daemon=True).start()
        threading.Thread(target=self._writer, name="mhfu-link-tx", daemon=True).start()

    def push(self, fr):
        if self.closed.is_set():
            return
        if len(self.outq) >= OUT_MAX_FRAMES:
            self.dropped += len(self.outq)
            self.outq.clear()
            self.gap = True
        self.outq.append(fr)

    def send_ctrl(self, t, body):
        if not self.closed.is_set() and len(body) <= MAX_MSG:
            self.ctrlq.append((t, body))
            self._wake.set()

    def close(self, reason, tell=False):
        if self.closed.is_set():
            return
        self.reason = reason
        self.closed.set()
        self._wake.set()
        if tell:
            _bye(self.sock, reason)
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.link._conn_closed(self, reason)

    def _send(self, data):
        self.sock.sendall(data)
        self.tx += len(data)

    def _writer(self):
        enc = FrameEncoder()
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        last_ping = 0.0
        try:
            while not self.closed.is_set():
                self._wake.wait(self.link.flush_s)
                if not self.closed.is_set():
                    self._wake.clear()
                now = time.monotonic()
                out = bytearray()
                while self.ctrlq:
                    try:
                        t, body = self.ctrlq.popleft()
                    except IndexError:
                        break
                    out += pack_msg(t, body)
                if self.gap:
                    self.gap = False
                    out += pack_msg(T_GAP)
                raw = bytearray()
                n = 0
                while self.outq and len(raw) < (MAX_MSG * 4):
                    try:
                        fr = self.outq.popleft()
                    except IndexError:
                        break
                    raw += enc.encode(fr)
                    n += 1
                if raw:
                    chunk = z.compress(bytes(raw)) + z.flush(zlib.Z_SYNC_FLUSH)
                    if len(chunk) > MAX_MSG:
                        raise LinkError("chunk too large")
                    out += pack_msg(T_DATA, chunk)
                    self.frames_out += n
                if now - last_ping >= PING_S:
                    last_ping = now
                    out += pack_msg(T_PING, struct.pack(">d", now))
                    nm = self.link._name()
                    if nm != self.link._sent_name:
                        self.link._sent_name = nm
                        out += pack_msg(T_INFO, json.dumps({"name": nm[:32]}).encode())
                if out:
                    self._send(bytes(out))
        except (OSError, LinkError) as e:
            self.close(f"send failed: {e}")
        except Exception as e:
            self.close(f"sender error: {e!r}")

    def _reader(self):
        dz = zlib.decompressobj(-15)
        sd = StreamDecoder()
        pipe = PeerPipeline()
        link = self.link
        rd = MsgReader(self.sock)
        try:
            while not self.closed.is_set():
                m = rd.read()
                if m is None:
                    if time.monotonic() - self.last_rx > TIMEOUT_S:
                        raise LinkError("no data from the other meter for %d s" % TIMEOUT_S)
                    continue
                t, body = m
                self.last_rx = time.monotonic()
                self.rx += 5 + len(body)
                if t == T_DATA:
                    data = dz.decompress(body, MAX_INFLATE)
                    if dz.unconsumed_tail:
                        raise LinkError("data chunk inflates beyond %d bytes" % MAX_INFLATE)
                    frames = sd.feed(data)
                    if sd.pending > MAX_PENDING:
                        raise LinkError("frame larger than %d bytes" % MAX_PENDING)
                    for fr in frames:
                        if not frame_ok(fr):
                            raise LinkError("frame outside the limits")
                        self.frames_in += 1
                        s = pipe.push(fr)
                        if pipe.pages > MAX_PAGES:
                            _log("peer RAM image over %d pages; restarting the peer pipeline" % MAX_PAGES)
                            pipe = PeerPipeline()
                        link._peer_sample(self, s, pipe.poller.status)
                elif t == T_PING:
                    self._send(pack_msg(T_PONG, body[:8]))
                elif t == T_PONG and len(body) == 8:
                    self.rtt = time.monotonic() - struct.unpack(">d", body)[0]
                elif t == T_GAP:
                    link._peer_gap(self)
                elif t == T_INFO:
                    try:
                        d = json.loads(body.decode("utf-8"))
                        nm = d.get("name") if isinstance(d, dict) else None
                        if isinstance(nm, str):
                            self.peer_name = "".join(c for c in nm if c.isprintable())[:32].strip()
                    except (UnicodeDecodeError, ValueError):
                        pass
                elif t in (T_RECORD, T_WANT):
                    d = unpack_json_z(body)
                    if isinstance(d, dict):
                        link._peer_ctrl(self, "record" if t == T_RECORD else "want", d)
                elif t == T_BYE:
                    raise LinkError("closed by the other meter: " + body.decode("utf-8", "replace")[:200])
        except StreamError as e:
            self.close(f"corrupt data from the other meter ({e})", tell=True)
        except zlib.error as e:
            self.close(f"corrupt data from the other meter ({e})", tell=True)
        except LinkError as e:
            self.close(str(e))
        except OSError as e:
            self.close(f"connection lost: {e}")
        except Exception as e:
            self.close(f"receiver error: {e!r}", tell=True)


class LinkSink:
    def __init__(self, link):
        self.link = link
        self.rec = None

    def write_frame(self, fr):
        c = self.link._conn
        if c is not None:
            c.push(fr)

    def close(self, summary=None):
        pass


class Link:
    def __init__(self, lc, name_fn=None, log=_log, clock=time.monotonic):
        self.lc = lc
        self.key = key_bytes(lc.key)
        self.name_fn = name_fn
        self.log = log
        self.clock = clock
        self.sink = LinkSink(self)
        self._conn = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._srv = None
        self._threads = []
        self.peer_q = deque(maxlen=PEER_MAX_SAMPLES)
        self.ctrl_q = deque(maxlen=CTRL_MAX)
        self.gen = 0
        self.state = "off"
        self.error = ""
        self.peer_name = ""
        self.peer_addr = None
        self.connects = 0
        self._sent_name = ""
        self._rx_hist = deque(maxlen=20)
        self.listening = False
        self.bound_port = None
        self.flush_s = FLUSH_S
        self._hs_slots = threading.BoundedSemaphore(4)

    def start(self):
        if self.lc.listen:
            t = threading.Thread(target=self._listen_loop, name="mhfu-link-listen", daemon=True)
            t.start()
            self._threads.append(t)
        if self.lc.peer_addr():
            t = threading.Thread(target=self._dial_loop, name="mhfu-link-dial", daemon=True)
            t.start()
            self._threads.append(t)
        self.state = "waiting"

    def stop(self):
        self._stop.set()
        srv, self._srv = self._srv, None
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        c = self._conn
        if c is not None:
            c.close("meter closing", tell=True)
        for t in self._threads:
            t.join(timeout=2)
        self.state = "off"

    def connected(self):
        c = self._conn
        return c is not None and not c.closed.is_set()

    update_needed = False
    _mismatch_logged = None

    def status(self):
        c = self._conn
        up = c is not None and not c.closed.is_set()
        st = {
            "state": "on" if up else ("waiting" if not self._stop.is_set() and self._threads else "off"),
            "peer": (c.peer_name if up else self.peer_name) or None,
            "addr": ("%s:%d" % c.addr[:2]) if up and c.addr else None,
            "error": self.error or None,
            "listening": self.listening,
            "update_needed": bool(self.update_needed),
        }
        if up:
            st.update(
                rx=c.rx,
                tx=c.tx,
                frames_in=c.frames_in,
                frames_out=c.frames_out,
                dropped=c.dropped,
                rtt_ms=round(c.rtt * 1000) if c.rtt is not None else None,
                up_s=round(time.monotonic() - c.t_up, 1),
            )
        return st

    def drain(self):
        q = self.peer_q
        out = []
        while q:
            try:
                out.append(q.popleft())
            except IndexError:
                break
        return out

    def drain_ctrl(self):
        out = []
        while self.ctrl_q:
            try:
                out.append(self.ctrl_q.popleft())
            except IndexError:
                break
        return out

    def send_record(self, rec, wall):
        return self._send_ctrl(T_RECORD, {"wall": wall, "record": rec})

    def send_want(self, keys, wall):
        return self._send_ctrl(T_WANT, {"wall": wall, "keys": keys})

    def _send_ctrl(self, t, obj):
        c = self._conn
        if c is None or c.closed.is_set():
            return False
        try:
            body = pack_json_z(obj)
        except (TypeError, ValueError):
            return False
        if len(body) > MAX_MSG:
            return False
        c.send_ctrl(t, body)
        return True

    def _peer_ctrl(self, conn, kind, d):
        if conn is self._conn:
            self.ctrl_q.append((kind, d))

    def _name(self):
        if self.lc.name:
            return self.lc.name
        try:
            return (self.name_fn() if self.name_fn else "") or ""
        except Exception:
            return ""

    def _peer_sample(self, conn, s, status):
        if conn is self._conn:
            self.peer_q.append((self.gen, s, status))

    def _peer_gap(self, conn):
        if conn is self._conn:
            self.gen += 1

    def _conn_closed(self, conn, reason):
        with self._lock:
            if self._conn is conn:
                self._conn = None
                self.gen += 1
                self.error = reason
                self.log("disconnected from {}: {}".format(conn.peer_name or "the other meter", reason))

    def _activate(self, sock, role, peer, addr):
        conn = Conn(self, sock, role, peer, addr)
        with self._lock:
            old = self._conn
            self._conn = conn
            self.gen += 1
            self.peer_name = peer["name"]
            self.peer_addr = addr
            self.error = ""
            self.update_needed = False
            self._mismatch_logged = None
            self.connects += 1
        if old is not None:
            old.close("replaced by a new connection")
        rec = self.sink.rec
        if rec is not None:
            rec._next_dump = 0.0
        self._sent_name = self._name()
        self.log(
            "connected to %s (%s:%d, %s)"
            % (peer["name"] or "the other meter", addr[0], addr[1], "they dialed" if role == b"A" else "we dialed")
        )
        conn.start()
        return conn

    def _try_handshake(self, sock, role, addr):
        try:
            peer = handshake(sock, self.key, role, self._name())
        except (LinkError, OSError) as e:
            msg = str(e) if isinstance(e, LinkError) else f"handshake failed: {e}"
            if isinstance(e, LinkVersionError):
                self.update_needed = True
                if msg != self._mismatch_logged:
                    self._mismatch_logged = msg
                    self.log("%s:%d: %s" % (addr[0], addr[1], msg))
            elif not msg.startswith("not a meter"):
                self.log("%s:%d: %s" % (addr[0], addr[1], msg))
            self.error = msg
            try:
                sock.close()
            except OSError:
                pass
            return None
        return self._activate(sock, role, peer, addr)

    def _accepted(self, sock, addr):
        try:
            self._try_handshake(sock, b"A", addr)
        finally:
            self._hs_slots.release()

    def _listen_loop(self):
        backoff = 0
        while not self._stop.is_set():
            try:
                srv = socket.create_server(
                    (self.lc.bind, self.lc.port),
                    reuse_port=False,
                    family=socket.AF_INET6 if ":" in self.lc.bind else socket.AF_INET,
                )
            except OSError as e:
                self.error = "cannot listen on port %d: %s" % (self.lc.port, e)
                self.log(self.error)
                self._stop.wait(BACKOFF_S[min(backoff, len(BACKOFF_S) - 1)])
                backoff += 1
                continue
            self._srv = srv
            self.bound_port = srv.getsockname()[1]
            self.listening = True
            self.log("listening on TCP port %d" % self.bound_port)
            srv.settimeout(1.0)
            try:
                while not self._stop.is_set():
                    try:
                        sock, addr = srv.accept()
                    except TimeoutError:
                        continue
                    if not self._hs_slots.acquire(blocking=False):
                        sock.close()
                        continue
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    threading.Thread(target=self._accepted, args=(sock, addr), name="mhfu-link-hs", daemon=True).start()
            except OSError as e:
                if not self._stop.is_set():
                    self.log(f"listener error: {e}")
            finally:
                self.listening = False
                try:
                    srv.close()
                except OSError:
                    pass

    def _dial_loop(self):
        host, port = self.lc.peer_addr()
        fails = 0
        while not self._stop.is_set():
            c = self._conn
            if c is not None and not c.closed.is_set():
                self._stop.wait(0.5)
                continue
            try:
                sock = socket.create_connection((host, port), timeout=HANDSHAKE_S)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                addr = sock.getpeername()
            except OSError as e:
                self.error = "cannot reach %s:%d: %s" % (host, port, e)
                if fails == 0 or fails % 10 == 0:
                    self.log(self.error)
                conn = None
            else:
                conn = self._try_handshake(sock, b"D", addr)
            if conn is not None:
                fails = 0
                conn.closed.wait()
                if self._stop.is_set():
                    break
            else:
                fails += 1
            delay = BACKOFF_S[min(max(fails - 1, 0), len(BACKOFF_S) - 1)]
            self._stop.wait(delay * (0.8 + 0.4 * random.random()))


def wrap_poller(link, mem, dump_every_s=1.0, time_fn=time.monotonic, wall_fn=time.time):
    from .ramrec import RecordingMemory

    rec = RecordingMemory(mem, link.sink, dump_every_s=dump_every_s, time_fn=time_fn, wall_fn=wall_fn)
    link.sink.rec = rec
    return Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)


def make_engine(cfg, mem=None, log=_log):
    from .engine import Engine
    from .mem import make_memory

    lc = cfg.link
    if not (lc.listen or lc.peer):
        return Engine(cfg)
    if not lc.enabled:
        log("disabled: " + (lc.problem() or "[link] enabled = false"))
        return Engine(cfg)
    link = Link(lc, log=log)
    eng = Engine(cfg, poller=wrap_poller(link, mem or make_memory()), link=link)
    link.name_fn = eng.local_name
    return eng
