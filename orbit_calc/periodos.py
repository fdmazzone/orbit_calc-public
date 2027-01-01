"""Búsqueda de períodos sinódicos por ajuste de Fourier a varias sesiones."""
import csv
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from scipy.optimize import minimize_scalar

ORDEN_FOURIER_PREDETERMINADO = 4


@dataclass(frozen=True)
class SesionFotometrica:
    nombre: str
    jd: np.ndarray
    magnitud: np.ndarray
    observatorio: str = ""
    incertidumbre_mag: np.ndarray | None = None
    objeto: str = ""
    observador: str = ""


def _leer_fotometria(archivo, ruta, observatorio, columna_jd, columna_mag,
                     lineas_omitidas, separador, decimal):
    if min(columna_jd, columna_mag) < 1 or columna_jd == columna_mag:
        raise ValueError("Elegí dos columnas distintas, numeradas desde 1")
    for _ in range(lineas_omitidas):
        next(archivo, None)

    filas = []
    for numero, linea in enumerate(archivo, lineas_omitidas + 1):
        linea = linea.strip()
        if not linea or linea.startswith(("#", "%")):
            continue
        delimitador = separador
        if delimitador is None:
            delimitador = "," if "," in linea else ";" if ";" in linea else ""
            if delimitador == ",":
                linea = linea.replace(";", ",")
        campos = (next(csv.reader([linea], delimiter=delimitador, skipinitialspace=True))
                  if delimitador else linea.split())
        try:
            valores = tuple(float(campos[i-1].replace(decimal, "."))
                            for i in (columna_jd, columna_mag))
            if not np.isfinite(valores).all():
                raise ValueError
        except (IndexError, ValueError) as exc:
            raise ValueError(f"{ruta.name}, línea {numero}: JD o magnitud inválidos") from exc
        filas.append(valores)

    if not filas:
        raise ValueError(f"{ruta.name}: no quedaron mediciones para importar")
    jd, magnitud = np.asarray(filas).T
    nombre = f"{observatorio} · {ruta.name}" if observatorio else ruta.name
    return SesionFotometrica(nombre, jd, magnitud, observatorio)


def leer_sesion_periodos(ruta):
    """Lee el formato histórico: código, columna JD y columna de magnitud."""
    ruta = Path(ruta)
    with ruta.open(encoding="utf-8-sig") as archivo:
        try:
            codigo, columna_jd, columna_mag, *_ = archivo.readline().split()
            columnas = int(columna_jd), int(columna_mag)
            if len(codigo) != 3 or min(columnas) < 1 or columnas[0] == columnas[1]:
                raise ValueError
        except ValueError as exc:
            raise ValueError(
                f"{ruta.name}: se espera una cabecera como I20 1 3 "
                "(observatorio, columna JD, columna magnitud). "
                "Para otros archivos, usá Importar con columnas…"
            ) from exc

        archivo.seek(0)
        return _leer_fotometria(archivo, ruta, codigo.upper(), *columnas, 1, None, ".")


def leer_sesion_gora(ruta):
    """Lee informes de GORA Fotometría (GJD_UTC MAG +/-).

    El código local del observatorio se conserva, aunque no esté en el
    MPC. Las incertidumbres son las informadas, no residuos del ajuste.
    """
    ruta = Path(ruta)
    lineas = ruta.read_text(encoding="utf-8-sig").splitlines()
    inicio = next((i for i, linea in enumerate(lineas)
                   if linea.upper().split() == ["GJD_UTC", "MAG", "+/-"]), None)
    if inicio is None:
        raise ValueError(f"{ruta.name}: no contiene una tabla GJD_UTC MAG +/-")
    datos = []
    for i, linea in enumerate(lineas[inicio+1:], inicio+2):
        linea = linea.strip()
        if not linea or set(linea) <= {"-"}:
            if datos:
                break
            continue
        if linea.lower().startswith(("observador:", "gora fotometría")):
            break
        try:
            fila = tuple(map(float, linea.split()))
            if len(fila) != 3 or not np.isfinite(fila).all() or fila[0] < 2000000 or fila[2] < 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"{ruta.name}, línea {i}: fila fotométrica inválida") from exc
        datos.append(fila)
    if not datos:
        raise ValueError(f"{ruta.name}: no contiene mediciones")
    footer = next((re.match(r"^Observador:\s*(.*?)\s*-\s*([A-Z0-9]{3})\s*$",
                            l.strip(), flags=re.I) for l in lineas
                   if l.strip().lower().startswith("observador:")), None)
    if footer is None:
        raise ValueError(f"{ruta.name}: falta Observador: nombre - código")
    observador, codigo = footer.groups()
    nombre_objeto = re.match(r"^(\d+)_([^_]+)_\d{4}_", ruta.stem)
    objeto = f"({nombre_objeto[1]}) {nombre_objeto[2]}" if nombre_objeto else ""
    jd, mag, sigma = np.asarray(datos, dtype=float).T
    return SesionFotometrica(f"{codigo.upper()} · {ruta.name}", jd, mag,
                             codigo.upper(), sigma, objeto, observador)


