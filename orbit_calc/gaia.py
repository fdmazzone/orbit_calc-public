"""Consulta regional Gaia DR3 y propagación astrométrica de las fuentes.

No requiere descargar Gaia ni instalar astroquery. El archivo CSV, incluido
el identificador entero de 64 bits, se conserva en caché por consulta ADQL.
"""
from dataclasses import dataclass
from hashlib import sha256
from http.client import IncompleteRead
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import csv
import io
import json
import time
import os
import tempfile

import numpy as np

TAP = "https://gea.esac.esa.int/tap-server/tap/sync"
TAP_ARI = "https://gaia.ari.uni-heidelberg.de/tap/sync"
TAP_GAVO = "https://dc.g-vo.org/tap/sync"
# GAVO's public DR3 Lite includes all the requisite astrometric data.
# IDIA is an official CDS mirror. Strasbourg is degraded; Harvard has
# returned redirect errors. Use independent archives as fallback.
VIZIER = "https://vizier.idia.ac.za/viz-bin/votable"
SERVIDORES = (("GAVO DR3 Lite", TAP_GAVO), ("VizieR IDIA", VIZIER),
              ("ESA", TAP), ("ARI Heidelberg", TAP_ARI))
TABLA_VIZIER = "I/355/gaiadr3"
COL_VIZIER = ("Source", "RA_ICRS", "DE_ICRS", "pmRA", "pmDE", "Plx", "Gmag")
from orbit_calc_rutas import DATOS
CACHE = DATOS / "gaia_dr3"
COLUMNAS = ("source_id", "ra", "dec", "ref_epoch", "pmra", "pmdec", "parallax", "phot_g_mean_mag")
MAX_FUENTES = 50000
MAS_RAD = np.deg2rad(1 / 3600000)
# Una sola pasada por los archivos: no insistir ante fallos del servidor.
PRESUPUESTO_RED = 40.  # segundos; limita nuevas peticiones, no una lectura en curso
TIMEOUT_SERVIDOR = 12.


class CampoDemasiadoDenso(ValueError):
    """Respuesta que alcanza el límite de fuentes permitido."""


@dataclass(frozen=True)
class CatalogoGaia:
    source_id: np.ndarray
    ra: np.ndarray
    dec: np.ndarray
    ref_epoch: np.ndarray
    pmra: np.ndarray
    pmdec: np.ndarray
    parallax: np.ndarray
    mag: np.ndarray
    origen: str

    def __len__(self):
        return len(self.ra)


def leer_csv_gaia(contenido, origen="Gaia DR3 (CSV)"):
    """Valida respuesta, admite nulos astrométricos y no redondea source_id."""
    lector = csv.DictReader(io.StringIO(contenido.lstrip("\ufeff")))
    if not lector.fieldnames:
        raise ValueError("Respuesta Gaia vacía o sin cabecera CSV")
    nombres = {k.strip().lower(): k for k in lector.fieldnames}
    if not set(COLUMNAS).issubset(nombres):
        raise ValueError("Respuesta Gaia inválida: faltan columnas del catálogo (posible error TAP)")
    registros = []
    for fila in lector:
        if len(registros) >= MAX_FUENTES:
            raise CampoDemasiadoDenso("Campo con más de 50.000 fuentes Gaia. Reduzca el campo o la magnitud límite.")
        try:
            sid = int(fila[nombres["source_id"]])
            valores = []
            for c in COLUMNAS[1:]:
                s = fila[nombres[c]]
                if s is None:
                    raise ValueError("fila incompleta")
                valores.append(float(s) if s.strip().lower() not in ("", "null", "nan", "--") else np.nan)
            registros.append((sid, *valores))
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("Fila Gaia inválida") from exc
    ids = np.array([r[0] for r in registros], dtype=np.int64)
    datos = np.array([r[1:] for r in registros], dtype=float).reshape(-1, 7)
    a, d, ep, pra, pde, plx, mag = datos.T
    if (not np.all(np.isfinite(datos[:, [0, 1, 2, 6]])) or
            np.any((a < 0) | (a >= 360) | (d < -90) | (d > 90))):
        raise ValueError("Coordenadas, épocas o magnitudes Gaia inválidas")
    return CatalogoGaia(ids, a, d, ep, pra, pde, plx, mag, origen)


