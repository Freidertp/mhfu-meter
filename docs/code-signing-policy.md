# Code signing policy and privacy

The signing status of MHFU Meter releases, the rules a future signed release follows, and the complete list of network
connections the meter makes. It is for users who decide whether to trust the build.

Project: [MHFU Meter](https://github.com/Freidertp/mhfu-meter), a damage meter overlay for Monster Hunter Freedom Unite
running in PPSSPP.

## Status

Releases are not code-signed. Windows SmartScreen can warn when you run a downloaded zip for the first time
([how to proceed](windows.md#smartscreen-warnings)). To check a download, compare the SHA-256 of
`mhfu-meter-windows.zip` with the `.sha256` file and the release notes. Every release is built from this repository by
GitHub Actions (see [release-process.md](release-process.md)).

The workflow [`windows-build.yml`](../.github/workflows/windows-build.yml) contains an optional signing step through
[SignPath](https://about.signpath.io). It runs only for a `push` event (only `main` triggers one) and only when the
repository secret `SIGNPATH_API_TOKEN` and the variables `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG` and
`SIGNPATH_SIGNING_POLICY_SLUG` all exist. They do not exist today, so the step is skipped. Once they do, the workflow
uploads the unsigned build, waits for the signed result, requires `mhfu-meter.exe` to carry a valid signature, and
repeats the smoke test on the signed build. The release notes then state that the release is signed.

## What is signed

Once signing is on: `mhfu-meter.exe`, which also contains the updater helper (the updater runs the same executable with
`--apply-update`). Only binaries built by the workflow above from the source in this repository are signed. Libraries in
the release folder (Qt, Python and others) are signed by their own vendors or not at all, not by this project. Linux
users run the source directly, and nothing is signed there.

## Team roles

- Committers and reviewers: the repository owner, [Freidertp](https://github.com/Freidertp)
- Approvers: the repository owner, [Freidertp](https://github.com/Freidertp)

An approver approves every signing request manually.

## Privacy policy

This program does not transfer any information to other networked systems unless the user or the person installing or
operating it specifically requests it.

The program makes only these network connections:

| Connection | When | Data |
|---|---|---|
| Live link: TCP to the address in `[link] peer`, or a listening socket on `[link] port` (47290 by default) | Only if you configure `listen` or `peer` and a `key`. Off by default. See [link.md](link.md). | Numbers read from your game's memory, sent to the hub or partners you link with. A hub relays it to its other partners. |
| Update check: HTTPS to `api.github.com` for this repository's latest release, and the download of a newer release (GitHub redirects the download to its own storage host) | Windows packaged build only. Periodically while the meter runs ([schedule](internals/updater.md#schedule-and-offer-controllerpy)). On by default; switch off with `enabled = false` in `[update]` ([configuration.md](configuration.md#update)). Never on Linux or from source. | A request for the latest release and its files. No game, player or machine data. A token is sent only if you set one, and only to `api.github.com`. |

The meter has no telemetry, analytics or crash reporting. History, recordings, icons and logs stay on your machine. The
meter reads PPSSPP's memory and, once, your game ISO to extract icons; neither leaves your machine.
