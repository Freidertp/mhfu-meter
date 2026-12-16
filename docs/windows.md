# MHFU Meter on Windows

A small overlay that shows who dealt how much damage in Monster Hunter Freedom Unite (US, ULUS10391) running in
PPSSPP. It only reads PPSSPP's memory; it never writes to the game. Nothing to install: no Python, no admin rights,
no VPN.

## Install and run

1. Open the **Releases** page of the project's GitHub repository and download `mhfu-meter-windows.zip` from the latest
   release. The `.sha256` file next to it holds the zip's SHA-256 if you want to verify the download.
2. Unzip it anywhere you can write to, for example `Documents\mhfu-meter\`. The zip contains one folder,
   `mhfu-meter\`, with `mhfu-meter.exe` and an `_internal` folder; keep them together.
3. Start PPSSPP as usual and load Monster Hunter Freedom Unite (US, ULUS10391).
4. Double-click `mhfu-meter.exe`. A small bar-chart icon appears in the tray (bottom right; it may be under `^`).
   * The meter appears by itself when a quest with a large monster starts. It stays up 30 s after the quest, then
     shows the quest log in the village.
   * **Tray icon:** left-click, or right-click > Show meter now, shows it at any time. Right-click > Quit closes it.
   * **The panel:** click `Damage ▾` to change the view, click a player for their attacks, right-click to go back. Drag it
     to move it; middle-click resets the position. The `≡` menu holds copy summary, save PNG and lock.
5. Windows SmartScreen may warn on first start ("Windows protected your PC") because the exe is not code-signed:
   More info > Run anyway.

Autostart is optional: press Win+R, type `shell:startup`, and put a shortcut to `mhfu-meter.exe` in that folder. A second
start does nothing, because only one meter runs at a time.

### Where things are saved

| What | Location |
|---|---|
| Saved quests and the optional `config.toml` | `%APPDATA%\mhfu-meter\` (paste it into the Explorer address bar) |
| Window position, view choices, log (`meter.log`, holds any errors) | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Extracted weapon icons | `%LOCALAPPDATA%\mhfu-meter\cache\icons\` |
| Updater files | `%LOCALAPPDATA%\mhfu-meter\updates\` and `versions\` |
| PNG exports | `Pictures\mhfu-meter\` |

All options are in [configuration.md](configuration.md). To play with a friend and get exact numbers for both, see
[link.md](link.md).

## Updates

The meter checks the project's GitHub Releases when it starts and every 3 hours. When a newer version has been downloaded
and verified (size and SHA-256), and no quest is running, the title bar shows `Update v13` and the tray menu shows
"Install update (v13)". Either one asks "Install update v13?":

* **Install** restarts the meter into the new version within a few seconds.
* **Later** asks again at the next start, or when an even newer version comes out.

Your quests, settings and `config.toml` stay where they are (`%APPDATA%` and `%LOCALAPPDATA%`), not in the meter's
folder. If the new version crashes while starting, the previous one is restored automatically and the bad version is not
offered again. If a check fails (offline, rate limited), only the tray tooltip says "Update check failed".

The version is shown in the tray tooltip and at the bottom of the `≡` menu.

The repository is public, so no token is needed. For a private fork, an optional read-only GitHub token can be set in
`%APPDATA%\mhfu-meter\config.toml`:

```toml
[update]
enabled = true     # false = never check
token = ""         # optional GitHub access token with read-only access to the repository
```

Technical details: [internals/updater.md](internals/updater.md).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The panel says "PPSSPP not running" | PPSSPP is closed, or it runs as administrator while the meter does not (run both the same way). The log says which. Very old PPSSPP builds (before about 1.6) and forks without the base-pointer message cannot be read; the log then says "main window not found or not answering". |
| "No game loaded" | PPSSPP is open but no game is running. |
| "Unsupported game" | Only the US release of Freedom Unite is supported. |
| The meter does not appear when a quest starts | It shows only for quests with a large monster. Right-click the tray icon > Show meter now to check that it works, then look at `meter.log`. |
| The meter is hidden in fullscreen | See "Known limitations" below. |
| No weapon icons | Icons are read from your own game ISO. Set `[icons] iso_path = "C:/path/game.iso"` in `config.toml` (needed for a portable PPSSPP), or use `style = "vector"`. |
| Windows SmartScreen warning | The exe is not signed. More info > Run anyway. |
| Nothing happens when starting the exe | Another copy is already running (check the tray), or look at `%LOCALAPPDATA%\mhfu-meter\state\meter.log`. |
| "Update check failed" in the tray tooltip | No internet, or GitHub rate limiting. It retries by itself. |

### No weapon icons

The meter reads the icons from your own game ISO. If it cannot find one, it draws its own icons and writes a line to
`meter.log` that starts with "no game ISO found". Tell it where your ISO is by adding this to `config.toml`, then
restart the meter:

```toml
[icons]
iso_path = "C:/Games/MHFU.iso"
```

When reporting a problem, attach `%LOCALAPPDATA%\mhfu-meter\state\meter.log`.

## Known limitations

* **Exclusive fullscreen** can hide the overlay. Windowed, or PPSSPP's default borderless fullscreen, are fine.
* **Vulkan in fullscreen:** with PPSSPP fullscreen and the Vulkan backend the game can draw straight to the screen and
  cover the meter, even though Windows still reports it as visible and topmost. Play in a maximized window (Alt+Enter), or
  switch Settings > Graphics > Backend to Direct3D 11.
* **PPSSPP running as administrator:** the meter cannot read it unless it runs as administrator too.
* **Window placement:** the panel does not follow the PPSSPP window yet; it uses a screen corner and the saved position.
* **Hiding:** the meter does not hide when PPSSPP is minimised. Auto mode hides it outside quests.
* **Portable PPSSPP** (memstick next to the exe) is not found for game icons; set `[icons] iso_path`.
* **Mixed-DPI multi-monitor setups:** choosing the screen uses a heuristic; check the result.
* Copy summary and Save PNG use the Windows clipboard through Qt.

## Developer notes

### How it works

* **Memory** (`mhfu_meter/mem_win.py`, picked by `mem.make_memory()` on `win32`):
  1. Find a process whose exe starts with `PPSSPP` and its top-level window of class `PPSSPPWnd`.
  2. Ask that window for `Memory::base` with `SendMessageTimeoutW(WM_APP + 0x3118, lParam 0/1)`. The timeout is 200 ms and
     it gives up if PPSSPP hangs.
  3. Open the process with `PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION` only, and read with
     `ReadProcessMemory(base + (addr & 0x3FFFFFFF))`.
  4. Re-check the base at most once a second. A changed or 0 base, a closed window or an exited process means detach, and
     the poller re-attaches every 2 s.

  Only the main window is ever messaged. Nothing is written. The message was verified in PPSSPP's source for v1.20.1 and
  master. A possible fallback for builds without it is to scan the process for the 4 GB reservation plus the game-id
  signature (not implemented).
* **Overlay** (`mhfu_meter/ui/qt_app.py`, PySide6):
  * The same panel code as Linux: `ui/frame.render` paints with cairo into an image that Qt shows. The shared logic is in
    `ui/core.MeterCore`, which the GTK host also uses.
  * Text is drawn by Qt into the cairo image (`ui/textengine.py`), because Pango does not exist on Windows. The bundled
    `mhfu_meter/assets/fonts` are registered with `QFontDatabase` and gdi32 `AddFontResourceExW(FR_PRIVATE)`.
  * Window: frameless, translucent, always on top, never focused (`WS_EX_NOACTIVATE`), not in Alt-Tab. `HWND_TOPMOST` is
    re-asserted every 2 s. The tooltip is a separate input-transparent window.
  * The meter is placed on the screen that shows PPSSPP, at the `[ui] anchor`, or at the saved dragged position for that
    screen.
* **CLI**: `mhfu-meter.exe` with no arguments runs `auto`. Other sub-commands work as on Linux, for example
  `mhfu-meter.exe overlay`, `history`, `link-test`. `--host qt|gtk` or `MHFU_HOST` choose the toolkit. A windowed exe has
  no console, so output goes to `meter.log`.
* **Paths**: `mhfu_meter/paths.py`; see [internals/architecture.md](internals/architecture.md).

### Running the Qt host on Linux

```sh
python3 -m mhfu_meter.ui.qt_app --demo --text qt      # demo data, text drawn as on Windows
python3 -m mhfu_meter --host qt overlay               # real meter with the Qt host
QT_QPA_PLATFORM=offscreen python3 -m mhfu_meter.ui.qt_app --demo --seconds 2   # headless smoke test
```

On Linux the Qt host forces XWayland (`xcb`) when `DISPLAY` is set, because native Wayland cannot place or stack
windows. Its saved positions use keys `qt:<screen>` in `position.json`, so they never move the GTK meter.

### Building the exe

On Windows with 64-bit Python 3.12 or newer, from the repository root:

```bat
py -3.12 -m venv .venv-win
.venv-win\Scripts\pip install pyinstaller PySide6-Essentials pycairo
.venv-win\Scripts\pyinstaller packaging\windows\mhfu-meter.spec
```

This produces `dist\mhfu-meter\` (one folder, roughly 60-90 MB). Zip that folder (the zip must contain a single top folder
`mhfu-meter\`) to get the release layout. A local build has no release number (`mhfu_meter/_version.py` is missing), so it is
a `dev` build and does not self-update.

* `packaging/windows/meter_main.py` is the exe entry point: it routes stdout/stderr to `meter.log` and hosts the updater
  hooks.
* `packaging/windows/mhfu-meter.spec` is a one-folder, windowed build. One-folder starts faster and is flagged less by
  antivirus than one-file. Themes are discovered with `pkgutil` at runtime, so the spec lists them as hidden imports; add
  new modules there if the exe fails with an import error.
* Code signing would remove the SmartScreen prompt; it costs money and is optional.

### CI and releases

`.github/workflows/windows-build.yml` runs on every push to `main`: unit tests (Windows backend, paths, stream, live
link, Qt host offscreen, updater), bakes the release number (run number + 10) into `mhfu_meter/_version.py`, builds with PyInstaller, smoke
tests the Qt host and the built exe (demo overlay must stay up 6 s with no traceback in `meter.log`), zips and
checksums, smoke tests the full update path (a good update and a broken one that must roll back), uploads the build as a
workflow artifact, and publishes release `v<N>` (N = run number + 10, see [release-process.md](release-process.md)) with `mhfu-meter-windows.zip` and
`mhfu-meter-windows.zip.sha256`. Details in [internals/updater.md](internals/updater.md).

## Manual test checklist (first run on a new setup)

Note PPSSPP's version and renderer (Settings > Graphics > Backend) next to each result.

1. Start the exe with PPSSPP closed. The tray icon appears, with tooltip "MHFU meter: PPSSPP not running". No panel
   shows, and no console window opens.
2. Tray > Show meter now. The panel shows with a translucent background and reads "PPSSPP not running". Untick it again.
3. Start PPSSPP without a game, then Show meter now: "PPSSPP not running" or "No game loaded".
4. Load MHFU and go to the village. Within 2 s the tray tooltip says "Waiting for quest".
5. Start a quest with a large monster. The panel appears by itself, on the monitor PPSSPP is on.
6. **Focus.** Keep playing with the keyboard or a controller and click the panel: the mode menu opens, and PPSSPP keeps
   keyboard input without a second click. The panel never takes the game's focus.
7. Hit the monster. The damage bars move, and your name is bold with your weapon icon.
8. Hover a bar: a tooltip appears next to the pointer and disappears when you leave.
9. Drag the panel and restart the meter: it comes back at the same place. Middle-click resets it to the corner.
10. Switch PPSSPP to fullscreen (Alt+Enter or F11): the panel stays on top. Repeat with every backend you use (Vulkan,
    Direct3D 11, OpenGL).
11. Alt-Tab to another window and back: the panel does not appear in the Alt-Tab list, and it stays above PPSSPP.
12. Finish the quest. The result stays 30 s, then the quest log shows. `≡` > Copy summary, then paste into a chat.
    `≡` > Save PNG, and check `Pictures\mhfu-meter`.
13. Close PPSSPP mid-quest: the quest is saved and the panel hides. Reopen PPSSPP and load the game, and the meter
    re-attaches without a restart.
14. Restart the game inside PPSSPP (Emulation > Restart): the meter re-attaches within about 2 s.
15. Start a second copy of the exe: nothing happens, and only one tray icon shows.
16. Tray > Quit: everything closes.
17. Optional: on a 150 % DPI display, the text is sharp and the panel sits fully on screen.
18. Check `%LOCALAPPDATA%\mhfu-meter\state\meter.log` for errors.
