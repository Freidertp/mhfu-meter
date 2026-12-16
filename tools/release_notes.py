#!/usr/bin/env python3
from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
HEADING = re.compile(r"^## \[([^\]]+)\]")


def extract_section(text: str, number: int) -> str:
    lines = text.splitlines()
    start = -1
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match and match.group(1).strip() == str(number):
            start = index + 1
            break
    if start < 0:
        return ""
    end = len(lines)
    for index in range(start, len(lines)):
        if lines[index].startswith("## "):
            end = index
            break
    return "\n".join(lines[start:end]).strip()


def build_notes(changelog: str, number: int, sha256: str, commit: str) -> str:
    section = extract_section(changelog, number)
    short = commit.strip()[:7]
    body = section or f"Windows build v{number}."
    footer = f"Commit {short}. SHA-256: {sha256.strip()}" if short else f"SHA-256: {sha256.strip()}"
    return f"{body}\n\n{footer}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the release notes for a build number")
    parser.add_argument("number", type=int)
    parser.add_argument("--sha256", default="", help="contents of the .sha256 file")
    parser.add_argument("--commit", default="", help="commit hash")
    parser.add_argument("--changelog", type=Path, default=CHANGELOG)
    args = parser.parse_args(argv)
    try:
        text = args.changelog.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    sys.stdout.write(build_notes(text, args.number, args.sha256 or "unavailable", args.commit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