def importar_sesion_fotometrica(ruta, *, columna_jd, columna_mag, observatorio="",
                                lineas_omitidas=0, separador=None, decimal="."):
    """Importa una sesión sin cabecera especial, con columnas basadas en 1.

    separador: None para detectar, "" para espacios, o uno de ",;\t".
    El código de observatorio es opcional y se conserva en la sesión.
    """
    ruta = Path(ruta)
    observatorio = observatorio.strip().upper()
    if observatorio and (len(observatorio) != 3 or not observatorio.isascii()
                          or not observatorio.isalnum()):
        raise ValueError("El código de observatorio debe tener tres caracteres alfanuméricos")
    if lineas_omitidas < 0 or separador not in (None, "", ",", ";", "\t"):
        raise ValueError("Revisá el separador y la cantidad de líneas a omitir")
    if decimal not in (".", ",") or (decimal == "," and separador in (None, ",")):
        raise ValueError("Para coma decimal, elegí punto y coma, tabulador o espacios")
    with ruta.open(encoding="utf-8-sig") as archivo:
        return _leer_fotometria(archivo, ruta, observatorio, columna_jd, columna_mag,
                                lineas_omitidas, separador, decimal)


def quitar_mediciones_repetidas(sesion, anteriores=()):
    """Quita pares JD/magnitud repetidos del mismo observatorio.

    Se tolera redondeo de hasta 0,05 segundos y 0,0005 magnitudes.
    Las fechas coincidentes con magnitudes distintas se conservan y se
    informan, porque pueden ser otras reducciones de una misma imagen.
    """
    tolerancia_jd = .05/86400
    tolerancia_mag = .0005
    indice = {}

    def registrar(jd, magnitud):
        celda = int(jd / tolerancia_jd)
        indice.setdefault(celda, []).append((jd, magnitud))

    codigo = sesion.observatorio.strip().upper()
    for anterior in anteriores:
        if anterior.observatorio.strip().upper() == codigo:
            for jd, magnitud in zip(anterior.jd, anterior.magnitud):
                registrar(jd, magnitud)

    conservar = np.ones(len(sesion.jd), dtype=bool)
    discrepancias = 0
    for i, (jd, magnitud) in enumerate(zip(sesion.jd, sesion.magnitud)):
        celda = int(jd / tolerancia_jd)
        coincidentes = [m for c in (celda-1, celda, celda+1)
                        for t, m in indice.get(c, ()) if abs(jd-t) <= tolerancia_jd]
        if any(abs(magnitud-m) <= tolerancia_mag for m in coincidentes):
            conservar[i] = False
        else:
            discrepancias += bool(coincidentes)
            registrar(jd, magnitud)

    repetidas = int(np.count_nonzero(~conservar))
    if repetidas:
        sesion = replace(sesion, jd=sesion.jd[conservar], magnitud=sesion.magnitud[conservar],
                         incertidumbre_mag=None if sesion.incertidumbre_mag is None
                         else sesion.incertidumbre_mag[conservar])
    return sesion, repetidas, discrepancias


def cargar_sesiones_periodos(rutas):
    """Carga los archivos históricos válidos y devuelve el detalle de incidencias."""
    sesiones, incidencias = [], []
    for ruta in rutas:
        try:
            with Path(ruta).open(encoding="utf-8-sig") as archivo:
                primera = archivo.readline().strip().upper()
            sesion = leer_sesion_gora(ruta) if primera.startswith("FOTOMETRÍA") else leer_sesion_periodos(ruta)
        except (OSError, ValueError, csv.Error) as exc:
            mensaje = str(exc)
            nombre = Path(ruta).name
            incidencias.append(mensaje if mensaje.startswith(nombre) else f"{nombre}: {mensaje}")
            continue
        sesion, repetidas, discrepancias = quitar_mediciones_repetidas(sesion, sesiones)
        if repetidas:
            detalle = ("sesión duplicada, omitida por completo" if not sesion.jd.size
                       else "se conservaron las demás mediciones")
            incidencias.append(f"{sesion.nombre}: {repetidas} mediciones repetidas; {detalle}.")
        if discrepancias:
            incidencias.append(f"{sesion.nombre}: {discrepancias} fechas coinciden con "
                               "magnitudes distintas. Se conservaron para revisión.")
        if sesion.jd.size:
            sesiones.append(sesion)
    return tuple(sesiones), tuple(incidencias)


