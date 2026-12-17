from __future__ import annotations

import contextlib
import hashlib
import hmac
import itertools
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

from . import addrs
from . import version as _ver
from .engine import SLOW_EVERY, TABLE_EVERY, Poller
from .mem_replay import ReplayMemory
from .ramrec import Event, Frame, FrameEncoder, StreamDecoder, StreamError

if TYPE_CHECKING:
    from .config import Config, LinkConfig
    from .engine import Engine
    from .model import Sample
    from .ramrec import RecordingMemory

PeerInfo = dict[str, Any]
PeerSample = tuple[str, int, "Sample | None", str]
CtrlItem = tuple[str, dict[str, Any]]

MAGIC = b"MHFULINK"
PROTO = 3
MIN_PROTO = 1
KDF_PROTO = 3
KDF_SALT = b"mhfu-meter link key, protocol 3"
SCRYPT_N = 1 << 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 << 20
APP_VERSION = _ver.TAG
APP = "mhfu-meter"

(
    T_HELLO,
    T_AUTH,
    T_DATA,
    T_GAP,
    T_PING,
    T_PONG,
    T_BYE,
    T_INFO,
    T_RECORD,
    T_WANT,
    T_RDATA,
    T_RGAP,
    T_PEERS,
    T_RRECORD,
    T_RWANT,
) = range(1, 16)

MAX_HELLO = 4096
MAX_MSG = 1 << 20
MAX_INFLATE = 16 << 20
MAX_PENDING = 4 << 20
MAX_EVENT_N = 0x10000
MAX_PAGES = 2048
OUT_MAX_FRAMES = 2500
PEER_MAX_SAMPLES = 2500
MAX_SLOT = 255
MAX_ROSTER = 64
RELAY_HOLD_S = 30.0
ID_MAX = 32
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


def derive_key(passphrase: str) -> bytes:
    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=KDF_SALT,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=32,
    )


def legacy_key(passphrase: str) -> bytes:
    return hashlib.sha256(passphrase.encode("utf-8")).digest()


class LinkKeys:
    def __init__(self, passphrase: str) -> None:
        self._passphrase = passphrase
        self._lock = threading.Lock()
        self._keys: dict[bool, bytes] = {}

    def for_proto(self, proto: int) -> bytes:
        modern = proto >= KDF_PROTO
        with self._lock:
            key = self._keys.get(modern)
            if key is None:
                key = self._keys[modern] = (derive_key if modern else legacy_key)(self._passphrase)
            return key


def auth_mac(key: bytes, role: bytes, own_nonce: bytes, peer_nonce: bytes, own_hello: bytes) -> bytes:
    msg = b"mhfu-link-auth|" + role + b"|" + own_nonce + b"|" + peer_nonce + b"|" + own_hello
    return hmac.new(key, msg, hashlib.sha256).digest()


class LinkError(Exception):
    pass


class LinkVersionError(LinkError):
    pass


class LinkLegacyRefused(LinkVersionError):
    def __init__(self, peer_proto: int) -> None:
        super().__init__(legacy_notice(peer_proto))
        self.bye = legacy_refusal(peer_proto)


class LinkProtocolError(LinkError):
    pass


class LinkFull(LinkError):
    pass


def full_message(n: int) -> str:
    return f"link full: the other meter already has {n} {'partner' if n == 1 else 'partners'}"


def proto_compatible(peer_proto: int, peer_min_proto: int | None = None, min_proto: int = MIN_PROTO) -> bool:
    if peer_min_proto is None:
        peer_min_proto = peer_proto
    return max(min_proto, peer_min_proto) <= min(PROTO, peer_proto)


def own_min_proto(allow_legacy: bool) -> int:
    return MIN_PROTO if allow_legacy else KDF_PROTO


def legacy_notice(peer_proto: int) -> str:
    return f"partner runs an old version (link protocol {peer_proto}): update it, or set allow_legacy = true"


def legacy_refusal(peer_proto: int) -> str:
    return (
        f"version mismatch: partner runs an old version (link protocol {peer_proto}): "
        "update it, or set allow_legacy = true on the newer meter"
    )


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


