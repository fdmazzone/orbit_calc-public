"""Perturbaciones opcionales para partículas de prueba.

J2 terrestre: corrección newtoniana del potencial exterior de un cuerpo
axialmente simétrico, sin modificar las efemérides planetarias JPL.
"""
import numpy as np
from .jpl import UA_KM, aceleraciones
from .marsden import aceleracion_marsden
# JPL DE430, tabla 4 (constantes fijas; adecuadas para el primer ensayo).
# https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de430_moon_coord.pdf
J2_TIERRA = 1082.62545e-6
RADIO_TIERRA_UA = 6378.1363 / UA_KM


def aceleracion_j2(rel, gm, radio, j2, eje):
    """Sólo la corrección J2 (sin monopolo); vectorizada en cuerpos y fechas.

    rel (..., N, 3): posición respecto del centro del perturbador.
    eje (..., 3): vector unitario de su eje polar en el mismo marco.
    gm en UA³/día² y radio en UA; resultado UA/día².
    """
    rel = np.asarray(rel, dtype=float)
    eje = np.asarray(eje, dtype=float)[..., None, :]
    r2 = np.einsum("...i,...i->...", rel, rel)
    if np.any(r2 == 0):
        raise FloatingPointError("Posición coincidente con el centro del cuerpo J2")
    z = np.einsum("...i,...i->...", rel, eje)
    coef = 1.5*gm*j2*radio**2 * r2**(-2.5)
    return coef[...,None] * ((5*z*z/r2-1)[...,None]*rel - 2*z[...,None]*eje)


def eje_tierra(jd1, jd2):
    """Polo celeste IAU 2006/2000A en GCRS, aproximación al eje de figura.

    Se aproxima TT por TDB (diferencia inferior a unos milisegundos).
    Omitimos movimiento polar, mareas y las variaciones de J2.
    """
    import erfa
    return erfa.pnm06a(jd1, jd2)[..., 2, :]


def preparar_fuerza_jpl(jpl, jd1, jd2, *, j2_tierra=False, relatividad_solar=False,
                        fuentes=None, velocidades=None, marsden=None):
    """Precalcula fuentes y polo nodales una vez por intento de paso.

    Con relatividad_solar o Marsden activo devuelve f(r,v); si no, f(r).
    Las posiciones y velocidades opcionales son estados baricéntricos.
    """
    if fuentes is None:
        fuentes = jpl.posiciones(jd1, jd2)
    if not j2_tierra:
        def fuerza(x):
            return aceleraciones(x, fuentes, jpl.gm)
    else:
        i = jpl.nombres.index("Tierra")
        centro = fuentes[..., i:i+1, :]
        eje = eje_tierra(jd1, jd2)
        def fuerza(x):
            return (aceleraciones(x, fuentes, jpl.gm)
                    + aceleracion_j2(x-centro, jpl.gm[i], RADIO_TIERRA_UA, J2_TIERRA, eje))
    no_grav = marsden is not None and np.any(np.asarray(marsden)[:,:3]!=0)
    if not relatividad_solar and not no_grav:
        return fuerza
    sol = jpl.nombres.index("Sol")
    rsol = fuentes[..., sol:sol+1, :]
    if velocidades is None:
        _, vsol = jpl.estado_cuerpo(sol, jd1, jd2)
        vsol = vsol[..., None, :]
    else:
        vsol = velocidades[..., sol:sol+1, :]
    def fuerza_relativa(x, v):
        rel,vr=x-rsol,v-vsol
        a=fuerza(x)
        if relatividad_solar:
            a+=aceleracion_1pn_solar(rel,vr,jpl.gm[sol])
        if no_grav:
            a+=aceleracion_marsden(rel,vr,marsden,jpl.gm[sol])
        return a
    return fuerza_relativa


def aceleracion_1pn_solar(rel, vel_rel, gm):
    """Corrección Schwarzschild de primer orden, sólo en campo solar.

    rel y vel_rel: vectores heliocéntricos, UA y UA/día; resultado UA/día².
    Aproximación dominante; no es el modelo PPN baricéntrico completo.
    """
    from .jpl import C_UA_DIA
    rel, vel_rel = np.asarray(rel,dtype=float), np.asarray(vel_rel,dtype=float)
    radio = np.linalg.norm(rel,axis=-1)
    if np.any(radio==0):
        raise FloatingPointError("Posición coincidente con el Sol")
    v2 = np.einsum("...i,...i->...",vel_rel,vel_rel)
    rv = np.einsum("...i,...i->...",rel,vel_rel)
    return (gm/(radio**3*C_UA_DIA**2))[...,None] * (
        (4*gm/radio-v2)[...,None]*rel + 4*rv[...,None]*vel_rel)
