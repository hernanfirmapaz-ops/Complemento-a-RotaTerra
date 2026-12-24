# Registro de decisiones técnicas — Relieve, DEM y lluvia

Bases de por qué el Complemento usa cada dato. Cada decisión indica la evidencia, las fuentes **leídas** y qué la haría cambiar.
Regla: no se agrega una cita sin haber leído la fuente; los valores sin respaldo externo se marcan como **supuesto calibrable** en `geoprocessing/supuestos.py`.

Alcance: provincia de San Luis, con datos de provincias limítrofes cuando sirvan a San Luis.

---

## D-001 · DEM base: Copernicus GLO-30

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Copernicus GLO-30 (EGM2008) es el modelo de elevación base. GEM-15 y NASADEM quedan como alternativas no preferidas. |
| Evidencia | Validación contra ICESat-2 ATL08 v7, 2019–2025, San Luis + borde (workflow `icesat2-validacion.yml`, corrida 46505158528, informe en issue #20). |

| Modelo | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) |
|---|---|---|---|---|---|
| Copernicus GLO-30 | 199.380 | +0,06 | **0,36** | 0,57 | 0,71 |
| Google GEM-15 DTM | 179.324 | +3,52 | 1,30 | 3,60 | 4,90 |
| NASADEM | 99.854 | +0,33 | 1,28 | 1,57 | 2,39 |

Copernicus por zona: llanura medanosa NMAD 0,35 (N 188.878) · piedemonte 0,58 (N 9.929) · sierra 2,03 (N 573, orientativo).

**GEM-15:** el sesgo de +3,5 m es esperable. La ficha oficial de Earth Engine indica alturas ortométricas referidas a EGM96 (EPSG:5773) y desplazamientos regionales absolutos de varios metros respecto de LiDAR aerotransportado (−4,8 a +1,9 m en las zonas validadas). Aun descontando el sesgo, su NMAD (1,30 m) es ~3,6× la de Copernicus. Sirve, a lo sumo, como fuente de detalle horizontal con corrección de sesgo.

**Cambiaría si:** una validación con datos de campo o LiDAR en San Luis contradice estos órdenes de magnitud, o aparece un DEM libre con mejor NMAD en llanura.

---

## D-002 · No comprar por ahora el MDE IGN 5 m (2014)

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente, revisable |
| Decisión | No adquirir los bloques Villa Mercedes y San Luis Capital (presupuesto IGN: $4.000.000). |
| Motivo | En llanura Copernicus ya tiene NMAD 0,35 m contra ICESat-2 (D-001). El MDE 5 m aportaría sobre todo **detalle horizontal**, no menos error vertical demostrado. |
| Cambiaría si | Hace falta microrrelieve menor a 30 m (bordos, terrazas, canales) para un lote concreto, o una validación muestra que Copernicus falla en esa escala. |

---

## D-003 · Umbral de profundidad para considerar real una depresión

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente, valores actualizados por D-005 |
| Antes | Valor único 1,15 m = 1 × NMAD de Copernicus contra 76 puntos de nivelación IGN (Spec 014, tesela S34 W066). |
| Decisión | σ por zona geomorfológica y umbral = k × √2 × σ, con k = 1,645 (95 % unilateral). |

| Zona | σ = NMAD ICESat-2 (m) | Umbral (m) |
|---|---|---|
| Llanura medanosa | 0,35 | **0,81** |
| Piedemonte | 0,58 | **1,35** |
| Sierra | 2,03 (orientativo, N = 573) | **4,72** |
| Zona indeterminada | — | 4,72 (el más conservador) |

**Por qué no se usa el NMAD directo como umbral:**

1. **Diferencia de dos alturas.** La profundidad es cota del borde menos cota del fondo, cada una con su error. Con errores independientes, el error de la diferencia es √2·σ. Con 1 × σ quedaría ~16 % de falsas depresiones por ruido.
2. **Confianza explícita.** k = 1,645 deja ≤ 5 % de probabilidad de que el ruido solo genere esa profundidad. Es el mismo criterio probabilístico de Lindsay & Creed (2006): perturbar el DEM con error aleatorio y aceptar las depresiones cuya probabilidad supere un umbral elegido.
3. **Escala de la referencia.** ATL08 resume el terreno en segmentos de 100 m a lo largo de la traza. El NMAD obtenido es un mejor caso a esa escala, no el error de un píxel de 30 m.
4. **Correlación espacial.** Los errores de un DEM están correlacionados en el espacio, así que entre celdas vecinas el error relativo es menor que √2·σ. Usar √2 queda del lado seguro.
5. **Especificación oficial.** TanDEM-X/WorldDEM especifica error relativo LE90 < 2 m para pendientes ≤ 20 % (σ ≈ 1,22 m si es normal). El 1,15 de la Spec 014 está en ese orden; ICESat-2 indica que en llanura natural el modelo rinde bastante mejor que la especificación.
6. **Fecha del dato.** Copernicus se adquirió con TanDEM-X entre 2011 y 2015. Médanos y cultivos cambian: cobertura sin dosel NMAD 0,29 y con vegetación 0,38.
7. **Sierra poco confiable.** N = 573, y en terreno montañoso ATL08 tiene incertidumbre propia de ~2 m. El 2,03 mezcla error del modelo y error de la referencia.

