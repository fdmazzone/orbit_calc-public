"""Calcula efemérides geocéntricas o topocéntricas de asteroides y cometas."""
import argparse
import sys
import warnings
from pathlib import Path
from time import perf_counter
import numpy as np
from astropy.time import Time
from astropy.utils.exceptions import AstropyWarning
from erfa import ErfaWarning
from orbit_calc import (Observatorio, JPL, calcular_tabla_observacional,
                        leer_asteroides_mat, leer_elementos_mpcorb)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--metodo", choices=("dop853", "colocacion", "ambos"), default="colocacion")
parser.add_argument("--j2-tierra", action=argparse.BooleanOptionalAction, default=True,
                    help="Corrección J2 terrestre (activada por defecto)")
parser.add_argument("--relatividad-solar", action=argparse.BooleanOptionalAction, default=True,
                    help="Corrección solar Schwarzschild 1PN (activada por defecto)")
objetos = parser.add_mutually_exclusive_group()
objetos.add_argument("--numeros", type=int, nargs="+", help="números de asteroides del catálogo")
objetos.add_argument("--codigos", nargs="+", metavar="MPC",
                     help="designaciones compactas MPC, por ejemplo K26Y00N")
objetos.add_argument("--cometas", nargs="+", help="designaciones cometarias: 12P, 3I/ATLAS")
from orbit_calc.cometas import seleccionar_cometas, CATALOGO_COMETAS, avisos_modelos_cometas
parser.add_argument("--desgasificacion",action=argparse.BooleanOptionalAction,default=True)
parser.add_argument("--catalogo-cometas", type=Path, default=CATALOGO_COMETAS)
parser.add_argument("--inicio", default="2025-01-01", help="fecha y hora inicial UTC, AAAA-MM-DD[THH:MM:SS]")
parser.add_argument("--dias", type=int, default=10)
parser.add_argument("--jpl", type=Path, default=Path(__file__).parent/"datos/de440s.bsp")
parser.add_argument("--catalogo", type=Path, default=Path(__file__).parent/"datos/mpcorb.npy")
sitio = parser.add_mutually_exclusive_group()
sitio.add_argument("--observatorio", metavar="MPC", help="código MPC del observatorio")
sitio.add_argument("--coordenadas", type=float, nargs=3, metavar=("LAT", "LON", "ELEV"),
                   help="latitud y longitud WGS84 (grados, este positivo) y elevación (m)")
args = parser.parse_args()
observatorio = None
try:
    if args.observatorio:
        observatorio = Observatorio.desde_mpc(args.observatorio)
    elif args.coordenadas:
        observatorio = Observatorio.desde_coordenadas(*args.coordenadas)
except (ValueError, OSError) as exc:
    parser.error(str(exc))
if observatorio:
    print("Observatorio:", observatorio.codigo or "manual", observatorio.nombre)
if args.dias < 1:
    parser.error("--dias debe ser positivo")
try:
    if args.cometas:
        elementos = seleccionar_cometas(args.catalogo_cometas, args.cometas)
        if args.desgasificacion:
            for aviso in avisos_modelos_cometas(elementos): print("Aviso:",aviso,file=sys.stderr)
    elif args.codigos:
        elementos = leer_elementos_mpcorb(args.catalogo, codigos=args.codigos)
    elif args.catalogo.suffix.lower() == ".mat":
        elementos = leer_asteroides_mat(args.catalogo, args.numeros or [1])
    else:
        elementos = leer_elementos_mpcorb(args.catalogo, args.numeros or [1])
except (ValueError, OSError, RuntimeError) as exc:
    parser.error(str(exc))
print("Catálogo:", args.catalogo_cometas if args.cometas else args.catalogo)
if args.cometas:
    print("Cometas: magnitud total m1 estimada.")
    for e in elementos:
        print(e.nombre,e.fuente,e.referencia,"Marsden activo" if e.marsden and e.marsden.activo and args.desgasificacion else "sin desgasificación")
