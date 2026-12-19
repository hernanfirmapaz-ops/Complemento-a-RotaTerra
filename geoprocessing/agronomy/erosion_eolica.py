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

import json
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from geoprocessing.crs import utm_epsg
from geoprocessing.net import client as net_client
from geoprocessing.supuestos import (
    SUPUESTO_MATERIA_ORGANICA_PCT,
    SUPUESTO_RWEQ_ANIOS_CLIMATOLOGIA,
    SUPUESTO_RWEQ_FACTOR_HUMEDAD_SW_CONSERVADOR,
    SUPUESTO_RWEQ_MESES_CRITICOS,
    SUPUESTO_RWEQ_NDTI_COBERTURA_TOTAL,
    SUPUESTO_RWEQ_NDTI_SUELO_DESNUDO,
    SUPUESTO_RWEQ_NDVI_CANOPEO_CERRADO,
    SUPUESTO_RWEQ_NDVI_SUELO_DESNUDO,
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
_RWEQ_SLRF_DECAY = -0.0438
_RWEQ_SLRC_COEF = -5.614
_RWEQ_SLRC_EXP = 0.7366

NASA_POWER_HOURLY_URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"
WIND_CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "cache" / "nasa_power_wind"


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
    bare = float(SUPUESTO_RWEQ_NDVI_SUELO_DESNUDO.valor)
    full = float(SUPUESTO_RWEQ_NDVI_CANOPEO_CERRADO.valor)
    if full <= bare:
        return 0.0
    frac = max(0.0, min(1.0, (float(ndvi) - bare) / (full - bare)))
    return round(frac * 100.0, 1)


def compute_flat_residue_slr_f(residue_cover_pct: float) -> float:
    """Factor de rastrojo plano SLR_f = exp(-0.0438 * SC_flat_pct) (Fryrear et al., 1998)."""
    sc = max(0.0, min(100.0, float(residue_cover_pct)))
    return round(math.exp(_RWEQ_SLRF_DECAY * sc), 4)


def compute_canopy_slr_c(green_cover_pct: float) -> float:
    """Factor de canopeo verde SLR_c = exp(-5.614 * CC^0.7366) (Fryrear et al., 1998)."""
    cc = max(0.0, min(1.0, float(green_cover_pct) / 100.0))
    if cc <= 0.0:
        return 1.0
    return round(math.exp(_RWEQ_SLRC_COEF * (cc ** _RWEQ_SLRC_EXP)), 4)


def compute_prevailing_wind_direction_deg(
    hourly_ws10m_ms: list[float | None],
    hourly_wd10m_deg: list[float | None] | None,
    *,
    threshold_2m_ms: float | None = None,
) -> float | None:
    """Calcula la dirección predominante (media circular) en las horas erosivas (u2 > u_t)."""
    if not hourly_wd10m_deg or len(hourly_wd10m_deg) != len(hourly_ws10m_ms):
        return None
    u_t = float(threshold_2m_ms if threshold_2m_ms is not None else SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS.valor)
    sin_sum = 0.0
    cos_sum = 0.0
    weight_sum = 0.0
    for ws, wd in zip(hourly_ws10m_ms, hourly_wd10m_deg):
        if ws is None or wd is None or math.isnan(ws) or math.isnan(wd):
            continue
        u2 = wind_speed_10m_to_2m(float(ws))
        if u2 > u_t:
            w = u2 * ((u2 - u_t) ** 2)
            rad = math.radians(float(wd))
            sin_sum += w * math.sin(rad)
            cos_sum += w * math.cos(rad)
            weight_sum += w
    if weight_sum <= 0.0:
        # Si no hubo horas erosivas, usar media circular simple de toda la serie
        for wd in hourly_wd10m_deg:
            if wd is not None and not math.isnan(wd):
                rad = math.radians(float(wd))
                sin_sum += math.sin(rad)
                cos_sum += math.cos(rad)
                weight_sum += 1.0
    if weight_sum <= 0.0:
        return None
    deg = math.degrees(math.atan2(sin_sum, cos_sum)) % 360.0
    return round(deg, 1)


def compute_field_length_along_wind(
    geometry: dict[str, Any],
    wind_direction_deg: float,
) -> float:
    """Calcula la longitud efectiva del polígono del lote (m) según la dirección del viento."""
    from pyproj import Transformer

    gtype = geometry.get("type")
    coords_raw = geometry.get("coordinates") or []
    if gtype == "Polygon" and coords_raw:
        rings = [coords_raw[0]]
    elif gtype == "MultiPolygon" and coords_raw:
        rings = [poly[0] for poly in coords_raw if poly]
    else:
        raise ValueError("Geometría de lote inválida para calcular longitud según viento.")

    pts_ll = [pt for ring in rings for pt in ring if len(pt) >= 2]
    if len(pts_ll) < 3:
        raise ValueError("Polígono sin suficientes vértices.")

    lon_c = sum(float(p[0]) for p in pts_ll) / len(pts_ll)
    lat_c = sum(float(p[1]) for p in pts_ll) / len(pts_ll)
    epsg = utm_epsg(lon_c, lat_c)
    tr = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)

    rad = math.radians(float(wind_direction_deg))
    ux, uy = math.sin(rad), math.cos(rad)
    projs = []
    for lon, lat in ((float(p[0]), float(p[1])) for p in pts_ll):
        x, y = tr.transform(lon, lat)
        projs.append(x * ux + y * uy)
    span_m = max(projs) - min(projs)
    return round(max(10.0, span_m), 1)


