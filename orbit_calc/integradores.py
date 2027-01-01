"""Integración por lotes en tiempo relativo a los elementos orbitales."""
from dataclasses import dataclass
import numpy as np
from .colocacion import colocacion_nb_adap, Parametros


@dataclass(frozen=True)
class ParametrosDOP853:
    rtol: float = 1e-12
    atol_pos: float = 1e-14  # UA
    atol_vel: float = 1e-14  # UA/día
    paso_max: float = 5.    # días


def integrar_asteroides(preparar_fuerza, tiempos, r, v, *, metodo="colocacion",
                        parametros=None, dependiente_velocidad=False):
    """Propaga todos los asteroides con una fuerza externa dependiente del tiempo.

    preparar_fuerza(t) devuelve una función de posiciones para ese tiempo.
    Si dependiente_velocidad=True, devuelve una función de (posiciones, velocidades).
    Los tiempos son días relativos a la época inicial. Se acepta cualquier
    orden, fechas repetidas y fechas anteriores/posteriores a la inicial.
    DOP853 usa un estado aplanado conjunto; los asteroides no interactúan.
    """
    t = np.atleast_1d(np.asarray(tiempos, dtype=float))
    r, v = np.asarray(r, dtype=float), np.asarray(v, dtype=float)
    if (t.ndim != 1 or r.ndim != 2 or r.shape != v.shape
            or r.shape[-1] != 3 or not len(r)
            or not all(np.all(np.isfinite(x)) for x in (t, r, v))):
        raise ValueError("Se requieren tiempos 1D y posiciones/velocidades (N, 3) finitos")
    metodo = metodo.lower()
    if metodo == "dop853":
        from scipy.integrate import solve_ivp
        p = ParametrosDOP853() if parametros is None else parametros
        if not isinstance(p, ParametrosDOP853):
            raise TypeError("DOP853 requiere ParametrosDOP853")
        valores = (p.rtol, p.atol_pos, p.atol_vel, p.paso_max)
        if not np.all(np.isfinite(valores)) or min(valores) <= 0:
            raise ValueError("Tolerancias y paso máximo deben ser positivos y finitos")
        atol = np.concatenate((np.full(r.size, p.atol_pos),
                               np.full(v.size, p.atol_vel)))
        y0 = np.stack((r, v)).ravel()
        def f(s, y):
            x, w = y.reshape(2, *r.shape)
            fuerza = preparar_fuerza(s)
            return np.stack((w, fuerza(x,w) if dependiente_velocidad else fuerza(x))).ravel()
        def resolver(ts):
            sol = solve_ivp(f, (0., ts[-1]), y0, t_eval=ts, method="DOP853",
                            rtol=p.rtol, atol=atol, max_step=p.paso_max)
            if not sol.success:
                raise RuntimeError("DOP853: " + sol.message)
            y = sol.y.T.reshape(-1, 2, *r.shape)
            return y[:, 0], y[:, 1]
    elif metodo == "colocacion":
        p = Parametros() if parametros is None else parametros
        if not isinstance(p, Parametros):
            raise TypeError("Colocación requiere Parametros")
        def resolver(ts):
            return colocacion_nb_adap(None, ts, r, v, 0., p,
                                     preparar_fuerza=preparar_fuerza,
                                     dependiente_velocidad=dependiente_velocidad)
    else:
        raise ValueError("Método desconocido; usar 'dop853' o 'colocacion'")

    R = np.empty((len(t), *r.shape))
    V = np.empty_like(R)
    R[t == 0.], V[t == 0.] = r, v
    # np.unique permite que SciPy reciba tiempos estrictamente crecientes
    # (o decrecientes) y que el resultado conserve el orden y repeticiones.
    for sentido in (-1, 1):
        I = np.flatnonzero(sentido*t > 0.)
        if len(I):
            ts, indices = np.unique(sentido*t[I], return_inverse=True)
            rr, vv = resolver(sentido*ts)
            R[I], V[I] = rr[indices], vv[indices]
    return R, V
