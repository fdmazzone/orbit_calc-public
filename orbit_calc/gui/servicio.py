"""Solicitudes y resultados de la interfaz, sin dependencia de Qt."""
from .idioma import tr
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
import csv
import json
import re
import warnings

import numpy as np
from astropy.time import Time
import astropy.units as u
from orbit_calc import (JPL, Observatorio, calcular_tabla_observacional,
                        calcular_efemerides_jpl, leer_elementos_mpcorb, leer_asteroides_mat)
from orbit_calc.cometas import seleccionar_cometas, avisos_modelos_cometas
from orbit_calc.marsden import CAMPOS_MARSDEN
from orbit_calc.marcos import MARCOS, PLANETAS, transformar_cartesianas
from orbit_calc.mpcorb import _verificar_pyarrow
from orbit_calc.clones import consultar_covarianza, generar_clones, opciones_estados, GrupoClones, SolucionCovarianza
from orbit_calc.incertidumbre import calcular_incertidumbre_lineal, generar_clones_cartesianos

from orbit_calc_rutas import RAIZ, DATOS
# Etiquetas de pantalla, columna CSV y número de decimales.
COLUMNAS = (
    ("ar", tr("AR (h m s)"), "ar_h", 8), ("de", tr("DE (° ′ ″)"), "de_deg", 8),
    ("sigma_mayor", tr("Semieje mayor 1σ (″)"), "sigma_mayor_arcsec", 3),
    ("sigma_menor", tr("Semieje menor 1σ (″)"), "sigma_menor_arcsec", 3),
    ("pa_incert", tr("PA elipse (°)"), "pa_incert_deg", 2),
    ("magnitud", "Mag V", "magnitud_HG", 2), ("magnitud_cometa", "Mag m1", "magnitud_cometa_m1", 2), ("delta", tr("Delta (UA)"), "delta_ua", 8),
    ("movimiento", 'Mov (″/min)', "mov_arcsec_min", 4), ("pa", "PA (°)", "pa_deg", 3),
    ("altura", "Alt (°)", "altura_deg", 2), ("azimut", "Az (°)", "azimut_deg", 2),
    ("elong_luna", tr("El. Luna (°)"), "elong_luna_deg", 2),
    ("iluminacion_luna", tr("Ilum. Luna"), "iluminacion_luna", 3),
    ("altura_luna", tr("Alt. Luna (°)"), "altura_luna_deg", 2),
    ("elong_sol", tr("El. Sol (°)"), "elong_sol_deg", 2),
    ("altura_sol", tr("Alt. Sol (°)"), "altura_sol_deg", 2),
    ("fase", tr("Fase (°)"), "fase_deg", 2), ("angulo_horario", tr("AH (h)"), "ah_h", 3),
)


def _bloques_identificacion(ruta):
    if ruta.suffix == ".npy":
        cat = np.load(ruta, mmap_mode="r", allow_pickle=False)
        for i in range(0, len(cat), 50000):
            bloque = cat[i:i+50000]
            yield bloque["codigo"].astype(str), bloque["designacion"].astype(str)
    elif ruta.suffix == ".parquet":
        _verificar_pyarrow()
        import pyarrow.parquet as pq
        for lote in pq.ParquetFile(ruta).iter_batches(batch_size=50000, columns=["codigo", "designacion"]):
            yield lote.column(0).to_numpy().astype(str), lote.column(1).to_numpy().astype(str)
    else:
        raise ValueError(tr("Seleccione un catálogo .npy o .parquet"))


