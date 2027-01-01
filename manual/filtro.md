# orbit_calc 3.0 — Filtro de asteroides y cometas

El [manual de usuario (PDF)](orbit_calc_3_manual.pdf) describe todos los
campos de la GUI, el flujo de selección y recuperación, y los algoritmos.
Esta página resume la implementación.

## Abrir

Desde la carpeta raíz:

```bash
conda activate ciencia
python gui_filtro.py
```

Seleccione la fecha y hora **UTC** y el catálogo MPCORB. Se recomienda
`datos/mpcorb.npy` (lectura por bloques de 50.000; no se carga la base
entera en memoria). También se admite Parquet en equipos compatibles
con PyArrow, y MPCORB de texto o comprimido en gzip.

- **Cielo y observatorio**: por defecto, el sitio guardado en Configuración, todo el cielo, V ≤ 20 y
  elongación solar ≥ 60°. AR/DE admite números decimales y sexagesimales
  (`23 00 00` a `02 00 00` cruza las 0 h). Las alturas requieren un sitio
  terrestre fijo. El código 500 selecciona el geocentro.
- **Catálogo y recuperación**: clase dinámica, numeración, historial de
  observaciones, banderas del MPC, calidad de órbita.
- **Órbita y tamaño**: rangos de elementos orbitales y propiedades
  derivadas.

Marque la casilla a la izquierda de cada rango que desea utilizar. Un
límite vacío significa que no hay cota en ese sentido. Los límites son
inclusivos. Los criterios activos se combinan mediante intersección.
Desmarque «Filtrar posiciones en el cielo» para una selección de
catálogo sin calcular posiciones, incluso sin kernel JPL. Ello es útil
para no perder candidatos de órbita muy incierta.

## Cometas

En Configuración descargue el catálogo JPL SBDB (predeterminado). Seleccione Cometas en Tipo
de cuerpo, elija la clase si desea y use los mismos criterios de Cielo.
La magnitud es total (m1), no V de fuente puntual. No se aplican criterios
de MPCORB, MP3C, JPL de períodos ni ALCDEF. El cribado estima las posiciones
por la cónica no perturbada, incluso si es parabólica o hiperbólica.
Abra los objetivos elegidos en Efemérides para integrar perturbaciones;
la ficha muestra los elementos y su referencia y se permite exportar CSV.
No se simula la coma. En el cribado no se calculan fuerzas no gravitatorias; al abrir Efemérides se utiliza el mismo catálogo JPL local y sus leyes NG verificadas; no se realizan consultas orbitales.

## Períodos y fotometría

En **Configuración → Catálogos y efemérides**, descargue MP3C, JPL SBDB
y ALCDEF. También puede usar:

```bash
python actualizar_fotometria.py mp3c
python actualizar_fotometria.py jpl
python actualizar_fotometria.py alcdef
# Reutilizar descargas:
python actualizar_fotometria.py mp3c --origen datos/mp3c
python actualizar_fotometria.py jpl --origen datos/jpl_periodos.json
python actualizar_fotometria.py alcdef --origen datos/alcdef.zip
```

Los índices `datos/mp3c.npz`, `datos/jpl_periodos.npz` y `datos/alcdef.npz`
se generan tras validar las descargas. MP3C conserva las tres tablas CSV
de períodos y versión (obtiene sólo esas tablas mediante rangos HTTP si
están disponibles); JPL conserva el JSON completo; ALCDEF, su ZIP.
No se utiliza LCDB como catálogo independiente.

- **MP3C:** período seleccionado, calidad publicada (0, 1−, 1, 1+,
  2−, 2, 2+, 3−, 3) y número de determinaciones en la copia local.
  El U se muestra en resultados y en la ficha, y puede acotarse en Filtro.
  Es una calidad ordinal como la de LCDB, no una incertidumbre en horas.
  Los valores sin U se excluyen si se impone un límite. El número de
  determinaciones se consulta en la ficha.
  MP3C integra mediciones sinódicas y sidéreas y conserva referencias.
- **JPL SBDB:** período sinódico de rotación en horas, sin calidad U
  en la consulta masiva. El valor puede provenir de bibliografía antigua.
- **Estado y rangos:** con/sin período en las fuentes activadas, sólo MP3C,
  sólo JPL o ambas (estos tres últimos exigen activar ambas fuentes),
  rangos de período individuales y U fotométrico mínimo/máximo de MP3C.
  No se promedian los períodos ni se consideran las dos fuentes
  necesariamente independientes.
