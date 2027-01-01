"""Selección observacional de MPCORB por bloques, sin dependencia de la GUI.

El cribado de cielo usa órbitas keplerianas osculadoras y DE440/DE440s
para el observador y los iluminadores. No sustituye las efemérides perturbadas.
"""
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
import csv
import html
import json
import warnings

import numpy as np

from .mpcorb import DTYPE, _CAMPOS, _FLOAT, _ENTEROS, _abrir, _encabezado, bloques_mpcorb
from .jpl import JPL, C_UA_DIA
from .kepler import kepler2vector
from .efemerides_jpl import _ECL_EQ, _angulo_dist, _orientacion_sitio, _horizonte, _planeta_luz
from .observacional import _separacion, _movimiento
from .observatorios import Observatorio
from .fotometria_catalogos import CAMPOS, CAMPOS_MP3C, CAMPOS_JPL, CAMPOS_ALCDEF, RECUENTOS, ORDEN_U, IndiceFotometria, vector_pab

CLASES = {
    "todas": "Todas",
    "neo": "NEO (incluye Atira, Aten, Apollo y Amor)",
    "0": "Cinturón principal / sin clasificar (0)",
    "1": "Atira (1)", "2": "Aten (2)", "3": "Apollo (3)", "4": "Amor (4)",
    "5": "Cruzadores de Marte (5)",
    "6": "Hungaria (6)", "7": "Tipo MPC 7 (reservado)",
    "marte": "Grupo Marte histórico (tipos 5, 6, 7)",
    "8": "Hilda (8)", "9": "Troyanos de Júpiter (9)", "10": "Objetos distantes (10)",
    "centauro": "Centauros (aprox. 5,2 ≤ a < 30,1 UA)",
    "tno": "Transneptunianos (aprox. a ≥ 30,1 UA)",
}
BANDERAS = {
    "neo": ("NEO (flag MPC)", 2048),
    "neo_km": ("NEO de 1 km (flag MPC)", 4096),
    "visto_antes": ("Una oposición, observado anteriormente", 8192),
    "critico": ("Objeto numerado crítico", 16384),
    "pha": ("PHA (potencialmente peligroso)", 32768),
}
# clave, etiqueta, precisión de presentación. Los CSV llevan valores decimales.
RANGOS = {
    "fila_mpc": ("Fila MPCORB", 0), "numero": ("Número MPC (numerados)", 0),
    "oposiciones": ("Oposiciones", 0), "observaciones": ("Observaciones", 0),
    "edad_anos": ("Desde última observación (años)", 3), "U_num": ("U numérico (0–9)", 0),
    "arco": ("Arco observado (días)", 1), "incremento": ("Ampliación potencial del arco (%)", 1),
    "a": ("Semieje mayor (UA)", 5), "e": ("Excentricidad", 6), "incli": ("Inclinación (°)", 4),
    "q": ("Perihelio (UA)", 5), "Q": ("Afelio (UA)", 5), "H": ("Magnitud absoluta H", 2),
    "rms": ("RMS residual (″)", 3), "tisserand": ("Tisserand respecto de Júpiter", 4),
    "diametro": ("Diámetro estimado (km)", 3),
}
CAMPOS_CIELO = {
    "ar": ("AR (h)", 6), "de": ("DE (°)", 6), "magnitud": ("Mag V", 2),
    "delta": ("Distancia (UA)", 6), "movimiento": ("Mov. (″/min)", 3),
    "pa": ("PA (°)", 2), "exposicion": ("Exp. máx. (s)", 1),
    "elong_sol": ("El. Sol (°)", 2), "elong_luna": ("El. Luna (°)", 2),
    "altura": ("Alt. (°)", 2), "azimut": ("Az. (°)", 2),
    "altura_sol": ("Alt. Sol (°)", 2), "altura_luna": ("Alt. Luna (°)", 2),
    "fase": ("Fase (°)", 2), "iluminacion_luna": ("Ilum. Luna (%)", 1),
}
CAMPOS_GEOMETRIA = {"PABL": ("PAB longitud actual (°)", 2),
                    "PABB": ("PAB latitud actual (°)", 2)}
DERIVADOS = [("fila_mpc", "i8"), ("arco_estimado", "?")] + [
    (k, "f8") for k in ("arco", "edad_anos", "incremento", "U_num", "tisserand", "diametro")]
RANGOS_FOTOMETRIA = {
    "periodo_rot": ("Período en MP3C o JPL (h)", 5),
    "periodo_mp3c": ("Período MP3C (h)", 5),
    "periodo_jpl": ("Período JPL (h)", 5),
    "mp3c_determinaciones": ("Determinaciones MP3C", 0),
    "alcdef_bloques": ("Bloques ALCDEF", 0),
    "alcdef_obs": ("Mediciones ALCDEF", 0),
    "alcdef_noches": ("Fechas de sesión distintas", 0),
    "alcdef_campanas": ("Grupos temporales (>180 d de separación)", 0),
    "alcdef_horas": ("Duración sumada de bloques (h)", 2),
    "alcdef_error": ("Error fotométrico medio informado (mag)", 4),
    "alcdef_error_pct": ("Mediciones con error positivo (%)", 1),
    "alcdef_ultimo_ano": ("Año de última sesión", 0),
    "alcdef_fase_min": ("Fase histórica mínima (°)", 2),
    "alcdef_fase_max": ("Fase histórica máxima (°)", 2),
    "alcdef_pab_bloques": ("Bloques con PAB", 0),
    "alcdef_pabl_arco": ("Arco circular de longitudes PAB (°)", 2),
    "alcdef_pabb_min": ("Latitud PAB mínima (°)", 2),
    "alcdef_pabb_max": ("Latitud PAB máxima (°)", 2),
    "D": ("D (°) — novedad geométrica", 2),
}
COLUMNAS_MP3C = {
    "periodo_mp3c": RANGOS_FOTOMETRIA["periodo_mp3c"],
    "U_mp3c": ("U fotométrico", None),
    "mp3c_determinaciones": RANGOS_FOTOMETRIA["mp3c_determinaciones"],
}
COLUMNAS_JPL = {"periodo_jpl": RANGOS_FOTOMETRIA["periodo_jpl"]}
COLUMNAS_ALCDEF = {k: RANGOS_FOTOMETRIA[k] if k!="alcdef_ultima" else ("Última sesión ALCDEF",None)
                   for k,_ in CAMPOS_ALCDEF}
