"""Observatorios terrestres y catálogo de códigos del Minor Planet Center."""
from dataclasses import dataclass
from html import unescape
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import numpy as np

from orbit_calc_rutas import DATOS
CATALOGO_MPC = DATOS / "ObsCodes.html"
FUENTE_MPC = "https://www.minorplanetcenter.net/iau/lists/ObsCodes.html"
_RADIO_MPC_M = 6378140.0


@dataclass(frozen=True)
class Observatorio:
    """Sitio fijo, definido por una EarthLocation de Astropy."""
    ubicacion: object
    nombre: str = ""
    codigo: str = ""

    @classmethod
    def desde_coordenadas(cls, latitud, longitud, elevacion=0., nombre=""):
        """Latitud y longitud geodésicas WGS84 (grados, este positivo); altura (m)."""
        from astropy.coordinates import EarthLocation
        import astropy.units as u

        if not np.isfinite([latitud, longitud, elevacion]).all():
            raise ValueError("Las coordenadas del observatorio deben ser finitas")
        return cls(EarthLocation.from_geodetic(longitud*u.deg, latitud*u.deg,
                                               elevacion*u.m), nombre)

    @classmethod
    def desde_mpc(cls, codigo, catalogo=CATALOGO_MPC):
        """Construye el sitio a partir de las constantes de paralaje MPC."""
        from astropy.coordinates import EarthLocation
        import astropy.units as u

        codigo = codigo.strip().upper()
        try:
            datos = _leer_catalogo(Path(catalogo).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"Falta {catalogo}. Ejecutar actualizar_observatorios.py") from exc
        if codigo not in datos:
            raise ValueError(f"Código MPC desconocido: {codigo}")
        nombre, coordenadas = datos[codigo]
        if coordenadas is None:
            raise ValueError(f"El código MPC {codigo} no representa un sitio terrestre fijo")
        longitud, pcos, psin = coordenadas
        lon = np.deg2rad(longitud)
        xyz = _RADIO_MPC_M * np.array([pcos*np.cos(lon), pcos*np.sin(lon), psin])
        return cls(EarthLocation.from_geocentric(*xyz, unit=u.m), nombre, codigo)


def _leer_catalogo(texto):
    registros = {}
    for linea in texto.splitlines():
        if not re.match(r"^[A-Z0-9]{3} ", linea) or len(linea) <= 30:
            continue
        codigo = linea[:3]
        campos = (linea[4:13], linea[13:21], linea[21:30])
        try:
            coordenadas = tuple(map(float, campos))
        except ValueError:
            coordenadas = None
        if coordenadas is not None:
            lon, pcos, psin = coordenadas
            if not (0 <= lon <= 360 and .9 <= np.hypot(pcos, psin) <= 1.1 and pcos >= 0):
                coordenadas = None
        registros[codigo] = unescape(linea[30:].strip()), coordenadas
    return registros


def actualizar_catalogo_mpc(destino=CATALOGO_MPC):
    """Descarga y valida el catálogo antes de reemplazar la copia local."""
    destino = Path(destino)
    with urlopen(FUENTE_MPC, timeout=60) as respuesta:
        contenido = respuesta.read()
    texto = contenido.decode("utf-8", errors="replace")
    registros = _leer_catalogo(texto)
    if sum(coordenadas is not None for _, coordenadas in registros.values()) < 500:
        raise ValueError("La respuesta del MPC no contiene un catálogo válido")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destino.parent, delete=False) as temporal:
        ruta = Path(temporal.name)
        try:
            temporal.write(texto.encode("utf-8"))
            temporal.close()
            ruta.replace(destino)
        finally:
            ruta.unlink(missing_ok=True)
    return len(registros)
