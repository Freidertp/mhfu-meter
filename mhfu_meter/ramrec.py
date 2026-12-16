from __future__ import annotations

import json
import os
import struct
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime

from . import addrs
from .mem import MemoryBase

FORMAT = "mhfu-ramrec"
VERSION = 1
ATTACH_CODES = ("ok", "no_emulator", "no_game", "unsupported")
_ADDR_MASK = 0x3FFFFFFF


_PAGE = 4096
_PSHIFT = 12


class SparseImage(MemoryBase):
    def __init__(self):
        self.pages = {}

    def apply(self, addr, data):
        addr &= _ADDR_MASK
        n = len(data)
        pos = 0
        while pos < n:
            a = addr + pos
            pn, off = a >> _PSHIFT, a & (_PAGE - 1)
            k = min(n - pos, _PAGE - off)
            pg = self.pages.get(pn)
            if pg is None:
                pg = self.pages[pn] = (bytearray(_PAGE), bytearray(_PAGE))
            pg[0][off : off + k] = data[pos : pos + k]
            pg[1][off : off + k] = b"\x01" * k
            pos += k

    def read(self, addr, n):
        if n <= 0:
            return None
        addr &= _ADDR_MASK
        pn, off = addr >> _PSHIFT, addr & (_PAGE - 1)
        if off + n <= _PAGE:
            pg = self.pages.get(pn)
            if pg is None or pg[1].count(1, off, off + n) != n:
                return None
            return bytes(pg[0][off : off + n])
        out = bytearray()
        while n > 0:
            pg = self.pages.get(pn)
            k = min(n, _PAGE - off)
            if pg is None or pg[1].count(1, off, off + k) != k:
                return None
            out += pg[0][off : off + k]
            n -= k
            pn += 1
            off = 0
        return bytes(out)

    fd = 0

    def attach(self):
        return "ok"

    def alive(self):
        return True

    def close(self):
        pass


def _put_varint(buf, v):
    while v >= 0x80:
        buf.append((v & 0x7F) | 0x80)
        v >>= 7
    buf.append(v)


def _get_varint(data, pos):
    v = shift = 0
    while True:
        b = data[pos]
        pos += 1
        v |= (b & 0x7F) << shift
        if b < 0x80:
            return v, pos
        shift += 7


def _xor(a, b):
    n = len(a)
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(n, "little")


@dataclass
class Frame:
    t: float
    wall: float
    events: list = field(default_factory=list)
    attach_fd: list = field(default_factory=list)


OP_ATTACH, OP_ALIVE, OP_CLOSE, OP_READ, OP_DUMP = range(5)


class FrameEncoder:
    def __init__(self):
        self.keys = {}
        self.prev = {}
        self.prev_wall_us = 0

    def encode(self, fr):
        body = bytearray(struct.pack("<d", fr.t))
        wall_us = round(fr.wall * 1e6)
        d = wall_us - self.prev_wall_us
        self.prev_wall_us = wall_us
        _put_varint(body, (d << 1) if d >= 0 else ((-d << 1) - 1))
        _put_varint(body, len(fr.events))
        fds = iter(fr.attach_fd)
        keys, prev = self.keys, self.prev
        for ev in fr.events:
            k = ev[0]
            if k == "read" or k == "dump":
                if k == "read":
                    _, addr, n, val = ev
                    op = OP_READ
                else:
                    _, addr, val = ev
                    n = len(val)
                    op = OP_DUMP
                key = (addr, n)
                kid = keys.get(key)
                new = kid is None
                if new:
                    kid = keys[key] = len(keys)
                if val is None:
                    mode = 0
                else:
                    p = prev.get(kid)
                    if p is None:
                        mode = 3
                    elif p == val:
                        mode = 1
                    else:
                        mode = 2
                body.append(op | (mode << 3))
                _put_varint(body, kid)
                if new:
                    body += struct.pack("<I", addr & 0xFFFFFFFF)
                    _put_varint(body, n)
                if mode == 3:
                    body += val
                elif mode == 2:
                    body += _xor(val, p)
                if val is not None:
                    prev[kid] = val
            elif k == "attach":
                code = ATTACH_CODES.index(ev[1])
                fd = next(fds, False)
                body.append(OP_ATTACH | (code << 3) | (0x20 if fd else 0))
            elif k == "alive":
                body.append(OP_ALIVE | (8 if ev[1] else 0))
            else:
                body.append(OP_CLOSE)
        out = bytearray()
        _put_varint(out, len(body))
        out += body
        return bytes(out)


