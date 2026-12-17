import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import version
from mhfu_meter.update import github as G
from mhfu_meter.update import install as I
from tests.support.fuzz_strategies import deep, json_values, scalars

HEX64 = "0123456789abcdef" * 4


def asset(name, ident, size=1000, **extra):
    return dict({"name": name, "id": ident, "size": size, "state": "uploaded"}, **extra)


bad_scalars = st.one_of(scalars, st.sampled_from([0, -1, 1 << 70, 2**31, True, [], {}, [1], {"a": 1}, 1.5]))
tags = st.one_of(
    st.integers(0, 10**10).map(lambda n: f"v{n}"),
    st.sampled_from(["v1", "v23", "v0", "v01", "dev", "V3", "v1.2", "v 3", "v٣", "v9999999999", ""]),
    bad_scalars,
)


@st.composite
def releases(draw):
    zip_asset = asset(G.ASSET, draw(bad_scalars), draw(bad_scalars))
    sum_asset = asset(G.SUM_ASSET, draw(bad_scalars))
    if draw(st.booleans()):
        zip_asset["id"], sum_asset["id"] = draw(st.integers(1, 10**6)), draw(st.integers(1, 10**6))
    if draw(st.booleans()):
        zip_asset["size"] = draw(st.integers(0, G.MAX_ZIP + 2))
    if draw(st.booleans()):
        zip_asset["digest"] = draw(
            st.one_of(
                st.just("sha256:" + HEX64),
                st.just("sha256:" + HEX64.upper()),
                st.text(max_size=80),
                bad_scalars,
            )
        )
    if draw(st.integers(0, 4)) == 0:
        zip_asset["state"] = draw(bad_scalars)
    assets = [
        zip_asset,
        sum_asset,
        *draw(
            st.lists(
                st.one_of(st.dictionaries(st.sampled_from(["name", "id"]), bad_scalars, max_size=2), bad_scalars),
                max_size=3,
            )
        ),
    ]
    draw(st.randoms()).shuffle(assets)
    rel = {
        "tag_name": draw(tags),
        "assets": draw(st.one_of(st.just(assets), bad_scalars, json_values())),
        "draft": draw(st.sampled_from([False, False, False, True, None, 0])),
        "prerelease": draw(st.sampled_from([False, False, False, True, None])),
    }
    for key in list(rel):
        if draw(st.integers(0, 15)) == 0:
            del rel[key]
    return rel


def check_release(test, rel):
    test.assertIsInstance(rel, G.Release)
    test.assertEqual(rel.build, version.parse_tag(rel.tag))
    test.assertTrue(rel.zip_id > 0 and rel.sum_id > 0 and 0 < rel.zip_size <= G.MAX_ZIP)
    test.assertTrue(rel.digest is None or (len(rel.digest) == 64 and rel.digest == rel.digest.lower()))
    repr(rel)


class Release(unittest.TestCase):
    @fuzz.budget(300)
    @given(st.one_of(releases(), json_values()))
    def test_parse_release_only_raises_update_errors(self, doc):
        try:
            rel = G.parse_release(doc)
        except G.UpdateError:
            return
        check_release(self, rel)

    @fuzz.budget(300)
    @given(
        st.one_of(
            releases().map(lambda r: json.dumps(r).encode()),
            st.binary(max_size=200),
            deep(1, 25000),
            json_values().map(lambda v: json.dumps(v).encode()),
        )
    )
    def test_latest_from_arbitrary_bodies(self, body):
        client = G.GitHubClient(http=FakeHttp([(200, {}, body)]))
        try:
            rel = client.latest()
        except G.UpdateError:
            return
        check_release(self, rel)

    @fuzz.budget(200)
    @given(
        st.one_of(
            st.integers(), st.text(max_size=12), st.none(), st.binary(max_size=4), st.lists(st.integers(), max_size=2)
        )
    )
    def test_tag_helpers(self, tag):
        build = version.parse_tag(tag)
        self.assertTrue(build is None or (isinstance(build, int) and build > 0))
        if build is not None:
            self.assertEqual(version.tag_of(build), tag)
        self.assertIsInstance(version.is_newer(tag, 5), bool)
        self.assertIsInstance(version.is_newer(5, tag), bool)

    @fuzz.budget(200)
    @given(st.integers(1, 999999999))
    def test_tag_round_trip(self, build):
        self.assertEqual(version.parse_tag(version.tag_of(build)), build)


checksum_bodies = st.one_of(
    st.binary(max_size=150),
    st.builds(
        lambda h, sep, name, tail: (h + sep + name + tail).encode(),
        st.one_of(st.just(HEX64), st.just(HEX64.upper()), st.text(alphabet="0123456789abcdefABCDEFg", max_size=70)),
        st.sampled_from(["", " ", "  ", "\t", " *", "  *", "\n"]),
        st.sampled_from(["", G.ASSET, "other.zip", G.ASSET + "x", "a b"]),
        st.sampled_from(["", "\n", "\r\n", "\n\n", "\nsecond line", " \n"]),
    ),
)


class Checksum(unittest.TestCase):
    @fuzz.budget(600)
    @given(checksum_bodies)
    def test_parse_checksum(self, body):
        try:
            sha = G.parse_checksum(body)
        except G.UpdateError:
            return
        self.assertEqual(len(sha), 64)
        self.assertEqual(sha, sha.lower())
        self.assertTrue(set(sha) <= set("0123456789abcdef"))

    @fuzz.budget(200)
    @given(
        st.binary(min_size=32, max_size=32),
        st.sampled_from(["", " " + G.ASSET, "  *" + G.ASSET]),
        st.sampled_from(["", "\n", "\r\n"]),
    )
    def test_checksum_round_trip(self, raw, name, end):
        self.assertEqual(G.parse_checksum((raw.hex() + name + end).encode()), raw.hex())