def consulta_adql(ra, dec, radio, limite):
    if (not np.all(np.isfinite([ra, dec, radio, limite])) or
            not -90 <= dec <= 90 or not 0 < radio <= 5 or not 0 <= limite <= 21):
        raise ValueError("Centro, radio o magnitud Gaia fuera de rango")
    # TOP uno mayor que el límite permite detectar campos demasiado poblados.
    return (f"SELECT TOP {MAX_FUENTES+1} {', '.join(COLUMNAS)} "
            f"FROM gaiadr3.gaia_source "
            f"WHERE 1=CONTAINS(POINT('ICRS', ra, dec), "
            f"CIRCLE('ICRS', {ra%360:.10f}, {dec:.10f}, {radio:.10f})) "
            f"AND phot_g_mean_mag <= {limite:.4f} ORDER BY phot_g_mean_mag")


def _ruta_cache(cache, adql):
    # Mantiene compatibilidad con las descargas hechas por la primera versión.
    return Path(cache) / (sha256((TAP + adql).encode()).hexdigest() + ".csv")


def _guardar_atomico(ruta, contenido):
    temporal = None
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         dir=ruta.parent, delete=False) as f:
            temporal = f.name
            f.write(contenido)
        os.replace(temporal, ruta)
    except OSError:
        if temporal and os.path.exists(temporal):
            try:
                os.unlink(temporal)
            except OSError:
                pass


def _metadatos(ruta, ra, dec, radio, limite, proveedor, contenido):
    m = dict(catalogo="Gaia DR3", ra=float(ra%360), dec=float(dec),
             radio=float(radio), limite=float(limite), proveedor=proveedor,
             sha256=sha256(contenido.encode("utf-8")).hexdigest())
    _guardar_atomico(ruta.with_suffix(".json"), json.dumps(m, indent=2))


def _separacion(ra1, dec1, ra2, dec2):
    """Distancia angular (deg), robusta ante el cruce de RA cero."""
    a, d, b, e = np.deg2rad([ra1,dec1,ra2,dec2])
    h = np.sin((d-e)/2)**2 + np.cos(d)*np.cos(e)*np.sin((a-b)/2)**2
    return np.rad2deg(2*np.arcsin(np.sqrt(np.clip(h,0,1))))


def _recortar(cat, ra, dec, radio, limite, origen):
    a,d = np.deg2rad(cat.ra-ra),np.deg2rad(cat.dec)
    d0 = np.deg2rad(dec)
    h = np.sin((d-d0)/2)**2+np.cos(d)*np.cos(d0)*np.sin(a/2)**2
    mascara = ((h <= np.sin(np.deg2rad(radio)/2)**2) & (cat.mag <= limite))
    return CatalogoGaia(*(v[mascara] for v in
        (cat.source_id,cat.ra,cat.dec,cat.ref_epoch,cat.pmra,cat.pmdec,cat.parallax,cat.mag)),origen)


