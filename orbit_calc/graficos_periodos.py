"""Figuras científicas de Períodos, independientes de la GUI."""
from textwrap import fill

import numpy as np
from astropy.time import Time

# Paleta y marcadores redundantes: no depender solamente del color.
_COLORES = ("#1457a5", "#d55e00", "#009e73", "#8043a4",
            "#056d86", "#bb8500", "#b63e63", "#525252")
_MARCADORES = ("o", "D", "^", "v", "s", ">", "<", "P")


def _fecha_sesion(sesion, escala):
    fechas = Time([np.min(sesion.jd), np.max(sesion.jd)], format="jd",
                  scale=escala).utc.isot
    a, b = (fecha[:10].replace("-", "/") for fecha in fechas)
    if a == b:
        return a
    return a + ("–"+b[-2:] if a[:7] == b[:7] else "–"+b)


def _resumen_ajuste(resultado, indice, incluidos):
    """Resumen en inglés para las figuras exportadas."""
    periodo, rms = resultado.candidatos[indice]
    ajuste = resultado.curvas[indice]
    sigma = ajuste.sigma_periodo_h
    texto = f"Period: {periodo:.6f}"
    if np.isfinite(sigma):
        texto += f" ± {sigma:.2g}"
    texto += " h" + (" (1σ)" if np.isfinite(sigma) else "")
    texto += f"\nAmplitude: {np.ptp(ajuste.modelo):.3f} mag"
    texto += f"\nRMS: {rms:.4f} mag  •  N = {incluidos.sum()}"
    if resultado.metodo == "huber":
        texto += f"\nHuber: {ajuste.criterio:.5f} mag (δ={resultado.huber_delta:.5g})"
    elif resultado.rechazo_sigma is not None:
        texto += f"/{len(incluidos)}\nRejection: {resultado.rechazo_sigma:g} × RMS"
    return texto


