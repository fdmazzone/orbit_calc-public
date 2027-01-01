"""Ventana de entrada a los tres programas de orbit_calc."""
from .idioma import tr
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication, QGridLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from ..configuracion import RAIZ, cargar_configuracion
from orbit_calc_rutas import CONGELADO, ruta_manual
from .configuracion import VentanaConfiguracion


class VentanaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("orbit_calc 3.0")
        self.resize(650, 430)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(15)
        titulo = QLabel("orbit_calc 3.0")
        fuente = QFont(titulo.font())
        fuente.setPointSize(24)
        fuente.setBold(True)
        titulo.setFont(fuente)
        layout.addWidget(titulo)
        subtitulo = QLabel(tr("Herramientas para la observación de asteroides"))
        layout.addWidget(subtitulo)
        grilla = QGridLayout()
        grilla.setVerticalSpacing(14)
        for fila, (nombre, descripcion, script) in enumerate((
                (tr("Efemérides"), tr("Posiciones perturbadas, incertidumbre y cartas estelares."), "gui_efemerides.py"),
                (tr("Filtro"), tr("Selección de objetivos a partir de MPCORB."), "gui_filtro.py"),
                (tr("Períodos"), tr("Análisis de curvas de luz y períodos de rotación."), "gui_periodos.py"))):
            boton = QPushButton(nombre)
            boton.setMinimumHeight(48)
            boton.setMinimumWidth(135)
            boton.clicked.connect(lambda _, script=script: self.abrir_programa(script))
            grilla.addWidget(boton, fila, 0)
            detalle = QLabel(descripcion)
            detalle.setWordWrap(True)
            grilla.addWidget(detalle, fila, 1)
        boton = QPushButton(tr("Configuración"))
        boton.setMinimumHeight(48)
        boton.clicked.connect(self.configurar)
        grilla.addWidget(boton, 3, 0)
        detalle = QLabel(tr("Observatorio, cámara, catálogos y actualización de MPCORB."))
        detalle.setWordWrap(True)
        grilla.addWidget(detalle, 3, 1)
        grilla.setColumnStretch(1, 1)
        layout.addLayout(grilla)
        layout.addStretch()
        self.estado = QLabel()
        self.estado.setWordWrap(True)
        layout.addWidget(self.estado)
        manual = QPushButton(tr("Manual de usuario"))
        manual.clicked.connect(self.abrir_manual)
        layout.addWidget(manual)
        cerrar = QPushButton(tr("Salir"))
        cerrar.clicked.connect(self.close)
        layout.addWidget(cerrar)
        self.actualizar_estado()

    def actualizar_estado(self):
        c = cargar_configuracion()
        if c.modo_sitio=="mpc":
            sitio = c.codigo_mpc + (" — "+c.observatorio if c.observatorio else "")
        elif c.modo_sitio=="manual":
            sitio = c.observatorio or f"{c.latitud:.4f}°, {c.longitud:.4f}°"
        else:
            sitio = tr("Geocentro")
        avisos = []
        if not Path(c.catalogo).is_file():
            avisos.append(tr("Falta el catálogo MPCORB"))
        if not Path(c.kernel).is_file():
            avisos.append(tr("Falta el kernel JPL"))
        self.estado.setText(tr("Observador: ")+(c.observador or tr("sin configurar"))+
                            tr(" · Sitio: ")+sitio+("\n"+" · ".join(avisos) if avisos else ""))

    def configurar(self):
        VentanaConfiguracion(self).exec()
        self.actualizar_estado()

    def abrir_programa(self, script):
        # Procesos independientes: conservan el mismo entorno Python y
        # configuración guardada sin acoplar sus ciclos Qt o cálculos.
        args = ["--modulo", script.removeprefix("gui_").removesuffix(".py")]
        if not CONGELADO:
            args.insert(0, str(RAIZ/"gui_orbit_calc.py"))
        ok, _ = QProcess.startDetached(sys.executable, args)
        if not ok:
            QMessageBox.warning(self, "Error", tr(f"No se pudo iniciar {script}"))

    def abrir_manual(self):
        ruta = ruta_manual()
        if not ruta.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(ruta))):
            QMessageBox.warning(self, "Manual", tr(f"No se pudo abrir {ruta}"))


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("orbit_calc")
    ventana = VentanaPrincipal()
    ventana.show()
    return app.exec()