class FrameDecoder:
    def __init__(self):
        self.keys = []
        self.prev = {}
        self.prev_wall_us = 0

    def decode(self, body):
        t = struct.unpack_from("<d", body, 0)[0]
        pos = 8
        z, pos = _get_varint(body, pos)
        d = (z >> 1) if not z & 1 else -((z + 1) >> 1)
        self.prev_wall_us += d
        nev, pos = _get_varint(body, pos)
        fr = Frame(t, self.prev_wall_us / 1e6)
        ev = fr.events
        for _ in range(nev):
            b = body[pos]
            pos += 1
            op, mode = b & 7, (b >> 3) & 3
            if op == OP_READ or op == OP_DUMP:
                kid, pos = _get_varint(body, pos)
                if kid == len(self.keys):
                    addr = struct.unpack_from("<I", body, pos)[0]
                    n, pos = _get_varint(body, pos + 4)
                    self.keys.append((addr, n))
                addr, n = self.keys[kid]
                if mode == 0:
                    val = None
                elif mode == 1:
                    val = self.prev[kid]
                else:
                    raw = bytes(body[pos : pos + n])
                    if len(raw) != n:
                        raise IndexError("short frame")
                    pos += n
                    val = raw if mode == 3 else _xor(raw, self.prev[kid])
                if val is not None:
                    self.prev[kid] = val
                ev.append(("read", addr, n, val) if op == OP_READ else ("dump", addr, val))
            elif op == OP_ATTACH:
                ev.append(("attach", ATTACH_CODES[(b >> 3) & 3]))
                fr.attach_fd.append(bool(b & 0x20))
            elif op == OP_ALIVE:
                ev.append(("alive", bool(b & 8)))
            else:
                ev.append(("close",))
        return fr


_Encoder = FrameEncoder
_Decoder = FrameDecoder


class StreamError(ValueError):
    def __init__(self, msg, frames=()):
        super().__init__(msg)
        self.frames = list(frames)


class StreamDecoder:
    def __init__(self):
        self._dec = FrameDecoder()
        self._buf = bytearray()

    @property
    def pending(self):
        return len(self._buf)

    def feed(self, data):
        buf = self._buf
        buf += data
        out = []
        pos = 0
        n = len(buf)
        try:
            while True:
                try:
                    ln, p2 = _get_varint(buf, pos)
                except IndexError:
                    break
                if p2 + ln > n:
                    break
                try:
                    out.append(self._dec.decode(bytes(buf[p2 : p2 + ln])))
                except (IndexError, struct.error, KeyError) as e:
                    raise StreamError(f"corrupt frame: {e!r}", out) from None
                pos = p2 + ln
        finally:
            del buf[:pos]
        return out


def encode_frames(frames):
    enc = FrameEncoder()
    return b"".join(enc.encode(f) for f in frames)


def decode_frames(data):
    return StreamDecoder().feed(data)


class TeeSink:
    def __init__(self, *sinks):
        self.sinks = list(sinks)
        self.failed = []

    def _each(self, method, *args):
        for sk in list(self.sinks):
            try:
                fn = getattr(sk, method, None)
                if fn is not None:
                    fn(*args)
            except Exception as e:
                self.sinks.remove(sk)
                self.failed.append((sk, repr(e)))

    def write_frame(self, fr):
        self._each("write_frame", fr)

    def close(self, summary=None):
        self._each("close", summary)


def default_meta(**extra):
    from . import engine

    m = {
        "format": FORMAT,
        "version": VERSION,
        "game": addrs.GAME_ID.decode(),
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "poll_hz": None,
        "SLOW_EVERY": engine.SLOW_EVERY,
        "TABLE_EVERY": engine.TABLE_EVERY,
        "GAME_EVERY": engine.GAME_EVERY,
    }
    m.update(extra)
    return m


