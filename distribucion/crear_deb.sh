#!/bin/sh
# Package an already built Linux x86-64 PyInstaller distribution.
set -eu
umask 022
raiz=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
bundle=${1:-"$raiz/dist/orbit_calc"}
salida=${2:-"$raiz/dist"}
version=${ORBIT_CALC_DEB_VERSION:-3.0~preview4}
[ "$(uname -m)" = x86_64 ] || { echo 'Build on Linux x86-64.' >&2; exit 1; }
command -v dpkg-deb >/dev/null
dpkg --validate-version "$version"
[ -x "$bundle/orbit_calc" ]
[ -f "$bundle/_internal/ssl/cacert.pem" ]
[ -f "$bundle/_internal/fonts.conf" ]
# Reject an inconsistent SSL ABI before creating the installer.
"${ORBIT_CALC_PYTHON:-python}" "$raiz/distribucion/tls_paquete.py" "$bundle/_internal"
[ -f "$bundle/_internal/manual/orbit_calc_3_manual.pdf" ]
[ -f "$bundle/_internal/manual/orbit_calc_3_manual_en.pdf" ]
[ -f "$bundle/_internal/distribucion/orbit_calc.png" ]
[ -f "$bundle/_internal/orbit_calc/gui/idioma_en.json" ]
# Never package the observer's catalogues or local configuration.
if find "$bundle" -iname 'mpcorb*' -o -iname 'de440*.bsp' -o -iname 'configuracion.json' -o -iname 'preferencias_aplicacion.json' -o -iname 'alcdef.npz' -o -iname 'cometels.txt' | grep -q .; then
    echo 'Unexpected catalogue or personal configuration in bundle.' >&2
    exit 1
fi
mkdir -p "$salida"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$stage/pkg/DEBIAN" "$stage/pkg/opt/orbit-calc" "$stage/pkg/usr/bin" \
    "$stage/pkg/usr/share/applications" "$stage/pkg/usr/share/icons/hicolor/256x256/apps" \
    "$stage/pkg/usr/share/doc/orbit-calc"
cp -a "$bundle/." "$stage/pkg/opt/orbit-calc/"
install -m 755 "$raiz/distribucion/lanzar.sh" "$stage/pkg/opt/orbit-calc/lanzar.sh"
install -m 644 "$raiz/distribucion/fonts.conf" "$stage/pkg/opt/orbit-calc/_internal/fonts.conf"
install -m 644 "$raiz/distribucion/orbit_calc.desktop" "$stage/pkg/usr/share/applications/"
install -m 644 "$raiz/distribucion/orbit_calc.png" "$stage/pkg/usr/share/icons/hicolor/256x256/apps/"
install -m 644 "$raiz/distribucion/README.md" "$stage/pkg/usr/share/doc/orbit-calc/README"
cat > "$stage/pkg/usr/bin/orbit-calc" <<'LAUNCHER'
#!/bin/sh
exec /opt/orbit-calc/lanzar.sh "$@"
LAUNCHER
chmod 755 "$stage/pkg/usr/bin/orbit-calc"
size=$(du -sk "$stage/pkg" | cut -f1)
cat > "$stage/pkg/DEBIAN/control" <<CONTROL
Package: orbit-calc
Version: $version
Architecture: amd64
Section: science
Priority: optional
Maintainer: Fernando Mazzone
Installed-Size: $size
Depends: libc6 (>= 2.35), zlib1g, libgl1, libegl1, libx11-6, libxcb1, ca-certificates
Recommends: xdg-utils
Description: Ephemerides, observing target selection and asteroid photometry
 orbit_calc includes graphical tools for ephemerides, catalogue filtering
 and light-curve analysis. Orbital catalogues are managed independently,
 in a user-selected writable location. Spanish and English manuals included.
CONTROL
# Ensure we don't ship an external or broken link in the application.
python3 - "$stage/pkg/opt/orbit-calc" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1]).resolve()
for p in root.rglob("*"):
    if p.is_symlink():
        if p.readlink().is_absolute() or not p.exists() or not p.resolve().is_relative_to(root):
            raise SystemExit(f"Unexpected symlink: {p} -> {p.readlink()}")
PY
nombre="orbit-calc_${version}_amd64.deb"
dpkg-deb --root-owner-group -Zgzip -z3 --build "$stage/pkg" "$stage/$nombre"
mv "$stage/$nombre" "$salida/$nombre"
(cd "$salida" && sha256sum "$nombre" > "$nombre.sha256")
printf 'Package: %s/%s\n' "$salida" "$nombre"
