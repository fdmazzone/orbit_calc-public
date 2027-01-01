"""English UI display dictionary. Numeric data, file formats and keys are unchanged."""
import json
import re
from pathlib import Path
from functools import lru_cache
import orbit_calc_rutas as rutas

@lru_cache(maxsize=1)
def _catalogo():
    ruta = Path(__file__).with_name("idioma_en.json")
    tabla = json.loads(ruta.read_text(encoding="utf-8"))
    exactas, patrones = {}, []
    for original, ingles in tabla.items():
        if not re.search(r"\{\d+\}", original):
            exactas[original] = ingles
            continue
        partes = re.split(r"(\{\d+\})", original)
        expresion = "".join("(?P<g"+p[1:-1]+">.*?)" if re.fullmatch(r"\{\d+\}",p) else re.escape(p) for p in partes)
        patrones.append((re.compile("^"+expresion+"$",re.S), ingles))
    return exactas, patrones

def tr(texto):
    """Translate only user-visible labels; never alter an unrecognized string."""
    if rutas.IDIOMA != "en" or not isinstance(texto, str):
        return texto
    exactas, patrones = _catalogo()
    if texto in exactas:
        return exactas[texto]
    for patron, plantilla in patrones:
        if m := patron.fullmatch(texto):
            return re.sub(r"\{(\d+)\}",lambda g:m.group("g"+g[1]),plantilla)
    return texto

def instalar_idioma(app):
    from PySide6.QtCore import QLocale, QTranslator, QLibraryInfo
    idioma = rutas.IDIOMA
    QLocale.setDefault(QLocale("en_US" if idioma == "en" else "es_AR"))
    # Standard Qt dialogs, buttons and toolbars.
    translator = QTranslator(app)
    if translator.load("qtbase_"+idioma, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app._orbit_qt_translator = translator
