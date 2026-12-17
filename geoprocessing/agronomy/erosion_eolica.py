"""Erosión eólica por lote basada en RWEQ (Revised Wind Erosion Equation, #93).

Referencias técnicas abiertas verificadas:
- Fryrear, D. W. et al. (1998), *Revised Wind Erosion Equation (RWEQ)*, USDA-ARS;
  implementación espacial GIS-RWEQ documentada en ESDAC / Borrelli et al. (2017):
  https://esdac.jrc.ec.europa.eu/themes/wind-erosion
- Ajuste logarítmico de velocidad del viento de 10 m a 2 m (FAO-56, Cap. 3, Ec. 47):
  https://www.fao.org/4/x0490e/x0490e07.htm
- Cobertura de rastrojo seco mediante NDTI (Normalized Difference Tillage Index,
  (B11 - B12) / (B11 + B12)): van Deventer et al. (1997). El NDVI se usa solo para
  cobertura verde, nunca para rastrojo seco.
- Viento horario regional: NASA POWER Hourly Point API (`WS10M`, `WD10M`, ~55 km):
  https://power.larc.nasa.gov/docs/services/api/temporal/hourly/

Nota de calibración local:
Pendiente de calibración con ensayos de erosión eólica del INTA San Luis (J. C. Colazo).
Los valores representan estimaciones comparativas de riesgo por lote.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from geoprocessing.net import client as net_client
from geoprocessing.supuestos import (
    SUPUESTO_MATERIA_ORGANICA_PCT,
    SUPUESTO_RWEQ_NDTI_COBERTURA_TOTAL,
    SUPUESTO_RWEQ_NDTI_SUELO_DESNUDO,
    SUPUESTO_RWEQ_PERDIDA_TOLERABLE_T_HA_ANIO,
    SUPUESTO_RWEQ_RUGOSIDAD_K_PRIMA_DEFECTO,
    SUPUESTO_RWEQ_UMBRALES_RIESGO_T_HA_ANIO,
    SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS,
    SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO,
)

logger = logging.getLogger(__name__)

_AIR_DENSITY_KG_M3 = 1.225
_GRAVITY_M_S2 = 9.80665
_FAO56_WIND_COEF = 4.87
_FAO56_Z0_COEF_A = 67.8
_FAO56_Z0_COEF_B = 5.42
_RWEQ_QMAX_COEF = 109.8
_RWEQ_SC_COEF = 150.71
_RWEQ_SC_EXP = -0.3711
_RWEQ_COG_DECAY = -0.0438

NASA_POWER_HOURLY_URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"


def wind_speed_10m_to_2m(u_10_ms: float) -> float:
    """Convierte velocidad del viento de 10 m a 2 m según FAO-56 Ec. 47."""
    if u_10_ms <= 0.0:
        return 0.0
    factor = _FAO56_WIND_COEF / math.log(_FAO56_Z0_COEF_A * 10.0 - _FAO56_Z0_COEF_B)
    return float(u_10_ms) * factor


def compute_ndti(b11_swir1: float, b12_swir2: float) -> float | None:
    """Calcula NDTI = (B11 - B12) / (B11 + B12) para rastrojo seco (van Deventer et al., 1997)."""
    denom = float(b11_swir1) + float(b12_swir2)
    if abs(denom) <= 1e-9:
        return None
    return round((float(b11_swir1) - float(b12_swir2)) / denom, 4)


def estimate_residue_cover_pct_from_ndti(ndti: float | None) -> float | None:
    """Mapea NDTI a porcentaje de cobertura de rastrojo seco [0..100 %]."""
    if ndti is None or math.isnan(ndti):
        return None
    bare = float(SUPUESTO_RWEQ_NDTI_SUELO_DESNUDO.valor)
    full = float(SUPUESTO_RWEQ_NDTI_COBERTURA_TOTAL.valor)
    if full <= bare:
        return 0.0
    frac = max(0.0, min(1.0, (float(ndti) - bare) / (full - bare)))
    return round(frac * 100.0, 1)


def estimate_green_cover_pct_from_ndvi(ndvi: float | None) -> float | None:
    """Estima cobertura verde [0..100 %] exclusivamente desde NDVI (nunca rastrojo seco)."""
    if ndvi is None or math.isnan(ndvi):
        return None
    # Fracción verde lineal simple entre NDVI 0.15 (suelo desnudo) y 0.75 (canopeo cerrado)
    frac = max(0.0, min(1.0, (float(ndvi) - 0.15) / (0.75 - 0.15)))
    return round(frac * 100.0, 1)


def compute_hourly_wind_factor_wf(
    hourly_ws10m_ms: list[float | None],
    *,
    threshold_2m_ms: float | None = None,
    soil_wetness_factor: float = 1.0,
) -> dict[str, Any]:
    """Calcula el factor climático RWEQ (WF) usando viento horario convertido de 10 m a 2 m."""
    u_t = float(threshold_2m_ms if threshold_2m_ms is not None else SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS.valor)
    valid = [float(u) for u in hourly_ws10m_ms if u is not None and not math.isnan(u) and u >= 0.0]
    if not valid:
        return {"status": "sin_datos", "n_horas": 0, "wf": None, "horas_sobre_umbral": 0, "u2_max_ms": None}

    power_sum = 0.0
    n_over = 0
    u2_max = 0.0
    for u10 in valid:
        u2 = wind_speed_10m_to_2m(u10)
        if u2 > u2_max:
            u2_max = u2
        if u2 > u_t:
            n_over += 1
            power_sum += u2 * ((u2 - u_t) ** 2)

    n_days = max(1.0 / 24.0, len(valid) / 24.0)
    rho_over_g = _AIR_DENSITY_KG_M3 / _GRAVITY_M_S2
    # Factor climático diario medio ponderado (Fryrear et al. 1998 / Borrelli et al. 2017)
    wf = (power_sum / n_days) * rho_over_g * max(0.0, min(1.0, float(soil_wetness_factor)))
    return {
        "status": "ok",
        "n_horas": len(valid),
        "horas_sobre_umbral": n_over,
        "pct_horas_erosivas": round(100.0 * n_over / len(valid), 1),
        "u2_max_ms": round(u2_max, 2),
        "wf": round(wf, 3),
    }


def compute_soil_erodibility_ef(
    sand_pct: float,
    silt_pct: float,
    clay_pct: float,
    om_pct: float | None = None,
    caco3_pct: float = 0.0,
) -> float:
    """Calcula la fracción erosionable EF de RWEQ (Fryrear et al., 1998)."""
    eff_om = float(om_pct if om_pct is not None else SUPUESTO_MATERIA_ORGANICA_PCT.valor)
    safe_clay = max(1.0, float(clay_pct))
    ef_pct = (
        29.09
        + 0.31 * float(sand_pct)
        + 0.17 * float(silt_pct)
        + 0.33 * (float(sand_pct) / safe_clay)
        - 2.59 * eff_om
        - 0.95 * float(caco3_pct)
    )
    return round(max(0.01, min(0.95, ef_pct / 100.0)), 4)


def compute_surface_crust_scf(clay_pct: float, om_pct: float | None = None) -> float:
    """Calcula el factor de costra superficial SCF de RWEQ (Fryrear et al., 1998)."""
    eff_om = float(om_pct if om_pct is not None else SUPUESTO_MATERIA_ORGANICA_PCT.valor)
    denom = 1.0 + 0.0066 * (float(clay_pct) ** 2) + 0.021 * (eff_om ** 2)
    return round(1.0 / denom, 4)


def compute_cover_factor_cog(cover_pct: float) -> float:
    """Calcula el factor de cobertura combinada COG = exp(-0.0438 * SC_pct) (Fryrear et al., 1998)."""
    sc = max(0.0, min(100.0, float(cover_pct)))
    return round(math.exp(_RWEQ_COG_DECAY * sc), 4)


def fetch_nasa_power_hourly_wind(
    lon: float,
    lat: float,
    start_yyyymmdd: str,
    end_yyyymmdd: str,
) -> dict[str, Any] | None:
    """Consulta viento horario (WS10M, WD10M) en NASA POWER (~55 km). Retorna None si falla."""
    params = {
        "parameters": "WS10M,WD10M",
        "community": "AG",
        "longitude": round(float(lon), 4),
        "latitude": round(float(lat), 4),
        "start": start_yyyymmdd,
        "end": end_yyyymmdd,
        "format": "JSON",
    }
    try:
        with net_client(timeout=20.0) as http:
            resp = http.get(NASA_POWER_HOURLY_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
        param_data = payload.get("properties", {}).get("parameter", {})
        ws_map = param_data.get("WS10M", {})
        wd_map = param_data.get("WD10M", {})
        ws_list = [float(v) for v in ws_map.values() if v is not None and float(v) > -900.0]
        wd_list = [float(v) for v in wd_map.values() if v is not None and float(v) > -900.0]
        if not ws_list:
            return None
        return {
            "hourly_ws10m_ms": ws_list,
            "hourly_wd10m_deg": wd_list,
            "fuente": "NASA POWER Hourly (WS10M/WD10M)",
            "resolucion": "~55 km (0,5° × 0,625°)",
        }
    except Exception as exc:
        logger.warning("No se pudo obtener viento horario NASA POWER: %s", type(exc).__name__)
        return None


def compute_field_wind_erosion(
    *,
    sand_pct: float,
    silt_pct: float,
    clay_pct: float,
    om_pct: float | None = None,
    hourly_ws10m_ms: list[float | None] | None = None,
    field_length_m: float = 300.0,
    ndvi: float | None = None,
    ndti: float | None = None,
    declared_cover_pct: float | None = None,
    crop_code: str = "soja_maiz_sd_buena",
    roughness_k_prime: float | None = None,
    wind_source_label: str = "NASA POWER Hourly (WS10M→2 m)",
    wind_resolution_label: str = "~55 km (0,5° × 0,625°)",
) -> dict[str, Any]:
    """Calcula riesgo de erosión eólica RWEQ del lote y cobertura mínima recomendada."""
    wf_res = compute_hourly_wind_factor_wf(hourly_ws10m_ms or [])
    if wf_res["status"] != "ok":
        return {
            "status": "sin_datos_viento",
            "riesgo_eolico": "sin_dato",
            "perdida_potencial_t_ha_anio": None,
            "nota": "Sin serie horaria de viento disponible para calcular WF.",
        }

    ef = compute_soil_erodibility_ef(sand_pct, silt_pct, clay_pct, om_pct=om_pct)
    scf = compute_surface_crust_scf(clay_pct, om_pct=om_pct)
    k_prime = float(
        roughness_k_prime
        if roughness_k_prime is not None
        else SUPUESTO_RWEQ_RUGOSIDAD_K_PRIMA_DEFECTO.valor
    )

    green_cov = estimate_green_cover_pct_from_ndvi(ndvi)
    residue_cov = estimate_residue_cover_pct_from_ndti(ndti)
    notes: list[str] = []
    if residue_cov is not None and green_cov is not None:
        # Combinación aditiva acotada (cobertura verde + rastrojo seco)
        eff_cover = min(100.0, max(green_cov, residue_cov))
        cover_source = "Sentinel-2/HLS (NDVI verde + NDTI rastrojo SWIR)"
    elif residue_cov is not None:
        eff_cover = residue_cov
        cover_source = "Sentinel-2/HLS (NDTI rastrojo SWIR)"
    elif declared_cover_pct is not None:
        eff_cover = max(0.0, min(100.0, float(declared_cover_pct)))
        cover_source = "Manejo declarado del lote"
        if green_cov is not None:
            eff_cover = max(eff_cover, green_cov)
    elif green_cov is not None:
        eff_cover = green_cov
        cover_source = "Solo NDVI (cobertura verde; sin dato NDTI SWIR para rastrojo seco)"
        notes.append("Sin dato NDTI SWIR: no se cuantifica rastrojo seco.")
    else:
        eff_cover = 0.0
        cover_source = "sin_dato_cobertura"
        notes.append("Sin cobertura medida (NDVI/NDTI ni manejo): evaluado como suelo descubierto.")

    cog = compute_cover_factor_cog(eff_cover)
    wf = float(wf_res["wf"])
    product = wf * ef * scf * k_prime * cog
    if product <= 0.0 or field_length_m <= 0.0:
        sl_t_ha = 0.0
        s_c = None
        q_max = 0.0
    else:
        q_max = _RWEQ_QMAX_COEF * product
        s_c = _RWEQ_SC_COEF * (product ** _RWEQ_SC_EXP)
        z = float(field_length_m)
        # Pérdida media sobre el lote de longitud z: Q(z) / z, con Q(z) = Q_max * (1 - exp(-(z/S_c)^2))
        q_z = q_max * (1.0 - math.exp(-((z / s_c) ** 2)))
        sl_kg_m2 = q_z / z
        sl_t_ha = round(sl_kg_m2 * 10.0, 2)

    cuts = SUPUESTO_RWEQ_UMBRALES_RIESGO_T_HA_ANIO.valor
    if sl_t_ha < float(cuts["bajo"]):
        riesgo = "bajo"
    elif sl_t_ha < float(cuts["moderado"]):
        riesgo = "moderado"
    elif sl_t_ha < float(cuts["alto"]):
        riesgo = "alto"
    else:
        riesgo = "critico"

    cov_sup = SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO.get(
        crop_code, SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO["soja_maiz_sd_buena"]
    )
    cov_min_pct = float(cov_sup.valor)
    deficit_pct = round(max(0.0, cov_min_pct - eff_cover), 1)
    tolerable = float(SUPUESTO_RWEQ_PERDIDA_TOLERABLE_T_HA_ANIO.valor)

    return {
        "status": "ok",
        "metodo": "RWEQ (Fryrear et al., 1998; GIS-RWEQ ESDAC)",
        "riesgo_eolico": riesgo,
        "perdida_potencial_t_ha_anio": sl_t_ha,
        "perdida_tolerable_t_ha_anio": tolerable,
        "supera_tolerable": sl_t_ha > tolerable,
        "factores": {
            "wf": wf,
            "ef": ef,
            "scf": scf,
            "k_prima": round(k_prime, 3),
            "cog": cog,
            "q_max_kg_m": round(q_max, 2),
            "longitud_critica_sc_m": round(s_c, 1) if s_c is not None else None,
        },
        "viento": {
            "fuente": wind_source_label,
            "resolucion": wind_resolution_label,
            "n_horas": wf_res["n_horas"],
            "pct_horas_erosivas": wf_res["pct_horas_erosivas"],
            "u2_max_ms": wf_res["u2_max_ms"],
        },
        "cobertura": {
            "cobertura_actual_pct": round(eff_cover, 1),
            "cobertura_verde_ndvi_pct": green_cov,
            "cobertura_rastrojo_ndti_pct": residue_cov,
            "fuente_cobertura": cover_source,
            "cobertura_minima_recomendada_pct": cov_min_pct,
            "deficit_cobertura_pct": deficit_pct,
            "cultivo": crop_code,
        },
        "calibracion_local": "Pendiente calibración con ensayos INTA San Luis (J. C. Colazo); estimación comparativa",
        "notas": notes,
    }
