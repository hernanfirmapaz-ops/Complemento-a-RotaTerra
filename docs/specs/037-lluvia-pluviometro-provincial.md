# Spec 037: Lluvia del lote desde el Pluviómetro Provincial de San Luis

**Estado:** Borrador para revisión (requiere aprobación de Hernán)
**Fecha:** 03/12/2026
**Rama:** `spec/037-lluvia-pluviometro-provincial`
**Relacionada:** Spec 016 (jerarquía en cascada de lluvia), D-011 (lectura del CSV REM)
**Autor:** Claude

---

## 1. Problema

La spec 016 pone como **primer escalón** el "pluviómetro del productor", pero hoy ese escalón no tiene datos reales: solo existe un CSV de ejemplo (`evento_tormenta_pluvio.csv`). El **Pluviómetro Provincial de San Luis** (`hernanfirmapaz-ops/Pluviometro-Provincial`, en producción) ya junta lecturas diarias de productores y las 59 estaciones REM con control de calidad, y desde el 03/12/2026 las expone por ubicación.

## 2. Fuente

`GET https://pluviometro-api-82rr.onrender.com/api/v1/public/rain/near?lat=&lon=&from=AAAA-MM-DD&to=AAAA-MM-DD` (rango ≤366 días, sin fechas futuras, sin autenticación, con límite de pedidos).

| Campo | Contenido |
|---|---|
| `estimate[]` | Por día: `mm` y `source` → mediana de pluviómetros medidos a ≤10 km; si no hay, REM más cercana (≤30 km) con día completo y sin marca; si no, `mm: null` + `"sin dato"` |
| `gauges[]` | Pluviómetros compartidos a ≤15 km: `km`, ubicación **aproximada (±2 km)**, `instrument` (pluviómetro, lata, balde), serie diaria con `status` (`RECORDED_RAIN`, `RECORDED_ZERO`, `REPORTED_RAIN` = aviso sin medir con `mm: null`, `MISSING`) y `qualifier` (`OVERFLOW` = rebalse, valor mínimo; `TRACE` = <1 mm) |
| `rem` | Estación REM más cercana: `mm` (0–24 h), `hours`, `complete` (≥20 h), `flag` (`PARCIAL`/`AISLADO`), `mm_9to9` |
| `attribution` | Textos de atribución obligatorios (REM–ULP y productores) |

## 3. Propuesta

1. **Conector** `geoprocessing/rainfall/pluviometro_provincial.py` (rol: experto en datos): consulta la API con `httpx`, caché en disco por (lat/lon redondeados a 0,01°, rango) por 6 h, timeout 20 s (la API gratuita puede tardar ~1 min si estaba dormida: un reintento).
2. **Escalón 1 de la spec 016**: si `estimate[d].source` empieza con "mediana de" → fuente `pluviometro_provincial` (`calidad: "buena"`, `resolucion_m: null`, `nota` con n y distancia). Si empieza con "REM" → se mantiene el escalón 2 actual (REM directo del portal) para no duplicar; este conector solo agrega lo que la REM no tiene.
3. **Nunca inventar** (regla 2): `mm: null` → `calidad: "descartada"` + motivo, y se pasa al escalón siguiente. Los rebalses (`OVERFLOW`) no se usan como valor exacto.
4. **Contrato** `Observacion` (regla 3): `variable: "precipitacion_diaria"`, `unidad: "mm"`, `fuente: "Pluviómetro Provincial de San Luis (productores)"`.
5. **Pruebas sin internet** (regla 7): fixture JSON con una respuesta real guardada; `httpx.MockTransport`.

## 4. Criterios de aceptación

- [ ] Con fixture real: lote a 4 km de dos pluviómetros (20 y 26 mm) → 23,0 mm, fuente pluviómetros.
- [ ] Día con solo aviso "llovió" sin medir → `null` + `descartada`, cae al escalón siguiente.
- [ ] API caída o lenta → se usa la cascada actual sin error visible.
- [ ] La ficha del visor muestra la fuente, n de pluviómetros y distancia.
- [ ] `python -m pytest -q` y `npm run build` en verde.

## 5. Fuera de alcance

Escribir datos en el Pluviómetro Provincial; usar ubicaciones exactas de terceros (la API no las publica).
