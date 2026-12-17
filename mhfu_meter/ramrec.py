from __future__ import annotations

import contextlib
import json
import os
import struct
import time
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import IO, Any, Literal, Protocol

from . import addrs
from .mem import MemoryBackend, MemoryBase

ReadEvent = tuple[Literal["read"], int, int, bytes | None]
DumpEvent = tuple[Literal["dump"], int, bytes]
AttachEvent = tuple[Literal["attach"], str]
AliveEvent = tuple[Literal["alive"], bool]
CloseEvent = tuple[Literal["close"]]
Event = ReadEvent | DumpEvent | AttachEvent | AliveEvent | CloseEvent

FORMAT = "mhfu-ramrec"
VERSION = 1
ATTACH_CODES = ("ok", "no_emulator", "no_game", "unsupported")
_ADDR_MASK = 0x3FFFFFFF


_PAGE = 4096
_PSHIFT = 12


class SparseImage(MemoryBase):
    def __init__(self) -> None:
        self.pages: dict[int, tuple[bytearray, bytearray]] = {}

    def apply(self, addr: int, data: bytes) -> None:
        addr &= _ADDR_MASK
        n = len(data)
        pos = 0
        while pos < n:
            cursor = addr + pos
            page_no, off = cursor >> _PSHIFT, cursor & (_PAGE - 1)
            chunk = min(n - pos, _PAGE - off)
            page = self.pages.get(page_no)
            if page is None:
                page = self.pages[page_no] = (bytearray(_PAGE), bytearray(_PAGE))
            page[0][off : off + chunk] = data[pos : pos + chunk]
            page[1][off : off + chunk] = b"\x01" * chunk
            pos += chunk

    def read(self, addr: int, n: int) -> bytes | None:
        if n <= 0:
            return None
        addr &= _ADDR_MASK
        page_no, off = addr >> _PSHIFT, addr & (_PAGE - 1)
        if off + n <= _PAGE:
            page = self.pages.get(page_no)
            if page is None or page[1].count(1, off, off + n) != n:
                return None
            return bytes(page[0][off : off + n])
        out = bytearray()
        while n > 0:
            page = self.pages.get(page_no)
            chunk = min(n, _PAGE - off)
            if page is None or page[1].count(1, off, off + chunk) != chunk:
                return None
            out += page[0][off : off + chunk]
            n -= chunk
            page_no += 1
            off = 0
        return bytes(out)

    fd: int | None = 0

    def attach(self) -> str:
        return "ok"

    def alive(self) -> bool:
        return True

    def close(self) -> None:
        pass


def _put_varint(buf: bytearray, value: int) -> None:
    while value >= 0x80:
        buf.append((value & 0x7F) | 0x80)
        value >>= 7
    buf.append(value)


