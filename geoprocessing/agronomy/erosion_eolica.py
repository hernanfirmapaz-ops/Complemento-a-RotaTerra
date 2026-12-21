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

import calendar
import json
import logging
import math
import threading
from collections import defaultdict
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
    SUPUESTO_RWEQ_MIN_ANIOS_CLIMATOLOGIA,
    SUPUESTO_RWEQ_NDTI_COBERTURA_TOTAL,
    SUPUESTO_RWEQ_NDTI_SUELO_DESNUDO,
    SUPUESTO_RWEQ_NDVI_CANOPEO_CERRADO,
    SUPUESTO_RWEQ_NDVI_SUELO_DESNUDO,
    SUPUESTO_RWEQ_PERDIDA_TOLERABLE_TEMPORADA_T_HA,
    SUPUESTO_RWEQ_PERIODO_MODELADO,
    SUPUESTO_RWEQ_RUGOSIDAD_K_PRIMA_DEFECTO,
    SUPUESTO_RWEQ_SLR_S_SIN_DATO,
    SUPUESTO_RWEQ_UMBRALES_RIESGO_TEMPORADA_T_HA,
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

_PRELOAD_LOCK = threading.Lock()
_PRELOAD_JOBS: dict[tuple[float, float], dict[str, Any]] = {}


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


