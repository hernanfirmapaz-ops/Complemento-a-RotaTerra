# Spec 006 · Días de Encharcamiento y Riesgo de Rinde

**Proyecto:** `Complemento-a-RotaTerra`  
**Etapa:** 3 (Plan de Trabajo 20/11/2026, tareas 3.2, 3.3, 3.4; actualizada por D-007 punto 5 y auditoría panel 30/11)  
**Mejoras que cubre:** R1 (Días de anegamiento y vaciado), R2 (Riesgo agronómico de rinde por zona)  
**Dependencias:** Spec 001 (Escurrimiento 2D), Spec 004 (Suelos reales / $K_{sat}$ Rawls 1982), Spec 005 (WhiteboxTools / dos grillas), D-006 (REM temperaturas), D-007 (cultivos prioritarios San Luis).

---

## 1. Problema Agronómico y Objetivo

Una simulación hidrodinámica 2D entrega láminas de agua máximas instantáneas ($h_{\text{max}}$) y láminas remanentes inmediatas tras el evento de lluvia ($h_{\text{remanente}}$). Sin embargo, el productor y el asesor técnico no toman decisiones por "centímetros de agua acumulada", sino por **cuántos días permanecerá el agua sobre el cultivo** y **cuánto rinde se perderá por asfixia radicular (anoxia)**.

El objetivo de esta spec es:
1. Calcular el **mapa de días de permanencia del agua** para cada bajo o cubeta del lote mediante un balance de vaciado físico (infiltración de fondo saturada + evapotranspiración diaria).
2. Estimar el **riesgo agronómico de rinde** expresado en **rangos de merma porcentual** según cultivo, fenología y días de anegamiento (basado en literatura agronómica de INTA y USDA con datos textuales sin extrapolar).
3. Entregar a Rotaterra, por lote y por zona, las hectáreas afectadas, los días de agua y el rango de merma (spec 011). **El impacto económico lo calcula Rotaterra**, no este módulo (decisión de Hernán del 21/11/2026).

---

## 2. Modelo Físico de Vaciado de Bajos (Tarea 3.2)

Una celda encharcada ($h > 0.01\text{ m}$) pierde agua a través de dos mecanismos físicos simultáneos:

$$\Delta h_{\text{día}} = K_{\text{sat, efectivo}} + ET_0$$

Donde:
1. **$K_{\text{sat, efectivo}}$ (Conductividad hidráulica saturada de fondo — textura + napa/capa limitante):**
   - Base textural: tabla original de **Rawls, Brakensiek & Saxton (1982)** (*Estimation of soil water properties*, Trans. ASAE, Vol. 25, No. 5, pp. 1316–1320, Table 2, pág. 1318). Conversión: $1\text{ cm/h} = 10\text{ mm/h} = 240\text{ mm/día}$.

   | Textura USDA (Clase) | $K_{sat}$ media (cm/h) | $K_{sat}$ efectiva (mm/día) |
   |---|---|---|
   | Arenosa (*Sand*) | 21,00 | **5040** |
   | Arenosa franca (*Loamy sand*) | 6,11 | **1466** |
   | Franco arenosa (*Sandy loam*, ej. Villa Mercedes) | 2,59 | **622** |
   | Franca (*Loam*) | 1,32 | **317** |
   | Franco limosa (*Silt loam*) | 0,68 | **163** |
   | Franco arcillo arenosa (*Sandy clay loam*) | 0,43 | **103** |
   | Franco arcillosa (*Clay loam*) | 0,23 | **55** |
   | Franco arcillo limosa (*Silty clay loam*) | 0,15 | **36** |
   | Arcillo arenosa (*Sandy clay*) | 0,12 | **29** |
   | Arcillo limosa (*Silty clay*) | 0,09 | **22** |
   | Arcillosa (*Clay*) | 0,06 | **14** |

   - **Limitación crítica marcada por el panel (napa y capa limitante):** el vaciado de los bajos **no** puede depender solo de la $K_{sat}$ de la textura superficial (0–30 cm), porque en los bajos de San Luis suele haber napa cercana, horizonte textural B2t o piso de compactación que impiden el drenaje vertical:
     - Si el bajo tiene **napa freática somera** ($\le$ profundidad crítica, ej. `0,5 m`, *supuesto calibrable*), el drenaje vertical efectivo cae a cero ($K_{\text{sat, efectivo}} = 0$) y el vaciado depende exclusivamente de $ET_0$.
     - Si se declara o cartografía una **capa limitante subsuperficial** (ej. horizonte Bt, tosca o compactación) con menor permeabilidad, rige la mínima conductividad de la columna: $K_{\text{sat, efectivo}} = \min(K_{\text{sat, textura}}, K_{\text{sat, capa limitante}})$.
     - Si no hay dato de profundidad de napa ni de capa limitante, el sistema **no asume drenaje libre único**: informa el rango entre el escenario con textura superficial ($K_{\text{sat, textura}} + ET_0$) y el escenario impedido ($ET_0$ solo), advirtiendo la incertidumbre.
   - **Regla estricta de ausencia de datos de suelo:** Si no hay textura de GeoINTA/SoilGrids ni análisis de suelo, $K_{sat}$ es `null` (calidad `"descartada"`, nota `"Sin textura de suelo disponible; cálculo de vaciado suspendido"`). **Se prohíbe el uso de valores de respaldo por omisión silenciosos.**