def _get_varint(data: bytes | bytearray, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7


def _xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little")


@dataclass
class Frame:
    t: float
    wall: float
    events: list[Event] = field(default_factory=list)
    attach_fd: list[bool] = field(default_factory=list)


OP_ATTACH, OP_ALIVE, OP_CLOSE, OP_READ, OP_DUMP = range(5)


class FrameEncoder:
    def __init__(self) -> None:
        self.keys: dict[tuple[int, int], int] = {}
        self.prev: dict[int, bytes] = {}
        self.prev_wall_us = 0

    def _encode_data(self, body: bytearray, op: int, addr: int, n: int, val: bytes | None) -> None:
        key = (addr, n)
        key_id = self.keys.get(key)
        new = key_id is None
        if key_id is None:
            key_id = self.keys[key] = len(self.keys)
        payload = b""
        if val is None:
            mode = 0
        else:
            old = self.prev.get(key_id)
            if old is None:
                mode, payload = 3, val
            elif old == val:
                mode = 1
            else:
                mode, payload = 2, _xor(val, old)
            self.prev[key_id] = val
        body.append(op | (mode << 3))
        _put_varint(body, key_id)
        if new:
            body += struct.pack("<I", addr & 0xFFFFFFFF)
            _put_varint(body, n)
        body += payload

    def encode(self, fr: Frame) -> bytes:
        body = bytearray(struct.pack("<d", fr.t))
        wall_us = round(fr.wall * 1e6)
        delta = wall_us - self.prev_wall_us
        self.prev_wall_us = wall_us
        _put_varint(body, (delta << 1) if delta >= 0 else ((-delta << 1) - 1))
        _put_varint(body, len(fr.events))
        fds = iter(fr.attach_fd)
        for ev in fr.events:
            if ev[0] == "read":
                self._encode_data(body, OP_READ, ev[1], ev[2], ev[3])
            elif ev[0] == "dump":
                self._encode_data(body, OP_DUMP, ev[1], len(ev[2]), ev[2])
            elif ev[0] == "attach":
                code = ATTACH_CODES.index(ev[1])
                fd_open = next(fds, False)
                body.append(OP_ATTACH | (code << 3) | (0x20 if fd_open else 0))
            elif ev[0] == "alive":
                body.append(OP_ALIVE | (8 if ev[1] else 0))
            else:
                body.append(OP_CLOSE)
        out = bytearray()
        _put_varint(out, len(body))
        out += body
        return bytes(out)


class FrameDecoder:
    def __init__(self) -> None:
        self.keys: list[tuple[int, int]] = []
        self.prev: dict[int, bytes] = {}
        self.prev_wall_us = 0

    def decode(self, body: bytes | bytearray) -> Frame:
        t = struct.unpack_from("<d", body, 0)[0]
        pos = 8
        zigzag, pos = _get_varint(body, pos)
        delta = (zigzag >> 1) if not zigzag & 1 else -((zigzag + 1) >> 1)
        self.prev_wall_us += delta
        event_count, pos = _get_varint(body, pos)
        fr = Frame(t, self.prev_wall_us / 1e6)
        events = fr.events
        for _ in range(event_count):
            head = body[pos]
            pos += 1
            op, mode = head & 7, (head >> 3) & 3
            if op in (OP_READ, OP_DUMP):
                key_id, pos = _get_varint(body, pos)
                if key_id == len(self.keys):
                    addr = struct.unpack_from("<I", body, pos)[0]
                    n, pos = _get_varint(body, pos + 4)
                    self.keys.append((addr, n))
                addr, n = self.keys[key_id]
                val: bytes | None
                if mode == 0:
                    val = None
                elif mode == 1:
                    val = self.prev[key_id]
                else:
                    raw = bytes(body[pos : pos + n])
                    if len(raw) != n:
                        raise IndexError("short frame")
                    pos += n
                    val = raw if mode == 3 else _xor(raw, self.prev[key_id])
                if val is not None:
                    self.prev[key_id] = val
                if op == OP_READ:
                    events.append(("read", addr, n, val))
                elif val is not None:
                    events.append(("dump", addr, val))
                else:
                    raise KeyError(key_id)
            elif op == OP_ATTACH:
                events.append(("attach", ATTACH_CODES[(head >> 3) & 3]))
                fr.attach_fd.append(bool(head & 0x20))
            elif op == OP_ALIVE:
                events.append(("alive", bool(head & 8)))
            else:
                events.append(("close",))
        return fr


_Encoder = FrameEncoder
_Decoder = FrameDecoder


class StreamError(ValueError):
    def __init__(self, msg: str, frames: Iterable[Frame] = ()) -> None:
        super().__init__(msg)
        self.frames = list(frames)


class StreamDecoder:
    def __init__(self) -> None:
        self._dec = FrameDecoder()
        self._buf = bytearray()

    @property
    def pending(self) -> int:
        return len(self._buf)

    def feed(self, data: bytes | bytearray) -> list[Frame]:
        buf = self._buf
        buf += data
        out: list[Frame] = []
        pos = 0
        n = len(buf)
        try:
            while True:
                try:
                    length, body_start = _get_varint(buf, pos)
                except IndexError:
                    break
                if body_start + length > n:
                    break
                try:
                    out.append(self._dec.decode(bytes(buf[body_start : body_start + length])))
                except (IndexError, struct.error, KeyError, OverflowError) as e:
                    raise StreamError(f"corrupt frame: {e!r}", out) from None
                pos = body_start + length
        finally:
            del buf[:pos]
        return out


def encode_frames(frames: Iterable[Frame]) -> bytes:
    enc = FrameEncoder()
    return b"".join(enc.encode(f) for f in frames)


def decode_frames(data: bytes | bytearray) -> list[Frame]:
    return StreamDecoder().feed(data)


class TeeSink:
    def __init__(self, *sinks: Any) -> None:
        self.sinks: list[Any] = list(sinks)
        self.failed: list[tuple[Any, str]] = []

    def _each(self, method: str, *args: object) -> None:
        for sink in list(self.sinks):
            try:
                fn = getattr(sink, method, None)
                if fn is not None:
                    fn(*args)
            except Exception as e:
                self.sinks.remove(sink)
                self.failed.append((sink, repr(e)))

    def write_frame(self, fr: Frame) -> None:
        self._each("write_frame", fr)

    def close(self, summary: dict[str, Any] | None = None) -> None:
        self._each("close", summary)


def default_meta(**extra: Any) -> dict[str, Any]:
    from . import engine

    meta: dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "game": addrs.GAME_ID.decode(),
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "poll_hz": None,
        "SLOW_EVERY": engine.SLOW_EVERY,
        "TABLE_EVERY": engine.TABLE_EVERY,
        "GAME_EVERY": engine.GAME_EVERY,
    }
    meta.update(extra)
    return meta


