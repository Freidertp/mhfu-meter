from __future__ import annotations

import re

try:
    from ._version import BUILD as _BUILD
except ImportError:
    _BUILD = None

BUILD = _BUILD if isinstance(_BUILD, int) and not isinstance(_BUILD, bool) and _BUILD > 0 else None
TAG = "v%d" % BUILD if BUILD else "dev"

_TAG_RE = re.compile(r"v([1-9][0-9]{0,8})")


def parse_tag(tag):
    m = _TAG_RE.fullmatch(tag) if isinstance(tag, str) else None
    return int(m.group(1)) if m else None


def tag_of(build):
    return "v%d" % build if build else "dev"


def is_newer(candidate, current):
    return isinstance(candidate, int) and isinstance(current, int) and candidate > current