def compute_hourly_wind_factor_wf(
    hourly_ws10m_ms: list[float | None],
    *,
    threshold_2m_ms: float | None = None,
    soil_wetness_factor: float | None = None,
) -> dict[str, Any]:
    """Calcula el factor climático RWEQ (WF) usando viento horario convertido de 10 m a 2 m."""
    u_t = float(threshold_2m_ms if threshold_2m_ms is not None else SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS.valor)
    sw = float(
        soil_wetness_factor
        if soil_wetness_factor is not None
        else SUPUESTO_RWEQ_FACTOR_HUMEDAD_SW_CONSERVADOR.valor
    )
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
    wf = (power_sum / n_days) * rho_over_g * max(0.0, min(1.0, sw))
    return {
        "status": "ok",
        "n_horas": len(valid),
        "horas_sobre_umbral": n_over,
        "pct_horas_erosivas": round(100.0 * n_over / len(valid), 1),
        "u2_max_ms": round(u2_max, 2),
        "sw": round(sw, 3),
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


def _fetch_nasa_power_hourly_year(
    lon: float,
    lat: float,
    year: int,
    months: tuple[int, ...],
    cache_dir: Path,
) -> tuple[list[float], list[float]] | None:
    m_start = min(months)
    m_end = max(months)
    last_day = 30 if m_end in (4, 6, 9, 11) else (28 if m_end == 2 else 31)
    start_str = f"{year}{m_start:02d}01"
    end_str = f"{year}{m_end:02d}{last_day:02d}"
    cache_key = f"np_wind_{round(lon, 2)}_{round(lat, 2)}_{start_str}_{end_str}.json"
    cache_file = cache_dir / cache_key

    payload: dict[str, Any] | None = None
    if cache_file.exists():
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            payload = None

    if payload is None:
        params = {
            "parameters": "WS10M,WD10M",
            "community": "AG",
            "longitude": round(float(lon), 4),
            "latitude": round(float(lat), 4),
            "start": start_str,
            "end": end_str,
            "format": "JSON",
        }
        try:
            with net_client(timeout=25.0) as http:
                resp = http.get(NASA_POWER_HOURLY_URL, params=params)
                resp.raise_for_status()
                payload = resp.json()
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(payload), encoding="utf-8")
        except Exception as exc:
            logger.warning("Falla NASA POWER viento %s: %s", year, type(exc).__name__)
            return None

    param_data = payload.get("properties", {}).get("parameter", {})
    ws_map = param_data.get("WS10M", {})
    wd_map = param_data.get("WD10M", {})
    ws_list: list[float] = []
    wd_list: list[float] = []
    for k, ws_v in ws_map.items():
        wd_v = wd_map.get(k)
        if ws_v is not None and float(ws_v) > -900.0 and wd_v is not None and float(wd_v) > -900.0:
            ws_list.append(float(ws_v))
            wd_list.append(float(wd_v))
    if not ws_list:
        return None
    return ws_list, wd_list


