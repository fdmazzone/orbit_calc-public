"""Ventana de búsqueda de períodos y curvas de luz plegadas."""
from .idioma import tr
import sys
import math
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
    QHBoxLayout,
    QSplitter, QVBoxLayout, QWidget,
)

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

from ..periodos import (
    ORDEN_FOURIER_PREDETERMINADO, buscar_periodos, cargar_sesiones_periodos, importar_sesion_fotometrica,
    quitar_mediciones_repetidas, corregir_sesiones, exportar_curva_csv,
)
from ..graficos_periodos import dibujar_periodos
from ..jpl import JPL
from ..configuracion import cargar_configuracion
from .servicio import DATOS, seleccionar_elementos


@dataclass(frozen=True)
class ConfiguracionFotometrica:
    objeto: str = ""
    catalogo: str = str(DATOS / "mpcorb.npy")
    kernel: str = str(DATOS / "de440s.bsp")
    escala: str = "utc"
    tiempo_luz: bool = True
    distancias: bool = True
    fase: bool = True
    G: float | None = None
    geocentrico: bool = False


class DialogoCorrecciones(QDialog):
    def __init__(self, configuracion, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Correcciones fotométricas y de tiempo"))
        self.resize(580, 360)
        self.configuracion = None
        layout = QVBoxLayout(self)
        aviso = QLabel(tr("Indicá el asteroide de todas las sesiones y la escala de sus JD originales. "
                       "En modo topocéntrico cada sesión necesita su código MPC; 500 indica el geocentro. "
                       "No apliques de nuevo reducciones que ya estén hechas."))
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        form = QFormLayout()
        self.objeto = QLineEdit(configuracion.objeto)
        self.objeto.setPlaceholderText(tr("Número, nombre o código MPC, ej. 2699"))
        form.addRow(tr("Asteroide"), self.objeto)
        self.catalogo = QLineEdit(configuracion.catalogo)
        self.kernel = QLineEdit(configuracion.kernel)
        for etiqueta, campo, filtro in (
                (tr("Catálogo"), self.catalogo, tr("Catálogo (*.npy *.parquet *.mat);;Todos (*)")),
                (tr("Kernel JPL"), self.kernel, tr("SPK (*.bsp);;Todos (*)"))):
            fila = QHBoxLayout()
            fila.addWidget(campo)
            boton = QPushButton("…")
            boton.clicked.connect(lambda _, c=campo, f=filtro: self.elegir(c, f))
            fila.addWidget(boton)
            form.addRow(etiqueta, fila)
        self.escala = QComboBox()
        self.escala.addItems(["UTC", "TT", "TDB"])
        self.escala.setCurrentText(configuracion.escala.upper())
        form.addRow(tr("Escala de los JD"), self.escala)
        self.luz = QCheckBox(tr("Tiempo de luz: JD TDB de emisión"))
        self.distancias = QCheckBox(tr("Magnitud reducida a distancias unitarias"))
        self.fase = QCheckBox(tr("Magnitud a fase cero (H-G)"))
        for control, valor in ((self.luz, configuracion.tiempo_luz),
                               (self.distancias, configuracion.distancias),
                               (self.fase, configuracion.fase)):
            control.setChecked(valor)
            form.addRow(control)
        self.geocentro = QCheckBox(tr("Usar el geocentro para todas las sesiones (GJD / códigos locales)"))
        self.geocentro.setChecked(configuracion.geocentrico)
        form.addRow(self.geocentro)
        fila_g = QHBoxLayout()
        self.g_mpc = QCheckBox(tr("Usar G del catálogo"))
        self.g_mpc.setChecked(configuracion.G is None)
        self.g = QDoubleSpinBox()
        self.g.setDecimals(4)
        self.g.setRange(-1., 2.)
        self.g.setSingleStep(.05)
        self.g.setValue(.15 if configuracion.G is None else configuracion.G)
        fila_g.addWidget(self.g_mpc)
        fila_g.addWidget(self.g)
        form.addRow(tr("Parámetro G"), fila_g)
        self.fase.toggled.connect(self.actualizar_g)
        self.g_mpc.toggled.connect(self.actualizar_g)
        self.actualizar_g()
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        botones = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        botones.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Aceptar"))
        botones.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        botones.accepted.connect(self.guardar)
        botones.rejected.connect(self.reject)
        layout.addWidget(botones)

    def elegir(self, campo, filtro):
        ruta, _ = QFileDialog.getOpenFileName(self, tr("Seleccionar archivo"), campo.text(), filtro)
        if ruta:
            campo.setText(ruta)

    def actualizar_g(self):
        self.g_mpc.setEnabled(self.fase.isChecked())
        self.g.setEnabled(self.fase.isChecked() and not self.g_mpc.isChecked())

    def guardar(self):
        objeto = self.objeto.text().strip()
        if not objeto or "," in objeto or objeto == "*":
            self.error.setText(tr("Indicá un único asteroide."))
            return
        if not (self.luz.isChecked() or self.distancias.isChecked() or self.fase.isChecked()):
            self.error.setText(tr("Elegí al menos una corrección; para datos ya reducidos, desactivá las correcciones."))
            return
        for campo in (self.catalogo, self.kernel):
            if not Path(campo.text()).is_file():
                self.error.setText(tr(f"No se encuentra {campo.text()}"))
                return
        self.configuracion = ConfiguracionFotometrica(
            objeto, self.catalogo.text(), self.kernel.text(), self.escala.currentText().lower(),
            self.luz.isChecked(), self.distancias.isChecked(), self.fase.isChecked(),
            None if self.g_mpc.isChecked() else self.g.value(), self.geocentro.isChecked())
        self.accept()


class ImportarSesion(QDialog):
    def __init__(self, ruta, parent):
        super().__init__(parent)
        self.ruta = Path(ruta)
        self.sesion = None
        self.setWindowTitle(tr(f"Importar fotometría · {self.ruta.name}"))
        self.resize(700, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Vista previa. Las columnas se cuentan desde 1.")))
        vista = QPlainTextEdit()
        vista.setReadOnly(True)
        with self.ruta.open(encoding="utf-8-sig") as archivo:
            vista.setPlainText("".join(f"{i:>3}  {linea}" for i, linea in
                                       enumerate(islice(archivo, 14), 1)))
        layout.addWidget(vista)

        campos = QFormLayout()
        cfg = cargar_configuracion()
        self.observatorio = QLineEdit(cfg.codigo_mpc if cfg.modo_sitio == "mpc" else "")
        self.observatorio.setMaxLength(3)
        self.observatorio.setPlaceholderText(tr("Ej. I20"))
        self.jd = QSpinBox()
        self.mag = QSpinBox()
        for control in (self.jd, self.mag):
            control.setRange(1, 9999)
        self.mag.setValue(2)
        self.omitir = QSpinBox()
        self.omitir.setRange(0, 999999)
        self.separador = QComboBox()
        for nombre, valor in ((tr("Automático"), None), (tr("Coma"), ","), (tr("Punto y coma"), ";"),
                              (tr("Tabulador"), "\t"), (tr("Espacios"), "")):
            self.separador.addItem(nombre, valor)
        self.decimal = QComboBox()
        self.decimal.addItems([".", ","])
        campos.addRow(tr("Código de observatorio (opcional)"), self.observatorio)
        campos.addRow(tr("Columna del día juliano (JD)"), self.jd)
        campos.addRow(tr("Columna de magnitud del asteroide"), self.mag)
        campos.addRow(tr("Líneas iniciales a omitir"), self.omitir)
        campos.addRow(tr("Separador de columnas"), self.separador)
        campos.addRow(tr("Separador decimal"), self.decimal)
        layout.addLayout(campos)

        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        botones = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        botones.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Importar"))
        botones.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        botones.accepted.connect(self.importar)
        botones.rejected.connect(self.reject)
        layout.addWidget(botones)

    def importar(self):
        try:
            self.sesion = importar_sesion_fotometrica(
                self.ruta, columna_jd=self.jd.value(), columna_mag=self.mag.value(),
                observatorio=self.observatorio.text(), lineas_omitidas=self.omitir.value(),
                separador=self.separador.currentData(), decimal=self.decimal.currentText())
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))
        else:
            self.accept()