@dataclass(frozen=True)
class PreparacionFotometrica:
    """Sesiones reducidas sin modificar las originales; geometría por sesión."""
    sesiones: tuple
    geometria: tuple
    objeto: str
    escala_entrada: str
    tiempo_luz: bool
    distancias: bool
    fase: bool
    G: float | None
    geocentrico: bool = False

    @property
    def resumen(self):
        partes = ["JD TDB", "geocentro"] if self.geocentrico else ["JD TDB"]
        if self.tiempo_luz:
            partes.append("tiempo de luz")
        if self.distancias:
            partes.append("distancias")
        if self.fase:
            partes.append(f"fase H-G (G={self.G:.3f})")
        return f"{self.objeto} · " + " + ".join(partes)


def aplicar_correcciones_fotometricas(sesion, geometria, *, escala="utc",
                                     tiempo_luz=True, distancias=True,
                                     fase=True, G=None):
    """Reduce una sesión a partir de geometría ya calculada.

    r y delta en UA; fase en grados; tiempo de luz en días. Los tiempos
    resultantes son JD TDB (de emisión si se aplica tiempo de luz). La
    magnitud se reduce a distancias unitarias y/o fase cero. H no es
    necesario: se conserva toda la modulación rotacional y el nivel de magnitud.
    """
    from astropy.time import Time
    import astropy.units as u
    if escala not in ("utc", "tt", "tdb"):
        raise ValueError("Escala temporal de entrada desconocida (UTC, TT o TDB)")
    jd = np.asarray(sesion.jd, dtype=float)
    mag = np.array(sesion.magnitud, dtype=float, copy=True)
    if jd.ndim != 1 or jd.shape != mag.shape or not jd.size:
        raise ValueError(f"{sesion.nombre}: JD y magnitud deben ser vectores del mismo tamaño")
    if not np.isfinite(jd).all() or not np.isfinite(mag).all():
        raise ValueError(f"{sesion.nombre}: hay mediciones no finitas")
    t = Time(jd, format="jd", scale=escala).tdb
    def columna(nombre):
        v = np.asarray(geometria[nombre], dtype=float)
        if v.shape != jd.shape or not np.all(np.isfinite(v)):
            raise ValueError(f"{sesion.nombre}: geometría inválida ({nombre})")
        return v
    if tiempo_luz:
        demora = columna("tiempo_luz_dias")
        if np.any(demora < 0):
            raise ValueError("El tiempo de luz no puede ser negativo")
        t = t - demora*u.day
    if distancias:
        r, delta = columna("r"), columna("delta")
        if np.any(r <= 0) or np.any(delta <= 0):
            raise ValueError("Las distancias deben ser positivas")
        mag -= 5*np.log10(r*delta)
    if fase:
        if G is None or not np.isfinite(G):
            raise ValueError("Indique un G finito para la corrección de fase H-G")
        alfa = columna("fase")
        if np.any((alfa < 0) | (alfa >= 180)):
            raise ValueError("Ángulo de fase fuera del dominio de la ley H-G")
        x = np.tan(np.deg2rad(alfa)/2)
        flujo = (1-G)*np.exp(-3.33*x**.63) + G*np.exp(-1.87*x**1.22)
        if not np.all(np.isfinite(flujo) & (flujo > 0)):
            raise ValueError("La ley H-G produce un flujo no positivo; revise G y los ángulos de fase")
        mag += 2.5*np.log10(flujo)
    return replace(sesion, jd=t.jd, magnitud=mag)