**Contradicción abierta:** puntos IGN (NMAD 1,15) contra ICESat-2 (0,35). Hipótesis a verificar: los puntos fijos de nivelación están sobre rutas u obras, donde un DSM de radar rinde peor. El 1,15 se conserva como supuesto aparte.

**Paso siguiente:** usar este σ por zona como entrada del Monte Carlo de depresiones (#101), junto con un rango de correlación espacial, para dar probabilidad por depresión. El umbral fijo queda como respaldo.

---

## D-004 · Método de validación con ICESat-2

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Validar los DEM libres contra ICESat-2 ATL08 v7 en lugar de pagar puntos de control. |
| Método | Descarga con credenciales Earthdata (GitHub Secrets), filtros de calidad del ATBD, conversión de altura elipsoidal a ortométrica con el geoide de cada DEM (EGM2008 / EGM96, recortes en `data/geoid/`), descarte de segmentos fuera del recorte geoidal, muestreo estratificado por zona (200.000 segmentos, semilla 42), métricas robustas (sesgo mediana, NMAD, RMSE, LE90, P95). |
| Limitaciones conocidas | La distribución estacional solo muestra verano y otoño, y falta 2023 (en corrección). La sierra tiene pocos segmentos. |

---

## D-005 · Valores definitivos de sigma por zona (validación ICESat-2 completa)

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Evidencia | Corrida definitiva `46534757239` (issue #20): `1.646.995` segmentos ATL08 v7 válidos (2019–2025), `27` de `28` combinaciones año/estación (falta primavera 2023), muestra estratificada por zona de `200.000` segmentos (semilla `42`). |
| Decisión | Actualizar los σ por zona geomorfológica de D-003 con la validación completa y recalcular los umbrales de profundidad (`k = 1,645`, `umbral = k × √2 × σ`). |

### Tabla por zona geomorfológica (Copernicus GLO-30)

| Zona | N (muestra) | NMAD (m) | Umbral (m) |
|---|---|---|---|
| Llanura medanosa | 185.896 | **0,38** | **0,88** |
| Piedemonte | 12.500 | **0,68** | **1,58** |
| Sierra | 1.080 (orientativo) | **2,09** | **4,86** |
| Zona indeterminada | — | — | 4,86 (el más conservador) |

### Desagregación por cobertura (Copernicus GLO-30)

| Cobertura | NMAD (m) |
|---|---|
| Sin dosel | 0,29 |
| Con vegetación | 0,50 |

**Nota de estabilidad temporal:** con 10 gránulos iniciales la llanura medanosa daba entre `0,28` y `0,35 m`; el valor se estabilizó en `0,38 m` al incorporar la cobertura temporal completa (`2019–2025`).

**Cambiaría si:** se incorporan más gránulos futuros o validación independiente con datos de campo o LiDAR en San Luis.

---

## D-006 · Uso y redistribución de los datos de la REM San Luis

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Decisión | Se usan y se publican en el repositorio las series de la REM San Luis (`data/rem_sanluis/`). |
| Base | Permiso otorgado por la Universidad de La Punta, informado por Hernán Firmapaz el 30/11/2026. La constancia queda en poder de Hernán, fuera del repositorio. |
| Atribución obligatoria | En la app, en los informes y en `docs/data-sources.md`: "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta". |
| Alcance | Las series ya publicadas (estación 42 diaria 2007–2025, máximos anuales, catálogo de estaciones) y las que se agreguen de la misma red (#121). |
| Cambiaría si | La ULP modifica o condiciona el permiso. |

---

## D-007 · Decisiones derivadas de la auditoría del panel (30/11/2026)

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente |
| Origen | Veredicto consolidado del panel de 100 expertos (solo lectura, base `7d1a492`); hallazgos críticos verificados en el código por Claude. |

| # | Tema | Decisión | Motivo |
|---|---|---|---|
| 1 | Visibilidad del repo | **Sigue público** hasta publicar la app. Nunca datos del productor en el repo. | En planes Free/Pro el escaneo de código (CodeQL) solo funciona en repos públicos (docs de GitHub). Los datos de terceros publicados tienen permiso (D-006) o licencia abierta. |
| 2 | Licencia | Hasta decidir el modelo de negocio: **todos los derechos reservados**, explícito en `LICENSE`. Se suma `ATRIBUCIONES.md` con la atribución exigida por cada fuente, tomada textual de su licencia. | Evita que un repo público se interprete como libre; cumple las atribuciones de Copernicus, GEM-15 (CC-BY 4.0), ICESat-2 y REM. |
| 3 | Datos REM | Permiso de la ULP (D-006). | — |
| 4 | Orden de trabajo | **Validación y cubetas antes que el visor 3D**: #47 → #41 → #33. | Hoy no se puede decir cuánto acierta el mapa; el visor muestra mejor un resultado que todavía no está validado. |
| 5 | Spec 006: cultivos | **Maíz, soja, girasol y maní**, en sus etapas críticas. Sorgo después. Si un cultivo no tiene dato publicado de merma por anegamiento, queda "sin dato", nunca estimado. | Son los cultivos de mayor peso en San Luis: el maíz es el principal, el girasol llegó a ~100 mil ha en 2023-24 y el maní figura en la cadena de valor provincial. |
| 6 | Suelos (#48) | **Corregido el 01/12/2026:** el conector GeoINTA vive en el pipeline de Rotaterra (`N4-4-1.2`, spec 020, ya implementado y probado) y **el Complemento lo consume**; no se duplica. Decisión de Hernán del 21/11/2026 (opción B), que D-007 había contradicho por error. | Spec 020 de N4-4-1.2: WFS público `geo-backend.inta.gob.ar`. Para San Luis solo existe el Atlas de Suelos 1:500.000 (no hay carta 1:50.000 en GeoINTA): sirve para contexto (serie, textura, drenaje, IP), no para detalle dentro del lote. |
| 7 | Acceso a la app | **Cerrada**: login simple, cada lote con dueño, límite de pedidos. Apertura al público, decisión posterior. | Hoy la API no tiene control de acceso; es bloqueante para publicar (#28). |
| 8 | Sierra | Se calcula, pero con aviso fijo **"zona sin validar"**. | N = 1.080 segmentos y NMAD 2,09 m (D-005); umbral de depresión 4,86 m. |
| 9 | #73 | **Se cierra.** Copernicus es la fuente por defecto (D-001), GEM-15 no se fusiona y la pendiente del lote ya sale por plano ajustado. La comparación de 3 lotes queda reemplazada por la validación ICESat-2 (D-004/D-005). | — |
| 10 | Ganadería | **Fuera del Complemento.** Se retiran los "días de piso" sin fuente. | Alcance de AGENTS.md: agua, relieve, suelo y erosión. |
| 11 | Economía | **Fuera del Complemento** (decisión del 21/11). El Complemento entrega a Rotaterra `ha_anegadas_T2…T50`, días de agua y rangos; Rotaterra valoriza. | AGENTS.md y spec 006. |
| 12 | Datos de campo | Hernán aporta lo que tenga, por orden de valor: 1) 10 puntos GPS con foto tras la próxima lluvia > 30 mm; 2) mapas de rinde; 3) profundidad de napa (pozos o freatímetros); 4) ubicación de cauces nuevos conocidos; 5) pluviómetro propio. Todo privado, fuera del repo, con consentimiento del dueño del campo. | Es lo único que permite la matriz de aciertos (#41, #54) y calibrar "ríos nuevos". |

**Cambiaría si:** Hernán decide el modelo de negocio (licencia), la app se abre al público (acceso), o aparecen datos de merma para otros cultivos.

---

## D-008 · Curva Número: TR-55 como base, cobertura en lugar de labranza, λ con rango

| Campo | Contenido |
|---|---|
| Fecha | 2026-11-30 |
| Estado | Vigente, revisable al calibrar con datos de San Luis |
| Decisión | 1) `CN_II_LOOKUP` usa TR-55 (1986) Tablas 2-2b y 2-2c fila por fila (PR #148) como **valor de referencia**. 2) El sistema de labranza (directa vs convencional) **no** cambia el CN por sí solo: la diferencia que trae TR-55 se informa como "según TR-55; no verificada" y el efecto se modela por **cobertura de residuos** (% de suelo cubierto). 3) Cada escurrimiento sale con **rango**: AMC I – AMC III y λ = 0,20 / λ = 0,05 (CN convertido con la ecuación de Hawkins et al. 2002). 4) La calibración local tiene prioridad: el camino más directo es el **simulador de lluvia de INTA San Luis** (CN por cobertura y humedad inicial). |

**Evidencia argentina leída:**

| Estudio | Sitio y suelo | Resultado |
|---|---|---|
| Chagas et al. (2008), *Ciencia del Suelo* 26(1) | Microcuenca de 300 ha, Arroyo del Tala (Pampa Ondulada), serie Ramallo (Argiudol vértico); labranza convencional 1994–1998, siembra directa 1999–2004 | CN mediana **82 en ambos sistemas**; en AMC I, 56 (convencional) y 68 (directa). La siembra directa no redujo el volumen escurrido; su beneficio fue frenar el escurrimiento y su capacidad erosiva. |
| Castiglioni et al. (2006), *Ciencia del Suelo* 24(2): 169–176 | Misma serie Ramallo, 1995–2002 | La siembra directa dio **CN mayores** que la convencional. |
| *Ciencia del Suelo* 40(1): 1–10 (2022) | Microcuenca bajo siembra directa continua, serie Arroyo Dulce | CN mediana 71, con extremos 63 (suelo seco) y 87 (suelo húmedo). |
| Ares, Chagas & Varni (2014), *Ciencia del Suelo* 32(1): 117–127 | Pampa Serrana vs Pampa Ondulada | CN cercanos a 62 y a 82: el suelo pesa más que la labranza. |
| Luque (2008), tesis UNC–UNRC | Cuenca Grande (870 ha) y microcuenca (9,3 ha), Santa María, Córdoba; Haplustoles énticos y típicos; ~95 % en siembra directa | Las tablas originales del SCS **sobreestiman** el escurrimiento; el CN ajustado baja cuando aumenta la lluvia. |
| Ares et al. (2012), *Agrociencia* (México) | Cuenca arroyo Videla (Buenos Aires) | Para lluvias altas, el parámetro N calibrado tiende a valores bajos independientemente de suelo, uso y humedad antecedente. |
| Galván & Collado (2009), INTA EEA San Luis, Información técnica 175 | Cuenca El Morro, San Luis; Haplustoles énticos (valores simulados con modelo hidrológico) | En Haplustoles, la cobertura vegetal reduce el escurrimiento respecto del suelo desnudo; la siembra directa por sí sola no evita la erosión hídrica. |

**Evidencia internacional leída:**

| Estudio | Alcance | Resultado relevante |
|---|---|---|
| Sun et al. (2015), *Soil & Tillage Research* 153: 1–6 (DOI: `10.1016/j.still.2015.04.007`) | Meta-análisis: siembra directa vs labranza reducida y arado | Con lluvia natural, la siembra directa no difiere significativamente del arado; la reducción depende de pendiente y retención de residuos. |
| Du et al. (2022), *Int. Soil Water Conserv. Res.* | Meta-análisis global de prácticas de conservación | Las prácticas de conservación reducen en promedio **67 %** el escurrimiento superficial y **80 %** la erosión respecto de los controles convencionales; los cultivos de cobertura logran la mayor reducción. |
| Elhakeem & Papanicolaou (2009), *Water Resources Management* 23(12): 2455–2473 (DOI: `10.1007/s11269-008-9390-1`) | Simulador de lluvia en Iowa (EE. UU.) | El efecto de la labranza y el cultivo es menor frente a la cobertura de residuos y la humedad del suelo. |
| Hawkins et al. (2002); Woodward et al. (2003) — 307 cuencas de EE. UU. | Relación Ia/S (λ) | λ mediana 0,0476; más del 90 % de los valores por debajo de 0,20. Proponen CN basados en λ = 0,05 con conversión CN0,05 = 100 / (1,879·(100/CN0,20 − 1)^1,15 + 1). |
| Ortiz Garcia et al. (2026), *J. Hydrol. Eng.* (ASCE) 31(4): 04026035 (DOI: `10.1061/JHYEFF.HEENG-6756`) — 1.358 cuencas | Conversión CN0,20 → CN0,05 | Confirma que λ ≈ 0,05 representa mejor el inicio del escurrimiento en muchas cuencas. |
| Yuan et al. (2014), *Hydrological Processes* (EPA / USDA-ARS, Walnut Gulch) | Cuencas semiáridas del SE de Arizona | El efecto de λ pesa más en cuencas semiáridas, donde el CN suele ser bajo. |
| Littleboy et al. (1996), *Soil Research* 34(1): 103–111 (DOI: `10.1071/SR9960103`) | Alfisol semiárido con simulador de lluvia | Los CN derivados con simulador fueron consistentes con los calibrados a partir de escurrimiento medido. |

**Lectura conjunta:**
- Con pendientes < 5 % (la llanura de San Luis), la evidencia internacional y la argentina coinciden: **la labranza por sí sola no cambia el volumen**; lo que lo cambia es la **cobertura**.
- En climas semiáridos con CN bajos, λ = 0,20 subestima el escurrimiento de lluvias chicas; λ = 0,05 es la alternativa con mayor respaldo. Como NRCS no adoptó oficialmente el cambio en TR-55, se informan las dos.
- La relación CN–cobertura no tiene coeficientes publicados para San Luis: hasta calibrar, es **supuesto calibrable**.

**Lectura de la evidencia argentina:**
- En suelos finos de la Pampa Ondulada, TR-55 "Row crops SR+CR Good" grupo C (82) coincide con lo medido; en Haplustoles de Córdoba central, la tabla sobreestima. San Luis (Haplustoles, mayormente grupos A–B) se parece más al segundo caso.
- Ningún estudio leído respalda que la siembra directa, por sí sola, escurra ~6 puntos de CN menos que la convencional.
- La cobertura sí reduce el escurrimiento (El Morro). Eso apoya diferenciar por **cobertura**, no por **sistema de labranza**.

**Cambiaría si:** hay datos medidos en San Luis (simulador de lluvia de INTA San Luis, microcuencas instrumentadas o la validación #41) que den CN locales, o si NRCS adopta oficialmente λ = 0,05.

---

## D-009 · Relieve por zona: Copernicus en llanura y piedemonte, fusión con GEM-15 en sierra

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-01 |
| Estado | Aprobado, pendiente de implementación |
| Criterio de Hernán | "Mantener lo que nos dé mejor definición": se elige la variante con menor error medido contra ICESat-2, no la de mayor resolución nominal. |
| Evidencia | Experimento A/B/C (PR #164), workflow `icesat2-validacion.yml`, corrida 46772783521, resultados en issue #20. Segmentos ATL08 v7 de 100 m y de 20 m (`h_te_best_fit_20m`). |

**NMAD (m) por zona, segmentos de 100 m / 20 m:**

| Zona | A · Copernicus | B · GEM-15 corregido | C · Fusión (Copernicus paso bajo + detalle GEM-15) | Gana |
|---|---|---|---|---|
| Llanura medanosa (N ≈ 174.000) | **0,37 / 0,38** | 1,62 / 1,62 | 0,48 / 0,49 | A |
| Piedemonte (N ≈ 11.600) | 0,69 / 0,67 | 1,79 / 1,75 | 0,68 / 0,71 | Empate → A (más simple) |
| Sierra (N ≈ 1.050, orientativo) | 2,19 / 2,10 | 3,42 / 3,22 | **1,54 / 1,63** | C |

En sierra C también mejora RMSE (2,67 vs 3,11 m) y LE90 (4,04 vs 4,86 m) con segmentos de 100 m. B es la peor en todas las zonas.

**Decisión:**
1. Llanura medanosa y piedemonte: **Copernicus GLO-30** (D-001 sigue vigente).
2. Sierra: **variante C** (Copernicus suavizado con radio de 150 m + detalle de GEM-15 corregido por sesgo), con el aviso de "zona sin validar".
3. El sigma de sierra de D-005 se recalcula con la variante C: **NMAD 1,54 m** (100 m, N = 1.050, orientativo), umbral de depresión = 1,645 × √2 × 1,54 = **3,58 m**.
4. GEM-15 solo (B) no se usa.

**Lectura:** en terreno llano el "detalle" de GEM-15 agrega más ruido que información; en la sierra, donde el relieve cambia mucho en poca distancia, su resolución de 15 m sí aporta.

**Cambiaría si:** una validación con más segmentos en la sierra, datos de campo o LiDAR, o si se calibra el radio de paso bajo (hoy 150 m, supuesto calibrable) y la variante C supera a A en llanura.

---

## D-010 · Clasificación de zona geomorfológica por pendiente regional (paso bajo 1 km) y cota

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-02 |
| Estado | Vigente |
| Motivo | `classify_terrain_zone` usaba la pendiente local de 30 m (`slope_aspect`). En la llanura medanosa, médanos y barrancas inflan la pendiente local (ej. Sayapé 3,09 % → piedemonte; ventana del centroide 1,48 %, al borde de 1,50 %), subiendo el umbral de depresión de 0,88 m a 1,58 m y haciendo perder bajos reales. |
| Criterio | Clasificar los lotes y ventanas DEM (`classify_dem_terrain_zone`) con la **pendiente regional** del DEM suavizado por filtro paso bajo gaussiano (radio `1.000 m`, supuesto calibrable) combinada con la **cota media**. La pendiente local de 30 m queda solo como dato informativo. |
| Valores (todos `supuesto calibrable` en `supuestos.py`) | Radio paso bajo = `1.000 m`; `llanura_medanosa`: pendiente regional `< 0,50 %` y cota `< 750 m`; `piedemonte`: pendiente regional `0,50–1,50 %` o cota `750–1.000 m`; `sierra`: pendiente regional `>= 1,50 %` o cota `>= 1.000 m`. |
| Verificación en áreas de prueba | Sayapé (pend. reg. `0,287 %`, cota `496,7 m`) → `llanura_medanosa`; Ventana centroide (`0,167 %`, `407,0 m`) → `llanura_medanosa`; Parcela 205 (`0,722 %`, `767,8 m`) → `piedemonte`; El Trapiche #492 (`1,597 %`, `1.049,3 m`) → `sierra`. |
| Cambiaría si | Se calibra el radio de paso bajo con un mapa geomorfológico de referencia de San Luis o si se incorporan límites oficiales de unidades geomorfológicas provinciales. |

## D-011 · Lectura del CSV real del portal REM y "cero falso"

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-03 |
| Estado | Vigente |
| Motivo | `parse_rem_csv` asumía separador `,` y fechas MM/DD. El portal (`ObtenerCsv.aspx?tipo=Mensual`) devuelve `;` y **DD/MM/AAAA hh:mm:ss** (verificado con respuestas reales del 02/12/2026). Con el código anterior una descarga en vivo quedaba en una sola columna, sin ninguna lluvia, y los días >12 generaban fechas imposibles (`2026-13-11`). |
| Criterio | Separador detectado en el encabezado (`;` o `,`). Fechas con barras: DD/MM salvo que los datos muestren lo contrario (algún segundo número >12); por defecto DD/MM, que es el formato del portal. Fechas inexistentes se descartan. **Cero falso**: si la estación mide temperatura y un día trae `0.00` mm con todas las temperaturas vacías, el registrador no anduvo → `precipitation_mm = None` (no "no llovió"). En estaciones sin termómetro (SLA) el `0.00` se respeta. |
| Datos corregidos | `data/rem_sanluis/rem_42_diaria_2007-2025.csv`: 32 días pasaron de `0.0` a vacío (2008-02-03 → 2016-06-12). Fuente: informe por horas del portal (`tipo=InformeTemp`), días con 0 horas registradas, relevado el 02/12/2026 en el proyecto Pluviómetro Provincial. Los máximos anuales no cambian (eran ceros). |
| Verificación | Tests con respuestas reales del portal: `rem_42_portal_real_cp1252.csv` (13/11/2026 = 17,3 mm; 30/11/2026 = 22,9 mm) y `sla_63_portal_real_cp1252.csv`; suite completa 403 pasan. |
| Cambiaría si | El portal cambia el formato de exportación o publica un indicador explícito de "sin dato". |

---

## D-012 · Sigma por zona recalculado con la zona regional de D-010

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-08 |
| Estado | Vigente |
| Motivo | D-005 y D-009 estratificaron los segmentos ICESat-2 con la pendiente **local** (clasificador anterior), mientras la app clasifica con la pendiente **regional** (D-010). Muchos segmentos de llanura con médanos se contaban como piedemonte y de piedemonte como sierra, lo que inflaba los errores. |
| Evidencia | Workflow `icesat2-validacion.yml`, corrida 48123103059 (PR #188), resultados en issue #20 (08/12/2026). 358.110 segmentos válidos, muestra estratificada de 200.000 (semilla 42), segmentos de 100 m. |

**NMAD de Copernicus por zona (100 m):**

| Zona | Antes (D-005/D-009) | Ahora | N antes → ahora |
|---|---|---|---|
| Llanura medanosa | 0,38 m | **0,34 m** | 186.034 → 131.408 |
| Piedemonte | 0,68 m | **0,42 m** | 12.378 → 56.898 |
| Sierra (variante A) | 2,19 m | 1,04 m | 1.076 → 10.976 |
| Sierra (variante C, D-009) | 1,54 m | **0,98 m** | 1.050 → 10.831 |

En sierra la variante C sigue ganando en las tres métricas (NMAD 0,98 vs 1,03; RMSE 1,96 vs 2,10; LE90 2,37 vs 2,56 m), aunque la ventaja bajó del 30 % al 5 %.

**Decisión (Hernán, 08/12/2026):**
1. Se mantiene la variante C en sierra (D-009).
2. Sigma por zona: llanura **0,34 m**, piedemonte **0,42 m**, sierra **0,98 m**. Con k = 1,645 y √2 (D-003): umbral de depresión **0,79 / 0,98 / 2,28 m**. Zona indeterminada: el umbral más conservador (2,28 m).
3. La sierra deja de ser "zona sin validar" (N ≈ 11.000). El aviso pasa a "precisión menor que en llanura (NMAD 0,98 m, D-012)".
4. D-005 y D-009 quedan como historia; sus valores los reemplaza D-012.

**Cambiaría si:** una validación con datos de campo o LiDAR, más gránulos ICESat-2, o un cambio en los límites de zona de D-010.

---

## D-013 · Base NAPA regional como referencia privada para F_napa (#40)

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-16 |
| Estado | Vigente (calibración previa a conectar F_napa) |
| Fuente | Alsina, Nosetto y Jobbágy (2020), *Ciencia del Suelo* 38(2), enviada por el autor a Hernán el 11/12/2026. |
| Permiso y privacidad | Uso citado para calibración regional. **Sin redistribución en crudo**: el archivo Excel se lee exclusivamente desde la variable de entorno privada `NAPA_XLSX_PATH` (`.env` local) y nunca ingresa al repositorio ni completo ni filtrado, ni series ni coordenadas de pozos. |
| Limpieza | Pozos con ≥ 12 mediciones y coordenadas válidas (`Lat`, `Long`). Las mediciones negativas (`Depth (m) < 0`) se conservan marcadas como `"agua en superficie"`, sin descartarlas. Región de análisis: latitud −36,6 a −33,0, longitud −65,5 a −63,3. |
| Limitaciones | 1) No hay pozos en la provincia de San Luis (el pozo NAPA más cercano está a **73,3 km** del centroide de la ventana Sur `san_luis_llanura_jrc_5km.geojson` y **70,3 km** de su borde más cercano). 2) La serie histórica cubre hasta 2019. |
| Uso en la app | Cuando se apruebe su conexión a `F_napa` en Spec 036, toda estimación basada en esta base llevará obligatoriamente la etiqueta visible `"extrapolado — pozo NAPA más cercano a X km"`. |
| Criterio de reemplazo | Reemplazar o recalibrar `F_napa` localmente en cuanto ingresen las mediciones de los freatímetros del INTA en San Luis. |

---

## D-014 · Sentinel-1 no se integra al modelo hasta tener verdad de campo (#41)

| Campo | Contenido |
|---|---|
| Fecha | 2026-12-16 |
| Estado | Vigente |
| Motivo | Al evaluar Sentinel-1 como evidencia modificadora de `F_agua` contra JRC en #201, la calibración empeoró en ambas ventanas de prueba: en la ventana Sur el Brier score subió de **0,0108 → 0,0213**, y en la ventana centroide de **0,0117 → 0,1106** (Sentinel-1 ve agua en **49,67 ha** donde JRC no ve nada y elevaba la probabilidad media de **0,55 → 0,71**). Esas 49,67 ha pueden ser anegamiento efímero real que JRC mensual no capta o arena húmeda/oscura mal clasificada: sin verdad de campo no es posible distinguirlos. |
| Decisión | **Sentinel-1 no se integra al modelo ni modifica `F_agua`, la probabilidad de anegamiento ni ninguna métrica del lote hasta contar con verdad de campo.** |
| Capa informativa | Se conserva el cálculo de Brier/calibración en `jrc_validation.py` para evaluaciones futuras, y la salida de Sentinel-1 queda disponible únicamente como capa informativa separada (`"Agua vista por Sentinel-1"`, clases `agua_permanente` / `agua_efimera`, fecha de pasada y lluvia REM asociada) detrás de la variable de entorno `S1_CAPA_INFORMATIVA` (apagada por defecto) con la nota obligatoria: *"Observación satelital, no validada en campo; no modifica la probabilidad de anegamiento"*. |
| Cambiaría si | Se dispone de verdad de campo (relevamientos de anegamiento real o freatímetros/muestreos) que permita separar encharcamiento efímero real de arena oscura y recalibrar los umbrales. |

---

## Decisiones previas ya implementadas (resumen)

| Tema | Decisión | PR |
|---|---|---|
| Pendiente | Pendiente filtrada; la pendiente por píxel inflaba 2–8× | #104 |
| Depresiones | Umbral ligado al error vertical del DEM (Spec 014) — reemplazado por D-003 | #105 |
| Validación | Leave-one-out con `assume_same_vertical_datum` | #106 |
| Erosión | Factor S de McCool para pendientes < 9 % | #107 |
| Lluvia de diseño | Serie diaria real REM estación 42 (Villa Mercedes) 2007–2025; Gumbel T2/T10/T25/T50 = 52,2 / 76,8 / 89,2 / 98,4 mm | #120, #128 |

---

## Fuentes leídas

- Google Earth Engine, ficha *GEM-15: Near-Global Surface and Terrain Elevation Models (15m)* — https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1
- Copernicus Data Space, *Copernicus DEM – Global and European Digital Elevation Model* (adquisición TanDEM-X 2011–2015) — https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM
- Leister-Taylor, V. (ESA), *The Copernicus DEM from WorldDEM data* (absoluta < 4 m LE90, relativa < 2 m) — https://earth.esa.int/eogateway/documents/20142/2982981/3_Leister_2.pdf
- ISPRS Archives XLII-1-W1-211-2017 (conversión LE90 → σ para WorldDEM: relativa LE90 2 m ≈ σ 1,22 m, pendiente ≤ 20 %) — https://isprs-archives.copernicus.org/articles/XLII-1-W1/211/2017/isprs-archives-XLII-1-W1-211-2017.pdf
- NASA Earthdata, ATL08 (segmentos de 100 m) — https://www.earthdata.nasa.gov/data/catalog/nsidc-cprd-atl08-005-1
- Purdue, *Comprehensive Evaluation of the ICESat-2 ATL08 Terrain Product*, IEEE TGRS 2021 (incertidumbre ~0,2 m llano / ~2 m montaña) — https://engineering.purdue.edu/~jshan/publications/2021/TGRS%20final%20paper%20print%20-%20Comprehensive_Evaluation_of_the_ICESat-2_ATL08_Terrain_Product.pdf
- Lindsay, J. B. & Creed, I. F. (2006). Distinguishing actual and artefact depressions in digital elevation data. *Computers & Geosciences* 32(8): 1192–1204.
- GitHub Docs, *No se puede habilitar CodeQL en un repositorio privado* (Free/Pro: solo repos públicos) — https://docs.github.com/es/code-security/reference/code-scanning/troubleshoot-analysis-errors/private-repository-enablement
- Argentina.gob.ar, girasol en San Luis (~100 mil ha en 2023-2024) — https://www.argentina.gob.ar/node/483726
- Argentina.gob.ar, *San Luis – Cadena de valor* (maíz principal cultivo; maní, girasol, soja) — https://argentina.gob.ar/sites/default/files/san_luis_-_cadena_de_valor.pdf
- Chagas, C. I. et al. (2008). Número de curva de escurrimiento para una microcuenca de Pampa Ondulada bajo labranza convencional y siembra directa. *Ciencia del Suelo* 26(1) — https://www.scielo.org.ar/scielo.php?script=sci_arttext&pid=S1850-20672008000100007
- Castiglioni, M. G., Chagas, C. I., Massobrio, M. J., Santanatoglia, O. J. & Buján, A. (2006). Análisis de los escurrimientos de una microcuenca de Pampa Ondulada bajo diferentes sistemas de labranza. *Ciencia del Suelo* 24(2): 169–176 — https://www.scielo.org.ar/scielo.php?script=sci_arttext&pid=S1850-20672006000200009
- Números de curva de escurrimiento, *Ciencia del Suelo* 40(1): 1–10, 2022 — https://ri.conicet.gov.ar/handle/11336/160802
- Ares, M. G., Chagas, C. I. & Varni, M. (2014). Respuesta hidrológica de cuencas de diferentes tamaños ubicadas en la Pampa Serrana y en la Pampa Ondulada. *Ciencia del Suelo* 32(1): 117–127 — https://www.scielo.org.ar/scielo.php?pid=S1850-20672014000100012&script=sci_arttext
- Luque, R. L. (2008). *Número de curva aplicado a una cuenca agrícola de la región central de Córdoba, Argentina*. Tesis, UNC–UNRC — https://rdu.unc.edu.ar/server/api/core/bitstreams/354394f4-c28a-407d-b054-9018bd89957b/content
- Ares, M. G., Varni, M., Chagas, C. & Entraigas, I. (2012). Calibración del número N de la curva de escurrimiento en una cuenca agropecuaria de 166 km² de la provincia de Buenos Aires, Argentina. *Agrociencia* (México) — https://www.scielo.org.mx/scielo.php?script=sci_arttext&pid=S1405-31952012000600001
- Galván, M. J. & Collado, D. A. (2009). Escurrimientos hídricos superficiales en la cuenca hidrográfica de El Morro, provincia de San Luis. INTA EEA San Luis, Información técnica 175 — repositorio.inta.gob.ar, handle 20.500.12123/13471
- Sun, Y., Zeng, Y., Shi, Q., Pan, X. & Huang, S. (2015). No-tillage controls on runoff: A meta-analysis. *Soil & Tillage Research* 153: 1–6 — https://doi.org/10.1016/j.still.2015.04.007
- Du, X., Jian, J., Du, C. & Stewart, R. D. (2022). Conservation management decreases surface runoff and soil erosion. *International Soil and Water Conservation Research* — https://www.sciencedirect.com/science/article/pii/S2095633921000757
- Elhakeem, M. & Papanicolaou, A. N. (2009). Estimation of the Runoff Curve Number via Direct Rainfall Simulator Measurements in the State of Iowa, USA. *Water Resources Management* 23(12): 2455–2473 — https://doi.org/10.1007/s11269-008-9390-1
- Hawkins, R. H., Jiang, R., Woodward, D. E., Hjelmfelt, A. T., Van Mullem, J. A. & Quan, Q. D. (2002). Runoff curve number method: Examination of the initial abstraction ratio — https://ponce.sdsu.edu/hawkins_initial_abstraction.pdf
- Ortiz Garcia, J., Ramirez Avila, J. J. & Oliveira, P. T. S. (2026). Curve Number Conversion Equations for Adjusting Initial Abstraction Ratios. *J. Hydrol. Eng.* (ASCE) 31(4): 04026035 — https://doi.org/10.1061/JHYEFF.HEENG-6756
- Yuan, Y., Nie, W., McCutcheon, S. C. & Taguas, E. V. (2014). Initial abstraction and curve numbers for semiarid watersheds in Southeastern Arizona. *Hydrological Processes* (EPA / USDA-ARS) — https://cfpub.epa.gov/si/si_public_file_download.cfm?p_download_id=507972&Lab=NERL
- Littleboy, M., Sachan, R. C., Smith, G. D. & Cogle, A. L. (1996). Soil management and production of Alfisols in the semi-arid tropics. II. Deriving USDA curve numbers from rainfall simulator data. *Soil Research* 34(1): 103–111 — https://doi.org/10.1071/SR9960103
- He et al. (2024). DEM-based topographic change detection considering the spatial distribution of errors. *Geo-spatial Information Science*. https://doi.org/10.1080/10095020.2024.2324921