def seleccionar_elementos(ruta, objetos):
    """Número, código compacto (sensible a mayúsculas) o designación/nombre exacto.

    Separar varios objetos con comas; los espacios forman parte de la designación.
    Los nombres se resuelven por bloques y se reutiliza el lector de MPCORB.
    """
    ruta = Path(ruta)
    entradas = tuple(s.strip() for s in objetos.split(",") if s.strip())
    if not entradas:
        raise ValueError(tr("Indique al menos un objeto"))
    if entradas == ("*",):
        # Subconjuntos guardados por Filtro: leer de forma lineal, sin
        # buscar cada código en toda la base. No integrar todo MPCORB.
        if ruta.suffix.lower() not in (".npy", ".parquet"):
            raise ValueError(tr("'*' requiere un subconjunto MPCORB .npy o .parquet"))
        from orbit_calc.filtro import bloques_catalogo
        from orbit_calc.efemerides import Elementos
        resultado = []
        for bloque in bloques_catalogo(ruta):
            if len(resultado) + len(bloque) > 100000:
                raise ValueError(tr("El catálogo contiene más de 100.000 objetos; guarde un subconjunto con Filtro."))
            resultado.extend(Elementos(r["designacion"].decode("ascii"), float(r["epoca"]),
                              *(float(r[k]) for k in ("M", "peri", "node", "incli", "e", "n", "a", "H", "G")))
                             for r in bloque)
        if not resultado:
            raise ValueError(tr("El catálogo seleccionado no contiene objetos"))
        return tuple(resultado)
    if all(s.isdecimal() and s.isascii() for s in entradas):
        lector = leer_asteroides_mat if ruta.suffix == ".mat" else leer_elementos_mpcorb
        return lector(ruta, [int(s) for s in entradas])
    if ruta.suffix == ".mat":
        raise ValueError(tr("El catálogo histórico .mat admite sólo números; use MPCORB para nombres y códigos"))
    # Búsqueda por código directa para el caso habitual.
    if all(s.isascii() and 1 <= len(s) <= 7 and " " not in s for s in entradas):
        if all(not s.isdecimal() or len(s) == 5 for s in entradas):
            try:
                return leer_elementos_mpcorb(ruta, codigos=entradas)
            except ValueError:
                pass
    # Resolver las entradas no numéricas incluyendo nombres exactos, sin
    # mantener una copia completa de la base en memoria.
    otros = {s: [set(), set()] for s in entradas if not s.isdecimal()}
    for codigos, nombres in _bloques_identificacion(ruta):
        nombres = np.char.strip(nombres)
        minusculas = np.char.lower(nombres)
        for s, (compactos, designaciones) in otros.items():
            compactos.update(codigos[codigos == s])
            buscado = s.lower()
            indices = np.flatnonzero((minusculas == buscado) | np.char.endswith(minusculas, " " + buscado))
            for i in indices:
                sin_numero = re.sub(r"^\(\d+\)\s*", "", nombres[i])
                if nombres[i].lower() == buscado or sin_numero.lower() == buscado:
                    designaciones.add(codigos[i])
    claves = {}
    for s, (compactos, designaciones) in otros.items():
        candidatos = compactos or designaciones
        if len(candidatos) != 1:
            raise ValueError(tr(f"Objeto {s!r} ausente o no único en MPCORB"))
        claves[s] = next(iter(candidatos))
    numeros = [int(s) for s in entradas if s.isdecimal()]
    por_numero = dict(zip(numeros, leer_elementos_mpcorb(ruta, numeros))) if numeros else {}
    compactos = list(dict.fromkeys(claves.values()))
    por_codigo = dict(zip(compactos, leer_elementos_mpcorb(ruta, codigos=compactos))) if compactos else {}
    return tuple(por_numero[int(s)] if s.isdecimal() else por_codigo[claves[s]] for s in entradas)


@dataclass(frozen=True)
class ConfigClones:
    fuente: str = "JPL"
    cantidad: int = 1000
    semilla: int = 1
    archivo: Path | None = None
    modo: str = "clones"  # "lineal" o "clones"
    cartesiano: bool = False  # compatibilidad con experimentos originales
    actualizar: bool = False


