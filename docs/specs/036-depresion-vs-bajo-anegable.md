# Spec 036 · Separación de "depresión del terreno" y "bajo anegable" y probabilidad de anegamiento

- **Estado:** Borrador para revisión (solo spec, sin código)
- **Fecha:** 2026-12-02
- **Referencias:** `#41`, `#47`, `docs/diagnostico-ventana-ciega-41.md`, `docs/specs/006-encharcamiento-riesgo-rinde.md`

---

## 1. Motivación

El diagnóstico de la ventana ciega (`66,63 ha` marcadas con `0` aciertos en JRC y `0` píxeles de agua en Sentinel-2 post-tormenta) demostró que una cubeta topográfica real entre médanos arenosos puede permanecer seca tras lluvias de `68–79 mm`. Confundir **morfología** con **anegamiento** genera falsas alarmas en suelos arenosos bien drenados.

---

## 2. Separación explícita en la salida (API, `Observacion` y UI)

1. **Depresión del terreno (topográfico):**
   - Variables: `depresion_terreno_ha`, `depresion_terreno_m3`, `depresion_profundidad_max_m`.
   - Criterio: celdas con `sink_depth_m >= umbral D-003/D-005/D-009` (propiedad puramente geométrica del relieve).
   - Significado: volumen y superficie topográfica cerrada capaz de retener agua si se colmata la infiltración.
2. **Bajo anegable (hidrológico):**
   - Variables: `bajos_anegables_ha`, `probabilidad_anegamiento` (`alta` / `media` / `baja`, o índice `0–1` con banda).
   - Criterio: intersección de depresión del terreno (o lámina 2D `>= UMBRAL_ENCHARCAMIENTO_MOTOR_M`) con evidencia o susceptibilidad física de retención de agua en superficie.

---

## 3. Cálculo propuesto de probabilidad de anegamiento

Para cada depresión del terreno (o celda dentro de ella), la probabilidad cualitativa/cuantitativa combina tres señales:

1. **Evidencia histórica de agua superficial (`F_agua`):**
   - Frecuencia de ocurrencia en **JRC Global Surface Water** (`0–100 %`) y detecciones en eventos extremos de **Copernicus GFM / Sentinel-1 / Sentinel-2** (`sí/no` por evento).
   - Si hay ocurrencia JRC ≥ `SUPUESTO_JRC_MIN_OCURRENCIA_PCT` o agua observada en eventos extremos: sube el peso de anegamiento real.
2. **Capacidad de drenaje del suelo (`F_suelo`):**
   - Textura / grupo hidrológico (`A` arenoso → alta infiltración, menor probabilidad de anegamiento persistente salvo napa somera; `C/D` o presencia de capa limitante / tosca / napa somera → mayor probabilidad).
3. **Carga hidrológica aportada (`F_carga`):**
   - Relación entre volumen de escorrentía aportado (`Q` del evento × área contribuyente MFD) y el volumen topográfico de la cubeta (`volume_m3`), acotada por la duración del evento (Spec 006).

Todos los pesos y umbrales de combinación (`w_agua`, `w_suelo`, `w_carga` y cortes de probabilidad `baja / media / alta`) se declaran como **`supuesto calibrable`** en `geoprocessing/supuestos.py` hasta calibrar con puntos GPS de campo (`#54`) y la matriz JRC/GFM (`#41`).

---

## 4. Criterios de aceptación (cuando se implemente)

- La API y la UI muestran por separado **Depresión del terreno (ha, m³)** y **Bajo anegable / Probabilidad de anegamiento**.
- Una hondonada seca en suelo arenoso grupo `A` sin historial JRC ni agua en eventos extremos sale como depresión del terreno con probabilidad de anegamiento **baja** (no como bajo anegable seguro).
- Tests offline con fixtures sintéticos verificando la separación y la ausencia de valores inventados si falta suelo o JRC.
