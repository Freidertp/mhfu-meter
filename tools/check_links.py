#!/usr/bin/env python3
import argparse
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent

FENCE_RE = re.compile(r"^\s*(```|~~~)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
INLINE_LINK_RE = re.compile(r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REF_DEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$")
HTML_ATTR_RE = re.compile(r"""<(?:a|img|source)\b[^>]*?\b(?:href|src|srcset)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
HTML_ANCHOR_RE = re.compile(r"""<[a-z]+\b[^>]*?\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "ftp://", "data:")


def tracked_markdown():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    names = [p for p in out.decode("utf-8").split("\0") if p]
    return [p for p in names if p.lower().endswith(".md") and (ROOT / p).is_file()]


def content_lines(text):
    in_fence = False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield n, line


def heading_text(raw):
    text = CODE_SPAN_RE.sub(lambda m: m.group(2), raw)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"(\*\*|__|\*)", "", text)


def slugify(text):
    slug = heading_text(text).strip().lower()
    slug = re.sub(r"[^\w\- ]", "", slug)
    return slug.replace(" ", "-")


def anchors_of(path, cache):
    if path in cache:
        return cache[path]
    found = set()
    seen = {}
    text = path.read_text(encoding="utf-8")
    for _, line in content_lines(text):
        m = HEADING_RE.match(line)
        if m:
            base = slugify(m.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
        found.update(a.lower() for a in HTML_ANCHOR_RE.findall(line))
    cache[path] = found
    return found


def targets_in(text):
    lines = dict(content_lines(text))
    prose = "\n".join(CODE_SPAN_RE.sub("", lines.get(n, "")) for n in range(1, text.count("\n") + 2))
    for m in INLINE_LINK_RE.finditer(prose):
        yield prose.count("\n", 0, m.start(1)) + 1, m.group(1)
    for n, line in enumerate(prose.split("\n"), 1):
        for target in HTML_ATTR_RE.findall(line):
            yield n, target
        m = REF_DEF_RE.match(line)
        if m:
            yield n, m.group(1)


def check_file(rel, cache):
    src = ROOT / rel
    problems = []
    for n, target in targets_in(src.read_text(encoding="utf-8")):
        if target.startswith(EXTERNAL_PREFIXES):
            continue
        path_part, _, fragment = target.partition("#")
        path_part = unquote(path_part.split("?", 1)[0])
        if path_part.startswith("/"):
            dest = ROOT / path_part.lstrip("/")
        elif path_part:
            dest = (src.parent / path_part).resolve()
        else:
            dest = src
        if not dest.exists():
            problems.append((rel, n, f"missing target {target}"))
            continue
        try:
            dest.relative_to(ROOT)
        except ValueError:
            problems.append((rel, n, f"target outside the repository {target}"))
            continue
        is_markdown = dest.is_file() and dest.suffix.lower() == ".md"
        if fragment and is_markdown and unquote(fragment).lower() not in anchors_of(dest, cache):
            problems.append((rel, n, f"missing anchor {target}"))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check that relative links and anchors in the tracked Markdown files resolve."
    )
    ap.add_argument("files", nargs="*", help="Markdown files to check (default: every tracked .md file)")
    args = ap.parse_args(argv)
    files = args.files or tracked_markdown()
    cache: dict[Path, set[str]] = {}
    problems = []
    for rel in files:
        problems += check_file(rel, cache)
    for rel, n, msg in problems:
        print(f"{rel}:{n}: {msg}")
    print(f"{len(files)} file(s) checked, {len(problems)} broken link(s)", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