def compute_period_wind_factor_wf(
    hourly_ws10m_ms: list[float | None],
    *,
    n_days_in_period: int,
    threshold_2m_ms: float | None = None,
    soil_wetness_factor: float | None = None,
) -> dict[str, Any]:
    """Calcula WF de RWEQ para un período (Fryrear et al. 1998: Wf = Σ u2(u2-ut)² · Nd / N · ρ/g · SW)."""
    u_t = float(threshold_2m_ms if threshold_2m_ms is not None else SUPUESTO_RWEQ_VELOCIDAD_UMBRAL_2M_MS.valor)
    sw = float(
        soil_wetness_factor
        if soil_wetness_factor is not None
        else SUPUESTO_RWEQ_FACTOR_HUMEDAD_SW_CONSERVADOR.valor
    )
    valid = [float(u) for u in hourly_ws10m_ms if u is not None and not math.isnan(u) and u >= 0.0]
    if not valid or n_days_in_period <= 0:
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

    n_obs = len(valid)
    wf_raw = power_sum * (float(n_days_in_period) / float(n_obs))
    rho_over_g = _AIR_DENSITY_KG_M3 / _GRAVITY_M_S2
    wf = wf_raw * rho_over_g * max(0.0, min(1.0, sw))
    return {
        "status": "ok",
        "n_horas": n_obs,
        "n_dias_periodo": int(n_days_in_period),
        "horas_sobre_umbral": n_over,
        "pct_horas_erosivas": round(100.0 * n_over / n_obs, 1),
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
    *,
    cache_only: bool = False,
) -> dict[int, tuple[list[float], list[float]]] | None:
    m_start = min(months)
    m_end = max(months)
    last_day = calendar.monthrange(year, m_end)[1]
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
        if cache_only:
            return None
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
    by_month: dict[int, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for k, ws_v in ws_map.items():
        wd_v = wd_map.get(k)
        if ws_v is not None and float(ws_v) > -900.0 and wd_v is not None and float(wd_v) > -900.0:
            # Clave YYYYMMDDHH
            m_num = int(str(k)[4:6]) if len(str(k)) >= 6 else m_start
            if m_num in months:
                by_month[m_num][0].append(float(ws_v))
                by_month[m_num][1].append(float(wd_v))
    if not by_month:
        return None
    return dict(by_month)


def fetch_nasa_power_hourly_climatology(
    lon: float,
    lat: float,
    *,
    years: list[int] | None = None,
    critical_months: tuple[int, ...] | None = None,
    cache_dir: Path | None = None,
    cache_only: bool = True,
) -> dict[str, Any] | None:
    """Lee (o descarga si ``cache_only=False``) climatología multi-anual mensual de viento horario."""
    eff_months = tuple(critical_months or SUPUESTO_RWEQ_MESES_CRITICOS.valor)
    n_years = int(SUPUESTO_RWEQ_ANIOS_CLIMATOLOGIA.valor)
    if years is None:
        end_y = datetime.now().year - 1
        years = list(range(end_y - n_years + 1, end_y + 1))

    eff_cache = cache_dir or WIND_CACHE_DIR
    by_year_month: dict[int, dict[int, tuple[list[float], list[float]]]] = {}
    for y in years:
        res = _fetch_nasa_power_hourly_year(lon, lat, y, eff_months, eff_cache, cache_only=cache_only)
        if res is not None:
            by_year_month[y] = res

    min_years = min(len(years), int(SUPUESTO_RWEQ_MIN_ANIOS_CLIMATOLOGIA.valor))
    if not by_year_month or len(by_year_month) < min_years:
        return None

    return {
        "by_year_month": by_year_month,
        "years": sorted(by_year_month.keys()),
        "anios_disponibles": len(by_year_month),
        "anios_esperados": len(years),
        "critical_months": list(eff_months),
        "fuente": f"NASA POWER Hourly climatología {min(by_year_month)}–{max(by_year_month)} (meses {eff_months[0]}–{eff_months[-1]})",
        "resolucion": "~55 km (0,5° × 0,625°)",
    }


def get_wind_preload_status(lon: float, lat: float) -> dict[str, Any]:
    key = (round(float(lon), 2), round(float(lat), 2))
    with _PRELOAD_LOCK:
        return dict(_PRELOAD_JOBS.get(key, {"status": "no_iniciado"}))


def start_wind_preload_job(
    lon: float,
    lat: float,
    *,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Inicia en segundo plano la precarga en caché de la climatología horaria NASA POWER."""
    key = (round(float(lon), 2), round(float(lat), 2))
    with _PRELOAD_LOCK:
        existing = _PRELOAD_JOBS.get(key)
        if existing and existing.get("status") == "procesando":
            return dict(existing)
        _PRELOAD_JOBS[key] = {"status": "procesando"}

    def _worker() -> None:
        try:
            res = fetch_nasa_power_hourly_climatology(lon, lat, cache_dir=cache_dir, cache_only=False)
            with _PRELOAD_LOCK:
                _PRELOAD_JOBS[key] = {
                    "status": "completado" if res is not None else "sin_datos",
                    "anios": res["years"] if res is not None else [],
                }
        except Exception as exc:
            with _PRELOAD_LOCK:
                _PRELOAD_JOBS[key] = {"status": "error", "detalle": type(exc).__name__}

    threading.Thread(target=_worker, daemon=True).start()
    return {"status": "procesando"}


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
    hourly_by_year_month: dict[int, dict[int, tuple[list[float], list[float]]]] | None = None,
    geometry: dict[str, Any] | None = None,
    field_length_m: float | None = None,
    ndvi: float | None = None,
    ndti: float | None = None,
    declared_residue_pct: float | None = None,
    crop_code: str = "soja_maiz_sd_buena",
    roughness_k_prime: float | None = None,
    soil_wetness_factor: float | None = None,
    expected_years: int | None = None,
    wind_source_label: str = "NASA POWER Hourly (WS10M/WD10M→2 m)",
    wind_resolution_label: str = "~55 km (0,5° × 0,625°)",
) -> dict[str, Any]:
    """Calcula RWEQ por período mensual en la temporada crítica (meses 8–11) y suma la temporada."""
    if not hourly_by_year_month:
        return {
            "status": "sin_datos_viento",
            "riesgo_eolico": "sin_dato",
            "perdida_temporada_critica_t_ha": None,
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

    all_ws = [ws for y_map in hourly_by_year_month.values() for pair in y_map.values() for ws in pair[0]]
    all_wd = [wd for y_map in hourly_by_year_month.values() for pair in y_map.values() for wd in pair[1]]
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
    slr_s = float(SUPUESTO_RWEQ_SLR_S_SIN_DATO.valor)
    slr_s_note = "Sin medición de rastrojo en pie (tallos/ha); SLR_s = 1,0 (supuesto calibrable sin fuente)"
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
    for y in sorted(hourly_by_year_month.keys()):
        months_map = hourly_by_year_month[y]
        year_sl_sum = 0.0
        year_wf_sum = 0.0
        n_periods = 0
        max_u2_y = 0.0
        for m in sorted(months_map.keys()):
            ws_m, _ = months_map[m]
            nd = calendar.monthrange(y, m)[1]
            wf_m_res = compute_period_wind_factor_wf(ws_m, n_days_in_period=nd, soil_wetness_factor=sw_used)
            if wf_m_res["status"] != "ok":
                continue
            wf_m = float(wf_m_res["wf"])
            sl_m, _, _ = _sl_from_product(wf_m * ef * scf * k_prime * cog, eff_length_m)
            year_sl_sum += sl_m
            year_wf_sum += wf_m
            n_periods += 1
            if wf_m_res["u2_max_ms"] is not None:
                max_u2_y = max(max_u2_y, float(wf_m_res["u2_max_ms"]))

        if n_periods == 0:
            continue
        yearly_results.append({
            "anio": y,
            "periodos_evaluados": n_periods,
            "wf_acumulado_temporada": round(year_wf_sum, 3),
            "u2_max_ms": round(max_u2_y, 2),
            "perdida_temporada_t_ha": round(year_sl_sum, 2),
        })

    if not yearly_results:
        return {
            "status": "sin_datos_viento",
            "riesgo_eolico": "sin_dato",
            "perdida_temporada_critica_t_ha": None,
            "nota": "Ningún año de la serie tuvo períodos válidos de viento para calcular RWEQ.",
        }

    sl_season_mean = round(sum(r["perdida_temporada_t_ha"] for r in yearly_results) / len(yearly_results), 2)
    wf_season_mean = round(sum(r["wf_acumulado_temporada"] for r in yearly_results) / len(yearly_results), 3)

    cuts = SUPUESTO_RWEQ_UMBRALES_RIESGO_TEMPORADA_T_HA.valor
    if sl_season_mean < float(cuts["bajo"]):
        riesgo = "bajo"
    elif sl_season_mean < float(cuts["moderado"]):
        riesgo = "moderado"
    elif sl_season_mean < float(cuts["alto"]):
        riesgo = "alto"
    else:
        riesgo = "critico"

    cov_sup = SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO.get(crop_code)
    if cov_sup is None:
        raise ValueError(
            f"crop_code inválido '{crop_code}'. Valores válidos: {sorted(SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO.keys())}"
        )
    cov_min_pct = float(cov_sup.valor)
    deficit_pct = round(max(0.0, cov_min_pct - eff_cover_pct), 1)
    tolerable = float(SUPUESTO_RWEQ_PERDIDA_TOLERABLE_TEMPORADA_T_HA.valor)
    umbrales_nota = (
        "mismos valores que la versión anual previa; pasaron a temporada sin recalibrar; "
        "pendiente calibración con ensayos INTA San Luis (J. C. Colazo)"
    )
    n_eval = len(yearly_results)
    n_exp = int(expected_years) if expected_years is not None else n_eval
    if n_eval < n_exp:
        notes.append(f"Climatología parcial en caché: {n_eval}/{n_exp} años evaluados.")

    return {
        "status": "ok",
        "metodo": f"RWEQ por período {SUPUESTO_RWEQ_PERIODO_MODELADO.valor} (Fryrear et al., 1998; GIS-RWEQ ESDAC)",
        "riesgo_eolico": riesgo,
        "perdida_temporada_critica_t_ha": sl_season_mean,
        "perdida_tolerable_temporada_t_ha": tolerable,
        "supera_tolerable": sl_season_mean > tolerable,
        "umbrales_nota": umbrales_nota,
        "factores": {
            "wf_acumulado_temporada": wf_season_mean,
            "sw": round(sw_used, 3),
            "sw_nota": sw_note,
            "ef": ef,
            "scf": scf,
            "k_prima": round(k_prime, 3),
            "slr_f": slr_f,
            "slr_s": slr_s,
            "slr_s_nota": slr_s_note,
            "slr_c": slr_c,
            "cog": cog,
            "longitud_lote_m": eff_length_m,
            "longitud_metodo": length_method,
        },
        "viento": {
            "fuente": wind_source_label,
            "resolucion": wind_resolution_label,
            "anios_evaluados": n_eval,
            "anios_esperados": n_exp,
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