print("Modelo dinámico: masas puntuales" + (" + J2 terrestre" if args.j2_tierra else "")
      + (" + relatividad solar 1PN" if args.relatividad_solar else ""))
def mostrar_efemerides():
    # Fechas julianas UTC; Astropy realiza la conversión a TDB.
    inicio = Time(args.inicio, scale="utc")
    fechas = Time(inicio.jd1, inicio.jd2+np.arange(args.dias), format="jd", scale="utc")
    metodos = ("dop853", "colocacion") if args.metodo == "ambos" else (args.metodo,)
    resultados = []
    with JPL(args.jpl) as jpl:
        for metodo in metodos:
            a = perf_counter()
            ef, tabla = calcular_tabla_observacional(
                fechas, elementos, jpl=jpl, observatorio=observatorio, metodo=metodo,
                j2_tierra=args.j2_tierra, relatividad_solar=args.relatividad_solar,desgasificacion=args.desgasificacion)
            print(f"\nMétodo: {metodo} — {perf_counter()-a:.3f} s (sin carga del catálogo)")
            resultados.append(ef.pos_bari[:len(fechas), ef.cantidad_planetas:])
            columnas = [
                ("ar", "AR (h)", 10, 6), ("de", "DE (°)", 10, 6),
                ("magnitud", "V (H-G)", 8, 2), ("magnitud_cometa", "m1", 8, 2), ("delta", "Delta (UA)", 12, 8),
                ("movimiento", 'Mov ("/min)', 11, 4), ("pa", "PA (°)", 8, 2),
                ("altura", "Alt (°)", 8, 2), ("azimut", "Az (°)", 8, 2),
                ("fase", "Fase (°)", 8, 2), ("angulo_horario", "AH (h)", 8, 2),
                ("elong_luna", "El.L (°)", 8, 2),
                ("iluminacion_luna", "Ilum.L", 7, 3), ("altura_luna", "Alt.L (°)", 9, 2),
                ("elong_sol", "El.S (°)", 8, 2), ("altura_sol", "Alt.S (°)", 9, 2),
            ]
            visibles = [(tabla[k], h, w, p) for k, h, w, p in columnas if k in tabla]
            for i, e in enumerate(elementos):
                print(e.nombre)
                print("UTC".ljust(19), *(f"{h:>{w}}" for _, h, w, _ in visibles))
                for fila, fecha in enumerate(fechas.iso):
                    valores = [f"{v[fila, i]:>{w}.{p}f}" if np.isfinite(v[fila, i])
                               else f"{'—':>{w}}" for v, _, w, p in visibles]
                    print(fecha[:19], *valores)
    if len(resultados) == 2:
        dif = resultados[0] - resultados[1]
        print("\nMáxima diferencia entre integradores:",
              f"{np.max(np.linalg.norm(dif,axis=-1))*149597870700:.6f} m")


# Los avisos de cobertura pueden repetirse en cada conversión y método.
with warnings.catch_warnings(record=True) as avisos:
    mostrar_efemerides()

utc_aproximado = False
polo_aproximado = False
for aviso in avisos:
    mensaje = str(aviso.message)
    if issubclass(aviso.category, ErfaWarning) and "dubious year" in mensaje:
        utc_aproximado = True
    elif issubclass(aviso.category, AstropyWarning) and mensaje.startswith(
            "Tried to get polar motions for times "):
        polo_aproximado = True
    else:
        warnings.showwarning(aviso.message, aviso.category, aviso.filename,
                             aviso.lineno, line=aviso.line)

aproximaciones = []
if utc_aproximado:
    aproximaciones.append("conversión UTC fuera del período fiable de segundos intercalares")
if polo_aproximado:
    aproximaciones.append("movimiento polar medio fuera de la cobertura IERS")
if aproximaciones:
    print("Aviso de precisión temporal: " + " y ".join(aproximaciones) + ".", file=sys.stderr)
