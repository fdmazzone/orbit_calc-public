"""Lectura por bloques del MPCORB, conversión a Parquet y selección de órbitas.

Fuente y formato:
https://docs.minorplanetcenter.net/mpc-ops-docs/orbits/minor-planet-orbit-format/
Se preserva el encabezado del proveedor y la referencia y autor de cada órbita.
"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
from .efemerides import Elementos

URL_MPCORB = "https://www.minorplanetcenter.net/iau/MPCORB/MPCORB.DAT.gz"
# Columnas oficiales (inicio inclusivo, final exclusivo; índices Python).
_CAMPOS = {
    "codigo": (0, 7), "H": (8, 13), "G": (14, 19), "epoca_mpc": (20, 25),
    "M": (26, 35), "peri": (37, 46), "node": (48, 57), "incli": (59, 68),
    "e": (70, 79), "n": (80, 91), "a": (92, 103), "U": (105, 106),
    "referencia": (107, 116), "observaciones": (117, 122),
    "oposiciones": (123, 126), "arco_mpc": (127, 136), "rms": (137, 141),
    "perturbadores": (142, 145), "perturbadores_prec": (146, 149),
    "computador": (150, 160), "flags_hex": (161, 165),
    "designacion": (166, 194), "ultima_obs_mpc": (194, 202),
}
_CRUDO = np.dtype({
    "names": list(_CAMPOS),
    "formats": [f"S{b-a}" for a,b in _CAMPOS.values()],
    "offsets": [a for a,b in _CAMPOS.values()], "itemsize": 202,
})
_ORBITALES = ("M", "peri", "node", "incli", "e", "n", "a")
_FLOAT = ("H", "G", *_ORBITALES, "rms")
_ENTEROS = ("observaciones", "oposiciones")
_TEXTOS = tuple(k for k in _CAMPOS if k not in (*_FLOAT, *_ENTEROS))
DTYPE = np.dtype(
    [(k, _CRUDO[k]) for k in _TEXTOS]
    + [(k, "f8") for k in (*_FLOAT, "epoca", "q", "Q")]
    + [(k, "i4") for k in (*_ENTEROS, "numero", "flags", "clase",
                            "anio_primera", "anio_ultima", "arco_dias")]
    + [("ultima_obs", "datetime64[D]"), ("neo", "?"), ("pha", "?")]
)
# Enteros faltantes: -1, excepto numero=0 (sin numerar); texto vacío y NaN/NaT.
_BASE62 = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_TABLA62 = np.full(256, -1, dtype=np.int32)
_TABLA62[np.frombuffer(_BASE62, dtype=np.uint8)] = np.arange(62)


def _abrir(ruta):
    ruta = Path(ruta)
    return gzip.open(ruta, "rb") if ruta.suffix.lower() == ".gz" else ruta.open("rb")


def _encabezado(f):
    lineas = []
    for linea in f:
        lineas.append(linea)
        if linea.startswith(b"----------"):
            if not b"MPCORB" in b"".join(lineas):
                raise ValueError("Encabezado MPCORB no reconocido")
            return b"".join(lineas).decode("utf-8", errors="replace")
    raise ValueError("No se encontró el encabezado MPCORB")


def _bloques(f, tamano):
    if tamano < 1:
        raise ValueError("El tamaño de bloque debe ser positivo")
    lote = []
    for linea in f:
        linea = linea.rstrip(b"\r\n")
        if not linea.strip():
            continue
        if len(linea) != 202:
            raise ValueError(f"Registro MPCORB de {len(linea)} bytes; se esperaban 202: {linea[:25]!r}")
        lote.append(linea)
        if len(lote) == tamano:
            yield np.frombuffer(b"".join(lote), dtype=_CRUDO)
            lote = []
    if lote:
        yield np.frombuffer(b"".join(lote), dtype=_CRUDO)


@lru_cache(maxsize=1024)
def decodificar_epoca(codigo):
    """Fecha compacta MPC -> JD TT (medianoche), sin redondeo."""
    if isinstance(codigo, bytes):
        codigo = codigo.decode("ascii")
    if len(codigo) != 5:
        raise ValueError(f"Época MPC incorrecta: {codigo!r}")
    siglo = {"I": 18, "J": 19, "K": 20, "L": 21}[codigo[0]]
    d = date(siglo*100 + int(codigo[1:3]), int(codigo[3], 36), int(codigo[4], 36))
    return d.toordinal() + 1721424.5


def _fechas(codigos):
    unicos, inversa = np.unique(codigos, return_inverse=True)
    return np.array([decodificar_epoca(c) for c in unicos])[inversa]


def _numeros(codigos):
    # 5 caracteres: decimal, base62 en el primer carácter, o ~ + base62.
    raw = np.frombuffer(codigos.astype("S7").tobytes(), dtype=np.uint8).reshape(-1,7)
    v = _TABLA62[raw]
    cinco = (raw[:,5] == 0) & (raw[:,6] == 0)
    num = np.zeros(len(raw), dtype=np.int32)
    normal = cinco & (v[:,0] >= 0) & np.all((v[:,1:5] >= 0) & (v[:,1:5] <= 9), axis=1)
    num[normal] = v[normal,:5] @ np.array([10000,1000,100,10,1], dtype=np.int32)
    ext = cinco & (raw[:,0] == ord("~")) & np.all(v[:,1:5] >= 0, axis=1)
    num[ext] = 620000 + v[ext,1:5] @ np.array([62**3,62**2,62,1], dtype=np.int32)
    return num


def _numerico(campo, tipo, faltante):
    t = np.char.strip(campo)
    res = np.full(len(t), faltante, dtype=tipo)
    presente = t != b""
    res[presente] = t[presente].astype(tipo)
    return res


def _convertir(b):
    r = np.empty(len(b), dtype=DTYPE)
    for k in _TEXTOS:
        r[k] = np.char.strip(b[k])
    for k in _FLOAT:
        r[k] = _numerico(b[k], "f8", np.nan)
    for k in _ENTEROS:
        r[k] = _numerico(b[k], "i4", -1)
    for k in _ORBITALES:
        if not np.all(np.isfinite(r[k])):
            raise ValueError(f"Elementos orbitales incompletos en columna {k}")
    r["epoca"] = _fechas(r["epoca_mpc"])
    r["numero"] = _numeros(r["codigo"])
    numerado = np.char.startswith(r["designacion"], b"(")
    if not np.array_equal(numerado, r["numero"] > 0):
        raise ValueError("Número empaquetado y designación legible inconsistentes")
    # Los flags están en hexadecimal. Convertir sólo valores distintos.
    unicos, inv = np.unique(r["flags_hex"], return_inverse=True)
    flags = np.array([int(x, 16) if x else -1 for x in unicos], dtype=np.int32)[inv]
    r["flags"] = flags
    r["clase"] = np.where(flags >= 0, flags & 63, -1)
    r["neo"] = (flags >= 0) & ((flags & 2048) != 0)
    r["pha"] = (flags >= 0) & ((flags & 32768) != 0)
    r["q"] = r["a"] * (1-r["e"])
    r["Q"] = np.where(r["e"] < 1, r["a"] * (1+r["e"]), np.nan)
    # El intervalo por años no es una duración exacta, no inventar días.
    r["arco_dias"] = r["anio_primera"] = r["anio_ultima"] = -1
    dias = np.char.endswith(r["arco_mpc"], b"days")
    intervalo = np.char.find(b["arco_mpc"], b"-") == 4
    arcos = np.frombuffer(b["arco_mpc"].tobytes(), dtype=np.dtype(
        {"names":["desde","hasta"],"formats":["S4","S4"],"offsets":[0,5],"itemsize":9}))
    r["arco_dias"][dias] = _numerico(arcos["desde"][dias], "i4", -1)
    r["anio_primera"][intervalo] = arcos["desde"][intervalo].astype("i4")
    r["anio_ultima"][intervalo] = arcos["hasta"][intervalo].astype("i4")
    r["ultima_obs"] = np.datetime64("NaT", "D")
    # Convertir las fechas YYYYMMDD por valores únicos.
    fechas, inv = np.unique(r["ultima_obs_mpc"], return_inverse=True)
    # Algunas entradas antiguas tienen fecha incompleta (mes o día cero).
    # Guardar el texto original y utilizar NaT para la fecha no interpretable.
    iso = []
    for x in fechas:
        try:
            iso.append(np.datetime64(date(int(x[:4]),int(x[4:6]),int(x[6:8]))))
        except ValueError:
            iso.append(np.datetime64("NaT", "D"))
    r["ultima_obs"] = np.array(iso, dtype="datetime64[D]")[inv]
    return r


def bloques_mpcorb(ruta, tamano=50_000):
    """Generador de arrays estructurados NumPy con todos los campos."""
    with _abrir(ruta) as f:
        _encabezado(f)
        for bloque in _bloques(f,tamano):
            yield _convertir(bloque)


def _estadisticas(estad, r):
    estad["total"] += len(r)
    estad["numerados"] += int(np.count_nonzero(r["numero"]))
    estad["neo"] += int(np.count_nonzero(r["neo"]))
    estad["pha"] += int(np.count_nonzero(r["pha"]))
    estad["oposicion_unica"] += int(np.count_nonzero(r["oposiciones"]==1))
    estad["ultima_obs_no_interpretable"] += int(np.count_nonzero(np.isnat(r["ultima_obs"])))
    epocas, frecuencias = np.unique(r["epoca_mpc"], return_counts=True)
    estad["epocas"].update({k.decode("ascii"): int(v) for k,v in zip(epocas,frecuencias)})


def _nueva_estadistica():
    return dict(total=0,numerados=0,neo=0,pha=0,oposicion_unica=0,ultima_obs_no_interpretable=0,epocas=Counter())


def _verificar_pyarrow():
    # Evita que una instrucción de CPU incompatible termine este proceso.
    if getattr(sys, "frozen", False):
        raise RuntimeError("Parquet no disponible en esta distribución standalone. Use NumPy (.npy).")
    p = subprocess.run([sys.executable,"-c","import pyarrow.parquet"],
                       stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(
            "PyArrow no está disponible o no es compatible con esta CPU. "
            "Para una copia local portátil use --formato numpy. "
            "En una máquina compatible instale pyarrow y use Parquet.")


def _tabla_arrow(r, pa, metadata):
    columnas = {}
    for k in r.dtype.names:
        v = r[k]
        if v.dtype.kind == "S":
            columnas[k] = pa.array(v.astype(str).tolist(), type=pa.string())
        elif v.dtype.kind == "M":
            columnas[k] = pa.array(v, type=pa.date32())
        else:
            columnas[k] = pa.array(v, from_pandas=True)
    return pa.table(columnas).replace_schema_metadata(metadata)


def convertir_mpcorb(origen, destino, *, formato="parquet", tamano=50_000,
                     progreso=None, sobrescribir=False):
    """Conversión por bloques; publica el archivo sólo tras completarlo.

    Parquet es el formato principal. NumPy .npy es la alternativa portátil
    (mmap, sin pandas/pyarrow) para equipos antiguos.
    """
    origen, destino = Path(origen), Path(destino)
    if formato not in ("parquet","numpy"):
        raise ValueError("Formato no reconocido")
    if destino.suffix != (".parquet" if formato=="parquet" else ".npy"):
        raise ValueError("Extensión incompatible con el formato de salida")
    if destino.resolve() == origen.resolve():
        raise ValueError("Origen y destino deben ser distintos")
    sidecar = destino.with_suffix(destino.suffix + ".json")
    if not sobrescribir and (destino.exists() or sidecar.exists()):
        raise FileExistsError(f"Ya existe {destino} o su metadata")
    if formato == "parquet":
        _verificar_pyarrow()
        import pyarrow as pa
        import pyarrow.parquet as pq
    else:
        # .npy requiere conocer el número de registros para el mmap.
        with _abrir(origen) as f:
            _encabezado(f)
            cantidad = sum(len(b) for b in _bloques(f,tamano))
    destino.parent.mkdir(parents=True,exist_ok=True)
    stats = _nueva_estadistica()
    fd, nombre = tempfile.mkstemp(prefix=destino.name+".",suffix=".tmp",dir=destino.parent)
    os.close(fd)
    tmp = Path(nombre)
    escritor = mmap = None
    try:
        with _abrir(origen) as f:
            header = _encabezado(f)
            metadata = {"fuente":"Minor Planet Center", "descarga":URL_MPCORB,
                        "encabezado_mpc":header,"archivo_origen":origen.name}
            metabytes = {k.encode():v.encode() for k,v in metadata.items()}
            if formato == "numpy":
                mmap = np.lib.format.open_memmap(tmp, mode="w+", dtype=DTYPE, shape=(cantidad,))
            for b in _bloques(f,tamano):
                r = _convertir(b)
                inicio = stats["total"]
                if formato == "parquet":
                    tabla = _tabla_arrow(r,pa,metabytes)
                    if escritor is None:
                        escritor = pq.ParquetWriter(tmp,tabla.schema,compression="zstd")
                    escritor.write_table(tabla)
                else:
                    mmap[inicio:inicio+len(r)] = r
                _estadisticas(stats,r)
                if progreso:
                    progreso(stats["total"])
        if not stats["total"]:
            raise ValueError("No hay registros")
        if escritor is not None:
            escritor.close()
            escritor = None
        if mmap is not None:
            if stats["total"] != cantidad:
                raise ValueError("El tamaño del catálogo cambió durante su conversión")
            mmap.flush()
            del mmap
            mmap = None
        metadata["estadisticas"] = stats
        os.replace(tmp,destino)
        sidecar.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding="utf8")
        return stats
    finally:
        if escritor is not None:
            escritor.close()
        if mmap is not None:
            del mmap
        tmp.unlink(missing_ok=True)


def leer_elementos_mpcorb(ruta, numeros=None, *, codigos=None):
    """Obtiene órbitas por número o código compacto MPC, en el orden pedido."""
    ruta = Path(ruta)
    if (numeros is None) == (codigos is None):
        raise ValueError("Indicar números o códigos compactos MPC")
    if numeros is not None:
        campo = "numero"
        claves = tuple(int(n) for n in numeros)
        if not claves or min(claves) < 1:
            raise ValueError("Indicar números de asteroide positivos")
    else:
        campo = "codigo"
        claves = tuple(c.strip() for c in codigos)
        if not claves or any(not c.isascii() or not 1 <= len(c) <= 7 for c in claves):
            raise ValueError("Indicar códigos compactos MPC de hasta siete caracteres ASCII")

    columnas = [campo, "designacion", "epoca", *_ORBITALES, "H", "G"]
    if ruta.suffix == ".npy":
        cat = np.load(ruta, mmap_mode="r", allow_pickle=False)
        claves_numpy = claves if numeros is not None else tuple(c.encode("ascii") for c in claves)
        seleccion = cat[np.isin(cat[campo], claves_numpy)]
        datos = {k: seleccion[k] for k in columnas}
    elif ruta.suffix == ".parquet":
        _verificar_pyarrow()
        import pyarrow.parquet as pq
        tabla = pq.read_table(ruta, columns=columnas, filters=[(campo, "in", list(claves))])
        datos = {k: tabla[k].to_numpy() for k in columnas}
        claves_numpy = claves
    else:
        raise ValueError("Se requiere un catálogo .parquet o .npy")

    resultado = []
    for clave, valor in zip(claves, claves_numpy):
        ids = np.flatnonzero(datos[campo] == valor)
        if len(ids) != 1:
            raise ValueError(f"Objeto {clave} ausente o no único")
        i = ids[0]
        nombre = datos["designacion"][i]
        if isinstance(nombre, bytes):
            nombre = nombre.decode("ascii")
        resultado.append(Elementos(str(nombre), float(datos["epoca"][i]),
                                   *(float(datos[k][i]) for k in (*_ORBITALES, "H", "G"))))
    return tuple(resultado)
