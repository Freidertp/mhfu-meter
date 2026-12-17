from __future__ import annotations

import re

try:
    from . import _version
except ImportError:
    _BUILD: object = None
    _VERSION: object = None
else:
    _BUILD = getattr(_version, "BUILD", None)
    _VERSION = getattr(_version, "VERSION", None)

_TAG_RE = re.compile(r"v([1-9][0-9]{0,8})")
_SEMVER_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
_TITLE_RE = re.compile(
    r"MHFU Meter[ \t]+((?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8}))"
    r"[ \t]+\([ \t]*build[ \t]+([1-9][0-9]{0,8})[ \t]*\)",
    re.IGNORECASE,
)
_MAX_TEXT = 1 << 16


def parse_tag(tag: object) -> int | None:
    match = _TAG_RE.fullmatch(tag) if isinstance(tag, str) else None
    return int(match.group(1)) if match else None


def tag_of(build: int | None) -> str:
    return f"v{build}" if build else "dev"


def is_newer(candidate: object, current: object) -> bool:
    return isinstance(candidate, int) and isinstance(current, int) and candidate > current


def parse_semver(text: object) -> tuple[int, int, int] | None:
    match = _SEMVER_RE.fullmatch(text) if isinstance(text, str) else None
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def release_title(semver: str, build: int) -> str:
    return f"MHFU Meter {semver} (build {build})"


def parse_title(text: object) -> tuple[str, int] | None:
    if not isinstance(text, str):
        return None
    match = _TITLE_RE.search(text[:_MAX_TEXT])
    return (match.group(1), int(match.group(2))) if match else None


def release_semver(build: int, *texts: object) -> str | None:
    for text in texts:
        found = parse_title(text)
        if found is not None and found[1] == build:
            return found[0]
    return None


def label_of(semver: str | None, build: int | None) -> str:
    if semver and parse_semver(semver):
        return semver
    return f"build {build}" if build else "dev"


def long_label(semver: str | None, build: int | None) -> str:
    if semver and parse_semver(semver) and build:
        return f"{semver} (build {build})"
    return label_of(semver, build)


BUILD: int | None = _BUILD if isinstance(_BUILD, int) and not isinstance(_BUILD, bool) and _BUILD > 0 else None
VERSION: str | None = _VERSION if BUILD is not None and isinstance(_VERSION, str) and parse_semver(_VERSION) else None
TAG = tag_of(BUILD)
LABEL = VERSION or TAG