@dataclass(frozen=True)
class Solicitud:
    objetos: str
    inicio_utc: str
    paso_segundos: float
    cantidad: int
    catalogo: Path
    kernel: Path
    metodo: str = "colocacion"
    parametros: object = None
    j2_tierra: bool = True
    relatividad_solar: bool = True
    sitio: str = ""  # vacío: geocentro; código: MPC
    coordenadas: tuple | None = None
    salidas: tuple = ("observacional",)
    planeta_rotante: str = "Tierra"
    clones: ConfigClones | None = None
    tipo_cuerpo: str = "asteroide"
    desgasificacion: bool = True


@dataclass
class Vectores:
    marco: str
    planeta: str
    fechas: tuple
    nombres: tuple
    jd1: np.ndarray
    jd2: np.ndarray
    pos: np.ndarray
    vel: np.ndarray

    @property
    def titulo(self):
        return tr(MARCOS[self.marco]) + (f" — {tr(self.planeta)}" if self.planeta else "")

    def exportar_csv(self, ruta):
        with open(ruta, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["utc", "jd1_tdb", "jd2_tdb", "cuerpo", "marco",
                        "planeta_referencia", "x_ua", "y_ua", "z_ua",
                        "vx_ua_dia", "vy_ua_dia", "vz_ua_dia"])
            for i, nombre in enumerate(self.nombres):
                for j, fecha in enumerate(self.fechas):
                    w.writerow([fecha, float(self.jd1[j]), float(self.jd2[j]),
                                nombre, self.marco, self.planeta,
                                *map(float, self.pos[j, i]), *map(float, self.vel[j, i])])

    def exportar_npz(self, ruta):
        # Sin pickle: las matrices y sus metadatos son arreglos NumPy ordinarios.
        with open(ruta, "wb") as f:
            np.savez_compressed(f, pos=self.pos, vel=self.vel, nombres=self.nombres,
                                utc=self.fechas, jd1_tdb=self.jd1, jd2_tdb=self.jd2,
                                marco=self.marco, planeta_referencia=self.planeta,
                                unidad_pos="UA", unidad_vel=tr("UA/día TDB"))


