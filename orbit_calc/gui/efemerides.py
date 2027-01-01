"""Ventana de Efemérides de orbit_calc 3.0, inspirada en Efemerides.fig."""
from .idioma import tr
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QDateTime, QModelIndex, Qt, QThread, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QSpinBox, QStackedWidget, QTableView, QTimeEdit, QVBoxLayout, QWidget,
)
from orbit_calc import Parametros, ParametrosDOP853
from orbit_calc.configuracion import cargar_configuracion
from orbit_calc.marcos import MARCOS, PLANETAS
from .servicio import DATOS, Solicitud, ConfigClones, calcular, sexagesimal


def _entero(minimo, maximo, valor):
    w = QSpinBox()
    w.setRange(minimo, maximo)
    w.setValue(valor)
    return w


def _decimal(minimo, maximo, valor, decimales=4):
    w = QDoubleSpinBox()
    w.setDecimals(decimales)
    w.setRange(minimo, maximo)
    w.setValue(valor)
    return w


def _panel(titulo, layout):
    w = QGroupBox(titulo)
    w.setLayout(layout)
    return w


class Trabajo(QThread):
    listo = Signal(object)
    error = Signal(str)

    def __init__(self, solicitud, parent=None):
        super().__init__(parent)
        self.solicitud = solicitud

    def run(self):
        try:
            self.listo.emit(calcular(self.solicitud))
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")


