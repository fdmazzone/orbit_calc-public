"""Elementos osculadores elípticos -> vectores heliocéntricos."""
import numpy as np


def kepler2vector(M, peri, node, incli, e, n, a):
    """Ángulos en grados, n en grados/día, a en UA. Admite arreglos."""
    M,peri,node,incli,e,n,a=np.broadcast_arrays(*map(
        lambda x:np.asarray(x,dtype=float),(M,peri,node,incli,e,n,a)))
    if not all(np.all(np.isfinite(x)) for x in (M,peri,node,incli,e,n,a)):
        raise ValueError("Elementos no finitos")
    if np.any((e<0)|(e>=1)|(a<=0)|(n<=0)):
        raise ValueError("Se requieren órbitas elípticas, a>0 y n>0")
    M=np.remainder(np.deg2rad(M)+np.pi,2*np.pi)-np.pi
    peri,node,incli,n=map(np.deg2rad,(peri,node,incli,n))
    # Newton con salvaguarda por bisección, vectorizado en los objetos.
    lo=np.full_like(M,-np.pi); hi=np.full_like(M,np.pi)
    E=M.copy()
    for _ in range(80):
        f=E-e*np.sin(E)-M
        if np.max(np.abs(f),initial=0)<4e-15: break
        lo=np.where(f<0,E,lo); hi=np.where(f>0,E,hi)
        candidato=E-f/(1-e*np.cos(E))
        E=np.where(np.abs(f)<4e-15,E,
                   np.where((candidato>lo)&(candidato<hi),candidato,(lo+hi)/2))
    else: raise RuntimeError("La ecuación de Kepler no convergió")
    co,so=np.cos(node),np.sin(node)
    cw,sw=np.cos(peri),np.sin(peri)
    ci,si=np.cos(incli),np.sin(incli)
    P=np.stack((co*cw-so*ci*sw,so*cw+co*ci*sw,si*sw),axis=-1)
    Q=np.stack((-co*sw-so*ci*cw,-so*sw+co*ci*cw,si*cw),axis=-1)
    b=a*np.sqrt(1-e*e)
    r=(a*(np.cos(E)-e))[...,None]*P+(b*np.sin(E))[...,None]*Q
    factor=n/(1-e*np.cos(E))
    v=(-factor*a*np.sin(E))[...,None]*P+(factor*b*np.cos(E))[...,None]*Q
    return r,v
