# -*- mode: python ; coding: utf-8 -*-
"""Native Windows x64 bundle; build with CPython on Windows."""
from pathlib import Path
import sys
import certifi
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

if sys.platform != "win32":
    raise SystemExit("The Windows bundle must be built natively on Windows.")

raiz = Path(SPECPATH).parent
manuales = [(str(p), "manual") for p in (raiz / "manual").glob("orbit_calc_3_manual*.pdf")]
if len(manuales) != 2:
    raise SystemExit("Both user manual PDFs must be present.")
traducciones = [(str(p), "orbit_calc/gui") for p in (raiz / "orbit_calc/gui").glob("idioma_*.json")]
y = raiz / "distribucion"
datos = (manuales + traducciones + [(str(y / "orbit_calc.png"), "distribucion"),
         (certifi.where(), "ssl")] + collect_data_files("astropy_iers_data"))
icono = str(y / "orbit_calc.ico")
a = Analysis([str(raiz / "gui_orbit_calc.py")], pathex=[str(raiz)],
             binaries=[], datas=datos,
             hiddenimports=collect_submodules("jplephem") + ["matplotlib.backends.backend_qtagg"],
             hookspath=[], excludes=["tkinter", "IPython", "pytest", "jupyter", "notebook",
                                    "PyQt5", "PyQt6", "torch", "pandas", "pyarrow"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="orbit_calc",
          debug=False, strip=False, upx=False, console=False, icon=icono)
diagnostico = EXE(pyz, a.scripts, [], exclude_binaries=True, name="orbit_calc_diagnostico",
                  debug=False, strip=False, upx=False, console=True, icon=icono)
coll = COLLECT(exe, diagnostico, a.binaries, a.datas, strip=False, upx=False,
               name="orbit_calc_windows")
