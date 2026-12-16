from __future__ import annotations

import contextlib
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
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NoReturn

from mhfu_meter import addrs
from mhfu_meter import version as _ver
from mhfu_meter.engine import Poller
from mhfu_meter.mem_replay import ReplayMemory
from mhfu_meter.ramrec import Event, Frame, FrameEncoder, StreamDecoder, StreamError

if TYPE_CHECKING:
    from mhfu_meter.config import Config, LinkConfig
    from mhfu_meter.engine import Engine
    from mhfu_meter.model import Sample
    from mhfu_meter.ramrec import RecordingMemory

PeerInfo = dict[str, Any]
PeerSample = tuple[int, "Sample | None", str]
CtrlItem = tuple[str, dict[str, Any]]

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
RAM_LO, RAM_HI = addrs.RAM_BASE, addrs.RAM_BASE + 0x4000000
SEND_RAM_HI = addrs.RAM_BASE + 0x2000000


def _log(msg: str) -> None:
    print("mhfu-meter link: " + msg, file=sys.stderr, flush=True)


def key_bytes(passphrase: str) -> bytes:
    return hashlib.sha256(passphrase.encode("utf-8")).digest()


def auth_mac(key: bytes, role: bytes, own_nonce: bytes, peer_nonce: bytes, own_hello: bytes) -> bytes:
    msg = b"mhfu-link-auth|" + role + b"|" + own_nonce + b"|" + peer_nonce + b"|" + own_hello
    return hmac.new(key, msg, hashlib.sha256).digest()


class LinkError(Exception):
    pass


class LinkVersionError(LinkError):
    pass


def proto_compatible(peer_proto: int, peer_min_proto: int | None = None) -> bool:
    if peer_min_proto is None:
        peer_min_proto = peer_proto
    return max(MIN_PROTO, peer_min_proto) <= min(PROTO, peer_proto)


def _is_version_refusal(body: bytes) -> bool:
    return body.decode("utf-8", "replace").startswith("version mismatch")


def pack_msg(t: int, body: bytes = b"") -> bytes:
    return struct.pack(">BI", t, len(body)) + body


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise LinkError("connection closed")
        buf += chunk
    return bytes(buf)


def recv_msg(sock: socket.socket, limit: int = MAX_MSG) -> tuple[int, bytes]:
    hdr = _recv_exact(sock, 5)
    t, n = struct.unpack(">BI", hdr)
    if n > limit:
        raise LinkError(f"message too large ({n} bytes)")
    return t, _recv_exact(sock, n) if n else b""


class MsgReader:
    def __init__(self, sock: socket.socket, wait_s: float = 1.0) -> None:
        self.sock = sock
        self.wait_s = wait_s
        self.buf = bytearray()

    def read(self, limit: int = MAX_MSG) -> tuple[int, bytes] | None:
        while True:
            if len(self.buf) >= 5:
                t, n = struct.unpack_from(">BI", self.buf)
                if n > limit:
                    raise LinkError(f"message too large ({n} bytes)")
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


def make_hello(name: str | None, nonce: bytes, ver: object = None) -> bytes:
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


def parse_hello(body: bytes) -> PeerInfo:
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
            f"version mismatch: the other meter speaks link protocol {proto}, this one {PROTO}; "
            "update both meters to the same release"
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


def _refused(body: bytes) -> NoReturn:
    msg = "refused by the other meter: " + body.decode("utf-8", "replace")[:200]
    raise (LinkVersionError if _is_version_refusal(body) else LinkError)(msg)


def handshake(sock: socket.socket, key: bytes, role: bytes, name: str | None) -> PeerInfo:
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


def pack_json_z(obj: object) -> bytes:
    z = zlib.compressobj(6, zlib.DEFLATED, -15)
    return z.compress(json.dumps(obj, separators=(",", ":")).encode()) + z.flush()


