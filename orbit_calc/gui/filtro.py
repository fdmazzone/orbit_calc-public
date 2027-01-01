"""GUI de selección de objetivos, independiente del integrador perturbado."""
from .idioma import tr
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QDateTime, QModelIndex, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
    QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QStackedWidget, QTabWidget, QTableView, QTimeEdit, QVBoxLayout, QWidget,
)

from orbit_calc.filtro import (
    BANDERAS, CLASES, RANGOS, CAMPOS_CIELO, COLUMNAS, FiltrosCatalogo,
    FiltrosCielo, FiltrosFotometria, RANGOS_FOTOMETRIA, SolicitudFiltro, FiltroCancelado, calcular_filtro, sexagesimal_entrada, valor_texto
)
from orbit_calc.configuracion import cargar_configuracion
from orbit_calc.fotometria_catalogos import ARCHIVOS, CALIDADES
from .servicio import DATOS, sexagesimal
from .efemerides import _decimal, _panel


def _numero(texto):
    return float(texto.strip().replace(",", ".")) if texto.strip() else None


class Rango(QWidget):
    """Intervalo activable: una casilla y dos límites opcionales."""
    def __init__(self, minimo="", maximo=""):
        super().__init__()
        l = QHBoxLayout(self)
        l.setContentsMargins(0, 0, 0, 0)
        self.activo = QCheckBox()
        self.activo.setToolTip(tr("Activar este criterio"))
        self.minimo = QLineEdit(str(minimo))
        self.maximo = QLineEdit(str(maximo))
        for w, p in ((self.minimo, tr("Mín.")), (self.maximo, tr("Máx."))):
            w.setPlaceholderText(p)
            w.setEnabled(False)
            self.activo.toggled.connect(w.setEnabled)
        l.addWidget(self.activo)
        l.addWidget(self.minimo)
        l.addWidget(QLabel("a"))
        l.addWidget(self.maximo)

    def valor(self):
        if not self.activo.isChecked():
            return None
        limites = _numero(self.minimo.text()), _numero(self.maximo.text())
        if limites == (None, None):
            raise ValueError(tr("Indique al menos un límite para cada rango activado."))
        return limites


class TrabajoFiltro(QThread):
    listo = Signal(object)
    error = Signal(str)
    progreso = Signal(int, int, int)
    cancelado = Signal()

    def __init__(self, solicitud, parent=None):
        super().__init__(parent)
        self.solicitud = solicitud

    def run(self):
        try:
            r = calcular_filtro(self.solicitud, progreso=self.progreso.emit,
                                cancelar=self.isInterruptionRequested)
            self.listo.emit(r)
        except FiltroCancelado:
            self.cancelado.emit()
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")


