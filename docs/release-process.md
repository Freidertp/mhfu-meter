# Release process

How a release is numbered, built and published, and what a maintainer does before and after a push. There is no manual
tagging step: a push to `main` that changes shipped files produces a Windows release.

## Versions and build numbers

A release has three identifiers. They have different jobs, so do not mix them up.

| Identifier | Example | Where it comes from | Used for |
|---|---|---|---|
| Version | `1.0.0` | `version` in `pyproject.toml`, chosen by the maintainer | What people read: the gear menu, tray tooltip, update prompt, release title, exe file properties, plain git tag |
| Build number | `25` | `github.run_number + RELEASE_OFFSET`, computed by CI | Update decisions: installed meters compare build numbers as integers |
| Release tag | `v25` | `v` plus the build number | The machine contract with installed meters |

The version is [Semantic Versioning](https://semver.org/spec/v2.0.0.html), `MAJOR.MINOR.PATCH`, starting at 1.0.0
(release 25). Each part is a number from 0 to 65535, because the exe's file version has 16 bits per part. Releases up
to build 24 had no version and were shown as `v24`.

    N = github.run_number + RELEASE_OFFSET

`RELEASE_OFFSET` is 10 in `.github/workflows/windows-build.yml`, because builds up to v10 were published before this
repository existed; run 1 here was v11. The workflow writes `N` and the version into `mhfu_meter/_version.py`
(`BUILD = N`, `VERSION = "X.Y.Z"`, git-ignored) before building, which is how the packaged exe knows both. A checkout
without that file is `dev` and never updates itself.

`github.run_number` counts runs of this workflow. Manual and cancelled runs consume a number, so build numbers can skip
(release 15 was never published, see the [changelog](../CHANGELOG.md)). A re-run keeps its run number. Pushes that do
not start the workflow create no run, so they do not consume one. Before pushing, read the latest run number with
`gh run list --workflow windows-build.yml -L 1 --json number --jq '.[0].number'`. The next build is that number plus
10 plus 1, assuming no other run is in flight. A skipped build number is harmless: only the order matters.

### The tag must stay `v<build>`

Installed meters (v11 to v24, and every later one) read `tag_name` of `/releases/latest`, accept only
`v<positive integer>` and compare the integers. A tag such as `v1.0.0` or `1.0.0` on a release would make those
meters ignore it, and they would never update. So the release tag stays `v25`, and the build number must only grow.
The release title carries the version: `MHFU Meter 1.0.0 (build 25)`. New meters read the version from that title
([internals/updater.md](internals/updater.md#versions-and-tags)).

The publish job also creates a plain lightweight git tag `1.0.0` on the same commit. It is not a release and no meter
reads it; it only lets people find the commit of a version (and feeds the README badge). The tag ruleset covers only
`v*`, so these version tags are not protected by it.

### Choosing the version

The version must be greater than the latest release's version at every release. The build number is separate and may
skip.

| Part | Raise it when |
|---|---|
| MAJOR | The change breaks compatibility: the live link protocol stops working with partners on older releases, saved quest records or `config.toml` are no longer read as before, or a platform or partners on older releases are no longer supported |
| MINOR | New features or visible additions that are backward compatible |
| PATCH | Fixes only, with no new features |

Raising a part resets the lower ones to 0 (1.4.2 to 1.5.0 to 2.0.0). If a release mixes kinds of change, use the
highest one.

### What enforces it

`tools/check_version.py --build N` fails when:

- `version` in `pyproject.toml` is not `MAJOR.MINOR.PATCH`, or a part is above 65535.
- `CHANGELOG.md` has no `## [X.Y.Z]` heading.
- On a push, the version is not greater than the latest release's. The check reads that version from the latest
  release's title (or notes). A re-run of the same build with the same version passes. A legacy latest release titled
  `v24` has no version, so nothing is compared.

It only warns when the heading says `- build M` and M differs from N. It prints `version=`, `tag=` and `title=`, and
`--output FILE` writes them for the workflow. Because the script is in the ignore list below, changing it alone does
not start a release.

Consequence: every push that starts the release workflow must bump the version and add a CHANGELOG section. Without
both, the `Windows release` run fails at the version check and nothing is published (the next push with a bump then
publishes everything since).

## What a push triggers

| Change in the push | `Windows release` workflow | `CI` workflow |
|---|---|---|
| Any file outside the ignore list below | Builds, tests, runs the full CI tier and publishes build `v<N>` (version `X.Y.Z`) | Fast tier runs |
| Only files in the ignore list | Does not start: no build, no release, no run number used | Fast tier runs |
| Manual `workflow_dispatch` of `Windows release` | Builds and runs the full CI tier, never publishes (publish needs a push event) | Called by the release workflow, full tier |
| Weekly schedule (Mondays) or manual `workflow_dispatch` of `CI` | Not started | Full tier |

The ignore list (`paths-ignore` on the push trigger): root `*.md`, `docs/**`, `.github/**`, `LICENSE`, `.editorconfig`,
`.gitignore`, `.pre-commit-config.yaml`, `tools/check_links.py`, `tools/check_public.py`, `tools/check_version.py`.
A skipped push consumes no run number, so numbering stays monotonic and leaves no gap. Changes to the workflow itself
are on the list, so validate them with a manual `workflow_dispatch` run.

The `CI` workflow (`ci.yml`) has no path filter. On every push and pull request it runs the fast tier: lint (including
the link and public-content checks and `zizmor`) and the default tests, without the slow tests. The full tier adds the
slow tests under coverage; it runs weekly, on demand and as part of every release. The job list is in
[internals/testing.md](internals/testing.md#continuous-integration). The `CodeQL` and `Scorecard` workflows scan the
repository separately and do not affect releases.

The lint job installs `.github/requirements-lint.txt` (ruff, mypy, zizmor and their dependencies, with hashes) using
`--require-hashes`. To update it, edit `.github/requirements-lint.in` and run the `uv pip compile` command shown at the
top of the `.txt` file.

## What the release workflow does

`windows-build.yml` has three jobs. `build` runs on `windows-latest` (Python 3.13, 90 minute limit, read-only
permissions). `checks` calls the `CI` workflow with the full tier (lint and the `MHFU_SLOW=1` tests with coverage on
Ubuntu). `publish` runs on `ubuntu-latest`, needs both `build` and `checks`, is the only job with write permissions,
and runs only for a push to `main`. All jobs have least-privilege `permissions` and timeouts, checkouts do not keep
credentials, and every action is pinned to a full commit SHA with a version comment (Dependabot keeps them up to
date). A newer push cancels a run in progress (`concurrency`), so releases go out in order.

`build` steps, in order:

1. Check out the repository and install `packaging/windows/requirements-build.txt` (PyInstaller, PySide6-Essentials,
   pycairo) with `--require-hashes`. That file pins every package and its dependencies to exact versions with hashes
   for Windows x64 and Python 3.13. To update it, edit `packaging/windows/requirements-build.in` and run the
   `uv pip compile` command shown at the top of the `.txt` file.
2. Run the portable unit tests with Qt offscreen: Windows backend, paths, recording stream, link between two engines,
   link reconnect, Qt host and updater.
3. Compute `N` and check the version with `tools/check_version.py` (see "What enforces it"); on a push it first reads
   the latest release with `gh api`. Then write `mhfu_meter/_version.py` with `BUILD = N` and `VERSION = "X.Y.Z"`.
4. Build the one-folder exe with `pyinstaller packaging/windows/mhfu-meter.spec`.
5. Smoke test the Qt demo headless for 3 s, then the built exe running `--demo overlay`: it must still run after 6 s,
   and `meter.log` must have no traceback.
6. Optional signing (see "Signing"): upload the unsigned build, request a signature, replace the build, require a valid
   signature on `mhfu-meter.exe`, and repeat the 6 s smoke test.
7. Zip the build (`mhfu-meter-windows.zip`, single top folder `mhfu-meter/`) and write `mhfu-meter-windows.zip.sha256`
   in `sha256sum` format.
8. Smoke test the update path with `packaging/windows/update_smoke.py`: a good fake release that must install, and a
   broken one that must roll back ([internals/updater.md](internals/updater.md#updater-smoke-test)).
9. Write a CycloneDX SBOM of the Python build environment (the packages PyInstaller bundled from, plus the build
   tools) as `mhfu-meter-windows.cdx.json`.
10. On a push, write the release notes: the `## [X.Y.Z]` section of `CHANGELOG.md`, extracted by
    `tools/release_notes.py`, then a footer line `MHFU Meter X.Y.Z (build N). Commit <sha>. SHA-256: ...`. If the
    build is signed, a line credits SignPath. The workflow appends a "Verify the download"
    part (the SHA-256 and the `gh attestation verify` command) and a short "Install or update" part (new install:
    download the zip, unzip, run `mhfu-meter.exe`; existing installs offer the update themselves).
11. Upload the build folder as a workflow artifact, and on a push the zip, checksum, SBOM and notes as
    `release-assets`.

`publish` downloads `release-assets`, creates two signed attestations with GitHub artifact attestations (Sigstore):
SLSA build provenance for `mhfu-meter-windows.zip`, and an SBOM attestation that links the zip to the SBOM. Then it
runs `gh release create v<N>` titled `MHFU Meter X.Y.Z (build N)` with three assets (`mhfu-meter-windows.zip`,
`mhfu-meter-windows.zip.sha256` and `mhfu-meter-windows.cdx.json`), `--target` the pushed commit and `--latest`. If the
tag already exists it does nothing. It then creates the plain git tag `X.Y.Z` on the same commit through the API, and
fails if that tag already points at another commit.

A release is published only when the Windows build and smoke tests and the full Linux lint and test tier both pass. If
the full tier fails because of a flaky test, use "Re-run failed jobs" on the release run; the run number, and so the
build number, stays the same.

## Releasing

A release commit changes `pyproject.toml`'s `version`, so it is never skipped by the ignore list. A push that starts the
workflow without a version bump and a changelog section fails the release run. Before pushing to `main`:

- [ ] `pyproject.toml` `version` is the new `"X.Y.Z"`, greater than the latest release's (see "Choosing the version").
- [ ] `CHANGELOG.md` has a `## [X.Y.Z] - build N` section for the build this push gets (computed as in "Versions
      and build numbers"), with the Keep a Changelog subsections `Added`, `Changed`, `Fixed`, `Removed`. If the
      section is missing, the version check fails the run.
- [ ] The link list at the bottom of `CHANGELOG.md` has
      `[X.Y.Z]: https://github.com/Freidertp/mhfu-meter/releases/tag/vN` (the tag is the build, not the version).
- [ ] `python3 tools/check_version.py --build N` passes.
- [ ] `python3 -m unittest discover` passes; run it with `MHFU_SLOW=1` for changes to tracking, the link or the UI
      ([internals/testing.md](internals/testing.md)).
- [ ] `ruff check .`, `ruff format --check .`, `mypy`, `python3 tools/check_public.py` and
      `python3 tools/check_links.py` pass.
- [ ] `CI` on the branch is green (fast tier). The release runs the full tier again, so run `MHFU_SLOW=1` locally first
      to avoid a failed release run.
- [ ] Behaviour changes are reflected in the matching document under `docs/` and in the README.

After the push, check that the `Windows release` run is green, that release `v<N>` is titled `MHFU Meter X.Y.Z (build
N)` and has the zip, the `.sha256` file, the `.cdx.json` SBOM and the expected notes, that the git tag `X.Y.Z` exists,
and that `gh attestation verify mhfu-meter-windows.zip --repo Freidertp/mhfu-meter` succeeds for the downloaded zip.

## Verifying a release

Download the assets and, in the same folder, run one of:

    sha256sum -c mhfu-meter-windows.zip.sha256                  # Linux
    Get-FileHash mhfu-meter-windows.zip -Algorithm SHA256       # PowerShell, compare with the .sha256 file

    gh attestation verify mhfu-meter-windows.zip --repo Freidertp/mhfu-meter

The attestation check proves that the zip was built by this repository's release workflow. Releases after v20 have
attestations; v20 and earlier have only the checksum. User-facing steps:
[SECURITY.md](../SECURITY.md#verifying-downloads).

## Repository protections

A ruleset on `main` blocks force pushes and deletion and requires linear history. A ruleset on the tags `v*` blocks
deleting, moving and force-updating release tags; it does not cover the plain version tags (`1.0.0`). Repository
admins can bypass both. Releases are immutable: once published, a release's assets and tag cannot change, so a bad
release is fixed by a new one. Merge commits are disabled for pull requests (squash or rebase). Secret scanning with
push protection, Dependabot alerts and Dependabot security updates are on.

## How installed meters update

Packaged Windows builds check the latest release periodically, verify and stage it, and ask the user before
installing. Schedule, verification and install flow: [internals/updater.md](internals/updater.md). What users see:
[windows.md](windows.md#updates). Linux and source checkouts never update themselves.

## Signing

Releases are unsigned today. Windows SmartScreen can warn on the first run of a downloaded zip; updates installed by
the meter do not trigger it. The workflow contains an optional [SignPath](https://about.signpath.io) step that is off
until the secret `SIGNPATH_API_TOKEN` and the variables `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG` and
`SIGNPATH_SIGNING_POLICY_SLUG` exist. Policy and status: [code-signing-policy.md](code-signing-policy.md).

## Building the exe locally

On Windows with 64-bit Python (the project supports 3.11 or newer; the workflow builds with 3.13), from the repository
root:

```bat
py -3.13 -m venv .venv-win
.venv-win\Scripts\pip install --require-hashes -r packaging\windows\requirements-build.txt
.venv-win\Scripts\pyinstaller packaging\windows\mhfu-meter.spec
```

The result is `dist\mhfu-meter\`. A local build has no `_version.py`, so it is a `dev` build and never self-updates.
The spec lists the themes as hidden imports, because themes are discovered with `pkgutil` at runtime. Add new modules
there if the exe fails with an import error.

## Manual check on Windows

Run this after changes to the Qt host, the Windows backend or the updater, and note PPSSPP's version and renderer.

1. Start the exe with PPSSPP closed: a tray icon, no panel, no console window.
2. Tray, "Show meter now": the panel shows "PPSSPP not running".
3. Load the game. Within 2 s the tray tooltip says "Waiting for quest".
4. Start a quest with a large monster: the panel appears on the screen PPSSPP is on, and clicking it does not take the
   game's keyboard focus.
5. Hit the monster: bars move, tooltips follow the pointer, the local player is bold.
6. Drag the panel and restart: it returns to the same place. Middle-click resets it.
7. Switch PPSSPP to fullscreen with each backend you use: the panel stays on top.
8. Alt-Tab: the panel is not listed.
9. Finish the quest: the result stays 30 s, then the quest log shows. Copy summary and Save PNG work.
10. Close PPSSPP mid-quest: the quest is saved and the panel hides. Reopen PPSSPP: the meter re-attaches.
11. Start a second copy: nothing happens.
12. Read `%LOCALAPPDATA%\mhfu-meter\state\meter.log` for errors.
