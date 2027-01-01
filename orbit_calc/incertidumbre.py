"""Incertidumbre orbital local: propagación lineal y Monte Carlo cartesiano.

La covarianza publicada pertenece a la época de su solución, no a las fechas
de salida. Derivadas direccionales centradas en sus seis direcciones sigma
evitan diferencias de escalas entre parámetros y no integran una EDP.
"""
from dataclasses import replace
import numpy as np

from .clones import (factor_covarianza, estados_desde_parametros, GrupoClones,
                     CARTESIANOS, opciones_estados)
from .observacional import calcular_tabla_observacional

PASOS = (.01, .001)
AVISO_LINEAL = ("Incertidumbre linealizada local (elipse 1σ). No recoge la curvatura "
                "de la distribución ni garantiza cobertura estadística.")
AVISO_CART = ("Covarianza transformada linealmente a coordenadas cartesianas ICRF "
              "en la época de la solución; luego propagación no lineal de los clones.")
AVISO_DERIVADAS = ("Las derivadas numéricas no coinciden entre dos tamaños de perturbación; "
                   "la covarianza linealizada puede ser poco fiable.")


def perturbaciones(solucion, pasos=PASOS):
    """Nominal seguido de pares +h L_i, -h L_i, para cada tamaño h."""
    L=factor_covarianza(solucion.covarianza)
    return np.concatenate([solucion.centro[None,:]]+
                          [solucion.centro+signo*h*L.T for h in pasos for signo in (1,-1)])


def factores_diferencias(valores,pasos=PASOS):
    """D F · L mediante diferencias centradas; eje penúltimo: muestras."""
    a=np.asarray(valores,dtype=float)
    if a.shape[-2]!=1+12*len(pasos) or not np.isfinite(a).all():
        raise ValueError("Resultados de perturbaciones incompletos o no finitos")
    return tuple(np.swapaxes((a[...,1+12*i:7+12*i,:]-a[...,7+12*i:13+12*i,:])/(2*h),-1,-2)
                 for i,h in enumerate(pasos))


def error_derivadas(factores):
    """Error relativo por componente (norma de filas de D F · L)."""
    a,b=factores[-2:]
    escala=np.maximum(np.linalg.norm(a,axis=-1),np.linalg.norm(b,axis=-1))
    error=np.linalg.norm(a-b,axis=-1)
    # No amplificar ceros de precisión de máquina.
    return np.divide(error,escala,out=np.zeros_like(error),where=escala>1e-18)


def covarianza_cartesiana(solucion):
    """Estado nominal ICRF, factor cartesiano y avisos, en la misma época."""
    if solucion.coordenadas=="CAR":
        L=factor_covarianza(solucion.covarianza)
        R=solucion.rotacion
        factor=np.concatenate([R@L[:3], R@L[3:]],axis=0)
        return estados_desde_parametros(solucion,solucion.centro[None,:])[0],factor,()
    es=estados_desde_parametros(solucion,perturbaciones(solucion))
    factores=factores_diferencias(es)
    avisos=(AVISO_DERIVADAS,) if np.any(error_derivadas(factores)>1e-3) else ()
    return es[0],factores[-1],avisos


def generar_clones_cartesianos(solucion,cantidad=1000,semilla=1):
    """Muestreo normal en estados cartesianos, no en elementos cometarios."""
    if int(cantidad)!=cantidad or not 1<=cantidad<=100000:
        raise ValueError("Número de clones entre 1 y 100000")
    if int(semilla)!=semilla or semilla<0:
        raise ValueError("Semilla entera no negativa")
    centro,L,avisos=covarianza_cartesiana(solucion)
    z=np.random.default_rng(int(semilla)).standard_normal((int(cantidad),6))
    x=np.concatenate([centro[None,:],centro+z@L.T])
    if not np.isfinite(x).all() or np.any(np.linalg.norm(x[:,:3],axis=1)==0):
        raise ValueError("Muestreo cartesiano produjo estados no finitos o inválidos")
    s=replace(solucion,coordenadas="CAR",etiquetas=CARTESIANOS,unidades=("UA",)*3+("UA/d",)*3,
              centro=centro,covarianza=L@L.T,rotacion=np.eye(3),
              avisos=solucion.avisos+(AVISO_CART,)+avisos)
    nombres=(f"{s.objeto} (nominal)",)+tuple(f"{s.objeto} [clon {i:05d}]" for i in range(1,int(cantidad)+1))
    return GrupoClones(s,x,x,nombres,int(semilla))