@dataclass
class Resultado:
    solicitud: Solicitud
    fechas: tuple
    nombres: tuple
    sitio: str
    tabla: dict
    segundos: float
    avisos: tuple
    vectores: tuple = ()
    # Estado de la Tierra en recepción, para paralaje anual de fuentes Gaia.
    tierra_bari: np.ndarray | None = None
    grupo_clones: GrupoClones | None = None
    solucion_cov: SolucionCovarianza | None = None
    cov_cielo: np.ndarray | None = None  # (fecha,2,2), este/norte en arcsec²
    cometas: tuple = ()  # elementos y parámetros efectivamente utilizados

    @property
    def columnas(self):
        return tuple(col for col in COLUMNAS if col[0] in self.tabla)

    def exportar_csv(self, ruta):
        with open(ruta, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            grupo=self.grupo_clones
            sol=self.solucion_cov or (grupo.solucion if grupo else None)
            extra = ("fuente_cov", "solucion_cov", "epoca_cov_jd", "escala_cov", "propagacion_incertidumbre", "semilla", "id_clon") if sol else ()
            encabezado_cometas=("fuente_orbita","referencia_orbita","epoca_orbita_jd","escala_orbita","estado_modelo_ng","marsden_activo",*CAMPOS_MARSDEN) if self.cometas else ()
            w.writerow(["utc", "objeto", "observatorio", "integrador", "j2_tierra", "relatividad_solar",
                        *encabezado_cometas,
                        *extra, *(c[2] for c in self.columnas)])
            for i, nombre in enumerate(self.nombres):
                for j, fecha in enumerate(self.fechas):
                    valores = [float(self.tabla[c[0]][j, i]) for c in self.columnas]
                    modo = ("monte_carlo_cartesiano" if self.solicitud.clones.cartesiano else "monte_carlo_original") if grupo else "lineal"
                    meta = (sol.fuente, sol.identificador, sol.epoca.jd, sol.epoca.scale, modo,
                            grupo.semilla if grupo else "", i if grupo else "") if sol else ()
                    cmeta=()
                    if self.cometas:
                        c=self.cometas[i]; m=c.marsden
                        cmeta=(c.fuente,c.referencia,c.epoca,c.escala or "tt",c.modelo_ng,bool(m and m.activo and self.solicitud.desgasificacion),
                               *(getattr(m,k) if m else "" for k in CAMPOS_MARSDEN))
                    w.writerow([fecha, nombre, self.sitio, self.solicitud.metodo,
                                self.solicitud.j2_tierra, self.solicitud.relatividad_solar,
                                *cmeta,*meta,
                                *(v if np.isfinite(v) else "" for v in valores)])


    def exportar_covarianza_npz(self,ruta):
        """Conserva las matrices celestes y la solución original, sin pickle."""
        sol=self.solucion_cov
        if self.cov_cielo is None or sol is None:
            raise ValueError(tr("No hay covarianza celeste lineal en este resultado"))
        with open(ruta,"wb") as f:
            np.savez_compressed(f,utc=self.fechas,ar_h=self.tabla["ar"][:,0],
                de_deg=self.tabla["de"][:,0],cov_cielo=self.cov_cielo,
                unidades_cielo="arcsec^2",ejes_cielo=("este","norte"),observatorio=self.sitio,
                fuente=sol.fuente,objeto=sol.objeto,solucion=sol.identificador,
                fecha_jd1=sol.epoca.jd1,fecha_jd2=sol.epoca.jd2,escala=sol.epoca.scale,
                coordenadas=sol.coordenadas,etiquetas=sol.etiquetas,unidades=sol.unidades,
                centro=sol.centro,covarianza=sol.covarianza,avisos=self.avisos,
                json_origen=json.dumps(sol.datos_origen,ensure_ascii=False))


def calcular(solicitud):
    """Calcula fuera del hilo gráfico; las advertencias se devuelven al usuario."""
    s = solicitud
    if s.tipo_cuerpo not in ("asteroide", "cometa"):
        raise ValueError(tr("Tipo de cuerpo desconocido"))
    if s.tipo_cuerpo == "cometa" and s.clones is not None:
        raise ValueError(tr("La incertidumbre cometaria todavía no está implementada"))
    if not np.isfinite(s.paso_segundos) or s.paso_segundos <= 0 or s.cantidad < 1:
        raise ValueError(tr("La separación y la cantidad de épocas deben ser positivas"))
    salidas = tuple(dict.fromkeys(s.salidas))
    if not salidas or any(m != "observacional" and m not in MARCOS for m in salidas):
        raise ValueError(tr("Seleccione al menos una opción de salida válida"))
    observacional = "observacional" in salidas
    marcos = tuple(m for m in salidas if m != "observacional")
    if "rotante" in marcos and s.planeta_rotante not in PLANETAS:
        raise ValueError(tr("Seleccione un planeta de referencia"))
    solo_sistema = not s.objetos.strip() and s.clones is None
    if solo_sistema and observacional:
        raise ValueError(tr("Indique al menos un objeto para los datos observacionales"))
    if not solo_sistema and s.clones is None and not s.catalogo.is_file():
        raise FileNotFoundError(tr(f"No se encuentra el catálogo {s.catalogo}"))
    if not s.kernel.is_file():
        raise FileNotFoundError(tr(f"No se encuentra el archivo JPL {s.kernel}"))
    inicio = perf_counter()
    grupo = None
    sol = None
    cov_cielo = None
    avisos_incert = ()
    avisos_cometas = ()
    lineal = s.clones is not None and s.clones.modo == "lineal"
    if lineal and not observacional:
        raise ValueError(tr("La incertidumbre lineal requiere salida observacional"))
    with warnings.catch_warnings(record=True) as avisos:
        if s.clones is not None:
            if s.clones.modo not in ("lineal","clones"):
                raise ValueError(tr("Método de incertidumbre desconocido"))
            if lineal and 25*s.cantidad>100000:
                raise ValueError(tr("Propagación lineal: máximo 4000 fechas por cálculo"))
            if not lineal and (s.clones.cantidad<1 or s.cantidad*(s.clones.cantidad+1)>100000):
                raise ValueError(tr("Se admiten hasta 100.000 filas por cálculo, incluyendo el nominal; reduzca fechas o clones."))
            if not s.clones.archivo and (not s.objetos.strip() or "," in s.objetos or s.objetos.strip()=="*"):
                raise ValueError(tr("Para calcular incertidumbre indique un solo asteroide"))
            sol = consultar_covarianza(s.objetos,s.clones.fuente,archivo=s.clones.archivo,
                                       actualizar=s.clones.actualizar)
            elementos = ()
            if lineal:
                nombres = (f"{sol.objeto} (nominal)",)
            else:
                generador = generar_clones_cartesianos if s.clones.cartesiano else generar_clones
                grupo = generador(sol,s.clones.cantidad,s.clones.semilla)
                nombres = grupo.nombres
        else:
            selector = seleccionar_cometas if s.tipo_cuerpo == "cometa" else seleccionar_elementos
            elementos = () if solo_sistema else selector(s.catalogo, s.objetos)
            nombres = tuple(e.nombre for e in elementos)
        if s.cantidad * len(nombres) > 100000:
            raise ValueError(tr("Esta primera GUI admite hasta 100.000 filas por cálculo; reduzca cantidad u objetos."))
        if marcos and s.cantidad * (len(JPL.nombres) + len(nombres)) * len(marcos) > 1000000:
            raise ValueError(tr("Se admiten hasta 1.000.000 de filas cartesianas por cálculo (sumando marcos)"))
        if s.tipo_cuerpo=="cometa" and elementos and s.desgasificacion:
            avisos_cometas=avisos_modelos_cometas(elementos)
        if observacional and s.coordenadas is not None:
            observatorio = Observatorio.desde_coordenadas(*s.coordenadas, nombre=tr("Coordenadas manuales"))
        elif observacional and s.sitio.strip():
            observatorio = Observatorio.desde_mpc(s.sitio)
        else:
            observatorio = None
        fechas = Time(s.inicio_utc, scale="utc") + np.arange(s.cantidad)*s.paso_segundos*u.s
        opciones = dict(metodo=s.metodo, parametros=s.parametros,
                        j2_tierra=s.j2_tierra, relatividad_solar=s.relatividad_solar)
        if s.tipo_cuerpo=="cometa":
            opciones["desgasificacion"]=s.desgasificacion
        if grupo is not None:
            opciones.update(opciones_estados(grupo))
        with JPL(s.kernel) as jpl:
            if lineal:
                ef,tabla,cov_cielo,avisos_incert = calcular_incertidumbre_lineal(
                    fechas,sol,jpl=jpl,observatorio=observatorio,**opciones)
            elif observacional:
                ef, tabla = calcular_tabla_observacional(
                    fechas, elementos, jpl=jpl, observatorio=observatorio,
                    fotometria=(grupo.solucion.H,grupo.solucion.G) if grupo else None, **opciones)
            else:
                ef = calcular_efemerides_jpl(fechas, elementos, jpl=jpl, **opciones)
                tabla = {}
        fechas_iso = tuple(fechas.utc.iso)
        vectores = []
        n = len(fechas)
        for marco in marcos:
            planeta = s.planeta_rotante if marco == "rotante" else ""
            # La tabla observacional agrega épocas auxiliares para calcular
            # el movimiento; exportamos sólo las fechas pedidas.
            limite = ef.cantidad_planetas+1 if lineal else len(ef.nombres)
            nombres_vec = ef.nombres[:limite]
            pos, vel = transformar_cartesianas(ef.pos_bari[:n,:limite], ef.vel_bari[:n,:limite],
                                                nombres_vec, marco, planeta)
            vectores.append(Vectores(marco, planeta, fechas_iso, nombres_vec,
                                     ef.tiempo.jd1[:n], ef.tiempo.jd2[:n], pos, vel))
    if observatorio is None:
        sitio = tr("Geocentro")
    elif observatorio.codigo:
        sitio = f"{observatorio.codigo} — {observatorio.nombre}"
    else:
        sitio = tr("Manual: ") + ", ".join(str(x) for x in s.coordenadas)
    advertencias = tuple(dict.fromkeys(str(a.message) for a in avisos))
    if s.tipo_cuerpo == "cometa" and elementos:
        advertencias += avisos_cometas
        advertencias += (tr("m1 es una magnitud total estimada; no se incluyen fragmentación ni presión de radiación separada."),)
        if not s.desgasificacion:
            advertencias += (tr("Desgasificación desactivada por el usuario."),)
        if any(e.fuente=="MPC" for e in elementos):
            advertencias += (tr("Órbitas MPC: CometEls no incluye coeficientes de desgasificación; sólo gravedad."),)
        if s.desgasificacion and any(e.marsden and e.marsden.activo and e.marsden.DT for e in elementos):
            advertencias += (tr("Marsden asimétrico: distancia retardada aproximada con la cónica osculadora instantánea."),)
        advertencias += tuple(f"{e.nombre}: {e.referencia}; "+(tr("Marsden activo") if s.desgasificacion and e.marsden and e.marsden.activo else tr("ley NG pendiente; sólo gravedad") if e.modelo_ng=="pendiente" and s.desgasificacion else tr("sin aceleración no gravitatoria")) for e in elementos if e.fuente=="JPL")
        if any(not e.epoca_explicita for e in elementos):
            advertencias += (tr("Hay cometas sin época osculadora explícita: se empleó la fecha de perihelio."),)
    if sol is not None and sol.fuente=="JPL":
        orb=sol.datos_origen.get("orbit",{})
        if orb.get("first_obs") and orb.get("last_obs"):
            try:
                a,b=Time(orb["first_obs"],scale="utc"),Time(orb["last_obs"],scale="utc")+1*u.day
                distancia=max(0.,float((a.tdb-sol.epoca.tdb).to_value(u.day)),float((sol.epoca.tdb-b.tdb).to_value(u.day)))
                if distancia>7 and grupo is not None:
                    advertencias+=(tr(f"La época JPL está a {distancia:.1f} días del arco publicado (umbral de aviso: 7 días). "
                                    "La normal de muestreo puede ser una mala aproximación; no se transportó a otra época."),)
            except (ValueError,TypeError):
                advertencias+=(tr("No se pudo interpretar el arco publicado de JPL."),)
    if grupo is not None:
        advertencias = grupo.solucion.avisos+advertencias
    elif sol is not None:
        advertencias = tuple(a for a in sol.avisos if tr("normal multivariada") not in a)+avisos_incert+advertencias
    return Resultado(s, fechas_iso, nombres, sitio, tabla,
                     perf_counter()-inicio, advertencias,
                     tuple(vectores), ef.pos_bari[:len(fechas_iso), ef.nombres.index("Tierra")].copy(),grupo,sol,cov_cielo,elementos if s.tipo_cuerpo=="cometa" else ())


def sexagesimal(valor, horas=False):
    """Redondeo a centésimas de segundo con acarreo y signo de declinación."""
    if not np.isfinite(valor):
        return "--"
    n = round(abs(valor)*360000)
    if horas:
        n %= 24*360000
    mayor, resto = divmod(n, 360000)
    minuto, centesimas = divmod(resto, 6000)
    signo = "" if horas else ("-" if np.signbit(valor) else "+")
    return f"{signo}{mayor:02d} {minuto:02d} {centesimas/100:05.2f}"
