# Spec 033 — Modelado de Curva Número (CN) por porcentaje de cobertura de residuos

- **Estado:** Propuesta (sin código, D-008)
- **Fecha:** 2026-12-01
- **Referencias:** `docs/registro-decisiones.md` (D-008), `#97`

---

## 1. Motivación

La revisión bibliográfica de D-008 concluyó que ningún estudio leído respalda que la siembra directa, por sí sola, reduzca ~6 puntos de CN respecto de la labranza convencional. En cambio, la evidencia regional (Galván, INTA San Luis, cuenca de El Morro) y los metaanálisis consultados muestran que el factor determinante es la **cobertura superficial de residuos** (rastrojo) y la estructura del suelo.

Hasta contar con calibración local en San Luis, las filas actuales de `CN_II_LOOKUP` mantienen la nota *"Diferencia según TR-55; no verificada (D-008)"*. Esta especificación define el modelo futuro para parametrizar `CN_II` de forma continua según el porcentaje de cobertura de residuos (`0–100 %`), en reemplazo de la dicotomía *siembra directa vs. labranza convencional*.

---

## 2. Definición del modelo propuesto

1. **Variable de entrada:** `residue_cover_pct` (`0` a `100 %`), declarada por el usuario o estimada por índice de rastrojo satelital cuando esté disponible.
2. **CN de referencia sin cobertura (`CN_II_0`):** valor base por grupo hidrológico de suelo (`A`, `B`, `C`, `D`) para suelo agrícola descubierto (*supuesto calibrable* hasta calibrar con simulador de lluvia o microcuencas en San Luis).
3. **Función de reducción por cobertura de residuos:**
   - Reducción lineal o exponencial acotada en función de `residue_cover_pct`:
     `CN_II(c) = max(CN_min, CN_II_0 - delta_max * f(c))`
   - Todos los coeficientes (`CN_II_0`, `delta_max`, umbrales de saturación de cobertura `c_min` / `c_max` y `CN_min`) se declaran explícitamente como **supuesto calibrable** en `geoprocessing/supuestos.py` hasta disponer de mediciones en San Luis.
4. **Incertidumbre y rango obligatorio:**
   - Todo cálculo reporta el rango `AMC I – AMC III` y `λ = 0,20 / λ = 0,05` (Hawkins et al. 2002, ec. 9) según D-008.
   - Si no se informa `residue_cover_pct`, la UI exige declararlo o muestra el resultado con advertencia explícita de cobertura no medida.

---

## 3. Criterios de calibración futura (fuera de alcance actual)

- Datos de simulador de lluvia de INTA San Luis o microcuencas instrumentadas sobre Haplustoles (grupos A–B predominantes en San Luis).
- Contraste con la matriz de aciertos contra JRC Global Surface Water (`#41`).
