"""Colocación adaptativa para r''=f(t,r) o f(t,r,r'), basada en colocacion_nb_adap.m.

Interpolación de la aceleración en q-1 nodos equiespaciados y doble
integración del polinomio. Trabajamos con tiempo relativo a la época
inicial y coordenada local normalizada u=(t-t_k)/h.
"""
from dataclasses import dataclass
from functools import lru_cache
from math import comb, factorial
import numpy as np


@dataclass(frozen=True)
class Parametros:
    orden: int = 12
    paso: float = .3
    tol: float = 1e-21
    iter: int = 2
    paso_max: float = 5.
    iter_max: int = 20
    max_pasos: int = 2_000_000


@lru_cache(maxsize=None)
def _matrices(q):
    """Coeficientes Newton->monomios y diferencias finitas de MATLAB.

    El polinomio se expresa en j=(q-2)*u. Usar coeficientes exactos
    enteros antes de dividir por factorial evita invertir Vandermonde.
    """
    n = q-2
    A = np.zeros((n+1,n+1))
    M = np.zeros_like(A)
    p = [1]   # producto j(j-1)...(j-k+1)
    for k in range(n+1):
        A[k,:k+1] = [(-1)**(k-i)*comb(k,i) for i in range(k+1)]
        M[:k+1,k] = np.array(p, dtype=float)/factorial(k)
        p = [(-k)*p[0]] + [p[i-1]-k*p[i] for i in range(1,len(p))] + [p[-1]]
    power = np.arange(n+1)
    # Coeficientes del mismo polinomio en la coordenada normalizada u.
    scale = n**power.astype(float)
    T = M*scale[:,None]
    u = np.linspace(0.,1.,n+1)
    B = _pesos(u,q,2)
    V = (np.arange(q-1,2*q-2)/np.arange(1,q))
    coef = factorial(n)*abs(V @ M[:,-1])
    return u,T,B,A,coef


def _pesos(u,q,grado):
    k = np.arange(q-1)
    den = k+1 if grado==1 else (k+1)*(k+2)
    return np.asarray(u)[...,None]**(k+grado)/den


