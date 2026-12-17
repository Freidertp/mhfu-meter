from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import IO, TYPE_CHECKING, Any, Protocol

from ..version import label_of, parse_tag, release_semver

if TYPE_CHECKING:
    from email.message import Message

Sink = Callable[[bytes], object]
Response = tuple[int, dict[str, str], bytes]

API = "https://api.github.com"
REPO = "Freidertp/mhfu-meter"
ASSET = "mhfu-meter-windows.zip"
SUM_ASSET = ASSET + ".sha256"
MAX_ZIP = 400 << 20
MAX_JSON = 2 << 20
TIMEOUT_S = 30
UA = "mhfu-meter-updater"


class UpdateError(Exception):
    pass


class HttpClient(Protocol):
    def get(self, url: str, headers: dict[str, str], sink: Sink | None = None, limit: int = ...) -> Response: ...


class Release:
    def __init__(
        self,
        tag: str,
        build: int,
        zip_id: int,
        zip_size: int,
        sum_id: int,
        digest: str | None = None,
        semver: str | None = None,
    ) -> None:
        self.tag, self.build, self.zip_id, self.zip_size, self.sum_id = tag, build, zip_id, zip_size, sum_id
        self.digest = digest
        self.semver = semver

    @property
    def label(self) -> str:
        return label_of(self.semver, self.build)

    def __repr__(self) -> str:
        return f"Release({self.tag}, zip {self.zip_size:d} bytes)"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str
    ) -> urllib.request.Request | None:
        return None


class UrllibHttp:
    def __init__(self, timeout: float = TIMEOUT_S) -> None:
        self.timeout = timeout
        self.opener = urllib.request.build_opener(_NoRedirect())

    def get(self, url: str, headers: dict[str, str], sink: Sink | None = None, limit: int = MAX_JSON) -> Response:
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            resp = self.opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
            e.close()
            return e.code, hdrs, b""
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise UpdateError(f"offline ({type(e).__name__})") from None
        with resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            n = 0
            chunks: list[bytes] = []
            while True:
                try:
                    b = resp.read(1 << 16)
                except OSError as e:
                    raise UpdateError(f"download interrupted ({type(e).__name__})") from None
                if not b:
                    break
                n += len(b)
                if n > limit:
                    raise UpdateError("response too large")
                if sink is not None:
                    sink(b)
                else:
                    chunks.append(b)
            return resp.status, hdrs, b"".join(chunks)


class GitHubClient:
    def __init__(self, token: str = "", http: HttpClient | None = None, repo: str = REPO) -> None:
        self._token = (token or "").strip()
        self.http = http or UrllibHttp()
        self.repo = repo

    def __repr__(self) -> str:
        return f"GitHubClient({self.repo})"

    def _headers(self, accept: str, auth: bool = True) -> dict[str, str]:
        h = {"Accept": accept, "User-Agent": UA, "X-GitHub-Api-Version": "2022-11-28"}
        if auth and self._token:
            h["Authorization"] = "Bearer " + self._token
        return h

    def _api_url(self, path: str) -> str:
        return API + "/repos/" + self.repo + path

    def _get(
        self, path: str, accept: str = "application/vnd.github+json", sink: Sink | None = None, limit: int = MAX_JSON
    ) -> bytes:
        url, auth = self._api_url(path), True
        for _ in range(4):
            status, hdrs, body = self.http.get(url, self._headers(accept, auth), sink=sink, limit=limit)
            if status in (301, 302, 303, 307, 308):
                loc = hdrs.get("location") or ""
                nxt = urllib.parse.urljoin(url, loc)
                u = urllib.parse.urlsplit(nxt)
                if u.scheme != "https" or not u.hostname:
                    raise UpdateError("bad redirect")
                auth = auth and u.hostname == "api.github.com"
                url = nxt
                continue
            if status == 200:
                return body
            if status in (401, 403) and hdrs.get("x-ratelimit-remaining") == "0":
                raise UpdateError("rate limited")
            if status == 401:
                raise UpdateError("token rejected (HTTP 401)")
            if status == 404:
                raise UpdateError("no release found (HTTP 404; private repo needs a token)")
            raise UpdateError(f"HTTP {status}")
        raise UpdateError("too many redirects")

    def latest(self) -> Release:
        body = self._get("/releases/latest")
        try:
            d = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise UpdateError("bad release data") from None
        return parse_release(d)

    def checksum(self, rel: Release) -> str:
        body = self._get(f"/releases/assets/{rel.sum_id:d}", accept="application/octet-stream", limit=4096)
        sha = parse_checksum(body)
        if rel.digest and rel.digest != sha:
            raise UpdateError("checksum mismatch")
        return sha

    def download(self, rel: Release, dest: str, expect_sha: str) -> None:
        part = dest + ".part"
        h = hashlib.sha256()
        received = 0
        try:
            with open(part, "wb") as f:

                def sink(b: bytes) -> None:
                    nonlocal received
                    f.write(b)
                    h.update(b)
                    received += len(b)

                self._get(
                    f"/releases/assets/{rel.zip_id:d}",
                    accept="application/octet-stream",
                    sink=sink,
                    limit=min(MAX_ZIP, rel.zip_size),
                )
            if received != rel.zip_size:
                raise UpdateError(f"size mismatch ({received:d} of {rel.zip_size:d} bytes)")
            if h.hexdigest() != expect_sha:
                raise UpdateError("checksum mismatch")
            os.replace(part, dest)
        except OSError as e:
            raise UpdateError(f"cannot save the download ({type(e).__name__})") from None
        finally:
            with contextlib.suppress(OSError):
                os.unlink(part)


def parse_release(d: Any) -> Release:
    if not isinstance(d, dict) or d.get("draft") or d.get("prerelease"):
        raise UpdateError("bad release data")
    tag: Any = d.get("tag_name")
    build = parse_tag(tag)
    if build is None:
        raise UpdateError("bad release tag")
    assets = d.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("bad release data")
    by_name = {a["name"]: a for a in assets if isinstance(a, dict) and isinstance(a.get("name"), str)}
    z, s = by_name.get(ASSET), by_name.get(SUM_ASSET)
    if z is None or s is None:
        raise UpdateError(f"release {tag} has no {ASSET} and checksum")
    zid: Any = z.get("id")
    size: Any = z.get("size")
    sid: Any = s.get("id")
    for v in (zid, size, sid):
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise UpdateError("bad release data")
    if size > MAX_ZIP or z.get("state", "uploaded") != "uploaded":
        raise UpdateError("bad release asset")
    dg = z.get("digest")
    digest = dg[7:].lower() if isinstance(dg, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", dg) else None
    return Release(tag, build, zid, size, sid, digest, release_semver(build, d.get("name"), d.get("body")))


_SHA_RE = re.compile(r"^([0-9a-fA-F]{64})(?:\s+\*?(\S+))?\s*$")


def parse_checksum(body: bytes) -> str:
    try:
        line = body.decode("ascii").strip().splitlines()[0]
    except (UnicodeDecodeError, IndexError):
        raise UpdateError("bad checksum file") from None
    m = _SHA_RE.match(line.strip())
    if not m or (m.group(2) and m.group(2) != ASSET):
        raise UpdateError("bad checksum file")
    return m.group(1).lower()