def _offsets_tabla(ar,de):
    """Componentes tangenciales este/norte en segundos de arco, por fecha."""
    a,d=np.deg2rad(np.asarray(ar)*15),np.deg2rad(de)
    delta=(a-a[:,0:1]+np.pi)%(2*np.pi)-np.pi
    d0=d[:,0:1]
    e=np.cos(d)*np.sin(delta)
    n=np.sin(d)*np.cos(d0)-np.cos(d)*np.sin(d0)*np.cos(delta)
    c=np.sin(d)*np.sin(d0)+np.cos(d)*np.cos(d0)*np.cos(delta)
    return np.rad2deg(np.stack([np.arctan2(e,c),np.arctan2(n,np.hypot(c,e))],axis=-1))*3600


def semiejes_cielo(C):
    """Semiejes 1σ en arcsec y PA desde N hacia E (módulo 180 grados)."""
    vals,vecs=np.linalg.eigh(np.asarray(C,dtype=float))
    a,b=np.sqrt(np.maximum(vals[...,1],0)),np.sqrt(np.maximum(vals[...,0],0))
    pa=np.rad2deg(np.arctan2(vecs[...,0,1],vecs[...,1,1]))%180
    pa=np.where(np.isclose(a,b,rtol=1e-8,atol=0),np.nan,pa)
    return a,b,pa


def puntos_elipse(C,n_sigma=3.,cantidad=361):
    """Curva local (este,norte) en arcsec, para una matriz 2×2."""
    vals,vecs=np.linalg.eigh(np.asarray(C,dtype=float))
    ang=np.linspace(0,2*np.pi,cantidad)
    return (np.column_stack([np.cos(ang),np.sin(ang)])*
            np.sqrt(np.maximum(vals,0))*n_sigma)@vecs.T


def calcular_incertidumbre_lineal(fechas,solucion,*,jpl,observatorio=None,**opciones):
    """Efeméride nominal + C_cielo[n,2,2] en arcsec², sin clones aleatorios.

    Se linealiza la composición completa: elementos -> estado -> flujo ->
    dirección astrométrica topocéntrica (incluyendo tiempo de luz).
    Devuelve también la efeméride interna de las 25 perturbaciones para
    que el servicio pueda extraer el vector nominal sin reintegrar.
    """
    es=estados_desde_parametros(solucion,perturbaciones(solucion))
    ef,t=calcular_tabla_observacional(fechas,jpl=jpl,observatorio=observatorio,
        fotometria=(solucion.H,solucion.G),
        estados_helio=es,epoca_estados=solucion.epoca,
        nombres_estados=(f"{solucion.objeto} (nominal)",)+tuple(f"derivada {i}" for i in range(1,len(es))),
        **opciones)
    valores=_offsets_tabla(t["ar"],t["de"])
    factores=factores_diferencias(valores)
    L=factores[-1]
    C=L@np.swapaxes(L,-1,-2)
    a,b,pa=semiejes_cielo(C)
    tabla={k:v[:,:1] for k,v in t.items()}
    tabla.update(sigma_mayor=a[:,None],sigma_menor=b[:,None],pa_incert=pa[:,None])
    avisos=(AVISO_LINEAL,)
    if np.any(error_derivadas(factores)>1e-3):
        avisos+=(AVISO_DERIVADAS,)
    return ef,tabla,C,avisos