def colocacion_nb_adap(fuerza, epocas, posicion, velocidad, Jini, parametros=Parametros(),
                       *, preparar_fuerza=None, dependiente_velocidad=False):
    """Integra hacia un sentido; devuelve (posición, velocidad).

    Las épocas pueden repetirse y deben ordenarse desde Jini hacia
    el futuro o el pasado. Cada salida tiene forma (época, cuerpo, 3).
    'tol' conserva el criterio de adaptación del original, no es una
    cota certificada de error global.

    Para r''=f(t,r), preparar_fuerza(t_rel) devuelve una función de las
    posiciones nodales. Se evalúa una sola vez por intento de paso;
    t_rel son los tiempos nodales en días respecto de Jini. Así las
    posiciones de los perturbadores no se recalculan en el punto fijo.

    Con dependiente_velocidad=True, la fuerza recibe (r,v), tanto en el
    caso autónomo como en la función devuelta por preparar_fuerza.
    El mismo polinomio de aceleración determina r y v por doble y
    simple integración, respectivamente; el punto fijo converge en ambas.
    """
    p=parametros
    q=p.orden
    if not (isinstance(q,int) and 4<=q<=16 and p.paso>0 and p.tol>0
            and p.paso_max>0 and 1<=p.iter<=p.iter_max and p.max_pasos>0):
        raise ValueError("Parámetros de colocación inválidos")
    epocas=np.atleast_1d(np.asarray(epocas,dtype=float))
    r=np.asarray(posicion,dtype=float).copy()
    v=np.asarray(velocidad,dtype=float).copy()
    if epocas.ndim!=1 or r.shape!=v.shape or r.ndim!=2 or r.shape[-1]!=3:
        raise ValueError("Se esperan épocas 1D y estados (cuerpos, 3)")
    if not all(np.all(np.isfinite(x)) for x in (epocas,r,v,Jini)):
        raise ValueError("Datos no finitos")
    rr=np.empty((len(epocas),*r.shape)); vv=np.empty_like(rr)
    if not len(epocas): return rr,vv
    t=epocas-float(Jini)
    signo=np.sign(t[-1]) or 1.
    if np.any(signo*t<0) or np.any(signo*np.diff(t)<0):
        raise ValueError("Épocas no ordenadas en un solo sentido desde Jini")
    s=signo*t
    i=np.searchsorted(s,0.,side="right")
    rr[:i]=r; vv[:i]=v
    if i==len(s): return rr,vv

    u,T,B,A,coef=_matrices(q)
    if dependiente_velocidad:
        B1=_pesos(u,q,1)
    shape=r.shape
    x=r.ravel(); w=v.ravel(); now=0.
    h=min(p.paso,p.paso_max)
    prev=None
    for paso in range(p.max_pasos):
        h=min(h,s[-1]-now)
        if h<=0 or now+h==now: raise RuntimeError("Paso temporal insuficiente")
        H=signo*h
        base=x[None,:]+H*u[:,None]*w
        fuerza_nodal = (fuerza if preparar_fuerza is None else
                        preparar_fuerza(signo*now+H*u))
        if prev is None:
            if preparar_fuerza is None:
                a0=(fuerza(x.reshape(shape),w.reshape(shape)) if dependiente_velocidad
                    else fuerza(x.reshape(shape))).ravel()
            else:
                xnod=base.reshape((-1,*shape))
                a0=(fuerza_nodal(xnod,np.broadcast_to(w,base.shape).reshape((-1,*shape)))
                    if dependiente_velocidad else fuerza_nodal(xnod))[0].ravel()
            estados=base+.5*H**2*u[:,None]**2*a0
            if dependiente_velocidad:
                velocidades=w+H*u[:,None]*a0
        else:
            c,Hprev,xprev,wprev=prev
            z=1+H/Hprev*u
            estados=xprev+Hprev*z[:,None]*wprev+Hprev**2*(_pesos(z,q,2)@c)
            estados[0]=x
            if dependiente_velocidad:
                velocidades=wprev+Hprev*(_pesos(z,q,1)@c)
                velocidades[0]=w
        convergio=False
        for k in range(p.iter_max):
            xnod=estados.reshape((-1,*shape))
            F=(fuerza_nodal(xnod,velocidades.reshape((-1,*shape))) if dependiente_velocidad
               else fuerza_nodal(xnod)).reshape(q-1,-1)
            # Diferencias de la fuerza: quitar el término constante evita
            # cancelación al aplicar las filas de orden elevado.
            D=A@(F-F[0])
            D[0]=F[0]
            c=T@D
            nuevo=base+H**2*(B@c)
            if dependiente_velocidad:
                nuevo_v=w+H*(B1@c)
                conv_v=np.max(np.abs(nuevo_v-velocidades))<=8*np.finfo(float).eps*max(1.,np.max(np.abs(nuevo_v)))
            else:
                conv_v=True
            if k+1>=p.iter and conv_v and np.max(np.abs(nuevo-estados))<=8*np.finfo(float).eps*max(1.,np.max(np.abs(nuevo))):
                convergio=True
                break
            estados=nuevo
            if dependiente_velocidad:
                velocidades=nuevo_v
        if not convergio:
            h*=.5
            prev=None
            continue
        last_max=np.max(np.abs(D[-1]))/factorial(q-2)
        # Misma fórmula del MATLAB para el paso siguiente, en magnitudes
        # positivas (también funciona hacia atrás). Limitar el crecimiento.
        h_sugerido=p.paso_max if last_max==0 else (q-2)*np.exp(
            (np.log(p.tol)+(q-2)*np.log(h)-np.log(coef*last_max))/(q-1))
        # Rechazar pasos que superen en exceso la estimación local.
        if h_sugerido < .8*h:
            h=max(.2*h,.8*h_sugerido)
            prev=None
            continue
        fin=now+h
        if h==s[-1]-now: fin=s[-1]
        j=np.searchsorted(s,fin,side="right")
        if j>i:
            z=(s[i:j]-now)/h
            rr[i:j]=(x+H*z[:,None]*w+H**2*(_pesos(z,q,2)@c)).reshape((-1,*shape))
            vv[i:j]=(w+H*(_pesos(z,q,1)@c)).reshape((-1,*shape))
        if j==len(s): return rr,vv
        prev=(c,H,x,w)
        x=x+H*w+H**2*(_pesos(np.array([1.]),q,2)@c)[0]
        w=w+H*(_pesos(np.array([1.]),q,1)@c)[0]
        i=j; now=fin
        h=min(p.paso_max,2*h,max(.2*h,h_sugerido))
    raise RuntimeError("Número máximo de pasos superado")
