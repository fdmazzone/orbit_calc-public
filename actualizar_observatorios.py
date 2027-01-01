"""Actualiza la copia local de la lista oficial de observatorios MPC."""
from orbit_calc.observatorios import CATALOGO_MPC, actualizar_catalogo_mpc


if __name__ == "__main__":
    cantidad = actualizar_catalogo_mpc()
    print(f"{cantidad:,} códigos MPC guardados en {CATALOGO_MPC}")
