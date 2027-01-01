"""Efemérides planetarias DE440/DE440s, sin integración de planetas.

SPK tipo 2, marco ICRF, estados respecto del baricentro del sistema solar.
Posiciones en UA, velocidades en UA/día, tiempos JD TDB (dos partes).
"""
from pathlib import Path
import numpy as np

UA_KM = 149597870.7
SEGUNDOS_DIA = 86400.
C_UA_DIA = 299792.458 * SEGUNDOS_DIA / UA_KM

NOMBRES_JPL = ("Sol", "Mercurio", "Venus", "Tierra", "Luna", "Marte",
               "Júpiter", "Saturno", "Urano", "Neptuno", "Plutón")

# Para Marte y los planetas exteriores se usan los baricentros de sus
# sistemas de satélites, con el GM total correspondiente. Tierra y Luna
# son separadas; no se duplica el GM del baricentro Tierra-Luna.
# Fuente: NAIF gm_de440.tpc, en km³/s² (2022-12-14):
# https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/gm_de440.tpc
GM_DE440 = np.array([
    1.3271244004127942e11, 2.2031868551400003e4, 3.2485859200000000e5,
    3.9860043550702266e5, 4.9028001184575496e3, 4.2828375815756102e4,
    1.2671276409999998e8, 3.7940584841799997e7, 5.7945563999999985e6,
    6.8365271005803989e6, 9.755e2,
]) * SEGUNDOS_DIA**2 / UA_KM**3
GM_DE440.setflags(write=False)

_RUTAS = (
    ((0, 10),), ((0, 1), (1, 199)), ((0, 2), (2, 299)),
    ((0, 3), (3, 399)), ((0, 3), (3, 301)),
    *(((0, i),) for i in range(4, 10)),
)


class JPL:
    """Proveedor de posiciones/velocidades DE440, con archivo .bsp local."""

    nombres = NOMBRES_JPL
    gm = GM_DE440

    def __init__(self, ruta=None):
        from jplephem.spk import SPK
        if ruta is None:
            from orbit_calc_rutas import DATOS
            ruta = DATOS / "de440s.bsp"
        self.ruta = Path(ruta)
        self.kernel = SPK.open(str(self.ruta))
        try:
            self._segmentos = {par: self.kernel[par]
                               for camino in _RUTAS for par in camino}
            if any(s.frame != 1 or s.data_type != 2
                   for s in self._segmentos.values()):
                raise ValueError("Se requiere DE440/DE440s: SPK tipo 2, marco ICRF")
        except Exception:
            self.kernel.close()
            raise

    def close(self):
        self.kernel.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _segmento(self, par, jd1, jd2, velocidad):
        s = self._segmentos[par]
        if velocidad:
            return tuple(np.moveaxis(a, 0, -1) / UA_KM
                         for a in s.compute_and_differentiate(jd1, jd2))
        return np.moveaxis(s.compute(jd1, jd2), 0, -1) / UA_KM

    def _todos(self, jd1, jd2, velocidad):
        # Se comparten los segmentos de los baricentros. Bucle únicamente
        # sobre la lista fija de cuerpos, nunca sobre épocas o asteroides.
        cache = {par: self._segmento(par, jd1, jd2, velocidad)
                 for par in self._segmentos}
        if velocidad:
            return tuple(np.stack([sum(cache[p][i] for p in camino)
                                   for camino in _RUTAS], axis=-2)
                         for i in range(2))
        return np.stack([sum(cache[p] for p in camino) for camino in _RUTAS],
                        axis=-2)

    def posiciones(self, jd1, jd2=0.):
        """Devuelve (..., cuerpo, xyz), para fechas escalares o vectoriales."""
        return self._todos(np.asarray(jd1, dtype=float),
                           np.asarray(jd2, dtype=float), False)

    def estados(self, jd1, jd2=0.):
        """Devuelve (posiciones, velocidades), ambas (..., cuerpo, xyz)."""
        return self._todos(np.asarray(jd1, dtype=float),
                           np.asarray(jd2, dtype=float), True)

    def posicion_cuerpo(self, indice, jd1, jd2=0.):
        """Posición de un cuerpo, sin consultar los demás."""
        jd1, jd2 = np.asarray(jd1, dtype=float), np.asarray(jd2, dtype=float)
        return sum(self._segmento(p, jd1, jd2, False) for p in _RUTAS[indice])

    def estado_cuerpo(self, indice, jd1, jd2=0.):
        """Posición y velocidad de un cuerpo, sin consultar los demás."""
        jd1, jd2 = np.asarray(jd1, dtype=float), np.asarray(jd2, dtype=float)
        estados = [self._segmento(p, jd1, jd2, True) for p in _RUTAS[indice]]
        return tuple(sum(e[i] for e in estados) for i in range(2))


def aceleraciones(posiciones, fuentes, gm=GM_DE440):
    """Fuerza newtoniana para partículas de prueba independientes.

    posiciones: (..., N, 3); fuentes: (..., M, 3).
    Broadcasting en épocas, asteroides y perturbadores, memoria O(N*M).
    """
    posiciones = np.asarray(posiciones, dtype=float)
    fuentes = np.asarray(fuentes, dtype=float)
    gm = np.asarray(gm, dtype=float)
    dif = fuentes[..., None, :, :] - posiciones[..., :, None, :]
    d2 = np.einsum("...i,...i->...", dif, dif)
    if np.any(d2 == 0):
        raise FloatingPointError("Colisión puntual con un perturbador")
    return np.einsum("...ij,...ijk,j->...ik", d2**(-1.5), dif, gm)
