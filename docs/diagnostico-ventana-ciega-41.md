# Diagnóstico de las 66,63 ha marcadas en la ventana ciega del centroide (Refs #41)

- **Ventana evaluada:** `tests/fixtures/lotes/san_luis_llanura_centroide_5km.geojson` (`lon [-65.87735, -65.82265]`, `lat [-34.78246, -34.73754]`, pendiente media `1,480 %`, zona `llanura_medanosa`, umbral D-005 `0,88 m`).
- **DEM:** Copernicus GLO-30 (`Copernicus_DSM_COG_10_S35_00_W066_00_DEM.tif`).
- **Cobertura y eventos de lluvia extrema (sin clave):** Sentinel-2 L2A (`20HKG`, Element84 Earth Search) en 3 escenas sin nubes (`eo:cloud_cover < 0,001 %`) posteriores a máximos diarios de la estación 42 de la REM (`data/rem_sanluis/rem_maximos_anuales_estacion42.csv`):
  1. **2022-02-06** (`S2A_20HKG_20220206_0_L2A`, 15 días tras `67,9 mm` el `2022-01-22`)
  2. **2023-02-06** (`S2B_20HKG_20230206_0_L2A`, 5 días tras `78,6 mm` el `2023-02-01`; `B04`/`B08` para NDVI y `SCL`)
  3. **2024-02-16** (`S2A_20HKG_20240216_0_L2A`, 12 días tras `68,0 mm` el `2024-02-04`)

## Tabla por bajo marcado (`33` depresiones, `66,63 ha` totales)

| Bajo ID | Área marcada (ha) | Prof. máx. (m) | Relieve circundante (m) | Cobertura S2 (NDVI med. / SCL) | ¿Agua en eventos REM (22/23/24)? | Hipótesis |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | 27,61 | 4,24 | 10,40 | 0,25 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 3 | 5,56 | 5,16 | 12,32 | 0,28 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 4 | 7,92 | 2,43 | 7,75 | 0,32 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 5 | 3,39 | 5,26 | 8,92 | 0,25 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 6 | 5,00 | 1,68 | 4,40 | 0,28 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 7 | 1,41 | 2,01 | 7,45 | 0,23 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 8 | 2,07 | 1,36 | 6,44 | 0,25 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 9 | 0,09 | 1,99 | 5,49 | 0,32 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 10 | 1,41 | 3,07 | 6,84 | 0,30 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 11 | 3,20 | 2,15 | 6,71 | 0,23 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 13 | 1,51 | 1,25 | 3,65 | 0,27 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 16 | 1,32 | 1,71 | 4,55 | 0,28 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 17 | 1,32 | 1,47 | 3,20 | 0,24 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 21–105 (20 bajos menores) | 4,82 | 0,88–1,63 | 1,29–8,64 | 0,23–0,34 (100 % suelo/rastrojo, 0 % árboles) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |

## Conclusión

- **No es error del relieve:** las cubetas principales tienen `1,25` a `5,26 m` de profundidad (muy por encima del `NMAD = 0,38 m` de Copernicus en llanura) y un relieve circundante de `3,2` a `12,3 m` correspondiente a médanos reales.
- **No hay árboles ni construcciones encima:** `SCL` marca `100 %` suelo desnudo/pastizal ralo (`NDVI` `0,23–0,34`), `0 %` bosque y `0 %` urbano.
- **No registraron agua superficial** ni en JRC mensual ni en las escenas Sentinel-2 posteriores a lluvias extremas de `67,9–78,6 mm` (incluida la escena a 5 días del evento de `78,6 mm` del `2023-02-01`).
- **Limitación del diagnóstico actual:** las escenas ópticas de Sentinel-2 disponibles estaban a **5–15 días** de las lluvias extremas de la REM (`5` días en 2023, `12` días en 2024, `15` días en 2022), por lo que pueden perder anegamientos efímeros de **1–2 días** en suelo arenoso. Para evaluar esos eventos cortos se requiere sumar **Sentinel-1 (radar)** dentro de las **48 h** posteriores a cada lluvia extrema (incorporado en Spec 036).
- **Diagnóstico:** las 66,63 ha corresponden a **hondonadas secas entre médanos** sin agua persistente ni cubierta arbórea/urbana. Confirma la necesidad de separar **"depresión del terreno"** de **"bajo anegable"** (Spec 036).