2. **$ET_0$ (Evapotranspiración diaria de referencia):**
   - Calculada por **Hargreaves-Samani (FAO-56, ec. 52)** utilizando **$T_{\max}$ y $T_{\min}$ medidas por la REM San Luis** (estación más cercana dentro de `SUPUESTO_REM_DISTANCIA_MAX_KM = 30 km`, con atribución obligatoria D-006).
   - Solo si no hay estación REM en rango o faltan registros térmicos para la fecha, se degrada explícitamente a **NASA POWER** declarando el cambio de fuente.
3. **Cálculo de días:**

$$\Delta h_{\text{día}} = K_{\text{sat, efectivo}} + ET_0$$

$$D_{\text{encharcamiento}} = \frac{h_{\text{remanente}} \times 1000}{\Delta h_{\text{día}}}$$

- El valor se redondea hacia arriba en días enteros para cada celda ($1, 2, 3, \dots, > 7\text{ días}$).
- Se verifica conservación estricta de balance de masa: $\sum \text{Volumen infiltrado} + \sum \text{Volumen evaporado} = \text{Volumen almacenado inicial}$.

---

## 3. Riesgo de Pérdida de Rinde por Cultivo (Tarea 3.3)

Conforme a la **Regla 2 del proyecto** (*"Ningún número sin fuente consultada, documento y página"*), cada número de merma proviene estrictamente de la medición reportada en el documento científico citado, sin extrapolaciones sintéticas.

### 3.1 Fundamento agronómico y fisiológico de la respuesta al anegamiento

El exceso de agua desplaza el oxígeno del espacio poroso del suelo (anoxia o hipoxia), deteniendo la respiración aeróbica de las raíces y la producción de ATP tras 24 a 48 horas de saturación continua. Esto provoca:
1. Inhibición inmediata del transporte activo de nutrientes ($N, P$) y acumulación de compuestos fitotóxicos reducidos ($Fe^{2+}, Mn^{2+}$, sulfuros).
2. Pérdida de nodulación y fijación biológica de nitrógeno en leguminosas (soja).
3. Muerte del ápice meristemático si queda sumergido (etapas vegetativas tempranas en maíz y girasol).
4. Aborto de estructuras reproductivas por estrés oxidativo y caída en la tasa de llenado de grano.

### 3.2 Tabla de mermas de rinde en función de días de encharcamiento ($h > 1\text{ cm}$)

Según **D-007 punto 5**, los cultivos prioritarios para San Luis son **maíz, soja, girasol y maní** en sus etapas críticas (sorgo queda para una etapa posterior). Conforme a la **Regla de datos del proyecto** (*"Ningún número sin fuente consultada en el documento original; si no hay dato publicado con cita textual leída, queda `sin dato`"*):