def make_hello(
    name: str | None, nonce: bytes, ver: object = None, mid: str | None = None, min_proto: int = MIN_PROTO
) -> bytes:
    d = {
        "magic": "MHFU-LINK",
        "proto": PROTO,
        "min_proto": min_proto,
        "game": addrs.GAME_ID.decode(),
        "name": (name or "")[:32],
        "nonce": nonce.hex(),
        "app": APP,
        "ver": str(APP_VERSION if ver is None else ver)[:32],
    }
    if mid is not None:
        d["mid"] = mid
    return json.dumps(d, sort_keys=True).encode()


def parse_hello(body: bytes, own_min: int = MIN_PROTO) -> PeerInfo:
    try:
        d = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise LinkError("not a meter (bad hello)") from None
    if not isinstance(d, dict) or d.get("magic") != "MHFU-LINK":
        raise LinkError("not a meter (bad hello)")
    proto = d.get("proto")
    if not isinstance(proto, int) or isinstance(proto, bool):
        raise LinkError("not a meter (bad hello)")
    min_proto = d.get("min_proto", proto)
    if not isinstance(min_proto, int) or isinstance(min_proto, bool) or not 1 <= min_proto <= proto:
        raise LinkError("not a meter (bad hello)")
    if own_min > MIN_PROTO and proto_compatible(proto, min_proto) and not proto_compatible(proto, min_proto, own_min):
        raise LinkLegacyRefused(proto)
    if not proto_compatible(proto, min_proto, own_min):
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
    mid = d.get("mid")
    if mid is not None:
        if not isinstance(mid, str) or len(mid) != 16:
            raise LinkError("not a meter (bad hello)")
        try:
            bytes.fromhex(mid)
        except ValueError:
            raise LinkError("not a meter (bad hello)") from None
        mid = mid.lower()
    clean = "".join(c for c in name if c.isprintable())[:32].strip()
    return {"name": clean, "nonce": nb, "mid": mid, "proto": min(PROTO, proto)}


def _refused(body: bytes) -> NoReturn:
    msg = "refused by the other meter: " + body.decode("utf-8", "replace")[:200]
    raise (LinkVersionError if _is_version_refusal(body) else LinkError)(msg)


def _refuse(sock: socket.socket, reason: str) -> None:
    _bye(sock, reason)
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_WR)
        sock.settimeout(0.5)
        end = time.monotonic() + 1.0
        while time.monotonic() < end and sock.recv(4096):
            pass


def handshake(
    sock: socket.socket,
    keys: LinkKeys,
    role: bytes,
    name: str | None,
    mid: str | None = None,
    gate: Callable[[PeerInfo], str | None] | None = None,
    allow_legacy: bool = False,
) -> PeerInfo:
    sock.settimeout(HANDSHAKE_S)
    nonce = os.urandom(16)
    own_min = own_min_proto(allow_legacy)
    hello = make_hello(name, nonce, mid=mid, min_proto=own_min)
    sock.sendall(MAGIC + pack_msg(T_HELLO, hello))
    if _recv_exact(sock, len(MAGIC)) != MAGIC:
        raise LinkError("not a meter (bad magic)")
    t, body = recv_msg(sock, MAX_HELLO)
    if t == T_BYE:
        _refused(body)
    if t != T_HELLO:
        raise LinkError("not a meter (no hello)")
    try:
        peer = parse_hello(body, own_min)
    except LinkError as e:
        _bye(sock, e.bye if isinstance(e, LinkLegacyRefused) else str(e))
        raise
    if peer["nonce"] == nonce or (mid is not None and peer["mid"] == mid):
        raise LinkError("connected to itself")
    if gate is not None:
        why = gate(peer)
        if why:
            _refuse(sock, why)
            raise LinkFull(why)
    key = keys.for_proto(peer["proto"])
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


PHASE_POLLS = math.lcm(SLOW_EVERY, TABLE_EVERY)
TABLE_BYTES = 4 * addrs.MONSTER_TABLE_LEN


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
        self._sync_phase(fr)
        return self.poller.poll()

    def _sync_phase(self, fr: Frame) -> None:
        slow = table = False
        for ev in fr.events:
            if ev[0] == "read":
                if ev[1] == addrs.OVERLAY_ADDR and ev[2] == 0x40:
                    slow = True
                elif ev[1] == addrs.MONSTER_TABLE and ev[2] == TABLE_BYTES:
                    table = True
        if slow and table:
            p = self.poller
            p._i -= p._i % PHASE_POLLS

    @property
    def pages(self) -> int:
        return len(self.mem.image.pages)


