"""Consultas puntuales para la ficha de un cuerpo; no intervienen en Filtro."""
from datetime import datetime, timezone
from pathlib import Path
import csv
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .fotometria_catalogos import DATOS, clave, detalle_alcdef

URL_JPL = "https://ssd-api.jpl.nasa.gov/sbdb.api"
URL_SSODNET = "https://ssp.imcce.fr/webservices/ssodnet/api/ssocard.php"


def identificador(numero, designacion):
    if int(numero)>0: return str(int(numero))
    d=str(designacion).strip()
    if not clave(0,d): raise ValueError("Designación MPC no reconocida")
    return d


def enlaces(numero, designacion):
    obj=identificador(numero,designacion)
    return {
        "MP3C · ficha completa":"https://mp3c.le.ac.uk/search/?"+urlencode({"q":obj}),
        "JPL · SBDB Lookup":"https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?"+urlencode({"sstr":obj}),
        "SsODNet · ssoCard (JSON)":URL_SSODNET+"?"+urlencode({"q":obj}),
        "MPC Explorer":"https://data.minorplanetcenter.net/explorer/",
        "ALCDEF":"https://www.alcdef.org/",
    }


def _json(url, params):
    req=Request(url+"?"+urlencode(params),headers={"User-Agent":"orbit_calc/3.0"})
    with urlopen(req,timeout=30) as r:
        raw=r.read(8_000_001)
    if len(raw)>8_000_000: raise ValueError("Respuesta demasiado grande")
    x=json.loads(raw)
    if not isinstance(x,dict): raise ValueError("No se recibió una ficha única")
    return x


def _coincide(obj, primario, alias=()):
    # Verificar también alias cuando la designación provisional fue numerada.
    def normal(x): return str(x).upper().replace(" ","").strip()
    return normal(obj) in {normal(x) for x in [primario,*alias] if x is not None}


def consultar_jpl(numero, designacion):
    obj=identificador(numero,designacion)
    datos=_json(URL_JPL,{"sstr":obj,"phys-par":"1","full-prec":"true","alt-des":"1"})
    identidad=datos.get("object",{})
    alias=[]
    for x in identidad.get("des_alt",[]) or []:
        alias.append(x.get("des") if isinstance(x,dict) else x)
    # JPL también puede devolver la lista alt_des bajo otra clave.
    for x in identidad.get("alt_des",[]) or []:
        alias.append(x.get("des") if isinstance(x,dict) else x)
    if not _coincide(obj,identidad.get("des"),alias):
        raise ValueError("JPL no confirmó la identidad solicitada")
    etiquetas={"H":"Magnitud absoluta H","G":"Parámetro G","rot_per":"Período de rotación (sinódico)",
               "diameter":"Diámetro","albedo":"Albedo geométrico","density":"Densidad",
               "GM":"GM","extent":"Dimensiones","pole":"Polo de rotación"}
    filas=[]
    for p in datos.get("phys_par",[]) or []:
        if p.get("value") is None: continue
        v=str(p["value"])
        if p.get("sigma") is not None: v+=" ± "+str(p["sigma"])
        if p.get("units"): v+=" "+str(p["units"])
        ref="; ".join(str(p[x]) for x in ("ref","notes") if p.get(x))
        filas.append((etiquetas.get(p.get("name"),p.get("title",p.get("name",""))),v,ref))
    o=datos.get("orbit",{})
    for k,label,unidad in (("data_arc","Arco astrométrico","d"),("n_obs_used","Observaciones utilizadas",""),
                           ("rms","RMS orbital","″"),("first_obs","Primera observación",""),
                           ("last_obs","Última observación",""),("moid","MOID terrestre","UA"),
                           ("condition_code","Código de condición orbital","")):
        if o.get(k) is not None: filas.append((label,str(o[k])+" "+unidad,"Solución orbital JPL"))
    return identidad.get("fullname",obj),filas