COLUMNAS_FUENTES = {"mp3c": COLUMNAS_MP3C, "jpl": COLUMNAS_JPL, "alcdef": COLUMNAS_ALCDEF}
DTYPE_RESULTADO = np.dtype(DTYPE.descr + DERIVADOS + [(k, "f8") for k in (*CAMPOS_CIELO, *CAMPOS_GEOMETRIA, "D")]
                            + CAMPOS_MP3C + CAMPOS_JPL + CAMPOS_ALCDEF)
COLUMNAS = {
    "designacion": ("Objeto", None), "codigo": ("Código MPC", None),
    **CAMPOS_CIELO, **CAMPOS_GEOMETRIA, "D": ("D (°)", 2), **COLUMNAS_MP3C, **COLUMNAS_JPL, **COLUMNAS_ALCDEF, "U": ("U orbital MPC", None), "clase": ("Clase MPC", 0),
    "neo": ("NEO", None), "pha": ("PHA", None), "ultima_obs": ("Últ. obs.", None),
    "arco_mpc": ("Arco MPC original", None), "arco_estimado": ("Arco estimado", None),
    **RANGOS, "epoca_mpc": ("Época MPC (TT)", None), "referencia": ("Referencia", None),
}


@dataclass(frozen=True)
class FiltrosCatalogo:
    rangos: dict = field(default_factory=dict)
    clase: str = "todas"
    numeracion: str = "todas"  # todas, numerados, sin_numerar
    banderas: tuple = ()
    u_especial: bool = False  # si hay rango U, incluir también U no numérico
    solo_arco_exacto: bool = False
    albedo: float = .154


@dataclass(frozen=True)
class FiltrosCielo:
    ar: tuple = (0., 24.)
    de: tuple = (-90., 90.)
    mag_max: float | None = 20.
    elong_sol_min: float = 60.
    elong_luna_min: float = 0.
    altura_min: float | None = None
    sol_alt_max: float | None = None
    delta: tuple = (None, None)
    movimiento: tuple = (None, None)
    escala: float = 1.2  # arcsec/pixel
    traza_px: float = 1.


@dataclass(frozen=True)
class FiltrosFotometria:
    mp3c: Path | None = None
    jpl: Path | None = None
    alcdef: Path | None = None
    estado_periodo: str = "todos"
    calidad_min: str = ""
    rangos: dict = field(default_factory=dict)
    estado_alcdef: str = "todos"
    calidad_max: str = ""


@dataclass(frozen=True)
class SolicitudFiltro:
    catalogo: Path
    fecha_utc: str
    filtros: FiltrosCatalogo = field(default_factory=FiltrosCatalogo)
    cielo: FiltrosCielo | None = None
    kernel: Path | None = None
    sitio: str = ""  # vacío/500: geocentro
    coordenadas: tuple | None = None
    fotometria: FiltrosFotometria = field(default_factory=FiltrosFotometria)
    tipo_cuerpo: str = "asteroide"
    tipo_cometa: str = ""


class FiltroCancelado(Exception):
    pass


def bloques_catalogo(ruta, tamano=50_000):
    """Devuelve el mismo esquema de MPCORB para NPY, Parquet o texto (.gz)."""
    ruta = Path(ruta)
    if tamano < 1:
        raise ValueError("Tamaño de bloque inválido")
    if ruta.suffix.lower() == ".npy":
        cat = np.load(ruta, mmap_mode="r", allow_pickle=False)
        if cat.ndim != 1 or cat.dtype != DTYPE:
            raise ValueError("El NPY no contiene el esquema MPCORB de orbit_calc")
        for i in range(0, len(cat), tamano):
            yield cat[i:i+tamano]
    elif ruta.suffix.lower() == ".parquet":
        from .mpcorb import _verificar_pyarrow
        _verificar_pyarrow()
        import pyarrow.parquet as pq
        for lote in pq.ParquetFile(ruta).iter_batches(batch_size=tamano, columns=list(DTYPE.names)):
            r = np.empty(lote.num_rows, dtype=DTYPE)
            for k in DTYPE.names:
                c = lote.column(lote.schema.get_field_index(k))
                valores = c.to_numpy(zero_copy_only=False)
                if DTYPE[k].kind == "S":
                    valores = ["" if x is None else x for x in valores]
                elif DTYPE[k].kind == "i":
                    valores = np.where(np.isfinite(valores), valores, -1)
                r[k] = valores
            yield r
    elif ruta.suffix.lower() in (".dat", ".gz"):
        yield from bloques_mpcorb(ruta, tamano)
    else:
        raise ValueError("Use MPCORB .npy, .parquet, .DAT o .DAT.gz")