def _write_json_atomic(path: str, obj: object) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class RecordingWriter:
    SYNC_EVERY_S = 1.0

    def __init__(self, rec_dir: str | None, meta: dict[str, Any] | None = None) -> None:
        self.meta = default_meta()
        self.meta.update(meta or {})
        self.enc = FrameEncoder()
        self.rec_dir: str | None = None
        self._f: IO[bytes] | None = None
        self._z: zlib._Compress | None = None
        self._buf: list[bytes] = []
        self.frames = 0
        self.first_t: float | None = None
        self.last_t: float | None = None
        self.bytes = 0
        self._last_sync = time.monotonic()
        if rec_dir is not None:
            self.commit(rec_dir)

    def commit(self, rec_dir: str) -> None:
        os.makedirs(rec_dir, exist_ok=True)
        self.rec_dir = rec_dir
        self._f = open(os.path.join(rec_dir, "frames.bin.gz"), "wb")
        self._z = zlib.compressobj(5, zlib.DEFLATED, 31)
        for raw in self._buf:
            self._out(self._z.compress(raw))
        self._buf = []
        self._sync()
        meta = dict(self.meta)
        meta["complete"] = False
        _write_json_atomic(os.path.join(rec_dir, "meta.json"), meta)

    def _out(self, data: bytes) -> None:
        if data and self._f is not None:
            self._f.write(data)
            self.bytes += len(data)

    def _sync(self) -> None:
        if self._z is None or self._f is None:
            return
        self._out(self._z.flush(zlib.Z_SYNC_FLUSH))
        self._f.flush()
        self._last_sync = time.monotonic()

    def write_frame(self, fr: Frame) -> None:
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

    def close(self, summary: dict[str, Any] | None = None) -> None:
        if self._z is None or self._f is None or self.rec_dir is None:
            return
        self._out(self._z.flush(zlib.Z_FINISH))
        self._f.close()
        self._z = self._f = None
        meta = dict(self.meta)
        duration = 0.0
        if self.frames and self.first_t is not None and self.last_t is not None:
            duration = round(self.last_t - self.first_t, 3)
        meta.update(
            complete=True,
            frames=self.frames,
            bytes=self.bytes,
            duration_s=duration,
            summary=summary or {},
        )
        _write_json_atomic(os.path.join(self.rec_dir, "meta.json"), meta)


class RecordingReader:
    def __init__(self, rec_dir: str) -> None:
        self.dir = rec_dir
        self.meta: dict[str, Any]
        try:
            with open(os.path.join(rec_dir, "meta.json")) as f:
                meta = json.load(f)
        except (OSError, ValueError, RecursionError):
            meta = None
        self.meta = meta if isinstance(meta, dict) else {}

    def frames(self) -> Iterator[Frame]:
        dec = StreamDecoder()
        decompressor = zlib.decompressobj(31)
        with open(os.path.join(self.dir, "frames.bin.gz"), "rb") as f:
            while True:
                chunk = f.read(1 << 18)
                if not chunk:
                    return
                try:
                    data = decompressor.decompress(chunk)
                    frames = dec.feed(data)
                except StreamError as e:
                    yield from e.frames
                    return
                except zlib.error:
                    return
                yield from frames
                if decompressor.eof:
                    return


def open_recording(rec_dir: str) -> RecordingReader:
    return RecordingReader(rec_dir)


def _ptr_ok(ptr: int) -> bool:
    return addrs.PTR_MIN <= ptr < addrs.PTR_MAX and ptr % 4 == 0


class FrameSink(Protocol):
    def write_frame(self, fr: Frame) -> None: ...