def corregir_sesiones(sesiones, elemento, *, jpl, escala="utc", tiempo_luz=True,
                      distancias=True, fase=True, G=None, geocentrico=False, **opciones):
    """Integra una única vez para todas las épocas fotométricas y sitios.

    El catálogo debe contener el mismo objeto medido en todas las sesiones.
    El observatorio se toma de cada sesión; 500 significa geocentro.
    Los códigos ausentes/desconocidos se rechazan, nunca se sustituyen
    silenciosamente por el geocentro.
    """
    from astropy.time import Time
    from .efemerides_jpl import calcular_efemerides_jpl
    from .observacional import geometria_fotometrica
    from .observatorios import Observatorio
    sesiones = tuple(sesiones)
    if not sesiones:
        raise ValueError("Cargue al menos una sesión")
    if escala not in ("utc", "tt", "tdb"):
        raise ValueError("Escala temporal de entrada desconocida (UTC, TT o TDB)")
    conocidos = {s.objeto for s in sesiones if s.objeto}
    if len(conocidos) > 1:
        raise ValueError("Las sesiones corresponden a asteroides diferentes")
    for obj in conocidos:
        numero = re.match(r"^\((\d+)\)", obj)
        catalogado = re.match(r"^\((\d+)\)", elemento.nombre)
        if numero and catalogado and numero[1] != catalogado[1]:
            raise ValueError(f"Las sesiones de {obj} no corresponden a {elemento.nombre}")
    sitios = {}
    fechas = []
    grupos = {}
    inicio = 0
    for i, s in enumerate(sesiones):
        codigo = "500" if geocentrico else s.observatorio.strip().upper()
        if not codigo:
            raise ValueError(f"{s.nombre}: falta el código MPC del observatorio (500: geocentro explícito)")
        if codigo not in sitios:
            sitios[codigo] = None if codigo == "500" else Observatorio.desde_mpc(codigo)
        jd, mag = np.asarray(s.jd, dtype=float), np.asarray(s.magnitud, dtype=float)
        if jd.ndim != 1 or jd.shape != mag.shape or not jd.size:
            raise ValueError(f"{s.nombre}: JD y magnitud deben ser vectores del mismo tamaño")
        if not np.isfinite(jd).all() or not np.isfinite(mag).all():
            raise ValueError(f"{s.nombre}: hay mediciones no finitas")
        fechas.append(jd)
        grupos.setdefault(codigo, []).append((i, np.arange(inicio, inicio+len(jd))))
        inicio += len(jd)
    G = float(elemento.G if G is None else G) if fase else None
    if fase and not np.isfinite(G):
        raise ValueError("El catálogo no contiene un G válido: indique uno manualmente o desactive fase H-G")
    tiempo = Time(np.concatenate(fechas), format="jd", scale=escala)
    ef = calcular_efemerides_jpl(tiempo, (elemento,), jpl=jpl, **opciones)
    reducidas, geometrias = [None]*len(sesiones), [None]*len(sesiones)
    for codigo, grupo in grupos.items():
        I = np.concatenate([indices for _, indices in grupo])
        geo = geometria_fotometrica(ef, jpl=jpl, observatorio=sitios[codigo], indices=I)
        inicio = 0
        for i, indices in grupo:
            corte = slice(inicio, inicio+len(indices))
            valores = {k: v[corte, 0] for k, v in geo.items()}
            reducidas[i] = aplicar_correcciones_fotometricas(
                sesiones[i], valores, escala=escala, tiempo_luz=tiempo_luz,
                distancias=distancias, fase=fase, G=G)
            geometrias[i] = valores
            inicio += len(indices)
    return PreparacionFotometrica(tuple(reducidas), tuple(geometrias),
                                 elemento.nombre, escala, tiempo_luz,
                                 distancias, fase, G, geocentrico)


@dataclass(frozen=True)
class CurvaPlegada:
    fase: np.ndarray
    magnitud_corregida: np.ndarray
    modelo: np.ndarray
    offsets: np.ndarray
    sigma_periodo_h: float = np.nan
    residuos: np.ndarray | None = None
    incluidas: np.ndarray | None = None
    rms_original: float = np.nan
    criterio: float = np.nan
    pesos_huber: np.ndarray | None = None


@dataclass(frozen=True)
class AvanceBusquedaPeriodos:
    """Avance medido en unidades de trabajo de la etapa actual, no en tiempo."""
    etapa: int
    etapas: int
    descripcion: str
    completadas: int
    total: int
    unidad: str


@dataclass(frozen=True)
class BusquedaPeriodos:
    periodos_h: np.ndarray
    rms: np.ndarray
    candidatos: tuple
    fase: np.ndarray
    magnitud_corregida: np.ndarray
    sesion: np.ndarray
    fase_modelo: np.ndarray
    modelo: np.ndarray
    offsets: np.ndarray
    curvas: tuple[CurvaPlegada, ...]
    rechazo_sigma: float | None = None
    metodo: str = "cuadrados"
    huber_delta: float | None = None
    criterio_barrido: np.ndarray | None = None


