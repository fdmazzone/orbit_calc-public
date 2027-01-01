"""Propagación de cuerpos menores con perturbadores prescritos por JPL."""
from dataclasses import dataclass
import numpy as np
from .jpl import JPL, C_UA_DIA
from .perturbaciones import preparar_fuerza_jpl
from .kepler import kepler2vector
from .cometas import ElementosCometa, cometa2vector
from .marsden import parametros_lote
from .integradores import integrar_asteroides

# Rotación eclíptica J2000 -> ecuatorial J2000, aproximada a ICRF.
# Oblicuidad media IAU 1976, la misma que en el núcleo anterior.
_EPS = np.deg2rad(84381.448 / 3600)
_ECL_EQ = np.array([[1., 0., 0.],
                    [0., np.cos(_EPS), -np.sin(_EPS)],
                    [0., np.sin(_EPS), np.cos(_EPS)]])


def _angulo_dist(r):
    x, y, z = np.moveaxis(r, -1, 0)
    return (np.remainder(np.arctan2(y, x), 2*np.pi) * 12/np.pi,
            np.rad2deg(np.arctan2(z, np.hypot(x, y))),
            np.linalg.norm(r, axis=-1))


def _luz_taylor(rel, v, a):
    # Tierra en recepción, objeto en emisión. Iterar el tiempo de luz
    # empleando una expansión local de segundo orden del objeto.
    dt = -np.linalg.norm(rel, axis=-1) / C_UA_DIA
    for _ in range(3):
        corregida = rel + dt[..., None]*v + .5*dt[..., None]**2*a
        dt = -np.linalg.norm(corregida, axis=-1) / C_UA_DIA
    return rel + dt[..., None]*v + .5*dt[..., None]**2*a


@dataclass
class EfemeridesJPL:
    tiempo: object  # astropy.time.Time, escala TDB
    nombres: tuple
    pos_bari: np.ndarray  # (época, cuerpo, xyz), ICRF
    vel_bari: np.ndarray
    cantidad_planetas: int
    _geo_planetas_luz: np.ndarray
    _acel_asteroides: np.ndarray

    @property
    def epocas(self):
        """Fechas julianas TDB. Para máxima precisión usar tiempo.jd1/jd2."""
        return self.tiempo.jd

    @property
    def pos_helio(self):
        return self.pos_bari - self.pos_bari[:, :1, :]

    @property
    def vel_helio(self):
        return self.vel_bari - self.vel_bari[:, :1, :]

    def cartesianas(self, marco="baricentrico_icrf", planeta=None):
        """Posiciones (UA) y velocidades (UA/día TDB) en el marco elegido."""
        from .marcos import transformar_cartesianas
        return transformar_cartesianas(self.pos_bari, self.vel_bari,
                                         self.nombres, marco, planeta)

    def geocentricas(self, nombre, luz=True):
        """AR (horas), DE (grados), distancia (UA), direcciones ICRF.

        Acepta nombre único o índice de columna (útil para clones).
        Con luz=True usa tiempo de luz, sin aberración, deflexión,
        precesión/nutación ni paralaje topocéntrico.
        """
        if isinstance(nombre, (int, np.integer)):
            j = int(nombre)
            if not 0 <= j < len(self.nombres):
                raise IndexError("Índice de cuerpo fuera de rango")
        else:
            if self.nombres.count(nombre) != 1:
                raise ValueError("Nombre ausente o ambiguo; indicar el índice del cuerpo")
            j = self.nombres.index(nombre)
        tierra = self.nombres.index("Tierra")
        if j == tierra:
            raise ValueError("La Tierra es el observador")
        rel = self.pos_bari[:, j] - self.pos_bari[:, tierra]
        if luz:
            if j < self.cantidad_planetas:
                rel = self._geo_planetas_luz[:, j]
            else:
                rel = _luz_taylor(rel, self.vel_bari[:, j],
                                  self._acel_asteroides[:, j-self.cantidad_planetas])
        return _angulo_dist(rel)

    def geocentricas_asteroides(self, luz=True):
        """Coordenadas de todo el lote: cada arreglo (época, asteroide)."""
        j = self.cantidad_planetas
        tierra = self.nombres.index("Tierra")
        rel = self.pos_bari[:, j:] - self.pos_bari[:, tierra:tierra+1]
        if luz:
            rel = _luz_taylor(rel, self.vel_bari[:, j:], self._acel_asteroides)
        return _angulo_dist(rel)


    def topocentricas_asteroides(self, observatorio, luz=True):
        """AR (h), DE (°), distancia (UA), altura y azimut (°) de todo el lote.

        AR/DE astrométricas en ejes ICRF; altura/azimut geométricos, de norte
        hacia este. Cada arreglo tiene dimensión (época, asteroide).
        El tiempo de luz se calcula desde el sitio en recepción. No se
        aplican aberración, deflexión gravitatoria ni refracción.
        """
        sitio = observatorio.ubicacion
        rotacion, desplazamiento = _orientacion_sitio(self.tiempo, sitio)
        j = self.cantidad_planetas
        tierra = self.nombres.index("Tierra")
        receptor = self.pos_bari[:, tierra] + desplazamiento
        rel = self.pos_bari[:, j:] - receptor[:, None, :]
        if luz:
            rel = _luz_taylor(rel, self.vel_bari[:, j:], self._acel_asteroides)
        return (*_angulo_dist(rel), *_horizonte(rel, rotacion, sitio))


