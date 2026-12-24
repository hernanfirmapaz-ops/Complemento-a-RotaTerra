# Diagnóstico de las 66,63 ha marcadas en la ventana ciega del centroide (Refs #41)

- **Ventana evaluada:** `tests/fixtures/lotes/san_luis_llanura_centroide_5km.geojson` (`lon [-65.87735, -65.82265]`, `lat [-34.78246, -34.73754]`, pendiente media `1,480 %`, zona `llanura_medanosa`, umbral D-005 `0,88 m`).
- **DEM:** Copernicus GLO-30 (`Copernicus_DSM_COG_10_S35_00_W066_00_DEM.tif`).
- **Cobertura y eventos de lluvia extrema (sin clave):** Sentinel-2 L2A (`20HKG`, Element84 Earth Search) en 3 escenas sin nubes (`eo:cloud_cover < 0,001 %`) posteriores a máximos diarios de la estación 42 de la REM (`data/rem_sanluis/rem_maximos_anuales_estacion42.csv`):
  1. **2022-02-06** (`S2A_20HKG_20220206_0_L2A`, 15 días tras `67,9 mm` el `2022-01-22`)
  2. **2023-02-06** (`S2B_20HKG_20230206_0_L2A`, 5 días tras `78,6 mm` el `2023-02-01`; `B04`/`B08` para NDVI y `SCL`)
  3. **2024-02-16** (`S2A_20HKG_20240216_0_L2A`, 12 días tras `68,0 mm` el `2024-02-04`)

## Reproducibilidad (`scripts/diagnosticar_ventana_ciega.py`, Closes #180)

Comando para regenerar la tabla de áreas, profundidades, relieve circundante, NDVI y clases reales `SCL` (`4` = vegetación, `5` = no vegetado, `6` = agua) sobre archivos locales:

```bash
PYTHONPATH=. python scripts/diagnosticar_ventana_ciega.py \
  --geojson tests/fixtures/lotes/san_luis_llanura_centroide_5km.geojson \
  --dem-tif <Copernicus_DSM_COG_10_S35_00_W066_00_DEM.tif> \
  --s2-b04-tif <S2_20HKG_B04.tif> --s2-b08-tif <S2_20HKG_B08.tif> --s2-scl-tif <S2_20HKG_SCL.tif>
```

## Tabla por bajo marcado (`33` depresiones, `66,63 ha` totales)

| Bajo ID | Área marcada (ha) | Prof. máx. (m) | Relieve circundante (m) | Cobertura S2 (`NDVI` med. / `SCL`) | ¿Agua en eventos REM (22/23/24)? | Hipótesis |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | 27,61 | 4,24 | 10,40 | 0,25 (`SCL 5` no vegetado / `SCL 4` veg., `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 3 | 5,56 | 5,16 | 12,32 | 0,28 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 4 | 7,92 | 2,43 | 7,75 | 0,32 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 5 | 3,39 | 5,26 | 8,92 | 0,25 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 6 | 5,00 | 1,68 | 4,40 | 0,28 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 7 | 1,41 | 2,01 | 7,45 | 0,23 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 8 | 2,07 | 1,36 | 6,44 | 0,25 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 9 | 0,09 | 1,99 | 5,49 | 0,32 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 10 | 1,41 | 3,07 | 6,84 | 0,30 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 11 | 3,20 | 2,15 | 6,71 | 0,23 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 13 | 1,51 | 1,25 | 3,65 | 0,27 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 16 | 1,32 | 1,71 | 4,55 | 0,28 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 17 | 1,32 | 1,47 | 3,20 | 0,24 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |
| 21–105 (20 bajos menores) | 4,82 | 0,88–1,63 | 1,29–8,64 | 0,23–0,34 (`SCL 5` / `SCL 4`, `SCL 6` agua 0 %) | No (0 / 0 / 0 px) | Hondonada seca entre médanos |

## Conclusión

- **No es error del relieve:** las cubetas principales tienen `1,25` a `5,26 m` de profundidad (muy por encima del `NMAD = 0,38 m` de Copernicus en llanura) y un relieve circundante de `3,2` a `12,3 m` correspondiente a médanos reales.
- **Sin agua ni cobertura densa en SCL:** las clases reales de `SCL` muestran `0 %` de agua (`SCL = 6`) y predominio de `SCL = 5` (no vegetado) / `SCL = 4` (vegetación rala, `NDVI` `0,23–0,34`).
- **No registraron agua superficial** ni en JRC mensual ni en las escenas Sentinel-2 posteriores a lluvias extremas de `67,9–78,6 mm` (incluida la escena `S2B_20HKG_20230206_0_L2A` del `2023-02-06`, 5 días tras `78,6 mm` el `2023-02-01`).
- **Limitación del diagnóstico actual:** las escenas ópticas de Sentinel-2 disponibles estaban a **5–15 días** de las lluvias extremas de la REM (`S2B_20HKG_20230206_0_L2A` del `2023-02-06` = `5` días tras `2023-02-01`; `S2A_20HKG_20240216_0_L2A` del `2024-02-16` = `12` días tras `2024-02-04`; `S2A_20HKG_20220206_0_L2A` del `2022-02-06` = `15` días tras `2022-01-22`), por lo que pueden perder anegamientos efímeros de **1–2 días** en suelo arenoso *(hipótesis: sin consulta GeoINTA/SoilGrids en este diagnóstico)*. Para evaluar esos eventos cortos se requiere sumar **Sentinel-1 (radar)** dentro de las **48 h** posteriores a cada lluvia extrema (incorporado en Spec 036).
- **Diagnóstico:** las 66,63 ha corresponden a **hondonadas secas entre médanos** sin agua persistente ni agua detectada en `SCL`. Confirma la necesidad de separar **"depresión del terreno"** de **"bajo anegable"** (Spec 036).
