"""Columnas observacionales de asteroides, en lotes y para cualquier sitio."""
import numpy as np

from .efemerides_jpl import (
    _angulo_dist, _horizonte, _luz_taylor, _orientacion_sitio, _planeta_luz,
    calcular_efemerides_jpl,
)
from .jpl import C_UA_DIA
from .cometas import ElementosCometa, magnitud_cometa


def _separacion(a, b):
    """Separación angular en radianes, estable incluso para ángulos pequeños."""
    return np.arctan2(np.linalg.norm(np.cross(a, b), axis=-1),
                      np.sum(a*b, axis=-1))


def _movimiento(inicial, final, ar, de):
    """Recorrido en un minuto (arcsec) y ángulo de posición (grados)."""
    a = np.deg2rad(ar*15)
    d = np.deg2rad(de)
    este = np.stack((-np.sin(a), np.cos(a), np.zeros_like(a)), axis=-1)
    norte = np.stack((-np.sin(d)*np.cos(a), -np.sin(d)*np.sin(a), np.cos(d)), axis=-1)
    desplazamiento = final / np.linalg.norm(final, axis=-1, keepdims=True)
    desplazamiento -= inicial / np.linalg.norm(inicial, axis=-1, keepdims=True)
    pa = np.rad2deg(np.arctan2(np.sum(este*desplazamiento, axis=-1),
                              np.sum(norte*desplazamiento, axis=-1))) % 360
    mov = np.rad2deg(_separacion(inicial, final))*3600
    return mov, np.where(mov > 0, pa, np.nan)


def _sol_en_emision(jpl, indice_sol, tiempo, relativo):
    """Posición solar a la hora de emisión de cada objeto."""
    demora = np.linalg.norm(relativo, axis=-1)/C_UA_DIA
    jd1 = np.broadcast_to(tiempo.jd1[:, None], demora.shape)
    jd2 = tiempo.jd2[:, None] - demora
    return jpl.posicion_cuerpo(indice_sol, jd1.ravel(), jd2.ravel()).reshape(relativo.shape)


def _geometria_fotometrica(jpl, indice_sol, tiempo, receptor, ast):
    """Geometría en emisión del asteroide y recepción en el observador."""
    hacia_sol = _sol_en_emision(jpl, indice_sol, tiempo, ast) - (
        receptor[:, None, :] + ast)
    delta = np.linalg.norm(ast, axis=-1)
    return dict(delta=delta, r=np.linalg.norm(hacia_sol, axis=-1),
                fase=np.rad2deg(_separacion(-ast, hacia_sol)),
                tiempo_luz_dias=delta/C_UA_DIA)


def geometria_fotometrica(ef, *, jpl, observatorio=None, indices=None):
    """Distancias (UA), fase (grados) y tiempo de luz (días TDB).

    Reutiliza los estados de una efeméride ya integrada: se pueden elegir
    épocas y observadores distintos sin propagar nuevamente los asteroides.
    Cada columna tiene dimensiones (época seleccionada, asteroide).
    """
    I = slice(None) if indices is None else np.atleast_1d(indices)
    t = ef.tiempo[I]
    j = ef.cantidad_planetas
    tierra, sol = ef.nombres.index("Tierra"), ef.nombres.index("Sol")
    receptor = ef.pos_bari[I, tierra].copy()
    if observatorio is not None:
        _, desplazamiento = _orientacion_sitio(t, observatorio.ubicacion)
        receptor += desplazamiento
    ast = _luz_taylor(ef.pos_bari[I, j:] - receptor[:, None, :],
                      ef.vel_bari[I, j:], ef._acel_asteroides[I])
    return _geometria_fotometrica(jpl, sol, t, receptor, ast)