def dibujar_periodos(figura, sesiones, resultado, indice=0, preparacion=None, *,
                     vista="completa", resumen=True, interactivo=False, barras="residuos"):
    """Traza todas las vistas o una sola: curva, barrido o histograma.

    El resumen de exportación es parte del título de la leyenda, que lo
    distribuye junto con los marcadores sin posiciones verticales fijas.
    En la GUI se puede omitir (el resumen se muestra como texto externo)
    y activar el desplazamiento de la leyenda con el ratón.
    Por defecto reproduce las barras de residuos de MATLAB: ±|r|/2
    alrededor de cada medición incluida. No son incertidumbres. Las
    barras de incertidumbre informada son una alternativa explícita.
    """
    if vista not in ("completa", "curva", "barrido", "histograma"):
        raise ValueError("Vista de Períodos desconocida")
    if barras not in ("residuos", "incertidumbres", "ninguna"):
        raise ValueError("Tipo de barras desconocido")
    figura.clear()
    sesiones = tuple(sesiones)
    periodo, _ = resultado.candidatos[indice]
    ajuste = resultado.curvas[indice]
    escala = preparacion.escala_entrada if preparacion else "utc"
    objetos = sorted({s.objeto for s in sesiones if s.objeto})
    objeto = preparacion.objeto if preparacion else (objetos[0] if len(objetos) == 1 else "")
    autores = list(dict.fromkeys(s.observador for s in sesiones if s.observador))
    titulo = objeto or "Asteroid light curve"
    if autores and vista in ("completa", "curva"):
        titulo += "  •  " + ", ".join(autores)
    if vista in ("barrido", "histograma"):
        titulo += f"  •  P = {periodo:.6f} h"
    largo = len(titulo) > 65
    figura.suptitle(fill(titulo, width=60) if largo else titulo,
                   fontsize=11 if largo else 13, fontweight="bold")
    fase = ficha = barrido = hist = None
    if vista == "completa":
        grid = figura.add_gridspec(2, 2, width_ratios=(3.1, 1.5), height_ratios=(2.5, 1))
        fase = figura.add_subplot(grid[0, 0])
        ficha = figura.add_subplot(grid[0, 1])
        barrido = figura.add_subplot(grid[1, 0])
        hist = figura.add_subplot(grid[1, 1])
    elif vista == "curva":
        grid = figura.add_gridspec(1, 2, width_ratios=(3.1, 1.5))
        fase = figura.add_subplot(grid[0, 0])
        ficha = figura.add_subplot(grid[0, 1])
    elif vista == "barrido":
        barrido = figura.add_subplot()
    else:
        hist = figura.add_subplot()

    incluidos = ajuste.incluidas if ajuste.incluidas is not None else np.ones(len(ajuste.fase), dtype=bool)
    if fase is not None:
        ficha.axis("off")
        leyendas, simbolos = [], []
        for i, sesion in enumerate(sesiones):
            pertenece = resultado.sesion == i
            mascara = pertenece & incluidos
            color, marca = _COLORES[i % 8], _MARCADORES[i % 8]
            x, y = ajuste.fase[mascara], ajuste.magnitud_corregida[mascara]
            yerr = None
            if barras == "residuos" and ajuste.residuos is not None:
                yerr = .5*np.abs(ajuste.residuos[mascara])
            elif barras == "incertidumbres" and sesion.incertidumbre_mag is not None:
                yerr = sesion.incertidumbre_mag[incluidos[pertenece]]
            if yerr is not None:
                puntos = fase.errorbar(x, y, yerr=yerr, fmt=marca,
                                       linestyle="none", markersize=4.3, color=color,
                                       elinewidth=.7, capsize=1.8, alpha=.82)
            else:
                puntos = fase.plot(x, y, marker=marca, linestyle="none", markersize=4.3,
                                   color=color, alpha=.82)[0]
            codigo = sesion.observatorio or f"S{i+1}"
            leyendas.append(f"{codigo}  {_fecha_sesion(sesion, escala)}  {ajuste.offsets[i]:+.3f}  {len(x):3d}")
            simbolos.append(puntos)
        modelo, = fase.plot(resultado.fase_modelo, ajuste.modelo, color="#191919", lw=1.65)
        simbolos.append(modelo)
        leyendas.append("Fitted curve")
        fase.set(xlim=(-.01, 1.01), xlabel="Period phase",
                 ylabel="Reduced magnitude (mag)" if preparacion and preparacion.distancias
                 else "Aligned magnitude (mag)")
        fase.invert_yaxis()
        fase.set_xticks(np.linspace(0, 1, 11))
        titulo_leyenda = "Site / UTC date / offset / N"
        if resumen:
            titulo_leyenda = _resumen_ajuste(resultado, indice, incluidos) + "\n\n" + titulo_leyenda
        # Un único contenedor para título y entradas: Matplotlib calcula
        # su tamaño real; el título jamás se superpone a los marcadores.
        leyenda = ficha.legend(simbolos, leyendas, title=titulo_leyenda,
                               loc="upper left", bbox_to_anchor=(0, 1),
                               frameon=False, borderaxespad=0, title_fontsize=8.5,
                               fontsize=7.5 if len(sesiones) <= 10 else 6,
                               handlelength=1.5, labelspacing=.35, columnspacing=.6,
                               ncol=max(1, int(np.ceil(len(sesiones)/14))),
                               alignment="left")
        leyenda.get_title().set_multialignment("left")
        if interactivo:
            leyenda.set_draggable(True)

    robusto = resultado.metodo == "huber"
    if barrido is not None:
        valores = resultado.criterio_barrido if robusto else resultado.rms
        barrido.plot(resultado.periodos_h, valores, color="#1457a5", lw=.9)
        barrido.axvline(periodo, color="#d55e00", ls="--", lw=1.2)
        barrido.set(xlabel="Trial period (h)", ylabel="Huber scale (mag)" if robusto else "RMS (mag)",
                    title="Robust period scan" if robusto else
                          ("Scan before rejection" if resultado.rechazo_sigma is not None else ""))
        barrido.title.set_size(9)
    if hist is not None:
        if ajuste.residuos is not None:
            hist.hist(ajuste.residuos[incluidos], bins=25, color="#1457a5", edgecolor="white", lw=.4)
        hist.axvline(0, color="#444444", lw=.6)
        hist.set(title="Residual histogram", xlabel="Residual (mag)", ylabel="Count")
        hist.title.set_size(9)
    for eje in (fase, barrido, hist):
        if eje is None:
            continue
        eje.grid(True, color="#d9d9d9", linewidth=.55, alpha=.7)
        eje.set_axisbelow(True)
        eje.tick_params(labelsize=8)
        eje.xaxis.label.set_size(9)
        eje.yaxis.label.set_size(9)
    return figura
