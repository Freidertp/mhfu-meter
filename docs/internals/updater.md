# Windows auto-updater

Code: `mhfu_meter/version.py`, `mhfu_meter/update/github.py`, `update/install.py`, `update/controller.py`; exe entry point
`packaging/windows/meter_main.py`; CI `.github/workflows/windows-build.yml`; smoke test `packaging/windows/update_smoke.py`;
tests `tests/unit/test_update.py`. User-facing description: [../windows.md](../windows.md).

The updater exists only in the packaged Windows build. Linux and source checkouts never update themselves.

## Versions and tags

* The release number is the GitHub Actions run number of the Windows build workflow plus 10 (`RELEASE_OFFSET`: builds up
  to v10 predate this repository). CI writes `mhfu_meter/_version.py` containing `BUILD = <number>` (the file is
  git-ignored) before building. `pyproject.toml` carries the same number. See [../release-process.md](../release-process.md).
* The release tag is `v<BUILD>` (`v13`). `version.parse_tag` accepts only `v` plus a positive integer without leading
  zero (at most 9 digits); `dev`, `v0`, `v1.2` and `13` are rejected.
* A checkout without `_version.py` has `BUILD = None`, tag `dev`, and never updates. `is_newer(candidate, current)` is
  true only for two integers with `candidate > current`.
* The link protocol hello carries the tag in `ver` (see [live-link-protocol.md](live-link-protocol.md)).

## When the updater runs (`controller.enabled`)

All of: platform `win32`, running frozen (PyInstaller), `BUILD` is set, and `[update] enabled` is not `false`. The Qt
host (`ui/qt_app.py`) builds the updater from `cfg.update`; the demo and Linux never do. An updater failure never stops
the meter.

## Releases and assets

On every green push to `main`, the workflow publishes release `v<BUILD>` with two assets:

| Asset | Content |
|---|---|
| `mhfu-meter-windows.zip` | The one-folder build, with a single top folder `mhfu-meter/` (`mhfu-meter.exe`, `_internal/`). |
| `mhfu-meter-windows.zip.sha256` | `sha256sum` format: `<64 hex>  mhfu-meter-windows.zip`. |

The release notes carry the commit and the SHA-256 (see [../release-process.md](../release-process.md) for how the notes
are produced). The publish step skips a tag that already exists. A newer push
cancels a build still running (workflow `concurrency`), so releases go out in order.

## Check (`github.py`)

* The client reads only `GET https://api.github.com/repos/<REPO>/releases/latest`. `REPO` is a constant in
  `update/github.py`; drafts and pre-releases are not returned by GitHub's "latest" and are rejected again by
  `parse_release`.
* `parse_release` requires a valid tag, both assets, positive integer ids and size, size at most 400 MiB, and asset state
  `uploaded`. If GitHub reports a `digest` (`sha256:<hex>`) for the zip, it must equal the `.sha256` asset.
* The token is **optional**: `[update] token` is sent as `Authorization: Bearer ...` only to `api.github.com`. With an
  empty token requests are anonymous, which is enough for a public repository. A token is only needed for a private
  fork. The token never appears in error text or `repr`.
* Redirects are followed manually (up to 3): only `https`, and the token is dropped on any host other than
  `api.github.com`. Asset downloads are redirected by GitHub to a signed storage URL; that hop carries no token.
* Errors are short strings: `offline (...)`, `download interrupted`, `response too large`, `rate limited` (403/401 with
  `x-ratelimit-remaining: 0`), `token rejected (HTTP 401)`, `no release found (HTTP 404; private repo needs a token)`,
  `HTTP <n>`.
* Downloads go to `<dest>.part`, are limited to the announced size, and must match the announced size and the SHA-256
  before the file is renamed into place.

## Schedule and offer (`controller.py`)

| Constant | Value |
|---|---|
| First check | 20 s after start |
| Regular interval | 3 h |
| Retry after a failed check | 15 min |
| Busy statuses (never offer or install) | `quest`, `ended` |