def _leer_cubierto(cache, ra, dec, radio, limite):
    """Sólo reutilizar una región si el cono solicitado queda ENTERO dentro.

    Las descargas viejas sin metadatos se reutilizan únicamente al coincidir
    el hash de la consulta original. No inferimos cobertura por la distribución
    espacial de las estrellas (podría faltar una parte del campo).
    """
    candidatos = []
    for meta in Path(cache).glob("*.json"):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            if m["catalogo"] != "Gaia DR3":
                continue
            r, l = float(m["radio"]),float(m["limite"])
            a,d = float(m["ra"]),float(m["dec"])
            if not np.all(np.isfinite([r,l,a,d])) or r<=0 or r>5 or abs(d)>90:
                continue
            if l >= limite and _separacion(ra,dec,a,d)+radio <= r+1e-12:
                candidatos.append((r,meta,m))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    for _,meta,m in sorted(candidatos,key=lambda x:x[0]):
        try:
            texto = meta.with_suffix(".csv").read_bytes().decode("utf-8")
            if sha256(texto.encode("utf-8")).hexdigest()!=m["sha256"]:
                continue
            cat = leer_csv_gaia(texto)
            proveedor = m.get("proveedor","Gaia")
            return _recortar(cat,ra,dec,radio,limite,f"Gaia DR3 · caché regional ({proveedor})")
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return None


def _leer_respuesta(req, timeout):
    with urlopen(req,timeout=timeout) as r:
        bruto = r.read(32*1024*1024+1)
    if len(bruto)>32*1024*1024:
        raise CampoDemasiadoDenso("Respuesta Gaia demasiado grande. Reduzca el campo o G límite.")
    return bruto.decode("utf-8-sig")


def _descargar_tap(url, adql, timeout):
    # DR3 Lite omits the constant reference epoch; its metadata explicitly
    # documents ICRS astrometry at J2016.0. Return the same columns as ESA.
    if url==TAP_GAVO:
        adql = adql.replace("gaiadr3.gaia_source", "gaia.dr3lite").replace(
            "ref_epoch", "2016.0 AS ref_epoch")
    # Conservar GET en ESA/GAVO y usar POST en la réplica ARI
    # según el ejemplo documentado en su página de ayuda TAP.
    parametros = urlencode(dict(REQUEST="doQuery", LANG="ADQL",
                                FORMAT="CSV" if url==TAP_ARI else "csv",
                                QUERY=adql, MAXREC=MAX_FUENTES+1))
    if url in (TAP,TAP_GAVO):
        req = Request(url+"?"+parametros,headers={"User-Agent":"orbit_calc/3.0"})
    else:
        req = Request(url,data=parametros.encode("ascii"),headers={
            "User-Agent":"orbit_calc/3.0","Content-Type":"application/x-www-form-urlencoded"})
    return _leer_respuesta(req,timeout)


