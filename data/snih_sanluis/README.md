# SNIH · Río Quinto y estaciones cercanas a Villa Mercedes (issue #219)

| Campo | Valor |
|---|---|
| Fuente | Sistema Nacional de Información Hídrica (SNIH) — Secretaría de Infraestructura y Política Hídrica / Subsecretaría de Recursos Hídricos. Es la base que muestra la app HidroMeteo AR. |
| Portal | https://snih.hidricosargentina.gob.ar/ |
| Descarga | 22/12/2026, por Claude, desde el navegador de Hernán (el proxy del entorno de CI no llega al sitio) |
| Última actualización de los datos | Validados: hasta 01/09/2026 · Telemetría: hasta 22/12/2026 23:00 UTC |
| Licencia | Términos y condiciones del portal, punto 7 (leído el 22/12/2026): uso libre, incluso comercial, y redistribución sin restricción, con tres obligaciones: **mantener el sentido original, citar la fuente y explicitar la fecha de la última actualización**. |
| Atribución | "Datos: Sistema Nacional de Información Hídrica (SNIH) — Subsecretaría de Recursos Hídricos de la Nación. Descarga 22/12/2026." |

## Archivos

| Archivo | Contenido |
|---|---|
| `snih_estaciones.csv` | 11 estaciones (código, nombre, río, red, tipo, transmisión). Coordenadas en grados decimales con signo correcto: el portal las devuelve positivas y acá se pasaron a negativas. |
| `snih_inventario.csv` | Qué parámetro tiene cada estación y desde cuándo, según el portal (`hasta = hoy` significa vigente), y cuántas filas se descargaron. |
| `snih_series_validadas.csv.gz` | Base de Datos Histórica (**validada**): 120.823 filas, 1914–2026. |
| `snih_telemetria_sin_validar.csv.gz` | Registros telemétricos **sin validar**: 431.141 filas, 11/2019–12/2026. |

Columnas de las series: `estacion, codigo, fecha_hora_utc, valor, validado` (1 = validado, 0 = sin validar). El portal devuelve las fechas como `/Date(ms)/`; acá están pasadas a ISO en UTC. El valor `-999` significa **sin dato** y no debe leerse como valor real.

Estaciones: Río Quinto (11630 Justo Daract, 11613 Dique Villa Mercedes, 261799 Circunvalación San Luis, 11610 Paso de las Carretas, 11611 Embalse La Florida, 11612 San Gregorio), arroyos cercanos a Villa Mercedes (11617 A° El Quebrachal – RP 33, 11614 Nuevo – RN 8) y meteorología (11621 Malvin Reich, 281691 Villa Mercedes y 281689 Vizcacheras, de la red RMET).

Parámetros incluidos: altura (1), precipitación (20), caudal medio diario y mensual, máximo y mínimo (101–106), viento (4, 5), radiación (12), temperatura (14), humedad (18) y presión (218). No se incluyeron los parámetros de calidad de agua.

## Cómo se descargó

Pedidos POST con JSON al portal, sin clave:
- `Filtros.aspx/LeerEstaciones`, `MuestraDatos.aspx/LeerCodigosMedicion` y `MuestraDatos.aspx/LeerListaAsociaciones` para el catálogo.
- `MuestraDatos.aspx/LeerDatosHistoricos` `{fechaDesde:"AAAA-MM-DD", fechaHasta, estacion, codigo, validados:"true"}` en tramos de 5 años.
- `MuestraDatos.aspx/LeerUltimosRegistros` `{fechaDesde, fechaHasta, estacion, codigo}` año por año, para la telemetría.

Se eliminaron los registros duplicados (misma estación, parámetro y hora). No se modificó ningún valor.

## Advertencias

- Las series largas de **caudal del Río Quinto terminan en 1983**. Hoy se mide sobre todo altura; para convertirla en caudal hace falta la curva de cada estación, que no está publicada en estos archivos.
- La cuenca cambió desde entonces (embalses, uso del suelo), así que los máximos 1915–1981 sirven como referencia histórica, no como dato de diseño actual.
- La telemetría es el registro crudo del sensor: el portal aclara que **no está validada** y que la red **no es un sistema de alerta**.
