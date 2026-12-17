#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mhfu_meter.version import parse_semver, parse_tag, parse_title, release_title, tag_of

PYPROJECT = ROOT / "pyproject.toml"
CHANGELOG = ROOT / "CHANGELOG.md"
MAX_PART = 65535
HEADING = re.compile(r"^## \[([^\]]+)\](?:[ \t]+-[ \t]+build[ \t]+([0-9]+))?[ \t]*$", re.MULTILINE)


class Result:
    def __init__(self, version: str, build: int) -> None:
        self.version, self.build = version, build
        self.errors: list[str] = []
        self.warnings: list[str] = []

    @property
    def tag(self):
        return tag_of(self.build)

    @property
    def title(self):
        return release_title(self.version, self.build)

    @property
    def ok(self):
        return not self.errors


def read_version(pyproject):
    data = tomllib.loads(pyproject)
    project = data.get("project")
    value = project.get("version") if isinstance(project, dict) else None
    return value if isinstance(value, str) else ""


def previous_release(texts):
    for text in texts:
        found = parse_title(text)
        if found is not None:
            return found
    return None


def changelog_build(changelog, version):
    for match in HEADING.finditer(changelog):
        if match.group(1).strip() == version:
            return True, (int(match.group(2)) if match.group(2) else None)
    return False, None


def check(version, build, changelog, previous=()):
    result = Result(version, build)
    parts = parse_semver(version)
    if parts is None:
        result.errors.append(f"pyproject.toml version {version!r} is not MAJOR.MINOR.PATCH")
    elif max(parts) > MAX_PART:
        result.errors.append(f"version {version} has a part above {MAX_PART}, which Windows file versions cannot hold")
    if parse_tag(tag_of(build)) != build:
        result.errors.append(f"build {build!r} does not make a valid release tag")
    found, heading_build = changelog_build(changelog, version)
    if not found:
        result.errors.append(f"CHANGELOG.md has no ## [{version}] section")
    elif heading_build is not None and heading_build != build:
        result.warnings.append(f"CHANGELOG.md says ## [{version}] - build {heading_build}, but this is build {build}")
    prev = previous_release(previous)
    if prev is not None and parts is not None:
        prev_version, prev_build = prev
        prev_parts = parse_semver(prev_version)
        if prev_build == build:
            if prev_version != version:
                result.errors.append(f"build {build} was already released as {prev_version}")
        elif prev_build > build:
            result.errors.append(f"the latest release is build {prev_build}, newer than build {build}")
        elif prev_parts is not None and parts <= prev_parts:
            result.errors.append(f"version {version} must be greater than the latest release {prev_version}")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check the release version and print its tag and title")
    parser.add_argument("--build", type=int, required=True, help="release build number")
    parser.add_argument("--previous", action="append", default=[], help="title or notes of the latest release")
    parser.add_argument("--previous-file", type=Path, help="file with the title and notes of the latest release")
    parser.add_argument("--pyproject", type=Path, default=PYPROJECT)
    parser.add_argument("--changelog", type=Path, default=CHANGELOG)
    parser.add_argument("--output", type=Path, help="append version, tag and title as key=value lines to this file")
    args = parser.parse_args(argv)
    try:
        version = read_version(args.pyproject.read_text(encoding="utf-8"))
        changelog = args.changelog.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    previous = list(args.previous)
    if args.previous_file:
        with contextlib.suppress(OSError):
            previous.append(args.previous_file.read_text(encoding="utf-8", errors="replace"))
    result = check(version, args.build, changelog, previous)
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)
    for e in result.errors:
        print(f"error: {e}", file=sys.stderr)
    if not result.ok:
        return 1
    lines = f"version={result.version}\ntag={result.tag}\ntitle={result.title}\n"
    if args.output:
        with args.output.open("a", encoding="utf-8") as f:
            f.write(lines)
    sys.stdout.write(lines)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