- **ALCDEF — criterios en la GUI:** cobertura (con/sin curvas en la copia),
  año de última sesión y D (véase más abajo).
- **ALCDEF — cantidad y calidad (ficha, no controles de búsqueda):** bloques con mediciones válidas,
  número de puntos, fechas de sesión distintas, grupos de fechas
  separados por más de 180 días, suma de duraciones (máximo JD menos
  mínimo JD por bloque, en horas), año de última sesión, media de los
  errores positivos informados y porcentaje de puntos con error positivo.
  No se identifican oposiciones estrictas ni se deduplican exposiciones
  entre bloques. Los errores proceden de los autores: no son RMS del ajuste.
- **ALCDEF — geometría histórica (ficha):** mínimos/máximos del valor absoluto de fase,
  número de bloques con PAB válido, arco circular mínimo que contiene
  las longitudes PAB (360° menos el mayor hueco circular), latitudes PAB
  mínima y máxima. PAB es el bisector del ángulo de fase; estas son
  geometrías históricas. Por ejemplo, las longitudes 350°, 10° y 30°
  caben en un arco circular de 40°, no 340°. Se excluyen los sentinelas
  de ausencia del estándar.
- **D (°):** distancia angular mínima entre el PAB previsto para la fecha
  de Cielo y cada PAB histórico válido del objeto. En el ejemplo anterior,
  si todas las latitudes son cero y el nuevo PAB tiene longitud 90°,
  D = 60°. Un D grande sugiere una dirección poco explorada, pero no
  garantiza información nueva (por ejemplo, simetrías antipodales).
  Considere además fase, observabilidad y cobertura temporal. Sin PAB
  válidos D queda vacío; el criterio D exige ALCDEF y Cielo y descarta
  automáticamente los objetos sin PAB válidos antes de calcular posiciones.
  El índice conserva los PAB individuales. Si ya tiene el ZIP, reconstruya el
  índice con `python actualizar_fotometria.py alcdef --origen datos/alcdef.zip`.

La tabla de pantalla muestra objeto, código, condiciones de cielo hasta
iluminación lunar, U fotométrico MP3C, D y ampliación potencial del arco
astrométrico (%). En modo sólo catálogo se omiten las condiciones de cielo.
El resto de los campos se consulta en la ficha; CSV y HTML siguen
exportando el detalle completo.

El cruce es vectorizado por número MPC o por designación provisional exacta
normalizada. Se precomputan las máscaras de cada fuente, se descartan
candidatos antes de preparar los resultados y calcular el cielo, y sólo
se cruzan las fuentes restantes para aquellos objetos que superan los
criterios. Se reutilizan las coincidencias de los índices. No se resuelven todos los alias; ausencia en una copia no
prueba ausencia de observaciones. Si falta una fuente, no se puede filtrar
por ausencia en ella. Las versiones se indican en los CSV/HTML.

### Ficha del asteroide

En resultados, doble clic en una fila o seleccione una y pulse **Ficha del
asteroide…**. El resumen muestra los valores locales de la propia fila.
Las pestañas MP3C y ALCDEF permiten consultar las determinaciones y
metadatos de las sesiones de ese objeto en las descargas originales.
Las pestañas JPL y SsODNet consultan sus servicios a petición, en un
hilo independiente, y exponen valores, incertidumbres y referencias.
Los botones para abrir las fuentes en el navegador permiten ampliar la
búsqueda (MP3C abre la ficha del objeto; MPC Explorer y ALCDEF abren
el buscador general). Una falla de red no afecta el resultado de Filtro.
No se incorporan automáticamente los datos de Internet al catálogo orbital.

