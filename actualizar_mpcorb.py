"""Convierte MPCORB.DAT.gz en Parquet (o NumPy portátil) y muestra estadísticas."""
import argparse
from pathlib import Path
from time import perf_counter
from orbit_calc.mpcorb import convertir_mpcorb, decodificar_epoca

RAIZ = Path(__file__).resolve().parent

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--origen",type=Path,default=RAIZ/"datos/MPCORB.DAT.gz")
    p.add_argument("--destino",type=Path)
    p.add_argument("--formato",choices=("parquet","numpy"),default="parquet")
    p.add_argument("--bloque",type=int,default=50_000)
    p.add_argument("--sobrescribir",action="store_true")
    args = p.parse_args()
    destino = args.destino or RAIZ/"datos"/("mpcorb.parquet" if args.formato=="parquet" else "mpcorb.npy")
    t = perf_counter()
    try:
        stats = convertir_mpcorb(args.origen,destino,formato=args.formato,tamano=args.bloque,
                 progreso=lambda n:print(f"Procesados: {n:,}",flush=True),
                 sobrescribir=args.sobrescribir)
    except (RuntimeError,ValueError,OSError) as exc:
        p.exit(1,f"Error: {exc}\n")
    print(f"\nTotal: {stats['total']:,}; numerados: {stats['numerados']:,}; "
          f"NEO: {stats['neo']:,}; PHA: {stats['pha']:,}")
    print(f"Fechas de última observación faltantes o incompletas: {stats['ultima_obs_no_interpretable']:,}")
    epoca, n = stats["epocas"].most_common(1)[0]
    print(f"Época más frecuente: {epoca} (JD TT {decodificar_epoca(epoca)}) — "
          f"{n:,}/{stats['total']:,}")
    print(f"{destino}: {destino.stat().st_size/2**20:.1f} MiB; {perf_counter()-t:.2f} s")

if __name__ == "__main__":
    main()
