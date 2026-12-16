# Contributing

Thanks for helping. Bug reports, recordings of odd behaviour and pull requests are all welcome.

## Setup

Requirements: Python 3.11 or newer. The core is standard library only.

Linux (overlay): install GTK 4, gtk4-layer-shell, PyGObject and pycairo from your distribution, then:

    git clone https://github.com/Freidertp/mhfu-meter.git
    cd mhfu-meter
    python3 -m mhfu_meter --demo overlay

Windows (overlay):

    py -m venv .venv
    .venv\Scripts\pip install PySide6-Essentials pycairo ruff
    .venv\Scripts\python -m mhfu_meter --demo overlay

`python3 -m mhfu_meter --help` lists every command. `--demo` uses synthetic data, so no game is needed.

## Tests and lint

    python3 -m unittest discover
    ruff check .
    python3 tools/check_public.py

The full suite takes about 20 minutes. The slow end-to-end tests need local RAM recordings and skip themselves when
those are missing. While working, run only the modules you touch, for example `python3 -m unittest tests.test_link -v`.
See `docs/internals/testing.md`.

## Code style

- The code contains no comments or docstrings. Explanations belong in `docs/internals/`. `tools/check_public.py` enforces this.
- Match the surrounding code and keep it simple.
- Everything in the repository, UI text included, is in English.
- Never put real player names, addresses, keys or tokens in code, tests or docs.

## Memory access is read-only

The meter reads emulator memory and must never write to it. Do not add code that writes to the emulator process or
changes game state.

## Pull requests

1. Open an issue first for larger changes.
2. Branch from `main`, keep the change focused, add or update tests.
3. Make sure the tests for the modules you touched, `ruff check .` and `tools/check_public.py` pass.
4. Describe what changed and why in the pull request. CI must be green before merge.

By contributing you agree that your work is licensed under GPL-3.0-or-later.
