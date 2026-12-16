# Third-party notices

MHFU Meter is licensed under GPL-3.0-or-later (see `LICENSE`). It uses or bundles the following third-party work.

## mhef (GPL-3.0-or-later)

- Author: Seth VanHeulen
- Upstream: https://github.com/svanheulen/mhef
- License: GNU General Public License, version 3 or (at your option) any later version.
- Used in `mhfu_meter/isoicons.py`: the block cipher and decode table for the game's `DATA.BIN` archive, re-implemented in this
  project from mhef's description so that weapon icons can be extracted from the user's own ISO. No mhef source file is
  shipped as-is.

## Archivo font (SIL OFL 1.1)

- Copyright: Omnibus-Type, https://github.com/Omnibus-Type/Archivo
- License: SIL Open Font License 1.1, full text in `mhfu_meter/assets/fonts/OFL.txt`.
- Shipped as modified static instances (SemiBold and Bold of the condensed width), renamed "Archivo Meter Condensed" as
  the OFL requires for modified versions. Details in `mhfu_meter/assets/fonts/README.md`.

## Runtime dependencies (not part of this repository)

| Package | License | How it is used |
| --- | --- | --- |
| PyGObject and GTK 4, gtk4-layer-shell | LGPL-2.1-or-later | Linux overlay, installed from system packages |
| pycairo / Cairo | LGPL-2.1 or MPL-1.1 | drawing on both platforms |
| PySide6 / Qt 6 | LGPL-3.0 (Qt for Python) | Windows overlay; bundled in the Windows build |
| PyInstaller | GPL-2.0-or-later with a bootloader exception | builds the Windows executable; its bootloader is embedded in the build and the exception permits this |
| Python | PSF License | interpreter, bundled in the Windows build |

The Windows build is a one-folder PyInstaller bundle, so the Qt and Python libraries are separate files in the folder and
can be replaced by the user, as the LGPL requires.

## Trademarks and affiliation

Monster Hunter is a trademark of Capcom Co., Ltd. MHFU Meter is an independent fan project. It is not affiliated with,
endorsed by or sponsored by Capcom or the PPSSPP project. No game assets are included: weapon icons are extracted at
runtime from a game image the user owns, and the program only reads emulator memory.
