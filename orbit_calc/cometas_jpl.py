"""Actualización explícita y preparación del catálogo local JPL SBDB.

No se mezclan parámetros de diferentes soluciones orbitales. Las
efemérides y el filtrado emplean el NPY autocontenido, sin consultas.
"""
from dataclasses import replace
from pathlib import Path
from hashlib import sha256
import json
import os
import re
import time
import tempfile
from urllib.parse import urlencode
from urllib.request import Request,urlopen
import numpy as np
from .cometas import ElementosCometa,DATOS,DTYPE_COMETAS_JPL,CATALOGO_COMETAS
from .marsden import Marsden,CAMPOS_MARSDEN

URL="https://ssd-api.jpl.nasa.gov/sbdb.api"
CACHE=DATOS/"cometas_jpl"
VIGENCIA=86400


def designacion_jpl(e):
    nombre=e.nombre.split(" (",1)[0].strip()
    primero=nombre.split("/",1)[0]
    return primero if re.fullmatch(r"\d+[PDI](?:-[A-Za-z]+)?",primero) else nombre


def desde_sbdb(d,original):
    """Convierte una respuesta SBDB completa, conservando TT/TDB por objeto."""
    obj=d.get("object",{});orb=d.get("orbit",{})
    if obj.get("kind") not in ("cn","cu") or not orb.get("orbit_id"):
        raise ValueError("JPL no devolvió una solución cometaria única")
    if orb.get("source") not in (None,"ORB","JPL"):
        raise ValueError("La solución de JPL no corresponde a su fichero orbital")
    if orb.get("equinox") not in (None,"J2000"):
        raise ValueError("Marco orbital distinto de J2000")
    el={x["name"]:x["value"] for x in orb["elements"]}
    modelo={x["name"]:x for x in orb.get("model_pars",[])}
    otros=[k for k in modelo if k not in CAMPOS_MARSDEN and
           float(modelo[k].get("value") or 0)!=0]
    if otros:
        raise ValueError("Modelo no gravitatorio JPL no implementado: "+", ".join(otros))
    for k in ("A1","A2","A3"):
        if k in modelo and modelo[k].get("units")!="au/d^2":
            raise ValueError("Unidad de aceleración JPL no reconocida")
    m=Marsden(**{k:float(modelo[k]["value"]) for k in CAMPOS_MARSDEN
                 if k in modelo and modelo[k]["value"] is not None})
    q,e,tp,ep,peri,node,i=(float(x) for x in (el["q"],el["e"],el["tp"],orb["epoch"],el["w"],el["om"],el["i"]))
    if not np.isfinite([q,e,tp,ep,peri,node,i]).all() or q<=0 or e<0 or not 0<=i<=180:
        raise ValueError("Elementos JPL no válidos")
    # Conservamos el nombre, código y magnitud total de la selección MPC.
    # La fotometría no altera los elementos ni los parámetros dinámicos.
    return replace(original,epoca=ep,tp=tp,q=q,e=e,peri=peri,node=node,incli=i,
                   epoca_explicita=True,escala="tdb",marsden=m,
                   fuente="JPL",referencia="JPL SBDB "+str(orb["orbit_id"]))


def _ruta_cache(nombre,cache):
    return Path(cache)/(sha256(nombre.encode("utf-8")).hexdigest()+".json")


def resolver_cometas_jpl(elementos,*,cache=CACHE,solo_cache=True):
    """Compatibilidad con los experimentos anteriores: consulta exclusivamente local.

    La aplicación normal no usa esta función. El único acceso a red para
    órbitas cometarias se realiza durante actualizar_catalogo_cometas_jpl.
    """
    if not solo_cache:
        raise ValueError("Actualice el catálogo JPL explícitamente antes de calcular efemérides")
    resultado=[]; avisos=[]
    for e in elementos:
        nombre=designacion_jpl(e)
        try:
            x=json.loads(_ruta_cache(nombre,cache).read_text(encoding="utf-8"))
            if x["consulta"]!=nombre: raise ValueError("Consulta distinta")
            nuevo=desde_sbdb(x["datos"],e)
            resultado.append(nuevo)
            edad=max(0.,time.time()-float(x["descargado_unix"]))
            if edad>=VIGENCIA:
                avisos.append(f"{nombre}: solución histórica en caché de hace {edad/86400:.1f} días.")
        except (OSError,ValueError,KeyError,TypeError):
            resultado.append(e)
            avisos.append(f"{nombre}: sin solución JPL en caché; se usó MPC sin desgasificación.")
    return tuple(resultado),tuple(avisos)


