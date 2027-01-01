"""Aceleraciones no gravitatorias cometarias (Marsden y extensiones JPL).

Todos los parámetros dinámicos se expresan en UA y días TDB. Para DT no
nulo se evalúa la distancia retrospectiva/adelantada en la cónica
osculadora instantánea: aproximación local, no una ecuación de retardo
con la historia de la trayectoria perturbada.
"""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class Marsden:
    A1: float = 0.
    A2: float = 0.
    A3: float = 0.
    R0: float = 2.808
    ALN: float = .1112620426
    NM: float = 2.15
    NN: float = 5.093
    NK: float = 4.6142
    DT: float = 0.

    def __post_init__(self):
        valores = [getattr(self,k) for k in CAMPOS_MARSDEN]
        if not np.isfinite(valores).all() or self.R0<=0 or self.ALN<0:
            raise ValueError("Parámetros de Marsden no válidos")

    @property
    def activo(self):
        return any((self.A1,self.A2,self.A3))


CAMPOS_MARSDEN = ("A1","A2","A3","R0","ALN","NM","NN","NK","DT")


def parametros_lote(modelos):
    """Cada fila corresponde a un cuerpo; None es fuerza nula."""
    modelos=tuple(modelos)
    defecto=Marsden()
    a=np.tile([getattr(defecto,k) for k in CAMPOS_MARSDEN],(len(modelos),1))
    for i,m in enumerate(modelos):
        if m is not None: a[i]=[getattr(m,k) for k in CAMPOS_MARSDEN]
    return a


def ley_actividad(r,R0=2.808,ALN=.1112620426,NM=2.15,NN=5.093,NK=4.6142):
    """g(r), con parámetros por cuerpo y evaluación estable en logaritmos."""
    r,R0,ALN,NM,NN,NK=np.broadcast_arrays(r,R0,ALN,NM,NN,NK)
    if np.any(r<=0) or np.any(R0<=0):
        raise FloatingPointError("Distancia solar no positiva")
    x=np.log(r/R0)
    return ALN*np.exp(-NM*x-NK*np.logaddexp(0.,NN*x))


def radio_retardado(r,v,DT,mu):
    """Radio evaluado en t-DT en la cónica osculadora instantánea.

    El tiempo de perihelio se reconstruye por variables universales;
    la inversión no requiere distinguir las ecuaciones de Kepler de
    elipses, parábolas e hipérbolas cerca de e=1.
    """
    from .cometas import _stumpff, radio_conica
    r=np.asarray(r,dtype=float);v=np.asarray(v,dtype=float)
    radio=np.linalg.norm(r,axis=-1)
    DT=np.broadcast_to(DT,radio.shape)
    h=np.cross(r,v)
    ev=np.cross(v,h)/mu-r/radio[...,None]
    e=np.linalg.norm(ev,axis=-1)
    q=np.sum(h*h,axis=-1)/(mu*(1+e))
    ret=radio.copy()
    ids=(DT!=0)&(e>1e-10)
    if not np.any(ids):
        return ret
    ee=e[ids]; qq=q[ids]
    if np.any(qq<=0):
        raise FloatingPointError("Cónica radial degenerada para el retraso cometario")
    x=np.maximum((radio[ids]/qq-1)/ee,0.)
    a=1-ee
    u=np.sqrt(2*x)
    p=a>1e-12
    u[p]=2*np.arcsin(np.sqrt(np.minimum(a[p]*x[p]/2,1.)))/np.sqrt(a[p])
    p=a<-1e-12
    u[p]=2*np.arcsinh(np.sqrt(-a[p]*x[p]/2))/np.sqrt(-a[p])
    u=np.copysign(u,np.sum(r[ids]*v[ids],axis=-1))
    _,S=_stumpff(a*u*u)
    t=np.sqrt(qq**3/mu)*(u+ee*u**3*S)
    ret[ids]=radio_conica(t-DT[ids],qq,ee,mu=mu)
    return ret


def aceleracion_marsden(rel,vel_rel,parametros,mu):
    """Aceleración vectorizada (épocas..., cuerpos, 3), en UA/día².

    parametros (N,9): A1,A2,A3,R0,ALN,NM,NN,NK,DT. No se evalúan
    los cuerpos con las tres aceleraciones nulas.
    """
    rel=np.asarray(rel,dtype=float);vel_rel=np.asarray(vel_rel,dtype=float)
    p=np.asarray(parametros,dtype=float)
    if rel.shape!=vel_rel.shape or rel.shape[-1]!=3 or p.shape!=(rel.shape[-2],9):
        raise ValueError("Dimensiones inválidas para Marsden")
    ids=np.any(p[:,:3]!=0,axis=-1)
    salida=np.zeros_like(rel)
    if not np.any(ids):
        return salida
    pp=p[ids]
    r=rel[...,ids,:];v=vel_rel[...,ids,:]
    d=np.linalg.norm(r,axis=-1)
    if np.any(d==0):
        raise FloatingPointError("Posición cometaria coincidente con el Sol")
    R=r/d[...,None]
    h=np.cross(r,v);hn=np.linalg.norm(h,axis=-1)
    # La componente radial existe también en una trayectoria rectilínea.
    if np.any((hn==0)&np.any(pp[:,1:3]!=0,axis=-1)):
        raise FloatingPointError("Plano orbital indefinido para Marsden")
    N=np.divide(h,hn[...,None],out=np.zeros_like(h),where=hn[...,None]!=0)
    T=np.cross(N,R)
    rr=radio_retardado(r,v,pp[:,8],mu) if np.any(pp[:,8]!=0) else d
    g=ley_actividad(rr,*pp[:,3:8].T)
    salida[...,ids,:]=g[...,None]*(pp[:,0,None]*R+pp[:,1,None]*T+pp[:,2,None]*N)
    return salida