def _ssvalor(x,unidad=""):
    if not isinstance(x,dict): return str(x) if x is not None else ""
    if x.get("value") is None: return ""
    v=str(x["value"])
    error=x.get("error") or {}
    lo,hi=error.get("min"),error.get("max")
    if lo is not None and hi is not None:
        v+=f" ({lo:+g}, {hi:+g})" if isinstance(lo,(int,float)) and isinstance(hi,(int,float)) else f" ({lo}, {hi})"
    return v+(" "+unidad if unidad else "")


def _ssref(x):
    if not isinstance(x,dict): return ""
    return "; ".join(str(r.get("bibcode") or r.get("shortbib") or r.get("title") or "")
                     for r in (x.get("bibref") or []) if isinstance(r,dict))


def consultar_ssodnet(numero, designacion):
    obj=identificador(numero,designacion)
    datos=_json(URL_SSODNET,{"q":obj})
    if not _coincide(obj,datos.get("number"),[datos.get("id"),*(datos.get("aliases") or [])]):
        raise ValueError("SsODNet no confirmó la identidad solicitada")
    p=datos.get("parameters",{}).get("physical",{})
    d=datos.get("parameters",{}).get("dynamical",{})
    filas=[]
    for k,n,u in (("diameter","Diámetro","km"),("albedo","Albedo",""),("mass","Masa","kg"),
                  ("density","Densidad","kg/m³"),("thermal_inertia","Inercia térmica","J m⁻² s⁻½ K⁻¹")):
        x=p.get(k,{})
        v=_ssvalor(x,u)
        if v: filas.append((n,v,_ssref(x)))
    mag=p.get("absolute_magnitude",{})
    for k in ("H","G"):
        v=_ssvalor(mag.get(k))
        if v: filas.append(("Parámetro "+k,v,_ssref(mag)))
    tax=p.get("taxonomy",{})
    if tax.get("class"): filas.append(("Clase taxonómica",str(tax["class"])+" "+str(tax.get("scheme","")),_ssref(tax)))
    for spin in p.get("spins",[]) or []:
        v=_ssvalor(spin.get("period"),"h")
        if v: filas.append(("Período "+str(spin.get("period_type","")),v,
                            "; ".join(t for t in (_ssref(spin),str(spin.get("period_flag") or "")) if t)))
        for k,n in (("long","Longitud del polo"),("lat","Latitud del polo"),
                    ("RA0","AR del polo"),("DEC0","DE del polo"),("obliquity","Oblicuidad")):
            v=_ssvalor(spin.get(k),"°")
            if v: filas.append((n,v,_ssref(spin)))
    family=d.get("family",{})
    if family.get("family_name"): filas.append(("Familia dinámica",str(family["family_name"]),_ssref(family)))
    orb=d.get("orbital_elements",{})
    for k,n,u in (("ceu","Incertidumbre de efemérides (CEU)","″"),("orbital_arc","Arco orbital","d")):
        v=_ssvalor(orb.get(k),u)
        if v: filas.append((n,v,_ssref(orb)))
    return datos.get("title",obj),filas


def periodos_mp3c(numero,designacion,directorio=DATOS):
    k=clave(numero,designacion)
    ruta=Path(directorio)/"mp3c"/"periods.csv"
    if not ruta.is_file(): raise FileNotFoundError("Descargue MP3C desde Configuración")
    filas=[]
    with ruta.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            if clave(int(r["mpc_num"] or 0),r["name"])==k:
                filas.append(tuple(r[x] for x in ("value","quality","siderealorsynodic","method","author","ref","ref_url")))
    return filas


def sesiones_alcdef(numero,designacion,directorio=DATOS):
    ruta=Path(directorio)/"alcdef.zip"
    if not ruta.is_file(): raise FileNotFoundError("Descargue ALCDEF desde Configuración")
    return detalle_alcdef(ruta,numero,designacion)


def momento_consulta():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
