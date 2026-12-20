# Serie horaria REM · Estación 5 Batavia

| Campo | Valor |
|---|---|
| Archivo | `rem_5_horaria_2019-2026.csv` (columnas `fecha_hora`, `precip_mm` acumulado de `tipo=pphora`; acumula desde `fechaDesde` de cada bloque y se asume que la lectura de las `HH:00` corresponde a la lluvia de la hora anterior — supuesto sin fuente, `SUPUESTO_REM_PPHORA_CONVENCION_HH00`) |
| Fuente | Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta |
| Endpoint | `https://clima.sanluis.gob.ar/ObtenerCsv.aspx?tipo=pphora&estacion=5&fechaDesde=AAAAMMDD&fechahasta=AAAAMMDD` (codificación cp1252) |
| Período | 01/01/2019 → 16/12/2026 (69.768 filas horarias; 69.262 filas con dato) |
| Años completos | 8 años tras regla ≥ 20 h/día, cero falso D-011 y ≤ 10 % días faltantes (2019–2026) |
| Descarga | 16/12/2026, desde el portal oficial REM para curvas IDF (#81) |
| Permiso de redistribución | **Otorgado por la Universidad de La Punta**, informado por Hernán Firmapaz el 30/11/2026 (ver `docs/registro-decisiones.md` D-006). |
| Atribución | "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta" |
