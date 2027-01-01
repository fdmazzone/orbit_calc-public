"""Catálogo de órbitas cometarias MPC y estados de cónicas por lotes.

Se conserva la época osculadora publicada, sin integrar previamente cada
cuerpo al perihelio ni homogenizar artificialmente las épocas.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import tempfile
from urllib.request import Request, urlopen

import numpy as np
from astropy.time import Time
from .jpl import GM_DE440
from .marsden import Marsden, CAMPOS_MARSDEN

URL_COMETAS = "https://www.minorplanetcenter.net/iau/MPCORB/CometEls.txt"
from orbit_calc_rutas import DATOS
CATALOGO_COMETAS_MPC = DATOS/"cometas.npy"
CATALOGO_COMETAS = DATOS/"cometas_jpl.npy"
DTYPE_COMETAS = np.dtype([
    ("codigo","S12"),("designacion","S56"),("tipo","S1"),("referencia","S32"),
    ("epoca","f8"),("tp","f8"),("epoca_explicita","?"),
    *((k,"f8") for k in ("q","e","peri","node","incli","H","G")),
])

# Formato local SBDB: mantiene los campos de MPC para Filtro, pero añade
# procedencia, escala, identificador y la ley NG de la misma solución.
DTYPE_COMETAS_JPL = np.dtype(DTYPE_COMETAS.descr + [
    ("pdes","S32"),("alias","S32"),("primera_obs","S10"),("ultima_obs","S10"),
    ("escala","S3"),("fuente","S3"),("modelo_ng","S12"),
    *((k,"f8") for k in CAMPOS_MARSDEN),
])


@dataclass(frozen=True)
class ElementosCometa:
    nombre: str
    epoca: float  # JD, en escala indicada (TT si MPC)
    tp: float     # paso por perihelio JD, misma escala
    q: float
    e: float
    peri: float
    node: float
    incli: float
    H: float = np.nan
    G: float = np.nan
    codigo: str = ""
    tipo: str = ""
    referencia: str = ""
    epoca_explicita: bool = True
    marsden: Marsden | None = None
    escala: str | None = None
    fuente: str = "MPC"
    modelo_ng: str = ""  # verificado, pendiente, sin_ng; vacío en MPC


def _stumpff(z):
    """C(z), S(z), con expansión local para evitar cancelación."""
    z=np.asarray(z,dtype=float)
    C=np.empty_like(z); S=np.empty_like(z)
    chico=np.abs(z)<.01
    x=z[chico]
    C[chico]=.5+x*(-1/24+x*(1/720+x*(-1/40320+x*(1/3628800-x/479001600))))
    S[chico]=1/6+x*(-1/120+x*(1/5040+x*(-1/362880+x*(1/39916800-x/6227020800))))
    p=z>=.01; x=np.sqrt(z[p])
    C[p]=2*np.sin(x/2)**2/x**2
    S[p]=(x-np.sin(x))/x**3
    n=z<=-.01; x=np.sqrt(-z[n])
    with np.errstate(over="ignore",invalid="ignore"):
        C[n]=2*(np.sinh(x/2)/x)**2
        S[n]=(np.sinh(x)-x)/x**3
    return C,S


def _anomalia_universal(dt,q,e,mu):
    """Anomalía universal adimensional en la cónica osculadora."""
    tau=dt*np.sqrt(mu/q**3)
    alfa=1-e
    with np.errstate(divide="ignore",invalid="ignore"):
        periodo=np.where(alfa>0,2*np.pi/np.maximum(alfa,0)**1.5,np.inf)
        vueltas=np.divide(tau,periodo,out=np.zeros_like(tau),where=np.isfinite(periodo))
        tau=tau-np.rint(vueltas)*np.where(np.isfinite(periodo),periodo,0.)
    objetivo=np.abs(tau)
    lo=np.zeros_like(objetivo)
    # Para órbitas cerradas basta la anomalía E=pi; para e>=1,
    # S(z)>=1/6, por lo que la solución cúbica proporciona una cota.
    with np.errstate(divide="ignore",invalid="ignore"):
        hi=np.where(alfa>0,np.minimum(objetivo,np.pi/np.sqrt(np.maximum(alfa,0))),
                    np.minimum(objetivo,np.cbrt(6*objetivo/np.maximum(e,1))))
    # La raíz es única: d/du(u+e*u^3*S)=1+e*u^2*C=r/q>0.
    for _ in range(64):
        u=(lo+hi)/2
        _,S=_stumpff(alfa*u*u)
        with np.errstate(over="ignore",invalid="ignore"):
            f=u+e*u**3*S
        inferior=f<objetivo
        lo=np.where(inferior,u,lo)
        hi=np.where(inferior,hi,u)
    u=np.copysign((lo+hi)/2,tau)
    return u,alfa


def radio_conica(dt,q,e,*,mu=GM_DE440[0]):
    dt,q,e=np.broadcast_arrays(np.asarray(dt,float),np.asarray(q,float),np.asarray(e,float))
    u,a=_anomalia_universal(dt,q,e,mu)
    C,_=_stumpff(a*u*u)
    return q*(1+e*u*u*C)


def cometa2vector(dt, q, e, peri, node, incli, *, mu=GM_DE440[0]):
    """Estado heliocéntrico eclíptico J2000 (UA, UA/día), cualquier e>=0.

    dt: días dinámicos desde el perihelio; ángulos en grados. Todos los
    argumentos admiten broadcasting, incluidas épocas distintas. Resuelve
    la ecuación universal adimensional, continua por e=1, por bisección
    vectorizada. En órbitas cerradas reduce a media revolución.
    """
    dt,q,e,peri,node,incli=np.broadcast_arrays(*[np.asarray(x,dtype=float)
                                                 for x in (dt,q,e,peri,node,incli)])
    if (not all(np.isfinite(x).all() for x in (dt,q,e,peri,node,incli)) or
            np.any(q<=0) or np.any(e<0) or not np.isfinite(mu) or mu<=0):
        raise ValueError("Elementos cometarios inválidos (q>0, e>=0, valores finitos)")
    u,alfa=_anomalia_universal(dt,q,e,mu)
    z=alfa*u*u
    C,S=_stumpff(z)
    r_q=1+e*u*u*C
    B=1-z*S
    x=q*(1-u*u*C)
    y=q*np.sqrt(1+e)*u*B
    vx=-np.sqrt(mu/q)*u*B/r_q
    vy=np.sqrt(mu/q)*np.sqrt(1+e)*(1-z*C)/r_q
    w,O,i=map(np.deg2rad,(peri,node,incli))
    cw,sw,co,so,ci,si=np.cos(w),np.sin(w),np.cos(O),np.sin(O),np.cos(i),np.sin(i)
    P=np.stack((co*cw-so*ci*sw,so*cw+co*ci*sw,si*sw),axis=-1)
    Q=np.stack((-co*sw-so*ci*cw,-so*sw+co*ci*cw,si*cw),axis=-1)
    r=x[...,None]*P+y[...,None]*Q
    v=vx[...,None]*P+vy[...,None]*Q
    if not np.isfinite(r).all() or not np.isfinite(v).all():
        raise ValueError("No se obtuvo un estado cometario finito")
    return r,v


def magnitud_cometa(H,G,delta,r):
    """Magnitud total estimada m1, ley histórica MPC: H+5 log Δ+2,5 G log r."""
    with np.errstate(divide="ignore",invalid="ignore"):
        mag=H+5*np.log10(delta)+2.5*G*np.log10(r)
    return np.where(np.isfinite(mag),mag,np.nan)


def _jd_fecha(anio,mes,dia):
    """Fecha de catálogo TT, admite fracción de día (incluidas fechas MPC desbordadas)."""
    return float(Time(f"{int(anio):04d}-{int(mes):02d}-01",scale="tt").jd)+float(dia)-1


def leer_cometels(ruta):
    """Formato de ancho fijo MPC Ephemerides and Orbital Elements."""
    filas=[]
    with Path(ruta).open(encoding="ascii",errors="strict") as f:
        for n,linea in enumerate(f,1):
            if not linea.strip():
                continue
            try:
                if len(linea)<158 or linea[4] not in "PCDXAI":
                    raise ValueError("formato no reconocido")
                tp=_jd_fecha(linea[14:18],linea[19:21],linea[22:29])
                explicita=bool(linea[81:89].strip())
                epoca=_jd_fecha(linea[81:85],linea[85:87],linea[87:89]) if explicita else tp
                q,e,w,O,i=[float(linea[a:b]) for a,b in ((30,39),(41,49),(51,59),(61,69),(71,79))]
                H,G=[float(linea[a:b]) if linea[a:b].strip() else np.nan for a,b in ((91,95),(96,100))]
                codigo=linea[:12].strip()
                nombre=linea[102:158].strip()
                if not codigo or not nombre or not np.isfinite([tp,epoca,q,e,w,O,i]).all() or q<=0 or e<0 or not 0<=i<=180:
                    raise ValueError("elementos inválidos")
                filas.append((codigo,nombre,linea[4],linea[159:].strip(),epoca,tp,explicita,q,e,w,O,i,H,G))
            except (ValueError,TypeError) as exc:
                raise ValueError(f"CometEls: línea {n}: {exc}") from exc
    if not filas:
        raise ValueError("El catálogo de cometas está vacío")
    a=np.array(filas,dtype=DTYPE_COMETAS)
    if len(np.unique(a["codigo"]))!=len(a):
        raise ValueError("Identificadores cometarios duplicados; no se reemplazó el catálogo")
    return a


def cargar_cometas(ruta=CATALOGO_COMETAS):
    ruta=Path(ruta)
    if not ruta.is_file():
        raise FileNotFoundError(f"Falta {ruta}. Descargue el catálogo en Configuración o ejecute actualizar_cometas.py.")
    a=np.load(ruta,allow_pickle=False) if ruta.suffix.lower()==".npy" else leer_cometels(ruta)
    if a.ndim!=1 or a.dtype not in (DTYPE_COMETAS,DTYPE_COMETAS_JPL) or not len(a):
        raise ValueError("Seleccione un catálogo cometario local JPL o MPC válido")
    return a


def seleccionar_cometas(ruta, objetos):
    """Nombre exacto, designación (12P, C/2025..., 3I/ATLAS), código o *."""
    a=cargar_cometas(ruta)
    entradas=[s.strip() for s in objetos.split(",") if s.strip()] if isinstance(objetos,str) else list(objetos)
    if not entradas:
        raise ValueError("Indique al menos un cometa")
    nombres=np.char.strip(a["designacion"].astype(str))
    codigos=np.char.strip(a["codigo"].astype(str))
    jpl=a.dtype==DTYPE_COMETAS_JPL
    aliases=np.char.lower(a["alias"].astype(str)) if jpl else None
    pdes=np.char.lower(a["pdes"].astype(str)) if jpl else None
    if entradas==["*"]:
        ids=np.arange(len(a))
    else:
        ids=[]
        for s in entradas:
            s=str(s).strip()
            # El código compacto puede distinguir fragmentos por mayúsculas.
            m=codigos==s
            if not m.any():
                # Se admite el identificador antes del paréntesis y el
                # prefijo antes de / en los periódicos, sin resolver alias vagos.
                buscado=s.casefold()
                normalizados=[n.casefold() for n in nombres]
                m=np.array([n==buscado or n.split(" (",1)[0]==buscado or
                            ("/" in n and n.split("/",1)[0]==buscado) or
                            ("/" in n and n.split("/",1)[1]==buscado) or
                            (n.endswith(")") and n.rsplit("(",1)[-1][:-1]==buscado)
                            for n in normalizados])
                if jpl:
                    m |= (pdes==buscado) | (aliases==buscado)
                    if "/" in buscado or buscado.endswith("i"):
                        m |= np.array([bool(n) and n.split("/",1)[0]==buscado for n in aliases])
            candidatos=np.flatnonzero(m)
            if len(candidatos)!=1:
                raise ValueError(f"Cometa {s!r} ausente o ambiguo; indique la designación completa")
            ids.append(int(candidatos[0]))
    def texto(x): return x.decode("ascii").strip()
    def elemento(r):
        estado=texto(r["modelo_ng"]) if jpl else ""
        m=Marsden(**{k:float(r[k]) for k in CAMPOS_MARSDEN}) if estado=="verificado" else None
        return ElementosCometa(texto(r["designacion"]),float(r["epoca"]),float(r["tp"]),
            *(float(r[k]) for k in ("q","e","peri","node","incli","H","G")),
            texto(r["codigo"]),texto(r["tipo"]),texto(r["referencia"]),bool(r["epoca_explicita"]),
            marsden=m,escala=texto(r["escala"]) if jpl else "tt",fuente="JPL" if jpl else "MPC",
            modelo_ng=estado)
    return tuple(elemento(r) for r in a[ids])


def avisos_modelos_cometas(elementos):
    pendientes=[e.nombre for e in elementos if e.modelo_ng=="pendiente"]
    if not pendientes:
        return ()
    muestra=", ".join(pendientes[:5])+("…" if len(pendientes)>5 else "")
    return (f"{len(pendientes)} cometa(s) con ley de actividad sin verificar: {muestra}. "
            "Se usó sólo gravedad; actualice el catálogo JPL en Configuración.",)


def actualizar_cometas(directorio=DATOS, *, origen=None, progreso=None):
    """Descarga/valida el original y prepara el NPY sin cambiar la época."""
    directorio=Path(directorio);directorio.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".cometas-",dir=directorio) as tmp:
        original=Path(tmp)/"CometEls.txt"
        if progreso: progreso("Obteniendo CometEls del MPC…",0,0)
        if origen is None:
            with urlopen(Request(URL_COMETAS,headers={"User-Agent":"orbit_calc/3.0"}),timeout=60) as r:
                b=r.read(16*1024*1024+1)
                if not b or len(b)>16*1024*1024:
                    raise OSError("Tamaño inesperado del catálogo cometario")
                total=r.headers.get("Content-Length")
                if total and len(b)!=int(total):
                    raise OSError("Descarga incompleta de CometEls")
        else:
            b=Path(origen).read_bytes()
        original.write_bytes(b)
        if progreso: progreso("Validando elementos cometarios…",0,0)
        a=leer_cometels(original)
        preparado=Path(tmp)/"cometas.npy";np.save(preparado,a,allow_pickle=False)
        os.replace(original,directorio/"CometEls.txt")
        os.replace(preparado,directorio/"cometas.npy")
    return directorio/"cometas.npy",len(a)
