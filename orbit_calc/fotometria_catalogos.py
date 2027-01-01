"""Índices locales vectorizados de MP3C, JPL SBDB y ALCDEF.

MP3C: Observatoire de la Côte d'Azur y University of Leicester.
JPL: Small-Body Database, NASA/JPL. ALCDEF: alcdef.org.
No se modifican los elementos MPCORB ni se consulta Internet al filtrar.
"""
from pathlib import Path
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
import csv
import io
import json
import math
import os
import re
import shutil
import tempfile
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np

from orbit_calc_rutas import DATOS
URL_MP3C = "https://mp3c.le.ac.uk/service-info/"
URL_ALCDEF = "https://www.alcdef.org/docs/ALCDEF_ALL.zip"
URL_JPL_PERIODOS = "https://ssd-api.jpl.nasa.gov/sbdb_query.api?" + urlencode({
    "sb-kind": "a", "fields": "pdes,rot_per", "full-prec": "true",
    "sb-cdata": json.dumps({"AND": ["rot_per|DF"]}, separators=(",", ":"))})
CALIDADES = ("0", "1-", "1", "1+", "2-", "2", "2+", "3-", "3")
ORDEN_U = {v: i for i, v in enumerate(CALIDADES)}
CAMPOS_MP3C = [
    ("periodo_mp3c", "f8"), ("U_mp3c", "S2"), ("U_mp3c_orden", "f8"),
    ("mp3c_determinaciones", "f8"),
]
CAMPOS_JPL = [("periodo_jpl", "f8")]
CAMPOS_ALCDEF = [
    ("alcdef_bloques", "f8"), ("alcdef_obs", "f8"), ("alcdef_noches", "f8"),
    ("alcdef_campanas", "f8"), ("alcdef_horas", "f8"),
    ("alcdef_error", "f8"), ("alcdef_error_pct", "f8"),
    ("alcdef_ultima", "S10"), ("alcdef_ultimo_ano", "f8"),
    ("alcdef_fase_min", "f8"), ("alcdef_fase_max", "f8"),
    ("alcdef_pab_bloques", "f8"), ("alcdef_pabl_arco", "f8"),
    ("alcdef_pabb_min", "f8"), ("alcdef_pabb_max", "f8"),
]
CAMPOS = {"mp3c": CAMPOS_MP3C, "jpl": CAMPOS_JPL, "alcdef": CAMPOS_ALCDEF}
TIPOS = {k: np.dtype([("clave", "S32")] + v) for k,v in CAMPOS.items()}
ARCHIVOS = {"mp3c": "mp3c.npz", "jpl": "jpl_periodos.npz", "alcdef": "alcdef.npz"}
MP3C_TABLAS = ("periodsBest.csv", "periods.csv", "version.csv")
# Con fuente activada, los recuentos son 0 fuera del índice. Todo lo demás es
# NaN/vacío: desconocido, nunca una medida de valor cero.
RECUENTOS = {"mp3c_determinaciones", "alcdef_bloques", "alcdef_obs",
             "alcdef_noches", "alcdef_campanas", "alcdef_pab_bloques"}


def clave(numero, desig):
    if numero > 0:
        return f"N{numero}".encode("ascii")
    d = str(desig).strip().upper()
    if re.fullmatch(r"\d{4}\s*[A-Z]{2}\d*|\d{4}\s*(?:P-L|T-[123])", d):
        return ("D"+re.sub(r"\s+", "", d)).encode("ascii")
    return b""


def _float(s):
    try:
        x = float(s)
        return x if math.isfinite(x) else math.nan
    except (ValueError, TypeError):
        return math.nan


def _positivo(s):
    x = _float(s)
    return x if x > 0 else math.nan


def _campo_csv(r, campos):
    if not set(campos).issubset(r.fieldnames or ()):
        raise ValueError("Cambió el esquema de MP3C")