def parse_peers(body: bytes) -> list[tuple[int, str, str, int]]:
    try:
        d = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise LinkProtocolError("bad partner list from the other meter") from None
    peers = d.get("peers") if isinstance(d, dict) else None
    if not isinstance(peers, list) or len(peers) > MAX_ROSTER:
        raise LinkProtocolError("bad partner list from the other meter")
    out: list[tuple[int, str, str, int]] = []
    seen_slots: set[int] = set()
    seen_ids: set[str] = set()
    for e in peers:
        if not isinstance(e, dict):
            raise LinkProtocolError("bad partner list from the other meter")
        slot, sid, name, epoch = e.get("slot"), e.get("id"), e.get("name"), e.get("epoch")
        if (
            not isinstance(slot, int)
            or isinstance(slot, bool)
            or not 1 <= slot <= MAX_SLOT
            or slot in seen_slots
            or not isinstance(sid, str)
            or not 1 <= len(sid) <= ID_MAX
            or not sid.isprintable()
            or sid in seen_ids
            or not isinstance(name, str)
            or len(name) > ID_MAX
            or not name.isprintable()
            or not isinstance(epoch, int)
            or isinstance(epoch, bool)
            or not 0 <= epoch < 1 << 31
        ):
            raise LinkProtocolError("bad partner list from the other meter")
        seen_slots.add(slot)
        seen_ids.add(sid)
        out.append((slot, sid, name, epoch))
    return out


class Inbound:
    def __init__(self, log: Callable[[str], None]) -> None:
        self.log = log
        self.dz = zlib.decompressobj(-15)
        self.sd = StreamDecoder()
        self.pipe: PeerPipeline | None = None

    def decode(self, body: bytes) -> list[Frame]:
        data = self.dz.decompress(body, MAX_INFLATE)
        if self.dz.unconsumed_tail:
            raise LinkError(f"data chunk inflates beyond {MAX_INFLATE} bytes")
        frames = self.sd.feed(data)
        if self.sd.pending > MAX_PENDING:
            raise LinkError(f"frame larger than {MAX_PENDING} bytes")
        return frames

    def push(self, fr: Frame) -> tuple[Sample | None, str]:
        pipe = self.pipe
        if pipe is None:
            pipe = self.pipe = PeerPipeline()
        s = pipe.push(fr)
        if pipe.pages > MAX_PAGES:
            self.log(f"peer RAM image over {MAX_PAGES} pages; restarting the peer pipeline")
            pipe = self.pipe = PeerPipeline()
        return s, pipe.poller.status


class RelayIn(Inbound):
    def __init__(self, log: Callable[[str], None], conn: Conn, slot: int, sid: str, name: str, epoch: int) -> None:
        super().__init__(log)
        self.conn = conn
        self.slot = slot
        self.sid = sid
        self.name = name
        self.epoch = epoch


class RelaySlot:
    def __init__(self, src: Conn, slot: int, epoch: int) -> None:
        self.src = src
        self.slot = slot
        self.epoch = epoch
        self.enc = FrameEncoder()
        self.z = zlib.compressobj(6, zlib.DEFLATED, -15)
        self.q: deque[Frame] = deque()
        self.gap = False
        self.dropped = 0