def exportar_curva_csv(ruta, originales, resultado, indice=0, preparacion=None):
    """Exporta cada medición con la reducción y el candidato seleccionado.

    Conserva la magnitud y el JD de entrada, el offset ajustado y
    la fase rotacional; deja vacía la geometría si no se calculó.
    Es CSV de análisis, no un archivo ALCDEF listo para publicar.
    """
    originales = tuple(originales)
    if not 0 <= indice < len(resultado.candidatos):
        raise ValueError("Seleccione un candidato válido")
    reducidas = preparacion.sesiones if preparacion is not None else originales
    if len(reducidas) != len(originales):
        raise ValueError("La preparación no corresponde a las sesiones originales")
    cantidades = [len(s.jd) for s in originales]
    if (any(len(s.jd) != n for s, n in zip(reducidas, cantidades)) or
            not np.array_equal(resultado.sesion, np.repeat(np.arange(len(originales)), cantidades))):
        raise ValueError("El resultado no corresponde a las sesiones originales")
    periodo, rms = resultado.candidatos[indice]
    curva = resultado.curvas[indice]
    cabecera = ("objeto", "sesion", "observatorio", "observador", "escala_jd_original",
                "jd_original", "mag_original", "incertidumbre_mag", "escala_jd_ajuste", "jd_ajuste",
                "mag_preparada", "offset_mag", "mag_alineada", "fase_rotacion", "residuo_mag", "incluida",
                "r_ua", "delta_ua", "fase_solar_deg", "tiempo_luz_dias",
                "corregir_tiempo_luz", "corregir_distancias", "corregir_fase", "G", "geocentrico", "rechazo_sigma",
                "periodo_h", "sigma_formal_h", "rms_mag", "metodo_ajuste",
                "huber_delta_mag", "criterio_orden_mag", "peso_huber")
    with Path(ruta).open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.writer(archivo)
        escritor.writerow(cabecera)
        inicio = 0
        for i, (s, reducida) in enumerate(zip(originales, reducidas)):
            m = len(s.jd)
            geo = preparacion.geometria[i] if preparacion is not None else None
            for k in range(m):
                j = inicio+k
                datos_geo = [geo[n][k] for n in ("r", "delta", "fase", "tiempo_luz_dias")] if geo else [""]*4
                escritor.writerow([
                    preparacion.objeto if preparacion else s.objeto, s.nombre, s.observatorio, s.observador,
                    preparacion.escala_entrada.upper() if preparacion else ("UTC" if s.objeto and s.observador else ""),
                    s.jd[k], s.magnitud[k], "" if s.incertidumbre_mag is None else s.incertidumbre_mag[k],
                    "TDB" if preparacion else ("UTC" if s.objeto and s.observador else ""),
                    reducida.jd[k], reducida.magnitud[k], curva.offsets[i],
                    curva.magnitud_corregida[j], curva.fase[j],
                    curva.residuos[j] if curva.residuos is not None else "",
                    int(curva.incluidas[j]) if curva.incluidas is not None else 1, *datos_geo,
                    int(preparacion.tiempo_luz) if preparacion else 0,
                    int(preparacion.distancias) if preparacion else 0,
                    int(preparacion.fase) if preparacion else 0,
                    preparacion.G if preparacion and preparacion.G is not None else "",
                    int(preparacion.geocentrico or s.observatorio == "500") if preparacion else "",
                    resultado.rechazo_sigma if resultado.rechazo_sigma is not None else "",
                    periodo, curva.sigma_periodo_h if np.isfinite(curva.sigma_periodo_h) else "", rms,
                    resultado.metodo, resultado.huber_delta if resultado.huber_delta is not None else "",
                    curva.criterio if np.isfinite(curva.criterio) else "",
                    curva.pesos_huber[j] if curva.pesos_huber is not None else ""])
            inicio += m


def _huber_pesos(residuos, delta):
    """Pesos IRLS de Huber; todos los puntos conservan peso positivo."""
    return delta / np.maximum(np.abs(residuos), delta)


def _huber_escala(residuos, delta):
    """Raíz de 2 veces la pérdida media de Huber, en magnitudes."""
    u = np.abs(residuos)
    # 2 rho = u² - max(u-delta, 0)², escrito sin cancelación para |r| grande.
    return np.sqrt(np.mean(np.where(u <= delta, u*u, delta*(2*u-delta)), axis=-1))


def _irls_huber(Q, y, delta, *, iteraciones=20, preciso=False):
    """IRLS sobre una base ortonormal Q, una o varias frecuencias.

    Los sistemas ponderados son pequeños (número de coeficientes).
    La base QR evita cuadrar el mal condicionamiento del diseño original.
    El barrido usa lotes; el refinamiento usa convergencia más estricta.
    """
    QT = np.swapaxes(Q, -2, -1)
    z = (QT @ y[..., None])[..., 0]
    escala = max(delta*np.sqrt(len(y)), 1e-12)
    tolerancia = 1e-9*escala if preciso else 1e-6*escala
    for _ in range(iteraciones):
        residuos = y - (Q @ z[..., None])[..., 0]
        w = _huber_pesos(residuos, delta)
        A = QT*w[..., None, :]
        try:
            nueva = np.linalg.solve(A @ Q, A @ np.broadcast_to(y, w.shape)[..., None])[..., 0]
        except np.linalg.LinAlgError:
            # En un caso numéricamente singular, utilizar el ajuste
            # ponderado mediante SVD en cada sistema del lote.
            nueva = np.array([np.linalg.lstsq(q*np.sqrt(p)[:, None], y*np.sqrt(p),
                                             rcond=None)[0]
                              for q, p in zip(Q, w)])
        cambio = np.max(np.linalg.norm(nueva-z, axis=-1))
        z = nueva
        if cambio <= tolerancia:
            break
    if preciso:
        # En frecuencias difíciles, verificar el óptimo convexo por
        # la condición de primer orden y completar con SciPy si hace falta.
        from scipy.optimize import least_squares
        for i, q in enumerate(Q):
            res = q @ z[i] - y
            grad = q.T @ np.clip(res, -delta, delta)
            if np.linalg.norm(grad) > max(1e-10, 1e-7*escala):
                sol = least_squares(lambda a: q@a-y, z[i], jac=lambda a: q.copy(),
                                    loss="huber", f_scale=delta, max_nfev=200,
                                    gtol=1e-11, ftol=1e-12, xtol=1e-12)
                # SciPy escala internamente el Jacobiano robusto: devolver
                # una copia evita que modifique la base ortonormal.
                z[i] = sol.x
                if not sol.success:
                    raise RuntimeError("El ajuste de Huber no convergió")
    return z


