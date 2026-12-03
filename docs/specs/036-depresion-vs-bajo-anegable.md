# Spec 036 · Separación de "depresión del terreno" y "bajo anegable" y probabilidad de anegamiento

- **Estado:** Borrador para revisión (solo spec, sin código)
- **Fecha:** 2026-12-02
- **Referencias:** `#41`, `#47`, `docs/diagnostico-ventana-ciega-41.md`, `docs/specs/006-encharcamiento-riesgo-rinde.md`

---

## 1. Motivación

El diagnóstico de la ventana ciega (`66,63 ha` marcadas con `0` aciertos en JRC y `0` píxeles de agua en Sentinel-2 post-tormenta) mostró que una cubeta topográfica real entre médanos arenosos puede no presentar agua persistente. Sin embargo, las escenas ópticas de Sentinel-2 disponibles estaban a **5–15 días** de las lluvias extremas de la REM, por lo que pueden perder anegamientos efímeros de **1–2 días** en suelo arenoso (limitación explícita del diagnóstico actual).

Separar **morfología** de **anegamiento** evita confundir hondonadas secas con lagunas, sin asumir ausencia de riesgo cuando faltan mediciones.

---

## 2. Separación explícita en la salida (API, `Observacion` y UI)

1. **Depresión del terreno (topográfico):**
   - Variables: `depresion_terreno_ha`, `depresion_terreno_m3`, `depresion_profundidad_max_m`.
   - Criterio: celdas con `sink_depth_m >= umbral D-003/D-005/D-009` (propiedad puramente geométrica del relieve).
2. **Bajo anegable (hidrológico):**
   - Variables: `bajos_anegables_ha`, `probabilidad_anegamiento` (valor o banda `min–max` + nota de señales faltantes).
   - Criterio: depresión del terreno (o lámina 2D `>= UMBRAL_ENCHARCAMIENTO_MOTOR_M`) evaluada con las 4 señales físicas de la Sección 3.

---

## 3. Señales para la probabilidad de anegamiento

Para cada depresión del terreno, la probabilidad combina **cuatro señales independientes**:

1. **Evidencia histórica y de evento de agua superficial (`F_agua`):**
   - Frecuencia de ocurrencia en **JRC Global Surface Water** (`0–100 %`, agua persistente mensual).
   - **Sentinel-1 (radar SAR)** en las **48 h** siguientes a cada lluvia extrema de la REM (para detectar anegamientos efímeros de 1–2 días aunque haya nubosidad o drenaje rápido).
   - **Copernicus GFM / Sentinel-2** como respaldo complementario.
2. **Capacidad de drenaje del suelo (`F_suelo`):**
   - Textura / grupo hidrológico (`A` arenoso → alta infiltración; `C/D` o presencia de capa limitante / tosca → menor infiltración).
3. **Profundidad de napa freática (`F_napa`, señal propia separada de `F_suelo`):**
   - Medición de pozo o freatímetro en el lote: con **napa somera**, la probabilidad de anegamiento **sube aunque el suelo sea grupo `A`**.
   - **Sin dato de napa:** queda explícitamente como `"sin dato"` (**nunca** se asume napa profunda). `GRACE` (`napa_percentil`, ~300 km) es solo contexto regional y no sustituye a `F_napa`.
4. **Carga hidrológica aportada (`F_carga`):**
   - Relación entre volumen de escorrentía aportado (`Q` del evento × área contribuyente MFD) y el volumen topográfico de la cubeta (`volume_m3`), acotada por la duración del evento (Spec 006).

### Regla obligatoria ante señales faltantes

- **Si falta cualquier señal** (`F_agua`, `F_suelo`, `F_napa` o `F_carga`), la probabilidad se informa con **banda (rango posible)** y **nota explícita indicando qué señal faltó**; **nunca** se asigna `"baja"` por omisión.
- Todos los pesos y umbrales (`w_agua`, `w_suelo`, `w_napa`, `w_carga` y cortes de banda) se declaran como **`supuesto calibrable`** en `geoprocessing/supuestos.py` hasta calibrar con puntos GPS de campo (`#54`) y la matriz JRC/S1/GFM (`#41`).

---

## 4. Criterios de aceptación (cuando se implemente)

- La API y la UI muestran por separado **Depresión del terreno (ha, m³)** y **Bajo anegable / Probabilidad de anegamiento (con banda y señales faltantes)**.
- Sin dato de napa (`F_napa = "sin dato"`), aunque el suelo sea grupo `A` y JRC dé `0`, no se devuelve probabilidad `"baja"` cerrada: se devuelve banda ampliada con nota `"sin dato de napa"`.
- Con napa somera medida, la probabilidad sube aun en suelo grupo `A`.
- Tests offline con fixtures sintéticos verificando cada regla.