Fuentes: [MP3C](https://mp3c.le.ac.uk/) (Observatoire de la Côte d’Azur y
University of Leicester), [JPL SBDB](https://ssd-api.jpl.nasa.gov/doc/sbdb.html),
[SsODNet](https://ssp.imcce.fr/webservices/ssodnet/) (Berthier et al., 2023)
y [ALCDEF](https://www.alcdef.org/) (estándar 2.3.0 de marzo de 2024).
Incluya las referencias bibliográficas originales al publicar resultados.

## Cómo emplear U para elegir objetivos

U indica calidad ordinal del período de rotación (0: sin determinación
fiable, 1: tentativa, 2: probable, 3: bien establecida; signos +/−
matizan la categoría). No es incertidumbre en horas, ni el U orbital;
un dato vacío no significa U=0. Para confirmar períodos, active MP3C
y filtre por ejemplo U mínimo 1, máximo 2+, magnitud máxima 16 y altura
mínima 25°, en una fecha nocturna y desde su observatorio. Para buscar
períodos ausentes, active MP3C/JPL y elija «Sin período en las fuentes
activas» con ambos límites U sin requisito. Verifique bibliografía y
sesiones previas en la ficha. Para estudiar forma y polo, puede elegir
D grande aun si U es alto. D requiere PAB históricos, de modo que no
sirve para buscar objetos sin registros. Los casos de uso se desarrollan
en el manual PDF.

## Inventario de la implementación MATLAB

Se consultaron el manual original, `filtro.fig`, `filtro.m`,
`bodysearch.m`, `extract_bodies.m`, `base.m` y `cielwrite.m`.
Se preservan las siguientes opciones (incluidas las que existían en
el código aunque no se detallaban en el manual):

| Criterio original | Implementación Python |
|---|---|
| Fecha, AR/DE, código de observatorio | Fecha UTC, AR/DE ICRF, paralaje topocéntrico real (MPC o coordenadas manuales), geocentro |
| Magnitud límite, elongación solar y lunar | V por modelo H-G, elongaciones respecto del Sol y la Luna DE440 |
| Clase dinámica | NEO, cinturón principal/no clasificado, grupo histórico Marte 5–7, Hilda, troyanos de Júpiter, distantes; clases MPC individuales |
| Número de oposiciones | Rango |
| Antigüedad de la última observación | Rango en años julianos de 365,25 días |
| U | Rango numérico de 0 a 9; opción para valores no numéricos |
| Arco observado | Rango en días (ver precisión más abajo) |
| Incremento potencial del arco (IncrArc) | Rango en porcentaje |
| Semieje, excentricidad, inclinación | Rangos de a, e, i |
| Rango de designación | Rango de **fila original en el catálogo**, desde 1; filtro independiente por número MPC |
| Búsqueda y guardado de órbitas | Una misma selección; posibilidad explícita de desactivar el cielo; exportación NPY con todas las épocas originales |
| HTML | Tabla HTML autónoma con atribución al MPC; no se reutiliza el antiguo formulario web de efemérides |
| Cartes du Ciel | Subconjunto MPCORB estándar, para importar localmente en SkyChart; no se genera el antiguo formato interno de barras verticales |
| Columnas del informe, AR ordenada desde el Sol | Tabla con AR/DE, V, distancia, movimiento, PA, exposición, diámetro, U, elongaciones, clase, última observación, oposiciones, arco y Tisserand; orden inicial por AR desde el Sol, ordenable por columnas |

En el original, Buscar y Guardar no aplicaban los mismos filtros.
El guardado no tenía en cuenta todos los criterios de cielo ni el
incremento del arco y retenía sólo una época orbital representativa.
Ahora las exportaciones se hacen sobre exactamente el resultado
mostrado, o las filas seleccionadas. Los elementos osculadores no
se modifican ni se homogenizan por época.

### Precisiones y cambios de significado

- Las clases dinámicas usan los seis bits inferiores de los flags
  actuales del MPCORB, no los dos últimos dígitos hexadecimales.
  La clase 1 actualmente es Atira; antes se incluía en el grupo de
  cinturón principal. Se conserva la selección histórica de los
  tipos 5–7, y se pueden seleccionar individualmente. La clase 0 no
  significa necesariamente pertenencia dinámica al cinturón principal:
  incluye órbitas sin clasificación específica. Los tipos Centauro/TNO
  son una aproximación por semieje (clase 10, 5,2–30,1 UA y ≥30,1 UA).
- El arco se expresa en días exactos cuando MPCORB lo proporciona
  en días. Si sólo proporciona los años inicial y final, se conserva
  la estimación histórica `(año_final-año_inicial+1)*365.25`, marcada
  con ~ en pantalla. Se puede exigir el arco exacto.
- Incremento potencial del arco = 100 × días transcurridos desde la
  última observación / días del arco. Es indefinido si el arco es cero,
  falta la fecha, o se consulta antes de la última observación. No
  equivale a la reducción de la incertidumbre de la órbita.
- U es un indicador de calidad/variabilidad orbital y no la
  incertidumbre angular en una fecha específica. Si se activa un
  rango numérico y la opción de U no numérico, se incluyen ambos.
- Para H/G faltantes o sentinelas de MPCORB no se calcula V.
  Un límite de magnitud excluye esos resultados; sin límite se conservan.
- Diámetro en km: `1329 / sqrt(albedo) × 10^(-H/5)`, con albedo
  configurable (0,154 por defecto, como en MATLAB). Es una estimación.
- Exposición máxima sin seguimiento del objeto:
  `60 × escala_arcsec_por_pixel × traza_permitida_px / movimiento_arcsec_por_min`.
  No es una recomendación de exposición fotométrica.
- Tisserand respecto de Júpiter emplea a_J = 5,204267 UA, como el original.

## Nuevos filtros

- NEO por bandera MPC, PHA, NEO de 1 km, objeto numerado crítico,
  objeto de una oposición observado anteriormente.
- Número de observaciones, RMS astrométrico, magnitud absoluta H,
  perihelio q, afelio Q, Tisserand y diámetro aproximado.
- Numerados / sin numerar; número MPC separado de fila MPCORB.
- Altura mínima del objeto, altura máxima solar (p. ej. −12° para
  crepúsculo náutico), distancia al observador y movimiento aparente.

## Resultados

Pulse **Buscar objetivos**. La búsqueda funciona en segundo plano, con
conteos de registros leídos, preseleccionados y encontrados. Puede
cancelarse entre bloques. Los encabezados permiten ordenar la tabla.
Los valores de arco estimado aparecen marcados con ~.

Puede seleccionar varias filas con Ctrl o Mayús. **Copiar códigos**
copia las designaciones compactas MPC; **Abrir selección en Efemérides**
abre el programa perturbado con los objetos, fecha y observatorio
elegidos. Si se usan archivos crudos o muchas filas, se solicita un
NPY de selección y se abre Efemérides con `*` para usar todo ese
subconjunto. Efemérides aún exige una época orbital común por cálculo;
si hay varias épocas, ordenar por época MPC y seleccionar grupos.
No hay esa restricción en Filtro.

- CSV: resultados y fecha, sitio, modelo; ángulos numéricos en horas
  (AR) o grados, distancias en UA, diámetro en km y velocidad en ″/min.
- HTML: informe legible sin conexión.
- NPY: subconjunto íntegro de registros MPCORB y su metadata de fuente.
  Se puede volver a filtrar o abrir en Efemérides.
- MPCORB / SkyChart: exportación en formato MPCORB de 202 columnas,
  con encabezado y referencias del proveedor, para importar en el
  gestor de asteroides de Cartes du Ciel/SkyChart. No se ha comprobado
  la importación en una instalación de SkyChart; sí la relectura
  exacta de los elementos desde orbit_calc.

Las exportaciones incluyen todos los resultados por defecto, o sólo
las filas elegidas con la casilla correspondiente. No sobrescriben el
catálogo de origen.

## Modelo de cálculo

El filtro es un **cribado**, no una efeméride de precisión. Se aplican
primero los filtros del catálogo y después, sólo para los candidatos,
la ecuación de Kepler vectorizada a partir de sus elementos osculadores
y de su propia época TT convertida a TDB. Se emplea DE440/DE440s para
el Sol, Tierra y Luna, iteración del tiempo de luz, y coordenadas
topocéntricas con la orientación terrestre de Astropy/ERFA. No
se integran perturbaciones sobre cada asteroide en esta etapa.

En especial con NEAs, encuentros cercanos y órbitas perdidas, la
posición nominal puede ser muy distinta de la verdadera. No restringir
la región o la visibilidad demasiado si el objetivo es la recuperación.
Usar Efemérides con el integrador perturbado para afinar y, cuando
corresponda, calcular la incertidumbre orbital desde una solución JPL
mediante propagación lineal o clones Monte Carlo.

Referencias:
- [Formato MPCORB (Minor Planet Center)](https://docs.minorplanetcenter.net/mpc-ops-docs/orbits/minor-planet-orbit-format/)
- Catálogo MPCORB: https://minorplanetcenter.net/iau/MPCORB/MPCORB.DAT.gz
