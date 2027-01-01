"""Preferencias locales compartidas por las interfaces y actualización de MPCORB."""
from dataclasses import asdict, dataclass, field, replace
import json
import math
import os
from pathlib import Path
import re
import tempfile
from urllib.request import Request, urlopen
import warnings

from .mpcorb import URL_MPCORB, convertir_mpcorb

from orbit_calc_rutas import RAIZ, DATOS, ARCHIVO_CONFIG


def catalogo_predeterminado():
    return str(DATOS / ("mpcorb.parquet" if not (DATOS/"mpcorb.npy").exists()
                       and (DATOS/"mpcorb.parquet").exists() else "mpcorb.npy"))


@dataclass(frozen=True)
class Configuracion:
    observador: str = ""
    observatorio: str = ""
    modo_sitio: str = "geocentro"
    codigo_mpc: str = ""
    latitud: float = 0.
    longitud: float = 0.
    elevacion: float = 0.
    catalogo: str = field(default_factory=catalogo_predeterminado)
    kernel: str = field(default_factory=lambda: str(DATOS/"de440s.bsp"))
    ancho_campo: float = 20.
    alto_campo: float = 20.
    pixeles_x: int = 1024
    pixeles_y: int = 1024

    @property
    def indice_sitio(self):
        return ("geocentro", "mpc", "manual").index(self.modo_sitio)

    @property
    def escala_camara(self):
        return 60*min(self.ancho_campo/self.pixeles_x, self.alto_campo/self.pixeles_y)

    def validar(self):
        if self.modo_sitio not in ("geocentro", "mpc", "manual"):
            raise ValueError("Modo de observador desconocido")
        codigo = self.codigo_mpc.strip().upper()
        if self.modo_sitio == "mpc" and not re.fullmatch(r"[A-Z0-9]{3}", codigo):
            raise ValueError("El código MPC debe tener tres caracteres alfanuméricos")
        for campo, valor, minimo, maximo in (
            ("latitud", self.latitud, -90, 90), ("longitud", self.longitud, -180, 180),
            ("elevación", self.elevacion, -500, 10000),
            ("ancho", self.ancho_campo, 1, 120), ("alto", self.alto_campo, 1, 120),
            ("píxeles X", self.pixeles_x, 64, 2048), ("píxeles Y", self.pixeles_y, 64, 2048)):
            if not math.isfinite(valor) or not minimo <= valor <= maximo:
                raise ValueError(f"Valor inválido para {campo}")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (self.pixeles_x, self.pixeles_y)):
            raise ValueError("La cantidad de píxeles debe ser entera")
        if not self.catalogo.strip() or not self.kernel.strip():
            raise ValueError("Indique las rutas de catálogo y kernel")
        return replace(self, codigo_mpc=codigo,
                       modo_sitio="geocentro" if self.modo_sitio=="mpc" and codigo=="500" else self.modo_sitio)


def cargar_configuracion(ruta=ARCHIVO_CONFIG):
    """Carga las preferencias; sin archivo, usa un geocentro y datos locales."""
    try:
        contenido = json.loads(Path(ruta).read_text(encoding="utf-8"))
        if not isinstance(contenido, dict):
            raise ValueError("La configuración debe ser un objeto JSON")
        return Configuracion(**contenido).validar()
    except FileNotFoundError:
        return Configuracion()
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        warnings.warn(f"Configuración no válida, se usan los valores iniciales: {exc}", RuntimeWarning)
        return Configuracion()


def guardar_configuracion(configuracion, ruta=ARCHIVO_CONFIG):
    c = configuracion.validar()
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ruta.parent,
                                     prefix=".config-", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(asdict(c), f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.close()
            os.replace(tmp, ruta)
        finally:
            tmp.unlink(missing_ok=True)
    return c


def descargar_mpcorb(directorio=DATOS, *, formato="numpy", progreso=None):
    """Descarga y convierte en un área temporal antes de publicar el catálogo.

    progreso(descripcion, completados, total) usa total=0 cuando no hay
    un recuento disponible. Si falla la descarga o conversión, conserva
    íntegramente los archivos anteriores.
    """
    if formato not in ("numpy", "parquet"):
        raise ValueError("Formato no reconocido")
    directorio = Path(directorio)
    directorio.mkdir(parents=True, exist_ok=True)
    nombre = "mpcorb.npy" if formato=="numpy" else "mpcorb.parquet"
    destino = directorio/nombre
    def avisar(texto, n=0, total=0):
        if progreso is not None:
            progreso(texto, n, total)
    avisar("Conectando con el Minor Planet Center…")
    with tempfile.TemporaryDirectory(prefix=".mpcorb-", dir=directorio) as carpeta:
        temporal = Path(carpeta)
        comprimido = temporal/"MPCORB.DAT.gz"
        preparados = temporal/nombre
        solicitud = Request(URL_MPCORB, headers={"User-Agent": "orbit_calc/3.0"})
        with urlopen(solicitud, timeout=60) as respuesta, comprimido.open("wb") as archivo:
            try:
                total = int(respuesta.headers.get("Content-Length", 0))
            except (ValueError, TypeError):
                total = 0
            leidos = 0
            while True:
                bloque = respuesta.read(1024*1024)
                if not bloque:
                    break
                archivo.write(bloque)
                leidos += len(bloque)
                avisar(f"Descargando MPCORB · {leidos/2**20:.1f} MiB", leidos, total)
            if not leidos or total and leidos != total:
                raise OSError("La descarga de MPCORB quedó incompleta")
        avisar("Validando y convirtiendo MPCORB…")
        stats = convertir_mpcorb(comprimido, preparados, formato=formato,
                               progreso=lambda n: avisar(f"Convirtiendo · {n:,} objetos"))
        # La base de trabajo se sustituye sólo una vez que toda la conversión
        # y sus metadatos están listos. La descarga original se conserva.
        avisar("Guardando el catálogo actualizado…")
        os.replace(comprimido, directorio/"MPCORB.DAT.gz")
        os.replace(preparados.with_suffix(preparados.suffix+".json"),
                   destino.with_suffix(destino.suffix+".json"))
        os.replace(preparados, destino)
    return destino, stats
