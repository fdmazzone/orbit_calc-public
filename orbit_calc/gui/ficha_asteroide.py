"""Ficha de un objeto de Filtro: datos locales y consultas bajo demanda."""
from .idioma import tr
from html import escape
import math
from PySide6.QtCore import QThread, Signal, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTabWidget, QWidget, QTextBrowser, QProgressBar)

from ..filtro import COLUMNAS, CAMPOS_CIELO, CAMPOS_GEOMETRIA, valor_texto
from ..ficha_asteroide import (consultar_jpl, consultar_ssodnet, periodos_mp3c, sesiones_alcdef,
                               enlaces, momento_consulta)


def _tabla(encabezados, filas):
    h = "<table cellspacing='0' cellpadding='5' border='1'><thead><tr>"
    h += "".join(f"<th>{escape(str(x))}</th>" for x in encabezados)+"</tr></thead><tbody>"
    for fila in filas:
        h += "<tr>"+"".join("<td>"+escape(str(x))+"</td>" for x in fila)+"</tr>"
    return h+"</tbody></table>"


def _fmt(x,p=2):
    return f"{x:.{p}f}" if math.isfinite(x) else "—"


class TrabajoFicha(QThread):
    listo=Signal(str,object)
    error=Signal(str,str)

    def __init__(self,fuente,numero,desig,parent=None):
        super().__init__(parent)
        self.fuente,self.numero,self.desig=fuente,numero,desig

    def run(self):
        try:
            fn={"mp3c":periodos_mp3c,"alcdef":sesiones_alcdef,
                "jpl":consultar_jpl,"ssodnet":consultar_ssodnet}[self.fuente]
            self.listo.emit(self.fuente,fn(self.numero,self.desig))
        except Exception as exc:
            self.error.emit(self.fuente,f"{type(exc).__name__}: {exc}")


