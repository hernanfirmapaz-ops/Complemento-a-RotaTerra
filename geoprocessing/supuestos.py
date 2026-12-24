"""Archivo único de supuestos del modelo agronómico e hidrológico.

Cada supuesto declara: clave, valor, unidad, motivo y si es editable por el usuario.
Regla metodológica (docs/metodologia.md, sección 2):
Todo número que no sea dato con fuente consultada o null, debe ser un
supuesto editable declarado aquí con su justificación explícita.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Supuesto:
    clave: str
    valor: Any
    unidad: str
    motivo: str
    fuente_referencia: str | None = None
    editable: bool = True


# --- Umbrales de Vigor Vegetativo (NDVI Sentinel-2) ---
# En cultivos extensivos de la región pampeana / San Luis:
# NDVI < 0.38 suele corresponder a suelo desnudo, rastrojo o cultivo muy degradado / estresado hídricamente.
# NDVI 0.38 a 0.60 corresponde a vigor vegetativo moderado o cobertura parcial.
# NDVI >= 0.60 corresponde a canopeo cerrado con vigor vegetativo alto.
SUPUESTO_NDVI_UMBRAL_BAJO_VIGOR = Supuesto(
    clave="ndvi_umbral_bajo_vigor",
    valor=0.38,
    unidad="adimensional [-1, 1]",
    motivo="Umbral agronómico de corte inferior para clasificar zonas con cobertura escasa o estrés severo.",
    fuente_referencia="Supuesto empírico regional agronómico (pendiente calibración con índice GNDVI o validación a campo)",
)

SUPUESTO_NDVI_UMBRAL_ALTO_VIGOR = Supuesto(
    clave="ndvi_umbral_alto_vigor",
    valor=0.60,
    unidad="adimensional [-1, 1]",
    motivo="Umbral agronómico de corte superior para canopeo desarrollado y biomasa activa alta.",
    fuente_referencia="Supuesto empírico regional agronómico",
)

# --- Balance Hídrico y Evapotranspiración FAO-56 ---
SUPUESTO_FAO56_KC_BARBECHO = Supuesto(
    clave="fao56_kc_barbecho",
    valor=0.25,
    unidad="adimensional",
    motivo="Coeficiente de cultivo Kc para suelo en descanso, rastrojo o barbecho invernal.",
    fuente_referencia="FAO-56 (Allen et al. 1998, Tabla 12, pág. 114); editable por el usuario.",
)

SUPUESTO_MESES_ESTACION_REPOSO_SUR = Supuesto(
    clave="meses_estacion_reposo_sur",
    valor=(5, 6, 7, 8, 9),
    unidad="meses calendario [1..12]",
    motivo="Meses de la estación de reposo / latencia (mayo a septiembre) en el hemisferio sur templado para clasificar la condición de humedad antecedente (AMC).",
    fuente_referencia="Criterio agronómico estacional templado hemisferio sur adaptado a USDA-SCS (1972, NEH-4 Tabla 4.2, pág. 4.12); editable por el usuario.",
)

SUPUESTO_MESES_ESTACION_REPOSO_NORTE = Supuesto(
    clave="meses_estacion_reposo_norte",
    valor=(11, 12, 1, 2, 3),
    unidad="meses calendario [1..12]",
    motivo="Meses de la estación de reposo / latencia (noviembre a marzo) en el hemisferio norte templado para clasificar la condición de humedad antecedente (AMC).",
    fuente_referencia="USDA-SCS (1972, NEH-4 Tabla 4.2, pág. 4.12); editable por el usuario.",
)


# --- Condición de Humedad Antecedente (AMC) USDA-SCS NEH-4 Tabla 4.2 ---
SUPUESTO_AMC_REPOSO_SECO_MM = Supuesto(
    clave="amc_reposo_seco_mm",
    valor=12.7,
    unidad="mm",
    motivo="Umbral superior de lluvia acumulada en 5 días para condición seca (AMC I) en estación de reposo (dormant, < 0.5 pulg).",
    fuente_referencia="USDA-SCS (1972) National Engineering Handbook, Section 4: Hydrology (NEH-4), Tabla 4.2 (pág. 4.12); editable por el usuario.",
)

SUPUESTO_AMC_REPOSO_HUMEDO_MM = Supuesto(
    clave="amc_reposo_humedo_mm",
    valor=27.9,
    unidad="mm",
    motivo="Umbral inferior de lluvia acumulada en 5 días para condición húmeda (AMC III) en estación de reposo (dormant, > 1.1 pulg).",
    fuente_referencia="USDA-SCS (1972) National Engineering Handbook, Section 4: Hydrology (NEH-4), Tabla 4.2 (pág. 4.12); editable por el usuario.",
)

SUPUESTO_AMC_CRECIMIENTO_SECO_MM = Supuesto(
    clave="amc_crecimiento_seco_mm",
    valor=35.6,
    unidad="mm",
    motivo="Umbral superior de lluvia acumulada en 5 días para condición seca (AMC I) en estación de crecimiento (growing, < 1.4 pulg).",
    fuente_referencia="USDA-SCS (1972) National Engineering Handbook, Section 4: Hydrology (NEH-4), Tabla 4.2 (pág. 4.12); editable por el usuario.",
)

SUPUESTO_AMC_CRECIMIENTO_HUMEDO_MM = Supuesto(
    clave="amc_crecimiento_humedo_mm",
    valor=53.3,
    unidad="mm",
    motivo="Umbral inferior de lluvia acumulada en 5 días para condición húmeda (AMC III) en estación de crecimiento (growing, > 2.1 pulg).",
    fuente_referencia="USDA-SCS (1972) National Engineering Handbook, Section 4: Hydrology (NEH-4), Tabla 4.2 (pág. 4.12); editable por el usuario.",
)

# --- Erosión Hídrica USLE / RUSLE ---
SUPUESTO_I30_RATIO_PRECIPITACION = Supuesto(
    clave="i30_ratio_precipitacion",
    valor=0.65,
    unidad="1/h",
    motivo="Relación empírica supuesta para estimar la intensidad máxima en 30 minutos (i30 mm/h) como 0.65 * P (acotada a máx 75 mm/h) cuando no se dispone de pluviograma o estación meteorológica.",
    fuente_referencia="Supuesto empírico declarado (la cita histórica a Lombardi Neto correlacionaba EI30 con índice de Fournier p^2/P, no i30 con P). Editable por el usuario.",
)

SUPUESTO_MATERIA_ORGANICA_PCT = Supuesto(
    clave="materia_organica_pct",
    valor=2.5,
    unidad="%",
    motivo="Contenido medio representativo de materia orgánica en horizonte superficial (0-30 cm) para suelos agrícolas pampeanos cuando no se dispone de análisis de laboratorio o SoilGrids soc.",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_I30_TOPE_MAX_MM_H = Supuesto(
    clave="i30_tope_max_mm_h",
    valor=75.0,
    unidad="mm/h",
    motivo="Tope superior para la intensidad máxima en 30 minutos (i30) estimada a partir de precipitación acumulada de tormenta.",
    fuente_referencia="Supuesto empírico conservador para clima templado/subhúmedo pampeano; editable por el usuario.",
)

SUPUESTO_USLE_ESTRUCTURA_CODIGO = Supuesto(
    clave="usle_estructura_codigo",
    valor=2,
    unidad="código [1 a 4]",
    motivo="Código de estructura del suelo para el nomograma de Wischmeier & Smith (1978, pág. 13): 1=muy fino granular, 2=fino granular, 3=mediano o grueso, 4=en bloques o masivo.",
    fuente_referencia="USDA Agriculture Handbook 537 (Wischmeier & Smith 1978, pág. 13); editable por el usuario.",
)

SUPUESTO_USLE_PERMEABILIDAD_CODIGO = Supuesto(
    clave="usle_permeabilidad_codigo",
    valor=3,
    unidad="código [1 a 6]",
    motivo="Código de permeabilidad del perfil para el nomograma de Wischmeier & Smith (1978, pág. 13): 1=rápida, 2=moderada a rápida, 3=moderada, 4=moderada a lenta, 5=lenta, 6=muy lenta.",
    fuente_referencia="USDA Agriculture Handbook 537 (Wischmeier & Smith 1978, pág. 13); editable por el usuario.",
)

SUPUESTO_CARCAVAS_UMBRAL_SPI = Supuesto(
    clave="carcavas_umbral_spi",
    valor=2.5,
    unidad="adimensional",
    motivo="Umbral de corte del Índice de Poder de Corriente (Stream Power Index, SPI) para identificar celdas con alta convergencia de flujo y energía erosiva.",
    fuente_referencia="Moore et al. (1991, Hydrological Processes 5:3–30); editable por el usuario.",
)

SUPUESTO_CARCAVAS_UMBRAL_PERDIDA_T_HA = Supuesto(
    clave="carcavas_umbral_perdida_t_ha",
    valor=1.5,
    unidad="t/ha",
    motivo="Pérdida de suelo local mínima en el evento necesaria para activar focos de desprendimiento y formación de cárcavas efímeras.",
    fuente_referencia="Supuesto empírico agronómico conservador; editable por el usuario.",
)

# Factores topográficos S y L (USLE / RUSLE)
SUPUESTO_USLE_SLOPE_THRESHOLD_PCT = Supuesto(
    clave="usle_slope_threshold_pct",
    valor=9.0,
    unidad="%",
    motivo="Umbral de gradiente de pendiente (9 % o 5,14°) para transicionar entre la formulación de McCool et al. (1987) para pendientes bajas y Moore & Burch (1986) para pendientes empinadas.",
    fuente_referencia="McCool et al. (1987, Trans. ASAE 30(5): 1387–1396) / Renard et al. (1997, USDA Agriculture Handbook No. 703, pág. 89, Ecuación 4-4); editable por el usuario.",
)

SUPUESTO_USLE_MCCOOL_COEF_A = Supuesto(
    clave="usle_mccool_coef_a",
    valor=10.8,
    unidad="adimensional",
    motivo="Coeficiente lineal multiplicativo de sin(beta) en la ecuación de factor de pendiente S para gradientes < 9 % según McCool et al. (1987).",
    fuente_referencia="McCool et al. (1987, Trans. ASAE 30(5): 1387–1396) / Renard et al. (1997, USDA AH-703, Ec. 4-4); editable por el usuario.",
)

SUPUESTO_USLE_MCCOOL_COEF_B = Supuesto(
    clave="usle_mccool_coef_b",
    valor=0.03,
    unidad="adimensional",
    motivo="Término independiente aditivo en la ecuación de factor de pendiente S para gradientes < 9 % según McCool et al. (1987), reflejando la erosión difusa e inter-surco por impacto de gota y flujo laminar en relieve casi plano.",
    fuente_referencia="McCool et al. (1987, Trans. ASAE 30(5): 1387–1396) / Renard et al. (1997, USDA AH-703, Ec. 4-4); editable por el usuario.",
)

SUPUESTO_USLE_MAX_SLOPE_LENGTH_M = Supuesto(
    clave="usle_max_slope_length_m",
    valor=180.0,
    unidad="m",
    motivo="Longitud máxima de ladera efectiva para el cálculo del factor LS de USLE/RUSLE en ausencia de terrazas, antes de que el escurrimiento concentrado forme flujo en cárcava.",
    fuente_referencia="Wischmeier & Smith (1978, USDA AH-537) / Renard et al. (1997, USDA AH-703, pág. 87); editable por el usuario.",
)

SUPUESTO_USLE_P_CONTOUR_DEFECTO = Supuesto(
    clave="usle_p_contour_defecto",
    valor=0.60,
    unidad="adimensional [0 a 1]",
    motivo="Factor P de cultivo en contorno por defecto cuando no se calcula en función de la pendiente.",
    fuente_referencia="USDA Agriculture Handbook 537 (Wischmeier & Smith 1978, pág. 35, Tabla 14).",
)

SUPUESTO_USLE_P_TERRAZAS = Supuesto(
    clave="usle_p_terrazas",
    valor=0.50,
    unidad="adimensional [0 a 1]",
    motivo="Factor P reductor por terrazas de absorción o de gradiente con desagüe protegido.",
    fuente_referencia="USDA Agriculture Handbook 537 (Wischmeier & Smith 1978, pág. 39, Tabla 15; orden de magnitud estimado).",
)

# Factores C de cobertura y manejo (orden de magnitud estimado a partir de USDA AH 537 Tabla 5; editable):
SUPUESTOS_USLE_C_FACTOR: dict[str, Supuesto] = {
    "soja_maiz_sd_buena": Supuesto(
        clave="usle_c_soja_maiz_sd_buena",
        valor=0.09,
        unidad="adimensional [0 a 1]",
        motivo="Siembra directa continua con más de 30% de cobertura de rastrojo en superficie.",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978); no es un valor de tabla directa ya que AH 537 define C por etapa fenológica. Cita regional: Behrends Kraemer et al. (2018), Cienc. Suelo 36(1): 124 (San Pedro).",
    ),
    "soja_maiz_convencional": Supuesto(
        clave="usle_c_soja_maiz_convencional",
        valor=0.34,
        unidad="adimensional [0 a 1]",
        motivo="Labranza convencional o reducida con escasa cobertura residual (<15%).",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978, pág. 21); no es un valor de tabla directa. Cita regional: Behrends Kraemer et al. (2018), Cienc. Suelo 36(1): 124.",
    ),
    "trigo_cereal_invierno_sd": Supuesto(
        clave="usle_c_trigo_cereal_invierno_sd",
        valor=0.06,
        unidad="adimensional [0 a 1]",
        motivo="Cereal de grano fino en siembra directa con alta densidad de tallos y rápida cobertura de canopeo.",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978, pág. 23); no es un valor de tabla directa.",
    ),
    "cultivo_cobertura_vicia_centeno": Supuesto(
        clave="usle_c_cultivo_cobertura_vicia_centeno",
        valor=0.03,
        unidad="adimensional [0 a 1]",
        motivo="Cultivo de servicios multiespecie (gramínea + leguminosa) con canopeo denso cerrado (>80% cobertura).",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5-C (Wischmeier & Smith 1978); no es un valor de tabla directa.",
    ),
    "pastura_pradera_buena": Supuesto(
        clave="usle_c_pastura_pradera_buena",
        valor=0.015,
        unidad="adimensional [0 a 1]",
        motivo="Pastura perenne bien manejada con cobertura vegetal continua (>90%).",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5-C (Wischmeier & Smith 1978); Cita regional: Behrends Kraemer et al. (2018), Cienc. Suelo 36(1): 124 miden C=0.07 ganadero.",
    ),
    "pastura_sobrepastoreada": Supuesto(
        clave="usle_c_pastura_sobrepastoreada",
        valor=0.18,
        unidad="adimensional [0 a 1]",
        motivo="Pastura degradada o con sobrepastoreo y parches de suelo desnudo.",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978); no es un valor de tabla directa.",
    ),
    "barbecho_con_rastrojo": Supuesto(
        clave="usle_c_barbecho_con_rastrojo",
        valor=0.14,
        unidad="adimensional [0 a 1]",
        motivo="Barbecho químico con rastrojo intacto del cultivo anterior.",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978); no es un valor de tabla directa.",
    ),
    "barbecho_suelo_desnudo": Supuesto(
        clave="usle_c_barbecho_suelo_desnudo",
        valor=0.55,
        unidad="adimensional [0 a 1]",
        motivo="Suelo laboreado o pulverizado sin cobertura protectora ni rugosidad residual.",
        fuente_referencia="Orden de magnitud estimado a partir de USDA AH 537 Tabla 5 (Wischmeier & Smith 1978, pág. 20); no es un valor de tabla directa.",
    ),
}

# --- Límites de Seguridad y Procesamiento ---
SUPUESTO_SUPERFICIE_MAXIMA_LOTE_HA = Supuesto(
    clave="superficie_maxima_lote_ha",
    valor=2000.0,
    unidad="ha",
    motivo="Límite máximo de superficie por lote (2.000 ha) para prevenir desbordes de memoria y tiempo de procesamiento. Configurable mediante ROTATERRA_MAX_FIELD_AREA_HA.",
    fuente_referencia="Criterio de robustez de API (auditoría 21/11/2026, punto 9)",
)

SUPUESTO_LIMITE_DESCOMPRIMIDO_ZIP_MB = Supuesto(
    clave="limite_descomprimido_zip_mb",
    valor=50.0,
    unidad="MB",
    motivo="Límite máximo de tamaño descomprimido (50 MB) para archivos ZIP/KMZ para prevenir ataques de descompresión (zip bombs). Configurable mediante ROTATERRA_MAX_UNCOMPRESSED_ZIP_MB.",
    fuente_referencia="Criterio de seguridad de API (auditoría 21/11/2026, punto 9)",
)

# --- Umbral de Encharcamiento Hidrodinámico 2D y Visualización 3D (Spec 013) ---
UMBRAL_ENCHARCAMIENTO_MOTOR_M = Supuesto(
    clave="umbral_encharcamiento_motor_m",
    valor=0.05,
    unidad="m",
    motivo="Umbral hidrológico mínimo de lámina de agua acumulada (5 cm) para considerar que una celda está encharcada / anegada en el solver 2D y la zonificación agronómica.",
    fuente_referencia="Modelo hidrodinámico 2D RotaTerra (shallow_water_2d.py / zonation.py)",
    editable=True,
)

# --- Red de Estaciones Meteorológicas de San Luis (REM) (Issue #23) ---
SUPUESTO_REM_DISTANCIA_MAX_KM = Supuesto(
    clave="rem_distancia_max_km",
    valor=30.0,
    unidad="km",
    motivo="Distancia máxima geodésica entre el centroide del lote y una estación de la Red de Estaciones Meteorológicas (REM) de San Luis para utilizar su precipitación acumulada de los 5 días previos en la determinación de la condición de humedad antecedente (AMC) en lugar de la estimación satelital/reanálisis regional (~55 km).",
    fuente_referencia="Decisión metodológica, Issue #23",
    editable=True,
)

# --- Relieve Base y Calibración Geodésica con Mojones IGN (Spec 014) ---
SUPUESTO_DEM_RADIO_BUSQUEDA_IGN_R1_KM = Supuesto(
    clave="dem_radio_busqueda_ign_r1_km",
    valor=25.0,
    unidad="km",
    motivo="Radio de búsqueda inicial de mojones de nivelación geométrica IGN alrededor del centroide del lote para calibración local de sesgo vertical.",
    fuente_referencia="Criterio geodésico zonal (Spec 014); editable por el usuario.",
    editable=True,
)

SUPUESTO_DEM_RADIO_BUSQUEDA_IGN_R2_KM = Supuesto(
    clave="dem_radio_busqueda_ign_r2_km",
    valor=50.0,
    unidad="km",
    motivo="Radio de búsqueda extendido de mojones de nivelación IGN si en R1 se encuentran menos del mínimo de mojones requeridos.",
    fuente_referencia="Criterio geodésico zonal (Spec 014); editable por el usuario.",
    editable=True,
)

SUPUESTO_DEM_MIN_MOJONES_IGN = Supuesto(
    clave="dem_min_mojones_ign",
    valor=3,
    unidad="mojones",
    motivo="Cantidad mínima de mojones de nivelación IGN dentro del radio de búsqueda para habilitar la estimación de sesgo local y calibración.",
    fuente_referencia="Criterio estadístico robusto de muestra mínima (Spec 014); editable por el usuario.",
    editable=True,
)

SUPUESTO_DEM_DIFERENCIA_DATUM_VERTICAL_M = Supuesto(
    clave="dem_diferencia_datum_vertical_m",
    valor=None,
    unidad="m",
    motivo="Diferencia teórica entre el cero oficial de nivelación nacional del Sistema de Alturas Nacional (IGN) y el geoide EGM2008. Al no disponerse de un modelo geoidal oficial milimétrico unificado de transformación en la región, no se fija un valor numérico a priori y la discrepancia se absorbe empíricamente en la mediana de residuos de calibración con mojones locales.",
    fuente_referencia="Supuesto metodológico (Spec 014 / docs/metodologia.md); no inventar cifra sin modelo de transformación oficial.",
    editable=False,
)

SUPUESTO_DEM_DISCREPANCIA_UMBRAL_M = Supuesto(
    clave="dem_discrepancia_umbral_m",
    valor=2.5,
    unidad="m",
    motivo="Umbral de discrepancia vertical absoluta entre GEM-15 DTM y Copernicus GLO-30 (|GEM − COP|) a partir del cual una celda se etiqueta como 'relieve incierto' en la capa de calidad dem_fuente. Diferencias superiores suelen indicar vegetación arbórea densa (contraste DSM vs DTM), discontinuidades de correlación o subsidencia local.",
    fuente_referencia="Decisión metodológica Spec 014 (Fusión Copernicus GLO-30 + GEM-15 DTM); Claude 22/11/2026 en Issue #73.",
    editable=True,
)

SUPUESTO_DEM_DATUM_COMUN_VERTICAL = Supuesto(
    clave="dem_datum_comun_vertical",
    valor="EGM2008",
    unidad="código",
    motivo="Datum vertical geoidal de referencia común para contrastar modelos de elevación satelitales (Copernicus GLO-30 nativo en EGM2008; GEM-15 y NASADEM nativos en EGM96, convertidos explícitamente vía grillas de data/geoid/ en D-004). En GEM-15 el sesgo absoluto es regionalmente variable (−4,8 a +1,9 m según ficha Earth Engine; mediana +3,52 m en San Luis según D-001).",
    fuente_referencia="docs/registro-decisiones.md D-001 y D-004; Spec 014 §3.1-§3.2",
    editable=False,
)

SUPUESTO_DEM_DATUM_DIFERENCIA_DESPRECIABLE = Supuesto(
    clave="dem_datum_diferencia_despreciable",
    valor=True,
    unidad="booleano",
    motivo="Supuesto acotado exclusivamente al contraste local con mojones IGN en el Sistema de Alturas Nacional (IGN), donde la diferencia residual se absorbe en la mediana de residuos (D-003 contradicción abierta). Para validación satelital ICESat-2 vs DEMs (D-004) NO se omite el geoide: se convierten explícitamente EGM2008 y EGM96.",
    fuente_referencia="docs/registro-decisiones.md D-003 y D-004; Spec 014",
    editable=True,
)

SUPUESTO_DEM_EXCLUIR_RED_TOPOGRAFICA = Supuesto(
    clave="dem_excluir_red_topografica",
    valor=True,
    unidad="boolean",
    motivo="Exclusión estricta de los mojones de la red de nivelación topográfica secundaria del IGN para calibración y validación altimétrica debido a su elevada dispersión (NMAD > 3,5 m) y cotas dudosas documentadas.",
    fuente_referencia="Spec 014 §1.2 / Auditoría de relieve (Paso 4)",
    editable=False,
)

SUPUESTO_DEM_RASTER_REFERENCIA_PATH = Supuesto(
    clave="dem_raster_referencia_path",
    valor="data/reference/mde_ign_5m_villa_mercedes_2014.tif",
    unidad="ruta",
    motivo="Ruta configurada para el MDE aerofotogramétrico de 5 m del IGN (Villa Mercedes 2014) como estándar raster de referencia para validación espacial de alta resolución.",
    fuente_referencia="Auditoría de relieve (Paso 4) / Solicitud oficial IGN",
    editable=True,
)

# --- ICESat-2 ATL08 y Conversión Geodésica de Datum Vertical (Issue #20 / Spec 012 / Refs #125) ---
SUPUESTO_ATL08_MAX_INCERTIDUMBRE_TERRENO_M = Supuesto(
    clave="atl08_max_incertidumbre_terreno_m",
    valor=15.0,
    unidad="m",
    motivo="Umbral máximo de incertidumbre estimada de la altura del terreno (h_te_uncertainty) para descartar segmentos fotónicos degradados por dispersión atmosférica o baja densidad de retornos.",
    fuente_referencia="ICESat-2 ATL08 ATBD (Neuenschwander et al.; sección y ecuación sin verificar); umbral calibrable.",
    editable=True,
)

SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M = Supuesto(
    clave="atl08_max_canopy_suelo_desnudo_m",
    valor=0.5,
    unidad="m",
    motivo="Altura de canopeo percentil 98 (h_canopy) máxima para clasificar un segmento como suelo desnudo o pastura rasa. Segmentos con h_canopy > 0.5 m se clasifican como vegetación/canopeo para evaluar el sesgo de penetración de DSMs.",
    fuente_referencia="ICESat-2 ATL08 ATBD (Neuenschwander et al.; sección sin verificar); umbral calibrable.",
    editable=True,
)

SUPUESTO_ATL08_BUFFER_LOTE_M = Supuesto(
    clave="atl08_buffer_lote_m",
    valor=1000.0,
    unidad="m",
    motivo="Franja de búsqueda de segmentos ATL08 alrededor del polígono del lote (lote ± 1 km) para validación altimétrica local.",
    fuente_referencia="Decisión de diseño Issue #20 (Claude / Hernán 29/11/2026).",
    editable=True,
)

SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE = Supuesto(
    clave="atl08_min_segmentos_lote",
    valor=10,
    unidad="segmentos",
    motivo="Cantidad mínima de segmentos ATL08 en la vecindad del lote para otorgar calidad confiable a la validación altimétrica. Con menos de 10 segmentos se etiqueta como calidad 'dudosa'.",
    fuente_referencia="Decisión de diseño Issue #20 (Claude / Hernán 29/11/2026).",
    editable=False,
)

SUPUESTO_ATL08_MAX_SEGMENTOS_VALIDACION = Supuesto(
    clave="atl08_max_segmentos_validacion",
    valor=200000,
    unidad="segmentos",
    motivo="Tope operativo por defecto de segmentos ATL08 para validación regional mediante muestreo aleatorio estratificado por zona geomorfológica.",
    fuente_referencia="Decisión operativa Issue #20 (30/11/2026); calibrable vía --max-segmentos.",
    editable=True,
)

SUPUESTO_ATL08_SEMILLA_MUESTREO = Supuesto(
    clave="atl08_semilla_muestreo",
    valor=42,
    unidad="adimensional",
    motivo="Semilla fija reproducible para el muestreo aleatorio estratificado por zona cuando se supera el tope de segmentos.",
    fuente_referencia="Decisión operativa Issue #20 (30/11/2026).",
    editable=True,
)

SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M = Supuesto(
    clave="relieve_lomas_medanosas_max_m",
    valor=1.5,
    unidad="m",
    motivo="Altura relativa máxima de las lomas medanosas eólicas típicas en la planicie medanosa del sur y centro de San Luis. Sirve como referencia morfológica de contraste frente al RMSE del sensor.",
    fuente_referencia="SEGEMAR Boletín 348, Hoja Geológica 3366-IV Villa Mercedes (Costa et al. 2005, pág. 74).",
    editable=False,
)

SUPUESTO_FUSION_PASO_BAJO_RADIO_M = Supuesto(
    clave="fusion_paso_bajo_radio_m",
    valor=150.0,
    unidad="m",
    motivo="Radio gaussiano del filtro paso bajo para separar tendencia regional de Copernicus y detalle local de GEM-15 en el experimento de fusión (Refs #20).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ICESAT2_GRILLA_GEOIDE_DIR = Supuesto(
    clave="icesat2_grilla_geoide_dir",
    valor="data/geoid",
    unidad="ruta",
    motivo="Directorio con recortes geoidales binarios .gtx en el repositorio para conversiones geodésicas reales elipsoide-geoide 100% offline.",
    fuente_referencia="Requerimiento geodésico Issue #20 (conversión elipsoide a geoide obligatoria).",
    editable=True,
)


# --- Suavizado de Relieve y Pendiente Filtrada para Hidrología (Spec 014 / Auditoría Relieve) ---
SUPUESTO_SLOPE_SMOOTHING_WHITEBOX_FILTER = Supuesto(
    clave="slope_smoothing_whitebox_filter",
    valor=15,
    unidad="celdas",
    motivo="Tamaño de la ventana de vecindad del filtro con preservación de bordes (Feature-Preserving Smoothing) de WhiteboxTools para eliminar ruido instrumental vertical en áreas llanas sin degradar quiebres de pendiente.",
    fuente_referencia="Spec 014 §5.3 (Sun et al. 2007; Lindsay 2016); calibrable.",
    editable=True,
)

SUPUESTO_SLOPE_SMOOTHING_WHITEBOX_NORM_DIFF = Supuesto(
    clave="slope_smoothing_whitebox_norm_diff",
    valor=30.0,
    unidad="grados",
    motivo="Diferencia máxima angular entre vectores normales en Feature-Preserving Smoothing para tratar ondulaciones como micro-rugosidad de ruido en vez de escarpes topográficos.",
    fuente_referencia="Spec 014 §5.3 / Sun et al. 2007; calibrable.",
    editable=True,
)

SUPUESTO_SLOPE_SMOOTHING_WHITEBOX_ITER = Supuesto(
    clave="slope_smoothing_whitebox_iter",
    valor=5,
    unidad="iteraciones",
    motivo="Número de iteraciones de actualización de cota en Feature-Preserving Smoothing.",
    fuente_referencia="Spec 014 §5.3; calibrable.",
    editable=True,
)

SUPUESTO_SLOPE_SMOOTHING_WHITEBOX_MAX_DIFF_M = Supuesto(
    clave="slope_smoothing_whitebox_max_diff_m",
    valor=3.0,
    unidad="m",
    motivo="Desplazamiento vertical absoluto máximo permitido por celda durante el filtrado FPS de WhiteboxTools para no alterar la cota regional.",
    fuente_referencia="Spec 014 §5.3; calibrable.",
    editable=True,
)

SUPUESTO_SLOPE_SMOOTHING_FALLBACK_WINDOW = Supuesto(
    clave="slope_smoothing_fallback_window",
    valor=7,
    unidad="celdas",
    motivo="Tamaño de ventana móvil WxW para el ajuste local de plano por mínimos cuadrados cuando WhiteboxTools no está disponible. Calibrado empíricamente en plano inclinado con ruido instrumental gaussiano (sigma = 1 m): una ventana de 7x7 celdas (210x210 m a resolución de 30 m) promedia 49 celdas y reduce la varianza del ruido en un factor 1/sqrt(49) = 1/7 (~0.14 m), recuperando la pendiente real de llanura (0.4% ± 0.15%) donde ventanas menores de 3x3 o 5x5 aún sobreestiman por ruido en los bordes.",
    fuente_referencia="Auditoría de relieve (Paso 2) / Spec 014 §5.3; calibrable.",
    editable=True,
)

SUPUESTO_PLANE_FIT_R2_MINIMO = Supuesto(
    clave="plane_fit_r2_minimo",
    valor=0.70,
    unidad="adimensional",
    motivo="Coeficiente de determinación R² mínimo del plano ajustado por mínimos cuadrados para considerar representativa la pendiente macroscópica del lote. Con R² inferior, el relieve es complejo multiescurrimiento.",
    fuente_referencia="Spec 014 §5.2",
    editable=True,
)

# --- Factor de conversión LE90 a NMAD bajo distribución normal ---
SUPUESTO_LE90_A_NMAD_FACTOR = Supuesto(
    clave="le90_a_nmad_factor",
    valor=1.645,
    unidad="adimensional",
    motivo="Factor de conversión de error lineal al 90 % de confianza (LE90) a desviación estándar robusta o NMAD bajo el supuesto declarado de distribución normal de errores verticales (z_0.95 = 1.645, donde LE90 = 1.645 * sigma = 1.645 * NMAD).",
    fuente_referencia="z₀,₉₅ = 1,645 bajo error normal (supuesto declarado)",
    editable=True,
)

# --- Acondicionamiento Hidrológico y Umbrales de Depresión según Error del DEM (Paso 3 / SDD §6.2) ---
SUPUESTO_DEPRESION_MAX_FILL_DEPTH_M = Supuesto(
    clave="depresion_max_fill_depth_m",
    valor=0.35,
    unidad="m",
    motivo="Profundidad máxima de depresión para considerarla espuria y rellenarla automáticamente en modo fill_small.",
    fuente_referencia="supuesto, calibrable",
    editable=True,
)

SUPUESTO_DEPRESION_MAX_FILL_AREA_M2 = Supuesto(
    clave="depresion_max_fill_area_m2",
    valor=4500.0,
    unidad="m²",
    motivo="Área superficial máxima de depresión (0,45 ha) para considerarla espuria y susceptible de relleno automático en modo fill_small.",
    fuente_referencia="supuesto, calibrable",
    editable=True,
)

SUPUESTO_PRIORITY_FLOOD_EPS_M = Supuesto(
    clave="priority_flood_eps_m",
    valor=1e-4,
    unidad="m",
    motivo="Incremento mínimo de pendiente (ε) entre celdas sucesivas en Priority-Flood (Barnes et al., 2014) para garantizar dirección de flujo en planos rellenos (#169).",
    fuente_referencia="Barnes, Lehman & Mulla (2014) / supuesto calibrable",
    editable=True,
)

SUPUESTO_BREACH_MAX_DEPTH_M = Supuesto(
    clave="breach_max_depth_m",
    valor=0.8,
    unidad="m",
    motivo="Profundidad máxima de canal excavado por apertura de brechas de menor costo (algoritmo de Lindsay 2016, Hydrol. Process. 30(6): 846–857, DOI 10.1002/hyp.10648) para conectar depresiones a través de terraplenes o albardones artificiales sin distorsionar el relieve natural.",
    fuente_referencia="supuesto, calibrable",
    editable=True,
)

SUPUESTO_BREACH_MAX_DIST_CELLS = Supuesto(
    clave="breach_max_dist_cells",
    valor=50,
    unidad="celdas",
    motivo="Distancia máxima en celdas (1500 m a 30 m de resolución) para abrir brechas topográficas a lo largo de un camino de menor costo (algoritmo de Lindsay 2016).",
    fuente_referencia="supuesto, calibrable",
    editable=True,
)

SUPUESTO_DEPRESION_MIN_DEPTH_M = Supuesto(
    clave="depresion_min_depth_m",
    valor=0.05,
    unidad="m",
    motivo="Diferencia de cota mínima (5 cm) entre la superficie rellenada y el DEM original para detectar una micro-depresión conexa.",
    fuente_referencia="supuesto, calibrable",
    editable=True,
)

SUPUESTO_DEPRESION_ACCURACY_NMAD_M = Supuesto(
    clave="depresion_accuracy_nmad_m",
    valor=1.15,
    unidad="m",
    motivo="Referencia aparte de Spec 014 (contraste con puntos fijos IGN, n=76, ver D-003 contradicción abierta). El umbral activo por zona deriva de σ_zona ICESat-2.",
    fuente_referencia="Spec 014 (contraste con puntos fijos IGN, n=76, ver D-003 contradicción abierta)",
    editable=True,
)

# --- Error vertical por zona (σ_NMAD) y umbral de depresión D-003 / D-012 (Issue #20, #101) ---
_D003_FUENTE = "docs/registro-decisiones.md D-003 y D-005; validación ICESat-2 ATL08 v7 vs Copernicus GLO-30 2019–2025 (corrida 46534757239), issue #20"
_D012_FUENTE = "D-012, corrida 48123103059, zona por pendiente regional D-010"

SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M = Supuesto(
    clave="dem_sigma_nmad_llanura_m",
    valor=0.34,
    unidad="m",
    motivo="Dispersión vertical σ_NMAD de Copernicus GLO-30 en llanura medanosa (N=131.408; D-012, corrida 48123103059, zona por pendiente regional D-010; entrada para umbral D-003/D-012 y Monte Carlo #101).",
    fuente_referencia=_D012_FUENTE,
    editable=True,
)

SUPUESTO_DEM_SIGMA_NMAD_PIEDEMONTE_M = Supuesto(
    clave="dem_sigma_nmad_piedemonte_m",
    valor=0.42,
    unidad="m",
    motivo="Dispersión vertical σ_NMAD de Copernicus GLO-30 en piedemonte (N=56.898; D-012, corrida 48123103059, zona por pendiente regional D-010; entrada para umbral D-003/D-012 y Monte Carlo #101).",
    fuente_referencia=_D012_FUENTE,
    editable=True,
)

SUPUESTO_DEM_SIGMA_NMAD_SIERRA_M = Supuesto(
    clave="dem_sigma_nmad_sierra_m",
    valor=0.98,
    unidad="m",
    motivo="Dispersión vertical σ_NMAD de la variante C (fusión Copernicus paso bajo + detalle GEM-15) en sierra (N=10.831; D-012, corrida 48123103059, zona por pendiente regional D-010).",
    fuente_referencia=_D012_FUENTE,
    editable=True,
)

SUPUESTO_GEM15_SESGO_REGIONAL_SAN_LUIS_M = Supuesto(
    clave="gem15_sesgo_regional_san_luis_m",
    valor=3.10,
    unidad="m",
    motivo="Sesgo mediana regional de Google GEM-15 DTM respecto a ICESat-2 ATL08 en San Luis con el que se validó la variante C (D-009, corrida 46772783521).",
    fuente_referencia="Issue #20, corrida 46772783521 (D-009)",
    editable=True,
)

SUPUESTO_FUSION_MARGEN_MINIMO_M = Supuesto(
    clave="fusion_margen_minimo_m",
    valor=3000.0,
    unidad="m",
    motivo="Margen mínimo de descarga alrededor del lote para aplicar el filtro paso bajo de 150 m en la fusión Copernicus + GEM-15 sin efectos de borde (#176).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_DEPRESION_K_CONFIANZA = Supuesto(
    clave="depresion_k_confianza",
    valor=1.645,
    unidad="adimensional",
    motivo="Factor de confianza unilateral al 95 % para umbral de profundidad real (umbral = k_confianza × √2 × σ_zona).",
    fuente_referencia=_D003_FUENTE,
    editable=True,
)


def get_depression_threshold_for_zone(zone: str | None = None) -> dict[str, object]:
    """Calcula σ_NMAD y umbral de profundidad D-003/D-012 para la zona geomorfológica dada.

    Si la zona no se puede determinar, usa el valor más conservador (sierra: 0,98 m -> 2,28 m)
    y lo informa explícitamente en `zona_indeterminada` y `nota`.
    """
    import math

    k = float(SUPUESTO_DEPRESION_K_CONFIANZA.valor)
    z_norm = str(zone).strip().lower() if zone else ""
    if z_norm == "llanura_medanosa":
        sigma = float(SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M.valor)
        indeterminada = False
        nota = None
    elif z_norm == "piedemonte":
        sigma = float(SUPUESTO_DEM_SIGMA_NMAD_PIEDEMONTE_M.valor)
        indeterminada = False
        nota = None
    elif z_norm == "sierra":
        sigma = float(SUPUESTO_DEM_SIGMA_NMAD_SIERRA_M.valor)
        indeterminada = False
        nota = _D012_FUENTE
    else:
        sigma = float(SUPUESTO_DEM_SIGMA_NMAD_SIERRA_M.valor)
        z_norm = "indeterminada"
        indeterminada = True
        nota = "Zona geomorfológica indeterminada: se aplica el umbral más conservador (D-003/D-012)."

    umbral = round(k * math.sqrt(2.0) * sigma, 2)
    return {
        "zona": z_norm,
        "zona_indeterminada": indeterminada,
        "sigma_nmad_m": sigma,
        "k_confianza": k,
        "umbral_profundidad_m": umbral,
        "nota": nota,
    }


def is_bajo_cell_mask(
    sink_depth_m,
    depression_threshold_m: float | None = None,
    max_water_depth_m=None,
    ponding_threshold_m: float | None = None,
):
    """Definición unificada de 'bajo' (#47): depresión >= umbral D-003/D-005 o lámina >= umbral de encharcamiento."""
    import numpy as np

    eff_dep_thr = (
        float(depression_threshold_m)
        if depression_threshold_m is not None
        else float(get_depression_threshold_for_zone(None)["umbral_profundidad_m"])
    )
    eff_pond_thr = (
        float(ponding_threshold_m)
        if ponding_threshold_m is not None
        else float(UMBRAL_ENCHARCAMIENTO_MOTOR_M.valor)
    )
    sink = np.asarray(sink_depth_m, dtype=float)
    bajo = np.isfinite(sink) & (sink >= eff_dep_thr)
    if max_water_depth_m is not None:
        water = np.asarray(max_water_depth_m, dtype=float)
        bajo = bajo | (np.isfinite(water) & (water >= eff_pond_thr))
    return bajo

# --- Delimitación de Cuenca Adaptativa (Spec 032 §8 / Issue #114) ---
SUPUESTO_CUENCA_MARGEN_INICIAL_KM = Supuesto(
    clave="cuenca_margen_inicial_km",
    valor=3.0,
    unidad="km",
    motivo="Margen inicial de recorte para análisis de cuenca vertiente de aporte al lote.",
    fuente_referencia="Spec 032 §8; supuesto calibrable",
    editable=True,
)

SUPUESTO_CUENCA_MARGEN_EXPANSION_KM = Supuesto(
    clave="cuenca_margen_expansion_km",
    valor=5.0,
    unidad="km",
    motivo="Margen intermedio de expansión adaptativa si la cuenca vertiente toca el borde del recorte inicial.",
    fuente_referencia="Spec 032 §8; supuesto calibrable",
    editable=True,
)

SUPUESTO_CUENCA_MARGEN_MAXIMO_KM = Supuesto(
    clave="cuenca_margen_maximo_km",
    valor=10.0,
    unidad="km",
    motivo="Límite máximo admisible de expansión de cuenca vertiente (10 km) para ráster de 30 m sin agotar memoria.",
    fuente_referencia="Spec 032 §8; supuesto calibrable",
    editable=True,
)

SUPUESTO_CUENCA_TRUNCADA_PENALIZACION_CONFIANZA = Supuesto(
    clave="cuenca_truncada_penalizacion_confianza",
    valor=0.15,
    unidad="adimensional",
    motivo="Descuento en el indicador de confianza hidrológica cuando la cuenca vertiente excede los 10 km y queda truncada.",
    fuente_referencia="Spec 032 §2.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CUENCA_DOWNSTREAM_BUFFER_M = Supuesto(
    clave="cuenca_downstream_buffer_m",
    valor=500.0,
    unidad="m",
    motivo="Longitud de franja aguas abajo del lote trazada sobre la red de flujo para permitir la salida libre del agua en el motor 2D.",
    fuente_referencia="Spec 032 §2.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CUENCA_DILATACION_CELDAS = Supuesto(
    clave="cuenca_dilatacion_celdas",
    valor=2,
    unidad="celdas",
    motivo="Número de celdas de dilatación morfológica del dominio activo para cubrir márgenes de ribera y transferencias laterales.",
    fuente_referencia="Spec 032 §2.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CAUCE_AREA_APORTE_MIN_HA = Supuesto(
    clave="cauce_area_aporte_min_ha",
    valor=50.0,
    unidad="ha",
    motivo="Área de aporte acumulada mínima aguas arriba para clasificar una vía de escurrimiento concentrado / cauce principal.",
    fuente_referencia="Spec 032 §3.1 y §8; supuesto calibrable",
    editable=True,
)

SUPUESTO_CAUCE_RADIO_PROXIMIDAD_M = Supuesto(
    clave="cauce_radio_proximidad_m",
    valor=60.0,
    unidad="m",
    motivo="Distancia máxima respecto al perímetro del lote (2 celdas de 30 m) para activar la bandera de lote en vía de escurrimiento.",
    fuente_referencia="Spec 032 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_ALCANTARILLA_ANCHO_MAX_CELDAS = Supuesto(
    clave="alcantarilla_ancho_max_celdas",
    valor=2,
    unidad="celdas",
    motivo="Ancho máximo de apertura focalizada de alcantarilla sobre un terraplén o camino rural (≤ 2 celdas de 30 m), preservando el albardón lateral.",
    fuente_referencia="Spec 032 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_CAMINO_ALTURA_TERRAPLEN_M = Supuesto(
    clave="camino_altura_terraplen_m",
    valor=0.5,
    unidad="m",
    motivo="Sobreelevación por defecto de terraplén vial o bordo rural cuando no se cuenta con cota de coronamiento medida.",
    fuente_referencia="Spec 032 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_PIPING_TENSION_CORTE_CRITICA_N_M2 = Supuesto(
    clave="piping_tension_corte_critica_n_m2",
    valor=15.0,
    unidad="N/m2",
    motivo="Umbral orientativo de tensión de corte hidráulica crítica en cauces sobre sedimentos loéssicos para alertar susceptibilidad a tubificación (piping) y formación de ríos nuevos.",
    fuente_referencia="Supuesto metodológico calibrable (Spec 032 §6.1 y §8); Contreras et al. 2013 no fija este valor.",
    editable=True,
)

SUPUESTO_PIPING_PROFUNDIDAD_NAPA_MAX_M = Supuesto(
    clave="piping_profundidad_napa_max_m",
    valor=1.5,
    unidad="m",
    motivo="Profundidad máxima de napa freática respecto a la superficie del suelo que incrementa la susceptibilidad a tubificación (piping) en loess (vinculada a Issue #40).",
    fuente_referencia="Spec 032 §6.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_PIPING_PENDIENTE_LOESS_MIN_PCT = Supuesto(
    clave="piping_pendiente_loess_min_pct",
    valor=1.5,
    unidad="porcentaje",
    motivo="Pendiente media mínima del lote para considerar transición a piedemonte loéssico en la evaluación de susceptibilidad a ríos nuevos.",
    fuente_referencia="Supuesto metodológico calibrable",
    editable=True,
)

# --- Escalera Precalculada de Lluvia y Curva de Anegamiento (Spec 031 / Issue #113) ---
SUPUESTO_ESCALERA_LLUVIA_MIN_MM = Supuesto(
    clave="escalera_lluvia_min_mm",
    valor=10,
    unidad="mm",
    motivo="Lámina mínima de precipitación simulada en la escalera precalculada de respuesta hidrológica.",
    fuente_referencia="Spec 031 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_LLUVIA_MAX_MM = Supuesto(
    clave="escalera_lluvia_max_mm",
    valor=150,
    unidad="mm",
    motivo="Lámina máxima de precipitación simulada en la escalera precalculada de respuesta hidrológica.",
    fuente_referencia="Spec 031 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_LLUVIA_PASO_DEFAULT_MM = Supuesto(
    clave="escalera_lluvia_paso_default_mm",
    valor=10,
    unidad="mm",
    motivo="Paso estándar entre peldaños de lluvia para la escalera (15 peldaños de 10 a 150 mm).",
    fuente_referencia="Spec 031 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_LLUVIA_PASO_DEGRADADO_MM = Supuesto(
    clave="escalera_lluvia_paso_degradado_mm",
    valor=20,
    unidad="mm",
    motivo="Paso degradado de la escalera (8 peldaños) si la proyección de cómputo supera el presupuesto máximo.",
    fuente_referencia="Spec 031 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_MAX_TIEMPO_COMPUTO_S = Supuesto(
    clave="escalera_max_tiempo_computo_s",
    valor=60.0,
    unidad="s",
    motivo="Límite máximo admisible de tiempo de CPU para resolver la escalera de simulaciones en segundo plano.",
    fuente_referencia="Spec 031 §5; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_RATIO_SENSIBILIDAD_CODO = Supuesto(
    clave="escalera_ratio_sensibilidad_codo",
    valor=0.15,
    unidad="adimensional",
    motivo="Fracción del gradiente marginal máximo (dHa/dP) por debajo de la cual se considera alcanzada la saturación de cubetas del lote.",
    fuente_referencia="Spec 031 §3.2; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_MIN_SUPERFICIE_ANEGADA_HA = Supuesto(
    clave="escalera_min_superficie_anegada_ha",
    valor=0.05,
    unidad="ha",
    motivo="Superficie anegada mínima en el lote para justificar la identificación de un codo o umbral crítico de anegamiento.",
    fuente_referencia="Spec 031 §3.2; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_AMC_DEFECTO = Supuesto(
    clave="escalera_amc_defecto",
    valor="medium",
    unidad="código",
    motivo="Condición de humedad antecedente II (media) por defecto en la escalera precalculada cuando no se especifica un escenario previo.",
    fuente_referencia="USDA-NRCS NEH-4 Tabla 4.2; supuesto calibrable",
    editable=True,
)

SUPUESTO_ESCALERA_COBERTURA_DEFECTO = Supuesto(
    clave="escalera_cobertura_defecto",
    valor="soja_maiz_sd_buena",
    unidad="código",
    motivo="Rotación agrícola típica de soja/maíz en siembra directa con buena cobertura como supuesto inicial de escurrimiento para la escalera.",
    fuente_referencia="Spec 031 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_LAMBDA_RATIO = Supuesto(
    clave="cn_lambda_ratio",
    valor=0.2,
    unidad="adimensional",
    motivo="Relación de abstracción inicial clásica (Ia = lambda * S = 0,2 S) según USDA-SCS NEH-4 para el modelo de Curva de Número.",
    fuente_referencia="USDA-SCS (1972) NEH-4 Sección 4; calibrable.",
    editable=True,
)

SUPUESTO_CN_LAMBDA_REDUCIDA = Supuesto(
    clave="cn_lambda_reducida",
    valor=0.05,
    unidad="adimensional",
    motivo="Relación de abstracción inicial reducida (Ia = 0,05 S) para banda de incertidumbre D-008.",
    fuente_referencia="Hawkins et al. (2002), ec. 9; docs/registro-decisiones.md D-008.",
    editable=True,
)

SUPUESTO_HAWKINS_COEF_A = Supuesto(
    clave="hawkins_coef_a",
    valor=1.879,
    unidad="adimensional",
    motivo="Coeficiente de conversión de CN_0,20 a CN_0,05 en Hawkins et al. (2002), ec. 9.",
    fuente_referencia="Hawkins et al. (2002), ec. 9; docs/registro-decisiones.md D-008.",
    editable=True,
)

SUPUESTO_HAWKINS_EXP_B = Supuesto(
    clave="hawkins_exp_b",
    valor=1.15,
    unidad="adimensional",
    motivo="Exponente de conversión de CN_0,20 a CN_0,05 en Hawkins et al. (2002), ec. 9.",
    fuente_referencia="Hawkins et al. (2002), ec. 9; docs/registro-decisiones.md D-008.",
    editable=True,
)

SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT = Supuesto(
    clave="rem_max_dias_faltantes_anual_pct",
    valor=10.0,
    unidad="porcentaje",
    motivo="Porcentaje máximo admisible de días sin registro en un año calendario para considerar la serie anual válida para análisis de valores extremos (WMO-No. 168).",
    fuente_referencia="WMO-No. 168 (Guía de Prácticas Hidrológicas); calibrable.",
    editable=True,
)

SUPUESTO_REM_MIN_ANIOS_COMPLETOS_GUMBEL = Supuesto(
    clave="rem_min_anios_completos_gumbel",
    valor=10,
    unidad="años",
    motivo="Cantidad mínima de años calendario completos (con ≤ 10 % de días faltantes) exigida para ajustar la distribución de Gumbel de máximos diarios anuales por estación REM.",
    fuente_referencia="Decisión de diseño Issue #121 Punto 2 (29/11/2026); criterio mínimo de serie histórica, calibrable.",
    editable=True,
)

# --- Ajustes de Curva Número (nrcs_cn.py) (Auditoría panel 30/11) ---
SUPUESTO_CN_VICIA_CENTENO_A = Supuesto(
    clave="cn_vicia_centeno_a",
    valor=58,
    unidad="CN",
    motivo="CN_II para cultivo de cobertura vicia/centeno en suelo grupo A (heredado, sin fuente directa en TR-55 Tabla 2-2b).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_VICIA_CENTENO_B = Supuesto(
    clave="cn_vicia_centeno_b",
    valor=71,
    unidad="CN",
    motivo="CN_II para cultivo de cobertura vicia/centeno en suelo grupo B (heredado, sin fuente directa en TR-55 Tabla 2-2b).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_VICIA_CENTENO_C = Supuesto(
    clave="cn_vicia_centeno_c",
    valor=79,
    unidad="CN",
    motivo="CN_II para cultivo de cobertura vicia/centeno en suelo grupo C (heredado, sin fuente directa en TR-55 Tabla 2-2b).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_VICIA_CENTENO_D = Supuesto(
    clave="cn_vicia_centeno_d",
    valor=83,
    unidad="CN",
    motivo="CN_II para cultivo de cobertura vicia/centeno en suelo grupo D (heredado, sin fuente directa en TR-55 Tabla 2-2b).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_COBERTURA_ALTA_UMBRAL_PCT = Supuesto(
    clave="cn_cobertura_alta_umbral_pct",
    valor=70.0,
    unidad="%",
    motivo="Porcentaje mínimo de cobertura superficial para aplicar reducción de CN_II por alta cobertura (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_AJUSTE_COBERTURA_ALTA = Supuesto(
    clave="cn_ajuste_cobertura_alta",
    valor=-2.0,
    unidad="puntos CN",
    motivo="Ajuste aditivo a CN_II cuando la cobertura superficial supera el umbral alto (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_COBERTURA_BAJA_UMBRAL_PCT = Supuesto(
    clave="cn_cobertura_baja_umbral_pct",
    valor=20.0,
    unidad="%",
    motivo="Porcentaje por debajo del cual se incrementa CN_II por baja cobertura superficial (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_AJUSTE_COBERTURA_BAJA = Supuesto(
    clave="cn_ajuste_cobertura_baja",
    valor=2.0,
    unidad="puntos CN",
    motivo="Incremento aditivo a CN_II cuando la cobertura superficial está por debajo del umbral bajo (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_AJUSTE_COMPACTACION = Supuesto(
    clave="cn_ajuste_compactacion",
    valor=3.0,
    unidad="puntos CN",
    motivo="Incremento aditivo a CN_II ante compactación superficial o huellas declaradas (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_MIN_AJUSTADO = Supuesto(
    clave="cn_min_ajustado",
    valor=35.0,
    unidad="CN",
    motivo="Cota inferior de CN_II tras ajuste por alta cobertura (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_MAX_AJUSTADO_COBERTURA = Supuesto(
    clave="cn_max_ajustado_cobertura",
    valor=96.0,
    unidad="CN",
    motivo="Cota superior de CN_II tras ajuste por baja cobertura (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CN_MAX_AJUSTADO_COMPACTACION = Supuesto(
    clave="cn_max_ajustado_compactacion",
    valor=97.0,
    unidad="CN",
    motivo="Cota superior de CN_II tras ajuste por compactación superficial (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Zonificación hidro-agronómica (zonation.py) (Auditoría panel 30/11) ---
SUPUESTO_ZONACION_Z_PERCENTIL_LOMA = Supuesto(
    clave="zonacion_z_percentil_loma",
    valor=65.0,
    unidad="percentil",
    motivo="Percentil mínimo de cota dentro del lote para clasificar sectores altos como Loma bien drenada (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_TWI_PERCENTIL_BAJO = Supuesto(
    clave="zonacion_twi_percentil_bajo",
    valor=82.0,
    unidad="percentil",
    motivo="Percentil de TWI a partir del cual (con baja pendiente) se clasifica una celda como Bajo receptor (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_SPI_PERCENTIL_CAUCE = Supuesto(
    clave="zonacion_spi_percentil_cauce",
    valor=85.0,
    unidad="percentil",
    motivo="Percentil superior de SPI para delimitar vías de escurrimiento concentrado (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_SPI_MIN_CAUCE = Supuesto(
    clave="zonacion_spi_min_cauce",
    valor=0.5,
    unidad="adimensional",
    motivo="Piso mínimo de SPI para clasificar una celda como vía de escurrimiento concentrado (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_PENDIENTE_MIN_CAUCE_PCT = Supuesto(
    clave="zonacion_pendiente_min_cauce_pct",
    valor=0.6,
    unidad="%",
    motivo="Pendiente mínima requerida para clasificar una celda con SPI alto como vía de escurrimiento concentrado (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_DEPRESION_MIN_M = Supuesto(
    clave="zonacion_depresion_min_m",
    valor=0.08,
    unidad="m",
    motivo="Profundidad mínima de depresión topográfica para clasificar la celda como Bajo receptor (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_PENDIENTE_MAX_BAJO_PCT = Supuesto(
    clave="zonacion_pendiente_max_bajo_pct",
    valor=1.2,
    unidad="%",
    motivo="Pendiente máxima para clasificar sectores de TWI elevado como Bajo receptor (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_TWI_SPI_PERCENTIL_RESUMEN = Supuesto(
    clave="zonacion_twi_spi_percentil_resumen",
    valor=90.0,
    unidad="percentil",
    motivo="Percentil de resumen estadístico reportado para TWI y SPI en la zonificación (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_BAJO_AREA_RIESGO_ALTO_PCT = Supuesto(
    clave="zonacion_bajo_area_riesgo_alto_pct",
    valor=22.0,
    unidad="%",
    motivo="Porcentaje mínimo de área en Ambiente 4 (bajos) para clasificar riesgo de transitabilidad como alto (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONACION_BAJO_AREA_RIESGO_MOD_PCT = Supuesto(
    clave="zonacion_bajo_area_riesgo_mod_pct",
    valor=10.0,
    unidad="%",
    motivo="Porcentaje mínimo de área en Ambiente 4 (bajos) para clasificar riesgo de transitabilidad como moderado (heredado, sin fuente).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Indicador de confianza hidrológica (confidence.py) (Auditoría panel 30/11) ---
SUPUESTO_CONFIANZA_PESO_RELIEVE = Supuesto(
    clave="confianza_peso_relieve",
    valor=0.40,
    unidad="peso",
    motivo="Ponderación del componente relieve en el índice de confianza hidrológica.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_PESO_SUELO = Supuesto(
    clave="confianza_peso_suelo",
    valor=0.30,
    unidad="peso",
    motivo="Ponderación del componente suelo en el índice de confianza hidrológica.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_PESO_LLUVIA = Supuesto(
    clave="confianza_peso_lluvia",
    valor=0.30,
    unidad="peso",
    motivo="Ponderación del componente lluvia en el índice de confianza hidrológica.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_UMBRAL_ALTO = Supuesto(
    clave="confianza_umbral_alto",
    valor=0.80,
    unidad="score",
    motivo="Score mínimo para clasificar la confianza hidrológica como 'alto'.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_UMBRAL_MEDIO = Supuesto(
    clave="confianza_umbral_medio",
    valor=0.55,
    unidad="score",
    motivo="Score mínimo para clasificar la confianza hidrológica como 'medio'.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_SCORE_RELIEVE_MIN_ALTO = Supuesto(
    clave="confianza_score_relieve_min_alto",
    valor=0.60,
    unidad="score",
    motivo="Score mínimo del componente relieve requerido para alcanzar nivel 'alto'.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_PENDIENTE_LLANA_PCT = Supuesto(
    clave="confianza_pendiente_llana_pct",
    valor=0.3,
    unidad="%",
    motivo="Umbral de pendiente media por debajo del cual la llanura plana penaliza un DEM de baja resolución.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_DEM_ALTA_RES_M = Supuesto(
    clave="confianza_dem_alta_res_m",
    valor=2.5,
    unidad="m",
    motivo="Resolución espacial máxima (en metros) para considerar un DEM como de alta precisión local.",
    fuente_referencia="SDD-003 §3.1; supuesto calibrable",
    editable=True,
)

SUPUESTO_CONFIANZA_SCORE_RELIEVE_DEM30 = Supuesto(
    clave="confianza_score_relieve_dem30",
    valor=0.40,
    unidad="score",
    motivo="Score de relieve asignado cuando falta la pendiente media del lote (heredado, sin fuente; separado de confianza_peso_relieve por #151).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_JRC_MIN_OCURRENCIA_PCT = Supuesto(
    clave="jrc_min_ocurrencia_pct",
    valor=10.0,
    unidad="%",
    motivo="Porcentaje mínimo de ocurrencia histórica en JRC Global Surface Water para considerar agua superficial frecuente en la matriz de aciertos (#41).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Clasificación de zona geomorfológica por pendiente regional (D-010, Refs #41) ---
SUPUESTO_ZONA_PENDIENTE_REGIONAL_RADIO_M = Supuesto(
    clave="zona_pendiente_regional_radio_m",
    valor=1000.0,
    unidad="m",
    motivo="Radio del filtro paso bajo gaussiano para obtener la pendiente regional del DEM; evita que médanos y barrancas inflen la pendiente local de 30 m (D-010).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONA_PENDIENTE_REGIONAL_LLANURA_MAX_PCT = Supuesto(
    clave="zona_pendiente_regional_llanura_max_pct",
    valor=0.50,
    unidad="%",
    motivo="Pendiente regional máxima (< 0,50 %) para clasificar un lote en llanura medanosa; médanos y barrancas inflan la pendiente local de 30 m (D-010).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONA_PENDIENTE_REGIONAL_SIERRA_MIN_PCT = Supuesto(
    clave="zona_pendiente_regional_sierra_min_pct",
    valor=1.50,
    unidad="%",
    motivo="Pendiente regional mínima (>= 1,50 %) para clasificar un lote en sierra tras suavizado de 1 km (D-010).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONA_COTA_LLANURA_MAX_M = Supuesto(
    clave="zona_cota_llanura_max_m",
    valor=750.0,
    unidad="m",
    motivo="Cota media máxima (< 750 m) para llanura medanosa; por encima inicia la rampa de piedemonte (D-010).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ZONA_COTA_SIERRA_MIN_M = Supuesto(
    clave="zona_cota_sierra_min_m",
    valor=1000.0,
    unidad="m",
    motivo="Cota media mínima (>= 1000 m) para clasificar un lote en sierra junto con la pendiente regional (D-010).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Separación depresión del terreno vs. bajo anegable y probabilidad de anegamiento (Spec 036) ---
SUPUESTO_ANEGAMIENTO_PESO_AGUA = Supuesto(
    clave="anegamiento_peso_agua",
    valor=0.30,
    unidad="0-1",
    motivo="Peso de la señal F_agua (JRC / Sentinel-1 / GFM) en la probabilidad de anegamiento (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_PESO_NAPA = Supuesto(
    clave="anegamiento_peso_napa",
    valor=0.25,
    unidad="0-1",
    motivo="Peso de la señal F_napa (profundidad de napa medida) en la probabilidad de anegamiento (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_PESO_SUELO = Supuesto(
    clave="anegamiento_peso_suelo",
    valor=0.25,
    unidad="0-1",
    motivo="Peso de la señal F_suelo (capacidad de drenaje por textura / grupo hidrológico) en la probabilidad de anegamiento (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_PESO_CARGA = Supuesto(
    clave="anegamiento_peso_carga",
    valor=0.20,
    unidad="0-1",
    motivo="Peso de la señal F_carga (volumen aportado vs. capacidad de cubeta) en la probabilidad de anegamiento (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_UMBRAL_BAJA_MAX = Supuesto(
    clave="anegamiento_umbral_baja_max",
    valor=0.20,
    unidad="0-1",
    motivo="Límite superior para clasificar la probabilidad de anegamiento como 'baja' cuando todas las señales están completas (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_UMBRAL_MEDIA_MAX = Supuesto(
    clave="anegamiento_umbral_media_max",
    valor=0.55,
    unidad="0-1",
    motivo="Límite superior para clasificar la probabilidad de anegamiento como 'media'; por encima pasa a 'alta' (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_JRC_SATURACION_PCT = Supuesto(
    clave="anegamiento_jrc_saturacion_pct",
    valor=25.0,
    unidad="%",
    motivo="Ocurrencia histórica en JRC Global Surface Water a partir de la cual la señal F_agua alcanza 1,0 (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_F_AGUA_SIN_S1_TECHO = Supuesto(
    clave="anegamiento_f_agua_sin_s1_techo",
    valor=0.50,
    unidad="0-1",
    motivo="Cota superior de F_agua cuando falta Sentinel-1 post-tormenta (JRC mensual puede perder anegamientos de 1-2 días) (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_M = Supuesto(
    clave="anegamiento_napa_somera_m",
    valor=2.0,
    unidad="m",
    motivo="Profundidad de napa medida <= 2,0 m considerada somera, donde el riesgo de anegamiento sube aunque el suelo sea grupo A (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_NAPA_PROFUNDA_M = Supuesto(
    clave="anegamiento_napa_profunda_m",
    valor=5.0,
    unidad="m",
    motivo="Profundidad de napa medida >= 5,0 m considerada profunda para la señal F_napa (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_PISO_SUELO = Supuesto(
    clave="anegamiento_napa_somera_piso_suelo",
    valor=0.85,
    unidad="0-1",
    motivo="Piso mínimo aplicado al aporte de drenaje de F_suelo cuando hay napa somera medida, incluso en suelo arenoso grupo A (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_CARGA_SATURACION_RATIO = Supuesto(
    clave="anegamiento_carga_saturacion_ratio",
    valor=1.0,
    unidad="adimensional",
    motivo="Relación volumen de escorrentía aportado / volumen topográfico de cubeta que satura F_carga en 1,0 (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_A = Supuesto(
    clave="anegamiento_suelo_grupo_a",
    valor=0.10,
    unidad="0-1",
    motivo="Susceptibilidad base al anegamiento para suelo grupo hidrológico A (alta infiltración) (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_B = Supuesto(
    clave="anegamiento_suelo_grupo_b",
    valor=0.35,
    unidad="0-1",
    motivo="Susceptibilidad base al anegamiento para suelo grupo hidrológico B (infiltración moderada) (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_C = Supuesto(
    clave="anegamiento_suelo_grupo_c",
    valor=0.65,
    unidad="0-1",
    motivo="Susceptibilidad base al anegamiento para suelo grupo hidrológico C (infiltración lenta) (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_D = Supuesto(
    clave="anegamiento_suelo_grupo_d",
    valor=0.90,
    unidad="0-1",
    motivo="Susceptibilidad base al anegamiento para suelo grupo hidrológico D o con capa limitante (muy baja infiltración) (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Evidencia radar Sentinel-1 post-tormenta para F_agua (Spec 036, Refs #41) ---
SUPUESTO_S1_SIGMA0_VV_MAX_AGUA_DB = Supuesto(
    clave="s1_sigma0_vv_max_agua_db",
    valor=-15.0,
    unidad="dB",
    motivo="Umbral superior de retrodispersión σ⁰_VV (SIGMA0_ELLIPSOID con orthorectify=true sobre COPERNICUS_30) para detectar lámina de agua abierta (Spec 036).",
    fuente_referencia="supuesto calibrable; valor inicial tomado de Sentinel Hub s1_flooding_visualisation (toDB(S1.VV) <= -15)",
    editable=True,
)

SUPUESTO_S1_DELTA_VV_CAIDA_MIN_DB = Supuesto(
    clave="s1_delta_vv_caida_min_db",
    valor=-3.0,
    unidad="dB",
    motivo="Caída mínima de σ⁰_VV respecto a la mediana seca previa para distinguir agua efímera de médanos de arena seca oscura en SAR (Spec 036).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_S1_VV_AGUA_PERMANENTE_DB = Supuesto(
    clave="s1_vv_agua_permanente_db",
    valor=-18.0,
    unidad="dB",
    motivo="Umbral máximo de la mediana seca previa de σ⁰_VV para reconocer agua permanente (lagunas ya inundadas en la línea base sin caída Δ ≤ −3 dB) y separarla de arena seca oscura (Spec 036).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_JRC_ALTA_OCURRENCIA_PCT = Supuesto(
    clave="jrc_alta_ocurrencia_pct",
    valor=50.0,
    unidad="%",
    motivo="Corte de ocurrencia JRC para separar lagunas de ocurrencia alta (≥ 50 %) de bordes o bajos de ocurrencia baja al evaluar recall por separado (#41).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_MIN_LLUVIAS_SECO_OSCURO = Supuesto(
    clave="s1_min_lluvias_seco_oscuro",
    valor=2,
    unidad="lluvias",
    motivo="Cantidad mínima de lluvias con imagen Sentinel-1 válida clasificadas como seco_oscuro para bajar la probabilidad conservando el bajo con etiqueta explícita (#41 / Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_DELTA_PROB_AGUA_PERMANENTE = Supuesto(
    clave="s1_delta_prob_agua_permanente",
    valor=0.35,
    unidad="fracción",
    motivo="Incremento de probabilidad en F_agua cuando Sentinel-1 detecta agua_permanente o agua_efimera (#41 / Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_DELTA_PROB_SECO_OSCURO = Supuesto(
    clave="s1_delta_prob_seco_oscuro",
    valor=-0.25,
    unidad="fracción",
    motivo="Reducción de probabilidad en F_agua cuando Sentinel-1 observa seco_oscuro en >= N lluvias con imagen válida, conservando el bajo (#41 / Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_PENDIENTE_MAX_AGUA_PCT = Supuesto(
    clave="s1_pendiente_max_agua_pct",
    valor=5.0,
    unidad="%",
    motivo="Pendiente local máxima tolerada para clasificar agua en Sentinel-1; celdas más empinadas se descartan para evitar falsos positivos por sombra radar (Spec 036).",
    fuente_referencia="supuesto calibrable; valor inicial tomado de UN-SPIDER Recommended Practice Flood Mapping (> 5 % slope)",
    editable=True,
)

SUPUESTO_S1_VENTANA_HORAS = Supuesto(
    clave="s1_ventana_horas",
    valor=48.0,
    unidad="h",
    motivo="Semiancho de la ventana temporal (±48 h) respecto de la lluvia REM para buscar la pasada Sentinel-1 más cercana y detectar anegamientos efímeros post-tormenta (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_ESCENAS_BASE_SECA = Supuesto(
    clave="s1_escenas_base_seca",
    valor=3,
    unidad="escenas",
    motivo="Cantidad fija de escenas Sentinel-1 previas al evento usadas para calcular la mediana seca de referencia de σ⁰_VV (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_DIAS_BUSQUEDA_BASE_SECA = Supuesto(
    clave="s1_dias_busqueda_base_seca",
    valor=90,
    unidad="días",
    motivo="Horizonte máximo hacia atrás previo a la lluvia para reunir las escenas de línea base seca Sentinel-1 (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_VENTANA_SPECKLE_PX = Supuesto(
    clave="s1_ventana_speckle_px",
    valor=3,
    unidad="px",
    motivo="Tamaño de ventana de mediana espacial para atenuar el ruido speckle en la grilla Sentinel-1 de 10 m (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_S1_AREA_MIN_AGUA_M2 = Supuesto(
    clave="s1_area_min_agua_m2",
    valor=900.0,
    unidad="m²",
    motivo="Superficie mínima conectada de agua en Sentinel-1 (equivalente a 1 celda de 30 × 30 m) para descartar píxeles aislados de ruido (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_CDSE_CUPO_MENSUAL_SOLICITUDES = Supuesto(
    clave="cdse_cupo_mensual_solicitudes",
    valor=30000,
    unidad="solicitudes/mes",
    motivo="Cupo mensual configurable de solicitudes a CDSE Process API según plan de la cuenta (sobrescribible con variable de entorno CDSE_CUPO_SOLICITUDES_MES).",
    fuente_referencia="supuesto configurable (cuenta CDSE del proyecto)",
    editable=True,
)

SUPUESTO_CDSE_CUPO_MENSUAL_PU = Supuesto(
    clave="cdse_cupo_mensual_pu",
    valor=30000.0,
    unidad="PU/mes",
    motivo="Cupo mensual configurable de Processing Units (PU) en CDSE Process API según plan de la cuenta (sobrescribible con variable de entorno CDSE_CUPO_PU_MES).",
    fuente_referencia="supuesto configurable (cuenta CDSE del proyecto)",
    editable=True,
)

SUPUESTO_S1_LLUVIA_MIN_MM = Supuesto(
    clave="s1_lluvia_min_mm",
    valor=30.0,
    unidad="mm",
    motivo="Umbral mínimo de precipitación diaria REM para evaluar anegamiento post-lluvia con Sentinel-1 en el período 2019–2026 (Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_REM_DISTANCIA_MAX_KM = Supuesto(
    clave="rem_distancia_max_km",
    valor=30.0,
    unidad="km",
    motivo="Distancia máxima de referencia entre el lote/ventana y la estación REM más cercana antes de emitir advertencia de lejanía (D-006 / Spec 036).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_MC_N_REALIZACIONES = Supuesto(
    clave="mc_n_realizaciones",
    valor=50,
    unidad="realizaciones",
    motivo="Cantidad por defecto de realizaciones Monte Carlo para cuantificar bandas P10–P90 de incertidumbre del relieve y CN (#101).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_MC_RADIO_CORRELACION_ESPACIAL_M = Supuesto(
    clave="mc_radio_correlacion_espacial_m",
    valor=60.0,
    unidad="m",
    motivo="Longitud de correlación espacial del ruido gaussiano aplicado al DEM en Monte Carlo para reflejar errores regionales del relieve y no solo ruido blanco por píxel (#101).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_MC_DISTRIBUCION_CN = Supuesto(
    clave="mc_distribucion_cn",
    valor="triangular_amc_i_ii_iii",
    unidad="distribución",
    motivo="Muestreo triangular del Número de Curva dentro del rango AMC I–III de D-008 con moda en AMC II para propagar incertidumbre hidrológica en Monte Carlo (#101).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_MC_UMBRAL_SEGUNDO_PLANO_S = Supuesto(
    clave="mc_umbral_segundo_plano_s",
    valor=60.0,
    unidad="s",
    motivo="Duración estimada a partir de la cual la simulación Monte Carlo pasa a ejecución en segundo plano para no bloquear la API (#101).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_MC_TIEMPO_REF_POR_40K_CELDAS_S = Supuesto(
    clave="mc_tiempo_ref_por_40k_celdas_s",
    valor=1.232,
    unidad="s",
    motivo="Tiempo medido por realización hidrológica completa (condition_dem + D8 + MFD + CN) sobre DEM 200×200 px (5×5 km @ 30 m: 6,16 s en 5 corridas → 61,6 s para N=50 y 246,4 s para N=200).",
    fuente_referencia="medición local sobre DEM 200×200 (peor caso 5 km, #101)",
    editable=True,
)



SUPUESTO_NAPA_MIN_MEDICIONES = Supuesto(
    clave="napa_min_mediciones",
    valor=12,
    unidad="mediciones",
    motivo="Cantidad mínima de mediciones temporales por pozo en la base NAPA para calcular percentiles P10/P50/P90 y ajuste HAND (#40).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_NAPA_HAND_UMBRAL_CAUCE_HA = Supuesto(
    clave="napa_hand_umbral_cauce_ha",
    valor=50.0,
    unidad="ha",
    motivo="Área de aporte mínima para definir celdas de drenaje al calcular HAND (Height Above Nearest Drainage) en la calibración regional NAPA (#40).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_NAPA_DELTA_HAND_UMBRAL_DEM_M = Supuesto(
    clave="napa_delta_hand_umbral_dem_m",
    valor=0.48,
    unidad="m",
    motivo="Desnivel mínimo de HAND (√2·σ_llanura = 0,48 m, D-012) por debajo del cual los pares no se distinguen del error vertical del DEM y se descartan en F_napa (#40).",
    fuente_referencia="D-012 (σ_llanura = 0,34 m)",
    editable=False,
)

SUPUESTO_NAPA_PERCENTIL_LOMA = Supuesto(
    clave="napa_percentil_loma",
    valor=90.0,
    unidad="percentil [%]",
    motivo="Percentil de HAND dentro del polígono del lote usado como referencia de 'loma' para calcular ΔHAND = HAND_loma - HAND_fondo_depresión (#40).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_NAPA_CLASES_DELTA_HAND = Supuesto(
    clave="napa_clases_delta_hand",
    valor=(
        {
            "clase": "0,48–1,0",
            "min_m": 0.48,
            "max_m": 1.0,
            "n_pares": 26,
            "mediana_m": 0.498,
            "p25_m": -0.576,
            "p75_m": 0.826,
            "pct_concordantes": 61.5,
        },
        {
            "clase": "1,0–2,0",
            "min_m": 1.0,
            "max_m": 2.0,
            "n_pares": 33,
            "mediana_m": 0.375,
            "p25_m": 0.000,
            "p75_m": 0.950,
            "pct_concordantes": 72.7,
        },
        {
            "clase": "> 2,0",
            "min_m": 2.0,
            "max_m": None,
            "n_pares": 20,
            "mediana_m": 0.992,
            "p25_m": 0.500,
            "p75_m": 1.729,
            "pct_concordantes": 85.0,
        },
    ),
    unidad="clases ΔHAND (m)",
    motivo=(
        "Tabla empírica regional por clases de ΔHAND (79 pares dentro de sitio utilizables >= 0,48 m; "
        "la clase 1–2 m tiene mediana menor que 0,48–1 m, por eso se informa rango P25–P75 y % concordantes). "
        "Reproducible corriendo `python scripts/napa_calibrar.py` con NAPA_XLSX_PATH: agrupa sitios <= 5 km "
        "(`cluster_wells_by_site`), extrae pares en misma transecta o <= 1 km (`compute_within_site_pairs`), "
        "descarta 23 pares con ΔHAND < 0,48 m y calcula mediana y percentiles 25/75 (`np.percentile(..., 25/75)`) "
        "de ΔP50 = P50_loma - P50_bajo por clase. Cortes como supuesto calibrable (#40, D-013)."
    ),
    fuente_referencia="D-013 / análisis por pares NAPA dentro de sitio (#40)",
    editable=True,
)

# --- Curvas IDF (Intensidad-Duración-Frecuencia) REM San Luis (#81) ---
SUPUESTO_REM_MIN_HORAS_DIA = Supuesto(
    clave="rem_min_horas_dia",
    valor=20,
    unidad="horas/día",
    motivo="Mínimo de horas registradas en un día para considerarlo válido al extraer máximos horarios y diarios REM (relevamiento REM del 02/12, #81).",
    fuente_referencia="relevamiento REM 02/12 (#81)",
    editable=True,
)

SUPUESTO_IDF_DURACIONES_HORAS = Supuesto(
    clave="idf_duraciones_horas",
    valor=(1, 2, 3, 6, 12, 24),
    unidad="horas",
    motivo="Duraciones estándar de tormenta para construir curvas IDF horarias a partir de registros pphora de la REM (#81).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_IDF_PERIODOS_RETORNO = Supuesto(
    clave="idf_periodos_retorno",
    valor=(2, 5, 10, 25, 50),
    unidad="años",
    motivo="Períodos de retorno de diseño (T2, T5, T10, T25, T50) expuestos en la API y en el selector de lluvia (#81).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_IDF_FACTOR_MAX_T_REGISTRO = Supuesto(
    clave="idf_factor_max_t_registro",
    valor=2,
    unidad="adimensional (T / n_años)",
    motivo="Regla de extrapolación: todo período de retorno T > 2·n años de registro completo se etiqueta explícitamente como 'extrapolado' (#81).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

SUPUESTO_IDF_Z_IC95 = Supuesto(
    clave="idf_z_ic95",
    valor=1.95996,
    unidad="adimensional",
    motivo="Cuantil normal bilateral para intervalo de confianza del 95 % en el ajuste Gumbel (#81).",
    fuente_referencia="distribución normal estándar (α = 0,05)",
    editable=False,
)

SUPUESTO_REM_PPHORA_CONVENCION_HH00 = Supuesto(
    clave="rem_pphora_convencion_hh00",
    valor="intervalo_anterior",
    unidad="convención horaria",
    motivo="Se asume que la lectura de tipo=pphora marcada a las HH:00 corresponde al acumulado hasta esa hora (lluvia de la hora anterior (HH-1):00 → HH:00). El portal REM no publica una especificación explícita de marca inicial vs. final de intervalo (#81).",
    fuente_referencia="supuesto sin fuente",
    editable=True,
)

SUPUESTO_NAPA_RADIO_SITIO_KM = Supuesto(
    clave="napa_radio_sitio_km",
    valor=5.0,
    unidad="km",
    motivo="Distancia máxima entre pozos NAPA para agruparlos en un mismo sitio/transecta y estimar el efecto dentro de sitio P50 = a_sitio + b·HAND (#40).",
    fuente_referencia="supuesto calibrable",
    editable=True,
)

# --- Erosión eólica RWEQ (#93) ---
SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS = Supuesto(
    clave="rweq_velocidad_umbral_2m_ms",
    valor=5.0,
    unidad="m/s",
    motivo="Velocidad umbral del viento a 2 m de altura para iniciar el transporte eólico de partículas en RWEQ (Fryrear et al., 1998; Borrelli et al., 2017).",
    fuente_referencia="Fryrear et al. (1998) RWEQ / Borrelli et al. (2017) ESDAC",
    editable=True,
)

SUPUESTO_RWEQ_RUGOSIDAD_K_PRIMA_DEFECTO = Supuesto(
    clave="rweq_rugosidad_k_prima_defecto",
    valor=0.85,
    unidad="adimensional (0..1]",
    motivo="Factor de rugosidad superficial K' por defecto para siembra directa / laboreo mínimo en suelos semiáridos (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_NDVI_SUELO_DESNUDO = Supuesto(
    clave="rweq_ndvi_suelo_desnudo",
    valor=0.15,
    unidad="NDVI",
    motivo="Umbral inferior de NDVI para suelo sin cobertura vegetal verde (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_NDVI_CANOPEO_CERRADO = Supuesto(
    clave="rweq_ndvi_canopeo_cerrado",
    valor=0.75,
    unidad="NDVI",
    motivo="Umbral superior de NDVI para canopeo verde cerrado (100 % cobertura verde, #93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_NDTI_SUELO_DESNUDO = Supuesto(
    clave="rweq_ndti_suelo_desnudo",
    valor=0.0,
    unidad="NDTI",
    motivo="Valor de referencia de NDTI ((B11-B12)/(B11+B12)) para suelo desnudo sin rastrojo seco (van Deventer et al., 1997).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_NDTI_COBERTURA_TOTAL = Supuesto(
    clave="rweq_ndti_cobertura_total",
    valor=0.25,
    unidad="NDTI",
    motivo="Valor de referencia de NDTI para cobertura completa por rastrojo seco (100 %).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_MESES_CRITICOS = Supuesto(
    clave="rweq_meses_criticos",
    valor=(8, 9, 10, 11),
    unidad="meses calendario [1..12]",
    motivo="Ventana crítica de riesgo eólico (agosto a noviembre: salida de invierno / primavera ventosa con lotes en barbecho o siembra temprana en San Luis y sur de Córdoba, #93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_ANIOS_CLIMATOLOGIA = Supuesto(
    clave="rweq_anios_climatologia",
    valor=10,
    unidad="años",
    motivo="Cantidad de años completos de viento horario NASA POWER usados para construir la climatología de período crítico (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_MIN_ANIOS_CLIMATOLOGIA = Supuesto(
    clave="rweq_min_anios_climatologia",
    valor=3,
    unidad="años",
    motivo="Cantidad mínima de años en caché local para calcular RWEQ con climatología parcial; por debajo se devuelve sin_datos_viento y se dispara precarga (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_FACTOR_HUMEDAD_SW_CONSERVADOR = Supuesto(
    clave="rweq_factor_humedad_sw_conservador",
    valor=1.0,
    unidad="adimensional (0..1]",
    motivo="Factor de humedad superficial del suelo SW conservador (suelo seco = 1,0) cuando no se dispone de balance lluvia/ET del período (#93).",
    fuente_referencia="supuesto calibrable sin fuente (conservador)",
    editable=True,
)

SUPUESTO_RWEQ_SLR_S_SIN_DATO = Supuesto(
    clave="rweq_slr_s_sin_dato",
    valor=1.0,
    unidad="adimensional (0..1]",
    motivo="Factor de rastrojo en pie (SLR_s) cuando no se cuenta con medición de densidad/altura de tallos en pie (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_PERIODO_MODELADO = Supuesto(
    clave="rweq_periodo_modelado",
    valor="mensual",
    unidad="período",
    motivo="Paso temporal por período (mensual, con Nd días del mes) para calcular WF, Q_max, s y sumar la pérdida de la temporada crítica según Fryrear et al. (1998) (#93).",
    fuente_referencia="Fryrear et al. (1998) RWEQ",
    editable=False,
)

SUPUESTO_RWEQ_PERDIDA_TOLERABLE_TEMPORADA_T_HA = Supuesto(
    clave="rweq_perdida_tolerable_temporada_t_ha",
    valor=5.0,
    unidad="t/ha (temporada crítica)",
    motivo="Umbral orientativo de pérdida de suelo tolerable por erosión eólica en la temporada crítica (meses 8–11) para suelos arenosos semiáridos de San Luis; mismos valores que la versión anual previa; pasaron a temporada sin recalibrar; pendiente calibración con ensayos INTA San Luis (J. C. Colazo) (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTO_RWEQ_UMBRALES_RIESGO_TEMPORADA_T_HA = Supuesto(
    clave="rweq_umbrales_riesgo_temporada_t_ha",
    valor={"bajo": 2.0, "moderado": 5.0, "alto": 15.0},
    unidad="t/ha (temporada crítica)",
    motivo="Cortes de riesgo eólico en la temporada crítica (bajo < 2, moderado < 5, alto < 15, crítico >= 15 t/ha); mismos valores que la versión anual previa; pasaron a temporada sin recalibrar; pendiente calibración con ensayos INTA San Luis (J. C. Colazo) (#93).",
    fuente_referencia="supuesto calibrable sin fuente",
    editable=True,
)

SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO: dict[str, Supuesto] = {
    "soja_maiz_sd_buena": Supuesto(
        clave="rweq_cov_min_sd",
        valor=30.0,
        unidad="%",
        motivo="Cobertura mínima recomendada de rastrojo/cultivo para siembra directa continua frente a erosión eólica (#93).",
        fuente_referencia="supuesto calibrable sin fuente",
        editable=True,
    ),
    "soja_maiz_convencional": Supuesto(
        clave="rweq_cov_min_conv",
        valor=45.0,
        unidad="%",
        motivo="Cobertura mínima recomendada en planteo convencional/baja cobertura para mitigar erosión eólica (#93).",
        fuente_referencia="supuesto calibrable sin fuente",
        editable=True,
    ),
    "mani_o_bajo_rastrojo": Supuesto(
        clave="rweq_cov_min_mani",
        valor=60.0,
        unidad="%",
        motivo="Cobertura mínima recomendada tras cultivos de bajo rastrojo (p. ej. maní) en suelos arenosos (#93).",
        fuente_referencia="supuesto calibrable sin fuente",
        editable=True,
    ),
    "pastura_pradera_buena": Supuesto(
        clave="rweq_cov_min_pastura",
        valor=50.0,
        unidad="%",
        motivo="Cobertura mínima recomendada en pasturas perennes (#93).",
        fuente_referencia="supuesto calibrable sin fuente",
        editable=True,
    ),
}
