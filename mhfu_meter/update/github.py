from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from ..version import parse_tag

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


class Release:
    def __init__(self, tag, build, zip_id, zip_size, sum_id, digest=None):
        self.tag, self.build, self.zip_id, self.zip_size, self.sum_id = tag, build, zip_id, zip_size, sum_id
        self.digest = digest

    def __repr__(self):
        return "Release(%s, zip %d bytes)" % (self.tag, self.zip_size)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class UrllibHttp:
    def __init__(self, timeout=TIMEOUT_S):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(_NoRedirect())

    def get(self, url, headers, sink=None, limit=MAX_JSON):
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            resp = self.opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
            e.close()
            return e.code, hdrs, b""
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise UpdateError(f"offline ({type(e).__name__})") from None
        with resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            n, chunks = 0, []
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
    def __init__(self, token="", http=None, repo=REPO):
        self._token = (token or "").strip()
        self.http = http or UrllibHttp()
        self.repo = repo

    def __repr__(self):
        return f"GitHubClient({self.repo})"

    def _headers(self, accept, auth=True):
        h = {"Accept": accept, "User-Agent": UA, "X-GitHub-Api-Version": "2022-11-28"}
        if auth and self._token:
            h["Authorization"] = "Bearer " + self._token
        return h

    def _api_url(self, path):
        return API + "/repos/" + self.repo + path

    def _get(self, path, accept="application/vnd.github+json", sink=None, limit=MAX_JSON):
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
            raise UpdateError("HTTP %d" % status)
        raise UpdateError("too many redirects")

    def latest(self):
        body = self._get("/releases/latest")
        try:
            d = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise UpdateError("bad release data") from None
        return parse_release(d)

    def checksum(self, rel):
        body = self._get("/releases/assets/%d" % rel.sum_id, accept="application/octet-stream", limit=4096)
        sha = parse_checksum(body)
        if rel.digest and rel.digest != sha:
            raise UpdateError("checksum mismatch")
        return sha

    def download(self, rel, dest, expect_sha):
        part = dest + ".part"
        h = hashlib.sha256()
        n = [0]
        try:
            with open(part, "wb") as f:

                def sink(b):
                    f.write(b)
                    h.update(b)
                    n[0] += len(b)

                self._get(
                    "/releases/assets/%d" % rel.zip_id,
                    accept="application/octet-stream",
                    sink=sink,
                    limit=min(MAX_ZIP, rel.zip_size),
                )
            if n[0] != rel.zip_size:
                raise UpdateError("size mismatch (%d of %d bytes)" % (n[0], rel.zip_size))
            if h.hexdigest() != expect_sha:
                raise UpdateError("checksum mismatch")
            os.replace(part, dest)
        except OSError as e:
            raise UpdateError(f"cannot save the download ({type(e).__name__})") from None
        finally:
            try:
                os.unlink(part)
            except OSError:
                pass


def parse_release(d):
    if not isinstance(d, dict) or d.get("draft") or d.get("prerelease"):
        raise UpdateError("bad release data")
    tag = d.get("tag_name")
    build = parse_tag(tag)
    if build is None:
        raise UpdateError("bad release tag")
    assets = d.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("bad release data")
    by_name = {a.get("name"): a for a in assets if isinstance(a, dict)}
    z, s = by_name.get(ASSET), by_name.get(SUM_ASSET)
    if z is None or s is None:
        raise UpdateError(f"release {tag} has no {ASSET} and checksum")
    zid, size, sid = z.get("id"), z.get("size"), s.get("id")
    for v in (zid, size, sid):
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise UpdateError("bad release data")
    if size > MAX_ZIP or z.get("state", "uploaded") != "uploaded":
        raise UpdateError("bad release asset")
    dg = z.get("digest")
    digest = dg[7:].lower() if isinstance(dg, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", dg) else None
    return Release(tag, build, zid, size, sid, digest)


_SHA_RE = re.compile(r"^([0-9a-fA-F]{64})(?:\s+\*?(\S+))?\s*$")


def parse_checksum(body):
    try:
        line = body.decode("ascii").strip().splitlines()[0]
    except (UnicodeDecodeError, IndexError):
        raise UpdateError("bad checksum file") from None
    m = _SHA_RE.match(line.strip())
    if not m or (m.group(2) and m.group(2) != ASSET):
        raise UpdateError("bad checksum file")
    return m.group(1).lower()