class FichaAsteroide(QDialog):
    def __init__(self,fila,fuentes,parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("orbit_calc — Ficha del asteroide"))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(820,590)
        self.numero=int(fila["numero"]);self.desig=valor_texto(fila["designacion"])
        self.fila=fila.copy();self.trabajo=None;self.fuentes=fuentes.copy()
        r=QVBoxLayout(self)
        titulo=QLabel(self.desig);titulo.setTextFormat(Qt.TextFormat.PlainText)
        fuente=titulo.font();fuente.setPointSize(fuente.pointSize()+3);fuente.setBold(True);titulo.setFont(fuente)
        r.addWidget(titulo)
        self.tabs=QTabWidget();r.addWidget(self.tabs,1)
        self.browsers={};self.botones={}
        resumen=QTextBrowser();resumen.setOpenExternalLinks(True);self.tabs.addTab(resumen,tr("Resumen local"))
        cielo = [*CAMPOS_CIELO,*CAMPOS_GEOMETRIA,"D"]
        fotometria = [k for k in COLUMNAS if k.startswith(("alcdef_","periodo_","mp3c_","U_mp3c"))]
        orbital = [k for k in COLUMNAS if k not in cielo+fotometria+["designacion"]]
        h="<h3>MPCORB y fuentes activadas al filtrar</h3>"
        if fuentes: h+="<p>"+escape(" · ".join(f"{k.upper()}: {v}" for k,v in fuentes.items()))+"</p>"
        for titulo,campos in ((tr("Órbita y astrometría"),orbital),(tr("Geometría y condiciones de observación"),cielo),
                               (tr("Fotometría histórica y períodos publicados"),fotometria)):
            filas=[]
            for k in campos:
                v=valor_texto(fila[k],COLUMNAS[k][1])
                if k in ("numero","observaciones","oposiciones","clase") and int(fila[k]) < (1 if k=="numero" else 0):
                    v=""
                filas.append((tr(COLUMNAS[k][0]),v or "—"))
            h+=f"<h3>{titulo}</h3>"+_tabla((tr("Propiedad"),tr("Valor")),filas)
        h+="<p>D: distancia angular mínima a un PAB archivado; no garantiza información nueva sobre la forma. —: dato no disponible o no calculado.</p>"
        h+="<p>Los períodos de las distintas fuentes no se promedian. Los datos ausentes no prueban que el objeto no se haya observado.</p>"
        h+="<h3>Otras fuentes en Internet</h3>"
        for titulo,url in enlaces(self.numero,self.desig).items():
            h+=f"<p><a href='{escape(url,quote=True)}'>{escape(titulo)}</a></p>"
        h+="<p>MPC Explorer y ALCDEF abren su buscador general; use el identificador del encabezado.</p>"
        resumen.setHtml(h)
        for k,titulo,boton,nota in (
            ("mp3c",tr("MP3C local"),tr("Ver determinaciones publicadas"),tr("Tabla local de períodos individuales, calidad, tipo y referencias. La ficha web de MP3C permite explorar muchas otras propiedades.")),
            ("alcdef",tr("ALCDEF local"),tr("Ver sesiones históricas"),tr("Resumen por bloque: fechas, duración, errores informados, filtro, fase y PAB. No se recalculan las curvas.")),
            ("jpl",tr("JPL en línea"),tr("Consultar JPL SBDB"),tr("Consulta puntual a NASA/JPL de propiedades físicas y orbitales, incertidumbres y referencias.")),
            ("ssodnet",tr("SsODNet en línea"),tr("Consultar SsODNet (IMCCE)"),tr("Consulta puntual de la ssoCard, con propiedades físicas, rotación, taxonomía, polos y referencias."))):
            panel=QWidget();l=QVBoxLayout(panel)
            label=QLabel(nota);label.setWordWrap(True);l.addWidget(label)
            fila_bot=QHBoxLayout();b=QPushButton(boton);b.clicked.connect(lambda _,k=k:self.consultar(k))
            fila_bot.addWidget(b);self.botones[k]=b
            opcion={"mp3c":tr("MP3C · ficha completa"),"alcdef":"ALCDEF","jpl":"JPL · SBDB Lookup","ssodnet":"SsODNet · ssoCard (JSON)"}[k]
            url=enlaces(self.numero,self.desig)[opcion]
            abrir=QPushButton(tr("Abrir fuente en navegador"));abrir.clicked.connect(lambda _,url=url:QDesktopServices.openUrl(QUrl(url)))
            fila_bot.addWidget(abrir);fila_bot.addStretch();l.addLayout(fila_bot)
            browser=QTextBrowser();browser.setOpenExternalLinks(True);l.addWidget(browser,1)
            self.browsers[k]=browser;self.tabs.addTab(panel,titulo)
        self.estado=QLabel(tr("Las consultas en línea sólo se realizan al pulsar su botón."))
        self.estado.setWordWrap(True);r.addWidget(self.estado)
        self.barra=QProgressBar();self.barra.setRange(0,0);self.barra.hide();r.addWidget(self.barra)
        cerrar=QPushButton(tr("Cerrar"));cerrar.clicked.connect(self.close);r.addWidget(cerrar,alignment=Qt.AlignmentFlag.AlignRight)

    def consultar(self,k):
        if self.trabajo: return
        self.estado.setText(tr("Consultando ")+k.upper()+"…")
        self.barra.show()
        for b in self.botones.values(): b.setEnabled(False)
        self.trabajo=TrabajoFicha(k,self.numero,self.desig,self)
        self.trabajo.listo.connect(self.mostrar)
        self.trabajo.error.connect(self.error)
        self.trabajo.finished.connect(self.finalizar)
        self.trabajo.start()

    def mostrar(self,k,datos):
        if k=="mp3c":
            if not datos:
                h="<p>Sin determinaciones en la copia local.</p>"
            else:
                h="<table cellspacing='0' cellpadding='5' border='1'><tr>"
                h+="".join(f"<th>{x}</th>" for x in (tr("Período (h)"),tr("Calidad"),tr("Tipo"),tr("Método"),tr("Autor"),tr("Referencia")))+"</tr>"
                for x in datos:
                    ref=escape(x[5])
                    if x[6].startswith("https://"):
                        ref=f"<a href='{escape(x[6],quote=True)}'>{ref}</a>"
                    h+="<tr>"+"".join(f"<td>{escape(v)}</td>" for v in x[:5])+f"<td>{ref}</td></tr>"
                h+="</table><p>Pulse una referencia para abrir la publicación.</p>"
        elif k=="alcdef":
            filas=[]
            for n,ne,se,horas,fecha,fase,lon,lat,filtro,mpc in sorted(datos,key=lambda x:str(x[4])):
                filas.append((str(fecha or "—"),mpc,filtro,n,_fmt(horas),_fmt(se/ne,4) if ne else "—",
                              _fmt(100*ne/n,1),_fmt(fase),_fmt(lon),_fmt(lat)))
            h=_tabla((tr("Fecha"),"MPC",tr("Filtro"),"N",tr("Horas"),tr("σ medio (mag)"),"σ (%)",tr("Fase °"),"PABL °","PABB °"),filas) if filas else "<p>No se encontraron bloques para el identificador exacto en el ZIP local.</p>"
        else:
            nombre,filas=datos
            h="<h3>"+escape(nombre)+"</h3><p>Consulta: "+escape(momento_consulta())+"</p>"
            h+=_tabla((tr("Propiedad"),tr("Valor"),tr("Referencia / notas")),filas) if filas else "<p>La fuente no informó propiedades para este cuerpo.</p>"
        self.browsers[k].setHtml(h)
        self.estado.setText(tr(f"{k.upper()} · consulta completada."))

    def error(self,k,txt):
        self.browsers[k].setPlainText(tr("No se completó la consulta. Puede reintentar o abrir la fuente en el navegador.\n\n")+txt)
        self.estado.setText(tr(f"{k.upper()} · no se completó la consulta."))

    def finalizar(self):
        self.barra.hide()
        for b in self.botones.values(): b.setEnabled(True)
        self.trabajo.deleteLater();self.trabajo=None

    def reject(self):
        if self.trabajo:
            self.estado.setText(tr("Espere a que termine la consulta antes de cerrar."))
            return
        super().reject()

    def closeEvent(self,evento):
        if self.trabajo:
            self.estado.setText(tr("Espere a que termine la consulta antes de cerrar."));evento.ignore()
        else:
            super().closeEvent(evento)
