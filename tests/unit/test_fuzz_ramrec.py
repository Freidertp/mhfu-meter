import gzip
import itertools
import os
import tempfile
import unittest
import zlib

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import ramrec


def sized_values(n):
    return st.binary(min_size=n, max_size=n)


@st.composite
def frames(draw):
    events = []
    fds = []
    for _ in range(draw(st.integers(0, 6))):
        kind = draw(st.sampled_from(["read", "read", "dump", "attach", "alive", "close"]))
        addr = draw(st.sampled_from([0x09000000, 0x09000100, 0x09A5F300, 0, 0xFFFFFFFF, 0x08800000]))
        if kind == "read":
            n = draw(st.sampled_from([0, 1, 4, 8, 40, 0x40]))
            events.append(("read", addr, n, draw(st.one_of(st.none(), sized_values(n)))))
        elif kind == "dump":
            events.append(("dump", addr, draw(st.binary(max_size=40))))
        elif kind == "attach":
            events.append(("attach", draw(st.sampled_from(ramrec.ATTACH_CODES))))
            fds.append(draw(st.booleans()))
        elif kind == "alive":
            events.append(("alive", draw(st.booleans())))
        else:
            events.append(("close",))
    t = draw(st.floats(allow_nan=False, width=64))
    wall = draw(st.integers(-(10**13), 10**16)) / 1e6
    return ramrec.Frame(t, wall, events, fds)


frame_lists = st.lists(frames(), max_size=12)
cuts = st.lists(st.integers(0, 5000), max_size=10)


def pieces(data, cut):
    points = sorted({c % (len(data) + 1) for c in cut} | {0, len(data)})
    return [data[a:b] for a, b in itertools.pairwise(points)]


def feed_all(pieces_):
    dec = ramrec.StreamDecoder()
    out = []
    for p in pieces_:
        try:
            out.extend(dec.feed(p))
        except ramrec.StreamError as e:
            out.extend(e.frames)
            return out, True
        assert dec.pending <= sum(len(x) for x in pieces_)
    return out, False


def damaged(data, hits):
    buf = bytearray(data)
    for pos, x in hits:
        if buf:
            buf[pos % len(buf)] ^= x
    return bytes(buf)


class StreamRoundTrip(unittest.TestCase):
    @fuzz.budget(200)
    @given(frame_lists, cuts)
    def test_encode_then_decode(self, frs, cut):
        data = ramrec.encode_frames(frs)
        self.assertEqual(ramrec.decode_frames(data), frs)
        got, failed = feed_all(pieces(data, cut))
        self.assertFalse(failed)
        self.assertEqual(got, frs)

    @fuzz.budget(100)
    @given(frame_lists, st.integers(1, 40))
    def test_truncated_stream_yields_a_prefix(self, frs, drop):
        data = ramrec.encode_frames(frs)
        got = ramrec.decode_frames(data[: max(0, len(data) - drop)])
        self.assertEqual(got, frs[: len(got)])