class ModeloFiltro(QAbstractTableModel):
    def __init__(self, resultado, parent=None):
        super().__init__(parent)
        self.r = resultado
        self.columnas = resultado.campos_tabla()
        self.orden = np.arange(len(resultado))
        # Orden histórico: ascensión recta a partir del Sol.
        if resultado.solicitud.cielo is not None:
            self.orden = np.argsort((resultado.columna("ar")-resultado.ar_sol) % 24, kind="stable")

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.r)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columnas)

    def headerData(self, seccion, orientacion, rol=Qt.ItemDataRole.DisplayRole):
        if rol != Qt.ItemDataRole.DisplayRole:
            return None
        if orientacion == Qt.Orientation.Vertical:
            return str(seccion+1)
        k = self.columnas[seccion]
        return {"ar": tr("AR (h m s)"), "de": tr("DE (° ′ ″)"), "incremento": tr("Ampliación arco (%)")}.get(k, tr(COLUMNAS[k][0]))

    def data(self, index, rol=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        k = self.columnas[index.column()]
        fila = self.r.fila(int(self.orden[index.row()]))
        v = fila[k]
        if rol == Qt.ItemDataRole.DisplayRole:
            if k in ("ar", "de"):
                return sexagesimal(v, k == "ar")
            if k == "arco" and fila["arco_estimado"]:
                return "~"+valor_texto(v, 1)
            if k in ("numero", "observaciones", "oposiciones", "clase") and v < (1 if k == "numero" else 0):
                return ""
            return valor_texto(v, COLUMNAS[k][1])
        if rol == Qt.ItemDataRole.ToolTipRole:
            if k == "D":
                return tr("Distancia angular al PAB histórico más próximo (ALCDEF). Vacío: no calculable.")
            if k == "U_mp3c":
                return tr("Calidad del período de rotación seleccionado por MP3C (distinta del U orbital).")
            if k == "incremento":
                return tr("Porcentaje de aumento del arco astrométrico si se observa en la fecha elegida.") + (tr(" Arco original estimado por años.") if fila["arco_estimado"] else "")
            if k == "clase":
                return tr(CLASES.get(str(v), tr("Sin clase registrada")))
            if k == "arco" and fila["arco_estimado"]:
                return tr("Estimado a partir del intervalo de años de MPCORB, no días exactos.")
            if k == "U":
                return tr("Indicador orbital de MPCORB, no incertidumbre angular de la posición.")
            if k == "diametro":
                return f"1329/√p · 10^(−H/5), con p={self.r.solicitud.filtros.albedo:g}."
        if rol == Qt.ItemDataRole.TextAlignmentRole and fila.dtype[k].kind in "fiu":
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def sort(self, columna, orden=Qt.SortOrder.AscendingOrder):
        if not 0 <= columna < len(self.columnas):
            return
        self.beginResetModel()
        v = self.r.columna("U_mp3c_orden" if self.columnas[columna]=="U_mp3c" else self.columnas[columna])
        # Faltantes al final independientemente del sentido de orden.
        valido = (~np.isnan(v) if v.dtype.kind == "f" else
                  ~np.isnat(v) if v.dtype.kind == "M" else np.ones(len(v), dtype=bool))
        ids = np.flatnonzero(valido)
        idx = np.argsort(v[ids], kind="stable")
        if orden == Qt.SortOrder.DescendingOrder:
            idx = idx[::-1]
        self.orden = np.concatenate((ids[idx], np.flatnonzero(~valido)))
        self.endResetModel()


class VentanaFiltroResultados(QDialog):
    def __init__(self, resultado, abrir_efemerides, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("orbit_calc 3.0 — Objetivos de observación"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1130, 660)
        self.r = resultado
        self.abrir_efemerides = abrir_efemerides
        raiz = QVBoxLayout(self)
        s = resultado.solicitud
        sitio = tr("Coordenadas manuales") if s.coordenadas else (s.sitio or tr("Geocentro"))
        texto = (tr(f"{len(resultado):,} resultados · {resultado.preseleccion:,} seleccionados por catálogo · "
                 f"{resultado.total:,} leídos · {resultado.segundos:.2f} s"))
        if resultado.invalidos:
            texto += tr(f" · {resultado.invalidos} órbitas no elípticas/inválidas")
        raiz.addWidget(QLabel(texto))
        nota = (tr("Cribado aproximado Kepler + DE440/DE440s (AR/DE ICRF astrométricas). "
                "Refine las posiciones en Efemérides antes de observar.")
                if s.cielo else tr("Sólo catálogo; no se calcularon posiciones en el cielo."))
        l = QLabel(f"{s.fecha_utc} UTC — {sitio}\n{nota}")
        l.setWordWrap(True)
        raiz.addWidget(l)
        if resultado.fuentes_fotometria:
            fuentes=QLabel(" · ".join(f"{k.upper()}: {v}" for k,v in resultado.fuentes_fotometria.items()))
            fuentes.setToolTip("MP3C: Observatoire de la Côte d’Azur y University of Leicester; JPL SBDB: NASA/JPL; ALCDEF: alcdef.org.")
            raiz.addWidget(fuentes)
        if resultado.avisos:
            avisos = QPushButton(tr("Ver advertencias de fecha / cálculo"))
            avisos.clicked.connect(lambda: QMessageBox.information(self, tr("Advertencias"), "\n".join(resultado.avisos)))
            raiz.addWidget(avisos)
        self.tabla = QTableView()
        self.modelo = ModeloFiltro(resultado, self)
        self.tabla.setModel(self.modelo)
        self.tabla.doubleClicked.connect(self.ficha_fila)
        self.tabla.setToolTip(tr("Doble clic en una fila para abrir la ficha del objeto"))
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setSortingEnabled(True)
        # setSortingEnabled ejecuta un sort inicial: restituir el orden histórico.
        if s.cielo:
            self.modelo.beginResetModel()
            self.modelo.orden = np.argsort((resultado.columna("ar")-resultado.ar_sol) % 24, kind="stable")
            self.modelo.endResetModel()
            self.tabla.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        else:
            self.modelo.beginResetModel()
            self.modelo.orden = np.arange(len(resultado))
            self.modelo.endResetModel()
            self.tabla.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tabla.horizontalHeader().setDefaultSectionSize(116)
        self.tabla.setColumnWidth(0, 185)
        self.tabla.setColumnWidth(self.modelo.columnas.index("incremento"), 180)
        self.tabla.verticalHeader().setDefaultSectionSize(23)
        raiz.addWidget(self.tabla, 1)
        fila = QHBoxLayout()
        self.solo_seleccion = QCheckBox(tr("Exportar sólo filas seleccionadas"))
        fila.addWidget(self.solo_seleccion)
        for nombre, formato, extension in (
            ("CSV", "CSV (*.csv)", ".csv"), ("HTML", "HTML (*.html)", ".html"),
            (tr("Catálogo NPY"), tr("Catálogo NumPy (*.npy)"), ".npy"),
            ("MPCORB / SkyChart", "MPCORB (*.dat *.DAT)", ".DAT")
        ):
            w = QPushButton(nombre)
            w.setEnabled(bool(len(resultado)))
            w.clicked.connect(lambda checked=False, f=formato, e=extension: self.exportar(f, e))
            fila.addWidget(w)
        raiz.addLayout(fila)
        acciones = QHBoxLayout()
        self.cuenta = QLabel(tr("0 seleccionados"))
        self.tabla.selectionModel().selectionChanged.connect(self.actualizar_seleccion)
        acciones.addWidget(self.cuenta)
        copiar = QPushButton(tr("Copiar códigos"))
        copiar.clicked.connect(self.copiar)
        acciones.addWidget(copiar)
        self.boton_ficha = QPushButton(tr("Ficha del asteroide…"))
        self.boton_ficha.setEnabled(False)
        self.boton_ficha.clicked.connect(self.ficha_seleccion)
        acciones.addWidget(self.boton_ficha)
        lanzar = QPushButton(tr("Abrir selección en Efemérides…"))
        lanzar.clicked.connect(self.abrir)
        acciones.addWidget(lanzar)
        acciones.addStretch()
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        acciones.addWidget(cerrar)
        raiz.addLayout(acciones)

    def indices(self):
        return [int(self.modelo.orden[i.row()]) for i in self.tabla.selectionModel().selectedRows()]

    def actualizar_seleccion(self, *_):
        n = len(self.tabla.selectionModel().selectedRows())
        self.cuenta.setText(tr(f"{n:,} seleccionados"))
        if hasattr(self,"boton_ficha"): self.boton_ficha.setEnabled(n == 1)

    def ficha_fila(self, index):
        if index.isValid():
            self.mostrar_ficha(int(self.modelo.orden[index.row()]))

    def ficha_seleccion(self):
        ids = self.indices()
        if len(ids)==1: self.mostrar_ficha(ids[0])

    def mostrar_ficha(self, i):
        from .ficha_asteroide import FichaAsteroide
        w = FichaAsteroide(self.r.fila(i), self.r.fuentes_fotometria, self)
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.show()

    def seleccion(self):
        ids = self.indices()
        if not ids:
            raise ValueError(tr("Seleccione las filas de interés (Ctrl o Mayús para selección múltiple)."))
        return ids

    def copiar(self):
        try:
            ids = self.seleccion()
            QApplication.clipboard().setText(", ".join(valor_texto(self.r.fila(i)["codigo"]) for i in ids))
        except ValueError as exc:
            QMessageBox.warning(self, tr("Selección"), str(exc))

    def abrir(self):
        try:
            ids = self.seleccion()
            if len(ids) > 100000:
                raise ValueError(tr("Seleccione como máximo 100.000 objetos para Efemérides."))
            epocas = np.unique([self.r.fila(i)["epoca"] for i in ids])
            if len(epocas) > 1:
                raise ValueError(tr("La selección incluye épocas orbitales distintas. Ordene por Época MPC y abra un grupo cada vez; puede exportar todos al catálogo."))
            # Para pocos códigos en un catálogo indexable, no hace falta otro archivo.
            ruta = self.r.solicitud.catalogo
            if len(ids) <= 1000 and ruta.suffix.lower() in (".npy", ".parquet"):
                objetos = ", ".join(valor_texto(self.r.fila(i)["codigo"]) for i in ids)
            else:
                path, _ = QFileDialog.getSaveFileName(self, tr("Guardar subconjunto para Efemérides"),
                                                      str(DATOS/"seleccion.npy"), tr("Catálogo NumPy (*.npy)"))
                if not path:
                    return
                ruta = Path(path if path.lower().endswith(".npy") else path+".npy")
                self.r.exportar_npy(ruta, ids)
                objetos = "*"
            self.abrir_efemerides(self.r.solicitud, ruta, objetos)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("Efemérides"), str(exc))

    def exportar(self, formato, extension):
        try:
            indices = self.seleccion() if self.solo_seleccion.isChecked() else None
            ruta, _ = QFileDialog.getSaveFileName(self, tr("Exportar resultados"), str(DATOS/("seleccion"+extension)), formato)
            if not ruta:
                return
            if not ruta.lower().endswith(extension.lower()):
                ruta += extension
            exportar = {".csv": self.r.exportar_csv, ".html": self.r.exportar_html,
                        ".npy": self.r.exportar_npy, ".DAT": self.r.exportar_mpcorb}[extension]
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                exportar(ruta, indices)
            finally:
                QApplication.restoreOverrideCursor()
            QMessageBox.information(self, tr("Exportación"), tr(f"Guardado: {ruta}"))
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("Exportación"), str(exc))


