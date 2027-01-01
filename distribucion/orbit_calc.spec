# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
raiz = Path(SPECPATH).parent
manuales = [(str(p), "manual") for p in (raiz/"manual").glob("orbit_calc_3_manual*.pdf")]
traducciones = [(str(p), "orbit_calc/gui") for p in (raiz/"orbit_calc/gui").glob("idioma_*.json")]
datos = manuales + traducciones + [(str(raiz/"distribucion"/"orbit_calc.png"), "distribucion")] + [(str(raiz/"distribucion"/"fonts.conf"), ".")] + collect_data_files('astropy_iers_data')
a = Analysis([str(raiz/"gui_orbit_calc.py")],
             pathex=[str(raiz)], binaries=[], datas=datos,
             hiddenimports=collect_submodules("jplephem"),
             hookspath=[], excludes=["tkinter", "IPython", "pytest", "jupyter", "notebook", "PyQt5", "PyQt6", "torch", "pandas", "pyarrow"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="orbit_calc",
          debug=False, strip=False, upx=False, console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="orbit_calc")

# PyInstaller may otherwise resolve system OpenSSL instead of the one
# used by the CPython extension modules from the build environment.
import sys
import shutil
sys.path.insert(0, str(raiz / "distribucion"))
from tls_paquete import preparar, comprobar
paquete = Path(DISTPATH) / "orbit_calc"
preparar(paquete / "_internal")
comprobar(paquete / "_internal")
shutil.copy2(raiz / "distribucion" / "lanzar.sh", paquete / "lanzar.sh")
