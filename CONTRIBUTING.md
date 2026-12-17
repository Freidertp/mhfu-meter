# Contributing

This guide covers the development setup, the checks CI runs and the pull request workflow. Bug reports, recordings of
odd behaviour and pull requests are welcome. Read the [code of conduct](CODE_OF_CONDUCT.md) first.

## Setup

Requirements: Python 3.11 or newer. The core uses only the standard library. The `dev` extra installs ruff and mypy,
pinned to the versions CI uses (`ruff==0.17.7`, `mypy==2.4.1`), plus coverage, `hypothesis` (for the fuzz tests) and
pre-commit.

Linux (GTK panel): install GTK 4, gtk4-layer-shell, PyGObject and pycairo from your distribution. PyGObject comes
from the distribution, so create the virtual environment with access to system packages:

    git clone https://github.com/Freidertp/mhfu-meter.git
    cd mhfu-meter
    python3 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .[dev]
    .venv/bin/python -m mhfu_meter --demo overlay

Windows (Qt panel):

    git clone https://github.com/Freidertp/mhfu-meter.git
    cd mhfu-meter
    py -m venv .venv
    .venv\Scripts\pip install -e .[dev,windows-qt]
    .venv\Scripts\python -m mhfu_meter --demo overlay

`python3 -m mhfu_meter --help` lists every command. `--demo` uses synthetic data, so no game is needed.

Install the git hook. It runs ruff, mypy, `check_public.py` and `check_links.py` before each commit:

    pre-commit install

## Checks

| Command | What it does |
|---|---|
| `python3 -m unittest discover` | Fast default run of `tests/unit`, `tests/integration` and `tests/e2e`. |
| `MHFU_SLOW=1 python3 -m unittest discover` | Full suite including the slow tests. |
| `python3 -m unittest discover -k link` | Only tests whose name matches `link`. |
| `python3 -m unittest discover -s tests/unit -t . -k fuzz` | The property-based fuzz tests of the parsers (about 25 s). Needs `hypothesis`, skipped without it. `MHFU_FUZZ_SCALE=n` raises their budget. |
| `ruff check .` | Lint. |
| `ruff format .` | Format (`ruff format --check .` only reports). |
| `mypy` | Type check of `mhfu_meter/`. |
| `python3 tools/check_public.py` | Repository rules: no comments or docstrings, no personal data, English only. |
| `python3 tools/check_links.py` | Checks that every relative Markdown link and anchor resolves. |

CI has two tiers. Every push and pull request runs lint, format, type and repository checks and the fast default
tests. The full tier (`MHFU_SLOW=1`, with the slow link and tracking tests) runs weekly, on demand and before every
release. Run `MHFU_SLOW=1 python3 -m unittest discover` locally when you change the link, tracking or the UI. The jobs
are listed in [docs/internals/testing.md](docs/internals/testing.md#continuous-integration), which also covers test
tiers and the oracle. Tests that need GTK, PySide6 or local RAM recordings skip themselves when those are missing.
Code that reads untrusted input (the live link, records, config, update metadata, recordings) is covered by fuzz tests, see
[Fuzzing](docs/internals/testing.md#fuzzing). When you add or change such a parser, add its fuzz test, and when a fuzz
test fails, add the concrete input as a plain regression test.

## Code style

- The code contains no comments or docstrings (and no `# type: ignore`, `# noqa` or `# pragma`). Knowledge lives in
  `docs/`: when you change behaviour, change the matching document. `tools/check_public.py` enforces this.
- Every package module starts with `from __future__ import annotations`. Functions are annotated; import types of
  optional dependencies (cairo, gi, PySide6) under `if TYPE_CHECKING:`.
- Match the surrounding code and keep it simple.
- Everything in the repository, UI text included, is in English.
- Never put real player names, addresses, keys or tokens in code, tests or docs. Use `127.0.0.1` and the documentation
  ranges `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`.

## Memory access is read-only

The meter reads emulator memory and must never write to it. Do not add code that writes to the emulator process, signals
it or changes game state. See [docs/internals/memory-access.md](docs/internals/memory-access.md).

## Pull requests

1. Open an issue first for larger changes. Questions and ideas for shared setups go to
   [Discussions](https://github.com/Freidertp/mhfu-meter/discussions).
2. Branch from `main` and keep the change focused. New features and bug fixes must come with tests: a feature with
   tests for its behaviour, a fix with a regression test that fails without it.
3. Run the checks above. Add an entry to [CHANGELOG.md](CHANGELOG.md) under the release the change ships in.
   Maintainers choose the version ([docs/release-process.md](docs/release-process.md#versions-and-build-numbers)).
4. Describe what changed and why in the pull request. CI must be green before merge. Pull requests are squashed or
   rebased onto `main` (merge commits are off, history stays linear).

Issues and pull requests are triaged with labels: `bug`, `enhancement`, `documentation`, `question`,
`good first issue`, `help wanted`, plus area labels `link` (live link), `ui` (panel, themes, overlay), `windows`,
`linux`, `tracking` (damage attribution), `updater`, `ci`, `security` and `accessibility`.

Maintainers handle releases, see [docs/release-process.md](docs/release-process.md).

By contributing you agree that your work is licensed under GPL-3.0-or-later.
