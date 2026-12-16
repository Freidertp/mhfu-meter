#!/usr/bin/env python3
import argparse
import ast
import hashlib
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BLOCKED_WORD_HASHES = {
    "94e5e5118236a3d0",
    "aa31804ed7c81be9",
    "fd1bdb14dd3544c9",
    "0306015b906e526f",
    "7b583026d10150a5",
    "eda7a59466adce3a",
}

BLOCKED_PATHS = (
    "from-monster-session/",
    "recordings/",
    "captures/",
    "previews/",
    "dist/",
    "build/",
    ".backup-",
    "SPEC.md",
    "notes-from-monster-session.md",
)

ALLOWED_IPS = {"127.0.0.1", "0.0.0.0", "1.2.3.4", "10.0.0.2", "255.255.255.255"}
ALLOWED_IP_PREFIXES = ("192.0.2.", "198.51.100.", "203.0.113.")

SPANISH_WORDS = {
    "para",
    "que",
    "con",
    "los",
    "las",
    "una",
    "por",
    "del",
    "cuando",
    "está",
    "jugador",
    "medidor",
    "daño",
    "también",
    "pero",
    "como",
    "esto",
    "esta",
    "hay",
    "puede",
    "sin",
    "según",
    "solo",
    "sólo",
    "ahora",
    "entre",
    "sobre",
    "porque",
    "aquí",
}
SPANISH_OK_FILES = {"tests/test_kitchen.py", "tools/check_public.py"}

TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".toml",
    ".yml",
    ".yaml",
    ".cfg",
    ".ini",
    ".sh",
    ".service",
    ".spec",
    ".css",
    ".json",
    ".html",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    "",
}

IP_RE = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
HOME_RE = re.compile(r"(/home/[a-z_][\w-]*|/Users/[\w-]+|[A-Za-z]:\\\\?Users\\\\?[\w-]+)")
SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|gho_[A-Za-z0-9]{20,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16})"
)
APPLE_FONT_RE = re.compile(r"SF ?UI|San Francisco|SFUIDisplay|SFPro", re.IGNORECASE)
WORD_RE = re.compile(r"[^\W\d_]+")


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def word_hash(w):
    return hashlib.sha256(w.lower().encode("utf-8")).hexdigest()[:16]


def python_comment_findings(path, src):
    found = []
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, SyntaxError) as e:
        return [(0, f"cannot tokenize: {e}")]
    for t in toks:
        if t.type != tokenize.COMMENT:
            continue
        row = t.start[0]
        if row == 1 and t.string.startswith("#!"):
            continue
        if row <= 2 and re.match(r"#.*coding[:=]", t.string):
            continue
        found.append((row, "comment: " + t.string[:60]))
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [*found, (e.lineno or 0, "syntax error")]
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.append((body[0].lineno, "docstring"))
    return found


def text_findings(rel, text):
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for w in WORD_RE.findall(line):
            if word_hash(w) in BLOCKED_WORD_HASHES:
                found.append((n, "personal name"))
        for m in IP_RE.finditer(line):
            ip = m.group(0)
            if "version" in line.lower():
                continue
            if (
                all(int(g) <= 255 for g in m.groups())
                and ip not in ALLOWED_IPS
                and not ip.startswith(ALLOWED_IP_PREFIXES)
            ):
                found.append((n, "IP address " + ip))
        for m in EMAIL_RE.finditer(line):
            found.append((n, "email " + m.group(0)))
        for m in HOME_RE.finditer(line):
            found.append((n, "absolute home path " + m.group(0)))
        if SECRET_RE.search(line):
            found.append((n, "secret-like token"))
        if APPLE_FONT_RE.search(line) and rel != "tools/check_public.py":
            found.append((n, "Apple font reference"))
        if rel not in SPANISH_OK_FILES:
            words = [w.lower() for w in WORD_RE.findall(line)]
            hits = [w for w in words if w in SPANISH_WORDS]
            if len(set(hits)) >= 2 or any(c in line for c in "¿¡"):
                found.append((n, "Spanish text? " + ", ".join(hits[:4])))
    return found


def check(files):
    problems = []
    for rel in files:
        if rel.startswith(BLOCKED_PATHS):
            problems.append((rel, 0, "path must not be published"))
            continue
        p = ROOT / rel
        if not p.is_file():
            continue
        if p.suffix.lower() in {".ttf", ".otf"} and "archivo" not in p.name.lower():
            problems.append((rel, 0, "unexpected font file"))
        if p.suffix.lower() not in TEXT_SUFFIXES and p.name not in {"LICENSE", "run.sh"}:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if p.suffix == ".py" or text.startswith("#!/usr/bin/env python"):
            problems += [(rel, n, msg) for n, msg in python_comment_findings(rel, text)]
        if rel in ("LICENSE", "assets/fonts/OFL.txt"):
            continue
        problems += [(rel, n, msg) for n, msg in text_findings(rel, text)]
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check the tracked tree is fit to publish: no comments or docstrings "
        "in Python, no personal names, addresses, paths, secrets, Apple "
        "fonts or Spanish text."
    )
    ap.add_argument("files", nargs="*", help="files to check (default: every tracked file)")
    ap.add_argument("--list", action="store_true", help="print the files that would be published")
    args = ap.parse_args(argv)
    files = args.files or tracked_files()
    if args.list:
        print("\n".join(files))
    problems = check(files)
    for rel, n, msg in problems:
        print("%s:%d: %s" % (rel, n, msg))
    print("%d file(s) checked, %d problem(s)" % (len(files), len(problems)), file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