class FakeHttp:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def get(self, url, headers, sink=None, limit=0):
        self.calls.append((url, dict(headers)))
        if not self.replies:
            return 200, {}, b"{}"
        status, hdrs, body = self.replies.pop(0)
        return status, hdrs, body


locations = st.one_of(
    st.sampled_from(
        [
            "https://api.github.com/repos/x/y",
            "https://objects.githubusercontent.com/a",
            "https://evil.example/a",
            "http://api.github.com/a",
            "//evil.example/a",
            "/relative/path",
            "ftp://x/y",
            "https://",
            "https://api.github.com.evil.example/a",
            "https://user@evil.example/a",
            "",
        ]
    ),
    st.text(max_size=30),
)
replies = st.tuples(
    st.sampled_from([200, 301, 302, 303, 307, 308, 401, 403, 404, 500, 0, 999]),
    st.dictionaries(
        st.sampled_from(["location", "x-ratelimit-remaining"]),
        st.one_of(locations, st.sampled_from(["0", "5"])),
        max_size=2,
    ),
    st.binary(max_size=30),
)


class Requests(unittest.TestCase):
    @fuzz.budget(400)
    @given(st.lists(replies, max_size=8), st.one_of(st.just(""), st.just("tok123456")))
    def test_redirects_are_bounded_and_never_leak_the_token(self, rs, token):
        http = FakeHttp(rs)
        client = G.GitHubClient(token=token, http=http)
        try:
            body = client._get("/releases/latest")
        except G.UpdateError:
            pass
        else:
            self.assertIsInstance(body, bytes)
        self.assertLessEqual(len(http.calls), 4)
        for url, headers in http.calls:
            host = G.urllib.parse.urlsplit(url).hostname
            if host != "api.github.com":
                self.assertNotIn("Authorization", headers, url)
                self.assertTrue(url.startswith("https://"), url)
            if token:
                self.assertNotIn(token, url)

    @fuzz.budget(150)
    @given(st.lists(replies, max_size=4), st.one_of(st.none(), st.just(HEX64), st.text(max_size=70)))
    def test_checksum_fetch(self, rs, digest):
        client = G.GitHubClient(http=FakeHttp(rs))
        rel = G.Release("v5", 5, 1, 10, 2, digest)
        try:
            sha = client.checksum(rel)
        except G.UpdateError:
            return
        self.assertEqual(len(sha), 64)


def zip_bytes(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries:
            with contextlib.suppress(ValueError):
                z.writestr(name, data)
    return buf.getvalue()


zip_names = st.one_of(
    st.sampled_from(
        [
            "mhfu-meter/mhfu-meter.exe",
            "mhfu-meter/_internal/lib.dat",
            "mhfu-meter/_internal/",
            "mhfu-meter/../x",
            "../mhfu-meter/x",
            "/mhfu-meter/x",
            "C:/x",
            "mhfu-meter\\_internal\\a",
            "mhfu-meter/a:b",
            "other/x",
            "mhfu-meter",
            "",
            "mhfu-meter//x",
            "mhfu-meter/./x",
            "mhfu-meter/" + "d/" * 40 + "f",
        ]
    ),
    st.text(max_size=20).map(lambda s: "mhfu-meter/" + s),
    st.text(max_size=20),
)


class Archive(unittest.TestCase):
    @fuzz.budget(120)
    @given(st.lists(st.tuples(zip_names, st.binary(max_size=20)), max_size=6))
    def test_safe_extract_stays_inside(self, entries):
        with tempfile.TemporaryDirectory() as d:
            zp = Path(d) / "u.zip"
            zp.write_bytes(zip_bytes(entries))
            dest = Path(d) / "out" / "dest"
            try:
                build = I.safe_extract(zp, dest)
            except I.InstallError:
                pass
            else:
                self.assertTrue(build.is_relative_to(dest))
            for root, dirs, files in os.walk(Path(d)):
                for n in [*dirs, *files]:
                    self.assertTrue(Path(root, n).resolve().is_relative_to(Path(d).resolve()))

    @fuzz.budget(150)
    @given(st.binary(max_size=300), st.integers(0, 40))
    def test_damaged_archives(self, noise, cut):
        raw = zip_bytes([("mhfu-meter/mhfu-meter.exe", b"x" * 50), ("mhfu-meter/_internal/a", b"y")])
        data = bytearray(raw)
        for i, b in enumerate(noise):
            data[(i * 7919 + b) % len(data)] ^= b
        with tempfile.TemporaryDirectory() as d:
            zp = Path(d) / "u.zip"
            zp.write_bytes(bytes(data[: len(data) - cut]))
            with contextlib.suppress(I.InstallError):
                I.safe_extract(zp, Path(d) / "dest")


class State(unittest.TestCase):
    @fuzz.budget(200)
    @given(st.one_of(st.binary(max_size=100), json_values().map(lambda v: json.dumps(v).encode()), deep(1, 25000)))
    def test_load_state_always_returns_the_expected_shape(self, data):
        with tempfile.TemporaryDirectory() as d:
            dirs = I.Dirs(d)
            dirs.state_file.parent.mkdir(parents=True)
            dirs.state_file.write_bytes(data)
            s = I.load_state(dirs)
            self.assertIsInstance(s["bad"], list)
            self.assertTrue(all(isinstance(b, int) and not isinstance(b, bool) for b in s["bad"]))
            self.assertIsInstance(s["boot"], dict)
            self.assertIsInstance(s["installed"], dict)


if __name__ == "__main__":
    unittest.main()
