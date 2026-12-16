# Platform support: Linux and Windows

MHFU Meter reads the emulator's RAM read-only and draws a transparent overlay. Both parts differ per operating system,
so the code is split along three seams. Everything else (engine, tracker, analysis, store, link, painter, views, themes)
is plain Python and identical everywhere.

| Seam | Linux | Windows |
|---|---|---|
| Memory backend (`mhfu_meter/mem.py`, `mem_win.py`; `make_memory()` picks by platform) | PPSSPP's shared-memory file descriptor via `/proc/<pid>/fd` | PPSSPP's base-pointer window message plus `ReadProcessMemory` |
| Overlay host | GTK4 + gtk4-layer-shell (`ui/app.py`), or Qt (`ui/qt_app.py`) | Qt / PySide6 (`ui/qt_app.py`) |
| Text engine (`ui/textengine.py`) | Pango (default), or Qt | Qt, drawn into the cairo surface |
| Locations (`mhfu_meter/paths.py`) | XDG directories | `%APPDATA%` and `%LOCALAPPDATA%` |
| Background service | systemd user unit (`systemd/mhfu-meter.service`), `python3 -m mhfu_meter auto` | packaged `mhfu-meter.exe` with a tray icon |

macOS is not supported: there is no shared-memory fd, `task_for_pid` needs root or a disabled SIP, and PPSSPP has no external-tool
message there.

## Memory backends

Both are strictly read-only and never write to or signal the emulator.

### Linux

The process is found by `/proc/*/comm` containing `PPSSPP`; its emulated RAM is a shared-memory file descriptor named
`ppsspp_*.ram` under `/proc/<pid>/fd`. A PSP address is read with `pread` at the RAM offset
(`(addr & 0x3FFFFFFF) - 0x08000000`). The same user can read it, so no root is needed. This works for native builds and
AppImages; a Flatpak sandbox hides `/proc/<pid>/fd` from other processes and is untested.

### Windows

1. Find the process: a process whose executable name starts with `PPSSPP` (covers `PPSSPPWindows64.exe`, the 32-bit build
   and forks).
2. Find its main window: class `PPSSPPWnd` (debugger and other windows are ignored; only the main window is sent the query).
3. Ask the emulator for the host base pointer with PPSSPP's own external-tool window message (present in PPSSPP v1.20.1 and
   current master): `WM_USER_GET_BASE_POINTER = WM_APP + 0x3118`. `lParam` 0 returns the low 32 bits of `Memory::base`, 1 the
   high 32 bits; `wParam` is ignored. Related messages in the same block: `WM_APP + 0x3119` emulation state and
   `WM_APP + 0x311A` current game id (`wParam` 0..3 selects four characters, little-endian). The message is sent with
   `SendMessageTimeoutW(SMTO_ABORTIFHUNG, 200 ms)` so a frozen emulator cannot block the meter. A base of 0 means no game is
   loaded (`no_game`).
4. PSP address `a` is at host address `base + (a & 0x3FFFFFFF)`. Reads use `OpenProcess(PROCESS_VM_READ |
   PROCESS_QUERY_LIMITED_INFORMATION)` and `ReadProcessMemory`; `PROCESS_VM_WRITE` is never requested. The base changes per
   game start, so it is re-queried about once a second while attached and after any failed read or pid change.
5. Requirements: PPSSPP builds are 64-bit, so Python must be 64-bit too (the packaged exe is). A non-elevated meter can read a
   non-elevated PPSSPP; if PPSSPP runs as administrator the meter must too (the status line says so). Only `ctypes` is used
   (no pywin32).

If PPSSPP ever drops the message, the fallback would be scanning the process for the reserved 4 GB region plus the game-id
signature; this is not implemented.

Both backends return the status `ok`, `no_emulator`, `no_game` or `unsupported` from `attach()`, and the game-id sanity
check is the same on both.

## Overlay hosts

| | GTK4 layer-shell host | Qt host |
|---|---|---|
| Selected | default on Linux (`--host gtk`, `MHFU_HOST=gtk`) | default on Windows (`--host qt`, `MHFU_HOST=qt`); fallback on Linux when GTK cannot be imported |
| Toolkit | GTK4, gtk4-layer-shell, Pango | PySide6 (Qt 6), pycairo |
| Where it works | Wayland compositors with layer-shell | Windows; Linux X11 and XWayland |
| Always on top | layer `OVERLAY` | `WindowStaysOnTopHint`; Windows also re-asserts `HWND_TOPMOST` every 2 s |
| Takes focus | never (keyboard mode `NONE`) | never (`Tool`, `WindowDoesNotAcceptFocus`, `WA_ShowWithoutActivating`; Windows `WS_EX_NOACTIVATE`) |
| Click-through | empty surface input region | `WindowTransparentForInput` |
| Tooltip | second layer surface, or painted inside the panel | second input-transparent window |
| Tray icon | no | yes (auto mode or `--tray`) |

Both hosts share `MeterCore`, so they behave alike; see `internals/ui.md`.

### Linux

- **Wayland with layer-shell (Hyprland, Sway and other wlroots compositors, KDE Plasma).** The GTK host is the native
  choice. Generic Wayland does not let clients learn global window positions, position their own toplevel or stay above
  other clients, which is why a layer-shell surface is used. The click-through input region is standard Wayland.