def _write_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class RecordingWriter:
    SYNC_EVERY_S = 1.0

    def __init__(self, rec_dir, meta=None):
        self.meta = default_meta()
        self.meta.update(meta or {})
        self.enc = FrameEncoder()
        self.rec_dir = None
        self._f = None
        self._z = None
        self._buf = []
        self.frames = 0
        self.first_t = self.last_t = None
        self.bytes = 0
        self._last_sync = time.monotonic()
        if rec_dir is not None:
            self.commit(rec_dir)

    def commit(self, rec_dir):
        os.makedirs(rec_dir, exist_ok=True)
        self.rec_dir = rec_dir
        self._f = open(os.path.join(rec_dir, "frames.bin.gz"), "wb")
        self._z = zlib.compressobj(5, zlib.DEFLATED, 31)
        for raw in self._buf:
            self._out(self._z.compress(raw))
        self._buf = []
        self._sync()
        m = dict(self.meta)
        m["complete"] = False
        _write_json_atomic(os.path.join(rec_dir, "meta.json"), m)

    def _out(self, data):
        if data:
            self._f.write(data)
            self.bytes += len(data)

    def _sync(self):
        self._out(self._z.flush(zlib.Z_SYNC_FLUSH))
        self._f.flush()
        self._last_sync = time.monotonic()

    def write_frame(self, fr):
        raw = self.enc.encode(fr)
        self.frames += 1
        if self.first_t is None:
            self.first_t = fr.t
        self.last_t = fr.t
        if self._z is None:
            self._buf.append(raw)
            return
        self._out(self._z.compress(raw))
        if time.monotonic() - self._last_sync >= self.SYNC_EVERY_S:
            self._sync()

    def close(self, summary=None):
        if self._z is None:
            return
        self._out(self._z.flush(zlib.Z_FINISH))
        self._f.close()
        self._z = self._f = None
        m = dict(self.meta)
        m.update(
            complete=True,
            frames=self.frames,
            bytes=self.bytes,
            duration_s=round((self.last_t - self.first_t), 3) if self.frames else 0.0,
            summary=summary or {},
        )
        _write_json_atomic(os.path.join(self.rec_dir, "meta.json"), m)

    def discard(self):
        self._buf = []


class RecordingReader:
    def __init__(self, rec_dir):
        self.dir = rec_dir
        try:
            with open(os.path.join(rec_dir, "meta.json")) as f:
                self.meta = json.load(f)
        except (OSError, ValueError):
            self.meta = {}

    def frames(self):
        dec = StreamDecoder()
        z = zlib.decompressobj(31)
        with open(os.path.join(self.dir, "frames.bin.gz"), "rb") as f:
            while True:
                chunk = f.read(1 << 18)
                if not chunk:
                    return
                try:
                    data = z.decompress(chunk)
                    frames = dec.feed(data)
                except StreamError as e:
                    yield from e.frames
                    return
                except zlib.error:
                    return
                yield from frames
                if z.eof:
                    return


def open_recording(rec_dir):
    return RecordingReader(rec_dir)


def _ptr_ok(p):
    return addrs.PTR_MIN <= p < addrs.PTR_MAX and p % 4 == 0