`check_once()` never raises. A check does, in order: refuse if not a packaged build or if the exe runs from the updater's
own folder under `%LOCALAPPDATA%\mhfu-meter`; ask for the latest release; if it is newer than the running build, not
marked bad, and not already staged: require the install folder to be writable, fetch and verify the checksum, clean
`updates\` of other versions, download (reusing a complete matching zip), extract safely, back up the running build, delete
the zip, and mark the version "ready". Log line: `v13 downloaded and verified`.

`Offer` is the pure state machine: `ready` is the newest verified staged build; `later()` hides that version until the next
start or a newer version; `start_install(status)` fails mid-quest. Qt host: the title bar shows `Update v13` and the tray
menu `Install update (v13)`; either asks "Install update v13?" (Install / Later). After a failed check only the tray
tooltip says `Update check failed`. A version that was rolled back (`bad` in `update.json`) is never offered again.

### Safe extraction (`install.safe_extract`)

Rejects entries that are absolute, contain `..` or a drive part, are symlinks, or are outside the top folder
`mhfu-meter`; refuses more than 1 GiB unzipped; requires `mhfu-meter.exe` and `_internal\` in the result. Only the build's
own top-level items (`mhfu-meter.exe`, `_internal`) are ever copied, moved or deleted in the user's folder; anything else
there (the user's own files) is left alone.

## File layout

Everything the updater writes is under `%LOCALAPPDATA%\mhfu-meter\` (`Dirs.local`), never in `%APPDATA%` (config and
quests) and never changes the user's own files:

```
<install>\mhfu-meter.exe, <install>\_internal\     where the user unzipped it; stays put
%LOCALAPPDATA%\mhfu-meter\
    updates\v13.zip                  verified download (deleted after extraction)
    updates\v13\mhfu-meter\          extracted, staged build
    updates\apply.json               the helper's plan
    versions\v12\                    copy of the build that was running before (rollback source and helper)
    state\update.json                updater state
    state\meter.log                  log (also the helper's, which has no console)
```

`update.json` keys: `bad` (sorted build numbers never to offer), `boot` (`build, pid, healthy, fails, t`),
`installed` (`build, prev_build, prev_dir, t`, and `rolled_back_from` after a rollback). Writes are atomic.

## Install and swap

A running exe cannot be overwritten on Windows, so the running meter never replaces itself.

1. **Prepare** (background, at check time): download, verify, extract, and copy the running build to
   `versions\<current tag>` (other copies there are deleted).
2. **Install** (user clicks Install): the meter writes `updates\apply.json` and starts
   `versions\v12\mhfu-meter.exe --apply-update apply.json` detached (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`, no
   std handles) and quits. The known-good old build is the helper. Plan keys: `wait_pid`, `install`, `new_dir`,
   `new_build`, `prev_dir`, `prev_build`, `args` (the original command line, passed to the restarted meter).
3. **Helper** (`install.apply`): waits up to 60 s for the old process to exit (else `failed`: update cancelled); runs
   `swap_in`; records `installed` in `update.json`; starts the new exe and watches it.

`swap_in(install, src)` is all or nothing: copy the new items next to the target (same volume, folder
`.mhfu-update-new`), move the current items into `.mhfu-update-old`, move the new ones into place; on any error restore the
old items and remove the temp folders. File operations are retried up to 10 times at 0.5 s because antivirus or the
just-exited process can hold files.

