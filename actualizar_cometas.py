"""Actualiza explícitamente la base local de cometas (JPL por defecto; MPC opcional)."""
import argparse
from orbit_calc.cometas import actualizar_cometas
from orbit_calc.cometas_jpl import actualizar_catalogo_cometas_jpl

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fuente",choices=("jpl","mpc"),default="jpl")
    p.add_argument("--origen",help="Importar respuesta SBDB Query JSON o CometEls.txt")
    p.add_argument("--solo-elementos",action="store_true",help="No consultar nuevas leyes NG; reutilizar las ya verificadas. Con --origen, no usa Internet.")
    args=p.parse_args()
    def progreso(texto,n,total):
        if not total or n%10==0 or n==total: print(texto,flush=True)
    if args.fuente=="jpl":
        ruta,n,pendientes=actualizar_catalogo_cometas_jpl(origen=args.origen,solo_elementos=args.solo_elementos,progreso=progreso)
        print(f"{ruta}: {n:,} registros; {pendientes} leyes NG pendientes (sólo gravedad para esos objetos)")
    else:
        ruta,n=actualizar_cometas(origen=args.origen,progreso=progreso)
        print(f"{ruta}: {n:,} registros")
