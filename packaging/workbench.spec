# PyInstaller build of Catalogue Workbench. Run from the project folder:
#     pyinstaller --noconfirm packaging/workbench.spec
# Produces dist/CatalogueWorkbench/ with CatalogueWorkbench(.exe) inside.

import os
import sys

from PyInstaller.utils.hooks import (collect_data_files, collect_dynamic_libs,
                                     collect_submodules, copy_metadata)

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))


def not_tests(name):
    return ".tests" not in name and not name.endswith(".conftest")


datas, binaries, hidden = [], [], []

# ObsPy finds its file formats through package metadata (entry points), and its
# readers are compiled libraries. Without these, read() says "Unknown format".
datas += collect_data_files("obspy", excludes=["**/tests/**", "**/tests"])
binaries += collect_dynamic_libs("obspy")
hidden += collect_submodules("obspy", filter=not_tests)

# SeisBench reads its own version from package metadata at import.
datas += collect_data_files("seisbench")
hidden += collect_submodules("seisbench", filter=not_tests)

# PyOcto (association and location) and the part of pyrocko it uses to build travel-time tables.
datas += collect_data_files("pyrocko", excludes=["**/tests/**", "**/gui/**"])
binaries += collect_dynamic_libs("pyocto") + collect_dynamic_libs("pyrocko")
hidden += ["pyocto", "pyocto._core", "pyocto.associator", "pyrocko.modelling.eikonal", "pyrocko.eikonal_ext"]

# Microsoft's C++ runtime in the app's own folder: compiled modules such as PyOcto's need MSVCP140.dll, and a computer
# without the Visual C++ redistributable would not find it otherwise (PySide6 keeps its copies in its own folders).
import os as _os
import PySide6 as _pyside, shiboken6 as _shiboken
_seen = set()
for _d in (_os.path.dirname(_shiboken.__file__), _os.path.dirname(_pyside.__file__)):
    for _name in ("MSVCP140.dll", "MSVCP140_1.dll", "MSVCP140_2.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll"):
        _p = _os.path.join(_d, _name)
        if _os.path.exists(_p) and _name.lower() not in _seen:
            binaries.append((_p, "."))
            _seen.add(_name.lower())

for pkg in ("obspy", "seisbench", "torch", "numpy", "scipy", "pandas", "matplotlib",
            "PySide6", "requests", "tqdm", "h5py", "psutil", "pyocto", "pyrocko"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

datas += [(os.path.join(ROOT, "workbench", "gui", "icon.png"), os.path.join("workbench", "gui"))]
# The interface translations (the table and patterns for each language).
import glob as _glob
datas += [(f, os.path.join("workbench", "i18n")) for f in _glob.glob(os.path.join(ROOT, "workbench", "i18n", "*.json"))] \
    if "_glob" in dir() else []
# Start-page photos, when present (they are kept out of the public repository until their licences are confirmed).
import glob as _glob
datas += [(f, os.path.join("workbench", "gui", "backgrounds"))
          for f in _glob.glob(os.path.join(ROOT, "workbench", "gui", "backgrounds", "*.jpg"))]

hidden += ["workbench.gui.app", "workbench.selftest", "matplotlib.backends.backend_qtagg",
           "openpyxl", "psutil"]

a = Analysis(
    [os.path.join(SPECPATH, "launch.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
              "PySide2", "obspy.clients.fdsn.tests", "pyrocko.gui", "pyrocko.apps"],
    noarchive=False,
    # ObsPy locates its data files from its own source path. Inside the archive that
    # path is relative and points nowhere, so ship ObsPy as plain files.
    module_collection_mode={"obspy": "py"},
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CatalogueWorkbench",
    console=False,
    upx=False,
    icon=os.path.join(SPECPATH, "workbench.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="CatalogueWorkbench")

# The note users see first, beside the exe.
import shutil
shutil.copy(os.path.join(SPECPATH, "START_HERE.txt"),
            os.path.join(DISTPATH, "CatalogueWorkbench", "START_HERE.txt"))
