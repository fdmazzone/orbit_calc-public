"""Clones orbitales correlacionados de una solución publicada por MPC o JPL.

Se conserva época, estado nominal, marco, matriz y JSON originales. No
se usa MPCORB como centro de una covarianza procedente de otra solución.
La normal multivariada es una aproximación local, no un ajuste astrométrico.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
import os
import tempfile
from decimal import Decimal
from pathlib import Path
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

import numpy as np
from astropy.time import Time
from .efemerides_jpl import _ECL_EQ
from .jpl import GM_DE440
from .kepler import kepler2vector

from orbit_calc_rutas import DATOS
CACHE_JPL = DATOS / "covarianzas_jpl"

URL_MPC = "https://data.minorplanetcenter.net/api/get-orb"
URL_JPL = "https://ssd-api.jpl.nasa.gov/sbdb.api"
CARTESIANOS = ("x","y","z","vx","vy","vz")
COMETARIOS = ("e","q","tp","node","peri","i")
AVISO_GAUSSIANA = ("Clones de una normal multivariada local. No equivale a reajustar observaciones "
                   "ni a una región de probabilidad calibrada para arcos muy cortos.")
AVISO_MODELO = ("La propagación usa el modelo gravitatorio de orbit_calc; puede diferir del modelo "
                "del ajuste publicado (p. ej. perturbadores menores).")


def _numero(x):
    return float(x) if x is not None else np.nan


def factor_covarianza(cov):
    """L con LLᵀ≈C. Diagonalización de la correlación, no de unidades mixtas.

    Admite covarianza semidefinida y varianzas nulas, pero no una matriz
    materialmente indefinida. Sólo corrige redondeo de autovalores negativos.
    """
    c = np.asarray(cov,dtype=float)
    if c.shape != (6,6) or not np.isfinite(c).all() or np.any(np.diag(c)<0):
        raise ValueError("Covarianza orbital 6×6 incompleta o inválida")
    sig = np.sqrt(np.diag(c))
    nulos = sig==0
    if np.any(c[nulos,:]!=0) or np.any(c[:,nulos]!=0):
        raise ValueError("Covarianza incompatible con varianza nula")
    escala = np.where(nulos,1.,sig)
    cor = c/escala[:,None]/escala[None,:]
    if not np.allclose(cor,cor.T,rtol=1e-10,atol=1e-12):
        raise ValueError("La covarianza no es simétrica")
    val,vec = np.linalg.eigh((cor+cor.T)/2)
    if val.min() < -1e-10*max(1.,val.max()):
        raise ValueError("Covarianza no semidefinida positiva; no se generarán clones artificiales")
    return escala[:,None]*vec*np.sqrt(np.maximum(val,0))[None,:]


@dataclass(frozen=True)
class SolucionCovarianza:
    fuente: str
    objeto: str
    identificador: str
    epoca: Time
    coordenadas: str  # CAR o COM; eclípticas heliocéntricas de la fuente
    etiquetas: tuple
    unidades: tuple
    centro: np.ndarray
    covarianza: np.ndarray
    H: float
    G: float
    rotacion: np.ndarray
    datos_origen: dict
    avisos: tuple = ()
    procedencia: str = ""
    consulta_utc: str = ""

    def __post_init__(self):
        if not self.epoca.isscalar or not np.isfinite(self.epoca.jd):
            raise ValueError("Época orbital inválida")
        if np.shape(self.centro)!=(6,) or not np.isfinite(self.centro).all():
            raise ValueError("Estado nominal incompleto")
        R=np.asarray(self.rotacion)
        if R.shape!=(3,3) or not np.isfinite(R).all() or not np.allclose(R.T@R,np.eye(3),atol=1e-12) or np.linalg.det(R)<0:
            raise ValueError("Rotación de marco de referencia inválida")
        factor_covarianza(self.covarianza)


def _fotometria(H,G):
    H,G = _numero(H),_numero(G)
    return (H if np.isfinite(H) and H<99.99 else np.nan,
            G if np.isfinite(G) and G!=6.66 else np.nan)


def _parsear_mpc(datos):
    if isinstance(datos,list):
        if len(datos)==2 and isinstance(datos[1],int) and datos[1]==200:
            datos=datos[:1]
        if len(datos)!=1 or not isinstance(datos[0],dict):
            raise ValueError("El MPC no devolvió una solución única")
        datos = datos[0]
    if "mpc_orb" in datos:
        elems = datos["mpc_orb"]
        if not isinstance(elems,list) or len(elems)!=1:
            raise ValueError("El MPC no devolvió una órbita única")
        d = elems[0]
    else:
        d = datos  # archivo JSON mpc_orb descargado desde MPC Explorer
    car = d.get("CAR")
    if not car or not car.get("covariance"):
        raise ValueError("MPC: no hay covarianza cartesiana para este objeto")
    etiquetas = tuple(car["coefficient_names"])
    if len(set(etiquetas))!=len(etiquetas) or not set(CARTESIANOS)<=set(etiquetas):
        raise ValueError("MPC: coeficientes cartesianos no reconocidos")
    indices = [etiquetas.index(k) for k in CARTESIANOS]
    centro = np.asarray(car["coefficient_values"],dtype=float)[indices]
    cov = car["covariance"]
    # mpc_orb: parte triangular superior, cov00, cov01, ...; faltantes no
    # se sustituyen por cero. Los parámetros adicionales no se propagan.
    C = np.array([[_numero(cov.get(f"cov{min(i,j)}{max(i,j)}")) for j in indices]
                  for i in indices])
    ed,sd = d["epoch_data"],d["system_data"]
    escala = {"TDT":"tt","TT":"tt","TDB":"tdb"}.get(str(ed["timesystem"]).upper())
    formato = str(ed["timeform"]).lower()
    if escala is None or formato not in ("jd","mjd"):
        raise ValueError(f"MPC: escala/formato de época no reconocido ({ed})")
    t0 = Time(float(ed["epoch"]),format=formato,scale=escala)
    if str(sd["refframe"]).upper() not in ("ICRF","J2000"):
        raise ValueError(f"MPC: marco no admitido: {sd['refframe']}")
    sistema = str(sd["refsys"]).lower()
    if sistema=="ecliptic":
        eps = np.deg2rad(float(sd["EclipticObliquityArcseconds"])/3600)
        rot = np.array([[1,0,0],[0,np.cos(eps),-np.sin(eps)],[0,np.sin(eps),np.cos(eps)]])
    elif sistema=="equatorial":
        rot = np.eye(3)
    else:
        raise ValueError(f"MPC: sistema no admitido: {sistema}")
    des = d.get("designation_data",{})
    designacion = des.get("permid") or des.get("unpacked_primary_provisional_designation") or des.get("orbfit_name")
    if not designacion:
        raise ValueError("MPC: respuesta sin designación")
    nombre = " ".join(dict.fromkeys(str(x) for x in (designacion,des.get("name")) if x and x!="\\N"))
    sw = d.get("software_data",{})
    identificador = str(sw.get("fitting_datetime") or sw.get("mpcorb_creation_datetime") or "sin identificador")
    mag = d.get("magnitude_data",{})
    H,G = _fotometria(mag.get("H"),mag.get("G")) if mag.get("photometric_model","HG")=="HG" else (np.nan,np.nan)
    avisos=[AVISO_GAUSSIANA,AVISO_MODELO]
    if len(etiquetas)>6 or d.get("non_grav_booleans",{}).get("non_gravs") or (d.get("orbit_fit_statistics",{}).get("numparams") or 6)>6:
        avisos.append("MPC: parámetros adicionales/no gravitatorios del ajuste no propagados; se usa la covarianza marginal orbital 6×6.")
    return SolucionCovarianza("MPC",nombre,identificador,t0,"CAR",CARTESIANOS,
                              ("UA",)*3+("UA/d",)*3,centro,C,H,G,rot,d,tuple(avisos))


def _parsear_jpl(d):
    if not isinstance(d,dict) or not d.get("object") or not d.get("orbit"):
        raise ValueError("JPL: no se identificó un único objeto: "+str(d.get("message","") if isinstance(d,dict) else ""))
    o = d["orbit"]
    cov = o.get("covariance")
    if not cov:
        raise ValueError("JPL: no hay covarianza para este objeto")
    if o.get("equinox","J2000")!="J2000":
        raise ValueError("JPL: se requiere equinoccio J2000")
    aliases = {"om":"node","w":"peri"}
    etiquetas = tuple(aliases.get(k,k) for k in cov["labels"])
    if len(set(etiquetas))!=len(etiquetas) or not set(COMETARIOS)<=set(etiquetas):
        raise ValueError("JPL: parámetros de covarianza no reconocidos")
    ids = [etiquetas.index(k) for k in COMETARIOS]
    C = np.asarray(cov["data"],dtype=float)
    if C.shape!=(len(etiquetas),len(etiquetas)):
        raise ValueError("JPL: se requiere cov=mat")
    C = C[np.ix_(ids,ids)]
    # Ésta es la época de la covarianza; no la del MPCORB ni necesariamente
    # la que aparece en orbit.epoch. Los seis elementos han de corresponder.
    epoch = Decimal(str(cov["epoch"]))
    elementos = cov.get("elements")
    if not elementos:
        if Decimal(str(o["epoch"]))!=epoch:
            raise ValueError("JPL: faltan los elementos nominales a la época de covarianza")
        elementos = o["elements"]
    el = {aliases.get(x["name"],x["name"]):x["value"] for x in elementos}
    centro = np.array([float(el[k]) if k!="tp" else float(Decimal(str(el[k]))-epoch)
                      for k in COMETARIOS])
    # tp se almacena relativo a la época fija para preservar perturbaciones pequeñas.
    mag = {m["name"]:m.get("value") for m in (d.get("phys_par") or [])}
    H,G = _fotometria(mag.get("H"),mag.get("G"))
    obj = d["object"]
    nombre = obj.get("shortname") or obj.get("fullname") or obj.get("des")
    if not nombre:
        raise ValueError("JPL: respuesta sin designación")
    avisos=[AVISO_GAUSSIANA,AVISO_MODELO]
    if len(etiquetas)>6 or o.get("model_pars"):
        avisos.append("JPL: parámetros dinámicos adicionales del ajuste no propagados; se usa la covarianza marginal orbital 6×6.")
    return SolucionCovarianza("JPL",str(nombre),str(o.get("orbit_id",obj.get("orbit_id","sin identificador"))),
                              Time(float(epoch),format="jd",scale="tdb"),"COM",
                              ("e","q","tp_rel_d","node","peri","i"),("1","UA","d","deg","deg","deg"),
                              centro,C,H,G,_ECL_EQ.copy(),d,tuple(avisos))


def interpretar_covarianza(datos, fuente):
    """Interpretar una respuesta JSON real o guardada; no consulta Internet."""
    try:
        if fuente.upper()=="MPC":
            return _parsear_mpc(datos)
        if fuente.upper()=="JPL":
            return _parsear_jpl(datos)
    except (KeyError,TypeError,IndexError,ArithmeticError) as exc:
        raise ValueError(f"{fuente}: respuesta de órbita/covarianza incompleta: {exc}") from exc
    raise ValueError("Fuente desconocida; use MPC o JPL")


def _guardar_json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=ruta.parent, delete=False) as f:
            temporal = Path(f.name)
            json.dump(datos, f, ensure_ascii=False, allow_nan=False)
        os.replace(temporal, ruta)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def consultar_covarianza(objeto, fuente="MPC", *, timeout=35, archivo=None,
                         cache=CACHE_JPL, actualizar=False):
    """Read or request a complete matching solution; JPL caches verified JSON.

    A refresh never replaces the previous valid result with a failed response.
    Explicit JSON input remains available for reproducible CLI experiments.
    """
    fuente = fuente.upper()
    if archivo is not None:
        sol = interpretar_covarianza(json.loads(Path(archivo).read_text(encoding="utf-8")),fuente)
        return replace(sol, procedencia="archivo")
    objeto = " ".join(objeto.split())
    if not objeto or objeto=="*" or "," in objeto:
        raise ValueError("Indique un único asteroide por nombre, número o designación")
    ruta = None
    if fuente=="JPL" and cache is not None:
        clave = sha256(objeto.encode("utf-8")).hexdigest()
        ruta = Path(cache) / (clave + ".json")
        if not actualizar and ruta.is_file():
            try:
                registro = json.loads(ruta.read_text(encoding="utf-8"))
                if registro["objeto"] != objeto:
                    raise ValueError("Objeto de caché incorrecto")
                sol = interpretar_covarianza(registro["datos"], "JPL")
                if sol.identificador != registro["solucion"]:
                    raise ValueError("Identificador de caché incorrecto")
                fecha = registro["consulta_utc"]
                datetime.fromisoformat(fecha)
                return replace(sol, procedencia="cache", consulta_utc=fecha)
            except (OSError,ValueError,KeyError,TypeError):
                pass  # Corrupted cache: request a new valid response.
    if fuente=="MPC":
        req = Request(URL_MPC,data=json.dumps({"desig":objeto}).encode(),method="GET",
                      headers={"Content-Type":"application/json","Accept":"application/json"})
    elif fuente=="JPL":
        req = Request(URL_JPL+"?"+urlencode({"sstr":objeto,"cov":"mat","full-prec":"true","phys-par":"true"}),
                      headers={"Accept":"application/json"})
    else:
        raise ValueError("Fuente desconocida; use MPC o JPL")
    try:
        with urlopen(req,timeout=timeout) as r:
            datos=json.load(r)
    except (HTTPError,URLError,TimeoutError,OSError,json.JSONDecodeError) as exc:
        raise RuntimeError(f"No se pudo consultar {fuente}: {exc}. Compruebe Internet. "
                           "Si hay una solución guardada, desmarque la actualización para reutilizarla.") from exc
    sol = interpretar_covarianza(datos,fuente)
    fecha = datetime.now(timezone.utc).isoformat(timespec="seconds")
    sol = replace(sol, procedencia="internet", consulta_utc=fecha)
    if ruta is not None:
        registro = dict(objeto=objeto, solucion=sol.identificador,
                        consulta_utc=fecha, datos=datos)
        # Preserve each complete orbital solution as well as the latest alias.
        huella = sha256(json.dumps(datos, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        try:
            archivada = ruta.parent / "soluciones" / (ruta.stem + "-" + huella + ".json")
            _guardar_json(archivada, datos)
            _guardar_json(ruta, registro)
        except (OSError, ValueError):
            sol = replace(sol, avisos=sol.avisos+("No se pudo guardar la solución JPL en la caché local.",))
    return sol


@dataclass(frozen=True)
class GrupoClones:
    solucion: SolucionCovarianza
    parametros: np.ndarray  # fila 0 nominal; resto muestras correlacionadas
    estados_helio: np.ndarray  # ICRF ecuatorial, UA, UA/d
    nombres: tuple
    semilla: int
    # No asignar peso al nominal: no es una muestra de la normal.
    @property
    def cantidad(self):
        return len(self.nombres)-1

    def exportar_npz(self,ruta):
        s=self.solucion
        pesos=np.r_[0.,np.full(self.cantidad,1/self.cantidad)]
        with open(ruta,"wb") as f:
            np.savez_compressed(f, fuente=s.fuente, objeto=s.objeto, solucion=s.identificador,
                fecha_jd1=s.epoca.jd1,fecha_jd2=s.epoca.jd2,escala=s.epoca.scale,
                coordenadas=s.coordenadas,etiquetas=s.etiquetas,unidades=s.unidades,
                centro=s.centro,covarianza=s.covarianza, parametros=self.parametros,
                estados_helio=self.estados_helio,marco_estados="Heliocéntrico ecuatorial ICRF",
                unidades_estados=("UA",)*3+("UA/d",)*3, H=s.H,G=s.G,
                pesos=pesos, nombres=self.nombres, semilla=self.semilla,
                avisos=s.avisos,json_origen=json.dumps(s.datos_origen,ensure_ascii=False))


def estados_desde_parametros(solucion,x):
    """Convierte filas de parámetros nativos a estados heliocéntricos ICRF."""
    x=np.asarray(x,dtype=float)
    if x.ndim!=2 or x.shape[1]!=6 or not np.isfinite(x).all():
        raise ValueError("Se requieren filas de seis parámetros orbitales finitos")
    if solucion.coordenadas=="CAR":
        r,v=x[:,:3],x[:,3:]
    elif solucion.coordenadas=="COM":
        e,q,tp,node,peri,i=x.T
        malos=(e<0)|(e>=1)|(q<=0)
        if np.any(malos):
            raise ValueError(f"JPL: {np.count_nonzero(malos)} muestras no admiten una órbita elíptica. "
                             "No se descartan; use variantes de Find_Orb para esta incertidumbre.")
        a=q/(1-e)
        # JPL/SBDB: tp y época son TDB; n deriva del GM solar del modelo.
        n=np.rad2deg(np.sqrt(GM_DE440[0]/a**3))
        r,v=kepler2vector(-n*tp,peri,node,i,e,n,a)
    else:
        raise ValueError("Representación orbital desconocida")
    estados=np.concatenate((r@solucion.rotacion.T,v@solucion.rotacion.T),axis=1)
    if not np.isfinite(estados).all() or np.any(np.linalg.norm(estados[:,:3],axis=1)==0):
        raise ValueError("Muestreo produjo estados no físicos/no finitos")
    return estados


def generar_clones(solucion,cantidad=1000,semilla=1):
    """Muestreo normal correlacionado, sin rechazar/reemplazar clones silenciosamente."""
    if int(cantidad)!=cantidad or not 1<=cantidad<=100000:
        raise ValueError("Número de clones entre 1 y 100000")
    cantidad=int(cantidad)
    if int(semilla)!=semilla or semilla<0:
        raise ValueError("Semilla entera no negativa")
    L=factor_covarianza(solucion.covarianza)
    azar=np.random.default_rng(int(semilla)).standard_normal((cantidad,6))
    x=np.concatenate((solucion.centro[None,:],solucion.centro+azar@L.T),axis=0)
    estados=estados_desde_parametros(solucion,x)
    nombres=(f"{solucion.objeto} (nominal)",)+tuple(f"{solucion.objeto} [clon {i:05d}]" for i in range(1,cantidad+1))
    return GrupoClones(solucion,x,estados,nombres,int(semilla))


def opciones_estados(grupo):
    """Argumentos para calcular_efemerides_jpl o calcular_tabla_observacional."""
    return dict(estados_helio=grupo.estados_helio,epoca_estados=grupo.solucion.epoca,
                nombres_estados=grupo.nombres)


def offsets_cielo(ar,de):
    """Offsets en arcmin en coordenadas esféricas giradas respecto al nominal.
    AR en horas, DE en grados, primera fila/elemento: nominal.
    No se confunden horas de AR con ángulo sobre el cielo; sirve en el cruce de 0 h.
    """
    a,d=np.deg2rad(np.asarray(ar)*15),np.deg2rad(de)
    delta=(a-a[0]+np.pi)%(2*np.pi)-np.pi
    este=np.cos(d)*np.sin(delta)
    norte=np.sin(d)*np.cos(d[0])-np.cos(d)*np.sin(d[0])*np.cos(delta)
    centro=np.sin(d)*np.sin(d[0])+np.cos(d)*np.cos(d[0])*np.cos(delta)
    x=np.rad2deg(np.arctan2(este,centro))*60
    y=np.rad2deg(np.arctan2(norte,np.hypot(centro,este)))*60
    return x,y