def _orientacion_sitio(tiempo, sitio):
    import astropy.units as u
    from astropy.coordinates.builtin_frames.utils import get_polar_motion
    import erfa
    import warnings
    from astropy.time import Time
    from astropy.utils.iers import earth_orientation_table

    tabla=earth_orientation_table.get()
    mjd=tiempo.utc.mjd
    ultima=float(tabla["MJD"][-1].value)
    pred=tabla.meta.get("predictive_mjd",ultima)
    if np.any(mjd>ultima) or np.any(mjd<tabla["MJD"][0].value):
        warnings.warn("La orientación terrestre está fuera de la cobertura de las tablas IERS locales; precisión topocéntrica reducida.",stacklevel=2)
    elif np.any(mjd>=pred) and Time.now().mjd-pred>30:
        warnings.warn("Predicciones IERS locales antiguas: actualice astropy-iers-data para mejorar la precisión topocéntrica.",stacklevel=2)
    tt, ut1 = tiempo.tt, tiempo.ut1
    xp, yp = get_polar_motion(tiempo)
    rotacion = erfa.c2t06a(tt.jd1, tt.jd2, ut1.jd1, ut1.jd2, xp, yp)
    xyz = np.array([componente.to_value(u.au) for componente in sitio.geocentric])
    return rotacion, np.einsum("tij,i->tj", rotacion, xyz)


def _horizonte(rel, rotacion, sitio):
    x, y, z = np.moveaxis(np.einsum("tij,tnj->tni", rotacion, rel), -1, 0)
    lat, lon = sitio.lat.rad, sitio.lon.rad
    meridiano = np.cos(lon)*x + np.sin(lon)*y
    este = -np.sin(lon)*x + np.cos(lon)*y
    norte = -np.sin(lat)*meridiano + np.cos(lat)*z
    arriba = np.cos(lat)*meridiano + np.sin(lat)*z
    altura = np.rad2deg(np.arctan2(arriba, np.hypot(norte, este)))
    azimut = np.rad2deg(np.arctan2(este, norte)) % 360.
    return altura, azimut


def _tiempos(epocas):
    from astropy.time import Time
    t = epocas.tdb if isinstance(epocas, Time) else Time(epocas, format="jd", scale="tdb")
    if t.isscalar:
        t = t.reshape(1)
    if t.ndim != 1 or not t.size or not np.all(np.isfinite(t.jd)):
        raise ValueError("Se requieren fechas finitas en una dimensión")
    return t