def sexagesimal_entrada(texto, horas=False):
    """Decimal o sexagesimal (espacios/dos puntos), conserva signo de -0."""
    partes = texto.strip().replace(":", " ").split()
    if not 1 <= len(partes) <= 3:
        raise ValueError("Indique un ángulo decimal o sexagesimal")
    valores = [float(p.replace(",", ".")) for p in partes]
    if not np.isfinite(valores).all() or any(not 0 <= p < 60 for p in valores[1:]):
        raise ValueError("Ángulo inválido")
    v = abs(valores[0]) + sum(p / 60**i for i, p in enumerate(valores[1:], 1))
    v = -v if partes[0].startswith("-") else v
    lo, hi = (0, 24) if horas else (-90, 90)
    if not lo <= v <= hi:
        raise ValueError(f"Ángulo fuera de [{lo}, {hi}]")
    return v


def _rango(x, limites):
    lo, hi = limites
    valido = np.isfinite(x)
    if lo is not None:
        valido &= x >= lo
    if hi is not None:
        valido &= x <= hi
    return valido


def _validar_rango(nombre, limites, envolver=False):
    if len(limites) != 2:
        raise ValueError(f"{nombre}: se necesitan dos límites")
    lo, hi = limites
    if any(v is not None and not np.isfinite(v) for v in limites):
        raise ValueError(f"{nombre}: límites no finitos")
    if not envolver and lo is not None and hi is not None and lo > hi:
        raise ValueError(f"{nombre}: mínimo mayor que máximo")


def _validar(s):
    f, c = s.filtros, s.cielo
    if f.clase not in CLASES or f.numeracion not in ("todas", "numerados", "sin_numerar"):
        raise ValueError("Clase o numeración desconocida")
    if not np.isfinite(f.albedo) or not 0 < f.albedo <= 1:
        raise ValueError("Albedo entre 0 (excluido) y 1")
    if any(b not in BANDERAS for b in f.banderas):
        raise ValueError("Bandera MPC desconocida")
    for k, lim in f.rangos.items():
        if k not in RANGOS:
            raise ValueError(f"Filtro desconocido: {k}")
        _validar_rango(RANGOS[k][0], lim)
    p = s.fotometria
    if p.estado_periodo not in ("todos","numerico","sin_numerico","mp3c_fiable","mp3c_sin_fiable",
                                "ambos","solo_mp3c","solo_jpl"):
        raise ValueError("Estado de período fotométrico desconocido")
    if p.estado_alcdef not in ("todos","con","sin"):
        raise ValueError("Estado ALCDEF desconocido")
    if any(u and u not in ORDEN_U for u in (p.calidad_min,p.calidad_max)):
        raise ValueError("Calidad MP3C desconocida")
    if p.calidad_min and p.calidad_max and ORDEN_U[p.calidad_min]>ORDEN_U[p.calidad_max]:
        raise ValueError("Calidad fotométrica mínima mayor que máxima")
    for k, lim in p.rangos.items():
        if k not in RANGOS_FOTOMETRIA:
            raise ValueError(f"Filtro fotométrico desconocido: {k}")
        _validar_rango(RANGOS_FOTOMETRIA[k][0],lim)
        if k not in ("alcdef_pabb_min","alcdef_pabb_max") and any(x is not None and x<0 for x in lim):
            raise ValueError("Los límites fotométricos deben ser no negativos, excepto latitud PAB")
    if not (p.mp3c or p.jpl) and (p.estado_periodo!="todos" or "periodo_rot" in p.rangos):
        raise ValueError("Active y prepare MP3C o JPL para usar esos criterios")
    if not p.mp3c and (p.calidad_min or p.calidad_max or
                        p.estado_periodo.startswith("mp3c_") or any(k in COLUMNAS_MP3C for k in p.rangos)):
        raise ValueError("Active y prepare MP3C para usar esos criterios")
    if not p.jpl and any(k in COLUMNAS_JPL for k in p.rangos):
        raise ValueError("Active y prepare JPL para usar esos criterios")
    if p.estado_periodo in ("ambos","solo_mp3c","solo_jpl") and not (p.mp3c and p.jpl):
        raise ValueError("Active ambas fuentes para comparar MP3C y JPL")
    if not p.alcdef and (p.estado_alcdef!="todos" or any(k in COLUMNAS_ALCDEF for k in p.rangos)):
        raise ValueError("Active y prepare ALCDEF para usar esos criterios")
    if "D" in p.rangos:
        if not p.alcdef or c is None:
            raise ValueError("D requiere ALCDEF y activar el cálculo de cielo")
        if any(x is not None and not 0<=x<=180 for x in p.rangos["D"]):
            raise ValueError("D entre 0 y 180°")
    if c is None:
        return
    for k, lim in (("AR", c.ar), ("DE", c.de), ("Distancia", c.delta), ("Movimiento", c.movimiento)):
        _validar_rango(k, lim, k == "AR")
    if not all(v is not None and 0 <= v <= 24 for v in c.ar):
        raise ValueError("AR entre 0 y 24 h")
    if not all(v is not None and -90 <= v <= 90 for v in c.de):
        raise ValueError("DE entre −90 y 90°")
    if not all(0 <= v <= 180 for v in (c.elong_sol_min, c.elong_luna_min)):
        raise ValueError("Elongaciones entre 0 y 180°")
    if any(v is not None and not -90 <= v <= 90 for v in (c.altura_min, c.sol_alt_max)):
        raise ValueError("Alturas entre −90 y 90°")
    if c.mag_max is not None and not np.isfinite(c.mag_max):
        raise ValueError("Magnitud límite no finita")
    if not np.isfinite([c.escala, c.traza_px]).all() or min(c.escala, c.traza_px) <= 0:
        raise ValueError("Escala y traza deben ser positivas")