class ModeloTabla(QAbstractTableModel):
    def __init__(self, resultado, parent=None):
        super().__init__(parent)
        self.r = resultado
        self.columnas = resultado.columnas

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.r.nombres)*len(self.r.fechas)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columnas)+2

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Vertical:
            return section + 1
        return (tr("Objeto"), tr("Fecha y hora UTC"), *(x[1] for x in self.columnas))[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return (Qt.AlignmentFlag.AlignLeft if col < 2 else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        i, j = divmod(index.row(), len(self.r.fechas))
        if col == 0:
            return self.r.nombres[i]
        if col == 1:
            return self.r.fechas[j]
        clave, _, _, decimales = self.columnas[col-2]
        v = float(self.r.tabla[clave][j, i])
        if clave in ("ar", "de"):
            return sexagesimal(v, horas=clave == "ar")
        return f"{v:.{decimales}f}" if np.isfinite(v) else "--"


class ModeloVectores(QAbstractTableModel):
    def __init__(self, vectores, parent=None):
        super().__init__(parent)
        self.v = vectores

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.v.nombres)*len(self.v.fechas)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 8

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Vertical:
            return section + 1
        return (tr("Cuerpo"), tr("Fecha y hora UTC"), tr("X (UA)"), tr("Y (UA)"), tr("Z (UA)"),
                tr("VX (UA/d)"), tr("VY (UA/d)"), tr("VZ (UA/d)"))[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return (Qt.AlignmentFlag.AlignLeft if col < 2 else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        i, j = divmod(index.row(), len(self.v.fechas))
        if col == 0:
            return self.v.nombres[i]
        if col == 1:
            return self.v.fechas[j]
        v = self.v.pos[j, i, col-2] if col < 5 else self.v.vel[j, i, col-5]
        return f"{v:.12g}"


def configurar_fuente_tabla(tabla):
    # Evitar el fallback de glifos que provocó un SIGSEGV en Fontconfig.
    if sys.platform.startswith("linux"):
        fuente = QFont(tabla.font())
        fuente.setStyleStrategy(fuente.styleStrategy() | QFont.StyleStrategy.NoFontMerging)
        tabla.setFont(fuente)
        tabla.horizontalHeader().setFont(fuente)
        tabla.verticalHeader().setFont(fuente)


class VentanaResultados(QDialog):
    def __init__(self, resultado, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("orbit_calc 3.0 — Datos observacionales"))
        self.resize(1000, 420)
        self.resultado = resultado
        layout = QVBoxLayout(self)
        titulo = QLabel(tr("Efemérides perturbadas — ") + resultado.sitio)
        fuente = QFont(titulo.font())
        fuente.setBold(True)
        titulo.setFont(fuente)
        titulo.setWordWrap(True)
        layout.addWidget(titulo)
        s = resultado.solicitud
        modelo = tr("DE440/DE440s + masas puntuales") + (tr(" + J₂ terrestre") if s.j2_tierra else "") + (tr(" + relatividad solar 1PN") if s.relatividad_solar else "")
        info = QLabel(tr(f"{modelo}\n{(tr('Colocación adaptativa') if s.metodo == 'colocacion' else 'DOP853')} · "
                      f"{len(resultado.nombres)} objeto(s), {len(resultado.fechas)} fecha(s) · {resultado.segundos:.2f} s\n"
                      "AR/DE astrométricas ICRF · horizonte geométrico (sin refracción)"))
        info.setWordWrap(True)
        layout.addWidget(info)
        if s.tipo_cuerpo == "cometa":
            nj=sum(e.fuente=="JPL" for e in resultado.cometas)
            ng=sum(bool(e.marsden and e.marsden.activo and s.desgasificacion) for e in resultado.cometas)
            pendientes=sum(e.modelo_ng=="pendiente" for e in resultado.cometas) if s.desgasificacion else 0
            nota=QLabel(tr(f"m1: magnitud total estimada · Órbitas JPL SBDB: {nj}; MPC: {len(resultado.cometas)-nj} · Marsden activo: {ng}")+(tr(f" · {pendientes} leyes NG pendientes (sólo gravedad)") if pendientes else ""))
            nota.setWordWrap(True)
            layout.addWidget(nota)
        grupo = resultado.grupo_clones
        sol = resultado.solucion_cov or (grupo.solucion if grupo else None)
        if sol is not None:
            texto = (tr(f"{sol.fuente} — {sol.objeto} · solución {sol.identificador}\n"
                     f"Época de covarianza: {sol.epoca.iso} {sol.epoca.scale.upper()}"))
            if sol.consulta_utc:
                origen = tr("Caché local") if sol.procedencia=="cache" else tr("Consulta a JPL")
                fecha = sol.consulta_utc.replace("T"," ").replace("+00:00","")
                texto += "\n" + tr(f"Origen de la solución: {origen} · descarga UTC: {fecha}")
            orb = sol.datos_origen.get("orbit", {})
            if orb.get("first_obs") and orb.get("last_obs"):
                texto += tr(f" · Arco publicado: {orb['first_obs']} a {orb['last_obs']}")
            if grupo is not None:
                texto += tr(f"\n{grupo.cantidad} clones + nominal · semilla {grupo.semilla}")
                texto += tr(" · Muestreo cartesiano local.") if s.clones.cartesiano else tr(" · Muestreo en parámetros originales.")
            else:
                texto += tr("\nPropagación lineal · semiejes a 1σ · PA desde norte hacia este.")
            fuente=QLabel(texto)
            fuente.setWordWrap(True)
            layout.addWidget(fuente)
        self.tabla = QTableView()
        configurar_fuente_tabla(self.tabla)
        self.tabla.setModel(ModeloTabla(resultado, self.tabla))
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tabla.horizontalHeader().setDefaultSectionSize(104)
        self.tabla.setColumnWidth(0, 160)
        self.tabla.setColumnWidth(1, 196)
        self.tabla.setColumnWidth(2, 120)
        self.tabla.setColumnWidth(3, 120)
        layout.addWidget(self.tabla, 1)
        acciones = QHBoxLayout()
        carta = QPushButton(tr("Carta estelar / CCD…"))
        carta.setToolTip(tr("Crear una carta del objeto y la fecha de la fila seleccionada"))
        carta.clicked.connect(self.abrir_carta)
        acciones.addWidget(carta)
        exportar = QPushButton(tr("Exportar CSV…"))
        exportar.clicked.connect(self.exportar)
        acciones.addWidget(exportar)
        if grupo is not None or resultado.cov_cielo is not None:
            nube = QPushButton(tr("Región de incertidumbre…") if grupo is None else tr("Nube de clones…"))
            nube.clicked.connect(self.abrir_nube)
            acciones.addWidget(nube)
        if grupo is not None:
            guardar = QPushButton(tr("Exportar clones NPZ…"))
            guardar.clicked.connect(self.exportar_clones)
            acciones.addWidget(guardar)
        elif resultado.cov_cielo is not None:
            guardar = QPushButton(tr("Exportar covarianzas NPZ…"))
            guardar.clicked.connect(self.exportar_covarianza)
            acciones.addWidget(guardar)
        if resultado.avisos:
            avisos = QPushButton(tr(f"Avisos de cálculo ({len(resultado.avisos)})"))
            avisos.setToolTip(tr("Consultar advertencias de Astropy/ERFA y del cálculo"))
            avisos.clicked.connect(self.mostrar_avisos)
            acciones.addWidget(avisos)
        acciones.addStretch()
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        acciones.addWidget(cerrar)
        layout.addLayout(acciones)

        self.cartas = []
        self.nubes = []

    def abrir_nube(self):
        from .clones import VentanaNubeClones
        indice=self.tabla.currentIndex()
        epoca=indice.row()%len(self.resultado.fechas) if indice.isValid() else 0
        w=VentanaNubeClones(self.resultado,epoca,self)
        self.nubes.append(w)
        w.destroyed.connect(lambda *_,v=w:self.nubes.remove(v) if v in self.nubes else None)
        w.show()

    def exportar_clones(self):
        ruta,_=QFileDialog.getSaveFileName(self,tr("Guardar estado y muestras de la covarianza"),
                                          "clones.npz","NumPy (*.npz)")
        if not ruta:
            return
        if not ruta.lower().endswith(".npz"):
            ruta+=".npz"
        try:
            self.resultado.grupo_clones.exportar_npz(ruta)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,tr("Exportar clones"),str(exc))
            return
        QMessageBox.information(self,tr("Clones exportados"),tr(f"Guardado: {ruta}"))

    def exportar_covarianza(self):
        ruta,_=QFileDialog.getSaveFileName(self,tr("Guardar covarianzas celestes y solución"),
                                          "covarianzas.npz","NumPy (*.npz)")
        if not ruta:
            return
        if not ruta.lower().endswith(".npz"):
            ruta+=".npz"
        try:
            self.resultado.exportar_covarianza_npz(ruta)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,tr("Exportar covarianzas"),str(exc))
            return
        QMessageBox.information(self,tr("Covarianzas exportadas"),tr(f"Guardado: {ruta}"))

    def abrir_carta(self):
        try:
            from .cartas import VentanaCarta
        except ImportError as exc:
            QMessageBox.warning(self, tr("Falta una dependencia"), tr(f"Instale matplotlib en el entorno Python.\n{exc}"))
            return
        indice = self.tabla.currentIndex()
        fila = indice.row() if indice.isValid() else 0
        objeto, epoca = divmod(fila, len(self.resultado.fechas))
        w = VentanaCarta(self.resultado, objeto, epoca, self)
        self.cartas.append(w)
        w.destroyed.connect(lambda *_: self.cartas.remove(w) if w in self.cartas else None)
        w.show()

    def closeEvent(self, evento):
        if any(w.trabajo is not None for w in self.cartas):
            QMessageBox.information(self, tr("Consulta en curso"), tr("Espere a que termine la consulta Gaia."))
            evento.ignore()
            return
        evento.accept()

    def mostrar_avisos(self):
        caja = QMessageBox(self)
        caja.setWindowTitle(tr("Avisos de cálculo"))
        caja.setIcon(QMessageBox.Icon.Warning)
        caja.setText(tr("La precisión puede verse afectada. Consulte los detalles."))
        caja.setDetailedText("\n\n".join(self.resultado.avisos))
        caja.exec()

    def exportar(self):
        ruta, _ = QFileDialog.getSaveFileName(self, tr("Guardar efemérides"), "efemerides.csv", "CSV (*.csv)")
        if not ruta:
            return
        try:
            self.resultado.exportar_csv(ruta)
        except OSError as exc:
            QMessageBox.critical(self, tr("No se pudo guardar"), str(exc))
            return
        QMessageBox.information(self, tr("Efemérides exportadas"), tr(f"CSV guardado en:\n{ruta}\nAR en horas y DE en grados decimales."))


class VentanaVectores(QDialog):
    def __init__(self, vectores, resultado, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("orbit_calc 3.0 — " + vectores.titulo)
        self.resize(1120, 460)
        self.vectores = vectores
        self.resultado = resultado
        layout = QVBoxLayout(self)
        titulo = QLabel(vectores.titulo)
        fuente = QFont(titulo.font())
        fuente.setBold(True)
        titulo.setFont(fuente)
        layout.addWidget(titulo)
        s = resultado.solicitud
        info = (tr(f"{s.kernel.name} · {s.metodo} · {len(vectores.nombres)} cuerpos · "
                f"{len(vectores.fechas)} épocas · {resultado.segundos:.2f} s\n"
                "Estados geométricos: UA, UA/día TDB · fechas UTC · sin tiempo de luz"))
        if vectores.planeta:
            info += tr(f"\nSol en el origen; {vectores.planeta} en +X. V = derivada en el marco rotante.")
        info += tr("\nMarte, planetas exteriores y Plutón: baricentros de sus sistemas.")
        etiqueta = QLabel(info)
        etiqueta.setWordWrap(True)
        layout.addWidget(etiqueta)
        self.tabla = QTableView()
        configurar_fuente_tabla(self.tabla)
        self.tabla.setModel(ModeloVectores(vectores, self.tabla))
        self.tabla.setAlternatingRowColors(True)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tabla.horizontalHeader().setDefaultSectionSize(138)
        self.tabla.setColumnWidth(0, 160)
        self.tabla.setColumnWidth(1, 196)
        layout.addWidget(self.tabla, 1)
        acciones = QHBoxLayout()
        for formato in ("CSV", "NPZ"):
            boton = QPushButton(tr(f"Exportar {formato}…"))
            boton.clicked.connect(lambda _, f=formato: self.exportar(f))
            acciones.addWidget(boton)
        if resultado.avisos:
            avisos = QPushButton(tr(f"Avisos de cálculo ({len(resultado.avisos)})"))
            avisos.clicked.connect(self.mostrar_avisos)
            acciones.addWidget(avisos)
        acciones.addStretch()
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        acciones.addWidget(cerrar)
        layout.addLayout(acciones)

    def mostrar_avisos(self):
        VentanaResultados.mostrar_avisos(self)

    def exportar(self, formato):
        ext = formato.lower()
        nombre = self.vectores.marco
        if self.vectores.planeta:
            nombre += "_" + self.vectores.planeta
        ruta, _ = QFileDialog.getSaveFileName(self, tr("Guardar vectores"),
                                               f"{nombre}.{ext}", f"{formato} (*.{ext})")
        if not ruta:
            return
        if not ruta.lower().endswith("." + ext):
            ruta += "." + ext
        try:
            if formato == "CSV":
                self.vectores.exportar_csv(ruta)
            else:
                self.vectores.exportar_npz(ruta)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, tr("No se pudo guardar"), str(exc))
            return
        QMessageBox.information(self, tr("Vectores exportados"), tr(f"Archivo guardado en:\n{ruta}"))


class VentanaEfemerides(QMainWindow):
    def __init__(self):
        super().__init__()
        cfg = cargar_configuracion()
        self.setWindowTitle(tr("orbit_calc 3.0 — Efemérides"))
        self.resize(820, 640)
        self.trabajo = None
        self.resultados = []
        self.contenido = QWidget()
        self.setCentralWidget(self.contenido)
        raiz = QVBoxLayout(self.contenido)
        raiz.setSpacing(8)

        # Los cuadros iniciales reproducen el orden de Efemerides.fig.
        fechas = QHBoxLayout()
        inicio = QFormLayout()
        ahora = QDateTime.currentDateTimeUtc()
        self.fecha = QDateEdit(ahora.date())
        self.fecha.setDisplayFormat("yyyy-MM-dd")
        self.fecha.setCalendarPopup(True)
        self.hora = QTimeEdit(ahora.time())
        self.hora.setDisplayFormat("HH:mm:ss")
        inicio.addRow(tr("Fecha"), self.fecha)
        inicio.addRow(tr("Hora"), self.hora)
        hoy = QPushButton(tr("Ahora (UTC)"))
        hoy.clicked.connect(self.ahora)
        inicio.addRow("", hoy)
        fechas.addWidget(_panel(tr("Época inicio (UT)"), inicio), 1)
        epocas = QFormLayout()
        self.paso = _decimal(.0001, 1000000, 1)
        self.cantidad = _entero(1, 100000, 10)
        self.unidad = QComboBox()
        for etiqueta, segundos in ((tr("Segundos"), 1), (tr("Minutos"), 60), (tr("Horas"), 3600), (tr("Días"), 86400), (tr("Años julianos (365,25 d)"), 31557600)):
            self.unidad.addItem(etiqueta, segundos)
        self.unidad.setCurrentIndex(3)
        epocas.addRow(tr("Separación"), self.paso)
        epocas.addRow(tr("Cantidad"), self.cantidad)
        epocas.addRow(tr("Unidades de tiempo"), self.unidad)
        fechas.addWidget(_panel(tr("Épocas efemérides"), epocas), 1)
        raiz.addLayout(fechas)

        integracion = QGridLayout()
        self.metodo = QComboBox()
        self.metodo.addItem(tr("Colocación adaptativa"), "colocacion")
        self.metodo.addItem("DOP853 (SciPy)", "dop853")
        integracion.addWidget(QLabel(tr("Método")), 0, 0)
        integracion.addWidget(self.metodo, 0, 1, 1, 3)
        self.parametros = QStackedWidget()
        col = QWidget()
        h = QHBoxLayout(col)
        h.setContentsMargins(0,0,0,0)
        self.orden = _entero(4,16,Parametros().orden)
        self.tol = _entero(12,30,21)
        self.iteraciones = _entero(1,20,Parametros().iter)
        for lbl, w in ((tr("Orden"), self.orden), (tr("Tolerancia 10⁻"), self.tol), (tr("Iteraciones mín."), self.iteraciones)):
            h.addWidget(QLabel(lbl)); h.addWidget(w)
        self.parametros.addWidget(col)
        dop = QWidget()
        h = QHBoxLayout(dop)
        h.setContentsMargins(0,0,0,0)
        self.rtol = _entero(4,13,12)
        self.atol = _entero(6,16,14)
        self.paso_max = _decimal(.001,100,ParametrosDOP853().paso_max,3)
        for lbl,w in (("rtol 10⁻", self.rtol), ("atol 10⁻", self.atol), (tr("Paso máx. (d)"), self.paso_max)):
            h.addWidget(QLabel(lbl)); h.addWidget(w)
        self.parametros.addWidget(dop)
        self.metodo.currentIndexChanged.connect(self.parametros.setCurrentIndex)
        integracion.addWidget(self.parametros, 1, 0, 1, 4)
        self.j2 = QCheckBox(tr("J₂ terrestre"))
        self.j2.setChecked(True)
        self.relatividad = QCheckBox(tr("Relatividad solar 1PN"))
        self.relatividad.setChecked(True)
        integracion.addWidget(self.j2, 2, 1)
        integracion.addWidget(self.relatividad, 2, 2, 1, 2)
        raiz.addWidget(_panel(tr("Método de integración"), integracion))

        salida = QGridLayout()
        self.sitio = QComboBox()
        self.sitio.addItems([tr("Geocentro"), tr("Código MPC"), tr("Coordenadas manuales")])
        self.sitio.setCurrentIndex(cfg.indice_sitio)
        self.codigo = QLineEdit(cfg.codigo_mpc)
        self.codigo.setMaxLength(3)
        self.codigo.setPlaceholderText("I20")
        self.coordenadas = QWidget()
        c = QHBoxLayout(self.coordenadas)
        c.setContentsMargins(0, 0, 0, 0)
        self.lat = _decimal(-90, 90, cfg.latitud, 6)
        self.lon = _decimal(-180,180,cfg.longitud,6)
        self.elev = _decimal(-500,10000,cfg.elevacion,2)
        for lbl,w in (("Lat. (°)",self.lat),("Lon. E (°)",self.lon),("Elev. (m)",self.elev)):
            c.addWidget(QLabel(lbl)); c.addWidget(w)
        self.selector_sitio = QStackedWidget()
        self.selector_sitio.addWidget(QLabel(tr("Sin corrección topocéntrica")))
        fila_codigo = QWidget()
        cod_layout = QHBoxLayout(fila_codigo)
        cod_layout.setContentsMargins(0, 0, 0, 0)
        cod_layout.addWidget(self.codigo)
        cod_layout.addStretch(1)
        self.selector_sitio.addWidget(fila_codigo)
        self.selector_sitio.addWidget(self.coordenadas)
        self.selector_sitio.setCurrentIndex(cfg.indice_sitio)
        self.sitio.currentIndexChanged.connect(self.selector_sitio.setCurrentIndex)
        salida.addWidget(QLabel(tr("Observatorio")),0,0)
        salida.addWidget(self.sitio,0,1)
        salida.addWidget(self.selector_sitio,1,0,1,2)
        self.observacional = QCheckBox(tr("Datos observacionales"))
        self.observacional.setChecked(True)
        self.observacional.toggled.connect(self.sitio.setEnabled)
        self.observacional.toggled.connect(self.selector_sitio.setEnabled)
        salida.addWidget(self.observacional, 2, 0, 1, 2)
        self.marcos = {}
        for i, (clave, etiqueta) in enumerate(MARCOS.items()):
            w = QCheckBox(tr(etiqueta))
            self.marcos[clave] = w
            salida.addWidget(w, 3+i//2, i%2)
        self.planeta = QComboBox()
        for planeta in PLANETAS:
            self.planeta.addItem(tr(planeta), planeta)
        self.planeta.setCurrentIndex(PLANETAS.index("Tierra"))
        self.planeta.setEnabled(False)
        self.marcos["rotante"].toggled.connect(self.planeta.setEnabled)
        salida.addWidget(self.planeta, 5, 1)
        raiz.addWidget(_panel(tr("Opciones de salida"), salida))

        objetos = QGridLayout()
        self.tipo_cuerpo = QComboBox()
        self.tipo_cuerpo.addItem(tr("Asteroides"), "asteroide")
        self.tipo_cuerpo.addItem(tr("Cometas"), "cometa")
        objetos.addWidget(QLabel(tr("Tipo")),0,0)
        objetos.addWidget(self.tipo_cuerpo,0,1)
        self._tipo_anterior = "asteroide"
        self._catalogos_tipo = {"asteroide": cfg.catalogo, "cometa": str(DATOS/"cometas_jpl.npy")}
        self._objetos_tipo = {"asteroide": "1", "cometa": "12P"}
        self.objetos = QLineEdit("1")
        self.objetos.setPlaceholderText("Ceres, 99942, K26Y00N")
        self.objetos.setToolTip(tr("Número MPC, nombre, designación provisional o código compacto. Separe objetos con comas. Use * para todos los objetos de un subconjunto MPCORB guardado con Filtro. Deje vacío para obtener sólo estados del Sistema Solar (sin datos observacionales)."))
        objetos.addWidget(self.objetos,1,0,1,2)
        self.catalogo = QLineEdit(cfg.catalogo)
        objetos.addWidget(QLabel(tr("Catálogo")),2,0)
        f = QHBoxLayout()
        f.addWidget(self.catalogo)
        archivo = QPushButton(tr("Archivo…"))
        archivo.clicked.connect(lambda: self.elegir(self.catalogo, tr("Catálogo cometario (*.npy *.txt *.dat)") if self.tipo_cuerpo.currentData()=="cometa" else tr("Catálogo (*.npy *.parquet *.mat)")))
        f.addWidget(archivo)
        objetos.addLayout(f,2,1)
        self.kernel = QLineEdit(cfg.kernel)
        objetos.addWidget(QLabel("JPL"),3,0)
        f = QHBoxLayout()
        f.addWidget(self.kernel)
        archivo_jpl = QPushButton(tr("Archivo…"))
        archivo_jpl.clicked.connect(lambda: self.elegir(self.kernel, tr("Kernels SPK (*.bsp)")))
        f.addWidget(archivo_jpl)
        objetos.addLayout(f,3,1)
        self.desgasificacion=QCheckBox(tr("Desgasificación (Marsden)"))
        self.desgasificacion.setChecked(True)
        self.desgasificacion.setToolTip(tr("Usa únicamente la ley de actividad verificada en el catálogo local JPL. Puede desactivar para comparar."))
        objetos.addWidget(self.desgasificacion,4,0,1,2)
        raiz.addWidget(_panel(tr("Objeto/s (separados por comas)"), objetos))
        self.desgasificacion.hide()

        botones = QHBoxLayout()
        self.obtener = QPushButton(tr("Obtener efemérides"))
        self.obtener.setDefault(True)
        self.obtener.clicked.connect(self.iniciar)
        self.clones = QPushButton(tr("Incertidumbre…"))
        self.clones.setToolTip(tr("Consultar la covarianza JPL y calcular incertidumbre lineal o por Monte Carlo."))
        self.clones.clicked.connect(self.iniciar_clones)
        self.tipo_cuerpo.currentIndexChanged.connect(self.cambiar_tipo)
        salir = QPushButton(tr("Salir"))
        salir.clicked.connect(self.close)
        botones.addStretch()
        botones.addWidget(self.obtener, 2)
        botones.addWidget(self.clones, 2)
        botones.addWidget(salir, 1)
        botones.addStretch()
        raiz.addLayout(botones)
        self.progreso = QProgressBar()
        self.progreso.setRange(0, 0)
        self.progreso.setTextVisible(False)
        self.progreso.setFixedWidth(100)
        self.progreso.hide()
        self.statusBar().addPermanentWidget(self.progreso)
        self.statusBar().showMessage(tr("Listo"))
        menu = self.menuBar().addMenu(tr("Archivo"))
        cerrar = QAction(tr("Salir"), self)
        cerrar.triggered.connect(self.close)
        menu.addAction(cerrar)
        ayuda = self.menuBar().addMenu(tr("Ayuda"))
        acerca = QAction(tr("Acerca de orbit_calc"), self)
        acerca.triggered.connect(lambda: QMessageBox.about(self, "orbit_calc 3.0", tr("orbit_calc — Fernando Mazzone\nPrimera interfaz de efemérides en Python.")))
        ayuda.addAction(acerca)

    def cambiar_tipo(self):
        anterior=self._tipo_anterior
        self._catalogos_tipo[anterior]=self.catalogo.text()
        self._objetos_tipo[anterior]=self.objetos.text()
        tipo=self.tipo_cuerpo.currentData()
        self._tipo_anterior=tipo
        self.catalogo.setText(self._catalogos_tipo[tipo])
        self.objetos.setText(self._objetos_tipo[tipo])
        self.objetos.setPlaceholderText("12P, C/2025 A1, 3I/ATLAS" if tipo=="cometa" else "Ceres, 99942, K26Y00N")
        self.objetos.setToolTip(tr("Separe designaciones o nombres con comas; * selecciona todo el catálogo. Las épocas se agrupan automáticamente."))
        self.clones.setEnabled(tipo=="asteroide")
        self.desgasificacion.setVisible(tipo=="cometa")

    def ahora(self):
        ahora = QDateTime.currentDateTimeUtc()
        self.fecha.setDate(ahora.date())
        self.hora.setTime(ahora.time())

    def elegir(self, widget, filtro):
        ruta, _ = QFileDialog.getOpenFileName(self, tr("Seleccionar archivo"), widget.text(), filtro)
        if ruta:
            widget.setText(ruta)

    def solicitud(self):
        salidas = (["observacional"] if self.observacional.isChecked() else []) + [
            m for m, w in self.marcos.items() if w.isChecked()]
        if not salidas:
            raise ValueError(tr("Seleccione al menos una opción de salida"))
        if self.observacional.isChecked() and self.sitio.currentIndex() == 1 and not self.codigo.text().strip():
            raise ValueError(tr("Indique un código MPC o seleccione Geocentro"))
        metodo = self.metodo.currentData()
        if metodo == "colocacion":
            parametros = Parametros(orden=self.orden.value(), tol=10.**-self.tol.value(), iter=self.iteraciones.value())
        else:
            parametros = ParametrosDOP853(rtol=10.**-self.rtol.value(), atol_pos=10.**-self.atol.value(),
                                         atol_vel=10.**-self.atol.value(), paso_max=self.paso_max.value())
        return Solicitud(self.objetos.text(), self.fecha.date().toString("yyyy-MM-dd")+"T"+self.hora.time().toString("HH:mm:ss"),
                         self.paso.value()*self.unidad.currentData(), self.cantidad.value(),
                         Path(self.catalogo.text()).expanduser(), Path(self.kernel.text()).expanduser(),
                         metodo, parametros, self.j2.isChecked(), self.relatividad.isChecked(),
                         self.codigo.text() if self.sitio.currentIndex() == 1 else "",
                         (self.lat.value(), self.lon.value(), self.elev.value()) if self.sitio.currentIndex() == 2 else None,
                         tuple(salidas), self.planeta.currentData(), tipo_cuerpo=self.tipo_cuerpo.currentData(),
                         desgasificacion=self.desgasificacion.isChecked())

    def iniciar(self):
        if self.trabajo is not None:
            return
        try:
            s = self.solicitud()
        except ValueError as exc:
            QMessageBox.warning(self, tr("Revise los datos"), str(exc))
            return
        self.lanzar(s)

    def iniciar_clones(self):
        if self.trabajo is not None:
            return
        try:
            s=self.solicitud()
        except ValueError as exc:
            QMessageBox.warning(self,tr("Revise los datos"),str(exc))
            return
        dialogo=QDialog(self)
        dialogo.setWindowTitle(tr("Incertidumbre orbital — JPL"))
        dialogo.resize(580,300)
        l=QVBoxLayout(dialogo)
        aviso=QLabel(tr("Se consulta JPL SBDB para obtener la órbita nominal y su matriz de covarianza, "
                     "de una misma solución y en su época publicada. La primera consulta o actualización requiere Internet. "
                     "Si ya existe una solución guardada para el objeto, se reutiliza sin conexión. "
                     "La elipse y la integración de clones se calculan localmente."))
        aviso.setWordWrap(True)
        l.addWidget(aviso)
        f=QFormLayout()
        objeto=QLineEdit(s.objetos)
        modo=QComboBox()
        modo.addItem(tr("Propagación lineal (elipse)"), "lineal")
        modo.addItem(tr("Monte Carlo (clones cartesianos)"), "clones")
        cantidad=_entero(1,99999, min(1000,max(1,100000//s.cantidad-1)))
        semilla=_entero(0,2147483647,1)
        actualizar=QCheckBox(tr("Actualizar solución desde JPL (requiere Internet)"))
        f.addRow(tr("Asteroide (uno solo)"),objeto)
        f.addRow(tr("Proveedor"),QLabel("JPL SBDB"))
        f.addRow(tr("Método"),modo)
        f.addRow(tr("Cantidad de clones"),cantidad)
        f.addRow(tr("Semilla aleatoria"),semilla)
        def actualizar_modo():
            activo=modo.currentData()=="clones"
            cantidad.setEnabled(activo)
            semilla.setEnabled(activo)
        modo.currentIndexChanged.connect(actualizar_modo)
        actualizar_modo()
        f.addRow(actualizar)
        l.addLayout(f)
        botones=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        botones.accepted.connect(dialogo.accept)
        botones.rejected.connect(dialogo.reject)
        l.addWidget(botones)
        if dialogo.exec()!=QDialog.DialogCode.Accepted:
            return
        config=ConfigClones(cantidad=cantidad.value(),semilla=semilla.value(),
                            modo=modo.currentData(),cartesiano=True,actualizar=actualizar.isChecked())
        if not objeto.text().strip() or "," in objeto.text() or objeto.text().strip()=="*":
            QMessageBox.warning(self,tr("Clones"),tr("Indique un único asteroide por nombre, número o designación."))
            return
        if config.modo=="lineal" and s.cantidad>4000:
            QMessageBox.warning(self,tr("Incertidumbre"),tr("Propagación lineal: máximo 4000 fechas por cálculo."))
            return
        if config.modo=="clones" and s.cantidad*(config.cantidad+1)>100000:
            QMessageBox.warning(self,tr("Clones"),tr("Reduzca el número de fechas o clones: máximo 100.000 filas incluyendo el nominal."))
            return
        if self.sitio.currentIndex()==1 and not self.codigo.text().strip():
            QMessageBox.warning(self,tr("Clones"),tr("Indique un código MPC o seleccione el geocentro."))
            return
        s=replace(s,objetos=objeto.text().strip(),clones=config,
                  salidas=tuple(dict.fromkeys(("observacional",*s.salidas))))
        self.lanzar(s)

    def lanzar(self,s):
        self.trabajo = Trabajo(s, self)
        self.trabajo.listo.connect(self.mostrar_resultado)
        self.trabajo.error.connect(self.mostrar_error)
        self.trabajo.finished.connect(self.finalizar)
        self.contenido.setEnabled(False)
        self.progreso.show()
        self.statusBar().showMessage(tr("Consultando covarianza JPL / propagando incertidumbre…") if s.clones else tr("Calculando efemérides…"))
        self.trabajo.start()

    def mostrar_resultado(self, resultado):
        ventanas = [VentanaResultados(resultado, self)] if resultado.tabla else []
        ventanas.extend(VentanaVectores(v, resultado, self) for v in resultado.vectores)
        for w in ventanas:
            self.resultados.append(w)
            w.destroyed.connect(lambda *_, ventana=w: self.resultados.remove(ventana) if ventana in self.resultados else None)
            w.show()
        self.statusBar().showMessage(tr(f"Cálculo terminado en {resultado.segundos:.2f} s"))

    def mostrar_error(self, mensaje):
        self.statusBar().showMessage(tr("No se completó el cálculo"))
        QMessageBox.warning(self, tr("Error de cálculo"), mensaje)

    def finalizar(self):
        self.progreso.hide()
        self.contenido.setEnabled(True)
        if self.trabajo is not None:
            self.trabajo.deleteLater()
            self.trabajo = None

    def closeEvent(self, evento):
        if self.trabajo is not None:
            QMessageBox.information(self, tr("Cálculo en curso"), tr("Espere a que termine antes de cerrar."))
            evento.ignore()
        elif any(carta.trabajo is not None for w in self.resultados
                 for carta in getattr(w, "cartas", ())):
            QMessageBox.information(self, tr("Consulta Gaia en curso"), tr("Espere a que termine antes de cerrar."))
            evento.ignore()
        else:
            evento.accept()


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("orbit_calc")
    ventana = VentanaEfemerides()
    ventana.show()
    return app.exec()