If the swap itself fails (not the build's fault) the old meter is restarted and the version is offered again later.

## Health and rollback

* **Healthy** means the new start has been alive 15 s (`HEALTHY_S`, a timer in the meter) or exited cleanly
  (`controller.clean_exit`). It is recorded in `update.json` (`boot.healthy`).
* **Helper watch**: the helper starts the new exe and watches for up to 45 s. A build that exits before reporting
  healthy, or is still running after the watch time without reporting (for example stuck on a loader error box, then it
  is terminated), counts as failed. It tries twice (`ATTEMPTS = 2`). If both fail, the helper marks the build bad,
  swaps `versions\v12` back in, clears the boot record, and starts the previous build (`rolled_back`). Success deletes
  the staged folder (`installed`).
* **Boot record** (`controller.boot` at every packaged start): records `build`, `pid`, `healthy=false`. If the previous
  record is for the same build, was never healthy and its process is gone, `fails` is incremented. At `fails >= 2` for the
  installed build with a previous build available, the meter starts a pure-rollback helper (plan with `new_build = null`,
  `bad_build`) and exits. This covers crashes that happen after the helper stopped watching.
* A rolled-back build is in `bad` and is never offered again.

## Blocked launches (Smart App Control, App Control policies)

Windows can refuse to start a freshly installed unsigned exe (`OSError` with `winerror 4551`, `1260`, `5`). All launches
by the updater go through `install.start`: first `subprocess.Popen`, then on any `OSError` a shell launch
(`os.startfile`, `shell_open`), which counts as a normal user launch. Both are injectable (`spawn_fn`, `shell_fn`).

* **New exe blocked after a successful swap**: the helper tries the shell. A shell launch cannot be watched (no pid), so
  the install counts as done (`installed`) and the boot record covers later crashes. If the shell fails too, the helper
  shows a message box (`message_box`, title `MHFU Meter`): "MHFU Meter was updated to vN. Windows blocked the automatic
  restart. Open MHFU Meter again.", clears the boot record, deletes the staged folder, and exits with code 0 (outcome
  `blocked`). This is not a failed start: nothing is marked bad, no rollback runs, `installed` stays at the new build and
  the backup stays in `versions\`. A manual start records a normal boot and, once healthy, finalizes the update.
* **Restart of the old build blocked** (swap failed, or after a rollback): same fallback and message box, worded for that
  case.
* **`updated to vN`**: `boot_healthy` logs `mhfu-meter update: updated to vN` exactly once per update (flag
  `installed.announced`), on the helper-started and the manual path alike. Never after a rollback.
* **The helper itself blocked** (copy in `versions\vN\` under `%LOCALAPPDATA%`): `launch_apply` also falls back to the
  shell; if that fails too it raises, `Updater._install` logs `cannot start the installer`, re-enables the offer, and
  the running meter keeps running. Nothing was swapped, so no update is lost and nothing is bricked. If the helper
  starts and is killed later, the old meter has already exited and the user must start it manually; the install folder
  is then either fully old or fully new (`swap_in` is all or nothing).

## Command line entry points (`meter_main.py`)

| Arguments | Behaviour |
|---|---|
| `--apply-update <plan.json>` | This copy is the update helper (`helper_main`); returns 0 unless the result was `failed`, 2 on a bad plan. |
| `--update-selftest <dir>` | CI only: check and stage the fake release in `<dir>` (`DirClient`), then hand over to the helper as a real install would. No UI. |
| anything else | Record the start (`controller.boot`), run the normal CLI (no arguments = `auto`), record a clean exit. |

The windowed exe has no console: `sys.stdout`/`sys.stderr` are redirected to `state\meter.log` (appended) when absent.
Helper log lines (`installed v...`, `rolled back to v...`, `v... exited during startup`) go there.

## CI (`windows-build.yml`)

Trigger: push to `main` and manual dispatch. Runner `windows-latest`, Python 3.13, `contents: write` permission (publishing
uses the workflow's own `GITHUB_TOKEN`; no secret). Steps:

1. Install `pyinstaller`, `PySide6-Essentials`, `pycairo`.
2. Unit tests: the portable subset (Windows backend, paths, stream, live link, Qt host, updater) with Qt offscreen.
3. Write `mhfu_meter\_version.py` with the release number (run number + 10).
4. `pyinstaller packaging/windows/mhfu-meter.spec` (one-folder, windowed).
5. Smoke test the Qt host headless (`python -m mhfu_meter.ui.qt_app --demo --text qt --seconds 3`).
6. Smoke test the built exe: `mhfu-meter.exe --demo overlay` must still be running after 6 s and `meter.log` must contain
   no `Traceback`.
7. Zip (`mhfu-meter/` as top folder) and write the `.sha256`.
8. Updater smoke test (below).
9. Upload the build folder as a workflow artifact; on push to `main`, `gh release create v<run>` with the zip and checksum
   (`--latest`), skipping a tag that already exists.

### Updater smoke test (`update_smoke.py`)

Run as `python packaging/windows/update_smoke.py dist\mhfu-meter <work dir>` with `LOCALAPPDATA` and `APPDATA` pointing
to empty temp folders. It exercises the real exe and the real helper against fake local releases (no network):

1. Copy the build to `<work>\inst\mhfu-meter` (stands for the user's folder).
2. **Good update**: fake release `v999999` = the same build plus a marker file in `_internal`. `--update-selftest` checks,
   stages and hands over; the test waits for `installed.build == 999999` and a healthy boot, and checks the marker is
   in place and exactly one backup exists in `versions\`.
3. **Broken update**: fake release `v1000000` whose `mhfu-meter.exe` is `whoami.exe` (exits at once). The helper must try it
   twice, roll back, restart the previous build (healthy), mark `1000000` bad, and the original exe bytes must be back.
4. `meter.log` must contain `installed v999999` and `rolled back to v`, and no `Traceback`.

## Configuration

```toml
[update]
enabled = true     # false = never check
token = ""         # optional GitHub token; leave empty for a public repository
```

## Building locally

See the developer notes in [../windows.md](../windows.md). The spec lists hidden imports (`mhfu_meter.ui.qt_app`,
`mem_win`, `ui.win_overlay`, `link`, `merge`, `update.*`, and every theme module, since themes are discovered with
`pkgutil`), bundles `mhfu_meter/assets/fonts` and `ui/style.css`, and excludes unused Qt modules and `gi`.
