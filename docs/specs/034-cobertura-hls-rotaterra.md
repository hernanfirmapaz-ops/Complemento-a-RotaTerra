# Spec 034 · Cobertura de residuos / vegetal desde HLS vía Rotaterra

- **Estado:** Propuesta (solo spec, sin código)
- **Fecha:** 2026-12-01
- **Referencias:** `docs/specs/033-cn-por-cobertura-residuos.md`, `docs/registro-decisiones.md` (D-008)

---

## 1. Objetivo

Consumir los índices `ndvi` y `ndmi` del satélite **HLS** a través de `POST {ROTATERRA_API_URL}/consulta` (`geoprocessing/satellite/rotaterra_client.py`) para estimar la cobertura superficial del lote sin inventar valores cuando no haya datos.

---

## 2. Contrato de entrada y salida

- **Pedido backend:** `satelite = "HLS"`, `poligono` en EPSG:4326, rango `desde..hasta` (≤ 366 días), encabezado `X-API-Key`.
- **Variables consumidas (`Observacion`):** `ndvi`, `ndmi`.
- **Trazabilidad:** se registra `fuente_usada` y la `calidad` recibida. Si faltan credenciales o falla la consulta, la salida queda con `valor = null`, `calidad = "descartada"` y el motivo (`"fuente Rotaterra no configurada"`, HTTP o timeout).

---

## 3. Uso previsto en Spec 033 (Curva Número por cobertura)

- Conversión de `ndvi` / `ndmi` a porcentaje de cobertura superficial (`0–100 %`): los umbrales y coeficientes de mapeo se declaran como **supuesto calibrable** en `geoprocessing/supuestos.py` hasta disponer de calibración de campo en San Luis.
- Si `ndvi` y `ndmi` están descartados, el modelo exige declaración manual de cobertura o informa la limitación de cobertura no medida.
