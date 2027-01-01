# Third-party software / Software de terceros

orbit_calc's original code is BSD-3-Clause. The standalone installers also contain
independent third-party software under its own terms. In particular, Qt 6 and
Qt for Python (PySide6 / Shiboken6) are used under LGPL-3.0, not under a
commercial Qt license. Other libraries use BSD, MIT, PSF, Apache, LGPL, GPL
(including the GCC Runtime Library Exception), MPL and other terms as listed in
their notices. These terms apply to the respective third-party components.
Nothing in orbit_calc's license restricts rights granted by those licenses.

## Notices provided with this distribution

- [Linux native libraries: inventory and build recipes](third-party/linux/conda-inventory.json).
  The inventory records the Conda package versions, build identifiers, original
  package URLs and hashes, and matching bundled paths. The per-package directories
  contain available copyright and license texts, build recipes, patches and source
  references from the build packages. Matching by filename can overinclude
  packages where names coincide; the inventory is a build-environment record,
  not a claim that every listed file is shipped.
- [Linux Python packages](third-party/linux-python/versiones.txt): build-environment
  package metadata, versions and license notices. The environment includes
  optional packages not all embedded in the application.
- [Windows Python versions](third-party/windows/pip-versions.txt) and
  [DLL inventory](third-party/windows/bundled-dlls.txt). The Windows installer
  includes a `Third-party` folder containing the Python/license metadata copied
  during the build. The release's third-party notices archive also contains this
  document and the Linux notices. Keep these materials with any redistributed
  copy of the installers.
- [GNU GPL/LGPL and MPL texts](third-party/common/). Copies of the original
  library notices are also provided in the individual directories.

## Corresponding source — written offer

Fernando Dario Mazzone, as distributor of orbit_calc 3.0 preview 4, offers
any recipient in possession of the distributed binary object code a copy of
the complete corresponding source (including applicable modifications,
scripts controlling compilation and installation, and relevant installation
information) for third-party components where their licenses require this.
The source will be supplied without charge via network download, upon request
at [the project's issue tracker](https://github.com/fdmazzone/orbit_calc-public/issues/new).
This offer is valid for at least three years from distribution of the relevant
binary, and for any longer period required by the applicable license (including
any applicable support/spare-parts period). Identify the release, platform
and component(s) requested. Source for orbit_calc itself is available in this
repository at the release tag. The offer applies to recipients of redistributed
copies as well.

For provenance and independent access to upstream projects:

- Qt 6.11.2: [Qt source releases](https://download.qt.io/official_releases/qt/6.11/6.11.2/).
  The Linux build's exact source reference and Conda patches are in
  [the Qt recipe](third-party/linux/qt6-main/recipe/recipe.yaml).
- PySide6 / Shiboken6 6.11.2: [Qt for Python source repository](https://github.com/qtproject/pyside-pyside-setup/tree/v6.11.2);
  [the Linux build recipe](third-party/linux/pyside6/recipe/recipe.yaml) records the
  tag, patches and build configuration.
- Other Conda packages: see their individual recipes and inventory. Python
  package source/version metadata are in the corresponding distribution records;
  Windows package versions are recorded above. Upstream links are provenance
  information, not a substitute for the written offer.

## Replacing LGPL components

Qt/PySide6 and other shared libraries are dynamically loaded from the
PyInstaller one-directory bundle, rather than linked into the orbit_calc
executable. The Windows installation has its DLLs under
`<installation directory>\_internal\PySide6` (and other shared libraries
under `_internal`); Linux has Qt shared objects and PySide6 under
`/opt/orbit-calc/_internal`. With appropriate permissions users may replace
the libraries with compatible modified builds or rebuild the application
using the [build instructions](distribucion/README.md). No signature or
technical restriction is imposed by orbit_calc on replacing these libraries.
Reverse engineering for debugging modifications of LGPL libraries is not
prohibited by orbit_calc. The use of a compatible ABI is necessary.

## Español

Cada biblioteca conserva sus condiciones originales. El código de orbit_calc
está bajo BSD de 3 cláusulas; no se relicencian Qt/PySide6 ni las demás
dependencias. El distribuidor se compromete a facilitar sin cargo, a quienes
posean los binarios y lo soliciten mediante el repositorio, el código fuente
correspondiente completo de los componentes cuyas licencias lo requieran,
incluidas las modificaciones, instrucciones de construcción e instalación
aplicables, durante al menos tres años desde la distribución o el plazo
superior que exija cada licencia. Los avisos de terceros y las instrucciones
para reemplazar bibliotecas se conservan junto a la distribución.
