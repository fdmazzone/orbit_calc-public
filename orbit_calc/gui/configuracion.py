"""Preferencias compartidas y descarga de catálogos, sin bloquear la GUI."""
from .idioma import tr
import sys
from dataclasses import replace
from urllib.request import urlopen
from tempfile import NamedTemporaryFile
import os
import orbit_calc_rutas as rutas
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget, QScrollArea,
)

from ..configuracion import (
    ARCHIVO_CONFIG, DATOS, Configuracion, cargar_configuracion,
    descargar_mpcorb, guardar_configuracion,
)
from ..observatorios import Observatorio, actualizar_catalogo_mpc
from ..fotometria_catalogos import actualizar_fotometria


def _decimal(lo, hi, valor, decimales=2):
    control = QDoubleSpinBox()
    control.setDecimals(decimales)
    control.setRange(lo, hi)
    control.setValue(valor)
    return control


class DescargaCatalogo(QThread):
    progreso = Signal(str, object, object)
    listo = Signal(object)
    error = Signal(str)

    def __init__(self, tipo, parent=None, *, origen=None):
        super().__init__(parent)
        self.tipo = tipo
        self.origen = origen

    def run(self):
        try:
            if self.tipo == "importar":
                from ..mpcorb import convertir_mpcorb
                destino = DATOS / "mpcorb.npy"
                stats = convertir_mpcorb(self.origen, destino, formato="numpy", sobrescribir=True,
                    progreso=lambda n: self.progreso.emit(tr(f"Convirtiendo · {n:,} objetos"), n, 0))
                resultado = ("mpcorb", destino, stats["total"])
            elif self.tipo == "kernel":
                from ..jpl import JPL
                DATOS.mkdir(parents=True, exist_ok=True)
                destino = DATOS / "de440s.bsp"
                temporal = None
                try:
                    with NamedTemporaryFile(dir=DATOS, suffix=".bsp", delete=False) as f:
                        temporal = Path(f.name)
                        with urlopen("https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440s.bsp", timeout=60) as r:
                            total = int(r.headers.get("Content-Length", 0))
                            n = 0
                            while bloque := r.read(1024*1024):
                                f.write(bloque); n += len(bloque)
                                self.progreso.emit(tr("Descargando DE440s…"), n, total)
                            if not n or (total and n != total):
                                raise OSError(tr("Descarga incompleta"))
                    with JPL(temporal):
                        pass
                    os.replace(temporal, destino)
                finally:
                    if temporal is not None:
                        temporal.unlink(missing_ok=True)
                resultado = ("kernel", destino)
            elif self.tipo == "codigos":
                self.progreso.emit(tr("Actualizando códigos de observatorios MPC…"), 0, 0)
                resultado = ("codigos", actualizar_catalogo_mpc())
            elif self.tipo == "cometas_jpl":
                from orbit_calc.cometas_jpl import actualizar_catalogo_cometas_jpl
                ruta,n,pendientes = actualizar_catalogo_cometas_jpl(progreso=self.progreso.emit,cancelar=self.isInterruptionRequested)
                resultado = ("cometas_jpl", ruta, n, pendientes)
            elif self.tipo == "cometas":
                from orbit_calc.cometas import actualizar_cometas
                ruta,n = actualizar_cometas(progreso=self.progreso.emit)
                resultado = ("cometas", ruta, n)
            elif self.tipo in ("mp3c","jpl","alcdef"):
                ruta,n,version=actualizar_fotometria(self.tipo,progreso=self.progreso.emit)
                resultado=(self.tipo,n,version)
            else:
                destino, stats = descargar_mpcorb(formato=self.tipo,
                                                   progreso=self.progreso.emit)
                resultado = ("mpcorb", destino, stats["total"])
            self.listo.emit(resultado)
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")


