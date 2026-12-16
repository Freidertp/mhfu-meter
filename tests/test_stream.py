import gzip
import os
import random
import tempfile
import unittest

from mhfu_meter.mem_replay import ReplayMemory, replay
from mhfu_meter.ramrec import (
    FrameDecoder,
    FrameEncoder,
    RecordingWriter,
    StreamDecoder,
    StreamError,
    TeeSink,
    decode_frames,
    encode_frames,
    open_recording,
)
from mhfu_meter.ramsynth import synthesize
from tests.capture_adapter import samples as hitlog_samples
from tests.test_ramrec import ROOT, rand_frames


def same(a, b):
    assert len(a) == len(b), (len(a), len(b))
    for x, y in zip(a, b):
        assert (x.t, x.events, x.attach_fd) == (y.t, y.events, y.attach_fd)
        assert abs(x.wall - y.wall) < 1e-6


class StreamDecoderTests(unittest.TestCase):
    def test_aliases(self):
        from mhfu_meter import ramrec

        self.assertIs(ramrec._Encoder, FrameEncoder)
        self.assertIs(ramrec._Decoder, FrameDecoder)

    def test_random_splits_and_bytewise(self):
        frames = rand_frames(60)
        data = encode_frames(frames)
        same(frames, decode_frames(data))
        rnd = random.Random(3)
        for _ in range(5):
            sd, got, pos = StreamDecoder(), [], 0
            while pos < len(data):
                k = rnd.randrange(1, 700)
                got += sd.feed(data[pos : pos + k])
                pos += k
            self.assertEqual(sd.pending, 0)
            same(frames, got)
        sd, got = StreamDecoder(), []
        for i in range(len(data)):
            got += sd.feed(data[i : i + 1])
        same(frames, got)

    def test_pending_partial_tail(self):
        data = encode_frames(rand_frames(3))
        sd = StreamDecoder()
        self.assertEqual(sd.feed(data[:-5]) and len(sd.feed(b"")), 0)
        self.assertGreater(sd.pending, 0)
        self.assertEqual(len(sd.feed(data[-5:])), 1)
        self.assertEqual(sd.pending, 0)

    def test_corrupt_body(self):
        frames = rand_frames(3)
        enc = FrameEncoder()
        good = enc.encode(frames[0])
        bad = bytes([5]) + b"\x01" * 5
        with self.assertRaises(StreamError):
            StreamDecoder().feed(good + bad)
        self.assertTrue(issubclass(StreamError, ValueError))

    def test_corrupt_frame_mid_file_keeps_frames_before_it(self):
        frames = rand_frames(30)
        raw = encode_frames(frames[:20]) + bytes([5]) + b"\x01" * 5 + encode_frames(frames[20:])
        with self.assertRaises(StreamError) as cm:
            StreamDecoder().feed(raw)
        self.assertEqual(len(cm.exception.frames), 20)
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "frames.bin.gz"), "wb") as fh:
                fh.write(gzip.compress(raw))
            got = list(open_recording(d).frames())
        same(got, frames[:20])


class Good:
    def __init__(self):
        self.frames, self.closed = [], None

    def write_frame(self, fr):
        self.frames.append(fr)

    def close(self, summary=None):
        self.closed = summary


class Bad:
    def write_frame(self, fr):
        raise OSError("peer gone")

    def close(self, summary=None):
        raise OSError("peer gone")


class NoClose:
    def write_frame(self, fr):
        pass


class TeeTests(unittest.TestCase):
    def test_failing_sink_is_dropped(self):
        g, b = Good(), Bad()
        t = TeeSink(b, g, NoClose())
        fr = rand_frames(3)
        for f in fr:
            t.write_frame(f)
        t.close({"a": 1})
        self.assertEqual(g.frames, fr)
        self.assertEqual(g.closed, {"a": 1})
        self.assertEqual(len(t.failed), 1)
        self.assertIs(t.failed[0][0], b)
        self.assertIn("peer gone", t.failed[0][1])

    def test_truncated_file_keeps_whole_frames(self):
        frames = rand_frames(40)
        with tempfile.TemporaryDirectory() as d:
            w = RecordingWriter(d)
            for f in frames:
                w.write_frame(f)
            w.close()
            with open(os.path.join(d, "frames.bin.gz"), "rb") as fh:
                raw = gzip.decompress(fh.read())
            full = decode_frames(raw)
            cut = len(encode_frames(frames[:25])) + 3
            sd = StreamDecoder()
            self.assertEqual(len(sd.feed(raw[:cut])), 25)
            self.assertEqual(len(full), 40)


class ReplayFramesTests(unittest.TestCase):
    @unittest.skipUnless(
        os.path.exists(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl")),
        "local capture data not present",
    )
    def test_frames_equal_dir(self):
        sams = list(hitlog_samples(os.path.join(ROOT, "captures", "hitlog-2p-cephadrome-part1.jsonl")))[:400]
        with tempfile.TemporaryDirectory() as d:
            rd = os.path.join(d, "r")
            synthesize(sams, rd)
            a = replay(rd)
            frames = list(open_recording(rd).frames())
            b = replay(None, frames=frames)
            self.assertEqual(a.final_snapshot, b.final_snapshot)
            self.assertEqual(a.frames, b.frames)
            rm = ReplayMemory(None, frames=iter(frames), meta={"x": 1})
            self.assertEqual(rm.meta, {"x": 1})
            c = replay(None, frames=decode_frames(encode_frames(frames)))
            self.assertEqual(a.final_snapshot, c.final_snapshot)


if __name__ == "__main__":
    unittest.main()