class CalculoPeriodos(QThread):
    resultado = Signal(object)
    error = Signal(str)
    progreso = Signal(str)
    avance = Signal(object)
    preparada = Signal(object)

    def __init__(self, sesiones, minimo, maximo, orden, offsets, parent,
                 correcciones=None, preparacion=None, rechazo_sigma=None, max_candidatos=30,
                 metodo="cuadrados", huber_delta=None):
        super().__init__(parent)
        self.sesiones = sesiones
        self.intervalo = minimo, maximo
        self.opciones = dict(orden=orden, corregir_offsets=offsets, rechazo_sigma=rechazo_sigma,
                             max_candidatos=max_candidatos, metodo=metodo, huber_delta=huber_delta)
        self.correcciones = correcciones
        self.preparacion = preparacion

    def run(self):
        try:
            sesiones = self.sesiones
            c = self.correcciones
            if c is not None:
                if self.preparacion is None:
                    self.progreso.emit(tr("Calculando geometría, tiempo de luz y correcciones…"))
                    elementos = seleccionar_elementos(c.catalogo, c.objeto)
                    if len(elementos) != 1:
                        raise ValueError(tr("Indicá un único asteroide"))
                    with JPL(c.kernel) as jpl:
                        self.preparacion = corregir_sesiones(
                            sesiones, elementos[0], jpl=jpl, escala=c.escala,
                            tiempo_luz=c.tiempo_luz, distancias=c.distancias, fase=c.fase, G=c.G,
                            geocentrico=c.geocentrico)
                    self.preparada.emit(self.preparacion)
                sesiones = self.preparacion.sesiones
            self.progreso.emit(tr("Calculando el barrido robusto de Huber…")
                               if self.opciones["metodo"] == "huber" else tr("Calculando el barrido de períodos…"))
            resultado = buscar_periodos(sesiones, *self.intervalo, avance=self.avance.emit, **self.opciones)
        except (OSError, ValueError, ArithmeticError, RuntimeError) as exc:
            self.error.emit(str(exc))
        else:
            self.resultado.emit(resultado)