class RecordingMemory(MemoryBase):
    ENT_DUMP = 0x800

    def __init__(
        self,
        inner: MemoryBackend,
        writer: FrameSink | None = None,
        image: SparseImage | None = None,
        dump_every_s: float = 0.5,
        time_fn: Callable[[], float] = time.monotonic,
        wall_fn: Callable[[], float] = time.time,
    ) -> None:
        self.inner = inner
        self.writer = writer
        self.image = image
        self.dump_every_s = dump_every_s
        self._frame: Frame | None = None
        self._next_dump = 0.0
        self.t = 0.0
        self._wall = 0.0
        self.frames = 0
        self._tmono = time_fn
        self._wallfn = wall_fn

    @property
    def fd(self) -> int | None:
        return self.inner.fd

    def attach(self) -> str:
        result = self.inner.attach()
        if self._frame is not None:
            self._frame.events.append(("attach", result))
            self._frame.attach_fd.append(self.inner.fd is not None)
        return result

    def alive(self) -> bool:
        result = bool(self.inner.alive())
        if self._frame is not None:
            self._frame.events.append(("alive", result))
        return result

    def close(self) -> None:
        self.inner.close()
        if self._frame is not None:
            self._frame.events.append(("close",))

    def read(self, addr: int, n: int) -> bytes | None:
        data = self.inner.read(addr, n)
        fr = self._frame
        if fr is not None:
            fr.events.append(("read", addr, n, data))
            if data is not None and self.image is not None:
                self.image.apply(addr, data)
        return data

    def clock(self) -> float:
        self._end_frame()
        self.t = self._tmono()
        self._wall = round(self._wallfn() * 1e6) / 1e6
        self._frame = Frame(self.t, self._wall)
        return self.t

    def wall_clock(self) -> float:
        return self._wall

    def now(self) -> float:
        return self.t

    def end(self) -> None:
        self._end_frame()

    def _end_frame(self) -> None:
        fr = self._frame
        if fr is None:
            return
        self._frame = None
        if self.dump_every_s and self.t >= self._next_dump:
            self._next_dump = self.t + self.dump_every_s
            with contextlib.suppress(Exception):
                self._dumps(fr)
        self.frames += 1
        if self.writer is not None:
            self.writer.write_frame(fr)

    def _dump(self, fr: Frame, addr: int, n: int) -> bytes | None:
        data = self.inner.read(addr, n)
        if data is None:
            return None
        fr.events.append(("dump", addr, data))
        if self.image is not None:
            self.image.apply(addr, data)
        return data

    def _dump_pointer_table(self, fr: Frame, addr: int, count: int) -> list[bytes]:
        table = self._dump(fr, addr, 4 * count)
        entities: list[bytes] = []
        if table:
            for ptr in struct.unpack(f"<{count}I", table):
                if _ptr_ok(ptr):
                    entity = self._dump(fr, ptr, self.ENT_DUMP)
                    if entity:
                        entities.append(entity)
        return entities

    def _dumps(self, fr: Frame) -> None:
        if self.inner.fd is None:
            return
        hdr = self._dump(fr, addrs.OVERLAY_ADDR, 0x40)
        if not hdr or hdr[:4] != addrs.OVERLAY_MAGIC:
            return
        if hdr[addrs.OVERLAY_NAME_OFF :].split(b"\0", 1)[0] != addrs.OVERLAY_QUEST.encode():
            return
        self._dump(fr, addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        monsters = self._dump_pointer_table(fr, addrs.MONSTER_TABLE, addrs.MONSTER_TABLE_LEN)
        species = {m[addrs.O_SPECIES] for m in monsters if m[addrs.O_CLASS] == 1}
        entities = list(monsters)
        mgr_bytes = self._dump(fr, addrs.HUNTER_MGR_PTR, 4)
        mgr = struct.unpack("<I", mgr_bytes)[0] if mgr_bytes else 0
        if _ptr_ok(mgr):
            entities += self._dump_pointer_table(fr, mgr + addrs.HUNTER_LIST_OFF, addrs.HUNTER_LIST_LEN)
        self._dump(fr, 0x09A05DC0, 0x09A05F40 - 0x09A05DC0)
        self._dump(fr, addrs.PARTY_BASE, addrs.PARTY_SLOTS * addrs.PARTY_STRIDE)
        self._dump(fr, addrs.LOCAL_CHAR, 0x80)
        self._dump(fr, addrs.COMRADE_NAME, addrs.COMRADE_NAME_LEN)
        local_bytes = self._dump(fr, addrs.LOCAL_PTR_ADDR, 4)
        local_ptr = struct.unpack("<I", local_bytes)[0] if local_bytes else 0
        if _ptr_ok(local_ptr):
            self._dump(fr, local_ptr, 0x40)
        for sp in sorted(species):
            self._dump(fr, addrs.SPECIES_TABLE + sp * addrs.SPECIES_STRIDE, addrs.SPECIES_STRIDE)
        for entity in entities:
            node = struct.unpack_from("<I", entity, addrs.O_NODE)[0]
            if _ptr_ok(node):
                self._dump(fr, node, 0x40)