def _catalogo(r, inicio, fecha, f, fotometria):
    n = len(r)
    # Primero aplicar los filtros directos. -1 indica datos faltantes.
    m = np.ones(n, dtype=bool)
    cl = r["clase"]
    if f.clase == "neo":
        m &= r["neo"] | np.isin(cl, (1, 2, 3, 4))
    elif f.clase == "marte":
        m &= np.isin(cl, (5, 6, 7))
    elif f.clase == "centauro":
        m &= (cl == 10) & (r["a"] >= 5.2) & (r["a"] < 30.1)
    elif f.clase == "tno":
        m &= (cl == 10) & (r["a"] >= 30.1)
    elif f.clase != "todas":
        m &= cl == int(f.clase)
    if f.numeracion != "todas":
        m &= (r["numero"] > 0) if f.numeracion == "numerados" else (r["numero"] == 0)
    for k in f.banderas:
        m &= (r["flags"] >= 0) & ((r["flags"] & BANDERAS[k][1]) != 0)
    for k, limites in f.rangos.items():
        if k in DTYPE.names:
            x = r[k]
            m &= _rango(x, limites)
            if k in ("observaciones", "oposiciones", "rms"):
                m &= x >= 0
            elif k == "numero":
                m &= x > 0
            elif k == "H":
                m &= x < 99.99
        elif k == "fila_mpc":
            m &= _rango(np.arange(inicio+1, inicio+n+1), limites)
    if f.solo_arco_exacto:
        m &= r["arco_dias"] >= 0
    ids = np.flatnonzero(m)
    if not m.all():
        r = r[ids]
    # Los criterios de fotometría operan sobre los índices pequeños,
    # antes de construir registros detallados o calcular las órbitas.
    claves, coincidencias = None, {}
    if fotometria.hay_criterios and len(r):
        seleccion, claves, coincidencias = fotometria.preseleccionar(r)
        ids, r = ids[seleccion], r[seleccion]
    res = np.empty(len(r), dtype=DTYPE_RESULTADO)
    for k in DTYPE.names:
        res[k] = r[k]
    res["fila_mpc"] = ids+inicio+1
    exacto = r["arco_dias"] >= 0
    intervalo = (r["anio_primera"] >= 0) & (r["anio_ultima"] >= r["anio_primera"])
    res["arco_estimado"] = ~exacto & intervalo
    res["arco"] = np.where(exacto, r["arco_dias"],
                          np.where(intervalo, (r["anio_ultima"]-r["anio_primera"]+1)*365.25, np.nan))
    # MPC sólo suministra la fecha civil de última observación.
    dias = (fecha-r["ultima_obs"])/np.timedelta64(1, "D")
    res["edad_anos"] = dias/365.25
    res["incremento"] = np.divide(100*dias, res["arco"], out=np.full(len(r), np.nan),
                                where=(res["arco"] > 0) & (dias >= 0))
    u = np.frombuffer(r["U"].tobytes(), dtype=np.uint8).astype(float)-48
    res["U_num"] = np.where((u >= 0) & (u <= 9), u, np.nan)
    a, e, inc = r["a"], r["e"], r["incli"]
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        res["tisserand"] = 5.204267/a + 2*np.cos(np.deg2rad(inc))*np.sqrt(a/5.204267*(1-e*e))
        res["diametro"] = np.where(r["H"] < 99.99, 1329/np.sqrt(f.albedo)*10**(-r["H"]/5), np.nan)
    m = np.ones(len(r), dtype=bool)
    for k, limites in f.rangos.items():
        if k not in DTYPE.names and k != "fila_mpc":
            cumple = _rango(res[k], limites)
            if k == "U_num" and f.u_especial:
                cumple |= ~np.isfinite(res[k])
            m &= cumple
    if f.u_especial and "U_num" not in f.rangos:
        m &= ~np.isfinite(res["U_num"])
    if not m.all():
        res = res[m]
        if claves is not None:
            claves = claves[m]
            coincidencias = {k:i[m] for k,i in coincidencias.items()}
    for k in (*CAMPOS_CIELO, *CAMPOS_GEOMETRIA, "D"):
        res[k] = np.nan
    fotometria.completar(res, claves, coincidencias)
    return res


