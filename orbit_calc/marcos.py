"""Estados cartesianos geométricos, en UA y UA/día TDB."""
import numpy as np

MARCOS = {
    "baricentrico_ecliptico": "Baricéntrico eclíptico J2000",
    "baricentrico_icrf": "Baricéntrico ICRF",
    "heliocentrico_ecliptico": "Heliocéntrico eclíptico J2000",
    "heliocentrico_icrf": "Heliocéntrico ICRF",
    "rotante": "Heliocéntrico rotante",
}
PLANETAS = ("Mercurio", "Venus", "Tierra", "Marte", "Júpiter", "Saturno",
            "Urano", "Neptuno")


def transformar_cartesianas(pos, vel, nombres, marco, planeta=None):
    """Transforma estados baricéntricos ICRF (época, cuerpo, xyz).

    Los marcos eclípticos usan la oblicuidad media J2000 del núcleo.
    En el rotante, x apunta del Sol al planeta, y es paralelo a
    k_ecl × x, z = x × y. Así la Tierra (o el planeta elegido) está
    siempre en +X, incluso si su latitud eclíptica no es nula.
    La velocidad es la derivada temporal de las coordenadas rotantes,
    no sólo la proyección de la velocidad inercial.
    Las distancias no se escalan con la separación Sol-planeta.
    """
    from .efemerides_jpl import _ECL_EQ

    if marco not in MARCOS:
        raise ValueError(f"Marco desconocido: {marco}")
    if marco == "baricentrico_icrf":
        return pos, vel
    if marco.startswith("heliocentrico") or marco == "rotante":
        sol = nombres.index("Sol")
        pos = pos - pos[:, sol:sol+1]
        vel = vel - vel[:, sol:sol+1]
    if marco == "heliocentrico_icrf":
        return pos, vel
    pos, vel = pos @ _ECL_EQ, vel @ _ECL_EQ
    if marco != "rotante":
        return pos, vel
    if planeta == "Sol" or planeta not in nombres or nombres.count(planeta) != 1:
        raise ValueError("Seleccione un planeta de referencia único")
    j = nombres.index(planeta)

    def unitario_derivada(r, v):
        modulo = np.linalg.norm(r, axis=-1, keepdims=True)
        if np.any(~np.isfinite(modulo)) or np.any(modulo < 1e-14):
            raise ValueError("Marco rotante degenerado")
        e = r / modulo
        de = (v - e*np.sum(e*v, axis=-1, keepdims=True))/modulo
        return e, de

    x, dx = unitario_derivada(pos[:, j], vel[:, j])
    k = np.array([0., 0., 1.])
    y, dy = unitario_derivada(np.cross(k, x), np.cross(k, dx))
    z, dz = np.cross(x, y), np.cross(dx, y) + np.cross(x, dy)
    base = np.stack((x, y, z), axis=1)
    dbase = np.stack((dx, dy, dz), axis=1)
    girar = lambda b, r: np.einsum("tij,tnj->tni", b, r)
    return girar(base, pos), girar(base, vel) + girar(dbase, pos)
