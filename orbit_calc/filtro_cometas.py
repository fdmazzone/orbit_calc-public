"""Cribado cometario por cónicas sin perturbaciones; refinamiento en Efemérides."""
from time import perf_counter
import csv
import warnings
import numpy as np
from astropy.time import Time
from .cometas import cargar_cometas, cometa2vector, magnitud_cometa, DTYPE_COMETAS, DTYPE_COMETAS_JPL
from .filtro import (_Cielo, _validar, ResultadoFiltro, CAMPOS_CIELO, CAMPOS_GEOMETRIA,
                     FiltroCancelado, JPL, Observatorio, _ECL_EQ, C_UA_DIA, valor_texto)

DTYPE = np.dtype(DTYPE_COMETAS.descr + [(k,"f8") for k in (*CAMPOS_CIELO,*CAMPOS_GEOMETRIA)])


class _CieloCometas(_Cielo):
    def relativo(self,r,indice):
        escala="tdb" if "escala" in r.dtype.names else "tt"
        tp=Time(r["tp"],format="jd",scale=escala).tdb
        t=self.t[indice]
        dt=(t.jd1-tp.jd1)+(t.jd2-tp.jd2)
        demora=np.zeros(len(r))
        for _ in range(4):
            helio,_=cometa2vector(dt-demora,r["q"],r["e"],r["peri"],r["node"],r["incli"],
                                  mu=self.jpl.gm[0])
            helio=helio @ _ECL_EQ.T
            sol=self.jpl.posicion_cuerpo(self.ind_sol,t.jd1,t.jd2-demora)
            rel=sol+helio-self.receptor[indice]
            demora=np.linalg.norm(rel,axis=-1)/C_UA_DIA
        return rel,helio

    def aplicar(self,r,c):
        if c.sol_alt_max is not None and self.alt_sol>c.sol_alt_max:
            return r[:0],0
        if not len(r):
            return r,0
        rel,helio=self.relativo(r,0)
        mag=magnitud_cometa(r["H"],r["G"],np.linalg.norm(rel,axis=-1),np.linalg.norm(helio,axis=-1))
        return self.aplicar_geometria(r,c,rel,helio,mag),0


class ResultadoFiltroCometas(ResultadoFiltro):
    def campos_tabla(self):
        return ["designacion","tipo",*(CAMPOS_CIELO if self.solicitud.cielo else ("q","e","incli"))]

    def columna(self,k):
        return np.concatenate([b[k] for b in self.bloques]) if self.bloques else np.empty(0,dtype=DTYPE[k])

    def exportar_csv(self,ruta,indices=None):
        self._proteger_origen(ruta)
        s=self.solicitud
        campos=[*(k for k in self.bloques[0].dtype.names if k not in (*CAMPOS_CIELO,*CAMPOS_GEOMETRIA)),*(CAMPOS_CIELO if s.cielo else ())]
        with open(ruta,"w",encoding="utf-8",newline="") as f:
            w=csv.writer(f)
            w.writerow(["fecha_utc","observatorio","modelo",*("magnitud_m1" if k=="magnitud" else k for k in campos)])
            sitio=str(s.coordenadas) if s.coordenadas else s.sitio or "500"
            for b in self.lotes(indices):
                w.writerows([s.fecha_utc,sitio,"conicas+DE440" if s.cielo else "catalogo",
                             *[valor_texto(row[k],csv=True) for k in campos]] for row in b)


def calcular_filtro_cometas(s,*,progreso=None,cancelar=None):
    _validar(s)
    inicio=perf_counter()
    a=cargar_cometas(s.catalogo)
    if s.tipo_cometa not in ("","P","C","D","A","I","X"):
        raise ValueError("Clase cometaria desconocida")
    b=a[a["tipo"]==s.tipo_cometa.encode()] if s.tipo_cometa else a
    dtype=np.dtype(a.dtype.descr+[(k,"f8") for k in (*CAMPOS_CIELO,*CAMPOS_GEOMETRIA)])
    r=np.empty(len(b),dtype=dtype)
    for k in a.dtype.names: r[k]=b[k]
    for k in (*CAMPOS_CIELO,*CAMPOS_GEOMETRIA): r[k]=np.nan
    total,pre=len(a),len(r)
    if cancelar and cancelar(): raise FiltroCancelado()
    if progreso: progreso(total,pre,0)
    c=s.cielo; ar_sol=0.; invalidos=0
    with warnings.catch_warnings(record=True) as avisos:
        if c:
            obs=Observatorio.desde_coordenadas(*s.coordenadas) if s.coordenadas is not None else (
                Observatorio.desde_mpc(s.sitio) if s.sitio.strip() not in ("","500") else None)
            if obs is None and (c.altura_min is not None or c.sol_alt_max is not None):
                raise ValueError("Para filtrar alturas se requiere un observatorio terrestre")
            t=Time(s.fecha_utc,scale="utc")
            with JPL(s.kernel) as jpl:
                cielo=_CieloCometas(t,jpl,obs)
                r,invalidos=cielo.aplicar(r,c)
                ar_sol=cielo.ar_sol
    if cancelar and cancelar(): raise FiltroCancelado()
    if progreso: progreso(total,pre,len(r))
    return ResultadoFiltroCometas(s,[r],total,pre,invalidos,perf_counter()-inicio,
        tuple(dict.fromkeys(str(w.message) for w in avisos)),ar_sol)