class _Fotometria:
    """Predicados vectorizados sobre índices locales y cruce diferido.

    Construye máscaras una sola vez por consulta. Las restricciones de
    una fuente se aplican primero sobre sus filas, no sobre MPCORB.
    Los demás índices se consultan sólo para los candidatos supervivientes.
    Se conserva una fila sentinela por fuente para representar la ausencia
    de registro (recuentos cero, el resto desconocido), y se reutilizan
    las coincidencias para completar los campos de salida.
    """
    def __init__(self, filtros, indices):
        self.indices = indices
        self.tablas = {}
        self.restricciones = {}
        self.combinados = []
        for tipo,indice in indices.items():
            tabla = np.empty(len(indice.datos)+1,dtype=indice.datos.dtype)
            tabla[:-1] = indice.datos
            tabla["clave"][-1] = b""
            for k,_ in CAMPOS[tipo]:
                tabla[k][-1] = (0 if k in RECUENTOS else
                                np.nan if tabla.dtype[k].kind=="f" else b"")
            self.tablas[tipo]=tabla

        def exigir(tipo, cumple):
            if tipo in self.restricciones:
                self.restricciones[tipo] &= cumple
            else:
                self.restricciones[tipo] = cumple.copy()

        # Los rangos que sólo dependen de una fuente se resuelven sobre
        # su índice (decenas de miles de objetos, no millones de órbitas).
        for k,lim in filtros.rangos.items():
            if k=="periodo_rot":
                self.combinados.append({tipo:_rango(self.tablas[tipo]["periodo_"+tipo],lim)
                                        for tipo in ("mp3c","jpl") if tipo in indices})
            elif k=="D":
                exigir("alcdef",self.tablas["alcdef"]["alcdef_pab_bloques"]>0)
            else:
                tipo=next(t for t,campos in CAMPOS.items() if k in dict(campos))
                exigir(tipo,_rango(self.tablas[tipo][k],lim))
        if filtros.calidad_min:
            exigir("mp3c",self.tablas["mp3c"]["U_mp3c_orden"]>=ORDEN_U[filtros.calidad_min])
        if filtros.calidad_max:
            exigir("mp3c",self.tablas["mp3c"]["U_mp3c_orden"]<=ORDEN_U[filtros.calidad_max])
        if filtros.estado_alcdef!="todos":
            con=self.tablas["alcdef"]["alcdef_bloques"]>0
            exigir("alcdef",con if filtros.estado_alcdef=="con" else ~con)

        estado=filtros.estado_periodo
        periodos={tipo:np.isfinite(self.tablas[tipo]["periodo_"+tipo])
                  for tipo in ("mp3c","jpl") if tipo in indices}
        if estado=="numerico":
            self.combinados.append(periodos)
        elif estado=="sin_numerico":
            for tipo,con in periodos.items():
                exigir(tipo,~con)
        elif estado in ("ambos","solo_mp3c","solo_jpl"):
            for tipo,con in periodos.items():
                exigir(tipo,con if estado in ("ambos","solo_"+tipo) else ~con)
        elif estado in ("mp3c_fiable","mp3c_sin_fiable"):
            fiable=periodos["mp3c"] & (self.tablas["mp3c"]["U_mp3c_orden"]>=ORDEN_U["2-"])
            exigir("mp3c",fiable if estado=="mp3c_fiable" else ~fiable)

        # Primero las máscaras que descartan también todo objeto ausente
        # de su fuente (normalmente las más selectivas).
        self.orden=sorted(self.restricciones,
                          key=lambda t:(self.restricciones[t][-1],self.restricciones[t][:-1].mean()))
        self.hay_criterios=bool(self.orden or self.combinados)

    def preseleccionar(self,r):
        claves=IndiceFotometria.claves_catalogo(r)
        ids=np.arange(len(r))
        coincidencias={}

        def buscar(tipo):
            if tipo not in coincidencias:
                coincidencias[tipo]=self.indices[tipo].buscar_claves(claves)
            return coincidencias[tipo]

        def reducir(m):
            nonlocal ids,claves,coincidencias
            if not m.all():
                ids,claves=ids[m],claves[m]
                coincidencias={k:i[m] for k,i in coincidencias.items()}

        for tipo in self.orden:
            reducir(self.restricciones[tipo][buscar(tipo)])
            if not len(ids):
                break
        # Sólo las alternativas entre fuentes necesitan combinarse:
        # presencia de período en alguna fuente o período en rango general.
        for alternativas in self.combinados:
            if not len(ids):
                break
            m=np.zeros(len(ids),dtype=bool)
            for tipo,acepta in alternativas.items():
                m |= acepta[buscar(tipo)]
            reducir(m)
        return ids,claves,coincidencias

    def completar(self,res,claves,coincidencias):
        if not len(res):
            return
        if claves is None and self.indices:
            claves=IndiceFotometria.claves_catalogo(res)
        for tipo,campos in CAMPOS.items():
            if tipo not in self.tablas:
                for k,_ in campos:
                    res[k]=np.nan if res.dtype[k].kind=="f" else b""
                continue
            i=coincidencias.get(tipo)
            if i is None:
                i=self.indices[tipo].buscar_claves(claves)
            for k,_ in campos:
                res[k]=self.tablas[tipo][k][i]


def _pab(rel, helio):
    """Longitud y latitud eclípticas J2000 del bisector saliente.

    Ambas posiciones están en ICRF; convención de Horizons #43, con
    geometría geométrica aproximada y tiempo de luz al objeto.
    """
    with np.errstate(invalid="ignore", divide="ignore"):
        p = (rel/np.linalg.norm(rel,axis=1)[:,None] +
             helio/np.linalg.norm(helio,axis=1)[:,None]) @ _ECL_EQ
    valido = np.linalg.norm(p,axis=1)>1e-12
    lon = np.rad2deg(np.arctan2(p[:,1],p[:,0]))%360
    lat = np.rad2deg(np.arctan2(p[:,2],np.hypot(p[:,0],p[:,1])))
    return np.where(valido,lon,np.nan),np.where(valido,lat,np.nan)


