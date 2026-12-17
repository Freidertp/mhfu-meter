# Windows auto-updater

Design of the updater in the packaged Windows build: how it finds, verifies, stages and installs a release, and how it
recovers from a bad one. It is for contributors who change `mhfu_meter/update/` or the release pipeline. What users see
is in [../windows.md](../windows.md#updates).

| Part | File |
|---|---|
| Version parsing | `mhfu_meter/version.py` |
| GitHub client, release parsing, verified download | `mhfu_meter/update/github.py` |
| Extraction, backup, swap, helper, rollback, boot records | `mhfu_meter/update/install.py` |
| Schedule, offer state machine, boot hooks | `mhfu_meter/update/controller.py` |
| Exe entry point | `packaging/windows/meter_main.py` |
| End-to-end smoke test | `packaging/windows/update_smoke.py` |
| Unit tests | `tests/unit/test_update.py` |

Linux and source checkouts never update themselves.

## Versions and tags

- A release has a semantic version (`X.Y.Z`, from `pyproject.toml`) and a build number
  `github.run_number + RELEASE_OFFSET`. CI writes `mhfu_meter/_version.py` (`BUILD = <N>`, `VERSION = "X.Y.Z"`,
  git-ignored) before building. See [../release-process.md](../release-process.md#versions-and-build-numbers).
- The tag is `v<BUILD>`. `version.parse_tag` accepts `v` plus a positive integer without a leading zero, at most 9
  digits. `dev`, `v0`, `v1.2` and `13` are rejected. This is the regression constraint: installed meters (v11 to v24)
  parse the latest release's `tag_name` this way, so a release tag must stay `v<int>` or those meters stop updating.
- A checkout without `_version.py` has `BUILD = None`, tag `dev`, and never updates. `is_newer(candidate, current)` is
  true only for two integers with `candidate > current`. Offers and comparisons use the build integer only; the
  semantic version is never compared by the updater (`tools/check_version.py` compares it at release time).
- `version.VERSION` is the baked semantic version (None if missing or malformed) and `version.LABEL` is what the UI
  shows: `VERSION` if baked, else the tag (`v24`), else `dev`. `long_label` gives `1.0.0 (build 25)`.
- For an offered release the updater learns its version from the release title, or else the notes, which match
  `MHFU Meter X.Y.Z (build N)` (`parse_title`, `release_semver`). `N` must equal the tag's build, otherwise the text is
  ignored and the label falls back to `build N`. The UI then shows `Update 1.0.1` (tooltip `Build 26`), the tray item
  "Install update (1.0.1)" and the prompt "Install update 1.0.1 (build 26)?". Meters up to release 24 do not read the
  title and keep showing `vN`.
- The live link hello carries the tag in `ver` ([live-link-protocol.md](live-link-protocol.md)), not the version.

## When the updater runs

`controller.enabled` requires all of: platform `win32`, a frozen (PyInstaller) process, `BUILD` set, and
`[update] enabled` not `false`. The Qt host builds the updater from the config, except in `--demo`. An updater failure
never stops the meter. The boot record (see below) is independent of `[update] enabled`. It runs on every packaged start
that has a release number.

## Release assets

The workflow publishes release `v<N>` (titled `MHFU Meter X.Y.Z (build N)`) with two assets:

| Asset | Content |
|---|---|
| `mhfu-meter-windows.zip` | The one-folder build with a single top folder `mhfu-meter/` (`mhfu-meter.exe`, `_internal/`). |
| `mhfu-meter-windows.zip.sha256` | `sha256sum` format: `<64 hex>  mhfu-meter-windows.zip`. |

## Update flow

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Checking: 20 s after start, then every 3 h
    Checking --> Idle: no newer release, or version marked bad
    Checking --> Retry: check failed
    Retry --> Checking: after 15 min
    Checking --> Staged: downloaded, verified, extracted, backup made
    Staged --> Offered: status not quest or ended
    Offered --> Staged: Later (hidden until a newer release or restart)
    Offered --> Applying: Install, meter writes apply.json and exits
    Applying --> Installed: helper swaps, new build healthy
    Applying --> Blocked: new build cannot be started
    Applying --> RolledBack: new build fails twice
    Installed --> [*]
    Blocked --> [*]: user starts the meter by hand
    RolledBack --> [*]: previous build runs, bad version never offered again
```

```mermaid
sequenceDiagram
    participant M as Meter (old build)
    participant G as GitHub
    participant H as Helper (versions\vOLD)
    participant N as New build
    M->>G: GET /releases/latest
    G-->>M: tag, asset ids, sizes, digest
    M->>G: GET checksum asset, then zip asset
    M->>M: verify size and SHA-256, extract, copy running build to versions\
    Note over M: user clicks Install (not during a quest)
    M->>H: start --apply-update apply.json, then exit
    H->>H: wait for the old pid, swap_in
    H->>N: start
    N->>N: healthy after 15 s, or clean exit
    H->>H: watch up to 45 s, delete staged folder
```

## Check (`github.py`)

- The client reads only `GET https://api.github.com/repos/Freidertp/mhfu-meter/releases/latest` (constant `REPO`) with
  the `User-Agent` `mhfu-meter-updater`, timeout 30 s. Drafts and pre-releases are rejected by `parse_release`.
- `parse_release` requires a valid tag, both assets, positive integer ids and size, a zip size of at most 400 MiB
  (`MAX_ZIP`), and asset state `uploaded`. JSON responses are capped at 2 MiB. If GitHub reports a `digest`
  (`sha256:<64 hex>`) for the zip, it must equal the `.sha256` asset, else `checksum mismatch`.
- The token is optional. `[update] token` is sent as `Authorization: Bearer ...` only to `api.github.com`. Redirects are
  followed by hand (at most 3, `https` only), and the token is dropped on any other host. Asset downloads redirect to
  GitHub's storage host, without a token. The token never appears in `repr` or error text.
- Errors are short strings: `offline (...)`, `download interrupted`, `response too large`, `rate limited` (401 or 403
  with `x-ratelimit-remaining: 0`), `token rejected (HTTP 401)`,
  `no release found (HTTP 404; private repo needs a token)`, `HTTP <n>`.
- A download goes to `<dest>.part`, is limited to the announced size, and is renamed into place only if the size and
  the SHA-256 match.

## Schedule and offer (`controller.py`)

| Constant | Value |
|---|---|
| `FIRST_CHECK_S` | 20 s after start |
| `CHECK_EVERY_S` | 3 h after a successful check |
| `RETRY_S` | 15 min after a failed check |
| `BUSY_STATUSES` | `quest`, `ended`: nothing is offered or installed |

`check_once()` never raises. In order, a check:

1. Refuses if the process is not a packaged build, or if the exe runs from a folder under `%LOCALAPPDATA%\mhfu-meter`
   (the updater's own folder).
2. Fetches the latest release. If it is not newer, is marked bad, or is already staged, the check ends.
3. Requires the install folder to be writable.
4. Fetches the checksum, empties `updates\` of everything except this version and `apply.json`, and downloads the zip (a
   complete matching zip left by an earlier run is reused).
5. Extracts it safely, copies the running build to `versions\<current tag>`, deletes the zip, and marks the version
   ready. Log line: `v13 downloaded and verified`.

`Offer` is the pure state machine. `ready` is the newest verified staged build. `later()` hides that version until a
newer one is staged or the meter restarts. `start_install(status)` refuses while the status is `quest` or `ended`. In
the Qt host, the title bar shows `Update X.Y.Z` and the tray menu shows "Install update (X.Y.Z)"; both open "Install
update X.Y.Z (build N)?" with Install and Later. After a failed check only the tray tooltip says "Update check failed".

### Safe extraction (`install.safe_extract`)

Rejects entries that are absolute, contain `..` or a drive part, are symlinks, or lie outside the top folder
`mhfu-meter`. It refuses more than 1 GiB unzipped, and requires `mhfu-meter.exe` and `_internal\` in the result. Only
the build's own top-level items (`mhfu-meter.exe`, `_internal`) are ever copied, moved or deleted in the user's folder.
Anything else there is left alone.

## File layout

The updater writes under `%LOCALAPPDATA%\mhfu-meter\` (`Dirs.local`), never in `%APPDATA%`, and never changes the
user's own files.

```
<install>\mhfu-meter.exe, <install>\_internal\     where the user unzipped it; stays put
%LOCALAPPDATA%\mhfu-meter\
    updates\v13.zip                  verified download (deleted after extraction)
    updates\v13\mhfu-meter\          extracted, staged build
    updates\apply.json               the helper's plan
    versions\v12\                    copy of the build that was running (rollback source and helper)
    state\update.json                updater state
    state\meter.log                  log, also the helper's (it has no console)
```

`update.json` keys: `bad` (sorted build numbers never to offer), `boot` (`build`, `pid`, `healthy`, `fails`, `t`),
`installed` (after an install: `build`, `prev_build`, `prev_dir`, `t`, and `announced` once logged; after a rollback
only `build`, `t` and `rolled_back_from`). Writes are atomic (temporary file, then replace).

## Install and swap

A running exe cannot be overwritten on Windows, so the running meter never replaces itself.

1. **Prepare** (background, at check time): download, verify, extract, and copy the running build to
   `versions\<current tag>` (other copies there are deleted).
2. **Install** (user clicks Install): the meter writes `updates\apply.json` and starts
   `versions\v12\mhfu-meter.exe --apply-update apply.json` detached (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`),
   then quits. The known-good old build is the helper. Plan keys: `wait_pid`, `install`, `new_dir`, `new_build`,
   `prev_dir`, `prev_build`, `args` (the original command line, passed to the restarted meter).
3. **Helper** (`install.apply`): waits up to 60 s (`WAIT_OLD_S`) for the old process to exit, else gives up
   (`failed`, update cancelled). Then it runs `swap_in`, records `installed` in `update.json`, starts the new exe and
   watches it.

`swap_in(install, src)` is all or nothing. It copies the new items next to the target (folder `.mhfu-update-new`,
same volume), moves the current items into `.mhfu-update-old`, then moves the new ones into place. On any error it
restores the old items and removes the temporary folders. File operations make up to 10 attempts, 0.5 s apart,
because antivirus software or the just-exited process can hold files. If the swap itself fails, the old meter is
restarted and the version is offered again later.

## Health and rollback

- **Healthy** means the new start has been alive for 15 s (`HEALTHY_S`, a timer in the meter) or exited cleanly
  (`controller.clean_exit`). It is recorded as `boot.healthy`.
- **Helper watch**: the helper starts the new exe and watches for up to 45 s (`WATCH_S`). A build that exits before
  reporting healthy, or still has not reported after 45 s (it is then terminated), counts as a failed start. The helper
  tries twice (`ATTEMPTS`). If both fail it marks the build bad, swaps `versions\v12` back in, clears the boot record,
  and starts the previous build (`rolled_back`). Success deletes the staged folder (`installed`).
- **Boot record** (`controller.boot`, every packaged start with `BUILD` set; `clean_exit` likewise): records `build`,
  `pid` and `healthy = false`. If the previous record is for the same build, never became healthy, and its process is
  gone, `fails` increases. At `fails >= 2` for the installed build with a previous build available, the meter starts a
  pure-rollback helper (plan with `new_build = null` and `bad_build`) and exits. This covers crashes after the helper
  stopped watching.
- A rolled-back build is in `bad` and is never offered again.

## Blocked launches (Smart App Control, App Control policies)

Windows can refuse to start a freshly installed unsigned exe. Every launch by the updater goes through
`install.start`: first `subprocess.Popen`, then, on any `OSError`, a shell launch (`os.startfile`), which Windows treats
as a user launch. Both are injectable (`spawn_fn`, `shell_fn`) for tests.

- **New exe blocked after a successful swap**: the helper tries the shell. A shell launch has no pid and cannot be
  watched, so the install counts as done (`installed`) and the boot record covers later crashes. If the shell fails too,
  the helper shows a message box (title `MHFU Meter`): "MHFU Meter was updated to vN. Windows blocked the automatic
  restart. Open MHFU Meter again." It clears the boot record, deletes the staged folder and exits with code 0 (outcome
  `blocked`). This is not a failed start: nothing is marked bad, no rollback runs, `installed` stays at the new build
  and the backup stays in `versions\`. A manual start records a normal boot and, once healthy, finishes the update.
- **Restart of the old build blocked** (swap failed, or after a rollback): the same fallback and message box, with
  wording for that case.
- **`updated to vN`**: `boot_healthy` logs `mhfu-meter update: updated to vN` once per update (`installed.announced`),
  on the helper-started and the manual path alike, and never after a rollback.
- **The helper itself blocked** (it lives in `versions\vN\`): `launch_apply` also falls back to the shell. If that
  fails too it raises, `Updater._install` logs `cannot start the installer`, re-enables the offer, and the running meter
  keeps running. Nothing was swapped. If the helper starts and is killed later, the old meter has already exited and
  the user must start it by hand; the install folder is then fully old or fully new, because `swap_in` is all or
  nothing.

## Entry points (`meter_main.py`)

| Arguments | Behaviour |
|---|---|
| `--apply-update <plan.json>` | This copy is the update helper (`helper_main`). Returns 1 on `failed`, 2 on a bad plan, else 0. |
| `--update-selftest <dir>` | CI only: check and stage the fake release in `<dir>` (`DirClient`), then hand over to the helper as a real install would. No UI. |
| anything else | Run the normal CLI (no arguments means `auto`). Packaged starts with a release number also record the start (`controller.boot`) and a clean exit. |

The windowed exe has no console. When `sys.stdout` or `sys.stderr` is missing, they are redirected to `state\meter.log`
(append mode). Helper log lines (`installed v...`, `rolled back to v...`, `v... exited during startup`) go there.

## Updater smoke test

The release workflow runs `python packaging/windows/update_smoke.py dist\mhfu-meter <work dir>` with `LOCALAPPDATA` and
`APPDATA` pointing to empty temporary folders. It exercises the real exe and helper against fake local releases, with
no network:

1. Copy the build to `<work>\inst\mhfu-meter`, which stands for the user's folder.
2. **Good update**: fake release `v999999`, the same build plus a marker file in `_internal`. `--update-selftest` stages
   it and hands over. The test waits for `installed.build == 999999` and a healthy boot, and checks that the marker is
   in place and exactly one backup exists in `versions\`.
3. **Broken update**: fake release `v1000000` whose `mhfu-meter.exe` is `whoami.exe`, which exits at once. The helper
   must try it twice, roll back, restart the previous build (healthy), mark `1000000` bad, and restore the original exe
   bytes.
4. `meter.log` must contain `installed v999999` and `rolled back to v`, and no `Traceback`.

The blocked-restart paths are covered by unit tests with injected `spawn_fn` and `shell_fn`, not by this smoke test.

## Configuration

`[update] enabled` and `[update] token`; see [../configuration.md](../configuration.md#update).

## Building locally

See [../release-process.md](../release-process.md#building-the-exe-locally). The spec lists hidden imports
(`mhfu_meter.ui.qt_app`, `mem_win`, `ui.win_overlay`, `link`, `merge`, `update.*`, and every theme module, since themes
are discovered with `pkgutil`), bundles `mhfu_meter/assets/fonts` and `ui/style.css`, and excludes unused Qt modules and
`gi`.