def _planeta_luz(jpl, j, t, receptor, rel):
    dt = -np.linalg.norm(rel, axis=-1) / C_UA_DIA
    for _ in range(3):
        rel = jpl.posicion_cuerpo(j, t.jd1, t.jd2 + dt) - receptor
        dt = -np.linalg.norm(rel, axis=-1) / C_UA_DIA
    return jpl.posicion_cuerpo(j, t.jd1, t.jd2 + dt) - receptor


def _planetas_luz(jpl, t, pos):
    tierra = jpl.nombres.index("Tierra")
    receptor = pos[:, tierra]
    rel = pos - receptor[:, None, :]
    for j in range(len(jpl.nombres)):
        if j != tierra:
            rel[:, j] = _planeta_luz(jpl, j, t, receptor, rel[:, j])
    return rel


def calcular_efemerides_jpl(epocas, elementos=(), *, jpl=None, metodo="colocacion",
                           parametros=None, escala_elementos="tt", j2_tierra=True,
                           relatividad_solar=True, estados_helio=None,
                           epoca_estados=None, nombres_estados=(), desgasificacion=True):
    """Efemérides sin integrar planetas; por defecto DE440s local y colocación adaptativa.

    epocas: Time de Astropy (cualquier escala convertible a TDB) o JD TDB.
    elementos: Elementos o ElementosCometa osculadores eclípticos J2000.
    Las épocas distintas se agrupan sin modificar las condiciones osculadoras.
    desgasificacion: aplica los parámetros Marsden adjuntos a ElementosCometa,
    si existen. Las escalas individuales de cometas prevalecen sobre la general.
    escala_elementos: TT (MPCORB) por defecto; "tdb" para elementos TDB.
    jpl: un proveedor abierto, o ruta al SPK. Si es None usa datos/de440s.bsp.
    metodo: "dop853" o "colocacion". Los cuerpos menores no tienen masa.
    j2_tierra: incluye por defecto el término cuadrupolar terrestre.
    relatividad_solar: incluye por defecto la corrección solar Schwarzschild 1PN.
    Ambas opciones se pueden desactivar independientemente; con ambas False
    se reproduce el modelo de masas puntuales newtonianas.
    Alternativamente, estados_helio es (N,6), posición y velocidad
    heliocéntricas ecuatoriales ICRF en UA y UA/día, en epoca_estados
    (Time escalar). No se reconvierten a elementos keplerianos.
    """
    from astropy.time import Time
    if jpl is None or isinstance(jpl, str) or hasattr(jpl, "__fspath__"):
        with JPL(jpl) as proveedor:
            return calcular_efemerides_jpl(epocas, elementos, jpl=proveedor,
                                          metodo=metodo, parametros=parametros,
                                          escala_elementos=escala_elementos, j2_tierra=j2_tierra,
                                          relatividad_solar=relatividad_solar,
                                          estados_helio=estados_helio, epoca_estados=epoca_estados,
                                          nombres_estados=nombres_estados,desgasificacion=desgasificacion)
    t = _tiempos(epocas)
    elementos = tuple(elementos)
    npj = len(jpl.nombres)
    pos, vel = jpl.estados(t.jd1, t.jd2)
    modelos=parametros_lote([getattr(e,"marsden",None) if desgasificacion else None for e in elementos])
    if estados_helio is not None:
        if elementos:
            raise ValueError("Indique elementos orbitales o estados, no ambos")
        estado = np.asarray(estados_helio,dtype=float)
        nombres_menores = tuple(nombres_estados)
        if (estado.ndim != 2 or estado.shape != (len(nombres_menores),6)
                or not len(estado) or not np.isfinite(estado).all()):
            raise ValueError("Se requieren estados heliocéntricos finitos (N,6) y N nombres")
        if not isinstance(epoca_estados,Time) or not epoca_estados.isscalar:
            raise ValueError("epoca_estados debe ser Time escalar")
        modelos=parametros_lote([None]*len(estado))
        grupos = [(np.arange(len(estado)),epoca_estados.tdb,estado[:,:3],estado[:,3:])]
    elif elementos:
        epocas_elementos=np.array([e.epoca for e in elementos],dtype=float)
        if not np.isfinite(epocas_elementos).all():
            raise ValueError("Los elementos deben tener épocas finitas")
        nombres_menores=tuple(e.nombre for e in elementos)
        cometario=np.array([isinstance(e,ElementosCometa) for e in elementos])
        escalas=np.array([getattr(e,"escala",None) or escala_elementos for e in elementos])
        def grupos_orbitales():
            # La posición/velocidad se obtiene en la época de CADA conjunto
            # de elementos. No se altera una época para forzar un lote.
            for escala,epoca in dict.fromkeys(zip(escalas,epocas_elementos)):
                ids=np.flatnonzero((epocas_elementos==epoca)&(escalas==escala))
                t0=Time(epoca,format="jd",scale=escala).tdb
                rh=np.empty((len(ids),3));vh=np.empty_like(rh)
                ast=~cometario[ids]
                if ast.any():
                    els=[elementos[i] for i in ids[ast]]
                    rh[ast],vh[ast]=kepler2vector(*([getattr(e,k) for e in els]
                                          for k in ("M","peri","node","incli","e","n","a")))
                if (~ast).any():
                    els=[elementos[i] for i in ids[~ast]]
                    tp=Time([e.tp for e in els],format="jd",scale=escala).tdb
                    dt=(t0.jd1-tp.jd1)+(t0.jd2-tp.jd2)
                    rh[~ast],vh[~ast]=cometa2vector(dt,*([getattr(e,k) for e in els]
                                           for k in ("q","e","peri","node","incli")),mu=jpl.gm[0])
                yield ids,t0,rh @ _ECL_EQ.T,vh @ _ECL_EQ.T
        grupos=grupos_orbitales()
    else:
        nombres_menores=()
        grupos=()
    if nombres_menores:
        R=np.empty((len(t),len(nombres_menores),3))
        V=np.empty_like(R)
        sol=jpl.nombres.index("Sol")
        for ids,t0,rh,vh in grupos:
            p0,v0=jpl.estados(t0.jd1,t0.jd2)
            r=rh+p0[sol]
            v=vh+v0[sol]
            tiempos=(t.jd1-t0.jd1)+(t.jd2-t0.jd2)

            m=modelos[ids]
            ng=np.any(m[:,:3]!=0)
            def preparar_fuerza(s):
                return preparar_fuerza_jpl(jpl,t0.jd1,t0.jd2+s,j2_tierra=j2_tierra,
                                           relatividad_solar=relatividad_solar,marsden=m if ng else None)

            R[:,ids,:],V[:,ids,:]=integrar_asteroides(preparar_fuerza,tiempos,r,v,
                                   metodo=metodo,parametros=parametros,
                                   dependiente_velocidad=relatividad_solar or ng)
        ng=np.any(modelos[:,:3]!=0)
        fuerza=preparar_fuerza_jpl(jpl,t.jd1,t.jd2,fuentes=pos,
                                     velocidades=vel,j2_tierra=j2_tierra,
                                     relatividad_solar=relatividad_solar,marsden=modelos if ng else None)
        A=fuerza(R,V) if relatividad_solar or ng else fuerza(R)
    else:
        R=V=A=np.empty((len(t),0,3))
    nombres = tuple(jpl.nombres) + nombres_menores
    return EfemeridesJPL(t, nombres, np.concatenate((pos,R), axis=1),
                         np.concatenate((vel,V), axis=1), npj,
                         _planetas_luz(jpl,t,pos), A)
