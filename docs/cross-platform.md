# Platform support: Linux and Windows

Which operating systems, display servers and compositors the MHFU Meter supports, which UI host runs on each, and what
differs between them. It is for users who pick a setup and for contributors who touch platform code.

The meter reads the emulator's RAM read-only and draws a transparent panel. Both parts depend on the operating
system, so the code separates them along a few seams. Everything else (engine, tracker, analysis, store, live link,
painter, views, themes) is plain Python and identical everywhere.

| Seam | Linux | Windows |
|---|---|---|
| Memory backend (`mem.py`, `mem_win.py`; `make_memory()` picks by platform) | PPSSPP's shared-memory file descriptor under `/proc/<pid>/fd` | PPSSPP's base-pointer window message plus `ReadProcessMemory` |
| UI host | GTK4 with layer-shell (`ui/app.py`), or Qt (`ui/qt_app.py`) | Qt with PySide6 (`ui/qt_app.py`) |
| Text engine (`ui/textengine.py`) | Pango, or Qt | Qt, drawn into the cairo surface |
| Locations (`paths.py`) | Home-relative and XDG directories | `%APPDATA%` and `%LOCALAPPDATA%` |
| Running in the background | systemd user unit (`systemd/mhfu-meter.service`) runs `python3 -m mhfu_meter auto` | the packaged `mhfu-meter.exe` runs `auto` and shows a tray icon |

macOS is not supported. There is no shared-memory file descriptor, `task_for_pid` needs root or a disabled SIP, and
PPSSPP offers external tools no message there.

## Memory backends

Both backends are strictly read-only and report the same statuses (`ok`, `no_emulator`, `no_game`, `unsupported`). On
Linux the meter reads PPSSPP's RAM through its shared-memory file descriptor under `/proc`. On Windows it asks PPSSPP's
main window for the RAM base pointer and uses `ReadProcessMemory`, so a meter and a PPSSPP running as administrator must
match. Mechanisms, constants and rejected alternatives: [internals/memory-access.md](internals/memory-access.md).

## UI hosts

A host is the toolkit layer that puts the painted panel on screen. Both hosts share `MeterCore` and the cairo painter,
so they behave alike (see [internals/ui.md](internals/ui.md)).

| | GTK host | Qt host |
|---|---|---|
| Toolkit | GTK4, gtk4-layer-shell, Pango | PySide6 (Qt 6), pycairo |
| Where it works | Wayland compositors with layer-shell | Windows; Linux on X11 and XWayland |
| Always on top | layer `OVERLAY` | `WindowStaysOnTopHint`; on Windows also re-asserted as `HWND_TOPMOST` every 2 s |
| Takes focus | never (keyboard mode `NONE`) | never (`WindowDoesNotAcceptFocus`; on Windows `WS_EX_NOACTIVATE`) |
| Click-through | empty input region | `WindowTransparentForInput` |
| Tooltip | second layer surface | second input-transparent window |
| Tray icon | no | yes, in `auto` mode while `auto_show` is `true` |
| Copy summary | `wl-copy` | the Qt clipboard |

### How the host is chosen

1. `--host gtk|qt` on the command line.
2. Else the `MHFU_HOST` environment variable (`gtk` or `qt`).
3. Else Qt on Windows and GTK on Linux.

If the GTK host cannot be imported (PyGObject, GTK 4 or the typelibs missing), the meter prints a message and starts the
Qt host. If PySide6 is missing too, it exits with an error. The GTK host without layer-shell support falls back to a
plain window, which cannot stay on top or be placed.

## Linux

- **Wayland compositors with layer-shell** (Hyprland, Sway and other wlroots compositors, KDE Plasma): use the GTK host.
  Plain Wayland gives clients no way to learn global window positions, place their own window or stay above others, so
  the panel is a layer-shell surface.
- **Hyprland** is the only compositor the meter can ask where PPSSPP is. With `[ui] monitor` empty, the panel opens on
  the monitor showing the PPSSPP window (window class `PPSSPPSDL`, found with `hyprctl`).
- **Other compositors**: the panel opens on `[ui] monitor`, else the first monitor, and is dragged within that monitor
  (see [configuration.md](configuration.md#ui) for names that match nothing). On every compositor, visibility follows
  the quest state alone, not the game window.
- **GNOME (Mutter)** has no layer-shell. Use the Qt host, which runs through XWayland.
- **X11 and XWayland**: use the Qt host. Qt's native Wayland backend cannot place or stack windows, so the host sets
  `QT_QPA_PLATFORM=xcb` whenever `DISPLAY` is set, unless `MHFU_QT_PLATFORM` or an explicit non-Wayland
  `QT_QPA_PLATFORM` says otherwise. The window bypasses the window manager (`X11BypassWindowManagerHint`), so nothing
  tiles, decorates or focuses it.

Run it as a service with `./install-service.sh` (see the README), or start it by hand with `python3 -m mhfu_meter auto`.
To try the Qt host on Linux:

```sh
python3 -m mhfu_meter --host qt auto                   # real meter on the Qt host
python3 -m mhfu_meter.ui.qt_app --demo --text qt       # demo data, text drawn as on Windows
QT_QPA_PLATFORM=offscreen python3 -m mhfu_meter.ui.qt_app --demo --seconds 2   # headless smoke test
```

## Windows

- The packaged build is a PyInstaller one-folder app (`packaging/windows/mhfu-meter.spec`, entry `meter_main.py`). With
  no arguments it runs `auto`. It has no console, so output goes to `meter.log` in the state directory. A lock file
  there prevents a second copy. Install and troubleshooting: [windows.md](windows.md).
- The window uses `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` (`ui/win_overlay.py`), so clicks never take focus from the game
  and the panel has no Alt-Tab or taskbar entry. It re-asserts `HWND_TOPMOST` every 2 s, because an activated
  borderless-fullscreen PPSSPP can otherwise end up above it.
- Screen choice: `[ui] monitor` if set (a name that matches nothing selects the primary screen), else the screen holding
  the centre of the PPSSPP window, else the primary screen. Saved positions are per screen (`qt:<name>` keys in
  `position.json`).
- Exclusive fullscreen: a topmost window is not drawn over it. Windowed and borderless fullscreen work. Flip-model
  presentation often composes the panel too, but this is not guaranteed.
- Updates: the packaged build checks GitHub Releases, asks before installing and rolls back after crashed starts. Linux
  and source checkouts never update themselves. See [windows.md](windows.md#updates).

## Text and the cairo surface

The painter is pycairo on both systems. Pango has no Windows wheels and needs a large DLL stack there, so on Windows
Qt draws text straight into the pixels of the cairo `ImageSurface`. The Qt host then shows that surface as a
`QImage`. Themes and views do not change between backends; text metrics differ slightly, so a test compares the panel
height under both. Force a backend with `MHFU_TEXT=pango|qt`, or `--text` on the Qt demo entry point.

## Known limits

- The panel picks a screen once. It is not anchored inside the game window and does not hide when the game is
  minimised or on another workspace.
- No Wayland support outside layer-shell compositors, except through XWayland.
- No macOS. Flatpak PPSSPP is untested on Linux.
- Mixed-DPI multi-monitor math is covered by tests; focus, click-through, minimise and DPI on real hardware are checked
  by hand.

File locations for both systems are in [configuration.md](configuration.md#files-and-directories).