def _csv_vizier(texto):
    """Normalizar VOTable ASU de Gaia DR3 al CSV común sin perder source_id.

    VizieR da coordenadas ICRS en J2016.0, movimientos en mas/año y
    paralaje en mas. La respuesta XML permite detectar errores, límites de
    filas y columnas incompletas antes de guardar la región en caché.
    """
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError as exc:
        raise ValueError("VizieR: respuesta VOTable inválida o incompleta") from exc
    if raiz.tag.split("}")[-1] != "VOTABLE":
        raise ValueError("VizieR: la respuesta no es una VOTable")
    for info in raiz.findall(".//{*}INFO"):
        nombre = info.get("name", "").upper()
        valor = info.get("value", "").upper()
        if valor == "OVERFLOW" or (nombre == "WARNING" and "TRUNCATED" in valor):
            raise CampoDemasiadoDenso("VizieR: resultado truncado. Reduzca el campo o G límite.")
        if nombre == "ERROR" or (nombre == "QUERY_STATUS" and valor != "OK"):
            raise ValueError(f"VizieR: {info.get('value', '')} {info.text or ''}".strip())
    tablas = raiz.findall(".//{*}TABLE")
    if len(tablas)!=1 or tablas[0].get("name")!=TABLA_VIZIER:
        raise ValueError("VizieR: no se recibió la tabla Gaia DR3 esperada")
    tabla = tablas[0]
    campos = tabla.findall("{*}FIELD")
    nombres = [c.get("name") for c in campos]
    if not set(COL_VIZIER).issubset(nombres):
        raise ValueError("VizieR: faltan columnas Gaia DR3")
    indices = [nombres.index(c) for c in COL_VIZIER]
    unidades = (None,"deg","deg","mas/yr","mas/yr","mas","mag")
    if any(u is not None and campos[i].get("unit")!=u for i,u in zip(indices,unidades)):
        raise ValueError("VizieR: unidades astrométricas inesperadas")
    # El catálogo I/355/gaiadr3 está referido a la época J2016.0.
    sistemas = {c.get("ID"): c for c in raiz.findall(".//{*}COOSYS")}
    for i in indices[1:3]:
        sistema = sistemas.get(campos[i].get("ref"))
        if (sistema is None or sistema.get("system", "").upper()!="ICRS"
                or float(sistema.get("epoch", "nan").removeprefix("J"))!=2016.):
            raise ValueError("VizieR: sistema o época astrométrica inesperados")
    salida = io.StringIO()
    escritor = csv.writer(salida,lineterminator="\n")
    escritor.writerow(COLUMNAS)
    datos = tabla.find("{*}DATA")
    if datos is not None:
        filas = datos.find("{*}TABLEDATA")
        if filas is None:
            raise ValueError("VizieR: formato de filas inesperado")
        for n,fila in enumerate(filas.findall("{*}TR")):
            if n>=MAX_FUENTES:
                raise CampoDemasiadoDenso("VizieR: campo con más de 50.000 fuentes")
            celdas = fila.findall("{*}TD")
            if len(celdas)!=len(campos):
                raise ValueError("VizieR: fila incompleta")
            v = [(celdas[i].text or "").strip() for i in indices]
            escritor.writerow((*v[:3],"2016.0",*v[3:]))
    # Una tabla válida sin DATA es el resultado vacío del servicio ASU.
    return salida.getvalue()


def _descargar_vizier(ra, dec, radio, limite, timeout, url=VIZIER):
    parametros = urlencode({"-source": TABLA_VIZIER,
                            "-c": f"{ra%360:.10f} {dec:+.10f}",
                            "-c.rd": f"{radio:.10f}",
                            "-out": ",".join(COL_VIZIER),
                            "Gmag": f"<={limite:.4f}",
                            "-out.max": MAX_FUENTES+1})
    req = Request(url+"?"+parametros,headers={"User-Agent":"orbit_calc/3.0"})
    return _csv_vizier(_leer_respuesta(req,timeout))


def _error_servicio(exc):
    if isinstance(exc,HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc,URLError):
        return str(exc.reason)
    return str(exc)


