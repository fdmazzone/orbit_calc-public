"""Regression checks for the installed GUI, without downloads or user data."""
import tempfile
from pathlib import Path
import time

import numpy as np


def comprobar_carta(app):
    """Open the actual result dialog and its chart, then render a local CCD."""
    from .efemerides import VentanaResultados
    from .servicio import Resultado, Solicitud

    resultado = Resultado(
        Solicitud("1", "2027-01-02", 86400., 1, Path("mpcorb.npy"), Path("de440s.bsp")),
        ("2027-01-02 00:00:00",), ("(1) Ceres",), "I20 — Río Cuarto",
        {"ar": np.array([[7.4]]), "de": np.array([[29.]]),
         "magnitud": np.array([[12.]]), "movimiento": np.array([[1.]]),
         "pa": np.array([[45.]])}, 0., (),
    )
    ventana = VentanaResultados(resultado)
    ventana.show()
    app.processEvents()
    # This used to fail while computing Qt font metrics for the new dialog.
    ventana.abrir_carta()
    app.processEvents()
    carta = ventana.cartas[0]
    assert carta.isVisible(), "Star chart did not open"
    errores = []
    with tempfile.TemporaryDirectory(prefix="orbit-carta-test-") as tmp:
        ruta = Path(tmp) / "gaia.csv"
        ruta.write_text(
            "source_id,ra,dec,ref_epoch,pmra,pmdec,parallax,phot_g_mean_mag\n"
            "1001,111.01,29.01,2016,0,0,0,13\n"
            "1002,110.98,29.00,2016,0,0,0,16\n"
            "1003,111.00,28.98,2016,0,0,0,17\n",
            encoding="utf-8",
        )
        carta.csv.setText(str(ruta))
        # Collect exceptions instead of blocking on a modal warning in a test.
        carta.error = errores.append
        carta.iniciar()
        fin = time.monotonic() + 30
        while carta.trabajo is not None and time.monotonic() < fin:
            app.processEvents()
            time.sleep(.02)
        assert carta.trabajo is None, "CCD generation timed out"
        assert not errores, errores
        assert carta.ultima is not None, "CCD image missing"
        assert carta.ultima.carta.visibles.sum() == 3
        assert np.isfinite(carta.ultima.imagen).all()
        carta.canvas.draw()
        carta.close()
        app.processEvents()
        ventana.close()
        app.processEvents()
    print("Star chart / synthetic CCD OK (local Gaia CSV)", flush=True)
