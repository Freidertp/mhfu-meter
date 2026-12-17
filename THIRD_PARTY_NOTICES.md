# Third-party notices

MHFU Meter is licensed under GPL-3.0-or-later (see `LICENSE`). This file lists the third-party work it derives from,
bundles or depends on.

## mhef (GPL-3.0-or-later)

- Author: Seth VanHeulen
- Upstream: https://github.com/svanheulen/mhef
- License: GNU General Public License, version 3 or (at your option) any later version.
- Used in `mhfu_meter/isoicons.py`: the block cipher and decode table for the game's `DATA.BIN` archive, re-implemented
  in this project from mhef's description so that weapon icons can be extracted from the user's own ISO. No mhef source
  file is included as is.

## Archivo font (SIL OFL 1.1)

- Copyright: Omnibus-Type, https://github.com/Omnibus-Type/Archivo
- License: SIL Open Font License 1.1, full text in `mhfu_meter/assets/fonts/OFL.txt`.
- Shipped as modified static instances (SemiBold and Bold at a condensed width), renamed "Archivo Meter Condensed" so
  they are not mistaken for upstream files. Details in `mhfu_meter/assets/fonts/README.md`.

## Dependencies (not part of this repository)

| Package | License | How it is used |
| --- | --- | --- |
| PyGObject and GTK 4 | LGPL-2.1-or-later | Linux GTK panel, installed from system packages |
| gtk4-layer-shell | MIT | Linux GTK panel, installed from system packages |
| pycairo and Cairo | LGPL-2.1 or MPL-1.1 | drawing on both platforms; bundled in the Windows build |
| PySide6 and Qt 6 | LGPL-3.0 (Qt for Python) | Qt panel (Windows, and Linux with `--host qt`); bundled in the Windows build |
| PyInstaller | GPL-2.0-or-later with a bootloader exception | builds the Windows executable; the exception permits embedding its bootloader |
| Python | PSF License | interpreter; bundled in the Windows build |

The Windows build is a one-folder PyInstaller bundle. The Qt and Python libraries are separate files in the folder, so
the user can replace them, as the LGPL requires.

## Trademarks and affiliation

Monster Hunter is a trademark of Capcom Co., Ltd. MHFU Meter is an independent fan project. It is not affiliated with,
endorsed by or sponsored by Capcom or the PPSSPP project. No game assets are included: weapon icons are extracted at
runtime from a game image the user owns, and the program only reads emulator memory.