class StreamDecoderHostile(unittest.TestCase):
    @fuzz.budget(400)
    @given(st.binary(max_size=400), cuts)
    def test_arbitrary_bytes(self, data, cut):
        whole, failed_whole = feed_all([data])
        chunked, failed_chunked = feed_all(pieces(data, cut))
        self.assertEqual(repr(whole), repr(chunked))
        self.assertEqual(failed_whole, failed_chunked)

    @fuzz.budget(150)
    @given(frame_lists, st.lists(st.tuples(st.integers(0, 4000), st.integers(1, 255)), max_size=6), cuts)
    def test_damaged_valid_stream(self, frs, hits, cut):
        data = damaged(ramrec.encode_frames(frs), hits)
        whole, failed_whole = feed_all([data])
        chunked, failed_chunked = feed_all(pieces(data, cut))
        self.assertEqual(repr(whole), repr(chunked))
        self.assertEqual(failed_whole, failed_chunked)
        for fr in whole:
            self.assertIsInstance(fr.t, float)
            self.assertIsInstance(fr.wall, float)
            for ev in fr.events:
                self.assertIn(ev[0], ("read", "dump", "attach", "alive", "close"))

    @fuzz.budget(100)
    @given(st.integers(1, 2000), st.integers(0, 255))
    def test_long_varints_do_not_hang(self, count, byte):
        data = bytes([byte | 0x80]) * count
        self.assertEqual(ramrec.StreamDecoder().feed(data), [])
        self.assertEqual(ramrec.StreamDecoder().feed(data + b"\x01"), [])

    @fuzz.budget(300)
    @given(
        st.binary(min_size=8, max_size=8),
        st.one_of(st.integers(0, 1 << 70), st.integers(0, 1 << 3000)),
        st.one_of(st.integers(0, 6), st.integers(0, 1 << 70)),
        st.binary(max_size=60),
    )
    def test_structured_frame_bodies(self, head, wall, count, tail):
        body = bytearray(head)
        ramrec._put_varint(body, wall)
        ramrec._put_varint(body, count)
        body += tail
        data = bytearray()
        ramrec._put_varint(data, len(body))
        data += body
        feed_all([bytes(data)])


class Image(unittest.TestCase):
    @fuzz.budget(300)
    @given(
        st.lists(
            st.tuples(st.integers(-(1 << 40), 1 << 40), st.binary(max_size=9000)),
            max_size=6,
        ),
        st.integers(-(1 << 40), 1 << 40),
        st.one_of(st.integers(-5, 9000), st.just(1 << 40)),
    )
    def test_apply_read_matches_a_byte_model(self, writes, addr, n):
        img = ramrec.SparseImage()
        model = {}
        for a, data in writes:
            img.apply(a, data)
            for i, byte in enumerate(data):
                model[(a & 0x3FFFFFFF) + i] = byte
        got = img.read(addr, n)
        base = addr & 0x3FFFFFFF
        if n <= 0 or n > 20000:
            if n <= 0:
                self.assertIsNone(got)
            return
        want = [model.get(base + i) for i in range(n)]
        if None in want:
            self.assertIsNone(got)
        else:
            self.assertEqual(got, bytes(want))


class RecordingFiles(unittest.TestCase):
    def read(self, frames_bin, meta):
        with tempfile.TemporaryDirectory() as d:
            if frames_bin is not None:
                with open(os.path.join(d, "frames.bin.gz"), "wb") as f:
                    f.write(frames_bin)
            if meta is not None:
                with open(os.path.join(d, "meta.json"), "wb") as f:
                    f.write(meta)
            rd = ramrec.open_recording(d)
            self.assertIsInstance(rd.meta, dict)
            try:
                return list(rd.frames())
            except FileNotFoundError:
                return None

    @fuzz.budget(150)
    @given(st.one_of(st.none(), st.binary(max_size=300)), st.one_of(st.none(), st.binary(max_size=100)))
    def test_arbitrary_files(self, frames_bin, meta):
        self.read(frames_bin, meta)

    @fuzz.budget(150)
    @given(
        frame_lists,
        st.lists(st.tuples(st.integers(0, 4000), st.integers(1, 255)), max_size=4),
        st.integers(0, 30),
        st.sampled_from([b"{}", b"[]", b"null", b'{"complete": true}', b"\xff\xfe", b"[" * 100000]),
    )
    def test_damaged_recordings(self, frs, hits, cut, meta):
        raw = gzip.compress(ramrec.encode_frames(frs))
        data = damaged(raw, hits)
        data = data[: max(0, len(data) - cut)]
        self.read(data, meta)

    @fuzz.budget(100)
    @given(frame_lists)
    def test_valid_recording_reads_back(self, frs):
        z = zlib.compressobj(5, zlib.DEFLATED, 31)
        raw = z.compress(ramrec.encode_frames(frs)) + z.flush()
        self.assertEqual(self.read(raw, b"{}"), frs)


if __name__ == "__main__":
    unittest.main()
