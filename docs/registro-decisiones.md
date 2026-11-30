# Registro de decisiones técnicas — Relieve, DEM y lluvia

Bases de por qué el Complemento usa cada dato. Cada decisión indica la evidencia, las fuentes **leídas** y qué la haría cambiar.
Regla: no se agrega una cita sin haber leído la fuente; los valores sin respaldo externo se marcan como **supuesto calibrable** en `geoprocessing/supuestos.py`.

Alcance: provincia de San Luis, con datos de provincias limítrofes cuando sirvan a San Luis.

---

## D-001 · DEM base: Copernicus GLO-30

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Copernicus GLO-30 (EGM2008) es el modelo de elevación base. GEM-15 y NASADEM quedan como alternativas no preferidas. |
| Evidencia | Validación contra ICESat-2 ATL08 v7, 2019–2025, San Luis + borde (workflow `icesat2-validacion.yml`, corrida 46505158528, informe en issue #20). |

| Modelo | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) |
|---|---|---|---|---|---|
| Copernicus GLO-30 | 199.380 | +0,06 | **0,36** | 0,57 | 0,71 |
| Google GEM-15 DTM | 179.324 | +3,52 | 1,30 | 3,60 | 4,90 |
| NASADEM | 99.854 | +0,33 | 1,28 | 1,57 | 2,39 |

Copernicus por zona: llanura medanosa NMAD 0,35 (N 188.878) · piedemonte 0,58 (N 9.929) · sierra 2,03 (N 573, orientativo).

**GEM-15:** el sesgo de +3,5 m es esperable. La ficha oficial de Earth Engine indica alturas ortométricas referidas a EGM96 (EPSG:5773) y desplazamientos regionales absolutos de varios metros respecto de LiDAR aerotransportado (−4,8 a +1,9 m en las zonas validadas). Aun descontando el sesgo, su NMAD (1,30 m) es ~3,6× la de Copernicus. Sirve, a lo sumo, como fuente de detalle horizontal con corrección de sesgo.

**Cambiaría si:** una validación con datos de campo o LiDAR en San Luis contradice estos órdenes de magnitud, o aparece un DEM libre con mejor NMAD en llanura.

---

## D-002 · No comprar por ahora el MDE IGN 5 m (2014)

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente, revisable |
| Decisión | No adquirir los bloques Villa Mercedes y San Luis Capital (presupuesto IGN: $4.000.000). |
| Motivo | En llanura Copernicus ya tiene NMAD 0,35 m contra ICESat-2 (D-001). El MDE 5 m aportaría sobre todo **detalle horizontal**, no menos error vertical demostrado. |
| Cambiaría si | Hace falta microrrelieve menor a 30 m (bordos, terrazas, canales) para un lote concreto, o una validación muestra que Copernicus falla en esa escala. |

---

## D-003 · Umbral de profundidad para considerar real una depresión

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente, valores actualizados por D-005 |
| Antes | Valor único 1,15 m = 1 × NMAD de Copernicus contra 76 puntos de nivelación IGN (Spec 014, tesela S34 W066). |
| Decisión | σ por zona geomorfológica y umbral = k × √2 × σ, con k = 1,645 (95 % unilateral). |

| Zona | σ = NMAD ICESat-2 (m) | Umbral (m) |
|---|---|---|
| Llanura medanosa | 0,35 | **0,81** |
| Piedemonte | 0,58 | **1,35** |
| Sierra | 2,03 (orientativo, N = 573) | **4,72** |
| Zona indeterminada | — | 4,72 (el más conservador) |

**Por qué no se usa el NMAD directo como umbral:**

1. **Diferencia de dos alturas.** La profundidad es cota del borde menos cota del fondo, cada una con su error. Con errores independientes, el error de la diferencia es √2·σ. Con 1 × σ quedaría ~16 % de falsas depresiones por ruido.
2. **Confianza explícita.** k = 1,645 deja ≤ 5 % de probabilidad de que el ruido solo genere esa profundidad. Es el mismo criterio probabilístico de Lindsay & Creed (2006): perturbar el DEM con error aleatorio y aceptar las depresiones cuya probabilidad supere un umbral elegido.
3. **Escala de la referencia.** ATL08 resume el terreno en segmentos de 100 m a lo largo de la traza. El NMAD obtenido es un mejor caso a esa escala, no el error de un píxel de 30 m.
4. **Correlación espacial.** Los errores de un DEM están correlacionados en el espacio, así que entre celdas vecinas el error relativo es menor que √2·σ. Usar √2 queda del lado seguro.
5. **Especificación oficial.** TanDEM-X/WorldDEM especifica error relativo LE90 < 2 m para pendientes ≤ 20 % (σ ≈ 1,22 m si es normal). El 1,15 de la Spec 014 está en ese orden; ICESat-2 indica que en llanura natural el modelo rinde bastante mejor que la especificación.
6. **Fecha del dato.** Copernicus se adquirió con TanDEM-X entre 2011 y 2015. Médanos y cultivos cambian: cobertura sin dosel NMAD 0,29 y con vegetación 0,38.
7. **Sierra poco confiable.** N = 573, y en terreno montañoso ATL08 tiene incertidumbre propia de ~2 m. El 2,03 mezcla error del modelo y error de la referencia.

**Contradicción abierta:** puntos IGN (NMAD 1,15) contra ICESat-2 (0,35). Hipótesis a verificar: los puntos fijos de nivelación están sobre rutas u obras, donde un DSM de radar rinde peor. El 1,15 se conserva como supuesto aparte.

