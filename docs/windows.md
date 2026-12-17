# MHFU Meter on Windows

How to install, run, update and remove the packaged Windows build, and what to do when something does not work. It is
for players; contributors find the design in [internals/updater.md](internals/updater.md).

The meter shows who dealt how much damage in Monster Hunter Freedom Unite (US, `ULUS10391`) running in PPSSPP. It only
reads PPSSPP's memory and never writes to the game. The packaged build needs no Python and no administrator rights.

## Install and first run

1. Download `mhfu-meter-windows.zip` from the latest release on the project's GitHub Releases page. The `.sha256` file
   next to it holds the zip's SHA-256 if you want to verify the download (see "Verify the download" below).
2. Windows may warn about the file because the build is not code-signed (see [SmartScreen](#smartscreen-warnings)).
3. Unzip it to a folder you can write to, for example `Documents\mhfu-meter\`. The zip holds one folder, `mhfu-meter\`,
   with `mhfu-meter.exe` and `_internal\`. Keep them together. Do not use `C:\Program Files`: the updater needs to write
   to the folder.
4. Start PPSSPP and load the game, then double-click `mhfu-meter.exe`. A bar-chart icon appears in the tray (it may be
   under `^`).

The panel appears by itself when a quest with a large monster starts, and while the Felyne Kitchen is open. It stays up
for `linger_s` (30 s by default) after the quest, then shows the quest log in the village. The tray icon exists only
while `auto_show` is `true` (the default).

| Control | Action |
|---|---|
| Tray icon, left-click | Toggle "Show meter now". |
| Tray menu, "Show meter now" | Keep the panel visible regardless of the game state. |
| Tray menu, "Install update (X.Y.Z)" | Appears only when an update is ready. |
| Tray menu, "Quit" | Close the meter. |
| `Damage ▾` in the title bar | Change the view. |
| Click a player | Show that player's attacks. Right-click goes back; right-click on the title bar toggles compact mode. |
| Drag the panel | Move it. Middle-click resets the position. |
| `≡` menu | Copy summary, Save PNG, Lock position, Compact mode, Numbers, Rank numbers, Clear history, Version. |

A second start does nothing, because only one meter runs at a time. For autostart, press Win+R, type `shell:startup`
and put a shortcut to `mhfu-meter.exe` in that folder.

Settings are optional and live in `%APPDATA%\mhfu-meter\config.toml`. Keys, defaults and every file location are in
[configuration.md](configuration.md). To play with friends and get exact numbers for everyone, see [link.md](link.md).

### Verify the download

This is optional. In PowerShell, in the folder with the zip, run `Get-FileHash mhfu-meter-windows.zip -Algorithm SHA256`
and compare the result with the `.sha256` file. With the GitHub CLI installed, `gh attestation verify
mhfu-meter-windows.zip --repo Freidertp/mhfu-meter` checks that this repository's release workflow built the zip
(releases after v20). Details: [SECURITY.md](../SECURITY.md#verifying-downloads).

### SmartScreen warnings

Windows may show "Windows protected your PC" on first start, because releases are not signed
([policy](code-signing-policy.md)). Either:

- Before unzipping, right-click the zip, choose Properties, tick Unblock and press OK. This removes the warning for
  everything inside.
- Or, at the warning, choose More info, then Run anyway.

Windows 11 Smart App Control, when switched on, can refuse unsigned programs outright; see
[Blocked restart after an update](#blocked-restart-after-an-update) and the troubleshooting table.

## Updates

The meter checks the project's GitHub Releases shortly after it starts and every few hours (the schedule is in
[internals/updater.md](internals/updater.md#schedule-and-offer-controllerpy)). When a newer release has been
downloaded and verified, and no quest is running, the title bar shows `Update X.Y.Z` and the tray menu shows "Install
update (X.Y.Z)". Either one opens "Install update X.Y.Z (build N)?":

- **Install** closes the meter and starts the new version within a few seconds, with the same command line.
- **Later** hides the offer until the next start, or until an even newer release comes out.

The meter never installs anything without asking, and nothing is offered while a quest runs or its result is showing.
Your quests, settings and `config.toml` are outside the meter's folder and stay untouched. If the new version crashes
twice during startup, the previous version is restored and the bad one is not offered again.

If a check fails (offline, rate limited), only the tray tooltip says "Update check failed", and the meter retries after
a short while later. The tooltip and the bottom of the `≡` menu show the running version. To switch checks off, set
`enabled = false` in `[update]` ([configuration.md](configuration.md#update)).

### Blocked restart after an update

Smart App Control and other App Control policies can refuse to start a freshly installed unsigned program. When that
happens, the update is installed but the automatic restart fails. The meter then tries to start the new version through
the Windows shell. If Windows blocks that too, a dialog says "MHFU Meter was updated to vN. Windows blocked the
automatic restart. Open MHFU Meter again." Start `mhfu-meter.exe` yourself. The update stays installed and is not rolled
back. If Windows still refuses to run the new `mhfu-meter.exe`, either unblock it (right-click, Properties, Unblock) or
turn Smart App Control off in Windows Security. Turning it off cannot be undone without reinstalling Windows.

## Troubleshooting

The log is `%LOCALAPPDATA%\mhfu-meter\state\meter.log`. Paste that path into the Explorer address bar. Attach the file
when you report a problem.

| Symptom | Cause and fix |
|---|---|
| The panel says "PPSSPP not running" | PPSSPP is closed, or it runs as administrator and the meter does not (start both the same way). The log line says "PPSSPP runs as administrator" or "main window not found or not answering". The meter finds a process whose name starts with `PPSSPP` and its main window, and PPSSPP must answer the base-pointer message of its external-tool interface (PPSSPP 1.20.x; the window message was checked against v1.20.1). |
| "No game loaded" | PPSSPP is open but no game runs. |
| "Unsupported game" | Only the US release of Freedom Unite is supported. |
| The panel does not appear when a quest starts | It shows only for quests with a large monster. Tray menu, "Show meter now" shows it always. Then read `meter.log`. |
| The panel is hidden in fullscreen | See [Known limitations](#known-limitations). |
| No weapon icons | The meter reads icons from your own game ISO. Set `[icons] iso_path = "C:/Games/mhfu.iso"` in `config.toml` (needed for a portable PPSSPP, or when your newest game is a `.cso`) and restart, or use `style = "vector"`. Without an ISO the log has a line starting "no game ISO found". |
| Warning "Windows protected your PC" | The exe is not signed. See [SmartScreen](#smartscreen-warnings). |
| Windows refuses to run the exe | Smart App Control or an App Control policy. Unblock the zip before unzipping, or turn Smart App Control off. |
| Nothing happens when starting the exe | Another copy is already running (check the tray), or read `meter.log`. |
| "Update check failed" in the tray tooltip | No internet, or GitHub rate limiting. The meter retries by itself. |
| No update is ever offered | The folder is not writable (the log says so), `[update] enabled` is `false`, or you are already on the latest release. |

## Known limitations

- **Exclusive fullscreen** can hide the panel. Windowed mode and PPSSPP's borderless fullscreen work.
- **Vulkan in fullscreen**: the game can draw straight to the screen and cover the meter. Play in a maximized window
  (Alt+Enter), or set Settings > Graphics > Backend to Direct3D 11.
- **PPSSPP as administrator**: the meter cannot read it unless it runs as administrator too.
- **Window placement**: the panel does not follow the PPSSPP window. It opens on the screen that shows PPSSPP, at the
  configured corner or the position you dragged it to. Auto mode hides it outside quests, but it stays visible while
  PPSSPP is minimised.
- **Portable PPSSPP**: the meter does not find its ISO for game icons. Set `[icons] iso_path`.
- **Mixed-DPI setups**: screen selection is a heuristic. Set `[ui] monitor` if the panel lands on the wrong screen.

## Uninstall

1. Quit the meter from the tray menu.
2. Delete the folder you unzipped, and any shortcut in `shell:startup`.
3. Optionally delete `%LOCALAPPDATA%\mhfu-meter\` (state, icon cache, updater files).
4. Delete `%APPDATA%\mhfu-meter\` only if you also want to lose your saved quests and `config.toml`.

The meter writes nothing to the registry.
