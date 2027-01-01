"""Cartas estelares desde una fila de las efemérides observacionales."""
from .idioma import tr
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from astropy.time import Time
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.colors import AsinhNorm
from matplotlib.path import Path as MplPath
from orbit_calc.configuracion import cargar_configuracion
from orbit_calc.cartas import Campo, CCD, guardar_fits, preparar_carta, simular_ccd, movimiento_carta
from orbit_calc.gaia import consulta_adql
from orbit_calc.incertidumbre import puntos_elipse
from .efemerides import _decimal, _entero
from .servicio import sexagesimal


class BarraCarta(NavigationToolbar2QT):
    """Navegación local de Matplotlib, sin tocar los datos astrométricos."""
    toolitems = (
        (tr("Campo completo"), tr("Volver al campo completo"), "home", "home"),
        (tr("Anterior"), tr("Vista anterior"), "back", "back"),
        (tr("Siguiente"), tr("Vista siguiente"), "forward", "forward"),
        (None, None, None, None),
        (tr("Desplazar"), tr("Arrastrar para desplazar la imagen"), "move", "pan"),
        (tr("Zoom rectangular"), tr("Arrastrar un rectángulo para ampliarlo"), "zoom_to_rect", "zoom"),
    )


def _limites_zoom(limites, centro, factor, completo):
    """Ampliación alrededor del cursor, acotada al campo y a dos píxeles."""
    a,b = limites
    lo,hi = completo
    ancho = b-a
    nuevo = min(hi-lo,max(2.,ancho*factor))
    fraccion = np.clip((centro-a)/ancho,0.,1.)
    inicio = np.clip(centro-fraccion*nuevo,lo,hi-nuevo)
    return float(inicio),float(inicio+nuevo)


@dataclass
class ResultadoCarta:
    carta: object
    ccd: CCD
    imagen: np.ndarray
    simular_objeto: bool
    marcar_otras: bool
    marcar_trayectoria: bool
    movimiento: object | None
    plan: tuple | None


class TrabajoCarta(QThread):
    listo = Signal(object)
    error = Signal(str)
    progreso = Signal(str)

    def __init__(self, campo, fecha, tierra, csv, ccd, mag, otros,
                 trayectoria, plan=None, anterior=None, parent=None):
        super().__init__(parent)
        self.campo, self.fecha, self.tierra, self.csv = campo, fecha, tierra, csv
        self.ccd, self.mag = ccd, mag
        self.otros, self.trayectoria, self.anterior = otros, trayectoria, anterior
        self.plan = plan

    def run(self):
        try:
            carta = preparar_carta(self.campo, self.fecha, self.tierra, csv=self.csv,
                                   catalogo=self.anterior, progreso=self.progreso.emit)
            simular = np.isfinite(self.mag)
            objetos = ([(self.campo.nx/2-.5, self.campo.ny/2-.5, self.mag)] if simular else ())
            imagen = simular_ccd(carta, self.ccd, objetos=objetos)
            mov = movimiento_carta(carta,*self.plan) if self.plan is not None else None
            self.listo.emit(ResultadoCarta(carta,self.ccd,imagen,simular,self.otros,self.trayectoria,
                                            mov,self.plan))
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")


