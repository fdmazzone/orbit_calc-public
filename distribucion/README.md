# Distribución instalable / Installable distribution

## Linux Mint 21.3 / Ubuntu 22.04, x86-64

GitHub Releases uses the filename `orbit-calc_3.0.preview4_amd64.deb` (without the tilde); use the downloaded filename if installing from GitHub. The original local build filename and internal Debian version still use `~preview4`.

Preliminary standalone release: no Python or Conda installation is needed
for running the application.

```bash
sudo apt install ./orbit-calc_3.0~preview4_amd64.deb
```

Busque **orbit_calc** en el menú de aplicaciones (Ciencia / Educación).
También puede iniciarlo con `orbit-calc` desde una terminal.
Al iniciar por primera vez, elija el idioma y la carpeta de datos; puede
usar una carpeta que ya contenga sus catálogos y el kernel JPL.
Los manuales en español e inglés están disponibles desde la interfaz.

Find **orbit_calc** in the application menu (Science / Education) or run
`orbit-calc` from a terminal. On first launch choose your language and
data directory. Existing catalogues can be reused; the installer does not
download, replace or remove them. Download the necessary data from
Settings when needed. The manual is available in both languages.

The installed program lives in `/opt/orbit-calc`. Configuration is stored
in the user's configuration directory (normally `~/.config/orbit_calc`),
and data by default in `~/.local/share/orbit_calc`.
Updates and `sudo apt remove orbit-calc` leave both directories intact.
Do not run the application as root.

## Build / Compilación

On the target Linux architecture, from the source tree, with the scientific
Python environment activated and both manual PDFs built:

```bash
python -m pip install -r distribucion/requirements.txt
python -m PyInstaller --noconfirm distribucion/orbit_calc.spec
bash distribucion/crear_deb.sh
```

The bundle is generated in `dist/orbit_calc/`, and the Debian package
and its SHA-256 checksum in `dist/`. The build does not need root.
The standalone uses NPY catalogues: optional Parquet support (PyArrow)
is not bundled.

This is an amd64 preview targeting Mint 21.3 / Ubuntu 22.04-compatible
systems. Other Linux distributions and Windows builds need separate
compatibility testing. Review applicable third-party redistribution
requirements before publishing a binary release.

Preview 2: consistent OpenSSL libraries, a verified CA certificate store and
an authenticated local TLS handshake check before packaging. Use `lanzar.sh`
when running the portable bundle without installing the Debian package.

Preview 3: private Fontconfig configuration and cache, using bundled
DejaVu fonts. The launcher avoids mismatched system font caches; the
source smoke test now exercises a star-chart dialog and a local CCD simulation.

## Windows (64 bits)

Vista preliminar para Windows 10/11 de 64 bits (x64). Compilación nativa
en Windows, con PyInstaller e Inno Setup 6. No requiere instalar Python
ni Conda en el equipo del observador. El instalador es
`orbit-calc_3.0-preview4_windows_x64.exe`; ejecutarlo, elegir español o
inglés y seguir los pasos. La aplicación aparece en el menú Inicio y
opcionalmente en el escritorio.

La instalación es por usuario, sin elevación de privilegios, en
`%LOCALAPPDATA%\Programs\orbit_calc`. La configuración se guarda en
`%APPDATA%\orbit_calc` y los datos predeterminados en
`%LOCALAPPDATA%\orbit_calc\datos`. La carpeta de catálogos puede
elegirse al iniciar; el instalador no la modifica, y la desinstalación
no elimina los datos ni preferencias. El ejecutable normal no abre
consola; `orbit_calc_diagnostico.exe` permite probar desde una terminal.

Windows build (native x64 CPython 3.12, Inno Setup 6):

```powershell
python -m pip install --only-binary=:all: -r distribucion/requirements-windows.txt
powershell -NoProfile -ExecutionPolicy Bypass -File distribucion/crear_windows.ps1
```

For CI testing, add `-SmokeTest` in an isolated Windows test environment.
This installs to a temporary folder, runs both languages and the GUI
entry point, and checks the uninstaller preserves selected data.
The GitHub Actions workflow `.github/workflows/windows-installer.yml`
builds on Windows Server 2022 and stores the installer and SHA-256
as a private temporary artifact. It never publishes a release.

The Windows preview is not code-signed. Before public redistribution,
review all third-party notices and licenses, and test on observers'
Windows 10/11 desktops. A build on Windows Server is not a substitute
for such compatibility testing.
