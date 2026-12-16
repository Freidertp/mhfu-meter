from __future__ import annotations

import re

try:
    from . import _version
except ImportError:
    _BUILD: object = None
else:
    _BUILD = getattr(_version, "BUILD", None)

BUILD: int | None = _BUILD if isinstance(_BUILD, int) and not isinstance(_BUILD, bool) and _BUILD > 0 else None
TAG = f"v{BUILD}" if BUILD else "dev"

_TAG_RE = re.compile(r"v([1-9][0-9]{0,8})")


def parse_tag(tag: object) -> int | None:
    match = _TAG_RE.fullmatch(tag) if isinstance(tag, str) else None
    return int(match.group(1)) if match else None


def tag_of(build: int | None) -> str:
    return f"v{build}" if build else "dev"


def is_newer(candidate: object, current: object) -> bool:
    return isinstance(candidate, int) and isinstance(current, int) and candidate > current
