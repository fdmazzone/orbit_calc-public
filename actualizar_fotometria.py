"""Descarga o importa MP3C, JPL SBDB y ALCDEF para Filtro."""
import argparse
from orbit_calc.fotometria_catalogos import actualizar_fotometria
if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("tipo",choices=["mp3c","jpl","alcdef"])
    p.add_argument("--origen",help="ZIP oficial, JSON JPL o carpeta con tablas MP3C ya descargadas")
    a=p.parse_args()
    ruta,n,version=actualizar_fotometria(a.tipo,origen=a.origen,
        progreso=lambda texto,*_: print(texto,flush=True))
    print(f"{ruta}: {n:,} objetos identificados; versión {version}")