def _qr_huber(matrices, y, delta, *, preciso=False):
    """Regresión robusta por lote; devuelve criterio, RMS y coeficientes."""
    Q, R = np.linalg.qr(matrices, mode="reduced")
    singulares = np.linalg.svd(R, compute_uv=False)
    validas = singulares[:, -1] > singulares[:, 0]*max(matrices.shape[-2:])*np.finfo(float).eps
    criterio = np.full(len(matrices), np.inf)
    rms = np.full(len(matrices), np.inf)
    coef = np.full((len(matrices), matrices.shape[-1]), np.nan)
    if np.any(validas):
        q = Q[validas]
        z = _irls_huber(q, y, delta, iteraciones=100 if preciso else 20, preciso=preciso)
        residuos = y-(q @ z[..., None])[..., 0]
        criterio[validas] = _huber_escala(residuos, delta)
        rms[validas] = np.sqrt(np.mean(residuos**2, axis=-1))
        coef[validas] = np.linalg.solve(R[validas], z[..., None])[..., 0]
    return criterio, rms, coef


def buscar_periodos(sesiones, minimo_h, maximo_h, *, orden=ORDEN_FOURIER_PREDETERMINADO, corregir_offsets=True,
                    rechazo_sigma=None, max_candidatos=30, metodo="cuadrados",
                    huber_delta=None, progreso=None, avance=None):
    """Ajusta Fourier y offsets por sesión en cada frecuencia ensayada.

    Las fechas de entrada deben estar en JD y en una escala consistente.
    Los mínimos locales se refinan todos antes de ordenar por RMS.
    Se devuelven hasta max_candidatos (None: todos). Para
    cada mínimo interior se estima una desviación típica formal por
    linealización local, suponiendo residuos iid; no mide la ambigüedad
    entre alias ni los errores sistemáticos. Con rechazo_sigma, se hace
    una única selección de residuos sobre cada mínimo original y se
    reajusta localmente. El barrido y el orden de candidatos siguen siendo
    los del conjunto completo; los descartes quedan registrados.
    Con metodo="huber", se minimiza una pérdida robusta de Huber por
    IRLS con un umbral común para todas las frecuencias. Si huber_delta
    es None, se utiliza el menor RMS del barrido de mínimos cuadrados
    (con refinamiento). Los candidatos mantienen su RMS convencional
    como segundo campo, pero se ordenan por sqrt(2*media(rho)).
    No se aplica rechazo ni se informa la sigma iid ordinaria en Huber.
    progreso, si se proporciona, recibe mensajes de estado como texto.
    avance recibe AvanceBusquedaPeriodos con los recuentos reales de
    frecuencias, mínimos o candidatos procesados. Cada etapa comienza
    en cero y termina en su total; no es una estimación de tiempo.
    """
    sesiones = tuple(sesiones)
    if not sesiones or not np.isfinite([minimo_h, maximo_h]).all() or not 0 < minimo_h < maximo_h:
        raise ValueError("Se requieren sesiones y un intervalo de períodos positivo y creciente")
    if not isinstance(orden, (int, np.integer)) or not 1 <= orden <= 10:
        raise ValueError("El orden de Fourier debe ser un entero de 1 a 10")

    if metodo not in ("cuadrados", "huber"):
        raise ValueError("Método de ajuste desconocido")
    robusto = metodo == "huber"
    if robusto and rechazo_sigma is not None:
        raise ValueError("El ajuste Huber conserva todos los puntos; desactive el rechazo de atípicos")
    if huber_delta is not None and (not np.isfinite(huber_delta) or huber_delta <= 0):
        raise ValueError("El umbral de Huber debe ser positivo")
    if max_candidatos is not None and (not isinstance(max_candidatos, (int, np.integer)) or max_candidatos < 1):
        raise ValueError("El número máximo de candidatos debe ser un entero positivo")
    if rechazo_sigma is not None and (not np.isfinite(rechazo_sigma) or rechazo_sigma <= 0):
        raise ValueError("El umbral de rechazo debe ser positivo")
    if len({sesion.objeto for sesion in sesiones if sesion.objeto}) > 1:
        raise ValueError("Las sesiones corresponden a asteroides diferentes")
    fechas, magnitudes = [], []
    for sesion in sesiones:
        jd, mag = np.asarray(sesion.jd, dtype=float), np.asarray(sesion.magnitud, dtype=float)
        if jd.ndim != 1 or jd.shape != mag.shape or not jd.size:
            raise ValueError(f"{sesion.nombre}: se requieren vectores de JD y magnitud del mismo tamaño")
        if not np.isfinite(jd).all() or not np.isfinite(mag).all():
            raise ValueError(f"{sesion.nombre}: hay mediciones no finitas")
        fechas.append(jd)
        magnitudes.append(mag)
    grupos = np.repeat(np.arange(len(sesiones)), [len(jd) for jd in fechas])
    jd, mag = np.concatenate(fechas), np.concatenate(magnitudes)
    t = (jd - jd.min())*24
    n_offsets = len(sesiones) if corregir_offsets else 1
    if len(t) <= 2*orden + n_offsets or not np.ptp(t):
        raise ValueError("Hay datos insuficientes para el orden y los offsets elegidos")
    base = np.eye(n_offsets)[grupos] if corregir_offsets else np.ones((len(t), 1))
    armonicos = np.arange(1, orden+1)

    def diseno(frecuencia):
        angulos = (2*np.pi*frecuencia*t[:, None])*armonicos
        cosenos, senos = np.cos(angulos), np.sin(angulos)
        return np.column_stack((base, cosenos, senos)), cosenos, senos

    def ajustar(frecuencia, incluidas=None):
        matriz, _, _ = diseno(frecuencia)
        X, y = (matriz, mag) if incluidas is None else (matriz[incluidas], mag[incluidas])
        coef, _, rango, _ = np.linalg.lstsq(X, y, rcond=None)
        rms = np.sqrt(np.mean((X @ coef - y)**2)) if rango == matriz.shape[1] else np.inf
        return rms, coef

    fmin, fmax = 1/maximo_h, 1/minimo_h
    cantidad = max(3, int(np.ceil((fmax-fmin)*np.ptp(t)*8*orden))+1)
    if cantidad > 50000:
        raise ValueError("La malla supera 50.000 frecuencias; acotá el intervalo de períodos")
    frecuencias = np.linspace(fmin, fmax, cantidad)
    etapas = 5 if robusto and huber_delta is None else 3
    numero_etapa = 0

    def empezar_etapa(descripcion, total, unidad):
        nonlocal numero_etapa
        numero_etapa += 1
        etapa = numero_etapa
        ultimo = -1

        def completar(completadas):
            nonlocal ultimo
            if avance is None and progreso is None:
                return
            porcentaje = 100*completadas//total
            if porcentaje == ultimo:
                return
            if avance is not None:
                avance(AvanceBusquedaPeriodos(etapa, etapas, descripcion,
                                              completadas, total, unidad))
            # Mantener los mensajes de texto del API existente sin inundar
            # la terminal; la interfaz recibe hasta 101 valores por etapa.
            if progreso is not None and (completadas in (0, total) or porcentaje//10 > ultimo//10):
                progreso(f"Etapa {etapa}/{etapas} · {descripcion}: "
                         f"{completadas}/{total} {unidad} ({porcentaje} %)")
            ultimo = porcentaje

        completar(0)
        return completar

    def refinar_minimos(valores, evaluar, etapa):
        vecinos = np.r_[np.inf, valores, np.inf]
        minimos = np.flatnonzero(np.isfinite(valores) & (valores <= vecinos[:-2]) &
                                (valores <= vecinos[2:]))
        if not len(minimos):
            raise ValueError("El ajuste no tiene rango suficiente en el intervalo elegido")
        candidatos = []
        completar = empezar_etapa(etapa, len(minimos), "mínimos")
        for j, i in enumerate(minimos, 1):
            f = frecuencias[i]
            error = evaluar(f)
            if 0 < i < cantidad-1:
                refinado = minimize_scalar(evaluar, method="bounded",
                                           bounds=(frecuencias[i-1], frecuencias[i+1]),
                                           options={"xatol": 1e-12})
                if refinado.success and refinado.fun < error:
                    f, error = refinado.x, refinado.fun
            candidatos.append((f, error, i))
            completar(j)
        return sorted(candidatos, key=lambda candidato: candidato[1])

    if not robusto or huber_delta is None:
        completar = empezar_etapa("Barrido inicial (umbral Huber)" if robusto
                                    else "Barrido de mínimos cuadrados", cantidad, "frecuencias")
        rms = np.empty(cantidad)
        for i, f in enumerate(frecuencias):
            rms[i] = ajustar(f)[0]
            completar(i+1)
        candidatos_ls = refinar_minimos(rms, lambda f: ajustar(f)[0], "Refinando mínimos cuadrados")
    if robusto:
        # El umbral automático depende sólo del ajuste ordinario global,
        # no de un período que el usuario espere encontrar.
        delta = float(huber_delta) if huber_delta is not None else max(float(candidatos_ls[0][1]), 1e-8)
        centro = float(mag.mean())
        y = mag-centro

        def ajustar_robusto(f):
            X, _, _ = diseno(f)
            c, r, beta = _qr_huber(X[None, ...], y, delta, preciso=True)
            b = beta[0]
            b[:n_offsets] += centro
            return float(c[0]), float(r[0]), b

        # Barrido vectorizado por lotes de tamaño acotado. El refinamiento
        # de todos los mínimos utiliza un ajuste interno más preciso.
        criterio = np.empty(cantidad)
        rms = np.empty(cantidad)
        lote = max(1, min(96, 500000//(len(t)*(n_offsets+2*orden))))
        completar = empezar_etapa(f"Barrido Huber (δ={delta:.5g} mag)", cantidad, "frecuencias")
        for comienzo in range(0, cantidad, lote):
            fin = min(comienzo+lote, cantidad)
            a = 2*np.pi*frecuencias[comienzo:fin, None, None]*t[None, :, None]*armonicos
            matrices = np.concatenate((np.broadcast_to(base, (fin-comienzo, *base.shape)),
                                       np.cos(a), np.sin(a)), axis=-1)
            c, r, _ = _qr_huber(matrices, y, delta)
            criterio[comienzo:fin], rms[comienzo:fin] = c, r
            completar(fin)
        candidatos = refinar_minimos(criterio, lambda f: ajustar_robusto(f)[0], "Refinando mínimos Huber")
    else:
        delta = None
        criterio = rms
        candidatos = candidatos_ls

    if max_candidatos is not None:
        candidatos = candidatos[:max_candidatos]
    completar = empezar_etapa("Preparando las curvas", len(candidatos), "candidatos")
    candidatos_finales = []
    fase_modelo = np.linspace(0, 1, 401)
    angulos = 2*np.pi*fase_modelo[:, None]*armonicos
    base_modelo = np.column_stack((np.cos(angulos), np.sin(angulos)))
    curvas = []
    for j, (f, criterio_original, i) in enumerate(candidatos, 1):
        if robusto:
            criterio_original, error, coef = ajustar_robusto(f)
        else:
            error, coef = ajustar(f)
        error_original = error
        incluidas = np.ones(len(t), dtype=bool)
        if rechazo_sigma is not None and error_original > 0:
            X, _, _ = diseno(f)
            propuestas = np.abs(mag-X@coef) <= rechazo_sigma*error_original
            if propuestas.sum() > X.shape[1]+1 and np.unique(grupos[propuestas]).size == len(sesiones):
                error_recorte, coef_recorte = ajustar(f, propuestas)
                if np.isfinite(error_recorte):
                    incluidas = propuestas
                    error, coef = error_recorte, coef_recorte
                    if 0 < i < cantidad-1:
                        refinado = minimize_scalar(lambda x: ajustar(x, incluidas)[0], method="bounded",
                                                   bounds=(frecuencias[i-1], frecuencias[i+1]),
                                                   options={"xatol": 1e-12})
                        if refinado.success and refinado.fun < error:
                            f = refinado.x
                            error, coef = ajustar(f, incluidas)
        periodo = 1/f
        candidatos_finales.append((periodo, error))
        nivel = np.mean(coef[:n_offsets])
        offsets = coef[:n_offsets] - nivel if corregir_offsets else np.zeros(len(sesiones))
        modelo = nivel + base_modelo @ coef[n_offsets:]
        # Variable projection: derivada de la parte periódica respecto
        # de f, proyectada sobre el complemento del diseño lineal. Así
        # se tiene en cuenta que los coeficientes y offsets se reajustan.
        sigma = np.nan
        matriz, cosenos, senos = diseno(f)
        grados = int(incluidas.sum()) - matriz.shape[1] - 1
        if not robusto and grados > 0 and fmin < f < fmax and not np.isclose(f, [fmin, fmax], rtol=0, atol=1e-12).any():
            derivada = (2*np.pi*t[:, None]*armonicos *
                        (-senos*coef[n_offsets:n_offsets+orden] +
                         cosenos*coef[n_offsets+orden:])).sum(axis=1)
            X, d = matriz[incluidas], derivada[incluidas]
            combinacion, _, _, _ = np.linalg.lstsq(X, d, rcond=None)
            norma = np.linalg.norm(d-X@combinacion)
            if norma > np.finfo(float).eps*max(np.linalg.norm(d), 1.):
                sigma = float(error*np.sqrt(incluidas.sum()/grados)/(norma*f*f))
        residuos = mag-matriz@coef
        pesos = _huber_pesos(residuos, delta) if robusto else None
        curvas.append(CurvaPlegada((t/periodo) % 1, mag-offsets[grupos], modelo, offsets,
                                  sigma, residuos, incluidas, error_original, criterio_original, pesos))
        completar(j)
    mejor = curvas[0]
    return BusquedaPeriodos(1/frecuencias[::-1], rms[::-1], tuple(candidatos_finales),
                            mejor.fase, mejor.magnitud_corregida, grupos,
                            fase_modelo, mejor.modelo, mejor.offsets, tuple(curvas), rechazo_sigma,
                            metodo, delta, criterio[::-1])