def leer_mp3c(ruta):
    """Lee las tres tablas extraídas del ZIP oficial (o un ZIP completo)."""
    ruta = Path(ruta)
    if ruta.is_file():
        with tempfile.TemporaryDirectory() as tmp, ZipFile(ruta) as z:
            _extraer_mp3c(z, Path(tmp))
            return leer_mp3c(tmp)
    registros = {}
    with (ruta/"version.csv").open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        _campo_csv(lector, ("version", "date_created"))
        meta = next(lector, {})
        version = f"{meta.get('version','')} · {meta.get('date_created','')[:10]}"
        if not meta.get("version") or not meta.get("date_created"):
            raise ValueError("Falta la versión de MP3C")
    with (ruta/"periods.csv").open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        _campo_csv(lector, ("mpc_num","name","value","quality","siderealorsynodic","ref"))
        for r in lector:
            k = clave(int(r["mpc_num"] or 0), r["name"])
            if k and math.isfinite(_positivo(r["value"])):
                registros.setdefault(k, [math.nan, "", math.nan, 0])[3] += 1
    with (ruta/"periodsBest.csv").open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        _campo_csv(lector, ("mpc_num","name","value","quality"))
        vistos = set()
        for r in lector:
            k = clave(int(r["mpc_num"] or 0), r["name"])
            if not k:
                continue
            if k in vistos:
                raise ValueError(f"Período seleccionado MP3C duplicado: {k!r}")
            vistos.add(k)
            p, u = _positivo(r["value"]), r["quality"].strip()
            v = registros.setdefault(k, [math.nan, "", math.nan, 0])
            v[:3] = [p, u if u in ORDEN_U else "", ORDEN_U.get(u, math.nan)]
    if not registros or not vistos or not any(v[3] for v in registros.values()):
        raise ValueError("Tablas de períodos MP3C vacías")
    return np.array([(k,*v) for k,v in registros.items()], dtype=TIPOS["mp3c"]), version