- **Hyprland** is the only compositor with window awareness: the overlay opens on the monitor that shows PPSSPP (found with
  `hyprctl`, window class `PPSSPPSDL`) and keeps looking for 3 s intervals until the game appears. `ui/hypr.py` also has an
  event-socket watcher and `ui/anchor.py` geometry for anchoring the panel inside the game window; these are tested but not
  wired into the overlay yet.
- **Other compositors:** monitor placement from `[ui] monitor` or the first monitor; dragging works within the monitor. The
  overlay is shown by the boss/quest logic alone (it is not tied to whether the game window is visible).
- **GNOME (Mutter)** has no layer-shell, and no API gives other windows' geometry without a shell extension. Use the Qt host
  there (it runs through XWayland).
- **X11 and XWayland.** The Qt host works with the `xcb` platform. Qt's native Wayland backend cannot place or stack windows,
  so on Linux the host forces `xcb` whenever an X display exists (`MHFU_QT_PLATFORM` overrides; an explicit `offscreen` or `xcb`
  `QT_QPA_PLATFORM` is kept). The window is override-redirect (`X11BypassWindowManagerHint`), so no window manager tiles,
  decorates or focuses it. There is no X11 window tracker yet (it would use `_NET_CLIENT_LIST` and `WM_CLASS`); the screen is
  chosen from `[ui] monitor` or the primary one.
- Copy summary uses `wl-copy` with the GTK host and Qt's clipboard with the Qt host.

### Windows

- The packaged build is a PyInstaller one-folder app (`packaging/windows/mhfu-meter.spec`, entry `meter_main.py`), no Python or
  admin rights needed. Without arguments it runs `auto` (tray icon, shows during quests). It has no console, so
  stdout/stderr go to `meter.log` in the state directory. A lock file in the state directory prevents a second copy.
- Window styles from `ui/win_overlay.py`: `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` (clicks never take focus from the game; no
  Alt-Tab or taskbar entry) and a periodic `HWND_TOPMOST` re-assert, because a borderless-fullscreen PPSSPP that gets
  activated can end up above the overlay.
- Screen choice: the screen containing the centre of the PPSSPP window (looked up with a handle-free `ppsspp_window_rect()`),
  else `[ui] monitor`, else the primary screen. Saved positions are per screen (`qt:<name>` keys in `position.json`). The
  overlay does not follow the game window or hide when it is minimised.
- Exclusive fullscreen: a normal topmost window is not drawn over true exclusive fullscreen. Windowed and borderless
  fullscreen PPSSPP work. Modern flip-model presentation often composes overlays too, but this is not guaranteed.
- Auto-updater: the packaged build checks GitHub Releases at start and every 3 hours, asks before installing, swaps through a
  helper process and rolls back after crashed starts (`mhfu_meter/update`). Dev checkouts and Linux never self-update.
- See `windows.md` for the user guide.

## Text and the cairo surface

The painter is pycairo everywhere (pycairo has wheels for every OS). Pango has no Windows wheels and needs a large DLL stack
there, so on Windows text is drawn by Qt straight into the cairo `ImageSurface` pixels (zero copy). The Qt host then shows that
surface as a `QImage` (`Format_ARGB32_Premultiplied`). Themes and views are unchanged between backends. Text metrics differ slightly,
so a test compares the panel height under both backends. Force a backend with `MHFU_TEXT=pango|qt` or `--text` on the Qt demo
entry point.

## Paths

| | Linux | Windows |
|---|---|---|
| Config (`config.toml`, never written by the meter) | `~/.config/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| Data (saved quests) | `~/.local/share/mhfu-meter/` | `%APPDATA%\mhfu-meter\` |
| State (`ui.json`, `position.json`, `meter.log`) | `$XDG_STATE_HOME/mhfu-meter/` (default `~/.local/state/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\state\` |
| Cache (extracted game icons) | `$XDG_CACHE_HOME/mhfu-meter/` (default `~/.cache/mhfu-meter/`) | `%LOCALAPPDATA%\mhfu-meter\cache\` |
| PNG exports | `~/Pictures/mhfu-meter/` | `Pictures\mhfu-meter\` in the user profile |
| PPSSPP's `ppsspp.ini` (used to find the ISO for icons) | `~/.config/ppsspp/PSP/SYSTEM/` | `Documents\PPSSPP\PSP\SYSTEM\` or `Documents\PPSSPP\memstick\PSP\SYSTEM\` |

## Build and CI

`.github/workflows/windows-build.yml` runs on every push to `main`: it installs PyInstaller, PySide6-Essentials and pycairo
on `windows-latest`, runs the portable unit tests (`tests.test_mem_win`, `test_paths`, `test_stream`, `test_link`,
`test_link_restart`, `test_qt_host`, `test_update`) with `QT_QPA_PLATFORM=offscreen`, bakes the run number into
`mhfu_meter/_version.py` (a checkout without it is version `dev` and never self-updates), builds the exe, smoke-tests the Qt demo
for 3 s and the built exe for 6 s (it must stay up and `meter.log` must contain no traceback), and publishes the release.
Linux tests run from the command line (see `internals/testing.md`); the Qt host and Windows backend are testable on Linux with mocks
and an offscreen Qt.

## Known limits

- No window following: the overlay chooses a monitor once, it is not anchored inside the game window, and it does not hide
  when the game is minimised or on another workspace or desktop.
- No Wayland support outside layer-shell compositors except through XWayland.
- No macOS. Flatpak PPSSPP untested on Linux.
- Mixed-DPI multi-monitor math is covered by pure tests; real-hardware checks (focus, click-through, minimise, DPI) are manual.