| Cultivo | Días con agua superficial ($h > 1\text{ cm}$) | Fenología / Etapa crítica | Merma de rinde reportada | Fuente documental verificada en el original (documento + tabla/página / DOI / cita textual) |
|---|---|---|---|---|
| **Maíz** (*Zea mays*) | — | Vegetativo temprano (V4–V10) y floración (VT–R1) | **sin dato** | Sin publicación original abierta y verificada con cita textual en esta sesión; queda `sin dato` hasta leer el texto original. |
| **Soja** (*Glycine max*) | Hasta 8 días (192 h) | Reproductivo / Llenado de grano (R5) | **20 – 39 %** (cultivares en R5) | Rhine, M. D., Stevens, G., Shannon, G., Wrather, A., & Sleper, D. (2010). *"Yield and nutritional responses to waterlogging of soybean cultivars"*, *Irrigation Science*, 28(2):135–142. DOI: [10.1007/s00271-009-0168-x](https://doi.org/10.1007/s00271-009-0168-x). **Cita textual:** *"Soybean yields from cultivars flooded at R5 were reduced by 20–39% compared to non-flooded checks."* (pág. 135 / Abstract). Ensayos con anegamiento continuo de hasta 192 h (8 días). |
| **Girasol** (*Helianthus annuus*) | 3 días | Etapa vegetativa | **26 %** | Sandoval, M. N., Cirilo, A. G., Paytas, M. J., Zuil, S., & Izquierdo, N. G. (2024). *"Critical Periods for Waterlogging Effects on Yield and Grain Components in Sunflower (Helianthus annuus), Soybean (Glycine max) and Sorghum (Sorghum bicolor): A Comparative Study"*, *Journal of Agronomy and Crop Science*, 210(5): e12765. DOI: [10.1111/jac.12765](https://doi.org/10.1111/jac.12765). Repositorio INTA: [handle 20.500.12123/19493](http://hdl.handle.net/20.500.12123/19493). **Cita textual:** *"Sunflower expressed the most negative impact of waterlogging during the vegetative stages (26, 78 and 98% of yield losses with 3, 7 and 10 days, respectively)"* (Abstract). Ensayos en EEA INTA Reconquista con 3 días de anegamiento. |
| **Girasol** (*Helianthus annuus*) | 7 días | Etapa vegetativa | **78 %** | Sandoval, M. N., Cirilo, A. G., Paytas, M. J., Zuil, S., & Izquierdo, N. G. (2024). *"Critical Periods for Waterlogging Effects on Yield and Grain Components in Sunflower (Helianthus annuus), Soybean (Glycine max) and Sorghum (Sorghum bicolor): A Comparative Study"*, *Journal of Agronomy and Crop Science*, 210(5): e12765. DOI: [10.1111/jac.12765](https://doi.org/10.1111/jac.12765). Repositorio INTA: [handle 20.500.12123/19493](http://hdl.handle.net/20.500.12123/19493). **Cita textual:** *"Sunflower expressed the most negative impact of waterlogging during the vegetative stages (26, 78 and 98% of yield losses with 3, 7 and 10 days, respectively)"* (Abstract). Ensayos en EEA INTA Reconquista con 7 días de anegamiento. |
| **Girasol** (*Helianthus annuus*) | 10 días | Etapa vegetativa | **98 %** | Sandoval, M. N., Cirilo, A. G., Paytas, M. J., Zuil, S., & Izquierdo, N. G. (2024). *"Critical Periods for Waterlogging Effects on Yield and Grain Components in Sunflower (Helianthus annuus), Soybean (Glycine max) and Sorghum (Sorghum bicolor): A Comparative Study"*, *Journal of Agronomy and Crop Science*, 210(5): e12765. DOI: [10.1111/jac.12765](https://doi.org/10.1111/jac.12765). Repositorio INTA: [handle 20.500.12123/19493](http://hdl.handle.net/20.500.12123/19493). **Cita textual:** *"Sunflower expressed the most negative impact of waterlogging during the vegetative stages (26, 78 and 98% of yield losses with 3, 7 and 10 days, respectively)"* (Abstract). Ensayos en EEA INTA Reconquista con 10 días de anegamiento. |
| **Maní** (*Arachis hypogaea*) | — | Floración, clavado y llenado de vainas | **sin dato** | Sin publicación original abierta y verificada con cita textual en esta sesión; queda `sin dato` hasta leer el texto original. |

*(Cualquier combinación de cultivo, días o fenología marcada como `sin dato` o sin ensayo medido y verificado en la publicación original devuelve `null` + calidad `'descartada'` con nota `'sin dato: sin ensayo agronómico verificado en original para esta condición'`. Trigo/cebada y sorgo quedan fuera de esta etapa prioritaria según D-007 punto 5).*

### 3.3 Reglas de aplicación agronómica en el software

1. **Parámetro editable por el usuario:** Todos los umbrales de días y límites de merma son editables en la configuración agronómica del módulo si el productor o asesor técnico dispone de datos específicos de híbridos tolerantes o ensayos de su zona.
2. **Presentación obligatoria de rangos:** El sistema jamás presentará una merma puntual (ej. "32,5%"), sino siempre el intervalo $[min, max]$ (ej. `[20 %, 39 %]`), acompañado de la cita bibliográfica correspondiente.
3. **Desacople económico estricto:** El Complemento entrega exclusivamente hectáreas afectadas, días máximos de agua y rango de merma $[min, max]$. La valorización económica en moneda (\$ o USD) corre por cuenta exclusiva de RotaTerra en su motor de rotaciones.

---

## 4. Salida para Rotaterra (en lugar del impacto económico)

El cálculo económico (ha × rinde × precio) **no se hace en este módulo**: lo hace Rotaterra con sus propios rindes, precios y cultivos. Este módulo entrega, por lote y por zona de encharcamiento, en el contrato `Observacion` (spec 011):

| Variable | Unidad | Ejemplo |
|---|---|---|
| `area_encharcada_ha` | ha | 8,4 |
| `dias_agua_max` | días | 4 |
| `area_agua_mas_2_dias_ha` | ha | 3,1 |
| `riesgo_rinde_min_pct` | % | 20 |
| `riesgo_rinde_max_pct` | % | 39 |

Cada valor con su `fuente`, `calidad` y `nota` (cultivo, etapa y referencia bibliográfica de la merma).

---

## 5. Criterios de Aceptación Técnicos

1. **Balance de vaciado:**
   - [ ] Test unitario que valida que el vaciado por infiltración efectiva ($K_{\text{sat, efectivo}}$ limitado por napa o capa limitante) y $ET_0$ (Hargreaves REM) consume exactamente el volumen almacenado ($h_{\text{final}} \to 0$).
   - [ ] Si hay napa somera o capa limitante, $K_{\text{sat, efectivo}}$ se reduce o anula; sin dato de napa/capa limitante, se entrega rango entre escenario drenado e impedido.
   - [ ] Cálculo de días determinístico y sin división por cero cuando la infiltración es nula o muy baja.
2. **Estimación agronómica:**
   - [ ] Tests de rango de merma para cultivos con ensayo verificado en el original (Soja, Girasol) y retorno de `null` + `'descartada'` para cultivos sin dato verificado (Maíz, Maní), sin números mágicos hardcodeados.
   - [ ] Rango devuelto siempre como tupla `(min_pct, max_pct)`.
3. **Interfaz:**
   - [ ] Capa de visualización "Días de anegamiento" en el visor con paleta discreta (1 día, 2 días, 3-4 días, $\ge 5$ días).
   - [ ] Resultados disponibles para Rotaterra en `GET /api/v1/fields/{id}/observaciones` (spec 011).
   - [ ] Sin incremento en el presupuesto de botones de la primera pantalla.