class _Cielo:
    def __init__(self, t, jpl, observatorio):
        import astropy.units as u
        from astropy.time import Time
        self.jpl, self.sitio = jpl, observatorio.ubicacion if observatorio else None
        self.t = Time([t, t+1*u.min]).tdb
        pos = jpl.posiciones(self.t.jd1, self.t.jd2)
        self.receptor = pos[:, jpl.nombres.index("Tierra")].copy()
        if self.sitio is not None:
            self.rot, desplazamiento = _orientacion_sitio(self.t, self.sitio)
            self.receptor += desplazamiento
        self.ind_sol = jpl.nombres.index("Sol")
        self.sol = _planeta_luz(jpl, self.ind_sol, self.t[:1], self.receptor[:1],
                              pos[:1, self.ind_sol]-self.receptor[:1])[0]
        ind_luna = jpl.nombres.index("Luna")
        self.luna = _planeta_luz(jpl, ind_luna, self.t[:1], self.receptor[:1],
                               pos[:1, ind_luna]-self.receptor[:1])[0]
        demora = np.linalg.norm(self.luna)/C_UA_DIA
        sol_em = jpl.posicion_cuerpo(self.ind_sol, self.t.jd1[0], self.t.jd2[0]-demora)
        fase_luna = _separacion(-self.luna, sol_em-self.receptor[0]-self.luna)
        self.ilum_luna = 50*(1+np.cos(fase_luna))
        self.alt_sol = self.alt_luna = np.nan
        if self.sitio is not None:
            alt, _ = self.horizonte(np.stack((self.sol, self.luna)))
            self.alt_sol, self.alt_luna = alt
        self.ar_sol = _angulo_dist(self.sol)[0]

    def horizonte(self, rel):
        alt, az = _horizonte(rel[None], self.rot[:1], self.sitio)
        return alt[0], az[0]

    def relativo(self, r, indice):
        from astropy.time import Time
        epocas, inv = np.unique(r["epoca"], return_inverse=True)
        ep = Time(epocas, format="jd", scale="tt").tdb
        t = self.t[indice]
        dt = ((t.jd1-ep.jd1)+(t.jd2-ep.jd2))[inv]
        demora = np.zeros(len(r))
        for _ in range(4):
            helio, _v = kepler2vector(r["M"]+r["n"]*(dt-demora), r["peri"], r["node"],
                                     r["incli"], r["e"], r["n"], r["a"])
            helio = helio @ _ECL_EQ.T
            sol = self.jpl.posicion_cuerpo(self.ind_sol, t.jd1, t.jd2-demora)
            rel = helio+sol-self.receptor[indice]
            demora = np.linalg.norm(rel, axis=-1)/C_UA_DIA
        return rel, helio

    def aplicar(self, r, c):
        if c.sol_alt_max is not None and self.alt_sol > c.sol_alt_max:
            return r[:0], 0
        valido = (r["e"] >= 0) & (r["e"] < 1) & (r["a"] > 0) & (r["n"] > 0)
        for k in ("epoca", "M", "peri", "node", "incli", "e", "n", "a"):
            valido &= np.isfinite(r[k])
        descartados = len(r)-np.count_nonzero(valido)
        r = r[valido]
        if not len(r):
            return r, descartados
        rel, helio = self.relativo(r, 0)
        ar, de, delta = _angulo_dist(rel)
        fase = _separacion(-rel, -helio)
        t = np.tan(fase/2)
        G, H = r["G"], r["H"]
        flujo = (1-G)*np.exp(-3.33*t**.63)+G*np.exp(-1.87*t**1.22)
        with np.errstate(divide="ignore", invalid="ignore"):
            mag = H+5*np.log10(delta*np.linalg.norm(helio, axis=-1))-2.5*np.log10(flujo)
        # H=99.99 y G=6.66 aparecen como sentinelas en MPCORB.
        mag = np.where((H < 99.99) & (G >= 0) & (G <= 1) & np.isfinite(mag), mag, np.nan)
        return self.aplicar_geometria(r,c,rel,helio,mag), descartados

    def aplicar_geometria(self,r,c,rel,helio,mag):
        ar,de,delta=_angulo_dist(rel)
        fase=_separacion(-rel,-helio)
        r["ar"], r["de"], r["delta"], r["magnitud"] = ar, de, delta, mag
        r["fase"] = np.rad2deg(fase)
        r["elong_sol"] = np.rad2deg(_separacion(rel, self.sol))
        r["elong_luna"] = np.rad2deg(_separacion(rel, self.luna))
        r["altura_sol"], r["altura_luna"] = self.alt_sol, self.alt_luna
        r["iluminacion_luna"] = self.ilum_luna
        if self.sitio is not None:
            r["altura"], r["azimut"] = self.horizonte(rel)
        lo, hi = c.ar
        m = ((ar >= lo) & (ar <= hi)) if lo <= hi else ((ar >= lo) | (ar <= hi))
        m &= _rango(de, c.de) & (delta > 0) & _rango(delta, c.delta)
        m &= (r["elong_sol"] >= c.elong_sol_min) & (r["elong_luna"] >= c.elong_luna_min)
        if c.mag_max is not None:
            m &= mag <= c.mag_max
        if c.altura_min is not None:
            m &= r["altura"] >= c.altura_min
        r, rel, helio = r[m], rel[m], helio[m]
        if len(r):
            r["PABL"], r["PABB"] = _pab(rel,helio)
            futuro, _ = self.relativo(r, 1)
            mov, pa = _movimiento(rel, futuro, r["ar"], r["de"])
            r["movimiento"], r["pa"] = mov, pa
            r["exposicion"] = np.divide(60*c.escala*c.traza_px, mov,
                                      out=np.full(len(r), np.inf), where=mov > 0)
            if c.movimiento != (None, None):
                r = r[_rango(mov, c.movimiento)]
        return r


def _cabecera(ruta):
    ruta = Path(ruta)
    if ruta.suffix.lower() in (".dat", ".gz"):
        with _abrir(ruta) as f:
            return _encabezado(f)
    if ruta.suffix.lower() == ".parquet":
        from .mpcorb import _verificar_pyarrow
        _verificar_pyarrow()
        import pyarrow.parquet as pq
        meta = pq.ParquetFile(ruta).metadata.metadata or {}
        return meta.get(b"encabezado_mpc", b"").decode("utf-8", errors="replace")
    lado = Path(str(ruta)+".json")
    if lado.exists():
        return json.loads(lado.read_text(encoding="utf-8")).get("encabezado_mpc", "")
    return ""