def consultar_gaia(ra, dec, radio, limite=18., *, cache=CACHE, timeout=TIMEOUT_SERVIDOR,
                   progreso=None):
    """Gaia DR3 por VizieR/ESA/ARI, caché regional y failover acotado.

    Se solicita inicialmente un pequeño margen adicional para futuras
    cartas cercanas. Si hay demasiadas fuentes se reintenta el cono exacto.
    Cada archivo se intenta sólo una vez, salvo si debe reducirse el campo
    ampliado por densidad. No se repiten rondas de servidores indisponibles.
    """
    adql = consulta_adql(ra,dec,radio,limite)
    exacta = _ruta_cache(cache,adql)
    def aviso(texto):
        if progreso is not None:
            progreso(texto)

    if exacta.is_file():
        try:
            texto = exacta.read_bytes().decode("utf-8")
            cat = leer_csv_gaia(texto,"Gaia DR3 · caché")
            if not exacta.with_suffix(".json").is_file():
                _metadatos(exacta,ra,dec,radio,limite,"ESA (caché anterior)",texto)
            aviso("Gaia DR3: usando consulta en caché.")
            return cat
        except (OSError,ValueError):
            # Una caché dañada no impide una nueva consulta.
            pass
    cubierto = _leer_cubierto(cache,ra,dec,radio,limite)
    if cubierto is not None:
        aviso("Gaia DR3: usando región ya descargada.")
        return cubierto

    errores = {}
    solicitudes = 0
    fin = time.monotonic() + PRESUPUESTO_RED
    # Un pequeño margen permite reutilizar la región en cartas cercanas.
    # Si hay demasiadas fuentes, pedir sólo el cono exacto (no truncar).
    ampliado = min(5.,radio+min(.1,max(.025,.15*radio)))
    r = ampliado
    for i,(nombre,url) in enumerate(SERVIDORES):
        restante = fin - time.monotonic()
        if restante <= 0:
            break
        aviso(f"Gaia DR3: servidor {i+1}/{len(SERVIDORES)} · {nombre}…")
        while True:
            restante = fin - time.monotonic()
            if restante <= 0:
                break
            consulta = consulta_adql(ra,dec,r,limite)
            try:
                solicitudes += 1
                espera_red = min(timeout,restante/(len(SERVIDORES)-i))
                texto = (_descargar_vizier(ra,dec,r,limite,espera_red,url)
                         if url == VIZIER
                         else _descargar_tap(url,consulta,espera_red))
                cat = leer_csv_gaia(texto,f"Gaia DR3 · {nombre}")
            except CampoDemasiadoDenso:
                if r>radio:
                    r = radio
                    aviso("Campo ampliado demasiado poblado. Consultando el campo exacto…")
                    continue
                raise
            except (OSError,UnicodeError,ValueError,IncompleteRead) as exc:
                errores[nombre] = _error_servicio(exc)
                break
            ruta = _ruta_cache(cache,consulta)
            _guardar_atomico(ruta,texto)
            if ruta.is_file():
                _metadatos(ruta,ra,dec,r,limite,nombre,texto)
            return _recortar(cat,ra,dec,radio,limite,cat.origen)
    raise RuntimeError(f"No se pudo obtener Gaia DR3 después de {solicitudes} solicitudes. "
                       + "; ".join(f"{n}: {e}" for n,e in errores.items()) +
                       ". Intente nuevamente más tarde o utilice un CSV Gaia descargado.")


def propagar_estrellas(cat, epoca_tcb, observador_bari=None):
    """RA/DE ICRS en grados. Movimiento propio tangencial y paralaje anual.

    Gaia pmra = dRA/dt * cos(DE), en mas/año. Se usa una aproximación
    rectilínea sin velocidad radial. Si no hay PM se conserva la posición
    de catálogo; paralajes ausentes o no positivos no se aplican.
    observador_bari: (3,) en UA, ICRF; None para direcciones baricéntricas.
    """
    a, d = np.deg2rad(cat.ra), np.deg2rad(cat.dec)
    ca, sa, cd, sd = np.cos(a), np.sin(a), np.cos(d), np.sin(d)
    n = np.column_stack((cd*ca, cd*sa, sd))
    este = np.column_stack((-sa, ca, np.zeros_like(a)))
    norte = np.column_stack((-sd*ca, -sd*sa, cd))
    valido = np.isfinite(cat.pmra) & np.isfinite(cat.pmdec)
    pra = np.where(valido, cat.pmra, 0.)
    pde = np.where(valido, cat.pmdec, 0.)
    dt = (float(epoca_tcb) - cat.ref_epoch)[:, None]
    n += dt * MAS_RAD * (pra[:, None]*este + pde[:, None]*norte)
    if observador_bari is not None:
        obs = np.asarray(observador_bari, dtype=float)
        if obs.shape != (3,) or not np.all(np.isfinite(obs)):
            raise ValueError("Vector baricéntrico del observador inválido")
        plx = np.where(np.isfinite(cat.parallax) & (cat.parallax > 0), cat.parallax, 0.)
        n -= plx[:, None]*MAS_RAD*obs
    ra = np.rad2deg(np.arctan2(n[:, 1], n[:, 0])) % 360
    dec = np.rad2deg(np.arctan2(n[:, 2], np.hypot(n[:, 0], n[:, 1])))
    return ra, dec