def _scroll(w):
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setWidget(w)
    return s


class VentanaFiltro(QMainWindow):
    def __init__(self):
        super().__init__()
        cfg = cargar_configuracion()
        self.setWindowTitle(tr("orbit_calc 3.0 — Filtro"))
        self.resize(880, 690)
        self.trabajo = None
        self.resultados = []
        self.efemerides = []
        central = QWidget()
        self.setCentralWidget(central)
        raiz = QVBoxLayout(central)
        self.formulario = QWidget()
        raiz.addWidget(self.formulario, 1)
        layout = QVBoxLayout(self.formulario)
        layout.setContentsMargins(0, 0, 0, 0)
        archivos = QFormLayout()
        self.tipo_cuerpo=QComboBox()
        self.tipo_cuerpo.addItem(tr("Asteroides"),"asteroide")
        self.tipo_cuerpo.addItem(tr("Cometas"),"cometa")
        self.tipo_cometa=QComboBox()
        for valor,nombre in (("",tr("Todos (incluye A e I)")),("P",tr("Periódicos (P)")),("C",tr("No periódicos (C)")),("I",tr("Interestelares (I)")),("A",tr("Asteroides tipo A")),("D",tr("Desaparecidos (D)")),("X",tr("Órbita desconocida (X)"))):
            self.tipo_cometa.addItem(nombre,valor)
        self.tipo_cometa.setEnabled(False)
        archivos.addRow(tr("Tipo de cuerpo"),self.tipo_cuerpo)
        archivos.addRow(tr("Clase cometaria"),self.tipo_cometa)
        self.etiqueta_tipo_cometa=archivos.labelForField(self.tipo_cometa)
        self._tipo_anterior="asteroide"
        self._catalogos_tipo={"asteroide":cfg.catalogo,"cometa":str(DATOS/"cometas_jpl.npy")}
        self.catalogo = QLineEdit(cfg.catalogo)
        self.kernel = QLineEdit(cfg.kernel)
        for etiqueta, w, tipos in (
            (tr("Catálogo"), self.catalogo, tr("Catálogo (*.npy *.parquet *.DAT *.dat *.gz *.txt)")),
            (tr("Kernel JPL"), self.kernel, "SPK (*.bsp)")
        ):
            fila = QHBoxLayout()
            fila.addWidget(w, 1)
            b = QPushButton("…")
            b.clicked.connect(lambda checked=False, w=w, tipos=tipos: self.elegir(w, tipos))
            fila.addWidget(b)
            archivos.addRow(etiqueta, fila)
        layout.addLayout(archivos)
        fecha = QHBoxLayout()
        ahora = QDateTime.currentDateTimeUtc()
        self.fecha = QDateEdit(ahora.date())
        self.fecha.setCalendarPopup(True)
        self.fecha.setDisplayFormat("yyyy-MM-dd")
        self.hora = QTimeEdit(ahora.time())
        self.hora.setDisplayFormat("HH:mm:ss")
        fecha.addWidget(QLabel(tr("Fecha y hora UTC")))
        fecha.addWidget(self.fecha)
        fecha.addWidget(self.hora)
        b = QPushButton(tr("Ahora"))
        b.clicked.connect(self.ahora)
        fecha.addWidget(b)
        fecha.addStretch()
        layout.addLayout(fecha)
        self.cielo = QCheckBox(tr("Filtrar posiciones en el cielo (cribado kepleriano)"))
        self.cielo.setChecked(True)
        layout.addWidget(self.cielo)
        self.resumen = QLabel(tr("Preselección por catálogo → cielo aproximado → efemérides perturbadas de los objetivos."))
        self.resumen.setWordWrap(True)
        layout.addWidget(self.resumen)
        tabs = QTabWidget()
        self.tabs = tabs
        layout.addWidget(tabs, 1)

        observacion = QWidget()
        obs = QVBoxLayout(observacion)
        ubicacion = QFormLayout()
        self.sitio = QComboBox()
        self.sitio.addItems([tr("Geocentro (500)"), tr("Código MPC"), tr("Coordenadas manuales")])
        self.sitio.setCurrentIndex(cfg.indice_sitio)
        ubicacion.addRow(tr("Observador"), self.sitio)
        self.codigo = QLineEdit(cfg.codigo_mpc)
        self.codigo.setMaxLength(3)
        self.lat, self.lon, self.elev = _decimal(-90, 90, cfg.latitud, 6), _decimal(-180, 180, cfg.longitud, 6), _decimal(-500, 10000, cfg.elevacion, 1)
        self.selector_sitio = QStackedWidget()
        self.selector_sitio.addWidget(QLabel(tr("Sin paralaje local ni horizonte")))
        self.selector_sitio.addWidget(self.codigo)
        manual = QWidget()
        man = QFormLayout(manual)
        man.setContentsMargins(0, 0, 0, 0)
        man.addRow(tr("Latitud (°)"), self.lat)
        man.addRow(tr("Longitud E+ (°)"), self.lon)
        man.addRow(tr("Elevación (m)"), self.elev)
        self.selector_sitio.addWidget(manual)
        self.selector_sitio.setCurrentIndex(cfg.indice_sitio)
        self.sitio.currentIndexChanged.connect(self.selector_sitio.setCurrentIndex)
        ubicacion.addRow(self.selector_sitio)
        obs.addWidget(_panel(tr("Observatorio"), ubicacion))
        cielo = QFormLayout()
        self.ar_min, self.ar_max = QLineEdit("00 00 00"), QLineEdit("24 00 00")
        self.de_min, self.de_max = QLineEdit("-90"), QLineEdit("90")
        for etiqueta, a, b in ((tr("Ascensión recta (h)"), self.ar_min, self.ar_max),
                               (tr("Declinación (°)"), self.de_min, self.de_max)):
            fila = QHBoxLayout()
            fila.addWidget(a)
            fila.addWidget(QLabel("a"))
            fila.addWidget(b)
            cielo.addRow(etiqueta, fila)
        self.ar_min.setToolTip(tr("Decimal o h m s; si mínimo > máximo, cruza 0 h"))
        self.de_min.setToolTip(tr("Decimal o grados minutos segundos"))
        self.mag = QLineEdit("20")
        self.mag.setPlaceholderText(tr("Vacío: sin límite"))
        cielo.addRow(tr("Mag V máxima (vacío: sin límite)"), self.mag)
        self.sol = _decimal(0, 180, 60, 2)
        self.luna = _decimal(0, 180, 0, 2)
        cielo.addRow(tr("Elongación solar mínima (°)"), self.sol)
        cielo.addRow(tr("Elongación lunar mínima (°)"), self.luna)
        self.alt = QLineEdit()
        self.alt.setPlaceholderText(tr("Ej. 20"))
        self.alt_sol = QLineEdit()
        self.alt_sol.setPlaceholderText(tr("Ej. −12 (crepúsculo náutico)"))
        cielo.addRow(tr("Altura mínima del objeto (°)"), self.alt)
        cielo.addRow(tr("Altura máxima del Sol (°)"), self.alt_sol)
        self.delta = Rango("0", "")
        self.mov = Rango("0", "")
        cielo.addRow(tr("Distancia al observador (UA)"), self.delta)
        cielo.addRow(tr("Movimiento (″/min)"), self.mov)
        self.escala = _decimal(.001, 120, cfg.escala_camara, 3)
        self.traza = _decimal(.01, 100, 1, 2)
        cielo.addRow(tr("Escala de cámara (″/px)"), self.escala)
        cielo.addRow(tr("Traza máxima (px)"), self.traza)
        obs.addWidget(_panel(tr("Región del cielo y detectabilidad"), cielo))
        obs.addStretch()
        tabs.addTab(_scroll(observacion), tr("Cielo y observatorio"))
        self.cielo.toggled.connect(observacion.setEnabled)
        self.cielo.toggled.connect(self.kernel.setEnabled)

        self.rangos = {}
        catalogo = QWidget()
        cat = QVBoxLayout(catalogo)
        form = QFormLayout()
        self.clase = QComboBox()
        for k, v in CLASES.items():
            self.clase.addItem(tr(v), k)
        form.addRow(tr("Clase dinámica"), self.clase)
        self.numeracion = QComboBox()
        for k, v in (("todas",tr("Todos")), ("numerados",tr("Numerados")), ("sin_numerar",tr("Sin numerar"))):
            self.numeracion.addItem(v, k)
        form.addRow(tr("Numeración"), self.numeracion)
        self.flags = {}
        for k, (v, _) in BANDERAS.items():
            w = QCheckBox(tr(v))
            self.flags[k] = w
            form.addRow(w)
        cat.addWidget(_panel(tr("Clasificación MPC"), form))
        f = QFormLayout()
        for k, limites in (("fila_mpc",(1,"")), ("numero",(1,"")), ("oposiciones",(1,1)),
                           ("observaciones",(1,"")), ("edad_anos",(.5,20)), ("U_num",(0,9)),
                           ("arco",(10,20)), ("incremento",(200,"")), ("rms",(0,""))):
            self.agregar_rango(f, k, limites)
        self.u_especial = QCheckBox(tr("U no numérico (si U numérico está activado, incluir ambos)"))
        self.u_especial.setToolTip(tr("U no es una incertidumbre angular ni una predicción de error de posición NEO."))
        f.addRow(self.u_especial)
        self.arco_exacto = QCheckBox(tr("Sólo arcos expresados en días (excluir intervalos de años)"))
        f.addRow(self.arco_exacto)
        cat.addWidget(_panel(tr("Historial de observaciones y calidad orbital"), f))
        cat.addStretch()
        tabs.addTab(_scroll(catalogo), tr("Catálogo y recuperación"))

        orbita = QWidget()
        orb = QVBoxLayout(orbita)
        f = QFormLayout()
        for k, lim in (("a",(1,5)), ("e",(0,1)), ("incli",(0,180)), ("q",(0,"")), ("Q",(0,"")),
                       ("H",("",20)), ("tisserand",(2,3)), ("diametro",(0,""))):
            self.agregar_rango(f, k, lim)
        self.albedo = _decimal(.001, 1, .154, 3)
        f.addRow(tr("Albedo supuesto para diámetro"), self.albedo)
        orb.addWidget(_panel(tr("Elementos orbitales y propiedades físicas"), f))
        orb.addStretch()
        tabs.addTab(_scroll(orbita), tr("Órbita y tamaño"))

        fotometria = QWidget()
        f = QFormLayout(fotometria)
        self.fotometria_fuentes = {}
        for tipo, nombre in (("mp3c",tr("MP3C · períodos y calidad")), ("jpl",tr("JPL SBDB · períodos sinódicos")),
                             ("alcdef",tr("ALCDEF · fotometría histórica"))):
            ruta = DATOS/ARCHIVOS[tipo]
            w = QCheckBox(nombre + (tr(" (disponible)") if ruta.is_file() else tr(" (no descargado)")))
            w.setChecked(ruta.is_file())
            self.fotometria_fuentes[tipo] = w
            f.addRow(w)
        nota = QLabel(tr("Actualice las bases desde Configuración y reabra Filtro. Se conservan los valores "
                      "de MP3C y JPL por separado. Ausencia en las copias no implica período desconocido."))
        nota.setWordWrap(True)
        f.addRow(nota)
        per=QFormLayout()
        self.estado_periodo=QComboBox()
        for dato,etiqueta in (
            ("todos",tr("Todos")), ("numerico",tr("Con período en alguna fuente activa")),
            ("sin_numerico",tr("Sin período en las fuentes activas")),
            ("ambos",tr("Período en ambas fuentes")), ("solo_mp3c",tr("Sólo en MP3C")), ("solo_jpl",tr("Sólo en JPL"))):
            self.estado_periodo.addItem(etiqueta,dato)
        per.addRow(tr("Estado del período"),self.estado_periodo)
        self.calidad_mp3c=QComboBox()
        self.calidad_mp3c_max=QComboBox()
        for w in (self.calidad_mp3c,self.calidad_mp3c_max):
            w.addItem(tr("Sin requisito"),"")
            for calidad in CALIDADES:
                w.addItem(calidad,calidad)
            w.setToolTip(tr("U fotométrico del período seleccionado por MP3C: 0–3, mayor U indica más confianza. No es el U orbital ni un error en horas. Los valores desconocidos se excluyen al activar un límite."))
        calidad=QHBoxLayout()
        calidad.addWidget(QLabel(tr("Mín.")))
        calidad.addWidget(self.calidad_mp3c,1)
        calidad.addWidget(QLabel(tr("Máx.")))
        calidad.addWidget(self.calidad_mp3c_max,1)
        per.addRow(tr("U fotométrico"),calidad)
        self.rangos_fotometria={}
        def rango(formulario,k,limites):
            w=Rango(*limites);self.rangos_fotometria[k]=w
            formulario.addRow(tr(RANGOS_FOTOMETRIA[k][0]),w)
        for k,limites in (("periodo_mp3c",(2,12)),("periodo_jpl",(2,12))):
            rango(per,k,limites)
        f.addRow(_panel(tr("Períodos publicados"),per))
        alc=QFormLayout()
        self.estado_alcdef=QComboBox()
        for dato,etiqueta in (("todos",tr("Todos")),("con",tr("Con curvas de luz archivadas")),("sin",tr("Sin curvas en esta copia"))):
            self.estado_alcdef.addItem(etiqueta,dato)
        alc.addRow(tr("Cobertura ALCDEF"),self.estado_alcdef)
        rango(alc,"alcdef_ultimo_ano",(2020,""))
        rango(alc,"D",(30,""))
        nota=QLabel(tr("D: distancia angular al PAB histórico más próximo. Requiere ALCDEF y Cielo."))
        nota.setToolTip(tr("El criterio D excluye automáticamente los objetos sin PAB históricos válidos."))
        nota.setWordWrap(True);alc.addRow(nota)
        f.addRow(_panel(tr("ALCDEF · cobertura y geometría"),alc))
        tabs.addTab(_scroll(fotometria),tr("Períodos y fotometría"))

        acciones = QHBoxLayout()
        self.buscar = QPushButton(tr("Buscar objetivos"))
        self.buscar.clicked.connect(self.iniciar)
        acciones.addWidget(self.buscar)
        self.cancelar = QPushButton(tr("Cancelar"))
        self.cancelar.setEnabled(False)
        self.cancelar.clicked.connect(self.detener)
        acciones.addWidget(self.cancelar)
        self.progreso = QProgressBar()
        self.progreso.setRange(0, 0)
        self.progreso.hide()
        acciones.addWidget(self.progreso, 1)
        cerrar = QPushButton(tr("Cerrar"))
        cerrar.clicked.connect(self.close)
        acciones.addWidget(cerrar)
        raiz.addLayout(acciones)
        self.statusBar().showMessage(tr("Listo"))
        self.tipo_cuerpo.currentIndexChanged.connect(self.cambiar_tipo)
        self.tipo_cometa.hide()
        self.etiqueta_tipo_cometa.hide()

    def cambiar_tipo(self):
        self._catalogos_tipo[self._tipo_anterior]=self.catalogo.text()
        tipo=self.tipo_cuerpo.currentData()
        self._tipo_anterior=tipo
        self.catalogo.setText(self._catalogos_tipo[tipo])
        es_cometa=tipo=="cometa"
        self.tipo_cometa.setEnabled(es_cometa)
        self.tipo_cometa.setVisible(es_cometa)
        self.etiqueta_tipo_cometa.setVisible(es_cometa)
        for i in range(1,self.tabs.count()): self.tabs.setTabEnabled(i,not es_cometa)
        if es_cometa: self.tabs.setCurrentIndex(0)
        self.resumen.setText(tr("Cónicas cometarias → selección de objetivos → integración perturbada. Magnitud límite: total m1.") if es_cometa else tr("Preselección por catálogo → cielo aproximado → efemérides perturbadas de los objetivos."))

    def agregar_rango(self, layout, k, lim):
        w = Rango(*lim)
        self.rangos[k] = w
        layout.addRow(tr(RANGOS[k][0]), w)

    def elegir(self, w, tipos):
        ruta, _ = QFileDialog.getOpenFileName(self, tr("Seleccionar archivo"), w.text(), tipos)
        if ruta:
            w.setText(ruta)

    def ahora(self):
        ahora = QDateTime.currentDateTimeUtc()
        self.fecha.setDate(ahora.date())
        self.hora.setTime(ahora.time())

    def solicitud(self):
        es_cometa=self.tipo_cuerpo.currentData()=="cometa"
        rangos = {}
        for k, w in (() if es_cometa else self.rangos.items()):
            try:
                v = w.valor()
            except ValueError as exc:
                raise ValueError(f"{RANGOS[k][0]}: {exc}") from exc
            if v is not None:
                rangos[k] = v
        f = FiltrosCatalogo(rangos, self.clase.currentData(), self.numeracion.currentData(),
                            tuple(k for k,w in self.flags.items() if w.isChecked()),
                            self.u_especial.isChecked(), self.arco_exacto.isChecked(), self.albedo.value())
        if es_cometa: f=FiltrosCatalogo()
        c = None
        if self.cielo.isChecked():
            c = FiltrosCielo(
                (sexagesimal_entrada(self.ar_min.text(), True), sexagesimal_entrada(self.ar_max.text(), True)),
                (sexagesimal_entrada(self.de_min.text()), sexagesimal_entrada(self.de_max.text())),
                _numero(self.mag.text()), self.sol.value(), self.luna.value(),
                _numero(self.alt.text()), _numero(self.alt_sol.text()),
                self.delta.valor() or (None,None), self.mov.valor() or (None,None),
                self.escala.value(), self.traza.value())
            if self.sitio.currentIndex() == 1 and not self.codigo.text().strip():
                raise ValueError(tr("Indique el código MPC o seleccione Geocentro"))
        codigo = self.codigo.text().strip().upper() if self.sitio.currentIndex() == 1 else ""
        coords = (self.lat.value(), self.lon.value(), self.elev.value()) if self.sitio.currentIndex() == 2 else None
        if es_cometa:
            return SolicitudFiltro(Path(self.catalogo.text()).expanduser(),
                self.fecha.date().toString("yyyy-MM-dd")+"T"+self.hora.time().toString("HH:mm:ss"),
                f,c,Path(self.kernel.text()).expanduser(),codigo,coords,tipo_cuerpo="cometa",tipo_cometa=self.tipo_cometa.currentData())
        rangos_fotometria = {}
        for k,w in self.rangos_fotometria.items():
            try:
                v=w.valor()
            except ValueError as exc:
                raise ValueError(f"{RANGOS_FOTOMETRIA[k][0]}: {exc}") from exc
            if v is not None: rangos_fotometria[k]=v
        fuentes = {k:DATOS/ARCHIVOS[k] if w.isChecked() else None for k,w in self.fotometria_fuentes.items()}
        p=FiltrosFotometria(**fuentes,
            estado_periodo=self.estado_periodo.currentData(),
            calidad_min=self.calidad_mp3c.currentData(),
            calidad_max=self.calidad_mp3c_max.currentData(),
            rangos=rangos_fotometria, estado_alcdef=self.estado_alcdef.currentData())
        for tipo,ruta in fuentes.items():
            if ruta is not None and not ruta.is_file():
                raise ValueError(tr(f"Descargue {tipo.upper()} desde Configuración antes de activarlo"))
        return SolicitudFiltro(Path(self.catalogo.text()).expanduser(),
                               self.fecha.date().toString("yyyy-MM-dd")+"T"+self.hora.time().toString("HH:mm:ss"),
                               f, c, Path(self.kernel.text()).expanduser(), codigo, coords,p)

    def iniciar(self):
        if self.trabajo is not None:
            return
        try:
            s = self.solicitud()
        except ValueError as exc:
            QMessageBox.warning(self, tr("Revise los criterios"), str(exc))
            return
        self.trabajo = TrabajoFiltro(s, self)
        self.trabajo.listo.connect(self.mostrar)
        self.trabajo.error.connect(self.error)
        self.trabajo.progreso.connect(self.avance)
        self.trabajo.cancelado.connect(lambda: self.statusBar().showMessage(tr("Búsqueda cancelada")))
        self.trabajo.finished.connect(self.finalizar)
        self.formulario.setEnabled(False)
        self.buscar.setEnabled(False)
        self.cancelar.setEnabled(True)
        self.progreso.show()
        self.statusBar().showMessage(tr("Leyendo catálogo y preparando cálculo…"))
        self.trabajo.start()

    def avance(self, total, pre, encontrados):
        self.statusBar().showMessage(tr(f"{total:,} leídos · {pre:,} preseleccionados · {encontrados:,} encontrados"))

    def detener(self):
        if self.trabajo:
            self.trabajo.requestInterruption()
            self.cancelar.setEnabled(False)
            self.statusBar().showMessage(tr("Cancelando al finalizar el bloque…"))

    def mostrar(self, resultado):
        if resultado.solicitud.tipo_cuerpo=="cometa":
            from .filtro_cometas import VentanaFiltroCometasResultados
            v=VentanaFiltroCometasResultados(resultado,self.abrir_efemerides,self)
        else:
            v = VentanaFiltroResultados(resultado, self.abrir_efemerides, self)
        self.resultados.append(v)
        v.destroyed.connect(lambda *_, w=v: self.resultados.remove(w) if w in self.resultados else None)
        v.show()
        self.statusBar().showMessage(tr(f"{len(resultado):,} resultados en {resultado.segundos:.2f} s"))

    def error(self, texto):
        self.statusBar().showMessage(tr("No se completó la búsqueda"))
        QMessageBox.warning(self, tr("Error de filtro"), texto)

    def finalizar(self):
        self.formulario.setEnabled(True)
        self.buscar.setEnabled(True)
        self.cancelar.setEnabled(False)
        self.progreso.hide()
        self.trabajo.deleteLater()
        self.trabajo = None

    def abrir_efemerides(self, s, ruta, objetos):
        from .efemerides import VentanaEfemerides
        from PySide6.QtCore import QDate, QTime
        w = VentanaEfemerides()
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.tipo_cuerpo.setCurrentIndex(w.tipo_cuerpo.findData(s.tipo_cuerpo))
        w.catalogo.setText(str(ruta))
        w.objetos.setText(objetos)
        if s.kernel:
            w.kernel.setText(str(s.kernel))
        fecha, hora = s.fecha_utc.split("T")
        w.fecha.setDate(QDate.fromString(fecha, "yyyy-MM-dd"))
        w.hora.setTime(QTime.fromString(hora, "HH:mm:ss"))
        if s.coordenadas is not None:
            w.sitio.setCurrentIndex(2)
            for control, valor in zip((w.lat, w.lon, w.elev), s.coordenadas):
                control.setValue(valor)
        elif s.sitio and s.sitio != "500":
            w.sitio.setCurrentIndex(1)
            w.codigo.setText(s.sitio)
        else:
            w.sitio.setCurrentIndex(0)
        self.efemerides.append(w)
        w.destroyed.connect(lambda *_, v=w: self.efemerides.remove(v) if v in self.efemerides else None)
        w.show()

    def closeEvent(self, evento):
        if self.trabajo is not None:
            self.detener()
            evento.ignore()
        elif self.efemerides:
            QMessageBox.information(self, tr("Efemérides abiertas"), tr("Cierre primero las ventanas de Efemérides."))
            evento.ignore()
        else:
            evento.accept()


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("orbit_calc")
    ventana = VentanaFiltro()
    ventana.show()
    return app.exec()
