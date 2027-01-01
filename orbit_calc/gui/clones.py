"""Vista panorámica de una nube de clones ya propagada."""
from .idioma import tr
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QPushButton
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from orbit_calc.clones import offsets_cielo
from orbit_calc.incertidumbre import puntos_elipse, semiejes_cielo


class VentanaNubeClones(QDialog):
    def __init__(self,resultado,epoca=0,parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resultado=resultado
        self.setWindowTitle(tr("orbit_calc — Incertidumbre orbital / clones"))
        self.resize(820,640)
        l=QVBoxLayout(self)
        sol=resultado.solucion_cov or resultado.grupo_clones.solucion
        titulo=QLabel(f"{sol.objeto} · {sol.fuente} · {resultado.sitio}")
        l.addWidget(titulo)
        fila=QHBoxLayout()
        fila.addWidget(QLabel(tr("Fecha UTC")))
        self.fecha=QComboBox()
        self.fecha.addItems(resultado.fechas)
        self.fecha.setCurrentIndex(epoca)
        fila.addWidget(self.fecha,1)
        l.addLayout(fila)
        self.figura=Figure(layout="constrained")
        self.canvas=FigureCanvasQTAgg(self.figura)
        self.barra=NavigationToolbar2QT(self.canvas,self)
        l.addWidget(self.barra)
        l.addWidget(self.canvas,1)
        self.info=QLabel()
        self.info.setWordWrap(True)
        l.addWidget(self.info)
        cerrar=QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        l.addWidget(cerrar)
        self.fecha.currentIndexChanged.connect(self.dibujar)
        self.dibujar(epoca)

    def dibujar(self,i):
        if self.resultado.cov_cielo is not None:
            self.dibujar_elipse(i)
            return
        ar,de=(self.resultado.tabla[k][i] for k in ("ar","de"))
        x,y=offsets_cielo(ar,de)
        maximo=max(np.max(np.abs(x)),np.max(np.abs(y)))
        escala,unidad=(60,"″") if maximo<2 else ((1/60,"°") if maximo>120 else (1,"′"))
        self.figura.clear()
        ax=self.figura.add_subplot(111)
        ax.scatter(x[1:]*escala,y[1:]*escala,s=12,c="#377eb8",alpha=.5,
                   linewidths=0,label=tr("Clones"))
        ax.scatter(0,0,s=130,marker="+",color="#111111",linewidths=2,label="Nominal",zorder=5)
        ax.set_xlabel(tr(f"Offset Este ({unidad})"))
        ax.set_ylabel(tr(f"Offset Norte ({unidad})"))
        ax.invert_xaxis()
        ax.set_aspect("equal",adjustable="datalim")
        ax.grid(alpha=.24)
        ax.legend(loc="best")
        ax.set_title(tr("Posiciones relativas al nominal"))
        # Cuantiles de separación esférica, no de x/y euclídeos para grandes arcos.
        aa=np.deg2rad(ar*15); dd=np.deg2rad(de)
        z=np.stack((np.cos(dd)*np.cos(aa),np.cos(dd)*np.sin(aa),np.sin(dd)),axis=-1)
        ang=np.rad2deg(np.arctan2(np.linalg.norm(np.cross(z[1:],z[0]),axis=-1),z[1:]@z[0]))*60
        r50,r95,rmax=np.quantile(ang,[.5,.95,1])*escala
        self.info.setText(tr(f"{len(x)-1} clones · separaciones respecto al nominal: "
                          f"mediana {r50:.3g}{unidad}, percentil 95 {r95:.3g}{unidad}, máximo {rmax:.3g}{unidad}. "
                          "Cuantiles empíricos de esta muestra local, no garantía de cobertura."))
        self.barra.update()
        self.canvas.draw_idle()

    def dibujar_elipse(self,i):
        C=self.resultado.cov_cielo[i]
        puntos=puntos_elipse(C,n_sigma=3.)
        a,b,pa=semiejes_cielo(C)
        maximo=3*a
        escala,unidad=(1,"″") if maximo<120 else ((1/3600,"°") if maximo>7200 else (1/60,"′"))
        self.figura.clear()
        ax=self.figura.add_subplot(111)
        ax.plot(puntos[:,0]*escala,puntos[:,1]*escala,color="#0072B2",lw=1.8,label=tr("Elipse 3σ"))
        ax.scatter(0,0,s=130,marker="+",color="#111111",linewidths=2,label="Nominal",zorder=5)
        ax.set_xlabel(tr(f"Offset Este ({unidad})"))
        ax.set_ylabel(tr(f"Offset Norte ({unidad})"))
        ax.invert_xaxis()
        ax.set_aspect("equal",adjustable="datalim")
        ax.grid(alpha=.24)
        ax.legend(loc="best")
        ax.set_title(tr("Propagación lineal de la covarianza"))
        orientacion=f"{pa:.2f}°" if np.isfinite(pa) else tr("indefinido (circular)")
        self.info.setText(tr(f"Semiejes 1σ: {a:.4g}″ y {b:.4g}″ · PA {orientacion}. "
                          "Elipse 3σ de la aproximación local, no una garantía de cobertura."))
        self.barra.update()
        self.canvas.draw_idle()
