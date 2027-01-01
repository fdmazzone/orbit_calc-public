"""Cartas de identificación y CCD idealizada, independientes de Qt."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from astropy.time import Time
from astropy.wcs import WCS
from astropy.io import fits
from scipy.ndimage import gaussian_filter

from .gaia import consultar_gaia, leer_csv_gaia, propagar_estrellas


@dataclass(frozen=True)
class Campo:
    ra: float                 # grados ICRS
    dec: float
    ancho: float = 20.        # minutos de arco
    alto: float = 20.
    nx: int = 1024
    ny: int = 1024
    pa: float = 0.            # PA del eje Y: norte -> este
    espejo: bool = False
    limite: float = 18.       # Gaia G

    def __post_init__(self):
        if (not np.all(np.isfinite([self.ra,self.dec,self.ancho,self.alto,self.pa,self.limite])) or
                not -90 <= self.dec <= 90 or not 1 <= self.ancho <= 120 or
                not 1 <= self.alto <= 120 or not 64 <= self.nx <= 2048 or
                not 64 <= self.ny <= 2048 or not 0 <= self.limite <= 21):
            raise ValueError("Parámetros del campo fuera de rango")

    @property
    def escalas(self):
        # Dimensiones del plano tangente en segundos de arco por píxel.
        return (2*np.rad2deg(np.tan(np.deg2rad(self.ancho/120)))*3600/self.nx,
                2*np.rad2deg(np.tan(np.deg2rad(self.alto/120)))*3600/self.ny)

    def wcs(self):
        sx, sy = np.array(self.escalas)/3600
        t = np.deg2rad(self.pa)
        c,s = np.cos(t),np.sin(t)
        w = WCS(naxis=2)
        w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
        w.wcs.cunit = ["deg","deg"]
        w.wcs.crval = [self.ra%360,self.dec]
        w.wcs.crpix = [(self.nx+1)/2,(self.ny+1)/2]
        w.wcs.radesys = "ICRS"
        w.wcs.cd = np.array([[-c*sx,s*sy],[s*sx,c*sy]])
        if self.espejo:
            w.wcs.cd[:,0] *= -1
        w.pixel_shape = (self.nx,self.ny)
        return w

    def radio_consulta(self, fecha):
        # Diagonal esférica más margen para PM de hasta ~15"/año, paralaje
        # y estrellas cerca del borde. No garantiza recuperar toda fuente
        # extrema ni astrometría fuera del intervalo del kernel.
        x,y = np.tan(np.deg2rad([self.ancho/120,self.alto/120]))
        diagonal = np.rad2deg(np.arctan(np.hypot(x,y)))
        return diagonal + .02 + abs(fecha.tcb.jyear-2016.)*15/3600


@dataclass(frozen=True)
class CCD:
    fwhm: float = 5.0         # segundos de arco
    flujo15: float = 100007.  # electrones por fuente G=15, en toda la exposición
    fondo: float = 80.       # electrones/píxel
    lectura: float = 6.      # rms electrones/píxel
    ruido: bool = True
    semilla: int = 1

    def __post_init__(self):
        if (not np.all(np.isfinite([self.fwhm,self.flujo15,self.fondo,self.lectura])) or
                not .1 <= self.fwhm <= 60 or not 0 < self.flujo15 <= 1e8 or
                not 0 <= self.fondo <= 1e8 or not 0 <= self.lectura <= 1e5 or
                not 0 <= self.semilla <= 2**32-1):
            raise ValueError("Parámetros CCD inválidos")


@dataclass
class Carta:
    campo: Campo
    fecha: Time
    catalogo: object
    x: np.ndarray
    y: np.ndarray
    ra: np.ndarray
    dec: np.ndarray

    @property
    def visibles(self):
        c = self.campo
        return ((self.x >= -.5) & (self.x < c.nx-.5) &
                (self.y >= -.5) & (self.y < c.ny-.5) &
                (self.catalogo.mag <= c.limite))


@dataclass
class MovimientoCarta:
    """Arco local, limitado al campo, y posibles aproximaciones a Gaia."""
    inicio: np.ndarray
    fin: np.ndarray
    direccion: np.ndarray  # dirección en píxeles por arcsec tangencial
    minutos: float
    recortado: bool
    indices: np.ndarray
    distancias: np.ndarray  # separación mínima en arcsec
    tiempos: np.ndarray    # minutos desde la época central


def movimiento_carta(carta, velocidad, pa, minutos=30., radio=6.):
    """Predicción local con velocidad angular constante (arcsec/min) y PA inicial.

    PA: norte->este, el mismo de la tabla observacional. La trayectoria
    es un arco de círculo máximo, recto en TAN. Se limita al campo
    visible y se busca la distancia angular mínima a las fuentes Gaia
    consultadas (incluidas las muy próximas al borde).
    No es una nueva integración ni una predicción de ocultaciones.
    """
    if (not np.all(np.isfinite([velocidad, minutos, radio])) or
            velocidad < 0 or minutos <= 0 or radio <= 0 or
            (velocidad > 0 and not np.isfinite(pa))):
        raise ValueError("Movimiento, intervalo o radio de búsqueda inválidos")
    c = carta.campo
    inicio = (np.array([c.nx,c.ny])-1)/2
    cd = c.wcs().wcs.cd
    angle = np.deg2rad(pa if np.isfinite(pa) else 0.)
    unit = np.array([np.sin(angle),np.cos(angle)])
    direccion = np.linalg.solve(cd,unit/3600)
    # Distancia tangencial (arcsec) hasta el borde del rectángulo.
    lim = np.divide(np.array([c.nx,c.ny])/2,np.abs(direccion),
                    out=np.full(2,np.inf),where=np.abs(direccion)>0)
    rad_arcsec = np.rad2deg(1.)*3600
    max_ang = np.arctan(lim.min()/rad_arcsec)
    if velocidad > 0:
        limite_t = max_ang*rad_arcsec/velocidad
        tiempo = min(minutos,limite_t)
        theta = tiempo*velocidad/rad_arcsec
    else:
        tiempo,theta = minutos,0.
        direccion = np.zeros(2)
    fin = inicio+direccion*(np.tan(theta)*rad_arcsec)
    # Coordenadas del cielo en la base (centro, este, norte) del TAN.
    # Las estrellas fuera del hemisferio proyectable dan NaN y se excluyen.
    ok = (np.isfinite(carta.x)&np.isfinite(carta.y)&
          (carta.catalogo.mag <= c.limite))
    ids = np.flatnonzero(ok)
    offset = np.column_stack((carta.x[ids],carta.y[ids]))-inicio
    en = np.deg2rad(offset@cd.T)
    vect = np.column_stack((np.ones(len(ids)),en))
    vect /= np.linalg.norm(vect,axis=1,keepdims=True)
    sobre = vect[:,1:]@unit
    mejor = np.clip(np.arctan2(sobre,vect[:,0]),0.,theta)
    arco = np.column_stack((np.cos(mejor),np.sin(mejor)[:,None]*unit))
    dist = np.arctan2(np.linalg.norm(np.cross(vect,arco),axis=1),
                      np.sum(vect*arco,axis=1))*rad_arcsec
    cerca = dist<=radio
    t = mejor*rad_arcsec/velocidad if velocidad>0 else np.zeros_like(mejor)
    orden = np.lexsort((dist[cerca],t[cerca]))
    return MovimientoCarta(inicio,fin,direccion,tiempo,tiempo<minutos-1e-9,
                           ids[cerca][orden],dist[cerca][orden],t[cerca][orden])


def preparar_carta(campo, fecha, observador_bari=None, *, csv=None, catalogo=None,
                   progreso=None):
    fecha = fecha if isinstance(fecha, Time) else Time(fecha, scale="utc")
    if not fecha.isscalar:
        raise ValueError("Una carta requiere una única época")
    if catalogo is None:
        catalogo = (leer_csv_gaia(Path(csv).read_text(encoding="utf-8"), "Gaia DR3 · CSV importado")
                    if csv else consultar_gaia(campo.ra, campo.dec, campo.radio_consulta(fecha),
                                               campo.limite, progreso=progreso))
    ra, dec = propagar_estrellas(catalogo, fecha.tcb.jyear, observador_bari)
    x,y = campo.wcs().world_to_pixel_values(ra,dec)
    return Carta(campo, fecha, catalogo, x, y, ra, dec)


def simular_ccd(carta, ccd=CCD(), *, objetos=()):
    """Imagen en electrones, origen inferior izquierdo, sin saturación.

    Deposita el flujo de cada fuente con interpolación bilineal y convoluciona
    una sola vez con la PSF gaussiana normalizada. Incluye alas cerca del borde.
    objetos: opcional (x, y, magnitud aproximada G) para simular un objeto menor.
    """
    c = carta.campo
    sx,sy = c.escalas
    sigx,sigy = ccd.fwhm/2.354820045/np.array([sx,sy])
    px,py = int(np.ceil(4*sigx))+2,int(np.ceil(4*sigy))+2
    # Evitar un coste desmedido si se pide un seeing enorme en un campo diminuto.
    if (c.nx+2*px)*(c.ny+2*py) > 12_000_000 or max(sigx,sigy)>100:
        raise ValueError("PSF demasiado ancha en píxeles: aumente el campo o reduzca la resolución/FWHM")
    seleccion = (carta.catalogo.mag <= c.limite)
    x,y,mag = carta.x[seleccion],carta.y[seleccion],carta.catalogo.mag[seleccion]
    if len(objetos):
        o = np.asarray(objetos,dtype=float).reshape(-1,3)
        x,y,mag = (np.concatenate((a,b)) for a,b in zip((x,y,mag),o.T))
    x,y = x+px,y+py
    nx,ny = c.nx+2*px,c.ny+2*py
    ok = np.isfinite(x)&np.isfinite(y)&np.isfinite(mag)&(x>=0)&(y>=0)&(x<nx-1)&(y<ny-1)
    x,y,mag = x[ok],y[ok],mag[ok]
    flux = ccd.flujo15 * 10.**np.clip(-.4*(mag-15),-20,15)
    # El límite de Poisson de NumPy es muy superior a una exposición usual.
    if np.any(flux > 1e15):
        raise ValueError("Flujo excesivo para esta simulación")
    ix,iy = np.floor(x).astype(int),np.floor(y).astype(int)
    dx,dy = x-ix,y-iy
    imagen = np.zeros((ny,nx),dtype=float)
    for i,j,peso in ((0,0,(1-dx)*(1-dy)),(1,0,dx*(1-dy)),
                     (0,1,(1-dx)*dy),(1,1,dx*dy)):
        np.add.at(imagen,(iy+j,ix+i),flux*peso)
    imagen = gaussian_filter(imagen, sigma=(sigy,sigx), mode="constant")
    imagen = imagen[py:py+c.ny,px:px+c.nx].copy()
    imagen += ccd.fondo
    if ccd.ruido:
        rng = np.random.default_rng(ccd.semilla)
        imagen = rng.poisson(imagen).astype(float)
        if ccd.lectura:
            imagen += rng.normal(0,ccd.lectura,imagen.shape)
    return imagen


def guardar_fits(ruta, carta, imagen, ccd, *, objeto_simulado=False, nombre=""):
    """FITS de imagen simulada, sin símbolos sobrepuestos, con WCS TAN."""
    if imagen.shape != (carta.campo.ny,carta.campo.nx):
        raise ValueError("Dimensiones de imagen y WCS incompatibles")
    h = carta.campo.wcs().to_header()
    h["DATE-OBS"] = carta.fecha.utc.isot
    h["TIMESYS"] = "UTC"
    h["BUNIT"] = "electron"
    h["SIMULATE"] = True
    h["CATALOG"] = "Gaia DR3"
    h["MAGLIM"] = carta.campo.limite
    h["FWHM"] = (ccd.fwhm,"PSF nominal (arcsec)")
    h["FLUX15"] = (ccd.flujo15,"electrons for G=15")
    h["SKYBG"] = (ccd.fondo,"electrons/pixel")
    h["RDNOISE"] = (ccd.lectura,"electrons/pixel RMS")
    h["NOISE"] = ccd.ruido
    h["RNGSEED"] = ccd.semilla
    h["ASTSIM"] = (objeto_simulado,"Asteroid modeled assuming V=G")
    if nombre:
        h["OBJECT"] = nombre.encode("ascii","replace").decode()
    h.add_history("Synthetic CCD image; not an observation. No instrumental calibration or saturation.")
    h.add_history("ICRS positions with tangential proper motion and approximate parallax.")
    fits.PrimaryHDU(np.asarray(imagen,dtype=np.float32),header=h).writeto(ruta,overwrite=True)
