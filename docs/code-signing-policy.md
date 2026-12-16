# Code signing policy

Project: [MHFU Meter](https://github.com/Freidertp/mhfu-meter), a damage meter overlay for Monster Hunter Freedom Unite
running in PPSSPP.

Status: releases are not signed yet. This policy describes how signing will work once the project obtains a
certificate (for example through the SignPath Foundation program).

## What is signed

The Windows release of MHFU Meter: `mhfu-meter.exe`, which also contains the updater helper (the updater re-runs the same
executable with `--apply-update`). Only binaries built by the GitHub Actions workflow
[`windows-build.yml`](../.github/workflows/windows-build.yml) from the source code in this repository are signed.
Third-party libraries in the release folder (Qt, Python and others) are not signed by this project. Linux users run the
source directly and nothing is signed there.

## Team roles

- Committers and reviewers: the repository owner, [Freidertp](https://github.com/Freidertp)
- Approvers: the repository owner, [Freidertp](https://github.com/Freidertp)

Every release signing request is approved manually by an approver.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.

Specifically, the program makes only these network connections:

1. The optional live link between two meters. It is off by default, and only connects to the peer address the user
   configures (or accepts the partner's connection on the port the user enables, TCP 47290 by default). See
   [link.md](link.md).
2. In the Windows build, the update check against the GitHub Releases of this repository
   (`api.github.com`), at start and every 3 hours, plus the download of a newer release. It sends no game, player or
   machine data. It is on by default and can be turned off with `enabled = false` in the `[update]` section of
   `config.toml` (`%APPDATA%\mhfu-meter\config.toml`). Builds run from source and Linux builds never check for updates.

No telemetry, analytics or crash reports are sent anywhere. Everything else (history, recordings, icons, logs) stays on
the user's machine.
