# Release process

Every push to `main` produces a Windows release. There is no manual tagging step.

## Numbering

Release numbers are plain integers shown as `v<N>`. The Windows updater compares them as numbers, so they must only grow.

    N = github.run_number + 10

`RELEASE_OFFSET` in `.github/workflows/windows-build.yml` is 10 because builds up to v10 were published before this
repository went public; run 1 here was v11. `pyproject.toml` carries the same number as its static `version`. The
workflow bakes `N` into `mhfu_meter/_version.py` (`BUILD = N`, git-ignored) before building, which is how the packaged
exe knows its own version. A checkout without that file is `dev` and never updates itself.

## What the workflow does

`windows-build.yml` runs on every push to `main` (and on manual dispatch) in a `build` job on `windows-latest`:

1. Installs PyInstaller, PySide6-Essentials and pycairo, and runs the portable unit tests with Qt offscreen.
2. Computes `N`, writes `_version.py`, builds the one-folder exe with `packaging/windows/mhfu-meter.spec`.
3. Smoke tests: the Qt demo headless for 3 s, the built exe running `--demo overlay` for 6 s with no traceback in
   `meter.log`, and the full update path with a fake local release (good update, broken update that must roll back).
4. Zips the build (`mhfu-meter-windows.zip`, single top folder `mhfu-meter/`) and writes `mhfu-meter-windows.zip.sha256`.
5. Writes the release notes: the CHANGELOG section `## [N]`, extracted by `tools/release_notes.py`, followed by the
   commit and the SHA-256.
6. A separate `publish` job, the only one with `contents: write`, creates release `v<N>` with both files if it does not
   exist yet.

A newer push cancels a build still running (workflow `concurrency`), so releases go out in order. The workflow is
independent of the CI workflow and runs only its own Windows tests, so a push whose Linux CI fails can still be
released. Keep `main` green.

## Releasing

Before pushing to `main`:

- [ ] `CHANGELOG.md` has a `## [N]` section for the number this push will get (the last release plus one, assuming no
      other build is in flight), using the Keep a Changelog subsections `Added`, `Changed`, `Fixed`, `Removed`.
- [ ] `pyproject.toml` `version` is `"N"`.
- [ ] `python3 -m unittest discover` passes; run `MHFU_SLOW=1` for changes to tracking, the link or the UI.
- [ ] `ruff check .`, `ruff format --check .`, `mypy` and `python3 tools/check_public.py` pass.
- [ ] CI on the branch is green.
- [ ] User-visible behaviour changes are reflected in the matching document under `docs/` and in the README.

After the push, check that the Actions run is green and that release `v<N>` has the zip, the `.sha256` file and the
expected notes.

## How installed meters update

Packaged Windows builds check `GET /repos/<owner>/<repo>/releases/latest` on GitHub 20 s after start and every 3 hours.
A newer release is downloaded, verified against its `.sha256` asset (and GitHub's digest when present), extracted safely
next to a backup of the running build and staged. The user is asked before anything is installed, and nothing is offered
during a quest. Installing swaps the build through a helper process (the previous build), restarts the meter and rolls
back automatically after crashed starts. Checks can be switched off with `[update] enabled = false`. Linux and source
checkouts never update themselves. Full description: [internals/updater.md](internals/updater.md).

## Signing

Binaries are unsigned. Windows SmartScreen may warn on first install of a downloaded zip; updates installed by the
meter do not trigger it. Every release ships a SHA-256 checksum and is built from the repository by GitHub Actions. The
signing plan is in [code-signing-policy.md](code-signing-policy.md). The workflow contains an optional signing step
that stays off until the repository has the required secrets and variables.
