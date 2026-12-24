# Spec 039 · Fuente SNIH (HidroMeteo AR): Caudales del Río Quinto y Meteorología Horaria San Luis (`#219`)

- **Estado:** Propuesta (solo documentación; sin código hasta aprobación de Hernán)
- **Fecha:** 2026-12-24
- **Issue:** `#219`
- **Referencias:** `data/snih_sanluis/README.md`, `#114`, `#94`, `docs/specs/011-salida-rotaterra.md`

---

## 1. Fuente, licencia y atribución

- **Fuente:** Sistema Nacional de Información Hídrica (SNIH) — Secretaría de Infraestructura y Política Hídrica / Subsecretaría de Recursos Hídricos de la Nación (`https://snih.hidricosargentina.gob.ar/`).
- **Licencia (Términos y condiciones del portal, punto 7, leído el 22/12/2026):** uso libre (incluso comercial) y redistribución sin restricción, sujeto a tres obligaciones:
  1. mantener el sentido original de los datos;
  2. citar la fuente;
  3. explicitar la fecha de la última actualización (`Validados: hasta 01/09/2026 · Telemetría: hasta 22/12/2026 23:00 UTC`).
- **Atribución obligatoria** (a incorporar en `ATRIBUCIONES.md` y en las salidas de la aplicación):
  > "Datos: Sistema Nacional de Información Hídrica (SNIH) — Subsecretaría de Recursos Hídricos de la Nación. Descarga 22/12/2026."

---

## 2. Datos locales disponibles y reglas de lectura (`data/snih_sanluis/`)

- **Catálogo (`snih_estaciones.csv`, 11 estaciones con coordenadas corregidas a signo negativo):**
  - Río Quinto: `11630` Justo Daract, `11613` Dique Villa Mercedes, `261799` Circunvalación San Luis, `11610` Dique Paso de las Carretas, `11611` Embalse La Florida, `11612` San Gregorio.
  - Arroyos cercanos a Villa Mercedes: `11617` A° El Quebrachal – RP 33, `11614` Nuevo – RN 8.
  - Meteorología: `11621` Malvin Reich y red RMET (`281691` Villa Mercedes, `281689` Vizcacheras).
- **Inventario y series:**
  - `snih_inventario.csv`: parámetros, unidades y cobertura por estación.
  - `snih_series_validadas.csv.gz`: Base de Datos Histórica validada (`120.823` filas, `1914–2026`, `validado = 1`).
  - `snih_telemetria_sin_validar.csv.gz`: registros telemétricos sin validar (`431.141` filas, `11/2019–12/2026`, `validado = 0`).
- **Reglas estrictas de parseo:**
  1. El valor `-999` significa **sin dato**; debe descartarse o devolverse como `None`/`null` y nunca leerse como valor físico real.
  2. Separar siempre registros con `validado = 1` de `validado = 0`. Todo dato telemétrico (`validado = 0`) lleva explícitamente la calidad `"sin validar"` y la advertencia de que la red no es un sistema de alerta.

---

## 3. Módulo lector `geoprocessing/hydrology/snih.py`

- **Modo offline por defecto:** lee directamente desde `data/snih_sanluis/` (caché local versionada en el repositorio), sin consultar el portal en tests ni en CI.
- **Actualización opcional futura (fuera de tests):** si en el futuro se habilita consulta al portal (POST JSON sin clave a `Filtros.aspx/LeerEstaciones`, `MuestraDatos.aspx/LeerDatosHistoricos`, `MuestraDatos.aspx/LeerUltimosRegistros`), convierte `/Date(ms)/` a ISO UTC, corrige latitud/longitud positivas a negativas, filtra `-999` y ante cualquier falla degrada a `"sin dato SNIH"` (`valor: null`, `calidad: "descartada"`) sin inventar datos.

---

## 4. Uso 1 · Referencia histórica de caudales del Río Quinto (`#114`)