def leer_jpl(ruta, fecha=None):
    """Consulta masiva rot_per, período sinódico en horas; no tiene U."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos.get("signature", {}).get("version") != "1.0":
        raise ValueError("Versión no reconocida de JPL SBDB Query API")
    if datos.get("fields") != ["pdes", "rot_per"]:
        raise ValueError("Campos no reconocidos de JPL SBDB")
    filas = datos.get("data", [])
    if not filas or int(datos.get("count", -1)) != len(filas):
        raise ValueError("Respuesta JPL vacía o incompleta")
    registros = {}
    for desig, per in filas:
        d = str(desig).strip()
        k = clave(int(d) if d.isdigit() else 0, d)
        p = _positivo(per)
        if k and math.isfinite(p):
            if k in registros:
                raise ValueError(f"Identificador JPL duplicado: {k!r}")
            registros[k] = p
    if not registros:
        raise ValueError("No se reconocieron períodos JPL")
    if fecha is None:
        fecha = datetime.fromtimestamp(Path(ruta).stat().st_mtime, timezone.utc).date().isoformat()
    return np.array(list(registros.items()), dtype=TIPOS["jpl"]), f"consulta {fecha} (API 1.0)"


def _fecha(s):
    try:
        return date.fromisoformat(s.decode("ascii"))
    except (ValueError, UnicodeError, AttributeError):
        return None


def _limite(v, lo, hi):
    x = _float(v)
    return x if lo <= x <= hi else math.nan


def _bloques_alcdef(z, miembros=None):
    """Itera metadatos resumidos de bloques ALCDEF, sin guardar las series.

    Se finaliza también al siguiente STARTMETADATA o EOF: hay versiones
    reales del archivo que omiten ENDDATA. Cuenta sólo medidas JD/mag válidas.
    """
    for info in miembros if miembros is not None else z.infolist():
        if info.is_dir() or Path(info.filename).suffix.lower() not in (".txt",".alcdef",".dat"):
            continue
        with z.open(info) as f:
            meta = {}
            dentro = fin_meta = False
            n = ne = 0
            suma_err = 0.
            jd0, jd1 = math.inf, -math.inf
            delim = b"|"

            def registro():
                if not dentro or not fin_meta or not n:
                    return None
                try:
                    num = int(meta.get(b"OBJECTNUMBER",b"0").strip() or b"0")
                except ValueError:
                    num = 0
                d = meta.get(b"MPCDESIG",meta.get(b"OBJECTDESIG",b"")).decode("ascii","replace")
                k = clave(num, d)
                if not k:
                    return None
                noche = _fecha(meta.get(b"SESSIONDATE",b""))
                if noche is None:
                    # UTC declarado por el archivo; fecha aproximada a partir del JD.
                    try:
                        noche = date(1970,1,1)+timedelta(days=math.floor((jd0+jd1)/2-2440587.5))
                    except (OverflowError, ValueError):
                        pass
                return (k, n, ne, suma_err, (jd1-jd0)*24., noche,
                        abs(_limite(meta.get(b"PHASE"),-180,180))
                        if _float(meta.get(b"PHASE")) != -9.9 else math.nan,
                        _limite(meta.get(b"PABL"),0,359.999999),
                        _limite(meta.get(b"PABB"),-90,90),
                        meta.get(b"FILTER",b"").decode("ascii","replace"),
                        meta.get(b"MPCCODE",b"").decode("ascii","replace"))

            for linea in f:
                linea = linea.strip()
                if linea == b"STARTMETADATA":
                    x = registro()
                    if x is not None:
                        yield x
                    meta = {}; n = ne = 0; suma_err = 0.; dentro = True; fin_meta = False
                    jd0, jd1 = math.inf, -math.inf
                elif linea == b"ENDMETADATA" and dentro:
                    fin_meta = True
                    delim = {b"PIPE":b"|", b"TAB":b"\t", b"SEMIC":b";", b"SEMICOLON":b";",
                             b"COMMA":b",", b"SPACE":b" "}.get(meta.get(b"DELIMITER",b"PIPE").upper(),b"|")
                elif dentro and fin_meta and linea.startswith(b"DATA="):
                    p = linea[5:].split(delim)
                    if len(p) < 2:
                        continue
                    jd, mag = _float(p[0]), _float(p[1])
                    if not (2_000_000 < jd < 3_500_000 and math.isfinite(mag)):
                        continue
                    n += 1
                    if jd < jd0: jd0 = jd
                    if jd > jd1: jd1 = jd
                    if len(p) >= 3:
                        err = _positivo(p[2])
                        if math.isfinite(err):
                            ne += 1; suma_err += err
                elif linea == b"ENDDATA" and dentro:
                    x = registro()
                    if x is not None:
                        yield x
                    dentro = False
                elif dentro and not fin_meta and b"=" in linea:
                    k,v = linea.split(b"=",1)
                    if k in (b"OBJECTNUMBER",b"MPCDESIG",b"OBJECTDESIG",b"SESSIONDATE",
                             b"PHASE",b"PABL",b"PABB",b"DELIMITER",b"FILTER",b"MPCCODE"):
                        meta[k] = v.strip()
            x = registro()
            if x is not None:
                yield x


def _arco_circular(angulos):
    if not angulos:
        return math.nan
    v = np.sort(np.asarray(angulos))
    return float(np.clip(360.-np.max(np.diff(np.r_[v, v[0]+360.])),0.,360.))


def vector_pab(lon, lat):
    """Vectores unitarios eclípticos a partir de PABL/PABB en grados."""
    l, b = np.deg2rad(lon), np.deg2rad(lat)
    return np.stack((np.cos(b)*np.cos(l), np.cos(b)*np.sin(l), np.sin(b)), axis=-1)


def leer_alcdef(ruta, progreso=None, *, geometria=False):
    cuentas = defaultdict(list)
    with ZipFile(ruta) as z:
        version = max((i.date_time for i in z.infolist()),default=(1980,1,1,0,0,0))
        for n, (k,*b) in enumerate(_bloques_alcdef(z),1):
            cuentas[k].append(b)
            if progreso and n%5000==0:
                progreso(f"Indexando ALCDEF · {n:,} bloques",0,0)
    if not cuentas:
        raise ValueError("No se reconocieron bloques ALCDEF con identificador MPC")
    registros = []
    offsets = [0]; vectores = []
    for k,datos in sorted(cuentas.items()):
        n = sum(v[0] for v in datos); ne = sum(v[1] for v in datos)
        noches = sorted({v[4] for v in datos if v[4] is not None})
        campanas = (1+sum((b-a).days > 180 for a,b in zip(noches,noches[1:]))) if noches else 0
        fase = [v[5] for v in datos if math.isfinite(v[5])]
        pab = [(v[6],v[7]) for v in datos if math.isfinite(v[6]) and math.isfinite(v[7])]
        lat = [p[1] for p in pab]
        if geometria:
            if pab:
                lonlat = np.asarray(pab)
                vectores.append(vector_pab(lonlat[:,0],lonlat[:,1]))
            offsets.append(offsets[-1]+len(pab))
        registros.append((k,len(datos),n,len(noches),campanas,sum(v[3] for v in datos),
                          sum(v[2] for v in datos)/ne if ne else math.nan,100.*ne/n,
                          noches[-1].isoformat() if noches else "", noches[-1].year if noches else math.nan,
                          min(fase,default=math.nan),max(fase,default=math.nan),len(pab),
                          _arco_circular([p[0] for p in pab]),min(lat,default=math.nan),max(lat,default=math.nan)))
    resultado = (np.array(registros,dtype=TIPOS["alcdef"]), "%04d-%02d-%02d" % version[:3])
    if geometria:
        return (*resultado, np.asarray(offsets,dtype=np.int64),
                np.concatenate(vectores) if vectores else np.empty((0,3)))
    return resultado


def detalle_alcdef(ruta, numero, designacion):
    """Metadatos de las series de un único objeto; verifica identidad."""
    k = clave(numero, designacion)
    if not k:
        return []
    # El ZIP oficial organiza los archivos por identificador MPC.
    d = re.sub(r"\s+", "_", designacion.strip()).upper()
    prefijo = f"ALCDEF_{numero}_" if numero else f"ALCDEF_0_{d}"
    with ZipFile(ruta) as z:
        miembros = [i for i in z.infolist()
                    if Path(i.filename).name.upper().startswith(prefijo.upper())]
        return [b[1:] for b in _bloques_alcdef(z,miembros) if b[0]==k]


def preparar_indice(ruta, destino, tipo, progreso=None):
    if tipo not in TIPOS:
        raise ValueError("Tipo de catálogo fotométrico desconocido")
    extra = {}
    if tipo=="alcdef":
        datos, version, offsets, vectores = leer_alcdef(ruta,progreso,geometria=True)
        extra = dict(pab_offsets=offsets,pab_vectores=vectores)
    else:
        datos, version = leer_mp3c(ruta) if tipo=="mp3c" else leer_jpl(ruta)
        datos.sort(order="clave")
    destino = Path(destino)
    destino.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destino.parent,suffix=".npz",delete=False) as f:
        tmp = Path(f.name)
    try:
        np.savez_compressed(tmp, datos=datos, version=version, **extra)
        os.replace(tmp,destino)
    finally:
        tmp.unlink(missing_ok=True)
    return len(datos), version


def _descargar(url, ruta, progreso, etiqueta):
    req = Request(url,headers={"User-Agent":"orbit_calc/3.0"})
    if progreso: progreso(f"Conectando con {etiqueta}…",0,0)
    with urlopen(req,timeout=90) as r, Path(ruta).open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        n = 0
        while True:
            b = r.read(1024*1024)
            if not b: break
            f.write(b); n += len(b)
            if progreso: progreso(f"Descargando {etiqueta} · {n/2**20:.1f} MiB",n,total)
        if n==0 or total and n!=total:
            raise OSError("Descarga incompleta")


class _SinRangos(OSError):
    pass


class _ZipHTTP(io.RawIOBase):
    """Archivo seekable de sólo lectura; descarga rangos ZIP bajo demanda."""
    def __init__(self, url):
        self.url = url; self.pos = 0
        req = Request(url,headers={"Range":"bytes=-65536", "User-Agent":"orbit_calc/3.0"})
        with urlopen(req,timeout=60) as r:
            m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",r.headers.get("Content-Range",""))
            if r.status != 206 or not m:
                raise _SinRangos("El servidor no permite rangos HTTP")
            a,b,self.size = map(int,m.groups())
            self.cache = r.read(65537); self.inicio = a
            if b != self.size-1 or len(self.cache)!=b-a+1:
                raise OSError("Final de ZIP MP3C incompleto")
            self.etag = r.headers.get("ETag")
            self.modificado = r.headers.get("Last-Modified")

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos

    def seek(self, offset, whence=0):
        pos = offset if whence==0 else self.pos+offset if whence==1 else self.size+offset
        if pos < 0: raise OSError("Desplazamiento ZIP inválido")
        self.pos = pos
        return pos

    def read(self, n=-1):
        n = min(n if n>=0 else self.size, max(0,self.size-self.pos))
        if not n: return b""
        a = self.pos
        if a < self.inicio or a+n > self.inicio+len(self.cache):
            b = min(self.size-1,a+max(n,65536)-1)
            headers = {"Range":f"bytes={a}-{b}","User-Agent":"orbit_calc/3.0"}
            if self.etag and not self.etag.startswith("W/"): headers["If-Range"] = self.etag
            elif self.modificado: headers["If-Range"] = self.modificado
            with urlopen(Request(self.url,headers=headers),timeout=90) as r:
                if r.status!=206 or r.headers.get("Content-Range")!=f"bytes {a}-{b}/{self.size}":
                    raise OSError("La distribución MP3C cambió durante la descarga")
                self.cache = r.read(b-a+2)
                if len(self.cache)!=b-a+1: raise OSError("Rango ZIP incompleto")
                self.inicio = a
        self.pos += n
        return self.cache[a-self.inicio:a-self.inicio+n]


def _extraer_mp3c(z, ruta, progreso=None):
    ruta.mkdir(parents=True,exist_ok=True)
    for nombre in MP3C_TABLAS:
        candidatos = [i for i in z.infolist() if Path(i.filename).name==nombre]
        if len(candidatos)!=1: raise ValueError(f"No se encontró una única tabla MP3C {nombre}")
        if progreso: progreso(f"Extrayendo MP3C · {nombre}",0,0)
        with z.open(candidatos[0]) as f, (ruta/nombre).open("wb") as out:
            shutil.copyfileobj(f,out,length=2*1024*1024)


def _descargar_mp3c(ruta, progreso):
    req = Request(URL_MP3C,headers={"User-Agent":"orbit_calc/3.0"})
    with urlopen(req,timeout=45) as r:
        html = r.read(1_000_000).decode("utf-8")
    links = set(re.findall(r'href=["\'](/downloads/[^"\'<>]+\.zip)["\']',html))
    if len(links)!=1: raise ValueError("No se encontró el ZIP de la versión actual de MP3C")
    url = urljoin(URL_MP3C,links.pop())
    if progreso: progreso("MP3C · obteniendo únicamente las tablas de períodos",0,0)
    try:
        with _ZipHTTP(url) as remoto, ZipFile(remoto) as z:
            _extraer_mp3c(z,ruta,progreso)
    except _SinRangos:
        zipruta = ruta.parent/"mp3c.zip"
        _descargar(url,zipruta,progreso,"MP3C (ZIP completo)")
        with ZipFile(zipruta) as z:
            _extraer_mp3c(z,ruta,progreso)


def actualizar_fotometria(tipo, directorio=DATOS, progreso=None, origen=None):
    """Descarga/importa y valida antes de publicar el nuevo índice."""
    if tipo not in TIPOS: raise ValueError("Tipo de catálogo fotométrico desconocido")
    directorio = Path(directorio); directorio.mkdir(parents=True,exist_ok=True)
    destino = directorio/ARCHIVOS[tipo]
    with tempfile.TemporaryDirectory(dir=directorio,prefix=f".{tipo}-") as tmp:
        tmp = Path(tmp)
        preparado = tmp/"indice.npz"
        if tipo=="mp3c":
            ruta = tmp/"mp3c"
            if origen is None: _descargar_mp3c(ruta,progreso)
            elif Path(origen).is_dir():
                ruta.mkdir()
                for nombre in MP3C_TABLAS: shutil.copyfile(Path(origen)/nombre,ruta/nombre)
            else:
                with ZipFile(origen) as z: _extraer_mp3c(z,ruta,progreso)
        else:
            nombre = "jpl_periodos.json" if tipo=="jpl" else "alcdef.zip"
            ruta = tmp/nombre
            if origen is None:
                _descargar(URL_JPL_PERIODOS if tipo=="jpl" else URL_ALCDEF,ruta,progreso,tipo.upper())
            else:
                shutil.copy2(origen,ruta)
        if progreso: progreso(f"Preparando índice {tipo.upper()}…",0,0)
        total,version = preparar_indice(ruta,preparado,tipo,progreso)
        if tipo=="mp3c":
            final = directorio/"mp3c"; final.mkdir(exist_ok=True)
            for nombre in MP3C_TABLAS: os.replace(ruta/nombre,final/nombre)
        else:
            os.replace(ruta,directorio/ruta.name)
        os.replace(preparado,destino)
    return destino,total,version


class IndiceFotometria:
    def __init__(self,ruta,tipo):
        self.tipo=tipo
        with np.load(ruta,allow_pickle=False) as z:
            self.datos=z["datos"]; self.version=str(z["version"].item())
            if tipo=="alcdef":
                if not {"pab_offsets","pab_vectores"}.issubset(z.files):
                    raise ValueError("Índice ALCDEF antiguo: actualícelo desde Configuración o reconstruya desde el ZIP local")
                self.offsets=z["pab_offsets"]; self.vectores=z["pab_vectores"]
        if self.datos.ndim!=1 or self.datos.dtype!=TIPOS[tipo] or not len(self.datos):
            raise ValueError(f"Índice {tipo.upper()} inválido o antiguo: actualícelo desde Configuración")
        self.claves=self.datos["clave"]
        if np.any(self.claves[1:]<=self.claves[:-1]):
            raise ValueError("Índice fotométrico no ordenado o con duplicados")

        if tipo=="alcdef" and (self.offsets.shape!=(len(self.datos)+1,) or
                self.offsets.dtype.kind not in "iu" or self.vectores.ndim!=2 or
                self.vectores.shape[1]!=3 or self.offsets[0]!=0 or
                self.offsets[-1]!=len(self.vectores) or
                not np.array_equal(np.diff(self.offsets),self.datos["alcdef_pab_bloques"]) or
                not np.isfinite(self.vectores).all() or
                not np.allclose(np.linalg.norm(self.vectores,axis=1),1)):
            raise ValueError("Geometrías ALCDEF inválidas: actualice el índice")

    @staticmethod
    def claves_catalogo(r):
        """Identificadores MPC normalizados; reutilizables entre fuentes."""
        numerados=r["numero"]>0
        claves=np.empty(len(r),dtype="S32")
        claves[numerados]=np.char.add(b"N",r["numero"][numerados].astype("S12"))
        if np.any(~numerados):
            d=np.char.replace(np.char.upper(np.char.strip(r["designacion"][~numerados])),b" ",b"")
            claves[~numerados]=np.char.add(b"D",d)
        return claves

    def buscar_claves(self,claves):
        """Índice de coincidencia, o len(datos) si el objeto no figura."""
        i=np.minimum(np.searchsorted(self.claves,claves),len(self.claves)-1)
        return np.where(self.claves[i]==claves,i,len(self.claves))

    def _buscar(self,r):
        i=self.buscar_claves(self.claves_catalogo(r))
        m=i<len(self.claves)
        return m,np.minimum(i,len(self.claves)-1)

    def cruzar(self,r):
        m,i = self._buscar(r)
        return m,self.datos[i[m]]

    def mascara_pab(self,r):
        """Preselección: objetos con al menos un PAB válido, sin calcular cielo."""
        if self.tipo!="alcdef":
            raise ValueError("D requiere ALCDEF")
        m,i = self._buscar(r)
        return m & (self.offsets[i+1]>self.offsets[i])

    def distancia_pab(self,r,actual):
        """Distancia angular mínima al conjunto de PAB históricos.

        Sólo expande los bloques de objetos presentes en la selección; no
        construye una matriz densa objetos por bloques históricos.
        """
        if self.tipo!="alcdef":
            raise ValueError("D requiere ALCDEF")
        d = np.full(len(r),np.nan)
        m,i = self._buscar(r)
        filas = np.flatnonzero(m & np.isfinite(actual).all(axis=1))
        ini = self.offsets[i[filas]]
        n = self.offsets[i[filas]+1]-ini
        presentes = n>0
        filas,ini,n = filas[presentes],ini[presentes],n[presentes]
        if not len(filas):
            return d
        grupo = np.repeat(np.arange(len(filas)),n)
        hist = ini[grupo]+np.arange(n.sum())-np.repeat(np.cumsum(n)-n,n)
        cuerda = np.linalg.norm(actual[filas[grupo]]-self.vectores[hist],axis=1)
        minimo = np.full(len(filas),np.inf)
        np.minimum.at(minimo,grupo,cuerda)
        d[filas] = np.rad2deg(2*np.arcsin(np.clip(minimo/2,0,1)))
        return d