def fetch_nasa_power_hourly_climatology(
    lon: float,
    lat: float,
    *,
    years: list[int] | None = None,
    critical_months: tuple[int, ...] | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Descarga/cachea climatología multi-anual de viento horario para el período crítico."""
    eff_months = tuple(critical_months or SUPUESTO_RWEQ_MESES_CRITICOS.valor)
    n_years = int(SUPUESTO_RWEQ_ANIOS_CLIMATOLOGIA.valor)
    if years is None:
        end_y = datetime.now().year - 1
        years = list(range(end_y - n_years + 1, end_y + 1))

    eff_cache = cache_dir or WIND_CACHE_DIR
    by_year: dict[int, tuple[list[float], list[float]]] = {}
    for y in years:
        res = _fetch_nasa_power_hourly_year(lon, lat, y, eff_months, eff_cache)
        if res is not None:
            by_year[y] = res

    if not by_year:
        return None

    return {
        "by_year": by_year,
        "years": sorted(by_year.keys()),
        "critical_months": list(eff_months),
        "fuente": f"NASA POWER Hourly climatología {min(by_year)}–{max(by_year)} (meses {eff_months[0]}–{eff_months[-1]})",
        "resolucion": "~55 km (0,5° × 0,625°)",
    }


def _sl_from_product(product: float, field_length_m: float) -> tuple[float, float, float | None]:
    if product <= 0.0 or field_length_m <= 0.0:
        return 0.0, 0.0, None
    q_max = _RWEQ_QMAX_COEF * product
    s_c = _RWEQ_SC_COEF * (product ** _RWEQ_SC_EXP)
    z = float(field_length_m)
    q_z = q_max * (1.0 - math.exp(-((z / s_c) ** 2)))
    sl_t_ha = round((q_z / z) * 10.0, 2)
    return sl_t_ha, round(q_max, 2), round(s_c, 1)


def compute_field_wind_erosion(
    *,
    sand_pct: float,
    silt_pct: float,
    clay_pct: float,
    om_pct: float | None = None,
    hourly_by_year: dict[int, tuple[list[float], list[float]]] | None = None,
    geometry: dict[str, Any] | None = None,
    field_length_m: float | None = None,
    ndvi: float | None = None,
    ndti: float | None = None,
    declared_residue_pct: float | None = None,
    crop_code: str = "soja_maiz_sd_buena",
    roughness_k_prime: float | None = None,
    soil_wetness_factor: float | None = None,
    wind_source_label: str = "NASA POWER Hourly (WS10M/WD10M→2 m)",
    wind_resolution_label: str = "~55 km (0,5° × 0,625°)",
) -> dict[str, Any]:
    """Calcula riesgo de erosión eólica RWEQ multi-anual, longitud según viento y SLR separados."""
    if not hourly_by_year:
        return {
            "status": "sin_datos_viento",
            "riesgo_eolico": "sin_dato",
            "perdida_potencial_t_ha_anio": None,
            "nota": "Sin serie horaria multi-anual de viento disponible para calcular WF.",
        }

    sw_used = float(
        soil_wetness_factor
        if soil_wetness_factor is not None
        else SUPUESTO_RWEQ_FACTOR_HUMEDAD_SW_CONSERVADOR.valor
    )
    sw_note = (
        "Balance hídrico del período"
        if soil_wetness_factor is not None
        else "Supuesto conservador (suelo seco SW = 1,0; sin ajuste lluvia/ET)"
    )

    all_ws = [ws for pair in hourly_by_year.values() for ws in pair[0]]
    all_wd = [wd for pair in hourly_by_year.values() for wd in pair[1]]
    dom_dir_deg = compute_prevailing_wind_direction_deg(all_ws, all_wd)

    if geometry is not None and dom_dir_deg is not None:
        eff_length_m = compute_field_length_along_wind(geometry, dom_dir_deg)
        length_method = f"Polígono del lote proyectado según viento predominante ({dom_dir_deg}°)"
    elif field_length_m is not None:
        eff_length_m = float(field_length_m)
        length_method = "Longitud explícita"
    else:
        raise ValueError("Se requiere polígono del lote o field_length_m explícito.")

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

    flat_res_pct = residue_cov if residue_cov is not None else (
        max(0.0, min(100.0, float(declared_residue_pct))) if declared_residue_pct is not None else 0.0
    )
    if residue_cov is None and declared_residue_pct is None:
        notes.append("Sin dato NDTI SWIR ni rastrojo declarado: rastrojo plano evaluado en 0 %.")

    slr_f = compute_flat_residue_slr_f(flat_res_pct)
    slr_c = compute_canopy_slr_c(green_cov if green_cov is not None else 0.0)
    slr_s = 1.0  # Sin medición de rastrojo en pie (tallos/ha)
    cog = round(slr_f * slr_s * slr_c, 4)

    eff_cover_pct = round(min(100.0, flat_res_pct + (green_cov or 0.0) * (1.0 - flat_res_pct / 100.0)), 1)
    if residue_cov is not None and green_cov is not None:
        cover_source = "Sentinel-2/HLS (SLR_f vía NDTI SWIR × SLR_c vía NDVI verde)"
    elif residue_cov is not None:
        cover_source = "Sentinel-2/HLS (SLR_f vía NDTI SWIR)"
    elif declared_residue_pct is not None:
        cover_source = "Rastrojo declarado (SLR_f) × NDVI verde (SLR_c)"
    elif green_cov is not None:
        cover_source = "Solo NDVI verde (SLR_c; sin dato NDTI SWIR para rastrojo seco)"
    else:
        cover_source = "sin_dato_cobertura"

    yearly_results: list[dict[str, Any]] = []
    for y in sorted(hourly_by_year.keys()):
        ws_y, _ = hourly_by_year[y]
        wf_y_res = compute_hourly_wind_factor_wf(ws_y, soil_wetness_factor=sw_used)
        if wf_y_res["status"] != "ok":
            continue
        wf_y = float(wf_y_res["wf"])
        sl_y, _, _ = _sl_from_product(wf_y * ef * scf * k_prime * cog, eff_length_m)
        yearly_results.append({
            "anio": y,
            "wf": wf_y,
            "pct_horas_erosivas": wf_y_res["pct_horas_erosivas"],
            "u2_max_ms": wf_y_res["u2_max_ms"],
            "perdida_t_ha": sl_y,
        })

    wf_mean = round(sum(r["wf"] for r in yearly_results) / len(yearly_results), 3)
    sl_t_ha, q_max, s_c = _sl_from_product(wf_mean * ef * scf * k_prime * cog, eff_length_m)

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
    deficit_pct = round(max(0.0, cov_min_pct - eff_cover_pct), 1)
    tolerable = float(SUPUESTO_RWEQ_PERDIDA_TOLERABLE_T_HA_ANIO.valor)

    return {
        "status": "ok",
        "metodo": "RWEQ (Fryrear et al., 1998; GIS-RWEQ ESDAC)",
        "riesgo_eolico": riesgo,
        "perdida_potencial_t_ha_anio": sl_t_ha,
        "perdida_tolerable_t_ha_anio": tolerable,
        "supera_tolerable": sl_t_ha > tolerable,
        "factores": {
            "wf_climatologico": wf_mean,
            "sw": round(sw_used, 3),
            "sw_nota": sw_note,
            "ef": ef,
            "scf": scf,
            "k_prima": round(k_prime, 3),
            "slr_f": slr_f,
            "slr_s": slr_s,
            "slr_c": slr_c,
            "cog": cog,
            "q_max_kg_m": q_max,
            "longitud_critica_sc_m": s_c,
            "longitud_lote_m": eff_length_m,
            "longitud_metodo": length_method,
        },
        "viento": {
            "fuente": wind_source_label,
            "resolucion": wind_resolution_label,
            "anios_evaluados": len(yearly_results),
            "direccion_predominante_deg": dom_dir_deg,
            "resultados_por_anio": yearly_results,
        },
        "cobertura": {
            "cobertura_actual_pct": eff_cover_pct,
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
