import os
import re

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))


def _baked():
    try:
        with open(os.path.join(ROOT, "mhfu_meter", "_version.py"), encoding="ascii") as f:
            text = f.read()
    except OSError:
        return 0, (0, 0, 0)
    b = re.search(r"^BUILD\s*=\s*(\d+)\s*$", text, re.MULTILINE)
    v = re.search(r"^VERSION\s*=\s*\"(\d+)\.(\d+)\.(\d+)\"\s*$", text, re.MULTILINE)
    return (int(b.group(1)) if b else 0), (tuple(int(x) for x in v.groups()) if v else (0, 0, 0))


BUILD, SEMVER = _baked()
FILE_VERSION = SEMVER + (BUILD,)
VERSION = VSVersionInfo(
    ffi=FixedFileInfo(filevers=FILE_VERSION, prodvers=FILE_VERSION),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("CompanyName", "MHFU Meter contributors"),
        StringStruct("FileDescription", "MHFU Meter"),
        StringStruct("FileVersion", "%d.%d.%d.%d" % FILE_VERSION),
        StringStruct("InternalName", "mhfu-meter"),
        StringStruct("LegalCopyright", "GPL-3.0-or-later"),
        StringStruct("OriginalFilename", "mhfu-meter.exe"),
        StringStruct("ProductName", "MHFU Meter"),
        StringStruct("ProductVersion", "%d.%d.%d" % SEMVER)])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])])],
)

a = Analysis(
    [os.path.join(SPECPATH, "meter_main.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "mhfu_meter", "assets", "fonts", f), os.path.join("mhfu_meter", "assets", "fonts"))
           for f in sorted(os.listdir(os.path.join(ROOT, "mhfu_meter", "assets", "fonts"))) if f.lower().endswith((".ttf", ".otf", ".ttc", ".txt"))]
          + [(os.path.join(ROOT, "mhfu_meter", "ui", "style.css"), os.path.join("mhfu_meter", "ui"))],
    hiddenimports=["mhfu_meter.ui.qt_app", "mhfu_meter.mem_win", "mhfu_meter.ui.win_overlay", "mhfu_meter.link",
                   "mhfu_meter.merge", "mhfu_meter.update.controller", "mhfu_meter.update.install",
                   "mhfu_meter.update.github"]
                  + ["mhfu_meter.ui.themes." + os.path.splitext(f)[0]
                     for f in os.listdir(os.path.join(ROOT, "mhfu_meter", "ui", "themes"))
                     if f.endswith(".py") and f != "__init__.py"],
    excludes=["gi", "tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="mhfu-meter", console=False, upx=False,
          version=VERSION)
coll = COLLECT(exe, a.binaries, a.datas, name="mhfu-meter", upx=False)