class VentanaConfiguracion(QDialog):
    def __init__(self, parent=None, *, ruta=ARCHIVO_CONFIG):
        super().__init__(parent)
        self.setWindowTitle(tr("orbit_calc 3.0 — Configuración"))
        self.resize(680, 490)
        self.ruta = Path(ruta)
        self.trabajo = None
        cfg = cargar_configuracion(self.ruta)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        self.tabs = tabs

        sitio = QWidget()
        f = QFormLayout(sitio)
        self.observador = QLineEdit(cfg.observador)
        self.observatorio = QLineEdit(cfg.observatorio)
        f.addRow(tr("Nombre del observador"), self.observador)
        f.addRow(tr("Nombre del observatorio"), self.observatorio)
        self.modo = QComboBox()
        self.modo.addItems([tr("Geocentro (500)"), tr("Código MPC"), tr("Coordenadas manuales")])
        self.modo.setCurrentIndex(cfg.indice_sitio)
        f.addRow(tr("Ubicación predeterminada"), self.modo)
        self.codigo = QLineEdit(cfg.codigo_mpc)
        self.codigo.setMaxLength(3)
        self.codigo.setPlaceholderText(tr("Ej. I20"))
        fila = QHBoxLayout()
        fila.addWidget(self.codigo)
        self.consultar = QPushButton(tr("Consultar código"))
        self.consultar.clicked.connect(self.consultar_codigo)
        fila.addWidget(self.consultar)
        f.addRow(tr("Código MPC"), fila)
        self.lat = _decimal(-90, 90, cfg.latitud, 6)
        self.lon = _decimal(-180, 180, cfg.longitud, 6)
        self.elev = _decimal(-500, 10000, cfg.elevacion, 2)
        f.addRow(tr("Latitud (° N+)"), self.lat)
        f.addRow(tr("Longitud (° E+)"), self.lon)
        f.addRow(tr("Elevación (m)"), self.elev)
        nota = QLabel(tr("Estos valores se proponen al abrir Efemérides y Filtro. "
                      "Períodos conserva el observatorio de cada sesión."))
        nota.setWordWrap(True)
        f.addRow(nota)
        self.modo.currentIndexChanged.connect(self.actualizar_modo)
        tabs.addTab(sitio, tr("Observador"))

        aplicacion = QWidget()
        fapp = QFormLayout(aplicacion)
        self.idioma = QComboBox()
        self.idioma.addItem("Español", "es")
        self.idioma.addItem("English", "en")
        self.idioma.setCurrentIndex(int(rutas.IDIOMA == "en"))
        fapp.addRow(tr("Idioma"), self.idioma)
        self.directorio_datos = QLineEdit(str(DATOS))
        fila = QHBoxLayout(); fila.addWidget(self.directorio_datos)
        boton = QPushButton("…"); fila.addWidget(boton)
        boton.clicked.connect(self.elegir_directorio)
        fapp.addRow(tr("Carpeta de datos"), fila)
        nota_app = QLabel(tr("Los cambios de idioma y carpeta surtirán efecto al reiniciar todos los módulos. Los archivos existentes no se mueven. Puede elegir los catálogos ya descargados en la pestaña Catálogos y efemérides."))
        nota_app.setWordWrap(True); fapp.addRow(nota_app)
        tabs.addTab(aplicacion, tr("Aplicación"))

        camara = QWidget()
        f = QFormLayout(camara)
        self.ancho = _decimal(1, 120, cfg.ancho_campo)
        self.alto = _decimal(1, 120, cfg.alto_campo)
        self.nx, self.ny = QSpinBox(), QSpinBox()
        for w, val in ((self.nx, cfg.pixeles_x), (self.ny, cfg.pixeles_y)):
            w.setRange(64, 2048)
            w.setValue(val)
        for nombre, w in ((tr("Ancho del campo (arcmin)"), self.ancho), (tr("Alto del campo (arcmin)"), self.alto),
                          (tr("Píxeles X"), self.nx), (tr("Píxeles Y"), self.ny)):
            f.addRow(nombre, w)
            w.valueChanged.connect(self.actualizar_escala)
        self.escala = QLabel()
        f.addRow(tr("Escala angular"), self.escala)
        nota = QLabel(tr("Campo y resolución iniciales de las cartas estelares. "
                      "Filtro usa la menor de las dos escalas para planificar las exposiciones."))
        nota.setWordWrap(True)
        f.addRow(nota)
        tabs.addTab(camara, tr("Cámara"))

        datos = QWidget()
        f = QFormLayout(datos)
        self.catalogo, self.kernel = QLineEdit(cfg.catalogo), QLineEdit(cfg.kernel)
        for nombre, w, filtro in ((tr("Catálogo MPCORB preparado"), self.catalogo, tr("Catálogos (*.npy *.parquet)")),
                                  (tr("Kernel JPL"), self.kernel, tr("Kernel SPK (*.bsp)"))):
            fila = QHBoxLayout()
            fila.addWidget(w)
            b = QPushButton("…")
            b.clicked.connect(lambda _, w=w, filtro=filtro: self.elegir(w, filtro))
            fila.addWidget(b)
            f.addRow(nombre, fila)
        self.formato = QComboBox()
        self.formato.addItem(tr("NumPy (.npy), recomendado"), "numpy")
        if not rutas.CONGELADO:
            self.formato.addItem(tr("Parquet (.parquet), requiere PyArrow"), "parquet")
        self.formato.setCurrentIndex(int(not rutas.CONGELADO and Path(cfg.catalogo).suffix.lower()==".parquet"))
        f.addRow(tr("Formato de descarga"), self.formato)
        self.boton_importar = QPushButton(tr("Importar MPCORB existente (.DAT / .gz)"))
        self.boton_importar.clicked.connect(self.importar_mpc)
        f.addRow(self.boton_importar)
        self.boton_kernel = QPushButton(tr("Descargar DE440s (32 MB)"))
        self.boton_kernel.clicked.connect(lambda: self.iniciar_descarga("kernel"))
        f.addRow(self.boton_kernel)
        self.boton_mpcorb = QPushButton(tr("Descargar y actualizar MPCORB"))
        self.boton_mpcorb.clicked.connect(self.descargar_mpc)
        f.addRow(self.boton_mpcorb)
        self.boton_cometas_jpl = QPushButton(tr("Descargar / actualizar cometas JPL (recomendado)"))
        self.boton_cometas_jpl.setToolTip(tr("Descarga los elementos y las leyes NG. La primera actualización completa puede tardar varios minutos; se reutilizan los modelos verificados."))
        self.boton_cometas_jpl.clicked.connect(lambda: self.iniciar_descarga("cometas_jpl"))
        f.addRow(self.boton_cometas_jpl)
        self.boton_cometas = QPushButton(tr("Descargar / actualizar catálogo alternativo MPC (cometas)"))
        self.boton_cometas.clicked.connect(lambda: self.iniciar_descarga("cometas"))
        f.addRow(self.boton_cometas)
        self.boton_codigos = QPushButton(tr("Actualizar códigos de observatorios MPC"))
        self.boton_codigos.clicked.connect(lambda: self.iniciar_descarga("codigos"))
        f.addRow(self.boton_codigos)
        self.boton_mp3c=QPushButton(tr("Descargar / actualizar MP3C (períodos y calidad)"))
        self.boton_mp3c.clicked.connect(lambda: self.iniciar_descarga("mp3c"))
        f.addRow(self.boton_mp3c)
        self.boton_jpl=QPushButton(tr("Descargar / actualizar períodos de JPL SBDB"))
        self.boton_jpl.clicked.connect(lambda: self.iniciar_descarga("jpl"))
        f.addRow(self.boton_jpl)
        self.boton_alcdef=QPushButton(tr("Descargar / actualizar índice ALCDEF (curvas de luz)"))
        self.boton_alcdef.clicked.connect(lambda: self.iniciar_descarga("alcdef"))
        f.addRow(self.boton_alcdef)
        nota = QLabel(tr("La descarga se guarda y convierte por bloques en la carpeta de datos. "
                      "Puede tardar varios minutos y requiere espacio libre para el catálogo "
                      "anterior y la copia nueva. Los subconjuntos seleccionados no se sobrescriben."))
        nota.setWordWrap(True)
        f.addRow(nota)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(datos)
        tabs.addTab(scroll, tr("Catálogos y efemérides"))

        self.estado = QLabel(tr("Las preferencias se guardan localmente al pulsar Guardar."))
        self.estado.setWordWrap(True)
        layout.addWidget(self.estado)
        self.barra = QProgressBar()
        self.barra.hide()
        layout.addWidget(self.barra)
        self.detener_ng=QPushButton(tr("Finalizar con las leyes NG verificadas hasta ahora"))
        self.detener_ng.clicked.connect(self.detener_descarga_ng)
        self.detener_ng.hide()
        layout.addWidget(self.detener_ng)
        self.botones = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                       QDialogButtonBox.StandardButton.Cancel)
        self.botones.button(QDialogButtonBox.StandardButton.Save).setText(tr("Guardar"))
        self.botones.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        self.botones.accepted.connect(self.guardar)
        self.botones.rejected.connect(self.reject)
        layout.addWidget(self.botones)
        self.actualizar_modo()
        self.actualizar_escala()

    def actualizar_modo(self):
        modo = self.modo.currentIndex()
        self.codigo.setEnabled(modo==1)
        self.consultar.setEnabled(modo==1)
        for c in (self.lat, self.lon, self.elev):
            c.setEnabled(modo==2)

    def actualizar_escala(self):
        self.escala.setText(f"{60*self.ancho.value()/self.nx.value():.3f} × "
                            f"{60*self.alto.value()/self.ny.value():.3f} ″/px")

    def consultar_codigo(self):
        try:
            codigo = self.codigo.text().strip().upper()
            if codigo == "500":
                self.modo.setCurrentIndex(0)
                self.estado.setText(tr("500 corresponde al geocentro."))
                return
            obs = Observatorio.desde_mpc(codigo)
            self.codigo.setText(obs.codigo)
            if not self.observatorio.text().strip():
                self.observatorio.setText(obs.nombre)
            self.estado.setText(tr(f"{obs.codigo} — {obs.nombre} (catálogo MPC local)"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Código MPC"), str(exc))

    def elegir(self, widget, filtro):
        ruta, _ = QFileDialog.getOpenFileName(self, tr("Elegir archivo"), widget.text(), filtro+tr(";;Todos (*)"))
        if ruta:
            widget.setText(ruta)

    def preferencias(self):
        return Configuracion(
            observador=self.observador.text().strip(), observatorio=self.observatorio.text().strip(),
            modo_sitio=("geocentro", "mpc", "manual")[self.modo.currentIndex()],
            codigo_mpc=self.codigo.text(), latitud=self.lat.value(), longitud=self.lon.value(),
            elevacion=self.elev.value(), catalogo=str(Path(self.catalogo.text().strip()).expanduser())
            if self.catalogo.text().strip() else "",
            kernel=str(Path(self.kernel.text().strip()).expanduser()) if self.kernel.text().strip() else "",
            ancho_campo=self.ancho.value(), alto_campo=self.alto.value(),
            pixeles_x=self.nx.value(), pixeles_y=self.ny.value()).validar()

    def elegir_directorio(self):
        ruta = QFileDialog.getExistingDirectory(self, tr("Carpeta de datos"), self.directorio_datos.text())
        if ruta:
            self.directorio_datos.setText(ruta)

    def importar_mpc(self):
        origen, _ = QFileDialog.getOpenFileName(self, tr("Importar MPCORB existente"), str(DATOS),
            tr("MPCORB (*.DAT *.dat *.gz);;Todos (*)"))
        if not origen:
            return
        destino = DATOS / "mpcorb.npy"
        if destino.exists() and QMessageBox.question(self, tr("Importar MPCORB"),
                tr(f"Se reemplazará {destino} después de validar la conversión. ¿Continuar?")) != QMessageBox.StandardButton.Yes:
            return
        self.iniciar_descarga("importar", origen=origen)

    def guardar(self):
        if self.trabajo is not None:
            return
        try:
            cfg = self.preferencias()
            if cfg.modo_sitio == "mpc":
                Observatorio.desde_mpc(cfg.codigo_mpc)
            idioma = self.idioma.currentData()
            destino = Path(self.directorio_datos.text().strip()).expanduser().resolve()
            if destino != DATOS:
                # Only redirect standard paths; explicit selections remain untouched.
                cambios = {}
                for atributo in ("catalogo", "kernel"):
                    ruta = Path(getattr(cfg, atributo))
                    if ruta.parent == DATOS and ruta.name in ("mpcorb.npy", "mpcorb.parquet", "de440s.bsp") and (not ruta.is_file() or (destino / ruta.name).is_file()):
                        cambios[atributo] = str(destino / ruta.name)
                cfg = replace(cfg, **cambios)
            if self.ruta == ARCHIVO_CONFIG:
                rutas.guardar_preferencias(idioma, destino, aplicar=False)
            guardar_configuracion(cfg, self.ruta)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("No se pudo guardar"), str(exc))
        else:
            self.accept()

    def descargar_mpc(self):
        formato = self.formato.currentData()
        destino = DATOS / ("mpcorb.npy" if formato=="numpy" else "mpcorb.parquet")
        respuesta = QMessageBox.question(self, tr("Actualizar MPCORB"),
            tr(f"Se descargará el catálogo oficial completo del MPC y se preparará:\n{destino}\n\n"
            "Si ya existe, se reemplazará sólo después de convertir los datos nuevos. ¿Continuar?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if respuesta == QMessageBox.StandardButton.Yes:
            self.iniciar_descarga(formato)

    def iniciar_descarga(self, tipo, *, origen=None):
        if self.trabajo is not None:
            return
        self.tabs.setEnabled(False)
        self.botones.setEnabled(False)
        self.barra.setRange(0, 0)
        self.barra.show()
        self.detener_ng.setVisible(tipo=="cometas_jpl")
        self.detener_ng.setEnabled(True)
        self.trabajo = DescargaCatalogo(tipo, self, origen=origen)
        self.trabajo.progreso.connect(self.mostrar_avance)
        self.trabajo.listo.connect(self.descarga_lista)
        self.trabajo.error.connect(self.descarga_error)
        self.trabajo.finished.connect(self.finalizar_descarga)
        self.trabajo.start()

    def detener_descarga_ng(self):
        if self.trabajo is not None and self.trabajo.tipo=="cometas_jpl":
            self.trabajo.requestInterruption()
            self.detener_ng.setEnabled(False)
            self.estado.setText(tr("Guardando el catálogo y las leyes ya verificadas…"))

    def mostrar_avance(self, texto, n, total):
        self.estado.setText(texto)
        if total > 0:
            self.barra.setRange(0, 100)
            self.barra.setValue(min(100, 100*n//total))
        else:
            self.barra.setRange(0, 0)

    def descarga_lista(self, resultado):
        if resultado[0] == "mpcorb":
            _, ruta, total = resultado
            self.catalogo.setText(str(ruta))
            self.estado.setText(tr(f"Catálogo actualizado: {total:,} objetos. Pulse Guardar para usarlo."))
        elif resultado[0] == "kernel":
            self.kernel.setText(str(resultado[1]))
            self.estado.setText(tr("Kernel DE440s disponible localmente. Pulse Guardar para usarlo."))
        elif resultado[0] == "cometas_jpl":
            self.estado.setText(tr(f"JPL: {resultado[2]:,} órbitas locales; {resultado[3]} leyes NG pendientes. Disponible sin Internet."))
        elif resultado[0] == "cometas":
            self.estado.setText(tr(f"Cometas: {resultado[2]:,} órbitas preparadas en {resultado[1]}."))
        elif resultado[0] in ("mp3c","jpl","alcdef"):
            tipo,n,version=resultado
            self.estado.setText(tr(f"{tipo.upper()}: {n:,} objetos; edición {version}. Disponible en Filtro."))
        else:
            self.estado.setText(tr(f"Catálogo de observatorios actualizado: {resultado[1]:,} códigos."))

    def descarga_error(self, texto):
        self.estado.setText(tr("No se completó la descarga. ") + texto)

    def finalizar_descarga(self):
        self.trabajo.deleteLater()
        self.trabajo = None
        self.tabs.setEnabled(True)
        self.botones.setEnabled(True)
        self.barra.hide()
        self.detener_ng.hide()
        self.actualizar_modo()

    def reject(self):
        if self.trabajo is not None:
            self.estado.setText(tr("Espere a que termine la actualización antes de cerrar."))
            return
        super().reject()

    def closeEvent(self, evento):
        if self.trabajo is not None:
            self.estado.setText(tr("Espere a que termine la actualización antes de cerrar."))
            evento.ignore()
        else:
            super().closeEvent(evento)


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("orbit_calc")
    ventana = VentanaConfiguracion()
    ventana.show()
    return app.exec()