class VentanaCarta(QDialog):
    def __init__(self, resultado, objeto, epoca, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("orbit_calc — Carta estelar / CCD"))
        self.resize(1100, 690)
        self.resultado, self.objeto, self.epoca = resultado, objeto, epoca
        self.nombre = resultado.nombres[objeto]
        self.fecha = resultado.fechas[epoca]
        self.ra = float(resultado.tabla["ar"][epoca,objeto])*15
        self.dec = float(resultado.tabla["de"][epoca,objeto])
        self.mag = float(resultado.tabla.get("magnitud", np.full((len(resultado.fechas),len(resultado.nombres)),np.nan))[epoca,objeto])
        self.velocidad = float(resultado.tabla["movimiento"][epoca,objeto])
        self.pa_objeto = float(resultado.tabla["pa"][epoca,objeto])
        self.tierra = None if resultado.tierra_bari is None else resultado.tierra_bari[epoca]
        self.trabajo = None
        self.ultima = None
        self.fuente_ultima = None
        self.reticulo_objeto = ()
        raiz = QVBoxLayout(self)
        titulo = QLabel(f"<b>{self.nombre}</b> · {self.fecha} UTC · {resultado.sitio}")
        titulo.setWordWrap(True)
        raiz.addWidget(titulo)
        raiz.addWidget(QLabel(tr(f"Centro ICRF: {sexagesimal(self.ra/15,True)}    "
                              f"{sexagesimal(self.dec)}    ") + (tr(f"m1 total estimada: {resultado.tabla['magnitud_cometa'][epoca,objeto]:.2f} (sin simular coma)") if "magnitud_cometa" in resultado.tabla else tr(f"V estimada: {self.mag:.2f}"))))
        cuerpo = QHBoxLayout()
        raiz.addLayout(cuerpo,1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(310)
        scroll.setMaximumWidth(370)
        cuerpo.addWidget(scroll)
        self.controles = QWidget()
        scroll.setWidget(self.controles)
        izq = QVBoxLayout(self.controles)

        panel = QGroupBox(tr("Campo y cámara"))
        form = QFormLayout(panel)
        cfg = cargar_configuracion()
        self.ancho = _decimal(1,120,cfg.ancho_campo,2)
        self.alto = _decimal(1,120,cfg.alto_campo,2)
        self.nx = _entero(64,2048,cfg.pixeles_x)
        self.ny = _entero(64,2048,cfg.pixeles_y)
        self.pa = _decimal(-180,180,0,1)
        self.espejo = QCheckBox(tr("Reflejar horizontalmente"))
        self.limite = _decimal(0,21,18,1)
        self.escala = QLabel()
        for label,w in ((tr("Ancho (arcmin)"),self.ancho),(tr("Alto (arcmin)"),self.alto),
                        (tr("Píxeles X"),self.nx),(tr("Píxeles Y"),self.ny),
                        (tr("PA del eje Y (°)"),self.pa),("",self.espejo),
                        (tr("Gaia G límite"),self.limite),(tr("Escala"),self.escala)):
            form.addRow(label,w)
        self.pa.setToolTip(tr("Ángulo del eje Y de la cámara, de norte hacia este"))
        for w in (self.ancho,self.alto,self.nx,self.ny):
            w.valueChanged.connect(self.actualizar_escala)
        izq.addWidget(panel)

        panel = QGroupBox(tr("Movimiento y planificación"))
        form = QFormLayout(panel)
        self.flecha = QCheckBox(tr("Flecha de movimiento"))
        self.flecha.setChecked(True)
        self.minutos = _decimal(.1,180,30,1)
        self.radio = _decimal(.1,60,6,1)
        self.minutos.setToolTip(tr("Extrapolación local con velocidad constante y PA inicial; para NEA rápidos usar intervalos cortos."))
        self.radio.setToolTip(tr("Alerta cuando una fuente Gaia pasa a esta separación angular o menos de la trayectoria prevista."))
        form.addRow(self.flecha)
        form.addRow(tr("Intervalo (min)"),self.minutos)
        form.addRow(tr("Radio de alerta (″)"),self.radio)
        self.flecha.toggled.connect(self.minutos.setEnabled)
        self.flecha.toggled.connect(self.radio.setEnabled)
        izq.addWidget(panel)

        panel = QGroupBox(tr("Representación"))
        form = QFormLayout(panel)
        self.tam_reticulo = _entero(16,80,43)
        self.tam_reticulo.setSuffix(" pt")
        self.tam_reticulo.setToolTip(tr("Tamaño en pantalla del retículo de la posición actual. No modifica la imagen CCD ni el FITS."))
        self.tam_reticulo.valueChanged.connect(self.actualizar_reticulo)
        form.addRow(tr("Marcador del cometa") if "magnitud_cometa" in resultado.tabla else tr("Marcador del asteroide"),self.tam_reticulo)
        self.otras = QCheckBox(tr("Elipse de incertidumbre (3σ)") if resultado.cov_cielo is not None else
                                (tr("Posiciones alternativas (clones)") if resultado.grupo_clones is not None else
                                 tr("Otros objetos en la misma fecha")))
        self.otras.setChecked(True)
        self.trayectoria = QCheckBox(tr("Posiciones del objeto en otras fechas"))
        self.trayectoria.setChecked(True)
        form.addRow(self.otras)
        form.addRow(self.trayectoria)
        self.ajustes_ccd = QWidget()
        f = QFormLayout(self.ajustes_ccd)
        f.setContentsMargins(0,0,0,0)
        ccd_defecto = CCD()
        self.fwhm = _decimal(.1,60,ccd_defecto.fwhm,1)
        self.flujo = _decimal(1,1e8,ccd_defecto.flujo15,0)
        self.fondo = _decimal(0,1e8,ccd_defecto.fondo,1)
        self.lectura = _decimal(0,100000,ccd_defecto.lectura,1)
        self.ruido = QCheckBox(tr("Ruido de Poisson y de lectura"))
        self.ruido.setChecked(ccd_defecto.ruido)
        self.semilla = _entero(0,2147483647,ccd_defecto.semilla)
        ruidosa = QPushButton(tr("Perfil de CCD ruidosa"))
        ruidosa.setToolTip(tr("Perfil ilustrativo de baja señal (600 e− para G=15) y lectura RMS de 15 e−."))
        ruidosa.clicked.connect(self.perfil_ruidoso)
        f.addRow(ruidosa)
        for label,w in (("FWHM (arcsec)",self.fwhm),(tr("e− de una estrella G=15"),self.flujo),
                        (tr("Fondo (e−/píxel)"),self.fondo),(tr("Lectura RMS (e−)"),self.lectura),
                        ("",self.ruido),(tr("Semilla"),self.semilla)):
            f.addRow(label,w)
        form.addRow(self.ajustes_ccd)
        izq.addWidget(panel)

        panel = QGroupBox(tr("Catálogo Gaia DR3"))
        form = QFormLayout(panel)
        self.csv = QLineEdit()
        self.csv.setPlaceholderText(tr("Consulta en línea / caché"))
        elegir = QPushButton(tr("Usar CSV local…"))
        elegir.clicked.connect(self.elegir_csv)
        form.addRow(self.csv)
        form.addRow(elegir)
        copiar = QPushButton(tr("Copiar consulta ADQL"))
        copiar.setToolTip(tr("Para ejecutar en el portal de Gaia y descargar el resultado como CSV"))
        copiar.clicked.connect(self.copiar_adql)
        form.addRow(copiar)
        izq.addWidget(panel)
        izq.addStretch()

        self.figura = Figure(figsize=(6,6),facecolor="#f2f2f2",layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figura)
        visor = QVBoxLayout()
        self.barra_carta = BarraCarta(self.canvas,self,coordinates=False)
        self.barra_carta.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.barra_carta.setEnabled(False)
        visor.addWidget(self.barra_carta)
        visor.addWidget(self.canvas,1)
        cuerpo.addLayout(visor,1)
        self.canvas.mpl_connect("scroll_event",self.zoom_rueda)
        self.figura.text(.5,.5,tr("Generar carta para consultar Gaia"),ha="center",va="center",
                         color="#444444",fontsize=13)
        barra = QHBoxLayout()
        self.generar = QPushButton(tr("Generar / actualizar"))
        self.generar.clicked.connect(self.iniciar)
        barra.addWidget(self.generar)
        self.png = QPushButton(tr("Exportar PNG…"))
        self.png.clicked.connect(self.exportar_png)
        self.png.setEnabled(False)
        barra.addWidget(self.png)
        self.fits = QPushButton(tr("Exportar FITS…"))
        self.fits.clicked.connect(self.exportar_fits)
        self.fits.setEnabled(False)
        barra.addWidget(self.fits)
        barra.addStretch()
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        barra.addWidget(cerrar)
        raiz.addLayout(barra)
        self.estado = QLabel(tr("Gaia DR3 · centro tomado de la fila seleccionada."))
        self.estado.setWordWrap(True)
        raiz.addWidget(self.estado)
        self.estado_mov = QLabel()
        self.estado_mov.setWordWrap(True)
        raiz.addWidget(self.estado_mov)
        self.actualizar_escala()

    def campo(self):
        return Campo(self.ra,self.dec,self.ancho.value(),self.alto.value(),self.nx.value(),
                     self.ny.value(),self.pa.value(),self.espejo.isChecked(),self.limite.value())

    def actualizar_escala(self):
        x,y = self.campo().escalas
        self.escala.setText(f"{x:.3f} × {y:.3f} ″/px")

    def zoom_rueda(self,event):
        if (self.ultima is None or event.inaxes is None or
                event.xdata is None or event.ydata is None or
                not event.step or self.barra_carta.mode):
            return
        ax = event.inaxes
        c = self.ultima.carta.campo
        factor = 1.25**(-np.clip(event.step,-8,8))
        xlim = _limites_zoom(ax.get_xlim(),event.xdata,factor,(-.5,c.nx-.5))
        ylim = _limites_zoom(ax.get_ylim(),event.ydata,factor,(-.5,c.ny-.5))
        if np.allclose(xlim,ax.get_xlim()) and np.allclose(ylim,ax.get_ylim()):
            return
        ax.set_xlim(*xlim)
        ax.set_ylim(*ylim)
        self.barra_carta.push_current()
        self.canvas.draw_idle()

    def elegir_csv(self):
        ruta,_ = QFileDialog.getOpenFileName(self,tr("Seleccionar tabla Gaia DR3"),self.csv.text(),"CSV (*.csv)")
        if ruta:
            self.csv.setText(ruta)

    def perfil_ruidoso(self):
        self.fwhm.setValue(4.)
        self.flujo.setValue(600.)
        self.fondo.setValue(80.)
        self.lectura.setValue(15.)
        self.ruido.setChecked(True)

    def copiar_adql(self):
        c = self.campo()
        radio = c.radio_consulta(Time(self.fecha,scale="utc"))
        QApplication.clipboard().setText(consulta_adql(c.ra,c.dec,radio,c.limite))
        self.estado.setText(tr("Consulta copiada. Ejecútela en el archivo Gaia ESA y descargue el CSV."))

    def iniciar(self):
        if self.trabajo is not None:
            return
        try:
            campo = self.campo()
            ccd = CCD(self.fwhm.value(),self.flujo.value(),self.fondo.value(),
                      self.lectura.value(),self.ruido.isChecked(),self.semilla.value())
            csv = self.csv.text().strip()
            plan = None
            if (self.flecha.isChecked() and np.isfinite(self.velocidad) and self.velocidad>=0
                    and (self.velocidad==0 or np.isfinite(self.pa_objeto))):
                plan = (self.velocidad,self.pa_objeto,self.minutos.value(),self.radio.value())
            anterior = None
            if (self.ultima is not None and not csv and csv == self.fuente_ultima and
                    self.ultima.carta.campo.ancho == campo.ancho and
                    self.ultima.carta.campo.alto == campo.alto and
                    self.ultima.carta.campo.limite == campo.limite):
                anterior = self.ultima.carta.catalogo
            self.trabajo = TrabajoCarta(campo,self.fecha,self.tierra,csv,ccd,
                                        self.mag,
                                        self.otras.isChecked(),self.trayectoria.isChecked(),
                                        plan,anterior,self)
        except Exception as exc:
            QMessageBox.warning(self,tr("Parámetros de la carta"),str(exc))
            return
        self.controles.setEnabled(False)
        self.generar.setEnabled(False)
        self.png.setEnabled(False)
        self.fits.setEnabled(False)
        self.estado.setText(tr("Consultando Gaia / generando carta…"))
        self.trabajo.listo.connect(self.mostrar)
        self.trabajo.error.connect(self.error)
        self.trabajo.progreso.connect(lambda mensaje: self.estado.setText(tr(mensaje)))
        self.trabajo.finished.connect(self.finalizar)
        self.trabajo.start()

    def mostrar(self,r):
        # Soltar las herramientas activas antes de sustituir los ejes.
        if self.barra_carta.mode == "pan/zoom":
            self.barra_carta.pan()
        elif self.barra_carta.mode == "zoom rect":
            self.barra_carta.zoom()
        self.ultima = r
        self.fuente_ultima = self.csv.text().strip()
        carta,c = r.carta,r.carta.campo
        self.figura.clear()
        ax = self.figura.add_subplot(111)
        ax.set_facecolor("#080b10")
        visibles = carta.visibles
        im = r.imagen
        media = np.median(im)
        escala = max(1.,np.sqrt(max(r.ccd.fondo,0)+r.ccd.lectura**2))
        vmin = media-2*escala if r.ccd.ruido else min(0.,media)
        vmax = max(media+8*escala,float(np.percentile(im,99.9)),float(im.max())*.03)
        ax.imshow(im,origin="lower",cmap="gray",interpolation="nearest",
                  norm=AsinhNorm(linear_width=escala,vmin=vmin,vmax=vmax))
        w = c.wcs()
        # Evitar rótulos superpuestos, especialmente para órbitas lentas.
        # Los puntos se dibujan todos aunque un rótulo no quepa.
        ocupados = [(0.5,0.5)]
        def rotular(txt,x,y,color):
            pos = (x/c.nx,y/c.ny)
            if any(abs(pos[0]-a)<.22 and abs(pos[1]-b)<.055 for a,b in ocupados):
                return
            ocupados.append(pos)
            ax.annotate(txt,(x,y),xytext=(5,5),textcoords="offset points",
                        color=color,fontsize=8,clip_on=True)
        def mostrar_puntos(ra,de):
            x,y = w.world_to_pixel_values(np.asarray(ra)*15,np.asarray(de))
            ok = (x>=-.5)&(x<c.nx-.5)&(y>=-.5)&(y<c.ny-.5)
            return x,y,ok
        if r.marcar_otras and self.resultado.cov_cielo is not None:
            # El contorno se proyecta con la misma WCS (incluidos giro y espejo).
            import astropy.units as u
            from astropy.coordinates import SkyCoord
            xy=puntos_elipse(self.resultado.cov_cielo[self.epoca],n_sigma=3.)
            distancia=np.linalg.norm(xy,axis=1)
            if np.max(distancia)<90*3600:
                centro=SkyCoord(self.ra*u.deg,self.dec*u.deg,frame="icrs")
                contorno=centro.directional_offset_by(np.arctan2(xy[:,0],xy[:,1])*u.rad,distancia*u.arcsec)
                ex,ey=w.world_to_pixel_values(contorno.ra.deg,contorno.dec.deg)
                ax.plot(ex,ey,c="#6ed5ff",ls="--",lw=1.4,zorder=5,label=tr("Elipse 3σ"))
        elif r.marcar_otras:
            inds = np.arange(len(self.resultado.nombres))
            x,y,ok = mostrar_puntos(self.resultado.tabla["ar"][self.epoca],
                                    self.resultado.tabla["de"][self.epoca])
            ok &= inds!=self.objeto
            if self.resultado.grupo_clones is not None:
                # No convertir los clones en estrellas simuladas: son
                # posiciones alternativas de un mismo objeto.
                variantes=ok & (inds>0)
                ax.scatter(x[variantes],y[variantes],s=12,marker="o",facecolors="none",
                           edgecolors="#6ed5ff",linewidths=.65,alpha=.42,zorder=4)
                if ok[0]:
                    ax.scatter(x[0],y[0],s=90,marker="+",c="#ffc45a",
                               linewidths=1.8,zorder=5)
            else:
                ax.scatter(x[ok],y[ok],s=42,marker="s",facecolors="none",
                           edgecolors="#6ed5ff",linewidths=1)
                for i in np.flatnonzero(ok)[:12]:
                    rotular(self.resultado.nombres[i],x[i],y[i],"#6ed5ff")
        if r.marcar_trayectoria:
            x,y,ok = mostrar_puntos(self.resultado.tabla["ar"][:,self.objeto],
                                    self.resultado.tabla["de"][:,self.objeto])
            ok[self.epoca] = False
            ax.scatter(x[ok],y[ok],s=34,marker="o",facecolors="none",
                       edgecolors="#ffc45a",linewidths=1)
            visibles_ep = np.flatnonzero(ok)
            if len(visibles_ep)<=8:
                for j in visibles_ep:
                    rotular(self.resultado.fechas[j][:16],x[j],y[j],"#ffc45a")
        # Retículo separado del flujo: el símbolo no forma parte del FITS.
        cx,cy = (c.nx-1)/2,(c.ny-1)/2
        # Marcador en unidades de pantalla: conserva su tamaño al ampliar.
        reticulo = MplPath([(-1,0),(-.55,0),(.55,0),(1,0),(0,-1),(0,-.55),(0,.55),(0,1)],
                           [MplPath.MOVETO,MplPath.LINETO]*4)
        # Contorno oscuro: sigue destacándose incluso sobre un CCD luminoso.
        self.reticulo_objeto = tuple(
            ax.plot(cx,cy,marker=reticulo,markersize=self.tam_reticulo.value(),
                    markeredgecolor=color,markeredgewidth=grosor,
                    markerfacecolor="none",linestyle="none",zorder=z)[0]
            for color,grosor,z in (("#080b10",4.8,5),("#ffc45a",2.4,5.1)))
        self.dibujar_movimiento(ax,r)
        sx,sy = c.escalas
        ax.set_xlim(-.5,c.nx-.5)
        ax.set_ylim(-.5,c.ny-.5)
        ax.set_aspect(sy/sx)
        self.marcas_escala(ax,c,w)
        ax.set_xlabel(tr("X (píxeles)"))
        ax.set_ylabel(tr("Y (píxeles)"))
        ax.set_title(tr(f"{self.nombre}  ·  campo {c.ancho:g}′ × {c.alto:g}′\n"
                     f"{self.fecha[:19]} UTC  ·  Gaia DR3  G ≤ {c.limite:g}"),fontsize=10)
        self.barra_carta.update()
        self.barra_carta.push_current()
        self.barra_carta.setEnabled(True)
        self.canvas.draw_idle()
        pm_falta = np.count_nonzero(visibles & ~(np.isfinite(carta.catalogo.pmra)&np.isfinite(carta.catalogo.pmdec)))
        info = tr(f"{carta.catalogo.origen} · {visibles.sum()} fuentes visibles · {pm_falta} sin PM.")
        info += tr(" · CCD idealizada, en electrones.")
        if r.simular_objeto:
            info += tr(" Objeto simulado con V≈G.")
        else:
            info += tr(" Magnitud del objeto no disponible; se muestra su retículo sin simular flujo.")
        if r.marcar_otras and self.resultado.grupo_clones is not None:
            info += tr(" Puntos azules: posiciones alternativas, no estrellas.")
        if r.marcar_otras and self.resultado.cov_cielo is not None:
            info += tr(" Contorno celeste: elipse 3σ de propagación lineal.")
        self.estado.setText(info)

    def actualizar_reticulo(self, tamano):
        """Cambiar sólo la representación, respetando el zoom y la consulta Gaia."""
        for linea in self.reticulo_objeto:
            linea.set_markersize(tamano)
        if self.reticulo_objeto:
            self.canvas.draw_idle()

    def marcas_escala(self,ax,c,w):
        """N/E y regla angular que permanecen visibles y a escala al hacer zoom."""
        sx,sy = c.escalas
        inv = np.linalg.inv(w.wcs.cd)
        flechas = []
        for nombre in ("N","E"):
            f = ax.annotate("",xy=(0,0),xytext=(0,0),
                            arrowprops=dict(arrowstyle="-|>",color="white",lw=1.2),zorder=10)
            t = ax.text(0,0,nombre,color="white",ha="center",va="center",fontsize=10,zorder=10)
            flechas.append((f,t))
        regla, = ax.plot([],[],color="white",lw=2,zorder=10)
        rotulo = ax.text(0,0,"",color="white",ha="center",fontsize=9,zorder=10)

        def actualizar(_=None):
            x0,x1 = ax.get_xlim()
            y0,y1 = ax.get_ylim()
            ancho,alto = x1-x0,y1-y0
            if ancho<=0 or alto<=0:
                return
            base = np.array([x0+.16*ancho,y0+.83*alto])
            flecha = min(ancho*sx,alto*sy)*.08/3600
            for (f,t),v in zip(flechas,([0,flecha],[flecha,0])):
                extremo = base+inv@v
                f.xy = extremo
                f.set_position(base)
                t.set_position(base+1.28*(extremo-base))
            objetivo = min(ancho*sx,alto*sy)/8  # arcsec
            orden = 10.**np.floor(np.log10(objetivo))
            longitud = max(k*orden for k in (1,2,5) if k*orden<=objetivo*(1+1e-12))
            px = longitud/sx
            xb,yb = x0+.06*ancho,y0+.06*alto
            regla.set_data([xb,xb+px],[yb,yb])
            rotulo.set_position((xb+px/2,yb+.025*alto))
            rotulo.set_text(f"{longitud/60:g}′" if longitud>=60 and longitud%60==0
                            else f"{longitud:g}″")

        ax.callbacks.connect("xlim_changed",actualizar)
        ax.callbacks.connect("ylim_changed",actualizar)
        actualizar()

    def dibujar_movimiento(self, ax, r):
        mov = r.movimiento
        if mov is None:
            self.estado_mov.setText(tr("Movimiento no disponible o desactivado."))
            self.estado_mov.setToolTip("")
            self.estado_mov.setStyleSheet("")
            return
        c = r.carta.campo
        velocidad,pa,minutos,radio = r.plan
        delta = mov.fin-mov.inicio
        longitud = np.linalg.norm(delta/np.array([c.nx,c.ny]))
        color = "#ffc45a"
        modo_direccion = False
        if velocidad > 0 and longitud > 0:
            # Si la trayectoria subpíxel no permite ver la dirección,
            # usar una flecha discontinua de dirección y marcar el fin real.
            modo_direccion = longitud < .045
            fin_flecha = mov.inicio + delta*(.10/longitud) if modo_direccion else mov.fin
            if mov.recortado and not modo_direccion:
                fin_flecha = mov.inicio + .995*delta
            ax.annotate("",xy=fin_flecha,xytext=mov.inicio,zorder=6,
                        arrowprops=dict(arrowstyle="-|>",color=color,linewidth=1.8,
                                        linestyle="--" if modo_direccion else "-",
                                        shrinkA=0,shrinkB=0,mutation_scale=13))
            if modo_direccion:
                ax.scatter(*mov.fin,s=64,marker="D",facecolors="none",
                           edgecolors=color,linewidths=1.5,zorder=6)
            # Rótulo hacia el interior, de modo que no quede cortado al salir.
            punto = mov.inicio + (fin_flecha-mov.inicio)*.82
            etiqueta = tr("PA (sin escala)") if modo_direccion else f"+{mov.minutos:.1f} min"
            derecha = punto[0]<.75*c.nx and (not modo_direccion or delta[0]>=0)
            ax.annotate(etiqueta,punto,xytext=(5 if derecha else -5,8),textcoords="offset points",
                        color=color,fontsize=8,ha="left" if derecha else "right",
                        bbox=dict(facecolor="#080b10",alpha=.75,edgecolor="none",pad=1.5),
                        annotation_clip=True,zorder=7)
        # Destacar estrellas que podrían mezclarse con el asteroide.
        ids = mov.indices[r.carta.visibles[mov.indices]]
        if ids.size:
            ax.scatter(r.carta.x[ids],r.carta.y[ids],s=100,marker="D",facecolors="none",
                       edgecolors="#ff92e2",linewidths=1.4,zorder=8)
        msg = f"Mov. {velocidad:.2f}″/min"
        if np.isfinite(pa):
            msg += f" · PA {pa:.1f}°"
        msg += tr(f" · extrapolación {mov.minutos:.1f} min (velocidad constante, PA inicial)")
        if mov.recortado:
            msg += tr(" · sale del campo")
        if modo_direccion:
            msg += tr(" · flecha direccional sin escala")
        if len(mov.indices):
            msg += tr(f" · {len(mov.indices)} aproximación(es) a ≤{radio:g}″.")
            orden = np.argsort(mov.distancias)
            i = orden[0]
            j = mov.indices[i]
            msg += (tr(f" Mínima: {mov.distancias[i]:.2f}″ en +{mov.tiempos[i]:.1f} min"
                    f" (G={r.carta.catalogo.mag[j]:.1f})."))
            detalle = "\n".join(
                tr(f"Gaia {r.carta.catalogo.source_id[j]}: G={r.carta.catalogo.mag[j]:.2f}, "
                f"+{t:.2f} min, separación {d:.2f}″")
                for j,t,d in zip(mov.indices[:100],mov.tiempos[:100],mov.distancias[:100]))
            self.estado_mov.setToolTip(tr("Fuentes marcadas con rombos.\n")+detalle)
            self.estado_mov.setStyleSheet("font-weight: bold;")
        else:
            msg += tr(f" · Sin fuentes consultadas a ≤{radio:g}″ del arco visible.")
            self.estado_mov.setToolTip(tr("No garantiza ausencia de estrellas o de errores en la efeméride."))
            self.estado_mov.setStyleSheet("")
        self.estado_mov.setText(msg)

    def error(self,mensaje):
        self.estado.setText(tr("No se pudo generar una carta nueva."))
        QMessageBox.warning(self,tr("Carta estelar"),mensaje)

    def finalizar(self):
        self.controles.setEnabled(True)
        self.generar.setEnabled(True)
        self.png.setEnabled(self.ultima is not None)
        self.fits.setEnabled(self.ultima is not None)
        self.trabajo.deleteLater()
        self.trabajo = None

    def exportar_png(self):
        ruta,_ = QFileDialog.getSaveFileName(self,tr("Guardar carta"),"carta_estelar.png","PNG (*.png)")
        if ruta:
            try:
                if not ruta.lower().endswith(".png"):
                    ruta += ".png"
                self.figura.savefig(ruta,dpi=180)
            except Exception as exc:
                QMessageBox.warning(self,tr("No se pudo guardar"),str(exc))

    def exportar_fits(self):
        r = self.ultima
        if r is None:
            return
        ruta,_ = QFileDialog.getSaveFileName(self,tr("Guardar CCD simulada"),"ccd_simulada.fits","FITS (*.fits)")
        if ruta:
            try:
                if Path(ruta).suffix.lower() not in (".fits",".fit",".fts"):
                    ruta += ".fits"
                guardar_fits(ruta,r.carta,r.imagen,r.ccd,objeto_simulado=r.simular_objeto,nombre=self.nombre)
            except Exception as exc:
                QMessageBox.warning(self,tr("No se pudo guardar"),str(exc))

    def closeEvent(self,event):
        if self.trabajo is not None:
            QMessageBox.information(self,tr("Consulta en curso"),tr("Espere a que termine la consulta Gaia."))
            event.ignore()
        else:
            event.accept()
