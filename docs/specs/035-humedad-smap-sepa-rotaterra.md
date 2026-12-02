# Spec 035 · Humedad antecedente (AMC) desde SMAP y SEPA_INTA vía Rotaterra

- **Estado:** Propuesta (solo spec, sin código)
- **Fecha:** 2026-12-01
- **Referencias:** `docs/specs/001-modulo-escurrimiento.md`, `docs/specs/006-encharcamiento-riesgo-rinde.md`

---

## 1. Objetivo

Consumir humedad superficial y de zona de raíz desde **SMAP** y **SEPA_INTA** a través de `POST {ROTATERRA_API_URL}/consulta` (`geoprocessing/satellite/rotaterra_client.py`) para respaldar la selección de condición antecedente de humedad (`AMC I / II / III`) y el estado hídrico inicial del suelo.

---

## 2. Variables consumidas (`Observacion`)

| Fuente en Rotaterra | Variables | Unidad | Uso en el Complemento |
|---|---|---|---|
| `SMAP` | `humedad_superficial`, `humedad_zona_raiz` | `m³/m³` | Control / respaldo de AMC (`dry` / `medium` / `wet`) |
| `SEPA_INTA` | `agua_disponible_2m` | `mm` | Contexto de reserva hídrica del perfil para AMC y Spec 006 |
| `GRACE` | `napa_percentil` | percentil | **Solo contexto regional (~300 km)**, nunca como profundidad de napa del lote |

---

## 3. Reglas de calidad y supuestos

- Los umbrales de humedad volumétrica (`m³/m³`) o agua disponible (`mm`) para clasificar `AMC I`, `AMC II` y `AMC III` se declaran como **supuesto calibrable** hasta calibrar con datos de San Luis.
- Si `ROTATERRA_API_URL` / `ROTATERRA_API_KEY` no están configuradas o la API devuelve `502`/`503`/timeout, no se inventa humedad: se informa `"fuente Rotaterra no configurada"` (o el motivo HTTP) con `calidad = "descartada"` y `valor = null`.
- `GRACE` (`napa_percentil`) se muestra únicamente con rótulo de escala regional (~300 km) y jamás reemplaza una medición de freatímetro o pozo del lote.