@dataclass
class ResultadoFiltro:
    solicitud: SolicitudFiltro
    bloques: list
    total: int
    preseleccion: int
    invalidos: int
    segundos: float
    avisos: tuple = ()
    ar_sol: float = 0.
    encabezado_mpc: str = ""
    fuentes_fotometria: dict = field(default_factory=dict)

    def __post_init__(self):
        self._fines = np.cumsum([len(b) for b in self.bloques], dtype=np.int64)

    def __len__(self):
        return int(self._fines[-1]) if len(self._fines) else 0

    def fila(self, i):
        if not 0 <= i < len(self):
            raise IndexError(i)
        b = int(np.searchsorted(self._fines, i, side="right"))
        return self.bloques[b][i-(int(self._fines[b-1]) if b else 0)]

    def columna(self, k):
        return np.concatenate([b[k] for b in self.bloques]) if self.bloques else np.empty(0, dtype=DTYPE_RESULTADO[k])

    def lotes(self, indices=None):
        if indices is None:
            yield from self.bloques
        else:
            ids = np.unique(np.asarray(indices, dtype=np.int64))
            if len(ids) and (ids[0] < 0 or ids[-1] >= len(self)):
                raise IndexError("Selección fuera de rango")
            inicio = 0
            for b in self.bloques:
                i, j = np.searchsorted(ids, (inicio, inicio+len(b)))
                if j > i:
                    yield b[ids[i:j]-inicio]
                inicio += len(b)

    def _campos(self):
        return [k for k in COLUMNAS
                if (self.solicitud.cielo is not None or k not in (*CAMPOS_CIELO,*CAMPOS_GEOMETRIA,"D"))
                and (k!="D" or "alcdef" in self.fuentes_fotometria)
                and all(k not in columnas or tipo in self.fuentes_fotometria
                        for tipo,columnas in COLUMNAS_FUENTES.items())]

    def campos_tabla(self):
        """Selección breve para planificar; _campos conserva la exportación completa."""
        return ["designacion","codigo",*(CAMPOS_CIELO if self.solicitud.cielo else ()),
                "U_mp3c","D","incremento"]

    def _proteger_origen(self, ruta):
        origen = Path(self.solicitud.catalogo).resolve()
        protegidos = [origen, Path(str(origen)+".json")]
        protegidos.extend(Path(v).resolve() for v in (self.solicitud.fotometria.mp3c, self.solicitud.fotometria.jpl,
                                                       self.solicitud.fotometria.alcdef) if v)
        if Path(ruta).resolve() in protegidos:
            raise ValueError("El archivo de exportación no puede ser el catálogo de origen ni su metadata.")

    def exportar_csv(self, ruta, indices=None):
        self._proteger_origen(ruta)
        campos = self._campos()
        s = self.solicitud
        sitio = ("manual: "+", ".join(map(str,s.coordenadas))) if s.coordenadas else (s.sitio or "500")
        with open(ruta, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            fuentes = list(self.fuentes_fotometria)
            w.writerow(["fecha_utc", "observatorio", "modelo",
                        *[f"version_{k}" for k in fuentes], *campos])
            for b in self.lotes(indices):
                w.writerows([s.fecha_utc, sitio, "Kepler+DE440" if s.cielo else "catalogo",
                             *[self.fuentes_fotometria[k] for k in fuentes],
                             *[valor_texto(fila[k], csv=True) for k in campos]] for fila in b)

    def exportar_html(self, ruta, indices=None):
        self._proteger_origen(ruta)
        campos = self._campos()
        e = html.escape
        nota = ("Cielo aproximado: Kepler + DE440/DE440s. Confirmar posiciones con efemérides perturbadas."
                if self.solicitud.cielo is not None else "Selección por metadatos orbitales, sin cálculo de cielo.")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write('<!doctype html><html lang="es"><meta charset="utf-8"><title>orbit_calc — Filtro</title>'
                    '<style>body{font:14px system-ui;margin:24px}table{border-collapse:collapse}'
                    'td,th{border:1px solid #ccc;padding:5px;white-space:nowrap}th{background:#ddd;position:sticky;top:0}'
                    'tr:nth-child(even){background:#f6f6f6}</style><h1>orbit_calc — Filtro</h1>')
            f.write(f"<p>{e(self.solicitud.fecha_utc)} UTC · {e(self.solicitud.sitio or ('Coordenadas manuales' if self.solicitud.coordenadas else 'Geocentro'))} · {e(nota)}</p>"
                    "<p>Fuente: <a href='https://minorplanetcenter.net/'>Minor Planet Center (MPCORB)</a>. "
                    "Arcos por años estimados mediante el criterio histórico; U no representa una incertidumbre angular.</p>")
            if "mp3c" in self.fuentes_fotometria:
                f.write(f"<p>MP3C: Observatoire de la Côte d’Azur y University of Leicester; edición {e(self.fuentes_fotometria['mp3c'])}. Calidad fotométrica distinta del U orbital.</p>")
            if "jpl" in self.fuentes_fotometria:
                f.write(f"<p>NASA/JPL Small-Body Database: {e(self.fuentes_fotometria['jpl'])}. Período sinódico; no se infiere calidad.</p>")
            if "alcdef" in self.fuentes_fotometria:
                f.write(f"<p>ALCDEF: {e(self.fuentes_fotometria['alcdef'])}; cobertura y errores informados de la copia consultada; no equivalen a una evaluación del ajuste.</p>")
            f.write("<table><thead><tr>")
            f.write("".join(f"<th>{e(COLUMNAS[k][0])}</th>" for k in campos)+"</tr></thead><tbody>")
            for b in self.lotes(indices):
                for fila in b:
                    f.write("<tr>"+"".join(f"<td>{e(valor_texto(fila[k], COLUMNAS[k][1]))}</td>" for k in campos)+"</tr>\n")
            f.write("</tbody></table></html>")

    def exportar_npy(self, ruta, indices=None):
        ruta = Path(ruta)
        self._proteger_origen(ruta)
        if ruta.suffix != ".npy":
            raise ValueError("El catálogo debe tener extensión .npy")
        cantidad = len(self) if indices is None else len(np.unique(indices))
        a = np.lib.format.open_memmap(ruta, mode="w+", dtype=DTYPE, shape=(cantidad,))
        inicio = 0
        for b in self.lotes(indices):
            for k in DTYPE.names:
                a[k][inicio:inicio+len(b)] = b[k]
            inicio += len(b)
        a.flush()
        del a
        Path(str(ruta)+".json").write_text(json.dumps({
            "origen": str(self.solicitud.catalogo), "total": cantidad,
            "encabezado_mpc": self.encabezado_mpc,
            "nota": "Subconjunto MPCORB de orbit_calc; elementos osculadores originales, épocas preservadas.",
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    def exportar_mpcorb(self, ruta, indices=None):
        self._proteger_origen(ruta)
        cabecera = self.encabezado_mpc
        if not cabecera:
            cabecera = ("MPCORB subset — orbit_calc\nSource: Minor Planet Center, "
                        "https://minorplanetcenter.net/\n"+"-"*202+"\n")
        with open(ruta, "wb") as f:
            f.write(cabecera.rstrip().encode("utf-8")+b"\n")
            for b in self.lotes(indices):
                for fila in b:
                    f.write(_linea_mpcorb(fila)+b"\n")


def valor_texto(v, precision=None, csv=False):
    if isinstance(v, (bytes, np.bytes_)):
        return v.decode("ascii", errors="replace").strip()
    if isinstance(v, (bool, np.bool_)):
        return ("1" if v else "0") if csv else ("Sí" if v else "No")
    if isinstance(v, np.datetime64):
        return "" if np.isnat(v) else str(v)
    if isinstance(v, (float, np.floating)):
        if np.isnan(v):
            return ""
        if np.isinf(v):
            return "inf" if csv else "∞"
        return str(float(v)) if csv or precision is None else f"{v:.{precision}f}"
    return str(v)


def _linea_mpcorb(fila):
    precisiones = dict(H=2, G=2, M=5, peri=5, node=5, incli=5, e=7, n=8, a=7, rms=2)
    linea = bytearray(b" "*202)
    for k, (ini, fin) in _CAMPOS.items():
        ancho = fin-ini
        v = fila[k]
        if k in _FLOAT:
            s = ""
            if np.isfinite(v):
                for p in range(precisiones[k], -1, -1):
                    s = f"{v:.{p}f}"
                    if len(s) <= ancho:
                        break
        elif k in _ENTEROS:
            s = str(v) if v >= 0 else ""
        else:
            s = valor_texto(v)
        if len(s) > ancho:
            raise ValueError(f"Campo {k} no cabe en formato MPCORB: {s}")
        s = s.ljust(ancho) if k in ("codigo", "designacion") else s.rjust(ancho)
        linea[ini:fin] = s.encode("ascii")
    return bytes(linea)


def calcular_filtro(solicitud, *, tamano=50_000, progreso=None, cancelar=None):
    """progreso(leídos, preseleccionados, encontrados), cancelación por bloque."""
    from astropy.time import Time
    if solicitud.tipo_cuerpo == "cometa":
        from .filtro_cometas import calcular_filtro_cometas
        return calcular_filtro_cometas(solicitud, progreso=progreso, cancelar=cancelar)
    if solicitud.tipo_cuerpo != "asteroide":
        raise ValueError("Tipo de cuerpo desconocido")
    _validar(solicitud)
    inicio = perf_counter()
    t = Time(solicitud.fecha_utc, scale="utc")
    if not t.isscalar:
        raise ValueError("Indique una sola fecha UTC")
    fecha = np.datetime64(t.utc.isot[:10], "D")
    c = solicitud.cielo
    observatorio = None
    if c is not None:
        if solicitud.coordenadas is not None:
            observatorio = Observatorio.desde_coordenadas(*solicitud.coordenadas)
        elif solicitud.sitio.strip() not in ("", "500"):
            observatorio = Observatorio.desde_mpc(solicitud.sitio)
        if observatorio is None and (c.altura_min is not None or c.sol_alt_max is not None):
            raise ValueError("Para filtrar alturas se requiere un observatorio terrestre")
    p = solicitud.fotometria
    indices = {k: IndiceFotometria(v,k) for k,v in (("mp3c",p.mp3c),("jpl",p.jpl),("alcdef",p.alcdef)) if v}
    fuentes = {k:v.version for k,v in indices.items()}
    fotometria = _Fotometria(p,indices)
    total = pre = encontrados = invalidos = 0
    bloques = []
    from contextlib import nullcontext
    with warnings.catch_warnings(record=True) as avisos, (JPL(solicitud.kernel) if c else nullcontext()) as jpl:
        cielo = _Cielo(t, jpl, observatorio) if c else None
        for b in bloques_catalogo(solicitud.catalogo, tamano):
            if cancelar and cancelar():
                raise FiltroCancelado()
            r = _catalogo(b, total, fecha, solicitud.filtros, fotometria)
            total += len(b)
            pre += len(r)
            if cielo and len(r):
                r, inv = cielo.aplicar(r, c)
                invalidos += inv
                if "alcdef" in indices and len(r):
                    r["D"] = indices["alcdef"].distancia_pab(r,vector_pab(r["PABL"],r["PABB"]))
                    if "D" in p.rangos:
                        r = r[_rango(r["D"],p.rangos["D"])]
            if len(r):
                bloques.append(r)
                encontrados += len(r)
            if progreso:
                progreso(total, pre, encontrados)
        if cancelar and cancelar():
            raise FiltroCancelado()
    return ResultadoFiltro(solicitud, bloques, total, pre, invalidos, perf_counter()-inicio,
                           tuple(dict.fromkeys(str(w.message) for w in avisos)),
                           cielo.ar_sol if cielo else 0., _cabecera(solicitud.catalogo), fuentes)
