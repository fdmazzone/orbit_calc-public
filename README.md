# orbit_calc 3.0

Software libre para la astronomía observacional / Open-source software for observational astronomy.

**Autor / Author:** Fernando Dario Mazzone · Observatorio Astronómico Salvador (I20), Río Cuarto, Argentina.

[Español](#español) · [English](#english) · [Downloads / Descargas](https://github.com/fdmazzone/orbit_calc-public/releases)

## Español

orbit_calc retoma el proyecto original desarrollado en MATLAB y lo amplía en Python. Reúne tres herramientas para la observación de asteroides y cometas:

- **Efemérides:** integración numérica local por colocación adaptativa o DOP853, efemérides planetarias JPL DE440/DE440s, perturbaciones, análisis de incertidumbres y cartas estelares Gaia DR3 con simulación CCD.
- **Filtro:** selección de objetivos de observación, visibilidad, exploración de catálogos orbitales y fotométricos, períodos publicados y geometría de observación.
- **Periodos:** análisis de curvas de luz, ajustes de Fourier, offsets por sesión, mínimos cuadrados y Huber, gráficos y exportación.

### Instalación — 3.0 preview 4

En [Descargas](https://github.com/fdmazzone/orbit_calc-public/releases/tag/v3.0-preview4) se encuentran los instaladores autónomos y sus sumas SHA-256:

- Windows 10/11 (x64): ejecutar el instalador .exe. Vista previa sin firma digital, pendiente de más pruebas en equipos de observadores.
- Linux Mint 21.3 / Ubuntu 22.04 (amd64): ejecutar `sudo apt install ./orbit-calc_3.0.preview4_amd64.deb` desde la carpeta de descarga.

No se requiere Python ni MATLAB para los instaladores. En el primer inicio se elige español o inglés y la carpeta de datos. Los catálogos no están incluidos: usar Configuración para descargarlos o elegir archivos existentes. Las efemérides y el filtrado se calculan localmente con los datos disponibles; ciertas funciones, como las cartas Gaia y la obtención de covarianzas JPL, necesitan conexión.

[Manual de usuario (PDF)](manual/orbit_calc_3_manual.pdf) · [Compilar desde el código fuente](distribucion/README.md)

Esta versión es experimental. Contrastar las predicciones de órbitas poco determinadas o encuentros cercanos con servicios independientes. Se agradecen informes de errores en [Issues](https://github.com/fdmazzone/orbit_calc-public/issues).

## English

orbit_calc revives the original MATLAB project in Python. It includes three tools for asteroid and comet observation:

- **Ephemerides:** local numerical orbit integration with adaptive collocation or DOP853, JPL planetary ephemerides, perturbations, uncertainty analysis, Gaia DR3 star charts and simulated CCD images.
- **Filter:** target selection, visibility, orbital and photometric catalogue cross-matching, published rotation periods and observing geometry.
- **Periodos:** light-curve analysis, Fourier fitting, session offsets, least squares and Huber fitting, plots and exports.

### Installation — 3.0 preview 4

[Download installers and SHA-256 checksums](https://github.com/fdmazzone/orbit_calc-public/releases/tag/v3.0-preview4).

- Windows 10/11 (x64): run the unsigned .exe preview installer. More testing on observers' machines is needed.
- Linux Mint 21.3 / Ubuntu 22.04 (amd64): run `sudo apt install ./orbit-calc_3.0.preview4_amd64.deb` from the download folder.

Standalone installers do not require Python or MATLAB. Choose a language and a data directory on first launch. Catalogues are not included; use Settings to download them or select existing files. Ephemerides and filtering run locally once data are available. Some features, such as Gaia charts and retrieving JPL covariances, require Internet access.

[English user manual (PDF)](manual/orbit_calc_3_manual_en.pdf) · [Build instructions](distribucion/README.md)

This is a testing release. Verify predictions for poorly constrained orbits and close encounters against independent services. [Bug reports](https://github.com/fdmazzone/orbit_calc-public/issues) are welcome.

## Source installation / Instalación desde el código

```bash
conda create -n orbit-calc -c conda-forge python=3.11 numpy scipy astropy jplephem matplotlib pyside6
conda activate orbit-calc
python gui_orbit_calc.py
```

## License and citation / Licencia y citación

The original orbit_calc source code is distributed under the [BSD 3-Clause License](LICENSE). Use, modification and redistribution are permitted subject to retaining the required copyright, license and disclaimer. Third-party libraries, fonts, astronomical data and services retain their respective licenses and terms. See [third-party notices and source information](THIRD-PARTY.md).

El código original se distribuye con la licencia BSD de 3 cláusulas. Se permite utilizarlo, modificarlo y redistribuirlo, conservando los avisos de autoría, licencia y exención de responsabilidad. Las dependencias y los datos de terceros tienen sus propias condiciones.

Citación sugerida / Suggested citation:

> Mazzone, F. D. (2027). orbit_calc 3.0 (preview 4) [Computer software]. https://github.com/fdmazzone/orbit_calc-public

Machine-readable citation: [CITATION.cff](CITATION.cff).