class VentanaPeriodos(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("orbit_calc · Periodos")
        self.resize(1200, 780)
        self.sesiones = ()
        self.calculo = None
        self.resultado = None
        cfg = cargar_configuracion()
        self.configuracion = ConfiguracionFotometrica(catalogo=cfg.catalogo, kernel=cfg.kernel)
        self.preparacion = None
        self.preparacion_resultado = None
        self.resumen_resultado = ""

        archivo = self.menuBar().addMenu("&Archivo")
        self.cargar = archivo.addAction(tr("&Abrir sesiones de Periodos…"), self.cargar_sesiones)
        self.cargar.setShortcut(QKeySequence.StandardKey.Open)
        self.importar = archivo.addAction(tr("&Importar con columnas…"), self.importar_sesion)
        self.exportar = archivo.addAction(tr("&Exportar candidato a CSV…"), self.exportar_candidato)
        self.exportar.setEnabled(False)
        self.exportar_figura = archivo.addAction(tr("Exportar gráfico (PNG/PDF)…"), self.guardar_figura)
        self.exportar_figura.setEnabled(False)
        archivo.addSeparator()
        cerrar = archivo.addAction("&Cerrar", self.close)
        cerrar.setShortcut(QKeySequence.StandardKey.Close)
        ayuda = self.menuBar().addMenu(tr("A&yuda"))
        ayuda.addAction(tr("&Manual de orbit_calc"), self.abrir_manual)

        columnas = QSplitter(Qt.Orientation.Horizontal)
        columnas.setChildrenCollapsible(False)
        self.setCentralWidget(columnas)
        controles, resultados = QWidget(), QWidget()
        controles.setMinimumWidth(275)
        resultados.setMinimumWidth(420)
        columnas.addWidget(controles)
        columnas.addWidget(resultados)
        columnas.setStretchFactor(1, 1)
        columnas.setSizes([300, 900])

        izquierda = QVBoxLayout(controles)
        derecha = QVBoxLayout(resultados)
        izquierda.addWidget(QLabel(tr("Sesiones fotométricas")))
        cabecera = QLabel(tr("Acepta informes fotométricos y sesiones con cabecera histórica (I20 1 3)."))
        cabecera.setWordWrap(True)
        izquierda.addWidget(cabecera)
        self.lista = QListWidget()
        izquierda.addWidget(self.lista, stretch=1)
        self.incidencias = QPlainTextEdit()
        self.incidencias.setReadOnly(True)
        self.incidencias.setMaximumHeight(150)
        self.incidencias.hide()
        izquierda.addWidget(self.incidencias)

        formulario = QFormLayout()
        self.minimo = QDoubleSpinBox()
        self.maximo = QDoubleSpinBox()
        for control, valor in ((self.minimo, 2), (self.maximo, 12)):
            control.setDecimals(4)
            control.setRange(.0001, 100000)
            control.setValue(valor)
        self.orden = QSpinBox()
        self.orden.setRange(1, 10)
        self.orden.setValue(ORDEN_FOURIER_PREDETERMINADO)
        self.offsets = QCheckBox(tr("Ajustar offsets por sesión"))
        self.offsets.setChecked(True)
        self.offsets.setToolTip(tr("Ajusta un desplazamiento aditivo de magnitud (offset) para cada sesión."))
        formulario.addRow(tr("Período mínimo (h)"), self.minimo)
        formulario.addRow(tr("Período máximo (h)"), self.maximo)
        formulario.addRow(tr("Orden de Fourier"), self.orden)
        self.cantidad_candidatos = QSpinBox()
        self.cantidad_candidatos.setRange(1, 1000)
        self.cantidad_candidatos.setValue(30)
        self.cantidad_candidatos.setToolTip(tr("Cantidad de mínimos a mostrar, tras refinar y ordenar todos por el criterio elegido."))
        formulario.addRow(tr("Máx. candidatos"), self.cantidad_candidatos)
        formulario.addRow(self.offsets)
        self.metodo_ajuste = QComboBox()
        self.metodo_ajuste.addItem(tr("Mínimos cuadrados"), "cuadrados")
        self.metodo_ajuste.addItem(tr("Huber (robusto)"), "huber")
        formulario.addRow(tr("Método de ajuste"), self.metodo_ajuste)
        self.huber_auto = QCheckBox("Auto (RMS)")
        self.huber_auto.setChecked(True)
        self.huber_auto.setToolTip(tr("Umbral fijo igual al RMS del mejor ajuste ordinario del barrido completo."))
        self.huber_delta = QDoubleSpinBox()
        self.huber_delta.setDecimals(5)
        self.huber_delta.setRange(.00001, 10.)
        self.huber_delta.setValue(.025)
        self.huber_delta.setSingleStep(.005)
        self.huber_delta.setToolTip(tr("Umbral manual de Huber en magnitudes; no cambia entre candidatos."))
        self.huber_fila = QWidget()
        fila_huber = QHBoxLayout(self.huber_fila)
        fila_huber.setContentsMargins(0, 0, 0, 0)
        fila_huber.addWidget(self.huber_auto)
        fila_huber.addWidget(self.huber_delta)
        self.huber_etiqueta = QLabel(tr("Umbral δ (mag)"))
        formulario.addRow(self.huber_etiqueta, self.huber_fila)
        self.rechazar = QCheckBox(tr("Refinar con rechazo de atípicos"))
        self.rechazo = QDoubleSpinBox()
        self.rechazo.setRange(1., 5.)
        self.rechazo.setDecimals(1)
        self.rechazo.setSingleStep(.1)
        self.rechazo.setValue(1.5)
        self.rechazo.setSuffix(" × RMS")
        self.rechazo.setEnabled(False)
        self.rechazar.toggled.connect(self.actualizar_metodo_ajuste)
        self.rechazar.setToolTip(tr("Una pasada por candidato; el orden de los mínimos se conserva del barrido sin rechazo."))
        fila_rechazo = QHBoxLayout()
        fila_rechazo.addWidget(self.rechazar)
        fila_rechazo.addWidget(self.rechazo)
        formulario.addRow(fila_rechazo)
        self.metodo_ajuste.currentIndexChanged.connect(self.actualizar_metodo_ajuste)
        self.huber_auto.toggled.connect(self.actualizar_metodo_ajuste)
        self.actualizar_metodo_ajuste()
        izquierda.addLayout(formulario)
        self.corregir = QCheckBox(tr("Aplicar correcciones fotométricas y de tiempo"))
        self.corregir.setChecked(False)
        self.corregir.setToolTip(tr("Desactivar para datos ya reducidos o sin necesidad de efemérides"))
        izquierda.addWidget(self.corregir)
        self.configurar = QPushButton(tr("Configurar correcciones…"))
        self.configurar.clicked.connect(self.configurar_correcciones)
        izquierda.addWidget(self.configurar)
        self.detalle_correcciones = QLabel(tr("Sin correcciones: se usan los datos originales."))
        self.detalle_correcciones.setWordWrap(True)
        izquierda.addWidget(self.detalle_correcciones)
        self.corregir.toggled.connect(self.actualizar_correcciones)
        self.buscar = QPushButton(tr("Buscar períodos"))
        self.buscar.setEnabled(False)
        self.buscar.clicked.connect(self.iniciar_busqueda)
        izquierda.addWidget(self.buscar)
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        izquierda.addWidget(cerrar)
        self.estado = QLabel(tr("Abrí o importá sesiones desde el menú Archivo."))
        self.estado.setWordWrap(True)
        self.estado.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.estado.setMinimumHeight(44)
        self.estado.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        derecha.addWidget(self.estado)
        self.barra_progreso = QProgressBar()
        self.barra_progreso.setRange(0, 0)
        self.barra_progreso.setTextVisible(True)
        self.barra_progreso.setToolTip(tr("Avance de la etapa actual, no del tiempo total de ejecución."))
        self.barra_progreso.hide()
        derecha.addWidget(self.barra_progreso)
        self.etiqueta_candidatos = QLabel(tr("Candidatos (orden del barrido) · elegí uno para ver su curva"))
        derecha.addWidget(self.etiqueta_candidatos)
        self.candidatos = QListWidget()
        self.candidatos.setMaximumHeight(105)
        self.candidatos.currentRowChanged.connect(self.mostrar_candidato)
        derecha.addWidget(self.candidatos)
        self.figura = Figure(layout="constrained")
        self.lienzo = FigureCanvasQTAgg(self.figura)
        fila_graficos = QHBoxLayout()
        fila_graficos.addWidget(NavigationToolbar2QT(self.lienzo, self))
        fila_graficos.addStretch()
        self.barras_grafico = QComboBox()
        self.barras_grafico.addItem(tr("Barras de residuos"), "residuos")
        self.barras_grafico.addItem(tr("Incertidumbre informada"), "incertidumbres")
        self.barras_grafico.addItem(tr("Sin barras"), "ninguna")
        self.barras_grafico.setToolTip(tr("Residuos: ±|residuo|/2 alrededor del punto (como MATLAB), no una incertidumbre. "
                                      "La segunda opción usa exclusivamente los errores fotométricos del archivo."))
        self.barras_grafico.currentIndexChanged.connect(lambda _: self.mostrar_candidato(self.candidatos.currentRow()))
        fila_graficos.addWidget(self.barras_grafico)
        self.abrir_grafico = QPushButton(tr("Abrir gráfico…"))
        self.abrir_grafico.setEnabled(False)
        self.abrir_grafico.setToolTip(tr("Abrir una vista ampliable en una ventana independiente"))
        menu_graficos = QMenu(self.abrir_grafico)
        for vista, etiqueta in (("curva", tr("Curva de luz")), ("barrido", tr("Barrido de períodos")),
                                ("histograma", tr("Histograma de residuos"))):
            menu_graficos.addAction(etiqueta, lambda _=False, v=vista: self.abrir_vista_grafica(v))
        self.abrir_grafico.setMenu(menu_graficos)
        fila_graficos.addWidget(self.abrir_grafico)
        derecha.addLayout(fila_graficos)
        derecha.addWidget(self.lienzo, stretch=1)

    def actualizar_metodo_ajuste(self):
        robusto = self.metodo_ajuste.currentData() == "huber"
        libre = self.calculo is None
        self.huber_etiqueta.setVisible(robusto)
        self.huber_fila.setVisible(robusto)
        self.huber_auto.setEnabled(libre and robusto)
        self.huber_delta.setEnabled(libre and robusto and not self.huber_auto.isChecked())
        self.rechazar.setEnabled(libre and not robusto)
        self.rechazo.setEnabled(libre and not robusto and self.rechazar.isChecked())

    def abrir_manual(self):
        from orbit_calc_rutas import ruta_manual
        ruta = ruta_manual()
        if not ruta.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(ruta))):
            self.estado.setText(tr(f"No se pudo abrir el manual: {ruta}"))

    def cargar_sesiones(self):
        rutas, _ = QFileDialog.getOpenFileNames(
            self, tr("Abrir sesiones de Periodos"), "", tr("Fotometría (*.txt *.csv *.dat);;Todos (*)"))
        if not rutas:
            return
        sesiones, incidencias = cargar_sesiones_periodos(rutas)
        self.mostrar_incidencias(incidencias)
        if sesiones:
            self.cambiar_sesiones(sesiones)
        else:
            self.estado.setText(tr("Ningún archivo de la selección se pudo cargar. Revisá el detalle."))

    def importar_sesion(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, tr("Importar sesión fotométrica"), "", tr("Fotometría (*.txt *.csv *.dat *.tsv);;Todos (*)"))
        if not ruta:
            return
        try:
            dialogo = ImportarSesion(ruta, self)
        except (OSError, ValueError) as exc:
            self.estado.setText(str(exc))
            return
        if dialogo.exec() == QDialog.DialogCode.Accepted:
            sesion, repetidas, discrepancias = quitar_mediciones_repetidas(
                dialogo.sesion, self.sesiones)
            incidencias = []
            if repetidas:
                incidencias.append(tr(f"{sesion.nombre}: {repetidas} mediciones repetidas, omitidas."))
            if discrepancias:
                incidencias.append(tr(f"{sesion.nombre}: {discrepancias} fechas coinciden con "
                                   "magnitudes distintas. Se conservaron para revisión."))
            self.mostrar_incidencias(incidencias)
            if sesion.jd.size:
                self.cambiar_sesiones((*self.sesiones, sesion))
            else:
                self.estado.setText(tr("Sesión duplicada. No se agregó al análisis."))

    def mostrar_incidencias(self, incidencias):
        if incidencias:
            self.incidencias.setPlainText(tr("Incidencias de la última carga\n") + "\n".join(incidencias))
        else:
            self.incidencias.clear()
        self.incidencias.setVisible(bool(incidencias))

    def cambiar_sesiones(self, sesiones):
        from dataclasses import replace
        self.sesiones = sesiones
        objetos = {s.objeto for s in sesiones if s.objeto}
        if len(objetos) == 1 and all(s.objeto for s in sesiones):
            # Se reconoció la designación en los informes fotométricos. Se propone
            # el geocentro y el usuario decide si activar las correcciones.
            objeto = next(iter(objetos))
            numero = objeto.split(")", 1)[0].lstrip("(")
            self.configuracion = replace(self.configuracion, objeto=numero if numero.isdecimal() else objeto,
                                         escala="utc", geocentrico=True)
            self.actualizar_correcciones()
        self.preparacion = None
        self.lista.clear()
        for s in sesiones:
            if s.objeto and s.observador:
                from ..graficos_periodos import _fecha_sesion
                item = QListWidgetItem(f"{s.observatorio} {_fecha_sesion(s, 'utc')} · {len(s.jd)}")
            else:
                item = QListWidgetItem(tr(f"{s.nombre} · {len(s.jd)} mediciones"))
            item.setToolTip(s.nombre)
            self.lista.addItem(item)
        self.figura.clear()
        self.lienzo.draw_idle()
        self.resultado = None
        self.preparacion_resultado = None
        self.exportar.setEnabled(False)
        self.exportar_figura.setEnabled(False)
        self.abrir_grafico.setEnabled(False)
        self.candidatos.clear()
        self.buscar.setEnabled(self.calculo is None)
        total = sum(len(s.jd) for s in sesiones)
        self.estado.setText(tr(f"{len(sesiones)} sesiones cargadas · {total} mediciones."))

    def configurar_correcciones(self):
        dialogo = DialogoCorrecciones(self.configuracion, self)
        if dialogo.exec() == QDialog.DialogCode.Accepted:
            if dialogo.configuracion != self.configuracion:
                self.preparacion = None
            self.configuracion = dialogo.configuracion
            self.corregir.setChecked(True)
            self.actualizar_correcciones()

    def actualizar_correcciones(self):
        c = self.configuracion
        if not self.corregir.isChecked():
            texto = tr("Sin correcciones: se usan los datos originales.")
        elif not c.objeto:
            texto = tr("Configurá el asteroide y las correcciones.")
        else:
            partes = ["geocentro" if c.geocentrico else "", "luz" if c.tiempo_luz else "", "distancias" if c.distancias else "",
                      tr("fase H-G") if c.fase else ""]
            texto = f"{c.objeto} · {c.escala.upper()} → TDB · " + ", ".join(p for p in partes if p)
        self.detalle_correcciones.setText(texto)

    def iniciar_busqueda(self):
        if self.corregir.isChecked() and not self.configuracion.objeto:
            self.configurar_correcciones()
            if not self.configuracion.objeto:
                return
        self.buscar.setEnabled(False)
        self.cargar.setEnabled(False)
        self.importar.setEnabled(False)
        self.corregir.setEnabled(False)
        self.configurar.setEnabled(False)
        self.metodo_ajuste.setEnabled(False)
        self.huber_auto.setEnabled(False)
        self.huber_delta.setEnabled(False)
        self.rechazar.setEnabled(False)
        self.rechazo.setEnabled(False)
        self.resultado = None
        self.preparacion_resultado = None
        self.exportar.setEnabled(False)
        self.exportar_figura.setEnabled(False)
        self.abrir_grafico.setEnabled(False)
        self.candidatos.clear()
        self.figura.clear()
        self.lienzo.draw_idle()
        self.estado.setText(tr("Preparando la búsqueda…"))
        self.barra_progreso.setRange(0, 0)
        self.barra_progreso.setFormat("%p%")
        self.barra_progreso.show()
        c = self.configuracion if self.corregir.isChecked() else None
        self.resumen_resultado = tr("Datos originales") if c is None else ""
        metodo = self.metodo_ajuste.currentData()
        self.calculo = CalculoPeriodos(self.sesiones, self.minimo.value(), self.maximo.value(),
                                      self.orden.value(), self.offsets.isChecked(), self,
                                      correcciones=c, preparacion=self.preparacion if c else None,
                                      rechazo_sigma=self.rechazo.value() if metodo == "cuadrados" and self.rechazar.isChecked() else None,
                                      max_candidatos=self.cantidad_candidatos.value(),
                                      metodo=metodo,
                                      huber_delta=None if self.huber_auto.isChecked() or metodo != "huber"
                                      else self.huber_delta.value())
        self.calculo.progreso.connect(self.estado.setText)
        self.calculo.avance.connect(self.mostrar_avance)
        self.calculo.preparada.connect(self.guardar_preparacion)
        self.calculo.resultado.connect(self.mostrar_resultado)
        self.calculo.error.connect(self.estado.setText)
        self.calculo.finished.connect(self.finalizar_busqueda)
        self.calculo.start()

    def mostrar_avance(self, avance):
        self.estado.setText(tr(f"Etapa {avance.etapa} de {avance.etapas} · {avance.descripcion}"))
        self.barra_progreso.setRange(0, avance.total)
        self.barra_progreso.setValue(avance.completadas)
        self.barra_progreso.setFormat(f"%p% · %v / %m {avance.unidad}")

    def guardar_preparacion(self, preparada):
        self.preparacion = preparada

    def finalizar_busqueda(self):
        self.calculo.deleteLater()
        self.calculo = None
        self.barra_progreso.hide()
        self.buscar.setEnabled(True)
        self.cargar.setEnabled(True)
        self.importar.setEnabled(True)
        self.corregir.setEnabled(True)
        self.configurar.setEnabled(True)
        self.metodo_ajuste.setEnabled(True)
        self.actualizar_metodo_ajuste()

    def mostrar_resultado(self, resultado):
        if self.corregir.isChecked() and self.preparacion is not None:
            self.resumen_resultado = self.preparacion.resumen
            self.preparacion_resultado = self.preparacion
        self.resultado = resultado
        robusto = resultado.metodo == "huber"
        self.etiqueta_candidatos.setText(tr("Candidatos ordenados por Huber · elegí uno para ver su curva")
                                       if robusto else tr("Candidatos ordenados por RMS del barrido · elegí uno"))
        for (p, e), curva in zip(resultado.candidatos, resultado.curvas):
            sigma = curva.sigma_periodo_h
            incertidumbre = f" ± {sigma:.2g}" if math.isfinite(sigma) else ""
            n = f" · N={int(curva.incluidas.sum())}" if resultado.rechazo_sigma is not None else ""
            criterio = f" · Huber {curva.criterio:.5f} mag" if robusto else ""
            self.candidatos.addItem(f"{p:.6f}{incertidumbre} h{criterio} · RMS {e:.5f} mag{n}")
        self.candidatos.setToolTip(tr("Huber: raíz de dos veces la pérdida media, en mag; RMS ordinario también informado. "
                                   "No se estima sigma robusta del período.") if robusto else
                                   tr("±: error formal local 1σ suponiendo residuos independientes; "
                                   "no representa la incertidumbre entre alias. Si hay rechazo, "
                                   "el orden corresponde al RMS original sin descartes."))
        self.candidatos.setCurrentRow(0)
        self.exportar.setEnabled(True)
        self.exportar_figura.setEnabled(True)
        self.abrir_grafico.setEnabled(True)

    def exportar_candidato(self):
        indice = self.candidatos.currentRow()
        if self.resultado is None or indice < 0:
            return
        ruta, _ = QFileDialog.getSaveFileName(self, tr("Exportar candidato"), "curva_de_luz.csv", "CSV (*.csv)")
        if not ruta:
            return
        try:
            exportar_curva_csv(ruta, self.sesiones, self.resultado, indice,
                               self.preparacion_resultado)
            self.statusBar().showMessage(tr(f"CSV guardado: {ruta}"), 8000)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 12000)

    def resumen_candidato(self, indice):
        """Texto seleccionable, separado de la leyenda del gráfico."""
        resultado = self.resultado
        periodo, rms = resultado.candidatos[indice]
        ajuste = resultado.curvas[indice]
        sigma = ajuste.sigma_periodo_h
        amplitud = float(ajuste.modelo.max()-ajuste.modelo.min())
        n = int(ajuste.incluidas.sum())
        recuento = f"{n}/{len(ajuste.fase)}" if resultado.rechazo_sigma is not None else str(n)
        texto = tr(f"Candidato {indice+1}: {periodo:.6f} h")
        if math.isfinite(sigma):
            texto += tr(f" · σ formal {sigma:.2g} h")
        texto += tr(f" · Amplitud {amplitud:.3f} mag · N = {recuento}")
        if resultado.metodo == "huber":
            texto += (tr(f"\nHuber δ={resultado.huber_delta:.5g} mag · escala {ajuste.criterio:.5f} mag"
                      f" · RMS {rms:.5f} mag"))
        else:
            texto += f" · RMS {rms:.5f} mag"
            if not math.isfinite(sigma):
                texto += tr(" · σ no estimable")
            if resultado.rechazo_sigma is not None:
                texto += tr(f" · Rechazo {resultado.rechazo_sigma:g} × RMS")
        return texto + "\n" + self.resumen_resultado

    def mostrar_candidato(self, indice):
        resultado = self.resultado
        if resultado is None or not 0 <= indice < len(resultado.candidatos):
            return
        self.estado.setText(self.resumen_candidato(indice))
        dibujar_periodos(self.figura, self.sesiones, resultado, indice,
                         self.preparacion_resultado, resumen=False, interactivo=True,
                         barras=self.barras_grafico.currentData())
        self.lienzo.draw_idle()

    def abrir_vista_grafica(self, vista):
        """Ventana no modal: mantiene el candidato que se abrió, para comparar."""
        indice = self.candidatos.currentRow()
        if self.resultado is None or indice < 0:
            return
        nombres = {"curva": tr("Curva de luz"), "barrido": tr("Barrido de períodos"),
                   "histograma": tr("Histograma de residuos")}
        periodo = self.resultado.candidatos[indice][0]
        ventana = QDialog(self)
        ventana.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        ventana.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        ventana.setWindowTitle(tr(f"{nombres[vista]} · Candidato {indice+1} · {periodo:.6f} h"))
        ventana.resize(1000 if vista == "curva" else 840, 580)
        layout = QVBoxLayout(ventana)
        etiqueta = QLabel(self.resumen_candidato(indice))
        etiqueta.setWordWrap(True)
        etiqueta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(etiqueta)
        figura = Figure(layout="constrained")
        lienzo = FigureCanvasQTAgg(figura)
        layout.addWidget(NavigationToolbar2QT(lienzo, ventana))
        layout.addWidget(lienzo, stretch=1)
        dibujar_periodos(figura, self.sesiones, self.resultado, indice,
                         self.preparacion_resultado, vista=vista, resumen=False,
                         interactivo=True, barras=self.barras_grafico.currentData())
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(ventana.close)
        layout.addWidget(cerrar)
        ventana.show()
        lienzo.draw_idle()
        return ventana

    def guardar_figura(self):
        indice = self.candidatos.currentRow()
        if self.resultado is None or indice < 0:
            return
        ruta, filtro = QFileDialog.getSaveFileName(
            self, tr("Exportar gráfico de Períodos"), "curva_de_luz.png",
            "PNG (*.png);;PDF (*.pdf)")
        if not ruta:
            return
        if not Path(ruta).suffix:
            ruta += ".pdf" if filtro.startswith("PDF") else ".png"
        try:
            figura = Figure(figsize=(12, 7.4), layout="constrained")
            dibujar_periodos(figura, self.sesiones, self.resultado, indice,
                             self.preparacion_resultado, barras=self.barras_grafico.currentData())
            figura.savefig(ruta, dpi=200, facecolor="white")
            self.statusBar().showMessage(tr(f"Gráfico guardado: {ruta}"), 8000)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 12000)

    def closeEvent(self, evento):
        if self.calculo is not None:
            evento.ignore()
            self.estado.setText(tr("Esperá a que termine el cálculo para cerrar la ventana."))
        else:
            super().closeEvent(evento)


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    ventana = VentanaPeriodos()
    ventana.show()
    return app.exec()
