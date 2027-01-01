"""Collect distribution metadata and available license texts for a private test bundle.

A license review is still necessary before public redistribution.
"""
from importlib.metadata import distributions
from pathlib import Path
import shutil
import sys


def recopilar(destino):
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    lista = []
    for d in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
        nombre = d.metadata["Name"]
        version = d.version
        lista.append(f"{nombre}=={version}\n")
        carpeta = destino / nombre
        for archivo in d.files or ():
            partes = archivo.parts
            if not any(p.endswith(".dist-info") for p in partes):
                continue
            n = archivo.name.lower()
            if not ("licenses" in partes or n.startswith(("license", "copying", "notice", "authors"))
                    or n == "metadata"):
                continue
            origen = Path(d.locate_file(archivo))
            if origen.is_file():
                relativo = Path(*partes[1:])
                salida = carpeta / relativo
                salida.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origen, salida)
    for n in ("LICENSE.txt", "LICENSE"):
        p = Path(sys.base_prefix) / n
        if p.is_file():
            shutil.copy2(p, destino / "Python-LICENSE.txt")
            break
    (destino / "versiones.txt").write_text("".join(lista), encoding="utf-8")
    (destino / "LEEME.txt").write_text(
        "Third-party software notices from the build environment.\n"
        "The bundled dependencies retain their own licenses.\n"
        "For Qt / PySide6 sources and licensing: https://www.qt.io/licensing/\n"
        "For Python packages and upstream source links, see the METADATA files.\n"
        "A separate redistribution review is necessary before a public release.\n",
        encoding="utf-8")


if __name__ == "__main__":
    recopilar(sys.argv[1])