def calcular_tabla_observacional(fechas, elementos=(), *, jpl, observatorio=None,
                                  fotometria=None, **opciones):
    """Devuelve (efemérides, columnas). Cada columna es (fecha, asteroide).

    Integra también un minuto después de cada fecha para medir el movimiento.
    Las columnas corresponden a las fechas solicitadas, en el mismo orden.
    jpl debe ser un proveedor abierto. Sin observatorio, la tabla es geocéntrica.
    Para estados cartesianos (estados_helio, epoca_estados, nombres_estados)
    se admite fotometria=(H,G), escalares o un valor por objeto.
    """
    import astropy.units as u
    from astropy.time import Time

    fechas = fechas.reshape(1) if fechas.isscalar else fechas
    elementos = tuple(elementos)
    estados = opciones.get("estados_helio") is not None
    if fechas.ndim != 1 or not fechas.size or not (elementos or estados):
        raise ValueError("Se requieren fechas en una dimensión y al menos un cuerpo menor")
    inicial, un_minuto = fechas.tdb, (fechas + 1*u.min).tdb
    tiempos = Time(np.concatenate((inicial.jd1, un_minuto.jd1)),
                   np.concatenate((inicial.jd2, un_minuto.jd2)), format="jd", scale="tdb")
    ef = calcular_efemerides_jpl(tiempos, elementos, jpl=jpl, **opciones)
    n = len(fechas)
    t = ef.tiempo[:n]
    j = ef.cantidad_planetas
    tierra = ef.nombres.index("Tierra")
    sol, luna = ef.nombres.index("Sol"), ef.nombres.index("Luna")
    receptor = ef.pos_bari[:, tierra].copy()
    if observatorio is not None:
        sitio = observatorio.ubicacion
        rotacion, desplazamiento = _orientacion_sitio(ef.tiempo, sitio)
        receptor += desplazamiento

    relativos = _luz_taylor(ef.pos_bari[:, j:] - receptor[:, None, :],
                            ef.vel_bari[:, j:], ef._acel_asteroides)
    ast = relativos[:n]
    ar, de, delta = _angulo_dist(ast)
    mov, pa = _movimiento(ast, relativos[n:], ar, de)

    centro = receptor[:n]
    rel_sol = _planeta_luz(jpl, sol, t, centro, ef.pos_bari[:n, sol] - centro)
    rel_luna = _planeta_luz(jpl, luna, t, centro, ef.pos_bari[:n, luna] - centro)
    geometria = _geometria_fotometrica(jpl, sol, t, centro, ast)
    fase = np.deg2rad(geometria["fase"])
    iluminador_luna = _sol_en_emision(jpl, sol, t, rel_luna[:, None, :])[:, 0]
    fase_luna = _separacion(-rel_luna, iluminador_luna - (centro + rel_luna))
    iluminacion_luna = (1 + np.cos(fase_luna))/2

    if fotometria is not None:
        H,G = (np.broadcast_to(np.asarray(v,dtype=float), (ast.shape[1],))
               for v in fotometria)
    elif estados:
        H=G=np.nan
    else:
        H = np.array([e.H for e in elementos])
        G = np.array([e.G for e in elementos])
    tangente = np.tan(fase/2)
    flujo = (1-G)*np.exp(-3.33*tangente**.63) + G*np.exp(-1.87*tangente**1.22)
    with np.errstate(divide="ignore", invalid="ignore"):
        mag = H + 5*np.log10(delta*geometria["r"]) - 2.5*np.log10(flujo)
    mag = np.where(np.isfinite(mag), mag, np.nan)
    es_cometa=np.array([isinstance(e,ElementosCometa) for e in elementos],dtype=bool)
    tabla = dict(ar=ar, de=de, delta=delta, magnitud=mag, movimiento=mov, pa=pa,
                 fase=np.rad2deg(fase),
                 elong_luna=np.rad2deg(_separacion(ast, rel_luna[:, None])),
                 iluminacion_luna=np.broadcast_to(iluminacion_luna[:, None], ar.shape),
                 elong_sol=np.rad2deg(_separacion(ast, rel_sol[:, None])))
    if es_cometa.any():
        # m1 es magnitud total de coma, no una magnitud estelar V (H-G).
        m1=magnitud_cometa(H,G,delta,geometria["r"])
        tabla["magnitud_cometa"]=np.where(es_cometa,m1,np.nan)
        if es_cometa.all():
            del tabla["magnitud"]
        else:
            tabla["magnitud"]=np.where(es_cometa,np.nan,mag)
    if observatorio is not None:
        import erfa

        tabla["altura"], tabla["azimut"] = _horizonte(ast, rotacion[:n], sitio)
        alt_luna, _ = _horizonte(rel_luna[:, None], rotacion[:n], sitio)
        alt_sol, _ = _horizonte(rel_sol[:, None], rotacion[:n], sitio)
        tabla["altura_luna"] = np.broadcast_to(alt_luna, ar.shape)
        tabla["altura_sol"] = np.broadcast_to(alt_sol, ar.shape)
        tt, ut1 = t.tt, t.ut1
        verdadero = np.einsum("tij,tnj->tni", erfa.pnm06a(tt.jd1, tt.jd2), ast)
        ar_fecha, _, _ = _angulo_dist(verdadero)
        gast = erfa.gst06a(ut1.jd1, ut1.jd2, tt.jd1, tt.jd2)
        tiempo_sideral = (gast + sitio.lon.rad)*12/np.pi
        tabla["angulo_horario"] = (tiempo_sideral[:, None] - ar_fecha + 12) % 24 - 12
    return ef, tabla