def unpack_json_z(body: bytes) -> Any:
    try:
        dz = zlib.decompressobj(-15)
        data = dz.decompress(body, MAX_RECORD_INFLATE)
        if dz.unconsumed_tail:
            return None
        return json.loads(data.decode("utf-8"))
    except (zlib.error, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _bye(sock: socket.socket, reason: str) -> None:
    with contextlib.suppress(OSError):
        sock.sendall(pack_msg(T_BYE, reason.encode("utf-8")[:400]))


class _Feed:
    def __init__(self) -> None:
        self.q: deque[Frame] = deque()

    def __iter__(self) -> _Feed:
        return self

    def __next__(self) -> Frame:
        if self.q:
            return self.q.popleft()
        raise StopIteration


class PeerMemory(ReplayMemory):
    def __init__(self) -> None:
        self.feed = _Feed()
        super().__init__(frames=self.feed, meta={"source": "link"})
        self.sender_ok = True

    def attach(self) -> str:
        self.fd = 0 if self.sender_ok else None
        return "ok" if self.sender_ok else "no_emulator"

    def alive(self) -> bool:
        return self.sender_ok

    def check_game(self) -> str:
        b = self.read(addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        if b is None:
            return "ok"
        return super().check_game()


def frame_ok(fr: Frame) -> bool:
    if not (math.isfinite(fr.t) and math.isfinite(fr.wall)):
        return False
    for ev in fr.events:
        if ev[0] == "read":
            n = ev[2]
        elif ev[0] == "dump":
            n = len(ev[2])
        else:
            continue
        if n > MAX_EVENT_N:
            return False
    return True


def _event_in_ram(ev: Event, hi: int, any_miss: bool) -> bool:
    if ev[0] == "read":
        n = ev[2]
        if n <= 0 or n > MAX_EVENT_N:
            return False
        if ev[3] is None and any_miss:
            return True
    elif ev[0] == "dump":
        n = len(ev[2])
        if n <= 0 or n > MAX_EVENT_N:
            return False
    else:
        return True
    addr = ev[1] & 0x3FFFFFFF
    return addr >= RAM_LO and addr + n <= hi


def sanitize_frame(fr: Frame, send: bool = False) -> Frame:
    hi, any_miss = (SEND_RAM_HI, False) if send else (RAM_HI, True)
    if all(_event_in_ram(ev, hi, any_miss) for ev in fr.events):
        return fr
    return Frame(fr.t, fr.wall, [ev for ev in fr.events if _event_in_ram(ev, hi, any_miss)], fr.attach_fd)


class PeerPipeline:
    def __init__(self) -> None:
        self.mem = PeerMemory()
        self.poller = Poller(mem=self.mem, clock=self.mem.clock, wall_clock=self.mem.wall_clock)

    def push(self, fr: Frame) -> Sample | None:
        ok = self.mem.sender_ok
        for ev in fr.events:
            if ev[0] == "attach":
                ok = ev[1] == "ok"
            elif ev[0] == "alive":
                ok = ok and ev[1]
            elif ev[0] == "close":
                ok = False
            elif ev[0] == "read" and ev[3] is not None:
                ok = True
        self.mem.sender_ok = ok
        self.mem.feed.q.append(fr)
        return self.poller.poll()

    @property
    def pages(self) -> int:
        return len(self.mem.image.pages)


class Conn:
    def __init__(self, link: Link, sock: socket.socket, role: bytes, peer: PeerInfo, addr: tuple[Any, ...]) -> None:
        self.link = link
        self.sock = sock
        self.role = role
        self.peer_name = peer["name"]
        self.addr = addr
        self.outq: deque[Frame] = deque()
        self.ctrlq: deque[tuple[int, bytes]] = deque(maxlen=CTRL_MAX)
        self.gap = False
        self.closed = threading.Event()
        self.t_up = time.monotonic()
        self.last_rx = time.monotonic()
        self.tx = self.rx = 0
        self.frames_in = self.frames_out = self.dropped = 0
        self.rtt: float | None = None
        self._wake = threading.Event()

    def start(self) -> None:
        self.sock.settimeout(None)
        threading.Thread(target=self._reader, name="mhfu-link-rx", daemon=True).start()
        threading.Thread(target=self._writer, name="mhfu-link-tx", daemon=True).start()

    def push(self, fr: Frame) -> None:
        if self.closed.is_set():
            return
        if len(self.outq) >= OUT_MAX_FRAMES:
            self.dropped += len(self.outq)
            self.outq.clear()
            self.gap = True
        self.outq.append(sanitize_frame(fr, send=True))

    def send_ctrl(self, t: int, body: bytes) -> None:
        if not self.closed.is_set() and len(body) <= MAX_MSG:
            self.ctrlq.append((t, body))
            self._wake.set()

    def close(self, reason: str, tell: bool = False) -> None:
        if self.closed.is_set():
            return
        self.closed.set()
        self._wake.set()
        if tell:
            _bye(self.sock, reason)
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self.sock.close()
        self.link._conn_closed(self, reason)

    def _send(self, data: bytes) -> None:
        self.sock.sendall(data)
        self.tx += len(data)

    def _writer(self) -> None:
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

    def _reader(self) -> None:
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
                        raise LinkError(f"no data from the other meter for {TIMEOUT_S:.0f} s")
                    continue
                t, body = m
                self.last_rx = time.monotonic()
                self.rx += 5 + len(body)
                if t == T_DATA:
                    data = dz.decompress(body, MAX_INFLATE)
                    if dz.unconsumed_tail:
                        raise LinkError(f"data chunk inflates beyond {MAX_INFLATE} bytes")
                    frames = sd.feed(data)
                    if sd.pending > MAX_PENDING:
                        raise LinkError(f"frame larger than {MAX_PENDING} bytes")
                    for fr in frames:
                        if not frame_ok(fr):
                            raise LinkError("frame outside the limits")
                        fr = sanitize_frame(fr)
                        self.frames_in += 1
                        s = pipe.push(fr)
                        if pipe.pages > MAX_PAGES:
                            _log(f"peer RAM image over {MAX_PAGES} pages; restarting the peer pipeline")
                            pipe = PeerPipeline()
                        link._peer_sample(self, s, pipe.poller.status)
                elif t == T_PING:
                    self._send(pack_msg(T_PONG, body[:8]))
                elif t == T_PONG and len(body) == 8:
                    self.rtt = time.monotonic() - struct.unpack(">d", body)[0]
                elif t == T_GAP:
                    link._peer_gap(self)
                elif t == T_INFO:
                    with contextlib.suppress(UnicodeDecodeError, ValueError):
                        d = json.loads(body.decode("utf-8"))
                        nm = d.get("name") if isinstance(d, dict) else None
                        if isinstance(nm, str):
                            self.peer_name = "".join(c for c in nm if c.isprintable())[:32].strip()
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
    def __init__(self, link: Link) -> None:
        self.link = link
        self.rec: RecordingMemory | None = None

    def write_frame(self, fr: Frame) -> None:
        c = self.link._conn
        if c is not None:
            c.push(fr)

    def close(self, summary: object = None) -> None:
        pass


class Link:
    def __init__(
        self,
        lc: LinkConfig,
        name_fn: Callable[[], str | None] | None = None,
        log: Callable[[str], None] = _log,
    ) -> None:
        self.lc = lc
        self.key = key_bytes(lc.key)
        self.name_fn = name_fn
        self.log = log
        self.sink = LinkSink(self)
        self._conn: Conn | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._srv: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self.peer_q: deque[PeerSample] = deque(maxlen=PEER_MAX_SAMPLES)
        self.ctrl_q: deque[CtrlItem] = deque(maxlen=CTRL_MAX)
        self.gen = 0
        self.state = "off"
        self.error = ""
        self.peer_name = ""
        self.peer_addr: tuple[Any, ...] | None = None
        self.connects = 0
        self._sent_name = ""
        self.listening = False
        self.bound_port: int | None = None
        self.flush_s = FLUSH_S
        self._hs_slots = threading.BoundedSemaphore(4)

    def start(self) -> None:
        if self.lc.listen:
            t = threading.Thread(target=self._listen_loop, name="mhfu-link-listen", daemon=True)
            t.start()
            self._threads.append(t)
        if self.lc.peer_addr():
            t = threading.Thread(target=self._dial_loop, name="mhfu-link-dial", daemon=True)
            t.start()
            self._threads.append(t)
        self.state = "waiting"

    def stop(self) -> None:
        self._stop.set()
        srv, self._srv = self._srv, None
        if srv is not None:
            with contextlib.suppress(OSError):
                srv.close()
        c = self._conn
        if c is not None:
            c.close("meter closing", tell=True)
        for t in self._threads:
            t.join(timeout=2)
        self.state = "off"

    def connected(self) -> bool:
        c = self._conn
        return c is not None and not c.closed.is_set()

    update_needed = False
    _mismatch_logged: str | None = None

    def status(self) -> dict[str, Any]:
        conn = self._conn
        c = conn if conn is not None and not conn.closed.is_set() else None
        up = c is not None
        st: dict[str, Any] = {
            "state": "on" if up else ("waiting" if not self._stop.is_set() and self._threads else "off"),
            "peer": (c.peer_name if c is not None else self.peer_name) or None,
            "addr": f"{c.addr[0]}:{c.addr[1]}" if c is not None and c.addr else None,
            "error": self.error or None,
            "listening": self.listening,
            "update_needed": bool(self.update_needed),
        }
        if c is not None:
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

    def drain(self) -> list[PeerSample]:
        q = self.peer_q
        out: list[PeerSample] = []
        while q:
            try:
                out.append(q.popleft())
            except IndexError:
                break
        return out

    def drain_ctrl(self) -> list[CtrlItem]:
        out: list[CtrlItem] = []
        while self.ctrl_q:
            try:
                out.append(self.ctrl_q.popleft())
            except IndexError:
                break
        return out

    def send_record(self, rec: dict[str, Any], wall: float) -> bool:
        return self._send_ctrl(T_RECORD, {"wall": wall, "record": rec})

    def send_want(self, keys: list[Any], wall: float) -> bool:
        return self._send_ctrl(T_WANT, {"wall": wall, "keys": keys})

    def _send_ctrl(self, t: int, obj: dict[str, Any]) -> bool:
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

    def _peer_ctrl(self, conn: Conn, kind: str, d: dict[str, Any]) -> None:
        if conn is self._conn:
            self.ctrl_q.append((kind, d))

    def _name(self) -> str:
        if self.lc.name:
            return self.lc.name
        try:
            return (self.name_fn() if self.name_fn else "") or ""
        except Exception:
            return ""

    def _peer_sample(self, conn: Conn, s: Sample | None, status: str) -> None:
        if conn is self._conn:
            self.peer_q.append((self.gen, s, status))

    def _peer_gap(self, conn: Conn) -> None:
        if conn is self._conn:
            self.gen += 1

    def _conn_closed(self, conn: Conn, reason: str) -> None:
        with self._lock:
            if self._conn is conn:
                self._conn = None
                self.gen += 1
                self.error = reason
                self.log(f"disconnected from {conn.peer_name or 'the other meter'}: {reason}")

    def _activate(self, sock: socket.socket, role: bytes, peer: PeerInfo, addr: tuple[Any, ...]) -> Conn:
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
        direction = "they dialed" if role == b"A" else "we dialed"
        self.log(f"connected to {peer['name'] or 'the other meter'} ({addr[0]}:{addr[1]}, {direction})")
        conn.start()
        return conn

    def _try_handshake(self, sock: socket.socket, role: bytes, addr: tuple[Any, ...]) -> Conn | None:
        try:
            peer = handshake(sock, self.key, role, self._name())
        except (LinkError, OSError) as e:
            msg = str(e) if isinstance(e, LinkError) else f"handshake failed: {e}"
            if isinstance(e, LinkVersionError):
                self.update_needed = True
                if msg != self._mismatch_logged:
                    self._mismatch_logged = msg
                    self.log(f"{addr[0]}:{addr[1]}: {msg}")
            elif not msg.startswith("not a meter"):
                self.log(f"{addr[0]}:{addr[1]}: {msg}")
            self.error = msg
            with contextlib.suppress(OSError):
                sock.close()
            return None
        return self._activate(sock, role, peer, addr)

    def _accepted(self, sock: socket.socket, addr: tuple[Any, ...]) -> None:
        try:
            self._try_handshake(sock, b"A", addr)
        finally:
            self._hs_slots.release()

    def _listen_loop(self) -> None:
        backoff = 0
        while not self._stop.is_set():
            try:
                srv = socket.create_server(
                    (self.lc.bind, self.lc.port),
                    reuse_port=False,
                    family=socket.AF_INET6 if ":" in self.lc.bind else socket.AF_INET,
                )
            except OSError as e:
                self.error = f"cannot listen on port {self.lc.port}: {e}"
                self.log(self.error)
                self._stop.wait(BACKOFF_S[min(backoff, len(BACKOFF_S) - 1)])
                backoff += 1
                continue
            self._srv = srv
            self.bound_port = srv.getsockname()[1]
            self.listening = True
            self.log(f"listening on TCP port {self.bound_port}")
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
                with contextlib.suppress(OSError):
                    srv.close()

    def _dial_loop(self) -> None:
        peer = self.lc.peer_addr()
        assert peer is not None
        host, port = peer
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
                self.error = f"cannot reach {host}:{port}: {e}"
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


def wrap_poller(
    link: Link,
    mem: Any,
    dump_every_s: float = 1.0,
    time_fn: Callable[[], float] = time.monotonic,
    wall_fn: Callable[[], float] = time.time,
) -> Poller:
    from mhfu_meter.ramrec import RecordingMemory

    rec = RecordingMemory(mem, link.sink, dump_every_s=dump_every_s, time_fn=time_fn, wall_fn=wall_fn)
    link.sink.rec = rec
    return Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)


def make_engine(cfg: Config, mem: Any = None, log: Callable[[str], None] = _log) -> Engine:
    from mhfu_meter.engine import Engine
    from mhfu_meter.mem import make_memory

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