# La única entrada de red de la aplicación para órbitas cometarias JPL es
# este actualizador explícito. El catálogo preparado es autocontenido.

URL_CATALOGO="https://ssd-api.jpl.nasa.gov/sbdb_query.api"
CAMPOS_CATALOGO=("spkid","pdes","full_name","orbit_id","epoch","e","q","tp","i","om","w",
                 "A1","A2","A3","DT","M1","K1","first_obs","last_obs")
# Designaciones interestelares alternativas que SBDB publica como cometas.
_ALIAS={"C/2019 Q4":"2I/Borisov","C/2025 N1":"3I/ATLAS"}


def preparar_catalogo_jpl(d):
    """Respuesta SBDB Query -> NPY completo; sin ninguna consulta de red."""
    campos=d["fields"]; datos=d["data"]
    if set(CAMPOS_CATALOGO)-set(campos) or len(datos)!=int(d["count"]) or not datos:
        raise ValueError("Catálogo JPL incompleto o con estructura inesperada")
    a=np.zeros(len(datos),dtype=DTYPE_COMETAS_JPL)
    for k in CAMPOS_MARSDEN: a[k]=np.nan
    for i,fila in enumerate(datos):
        x=dict(zip(campos,fila)); r=a[i]
        nombre=x["full_name"].strip(); pdes=x["pdes"].strip()
        clase=nombre.split("/",1)[0][-1:]
        if clase not in "PCDXAI":
            raise ValueError(f"Clase cometaria no reconocida: {nombre}")
        for k,v in (("codigo",str(x["spkid"])),("designacion",nombre),("pdes",pdes),
                    ("alias",_ALIAS.get(nombre.split(" (",1)[0],"")),("tipo","I" if nombre.split(" (",1)[0] in _ALIAS else clase),
                    ("referencia",x["orbit_id"]),("escala","tdb"),("fuente","JPL"),
                    ("primera_obs",x["first_obs"] or ""),("ultima_obs",x["last_obs"] or "")):
            if len(v.encode("ascii"))>a.dtype[k].itemsize:
                raise ValueError(f"Campo cometario demasiado largo: {k}: {v}")
            r[k]=v
        r["epoca_explicita"]=True
        for destino,origen in (("epoca","epoch"),("tp","tp"),("q","q"),("e","e"),("peri","w"),
                              ("node","om"),("incli","i")):
            r[destino]=float(x[origen])
        r["H"]=float(x["M1"]) if x["M1"] is not None else np.nan
        # Convención común del programa: m1=H+5log(delta)+2.5Glog(r).
        r["G"]=float(x["K1"])/2.5 if x["K1"] is not None else np.nan
        for k in ("A1","A2","A3","DT"): r[k]=float(x[k] or 0)
        r["modelo_ng"]="pendiente" if any(r[k]!=0 for k in ("A1","A2","A3")) else "sin_ng"
    if (len(np.unique(a["codigo"]))!=len(a) or np.any(a["q"]<=0) or np.any(a["e"]<0)
            or np.any((a["incli"]<0)|(a["incli"]>180))
            or not all(np.isfinite(a[k]).all() for k in ("epoca","tp","q","e","peri","node","incli","A1","A2","A3","DT"))):
        raise ValueError("Catálogo cometario JPL contiene elementos inválidos")
    return a


def _modelo_coincidente(r,d):
    """Sólo acepta la ley del mismo SPK-ID, solución, época y elementos."""
    obj=d["object"]; orb=d["orbit"]
    ref=r["referencia"].decode()
    if ref!="JPL "+str(orb["orbit_id"]) or str(obj["spkid"])!=r["codigo"].decode():
        raise ValueError("La solución detallada no coincide con la del catálogo")
    base=ElementosCometa(r["designacion"].decode(),float(r["epoca"]),float(r["tp"]),
                        *(float(r[k]) for k in ("q","e","peri","node","incli")))
    e=desde_sbdb(d,base)
    if not np.allclose([getattr(e,k) for k in ("epoca","tp","q","e","peri","node","incli")],
                       [r[k] for k in ("epoca","tp","q","e","peri","node","incli")],rtol=2e-14,atol=1e-11):
        raise ValueError("Elementos detallados distintos de los descargados")
    if not np.allclose([getattr(e.marsden,k) for k in ("A1","A2","A3","DT")],
                       [r[k] for k in ("A1","A2","A3","DT")],rtol=2e-13,atol=0):
        raise ValueError("Coeficientes detallados distintos de los descargados")
    return e.marsden