class RecordingMemory(MemoryBase):
    ENT_DUMP = 0x800

    def __init__(self, inner, writer=None, image=None, dump_every_s=0.5, time_fn=time.monotonic, wall_fn=time.time):
        self.inner = inner
        self.writer = writer
        self.image = image
        self.dump_every_s = dump_every_s
        self._frame = None
        self._next_dump = 0.0
        self.t = 0.0
        self._wall = 0.0
        self.frames = 0
        self._tmono = time_fn
        self._wallfn = wall_fn

    @property
    def fd(self):
        return self.inner.fd

    def attach(self):
        r = self.inner.attach()
        if self._frame is not None:
            self._frame.events.append(("attach", r))
            self._frame.attach_fd.append(self.inner.fd is not None)
        return r

    def alive(self):
        r = bool(self.inner.alive())
        if self._frame is not None:
            self._frame.events.append(("alive", r))
        return r

    def close(self):
        self.inner.close()
        if self._frame is not None:
            self._frame.events.append(("close",))

    def read(self, addr, n):
        b = self.inner.read(addr, n)
        fr = self._frame
        if fr is not None:
            fr.events.append(("read", addr, n, b))
            if b is not None and self.image is not None:
                self.image.apply(addr, b)
        return b

    def clock(self):
        self._end_frame()
        self.t = self._tmono()
        self._wall = round(self._wallfn() * 1e6) / 1e6
        self._frame = Frame(self.t, self._wall)
        return self.t

    def wall_clock(self):
        return self._wall

    def now(self):
        return self.t

    def end(self):
        self._end_frame()

    def _end_frame(self):
        fr = self._frame
        if fr is None:
            return
        self._frame = None
        if self.dump_every_s and self.t >= self._next_dump:
            self._next_dump = self.t + self.dump_every_s
            try:
                self._dumps(fr)
            except Exception:
                pass
        self.frames += 1
        if self.writer is not None:
            self.writer.write_frame(fr)

    def _dump(self, fr, addr, n):
        b = self.inner.read(addr, n)
        if b is None:
            return None
        fr.events.append(("dump", addr, b))
        if self.image is not None:
            self.image.apply(addr, b)
        return b

    def _dumps(self, fr):
        inner = self.inner
        if inner.fd is None:
            return
        hdr = self._dump(fr, addrs.OVERLAY_ADDR, 0x40)
        if not hdr or hdr[:4] != addrs.OVERLAY_MAGIC:
            return
        if hdr[addrs.OVERLAY_NAME_OFF :].split(b"\0", 1)[0] != addrs.OVERLAY_QUEST.encode():
            return
        self._dump(fr, addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        ents = []
        tab = self._dump(fr, addrs.MONSTER_TABLE, 4 * addrs.MONSTER_TABLE_LEN)
        species = set()
        if tab:
            for p in struct.unpack("<%dI" % addrs.MONSTER_TABLE_LEN, tab):
                if _ptr_ok(p):
                    b = self._dump(fr, p, self.ENT_DUMP)
                    if b:
                        ents.append(b)
                        if b[addrs.O_CLASS] == 1:
                            species.add(b[addrs.O_SPECIES])
        mb = self._dump(fr, addrs.HUNTER_MGR_PTR, 4)
        mgr = struct.unpack("<I", mb)[0] if mb else 0
        if _ptr_ok(mgr):
            lst = self._dump(fr, mgr + addrs.HUNTER_LIST_OFF, 4 * addrs.HUNTER_LIST_LEN)
            if lst:
                for p in struct.unpack("<%dI" % addrs.HUNTER_LIST_LEN, lst):
                    if _ptr_ok(p):
                        b = self._dump(fr, p, self.ENT_DUMP)
                        if b:
                            ents.append(b)
        self._dump(fr, 0x09A05DC0, 0x09A05F40 - 0x09A05DC0)
        self._dump(fr, addrs.PARTY_BASE, addrs.PARTY_SLOTS * addrs.PARTY_STRIDE)
        self._dump(fr, addrs.LOCAL_CHAR, 0x80)
        self._dump(fr, addrs.COMRADE_NAME, addrs.COMRADE_NAME_LEN)
        lb = self._dump(fr, addrs.LOCAL_PTR_ADDR, 4)
        lp = struct.unpack("<I", lb)[0] if lb else 0
        if _ptr_ok(lp):
            self._dump(fr, lp, 0x40)
        for sp in sorted(species):
            self._dump(fr, addrs.SPECIES_TABLE + sp * addrs.SPECIES_STRIDE, addrs.SPECIES_STRIDE)
        for b in ents:
            node = struct.unpack_from("<I", b, addrs.O_NODE)[0]
            if _ptr_ok(node):
                self._dump(fr, node, 0x40)