- **Serie de referencia:** máximos diarios anuales de `11613 Dique Villa Mercedes` (código `105`, `n = 64` años entre `1915–1981`, máximo observado `620 m³/s` en `1938`).
- **Análisis de frecuencia:** comparar **Gumbel**, **GEV** y **Log-Pearson III (LP3)** con prueba de bondad de ajuste (KS / AIC) y regla estricta de longitud de registro `T ≤ 2·n` (cualquier período de retorno mayor o serie corta, como `11630` en `2021–2026`, se etiqueta `"extrapolado"`).
- **No convergencia:** si **GEV** o **LP3** no convergen con `n = 64`, debe informarse explícitamente en la salida y en la `nota` del resultado, y **no forzar el ajuste** ni reemplazar parámetros por omisión.
- **Advertencia obligatoria:** las series largas de caudal del Río Quinto terminan en `1983` (luego se mide altura sin curva H–Q publicada) y la cuenca cambió desde entonces (embalses y uso del suelo); los resultados se informan únicamente como **referencia histórica**, nunca como caudal de diseño actual.

---

## 5. Uso 2 · Lluvia horaria complementaria (`#94`)

- **Estaciones meteorológicas:** `11621` Malvin Reich y red RMET (`281691` Villa Mercedes, `281689` Vizcacheras), parámetro precipitación (código `20`).
- **Criterio de selección y distancia máxima:** declarar en `geoprocessing/supuestos.py` el supuesto con nombre `SUPUESTO_SNIH_LLUVIA_DISTANCIA_MAX_KM` (marcado como `"supuesto calibrable sin fuente"`). La salida debe informar siempre la **distancia estación–lote en km**; si la estación más cercana supera el umbral, marcar explícitamente que excede la distancia máxima de representatividad.
- **Trazabilidad:** se utiliza como fuente horaria complementaria cuando no hay pluviómetro del productor ni dato REM más cercano, informando estación, distancia en km, fecha de última actualización y calidad `"sin validar"` cuando provenga de telemetría (`validado = 0`).

---

## 6. Salida en el contrato `Observacion`

Toda observación emitida por SNIH respeta el contrato `Observacion` (`lote_id`, `fecha`, `variable`, `valor`, `unidad`, `fuente`, `resolucion_m`, `calidad`, `nota`):

- `fuente`: `"SNIH"` (≤ 32 caracteres).
- `calidad`:
  - `"buena"` para series validadas (`validado = 1`) dentro de alcance;
  - `"dudosa"` para telemetría sin validar (`validado = 0`) o referencia histórica (`1915–1981`);
  - `"descartada"` cuando falte el dato o corresponda a `-999` (`valor: null`, con motivo en `nota`).
- `nota`: debe incluir explícitamente el estado de validación (`"validado"` o `"sin validar"`), la fecha de última actualización del conjunto correspondiente (`01/09/2026` para validados; `22/12/2026 23:00 UTC` para telemetría) y, cuando aplique, la distancia en km al lote o la advertencia de referencia histórica.

---

## 7. Criterios de aceptación (cuando se implemente)

1. La lectura de `data/snih_sanluis/` funciona 100 % offline en tests y CI (cubierta por `conftest.py` sin conexiones externas).
2. Todo registro con valor `-999` se descarta o se emite con `valor = null` y `calidad = "descartada"`, nunca como medición numérica válida.
3. Ningún registro telemétrico (`validado = 0`) se etiqueta como `"buena"`; su `nota` indica `"sin validar"`, que no es sistema de alerta y la fecha de actualización `22/12/2026 23:00 UTC`.
4. Las observaciones emitidas cumplen el esquema completo `Observacion` con `fuente = "SNIH"` y fecha de última actualización en `nota`.
5. Para Uso 2, la distancia estación–lote en km se calcula e informa en la salida, y se compara contra `SUPUESTO_SNIH_LLUVIA_DISTANCIA_MAX_KM` (`supuestos.py`).
6. Para Uso 1, se comparan Gumbel, GEV y LP3 sobre `11613` código `105` con regla `T ≤ 2·n` y etiqueta `"referencia histórica"`; ante falta de convergencia de GEV o LP3 se informa explícitamente sin forzar el ajuste.
