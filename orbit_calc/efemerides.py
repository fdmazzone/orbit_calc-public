"""Flujo numérico de Efemerides.m, sin dependencia de la interfaz."""
from dataclasses import dataclass
import numpy as np
from .sistema import sistema
from .colocacion import colocacion_nb_adap, Parametros
from .kepler import kepler2vector

_C_AU_DAY=1/0.0057755183  # valor del original
_EPS=np.deg2rad(84381.448/3600)  # oblicuidad media J2000


@dataclass(frozen=True)
class Elementos:
    nombre: str
    epoca: float
    M: float
    peri: float
    node: float
    incli: float
    e: float
    n: float
    a: float
    H: float = np.nan
    G: float = np.nan


@dataclass
class Efemerides:
    epocas: np.ndarray
    nombres: tuple[str,...]
    pos_bari: np.ndarray
    vel_bari: np.ndarray
    modelo: object

    @property
    def pos_helio(self):
        return self.pos_bari-self.pos_bari[:,:1,:]

    @property
    def vel_helio(self):
        return self.vel_bari-self.vel_bari[:,:1,:]

    def geocentricas(self, nombre, luz=True):
        """AR (horas), DE (grados), distancia (UA) de un objeto.

        Coordenadas ecuatoriales medias J2000. Corrección opcional de
        tiempo de luz por Taylor de grado 2, como en el MATLAB. No
        incluye paralaje topocéntrico, aberración, precesión ni nutación.
        """
        j=self.nombres.index(nombre)
        tierra=self.nombres.index("Tierra")
        if j==tierra: raise ValueError("La Tierra es el observador")
        r=self.pos_bari[:,j,:]-self.pos_bari[:,tierra,:]
        if luz:
            dt=-np.linalg.norm(r,axis=-1)/_C_AU_DAY
            a=self.modelo.incluir_sol(self.modelo.fuerza(self.pos_bari[:,1:,:]))
            r=r+dt[:,None]*self.vel_bari[:,j,:]+.5*dt[:,None]**2*a[:,j,:]
        x,y,z=r.T
        ye=np.cos(_EPS)*y-np.sin(_EPS)*z
        ze=np.sin(_EPS)*y+np.cos(_EPS)*z
        return (np.remainder(np.arctan2(ye,x),2*np.pi)*12/np.pi,
                np.rad2deg(np.arctan2(ze,np.hypot(x,ye))),
                np.linalg.norm(r,axis=-1))


def calcular_efemerides(epocas, elementos=(), parametros=Parametros(), integrador=colocacion_nb_adap):
    """Integra planetas y, opcionalmente, asteroides de una época común.

    Conserva el orden de las épocas de entrada, incluso si mezclan
    pasado y futuro. Devuelve estados (época, cuerpo, xyz), incluido Sol.
    El integrador se puede sustituir por otro con la misma firma.
    """
    epocas=np.atleast_1d(np.asarray(epocas,dtype=float))
    if epocas.ndim!=1 or not np.all(np.isfinite(epocas)):
        raise ValueError("Épocas julianas finitas en una dimensión")
    elementos=tuple(elementos)
    nombres=tuple(e.nombre for e in elementos)
    m,r,v,t0=sistema()
    if elementos:
        t=float(elementos[0].epoca)
        if not np.isfinite(t) or any(e.epoca!=t for e in elementos):
            raise ValueError("Los elementos deben compartir una época")
        if t!=t0:
            r,v=(x[0] for x in integrador(m.fuerza,[t],r,v,t0,parametros))
        rh,vh=kepler2vector(*([getattr(e,k) for e in elementos]
                              for k in ("M","peri","node","incli","e","n","a")))
        r=np.concatenate((r,rh+m.incluir_sol(r)[0]))
        v=np.concatenate((v,vh+m.incluir_sol(v)[0]))
        m,_,_,_=sistema(nombres)
    else:
        t=t0
    if len(set(m.nombres)) != len(m.nombres):
        raise ValueError("Los nombres de cuerpos deben ser únicos")
    R=np.empty((len(epocas),*r.shape)); V=np.empty_like(R)
    for sentido in (-1,1):
        I=np.flatnonzero(epocas<t if sentido<0 else epocas>=t)
        if len(I):
            I=I[np.argsort(sentido*epocas[I],kind="stable")]
            R[I],V[I]=integrador(m.fuerza,epocas[I],r,v,t,parametros)
    return Efemerides(epocas,m.nombres,m.incluir_sol(R),m.incluir_sol(V),m)


def leer_asteroides_mat(ruta, numeros):
    """Carga únicamente los objetos numerados elegidos del catálogo histórico.
    scipy debe leer el struct MATLAB completo; no se filtra MPCORB aquí.
    """
    from scipy.io import loadmat
    d=loadmat(ruta,struct_as_record=False,squeeze_me=True)["asteroides"]
    nombres=np.char.strip(d.nombres)
    res=[]
    for numero in numeros:
        codigo=f"{int(numero):05d}"
        # MPC usa designaciones empaquetadas a partir de 100000: buscar
        # por designación legible, no por código interno, en esos casos.
        if int(numero)<100000:
            I=np.flatnonzero(nombres==codigo)
        else:
            I=np.flatnonzero(np.char.startswith(np.char.lstrip(d.designacion),f"({int(numero)})"))
        if len(I)!=1: raise ValueError(f"Objeto {numero} ausente o no único")
        i=I[0]
        fotometria = [float(np.broadcast_to(getattr(d, k, np.nan), nombres.shape)[i])
                      for k in ("H", "G")]
        res.append(Elementos(str(d.designacion[i]).strip(),float(d.epoca[i]),
            *(float(getattr(d,k)[i]) for k in ("M","peri","node","incli","e","n","a")),
            *fotometria))
    return tuple(res)