**Paso siguiente:** usar este σ por zona como entrada del Monte Carlo de depresiones (#101), junto con un rango de correlación espacial, para dar probabilidad por depresión. El umbral fijo queda como respaldo.

---

## D-004 · Método de validación con ICESat-2

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Validar los DEM libres contra ICESat-2 ATL08 v7 en lugar de pagar puntos de control. |
| Método | Descarga con credenciales Earthdata (GitHub Secrets), filtros de calidad del ATBD, conversión de altura elipsoidal a ortométrica con el geoide de cada DEM (EGM2008 / EGM96, recortes en `data/geoid/`), descarte de segmentos fuera del recorte geoidal, muestreo estratificado por zona (200.000 segmentos, semilla 42), métricas robustas (sesgo mediana, NMAD, RMSE, LE90, P95). |
| Limitaciones conocidas | La distribución estacional solo muestra verano y otoño, y falta 2023 (en corrección). La sierra tiene pocos segmentos. |

---

## D-005 · Valores definitivos de sigma por zona (validación ICESat-2 completa)

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Evidencia | Corrida definitiva `46534757239` (issue #20): `1.646.995` segmentos ATL08 v7 válidos (2019–2025), `27` de `28` combinaciones año/estación (falta primavera 2023), muestra estratificada por zona de `200.000` segmentos (semilla `42`). |
| Decisión | Actualizar los σ por zona geomorfológica de D-003 con la validación completa y recalcular los umbrales de profundidad (`k = 1,645`, `umbral = k × √2 × σ`). |

### Tabla por zona geomorfológica (Copernicus GLO-30)

| Zona | N (muestra) | NMAD (m) | Umbral (m) |
|---|---|---|---|
| Llanura medanosa | 185.896 | **0,38** | **0,88** |
| Piedemonte | 12.500 | **0,68** | **1,58** |
| Sierra | 1.080 (orientativo) | **2,09** | **4,86** |
| Zona indeterminada | — | — | 4,86 (el más conservador) |

### Desagregación por cobertura (Copernicus GLO-30)

| Cobertura | NMAD (m) |
|---|---|
| Sin dosel | 0,29 |
| Con vegetación | 0,50 |

**Nota de estabilidad temporal:** con 10 gránulos iniciales la llanura medanosa daba entre `0,28` y `0,35 m`; el valor se estabilizó en `0,38 m` al incorporar la cobertura temporal completa (`2019–2025`).

**Cambiaría si:** se incorporan más gránulos futuros o validación independiente con datos de campo o LiDAR en San Luis.

---

## D-006 · Uso y redistribución de los datos de la REM San Luis

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Se usan y se publican en el repositorio las series de la REM San Luis (`data/rem_sanluis/`). |
| Base | Permiso otorgado por la Universidad de La Punta, informado por Hernán Firmapaz el 30/11/2026. La constancia queda en poder de Hernán, fuera del repositorio. |
| Atribución obligatoria | En la app, en los informes y en `docs/data-sources.md`: "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta". |
| Alcance | Las series ya publicadas (estación 42 diaria 2007–2025, máximos anuales, catálogo de estaciones) y las que se agreguen de la misma red (#121). |
| Cambiaría si | La ULP modifica o condiciona el permiso. |

---

## Decisiones previas ya implementadas (resumen)

| Tema | Decisión | PR |
|---|---|---|
| Pendiente | Pendiente filtrada; la pendiente por píxel inflaba 2–8× | #104 |
| Depresiones | Umbral ligado al error vertical del DEM (Spec 014) — reemplazado por D-003 | #105 |
| Validación | Leave-one-out con `assume_same_vertical_datum` | #106 |
| Erosión | Factor S de McCool para pendientes < 9 % | #107 |
| Lluvia de diseño | Serie diaria real REM estación 42 (Villa Mercedes) 2007–2025; Gumbel T2/T10/T25/T50 = 52,2 / 76,8 / 89,2 / 98,4 mm | #120, #128 |

---

## Fuentes leídas

- Google Earth Engine, ficha *GEM-15: Near-Global Surface and Terrain Elevation Models (15m)* — https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1
- Copernicus Data Space, *Copernicus DEM – Global and European Digital Elevation Model* (adquisición TanDEM-X 2011–2015) — https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM
- Leister-Taylor, V. (ESA), *The Copernicus DEM from WorldDEM data* (absoluta < 4 m LE90, relativa < 2 m) — https://earth.esa.int/eogateway/documents/20142/2982981/3_Leister_2.pdf
- ISPRS Archives XLII-1-W1-211-2017 (conversión LE90 → σ para WorldDEM: relativa LE90 2 m ≈ σ 1,22 m, pendiente ≤ 20 %) — https://isprs-archives.copernicus.org/articles/XLII-1-W1/211/2017/isprs-archives-XLII-1-W1-211-2017.pdf
- NASA Earthdata, ATL08 (segmentos de 100 m) — https://www.earthdata.nasa.gov/data/catalog/nsidc-cprd-atl08-005-1
- Purdue, *Comprehensive Evaluation of the ICESat-2 ATL08 Terrain Product*, IEEE TGRS 2021 (incertidumbre ~0,2 m llano / ~2 m montaña) — https://engineering.purdue.edu/~jshan/publications/2021/TGRS%20final%20paper%20print%20-%20Comprehensive_Evaluation_of_the_ICESat-2_ATL08_Terrain_Product.pdf
- Lindsay, J. B. & Creed, I. F. (2006). Distinguishing actual and artefact depressions in digital elevation data. *Computers & Geosciences* 32(8): 1192–1204.
- He et al. (2024). DEM-based topographic change detection considering the spatial distribution of errors. *Geo-spatial Information Science*. https://doi.org/10.1080/10095020.2024.2324921