def _guardar_json(ruta,d):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=ruta.parent,delete=False) as f:
        p=Path(f.name)
        json.dump(d,f)
    try: os.replace(p,ruta)
    finally: p.unlink(missing_ok=True)


def actualizar_catalogo_cometas_jpl(directorio=DATOS,*,origen=None,solo_elementos=False,progreso=None,cancelar=None):
    """Actualización explícita; descargue las leyes una por una, reutilizables.

    'solo_elementos' permite una descarga rápida o importar sin red. Una
    ley no verificada queda pendiente, nunca se sustituye por una inventada.
    Los errores no destruyen los datos válidos obtenidos previamente.
    """
    directorio=Path(directorio); directorio.mkdir(parents=True,exist_ok=True)
    cache=directorio/"cometas_jpl"; cache.mkdir(exist_ok=True)
    if progreso: progreso("Obteniendo catálogo cometario JPL SBDB…",0,0)
    if origen is None:
        url=URL_CATALOGO+"?"+urlencode({"sb-kind":"c","full-prec":"true","fields":",".join(CAMPOS_CATALOGO)})
        with urlopen(Request(url,headers={"User-Agent":"orbit_calc/3.0"}),timeout=60) as respuesta:
            d=json.load(respuesta)
    else:
        d=json.loads(Path(origen).read_text(encoding="utf-8"))
    a=preparar_catalogo_jpl(d)
    ruta=directorio/CATALOGO_COMETAS.name
    # Reutilizar respuestas individuales ya guardadas (incluidas las del
    # programa anterior). Una respuesta obsoleta no se mezcla con otra órbita.
    almacenados={}
    for p in cache.glob("*.json"):
        try:
            x=json.loads(p.read_text(encoding="utf-8"))
            detalle=x.get("datos",x)
            obj=detalle["object"]; orb=detalle["orbit"]
            almacenados[(str(obj["spkid"]),"JPL "+str(orb["orbit_id"]))]=detalle
        except (OSError,ValueError,KeyError,TypeError): continue
    activos=np.flatnonzero(a["modelo_ng"]==b"pendiente")
    # Priorizar los cometas observados recientemente y no cargar la API en
    # paralelo. Las soluciones históricas ajenas a JPL se dejan pendientes.
    activos=activos[np.argsort(a["ultima_obs"][activos])[::-1]]
    fallos=0
    for n,i in enumerate(activos,1):
        if cancelar and cancelar(): solo_elementos=True
        r=a[i]; codigo=r["codigo"].decode(); ref=r["referencia"].decode()
        if progreso: progreso(f"Verificando leyes de actividad JPL ({n}/{len(activos)})…",n-1,len(activos))
        if not ref.startswith("JPL "): continue
        x=almacenados.get((codigo,ref))
        modelo=None
        if x is not None:
            try: modelo=_modelo_coincidente(r,x)
            except (ValueError,KeyError,TypeError): pass
        if modelo is None and not solo_elementos and fallos<3:
            try:
                url=URL+"?"+urlencode({"spk":codigo,"full-prec":"true"})
                with urlopen(Request(url,headers={"User-Agent":"orbit_calc/3.0"}),timeout=20) as respuesta:
                    x=json.load(respuesta)
                modelo=_modelo_coincidente(r,x)
                _guardar_json(cache/(codigo+"_"+sha256(ref.encode()).hexdigest()[:16]+".json"),x)
                fallos=0
            except OSError: fallos+=1
            except (ValueError,KeyError,TypeError): pass
        if modelo is not None:
            for k in CAMPOS_MARSDEN: r[k]=getattr(modelo,k)
            r["modelo_ng"]="verificado"
    pendientes=int(np.count_nonzero(a["modelo_ng"]==b"pendiente"))
    _guardar_json(directorio/"cometas_jpl_catalogo.json",d)
    with tempfile.TemporaryDirectory(prefix=".cometas-jpl-",dir=directorio) as tmp:
        p=Path(tmp)/ruta.name
        np.save(p,a,allow_pickle=False)
        os.replace(p,ruta)
    if progreso: progreso(f"{len(a):,} órbitas locales; {pendientes} leyes NG pendientes.",len(activos),len(activos))
    return ruta,len(a),pendientes