class Conn:
    def __init__(self, link: Link, sock: socket.socket, role: bytes, peer: PeerInfo, addr: tuple[Any, ...]) -> None:
        self.link = link
        self.sock = sock
        self.role = role
        self.peer_name = peer["name"]
        self.mid: str | None = peer.get("mid")
        self.proto: int = peer.get("proto", PROTO)
        self.addr = addr
        self.serial = next(link._serial)
        self.sid = self.mid or f"c{self.serial}"
        self.rid = self.mid or f"{link._mid}.{self.serial}"
        self.outq: deque[Frame] = deque()
        self.ctrlq: deque[tuple[int, bytes]] = deque(maxlen=CTRL_MAX)
        self.gap = False
        self.closed = threading.Event()
        self.t_up = time.monotonic()
        self.last_rx = time.monotonic()
        self.tx = self.rx = 0
        self.frames_in = self.frames_out = self.dropped = 0
        self.rtt: float | None = None
        self.sent_name = link._name()
        self.names: frozenset[str] = frozenset()
        self.inb = Inbound(link.log)
        self.rin: dict[int, RelayIn] = {}
        self.rslots: dict[Conn, RelaySlot] = {}
        self.roster: tuple[Any, ...] = ()
        self.roster_ver = 0
        self.sent_ver = 0
        self.last_match: dict[Conn, float] = {}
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

    def push_relay(self, src: Conn, fr: Frame) -> None:
        rs = self.rslots.get(src)
        if rs is None or self.closed.is_set():
            return
        if len(rs.q) >= OUT_MAX_FRAMES:
            rs.dropped += len(rs.q)
            rs.q.clear()
            rs.gap = True
        rs.q.append(fr)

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

    def _relay_out(self) -> bytes:
        if self.proto < 2:
            return b""
        ver, roster, slots = self.link._relay_eval(self)
        out = bytearray()
        if ver != self.sent_ver:
            self.sent_ver = ver
            peers = [{"slot": sl, "id": i, "name": n, "epoch": ep} for sl, i, n, ep in roster]
            out += pack_msg(T_PEERS, json.dumps({"peers": peers}, separators=(",", ":")).encode())
        for rs in slots:
            if rs.gap:
                rs.gap = False
                out += pack_msg(T_RGAP, bytes([rs.slot]))
            raw = bytearray()
            while rs.q and len(raw) < (MAX_MSG * 4):
                try:
                    fr = rs.q.popleft()
                except IndexError:
                    break
                raw += rs.enc.encode(fr)
            if raw:
                chunk = rs.z.compress(bytes(raw)) + rs.z.flush(zlib.Z_SYNC_FLUSH)
                body = bytes([rs.slot]) + chunk
                if len(body) > MAX_MSG:
                    raise LinkError("chunk too large")
                out += pack_msg(T_RDATA, body)
        return bytes(out)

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
                out += self._relay_out()
                if now - last_ping >= PING_S:
                    last_ping = now
                    out += pack_msg(T_PING, struct.pack(">d", now))
                    nm = self.link._name()
                    if nm != self.sent_name:
                        self.sent_name = nm
                        out += pack_msg(T_INFO, json.dumps({"name": nm[:32]}).encode())
                if out:
                    self._send(bytes(out))
        except (OSError, LinkError) as e:
            self.close(f"send failed: {e}")
        except Exception as e:
            self.close(f"sender error: {e!r}")

    def _ingest(self, inb: Inbound, body: bytes, holder: Conn | RelayIn) -> None:
        link = self.link
        direct = holder is self
        for fr in inb.decode(body):
            if not frame_ok(fr):
                raise LinkError("frame outside the limits")
            fr = sanitize_frame(fr)
            if direct:
                self.frames_in += 1
                link._relay(self, fr)
            if link._owner.get(holder.sid) is holder:
                s, st = inb.push(fr)
                if direct and s is not None:
                    names = frozenset(h.name for h in s.hunters if h.name and h.vtable == addrs.HUNTER_VTABLE)
                    if names:
                        self.names = names
                link._peer_sample(holder, s, st)

    def _on_rdata(self, body: bytes) -> None:
        if not body or not 1 <= body[0] <= MAX_SLOT:
            raise LinkProtocolError("bad relayed data from the other meter")
        r = self.rin.get(body[0])
        if r is not None:
            self._ingest(r, body[1:], r)

    def _on_rgap(self, body: bytes) -> None:
        if len(body) != 1 or not 1 <= body[0] <= MAX_SLOT:
            raise LinkProtocolError("bad relayed gap from the other meter")
        r = self.rin.get(body[0])
        if r is not None:
            self.link._peer_gap(r)

    def _reader(self) -> None:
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
                    self._ingest(self.inb, body, self)
                elif t == T_PING:
                    self._send(pack_msg(T_PONG, body[:8]))
                elif t == T_PONG and len(body) == 8:
                    self.rtt = time.monotonic() - struct.unpack(">d", body)[0]
                elif t == T_GAP:
                    link._peer_gap(self)
                elif t == T_INFO:
                    with contextlib.suppress(UnicodeDecodeError, ValueError, RecursionError):
                        d = json.loads(body.decode("utf-8"))
                        nm = d.get("name") if isinstance(d, dict) else None
                        if isinstance(nm, str):
                            self.peer_name = "".join(c for c in nm if c.isprintable())[:32].strip()
                elif t in (T_RECORD, T_WANT):
                    d = unpack_json_z(body)
                    if isinstance(d, dict):
                        link._peer_ctrl(self, "record" if t == T_RECORD else "want", d)
                        if self.proto >= 2:
                            link._forward_ctrl(self, T_RRECORD if t == T_RECORD else T_RWANT, body)
                elif t in (T_RRECORD, T_RWANT) and self.proto >= 2:
                    d = unpack_json_z(body)
                    if isinstance(d, dict):
                        link._peer_ctrl(self, "record" if t == T_RRECORD else "want", d)
                elif t == T_PEERS and self.proto >= 2:
                    link._peers_update(self, parse_peers(body))
                elif t == T_RDATA and self.proto >= 2:
                    self._on_rdata(body)
                elif t == T_RGAP and self.proto >= 2:
                    self._on_rgap(body)
                elif t == T_BYE:
                    raise LinkError("closed by the other meter: " + body.decode("utf-8", "replace")[:200])
        except (StreamError, zlib.error, LinkProtocolError) as e:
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
        for c in self.link._conns:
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
        self.keys = LinkKeys(lc.key)
        self.name_fn = name_fn
        self.log = log
        self.sink = LinkSink(self)
        self._mid = os.urandom(8).hex()
        self._serial = itertools.count(1)
        self._epochs = itertools.count(1)
        self._gen_c = itertools.count(1)
        self._conns: tuple[Conn, ...] = ()
        self._owner: dict[str, Conn | RelayIn] = {}
        self._gens: dict[str, int] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._srv: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self.peer_q: deque[PeerSample] = deque(maxlen=PEER_MAX_SAMPLES)
        self.ctrl_q: deque[CtrlItem] = deque(maxlen=CTRL_MAX)
        self.state = "off"
        self.error = ""
        self.peer_name = ""
        self.peer_addr: tuple[Any, ...] | None = None
        self.connects = 0
        self.listening = False
        self.bound_port: int | None = None
        self.flush_s = FLUSH_S
        self._hs_slots = threading.BoundedSemaphore(4)
        self._refusal_logged: str | None = None
        self._gate_logged: set[str] = set()

    @property
    def mid(self) -> str:
        return self._mid

    @property
    def _conn(self) -> Conn | None:
        for c in self._conns:
            if not c.closed.is_set():
                return c
        return None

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
        for c in self._conns:
            c.close("meter closing", tell=True)
        for t in self._threads:
            t.join(timeout=2)
        self.state = "off"

    def connected(self) -> bool:
        return self._conn is not None

    update_needed = False
    legacy_refused = False
    _mismatch_logged: str | None = None

    def _live(self) -> list[Conn]:
        return [c for c in self._conns if not c.closed.is_set()]

    def sources(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for sid, h in list(self._owner.items()):
            if isinstance(h, Conn):
                if not h.closed.is_set():
                    out[sid] = h.peer_name
            elif not h.conn.closed.is_set():
                out[sid] = h.name
        return out

    def status(self) -> dict[str, Any]:
        live = self._live()
        c = live[0] if live else None
        names = list(self.sources().values())
        partners: list[dict[str, Any]] = []
        for sid, h in list(self._owner.items()):
            if isinstance(h, Conn):
                partners.append({"id": sid, "name": h.peer_name, "direct": True, "proto": h.proto})
            else:
                partners.append({"id": sid, "name": h.name, "direct": False, "proto": h.conn.proto})
        st: dict[str, Any] = {
            "state": "on" if c is not None else ("waiting" if not self._stop.is_set() and self._threads else "off"),
            "peer": (", ".join(n for n in names if n) if c is not None else self.peer_name) or None,
            "addr": f"{c.addr[0]}:{c.addr[1]}" if c is not None and c.addr else None,
            "error": self.error or None,
            "listening": self.listening,
            "update_needed": bool(self.update_needed),
            "legacy_refused": bool(self.legacy_refused),
            "partners": partners,
            "full": self.error.startswith("refused by the other meter: link full"),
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
        live = self._live()
        if not live:
            return False
        try:
            body = pack_json_z(obj)
        except (TypeError, ValueError):
            return False
        if len(body) > MAX_MSG:
            return False
        for c in live:
            c.send_ctrl(t, body)
        return True

    def _peer_ctrl(self, conn: Conn, kind: str, d: dict[str, Any]) -> None:
        if conn in self._conns:
            self.ctrl_q.append((kind, d))

    def _forward_ctrl(self, src: Conn, t: int, body: bytes) -> None:
        for c in self._conns:
            if c is not src and c.proto >= 2:
                c.send_ctrl(t, body)

    def _name(self) -> str:
        if self.lc.name:
            return self.lc.name
        try:
            return (self.name_fn() if self.name_fn else "") or ""
        except Exception:
            return ""

    def _bump(self, sid: str) -> None:
        self._gens[sid] = next(self._gen_c)

    def _peer_sample(self, holder: Conn | RelayIn, s: Sample | None, status: str) -> None:
        sid = holder.sid
        if self._owner.get(sid) is holder:
            self.peer_q.append((sid, self._gens.get(sid, 0), s, status))

    def _peer_gap(self, holder: Conn | RelayIn) -> None:
        if self._owner.get(holder.sid) is holder:
            self._bump(holder.sid)

    def _relay(self, src: Conn, fr: Frame) -> None:
        for t in self._conns:
            if t is not src and t.proto >= 2:
                t.push_relay(src, fr)

    def _recompute(self) -> None:
        own: dict[str, Conn | RelayIn] = {}
        live = [c for c in self._conns if not c.closed.is_set()]
        for c in live:
            own[c.sid] = c
        for c in live:
            for r in list(c.rin.values()):
                if r.sid != self._mid and r.sid not in own:
                    own[r.sid] = r
        old = self._owner
        for sid, h in own.items():
            if old.get(sid) is not h:
                self._bump(sid)
        for sid in old:
            if sid not in own:
                self._gens.pop(sid, None)
        self._owner = own

    def _relay_eval(self, t: Conn) -> tuple[int, tuple[Any, ...], list[RelaySlot]]:
        now = time.monotonic()
        with self._lock:
            want: list[Conn] = []
            live = [c for c in self._conns if not c.closed.is_set() and c is not t]
            for s in live:
                if s.names and t.names and s.names & t.names:
                    t.last_match[s] = now
                lm = t.last_match.get(s)
                if lm is not None and now - lm <= RELAY_HOLD_S:
                    want.append(s)
            for s in list(t.last_match):
                if s not in live:
                    del t.last_match[s]
            old = t.rslots
            new: dict[Conn, RelaySlot] = {}
            used = {rs.slot for s, rs in old.items() if s in want}
            for s in want:
                rs = old.get(s)
                if rs is None:
                    slot = next(i for i in range(1, MAX_SLOT + 1) if i not in used)
                    used.add(slot)
                    rs = RelaySlot(s, slot, next(self._epochs))
                new[s] = rs
            roster = tuple((rs.slot, s.rid, s.peer_name, rs.epoch) for s, rs in new.items())
            if roster != t.roster:
                t.roster = roster
                t.roster_ver += 1
            t.rslots = new
            return t.roster_ver, roster, list(new.values())

    def _peers_update(self, conn: Conn, entries: list[tuple[int, str, str, int]]) -> None:
        with self._lock:
            new: dict[int, RelayIn] = {}
            for slot, sid, name, epoch in entries:
                r = conn.rin.get(slot)
                if r is not None and r.sid == sid and r.epoch == epoch:
                    r.name = name
                else:
                    r = RelayIn(self.log, conn, slot, sid, name, epoch)
                new[slot] = r
            conn.rin = new
            self._recompute()

    def _conn_closed(self, conn: Conn, reason: str) -> None:
        with self._lock:
            if conn in self._conns:
                self._conns = tuple(c for c in self._conns if c is not conn)
                self.error = reason
                self.log(f"disconnected from {conn.peer_name or 'the other meter'}: {reason}")
                self._recompute()

    def _add_conn(self, conn: Conn) -> None:
        with self._lock:
            self._conns = (*self._conns, conn)
            self._recompute()

    def _same_peer(self, c: Conn, mid: str | None, name: str, ip: Any) -> bool:
        if mid is not None or c.mid is not None:
            return mid is not None and mid == c.mid
        return bool(name) and name == c.peer_name and c.addr[0] == ip

    def _dialer_mid(self, c: Conn) -> str:
        return self._mid if c.role == b"D" else str(c.mid)

    def _full_text(self) -> str:
        return full_message(self.lc.max_peers)

    def _gate(self, peer: PeerInfo, addr: tuple[Any, ...]) -> str | None:
        with self._lock:
            live = [c for c in self._conns if not c.closed.is_set()]
            if any(self._same_peer(c, peer["mid"], peer["name"], addr[0]) for c in live):
                return None
            if len(live) >= self.lc.max_peers:
                return self._full_text()
        return None

    def _activate(self, sock: socket.socket, role: bytes, peer: PeerInfo, addr: tuple[Any, ...]) -> Conn | None:
        conn = Conn(self, sock, role, peer, addr)
        reject = ""
        with self._lock:
            live = [c for c in self._conns if not c.closed.is_set()]
            olds = [c for c in live if self._same_peer(c, conn.mid, conn.peer_name, addr[0])]
            if conn.mid is not None and any(self._dialer_mid(o) < self._dialer_mid(conn) for o in olds):
                reject = "duplicate connection"
            elif len(live) - len(olds) >= self.lc.max_peers:
                reject = self._full_text()
            if not reject:
                self._conns = (*(c for c in self._conns if c not in olds), conn)
                self.peer_name = peer["name"]
                self.peer_addr = addr
                self.error = ""
                self.update_needed = False
                self.legacy_refused = False
                self._mismatch_logged = None
                self._refusal_logged = None
                self.connects += 1
                self._recompute()
        if reject:
            self.log(f"{addr[0]}:{addr[1]}: not connected: {reject}")
            _refuse(sock, reject)
            with contextlib.suppress(OSError):
                sock.close()
            return None
        for old in olds:
            old.close("replaced by a new connection")
        rec = self.sink.rec
        if rec is not None:
            rec._next_dump = 0.0
        direction = "they dialed" if role == b"A" else "we dialed"
        self.log(f"connected to {peer['name'] or 'the other meter'} ({addr[0]}:{addr[1]}, {direction})")
        conn.start()
        return conn

    def _try_handshake(self, sock: socket.socket, role: bytes, addr: tuple[Any, ...]) -> Conn | None:
        gate = (lambda p: self._gate(p, addr)) if role == b"A" else None
        try:
            peer = handshake(sock, self.keys, role, self._name(), self._mid, gate, self.lc.allow_legacy)
        except (LinkError, OSError) as e:
            msg = str(e) if isinstance(e, LinkError) else f"handshake failed: {e}"
            if isinstance(e, LinkFull):
                key = f"{addr[0]}|{msg}"
                if key not in self._gate_logged:
                    self._gate_logged.add(key)
                    self.log(f"{addr[0]}:{addr[1]}: refused: {msg}")
                with contextlib.suppress(OSError):
                    sock.close()
                return None
            if isinstance(e, LinkVersionError):
                if isinstance(e, LinkLegacyRefused):
                    self.legacy_refused = True
                else:
                    self.update_needed = True
                if msg != self._mismatch_logged:
                    self._mismatch_logged = msg
                    self.log(f"{addr[0]}:{addr[1]}: {msg}")
            elif msg.startswith("refused by the other meter"):
                if msg != self._refusal_logged:
                    self._refusal_logged = msg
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
    from .ramrec import RecordingMemory

    rec = RecordingMemory(mem, link.sink, dump_every_s=dump_every_s, time_fn=time_fn, wall_fn=wall_fn)
    link.sink.rec = rec
    return Poller(mem=rec, clock=rec.clock, wall_clock=rec.wall_clock)


def make_engine(cfg: Config, mem: Any = None, log: Callable[[str], None] = _log) -> Engine:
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
