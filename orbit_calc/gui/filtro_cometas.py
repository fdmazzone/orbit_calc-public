"""Resultados cometarios de Filtro; no confundirlos con MPCORB."""
from .idioma import tr
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QTableView,
                              QFileDialog,QMessageBox,QAbstractItemView,QHeaderView)
from .filtro import ModeloFiltro
from .efemerides import configurar_fuente_tabla
from orbit_calc.filtro import valor_texto


class ModeloCometas(ModeloFiltro):
    def headerData(self,seccion,orientacion,rol=Qt.ItemDataRole.DisplayRole):
        if rol==Qt.ItemDataRole.DisplayRole and orientacion==Qt.Orientation.Horizontal:
            k=self.columnas[seccion]
            if k in ("tipo","magnitud"):
                return {"tipo":tr("Clase"),"magnitud":"Mag m1"}[k]
        return super().headerData(seccion,orientacion,rol)

    def data(self,index,rol=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        if self.columnas[index.column()]=="tipo":
            if rol==Qt.ItemDataRole.DisplayRole:
                return valor_texto(self.r.fila(int(self.orden[index.row()]))["tipo"])
            return None
        return super().data(index,rol)


class VentanaFiltroCometasResultados(QDialog):
    def __init__(self,r,abrir_efemerides,parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.r=r;self.abrir_efemerides=abrir_efemerides
        self.setWindowTitle(tr("orbit_calc — Cometas seleccionados"))
        self.resize(1050,550)
        l=QVBoxLayout(self)
        nota=QLabel(tr(f"{len(r)} de {r.total} órbitas · {r.solicitud.fecha_utc} UTC · {r.segundos:.2f} s\n"
                    "Cribado por cónicas sin perturbaciones. m1 es magnitud total estimada. "
                    "Seleccione objetivos para refinarlos en Efemérides."))
        nota.setWordWrap(True);l.addWidget(nota)
        self.tabla=QTableView();configurar_fuente_tabla(self.tabla)
        self.modelo=ModeloCometas(r,self.tabla);self.tabla.setModel(self.modelo)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tabla.setSortingEnabled(True)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tabla.setColumnWidth(0,220)
        self.tabla.doubleClicked.connect(lambda _:self.ficha())
        l.addWidget(self.tabla,1)
        botones=QHBoxLayout()
        for nombre,accion in ((tr("Ficha del cometa…"),self.ficha),(tr("Abrir selección en Efemérides"),self.abrir),
                             (tr("Exportar CSV…"),self.exportar),(tr("Cerrar"),self.close)):
            b=QPushButton(nombre);b.clicked.connect(accion);botones.addWidget(b)
        l.addLayout(botones)

    def indices(self):
        return [int(self.modelo.orden[i.row()]) for i in self.tabla.selectionModel().selectedRows()]

    def ficha(self):
        ids=self.indices()
        if not ids: return
        f=self.r.fila(ids[0])
        jpl="escala" in f.dtype.names
        escala=valor_texto(f["escala"]).upper() if jpl else "TT"
        texto="\n".join(f"{etiqueta}: {valor_texto(f[k],p)}" for k,etiqueta,p in (
            ("codigo","SPK-ID" if jpl else tr("Código MPC"),None),("tipo",tr("Clase"),None),("epoca",tr("Época JD ")+escala,4),
            ("tp",tr("Perihelio JD ")+escala,6),("q",tr("Distancia perihelio UA"),7),("e",tr("Excentricidad"),7),
            ("peri",tr("Argumento del perihelio °"),4),("node",tr("Nodo °"),4),("incli",tr("Inclinación °"),4),
            ("H",tr("H cometaria"),2),("G",tr("Índice de actividad G"),2),("referencia",tr("Referencia orbital"),None)))
        if jpl:
            texto+=tr("\nFuente: JPL SBDB (véase referencia del ajuste)")
            texto+=tr("\nÚltima observación: ")+valor_texto(f["ultima_obs"])
            texto+=tr("\nModelo NG: ")+{"sin_ng":tr("sin coeficientes"),"verificado":"verificado","pendiente":tr("pendiente de verificar; sólo gravedad")}.get(valor_texto(f["modelo_ng"]),"")
        if not f["epoca_explicita"]: texto+=tr("\nÉpoca ausente: se usa el perihelio.")
        QMessageBox.information(self,valor_texto(f["designacion"]),texto)

    def abrir(self):
        ids=self.indices()
        if not ids:
            QMessageBox.information(self,tr("Cometas"),tr("Seleccione uno o más cometas."))
            return
        objetos=", ".join(valor_texto(self.r.fila(i)["codigo"]) for i in ids)
        self.abrir_efemerides(self.r.solicitud,self.r.solicitud.catalogo,objetos)

    def exportar(self):
        ruta,_=QFileDialog.getSaveFileName(self,tr("Exportar cometas"),"cometas_filtrados.csv","CSV (*.csv)")
        if not ruta: return
        try: self.r.exportar_csv(Path(ruta),self.indices() or None)
        except Exception as exc: QMessageBox.warning(self,tr("Exportar"),str(exc))
