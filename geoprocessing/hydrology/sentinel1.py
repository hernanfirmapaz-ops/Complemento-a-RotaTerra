"""Evidencia radar Sentinel-1 (CDSE) para anegamientos efímeros en F_agua (Spec 036, Refs #41).

Características operativas:
- Colección oficial CDSE: ``sentinel-1-grd`` (modo IW, producto GRDH, polarización dual VV + VH,
  espaciado de píxel 10 m, resolución nativa 20 × 22 m).
- Un único coeficiente de retrodispersión en todo el flujo: ``SIGMA0_ELLIPSOID`` con
  ``orthorectify=True`` sobre ``COPERNICUS_30`` (sin mezclar con GAMMA0_TERRAIN).
- Autenticación OAuth2 ``client_credentials`` leyendo únicamente las variables de entorno
  ``CDSE_CLIENT_ID`` y ``CDSE_CLIENT_SECRET``, con reúso en memoria del token vigente y
  degradación limpia a ``"sin dato Sentinel-1"`` ante ausencia de claves, HTTP 429 o fallas.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np

from geoprocessing.rainfall.rem_sanluis import REM_ATTRIBUTION
from geoprocessing.supuestos import (
    SUPUESTO_CDSE_CUPO_MENSUAL_PU,
    SUPUESTO_CDSE_CUPO_MENSUAL_SOLICITUDES,
    SUPUESTO_S1_AREA_MIN_AGUA_M2,
    SUPUESTO_S1_DELTA_VV_CAIDA_MIN_DB,
    SUPUESTO_S1_DIAS_BUSQUEDA_BASE_SECA,
    SUPUESTO_S1_ESCENAS_BASE_SECA,
    SUPUESTO_S1_PENDIENTE_MAX_AGUA_PCT,
    SUPUESTO_S1_SIGMA0_VV_MAX_AGUA_DB,
    SUPUESTO_S1_VENTANA_HORAS,
    SUPUESTO_S1_VENTANA_SPECKLE_PX,
    SUPUESTO_S1_VV_AGUA_PERMANENTE_DB,
)

logger = logging.getLogger(__name__)

CDSE_TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CDSE_STAC_SEARCH_URL = "https://stac.dataspace.copernicus.eu/v1/search"
CDSE_PROCESS_API_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"

S1_COLLECTION = "sentinel-1-grd"
S1_BACKSCATTER_COEFF = "SIGMA0_ELLIPSOID"
S1_ORTHORECTIFY = True
S1_DEM_INSTANCE = "COPERNICUS_30"
S1_POLARIZATIONS = ("VV", "VH")
S1_PIXEL_SPACING_M = 10.0

CDSE_MIN_PU_PER_REQUEST = 0.005
CDSE_PU_BASE_PIXELS = 512 * 512
CDSE_PU_MIN_AREA_FACTOR = 0.01
CDSE_PROCESS_MAX_DIM_PX = 2500  # Tope máximo de píxeles por lado por solicitud en CDSE Process API


def resolve_cdse_monthly_limits(
    *,
    monthly_requests_limit: int | None = None,
    monthly_pu_limit: float | None = None,
) -> tuple[int, float]:
    """Resuelve los topes mensuales configurables de solicitudes y PU (env o supuestos)."""
    if monthly_requests_limit is not None:
        req_lim = max(1, int(monthly_requests_limit))
    else:
        env_req = os.environ.get("CDSE_CUPO_SOLICITUDES_MES", "").strip()
        req_lim = max(1, int(env_req)) if env_req else int(SUPUESTO_CDSE_CUPO_MENSUAL_SOLICITUDES.valor)

    if monthly_pu_limit is not None:
        pu_lim = max(1.0, float(monthly_pu_limit))
    else:
        env_pu = os.environ.get("CDSE_CUPO_PU_MES", "").strip()
        pu_lim = max(1.0, float(env_pu)) if env_pu else float(SUPUESTO_CDSE_CUPO_MENSUAL_PU.valor)

    return req_lim, pu_lim

SIN_DATO_SENTINEL1 = "sin dato Sentinel-1"

_TOKEN_EXPIRY_MARGIN_S = 30.0
_TOKEN_DEFAULT_TTL_S = 600.0
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}

S1_EVALSCRIPT_SIGMA0 = """//VERSION=3
function setup() {
  return {
    input: [{
      bands: ["VV", "VH", "dataMask"],
      units: "LINEAR_POWER"
    }],
    output: {
      bands: 3,
      sampleType: "FLOAT32"
    }
  };
}

function evaluatePixel(sample) {
  return [sample.VV, sample.VH, sample.dataMask];
}
"""


def clear_cdse_token_cache() -> None:
    """Limpia el caché en memoria del token OAuth2 (útil para tests)."""
    _TOKEN_CACHE.clear()


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _credential_cache_key(client_id: str, client_secret: str) -> str:
    digest = hashlib.sha256(f"{client_id}:{client_secret}".encode("utf-8")).hexdigest()
    return digest[:16]


def get_cdse_credentials_from_env() -> tuple[str, str] | None:
    """Lee CDSE_CLIENT_ID y CDSE_CLIENT_SECRET exclusivamente desde variables de entorno."""
    cid = (os.environ.get("CDSE_CLIENT_ID") or "").strip()
    csec = (os.environ.get("CDSE_CLIENT_SECRET") or "").strip()
    if not cid or not csec:
        return None
    return cid, csec


def get_cdse_access_token(
    *,
    timeout_s: float = 20.0,
    now_fn: Callable[[], float] = time.monotonic,
) -> tuple[str | None, str | None]:
    """Obtiene y reutiliza el token OAuth2 client_credentials de CDSE sin exponer secretos.

    Retorna ``(access_token, motivo_error)``.
    """
    creds = get_cdse_credentials_from_env()
    if creds is None:
        return None, f"{SIN_DATO_SENTINEL1} (faltan CDSE_CLIENT_ID / CDSE_CLIENT_SECRET)"

    cid, csec = creds
    cache_key = _credential_cache_key(cid, csec)
    now = float(now_fn())
    cached = _TOKEN_CACHE.get(cache_key)
    if cached is not None:
        token, exp_mono = cached
        if now < (exp_mono - _TOKEN_EXPIRY_MARGIN_S):
            return token, None

    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": cid,
        "client_secret": csec,
    }).encode("utf-8")
    req = urllib.request.Request(
        CDSE_TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Complemento-RotaTerra/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 429:
            retry_after = err.headers.get("Retry-After") if err.headers else None
            extra = f" (Retry-After={retry_after})" if retry_after else ""
            logger.warning("CDSE OAuth2 devolvió HTTP 429 al solicitar token%s.", extra)
            return None, f"{SIN_DATO_SENTINEL1} (HTTP 429 límite de tokens CDSE)"
        logger.warning("CDSE OAuth2 devolvió HTTP %s al solicitar token.", err.code)
        return None, f"{SIN_DATO_SENTINEL1} (HTTP {err.code} en autenticación CDSE)"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
        logger.warning("Error de red/parseo solicitando token OAuth2 CDSE: %s", type(err).__name__)
        return None, f"{SIN_DATO_SENTINEL1} (error de conexión OAuth2 CDSE)"

    access_token = str(payload.get("access_token") or "").strip()
    if not access_token:
        logger.warning("Respuesta OAuth2 CDSE sin access_token.")
        return None, f"{SIN_DATO_SENTINEL1} (respuesta OAuth2 sin token)"

    expires_in = float(payload.get("expires_in") or _TOKEN_DEFAULT_TTL_S)
    _TOKEN_CACHE[cache_key] = (access_token, now + max(1.0, expires_in))
    return access_token, None


def compute_process_api_dimensions(
    bbox_wgs84: tuple[float, float, float, float],
    *,
    pixel_m: float = S1_PIXEL_SPACING_M,
    max_dim_px: int = CDSE_PROCESS_MAX_DIM_PX,
) -> tuple[int, int]:
    """Calcula ``(width, height)`` desde el bbox WGS84 para obtener píxeles de ``pixel_m`` (con tope ``max_dim_px``)."""
    min_lon, min_lat, max_lon, max_lat = (float(x) for x in bbox_wgs84)
    mid_lat_rad = math.radians((min_lat + max_lat) / 2.0)
    cos_lat = max(0.1, abs(math.cos(mid_lat_rad)))
    width_m = max(float(pixel_m), abs(max_lon - min_lon) * 111_320.0 * cos_lat)
    height_m = max(float(pixel_m), abs(max_lat - min_lat) * 110_574.0)

    raw_w = max(1, int(math.ceil(width_m / float(pixel_m))))
    raw_h = max(1, int(math.ceil(height_m / float(pixel_m))))
    peak = max(raw_w, raw_h)
    if peak > int(max_dim_px):
        scale = float(max_dim_px) / float(peak)
        raw_w = max(1, int(round(raw_w * scale)))
        raw_h = max(1, int(round(raw_h * scale)))
    return raw_w, raw_h


def estimate_cdse_quota_consumption(
    area_ha: float,
    *,
    n_event_scenes: int = 1,
    n_dry_baseline_scenes: int | None = None,
    pixel_m: float = S1_PIXEL_SPACING_M,
    bbox_wgs84: tuple[float, float, float, float] | None = None,
    width_px: int | None = None,
    height_px: int | None = None,
    monthly_requests_limit: int | None = None,
    monthly_pu_limit: float | None = None,
) -> dict[str, Any]:
    """Calcula el consumo por lote en SOLICITUDES y Processing Units (PU) contra el cupo configurable CDSE."""
    req_limit, pu_limit = resolve_cdse_monthly_limits(
        monthly_requests_limit=monthly_requests_limit,
        monthly_pu_limit=monthly_pu_limit,
    )
    n_dry = (
        int(n_dry_baseline_scenes)
        if n_dry_baseline_scenes is not None
        else int(SUPUESTO_S1_ESCENAS_BASE_SECA.valor)
    )
    n_ev = max(0, int(n_event_scenes))
    solicitudes_totales = n_ev + max(0, n_dry)

    if (width_px is None or height_px is None) and bbox_wgs84 is not None:
        calc_w, calc_h = compute_process_api_dimensions(bbox_wgs84, pixel_m=pixel_m)
        eff_w = int(width_px) if width_px is not None else calc_w
        eff_h = int(height_px) if height_px is not None else calc_h
    else:
        eff_w = int(width_px) if width_px is not None else None
        eff_h = int(height_px) if height_px is not None else None

    if eff_w is not None and eff_h is not None:
        n_pixels = float(max(1, eff_w) * max(1, eff_h))
    else:
        area_m2 = max(0.0, float(area_ha)) * 10_000.0
        n_pixels = area_m2 / max(1.0, float(pixel_m) ** 2)

    area_factor = max(CDSE_PU_MIN_AREA_FACTOR, n_pixels / float(CDSE_PU_BASE_PIXELS))

    # 2 bandas (VV, VH; dataMask no cuenta), FLOAT32 (x2), orthorectify=true (x2), mínimo 0.005 PU
    bands_factor = 2.0 / 3.0
    format_factor = 2.0
    ortho_factor = 2.0
    pu_raw = area_factor * bands_factor * format_factor * ortho_factor
    pu_por_solicitud = round(max(CDSE_MIN_PU_PER_REQUEST, pu_raw), 4)
    pu_totales = round(pu_por_solicitud * solicitudes_totales, 4)

    frac_req = solicitudes_totales / float(req_limit)
    frac_pu = pu_totales / float(pu_limit)
    factor_limitante = "solicitudes" if frac_req >= frac_pu else "processing_units"

    return {
        "area_ha": round(float(area_ha), 2),
        "width_px": eff_w,
        "height_px": eff_h,
        "tope_dim_px": CDSE_PROCESS_MAX_DIM_PX,
        "n_escenas_evento": n_ev,
        "n_escenas_base_seca": max(0, n_dry),
        "solicitudes_process_api": solicitudes_totales,
        "pu_por_solicitud": pu_por_solicitud,
        "pu_minimo_por_solicitud": CDSE_MIN_PU_PER_REQUEST,
        "pu_totales": pu_totales,
        "cuota_mensual_solicitudes": req_limit,
        "cuota_mensual_pu": pu_limit,
        "max_eventos_lote_mes_por_solicitudes": (
            req_limit // solicitudes_totales if solicitudes_totales > 0 else None
        ),
        "factor_limitante": factor_limitante,
    }


def search_sentinel1_passes(
    bbox_wgs84: tuple[float, float, float, float],
    start_iso: str,
    end_iso: str,
    *,
    limit: int = 50,
    timeout_s: float = 20.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Consulta pasadas Sentinel-1 IW GRDH (VV+VH) en CDSE STAC API y retorna también la consulta exacta."""
    query_payload = {
        "collections": [S1_COLLECTION],
        "bbox": [round(float(x), 6) for x in bbox_wgs84],
        "datetime": f"{start_iso}/{end_iso}",
        "limit": int(limit),
    }
    stac_meta = {
        "endpoint": CDSE_STAC_SEARCH_URL,
        "payload": query_payload,
        "status": "ok",
    }

    req = urllib.request.Request(
        CDSE_STAC_SEARCH_URL,
        data=json.dumps(query_payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Complemento-RotaTerra/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as err:
        stac_meta["status"] = f"error:{type(err).__name__}"
        logger.warning("Error consultando CDSE STAC Sentinel-1: %s", type(err).__name__)
        return [], stac_meta

    passes: list[dict[str, Any]] = []
    for feat in data.get("features") or []:
        fid = str(feat.get("id") or "")
        props = feat.get("properties") or {}
        dt_str = props.get("datetime")
        pols = [str(p).upper() for p in (props.get("sar:polarizations") or [])]
        if not dt_str or "_IW_GRDH_" not in fid:
            continue
        if "VV" not in pols or "VH" not in pols:
            continue
        passes.append({
            "id": fid,
            "datetime": str(dt_str),
            "platform": str(props.get("platform") or ""),
            "orbit_state": str(props.get("sat:orbit_state") or ""),
            "relative_orbit": props.get("sat:relative_orbit"),
            "polarizations": pols,
        })

    passes.sort(key=lambda p: p["datetime"])
    stac_meta["total_iw_grdh_vv_vh"] = len(passes)
    return passes, stac_meta


def select_closest_pass_48h(
    passes: list[dict[str, Any]],
    rain_dt_iso: str,
    *,
    window_hours: float | None = None,
) -> dict[str, Any] | None:
    """Elige la pasada más cercana dentro de ±48 h (ascendente o descendente), priorizando post-lluvia."""
    rain_dt = _parse_iso_utc(rain_dt_iso)
    half_h = float(window_hours if window_hours is not None else SUPUESTO_S1_VENTANA_HORAS.valor)
    half_td = timedelta(hours=half_h)

    post_candidates: list[tuple[float, dict[str, Any]]] = []
    pre_candidates: list[tuple[float, dict[str, Any]]] = []

    for p in passes:
        p_dt = _parse_iso_utc(str(p["datetime"]))
        delta = p_dt - rain_dt
        if timedelta(0) < delta <= half_td:
            post_candidates.append((abs(delta.total_seconds()), {**p, "delta_horas": round(delta.total_seconds() / 3600.0, 2), "posicion": "post_lluvia"}))
        elif -half_td <= delta <= timedelta(0):
            pre_candidates.append((abs(delta.total_seconds()), {**p, "delta_horas": round(delta.total_seconds() / 3600.0, 2), "posicion": "pre_lluvia"}))

    if post_candidates:
        post_candidates.sort(key=lambda item: item[0])
        return post_candidates[0][1]
    if pre_candidates:
        pre_candidates.sort(key=lambda item: item[0])
        return pre_candidates[0][1]
    return None


def select_dry_baseline_passes(
    passes: list[dict[str, Any]],
    rain_dt_iso: str,
    *,
    n_scenes: int | None = None,
    window_hours: float | None = None,
) -> list[dict[str, Any]]:
    """Selecciona exactamente hasta N escenas previas (antes de t_lluvia - 48 h) para línea base seca."""
    rain_dt = _parse_iso_utc(rain_dt_iso)
    half_h = float(window_hours if window_hours is not None else SUPUESTO_S1_VENTANA_HORAS.valor)
    cutoff = rain_dt - timedelta(hours=half_h)
    target_n = max(1, int(n_scenes if n_scenes is not None else SUPUESTO_S1_ESCENAS_BASE_SECA.valor))

    prior = [p for p in passes if _parse_iso_utc(str(p["datetime"])) < cutoff]
    prior.sort(key=lambda p: p["datetime"], reverse=True)
    return prior[:target_n]


def linear_power_to_db(linear_power: np.ndarray) -> np.ndarray:
    """Convierte potencia lineal de retrodispersión σ⁰ a decibeles: 10 * log10(linear)."""
    arr = np.asarray(linear_power, dtype=float)
    out = np.full(arr.shape, np.nan, dtype=float)
    valid = np.isfinite(arr) & (arr > 0.0)
    out[valid] = 10.0 * np.log10(arr[valid])
    return out


def _nan_median_speckle_filter(grid: np.ndarray, size: int) -> np.ndarray:
    arr = np.asarray(grid, dtype=float)
    if size <= 1 or arr.ndim != 2:
        return arr
    finite = np.isfinite(arr)
    if not np.any(finite):
        return arr
    pad = int(size) // 2
    padded = np.pad(arr, pad_width=pad, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (int(size), int(size)))
    flat = windows.reshape(arr.shape[0], arr.shape[1], -1)
    # Evitar RuntimeWarning cuando toda la ventana es NaN
    has_val = np.any(np.isfinite(flat), axis=-1)
    out = np.full(arr.shape, np.nan, dtype=float)
    if np.any(has_val):
        out[has_val] = np.nanmedian(flat[has_val], axis=-1)
    return np.where(finite, out, np.nan)


def _filter_connected_min_cells(mask: np.ndarray, min_cells: int) -> np.ndarray:
    """Filtra componentes 4-conectados con al menos ``min_cells`` píxeles en NumPy puro."""
    if min_cells <= 1:
        return mask.copy()
    ny, nx = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    out = np.zeros_like(mask, dtype=bool)
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        comp: list[tuple[int, int]] = []
        stack = [(y0, x0)]
        visited[y0, x0] = True
        while stack:
            cy, cx = stack.pop()
            comp.append((cy, cx))
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny_i, nx_i = cy + dy, cx + dx
                if 0 <= ny_i < ny and 0 <= nx_i < nx and mask[ny_i, nx_i] and not visited[ny_i, nx_i]:
                    visited[ny_i, nx_i] = True
                    stack.append((ny_i, nx_i))
        if len(comp) >= min_cells:
            for cy, cx in comp:
                out[cy, cx] = True
    return out


def detect_sentinel1_water_mask(
    vv_post_db: np.ndarray,
    *,
    vv_dry_median_db: np.ndarray | None = None,
    slope_pct: np.ndarray | None = None,
    valid_mask: np.ndarray | None = None,
    pixel_size_m: float = S1_PIXEL_SPACING_M,
    vv_max_agua_db: float | None = None,
    delta_vv_caida_min_db: float | None = None,
    vv_agua_permanente_db: float | None = None,
    pendiente_max_pct: float | None = None,
    speckle_px: int | None = None,
    area_min_m2: float | None = None,
) -> dict[str, Any]:
    """Detecta agua superficial en σ⁰_VV (dB) en 3 clases: agua_efimera, agua_permanente y seco_oscuro."""
    eff_vv_max = float(
        vv_max_agua_db if vv_max_agua_db is not None else SUPUESTO_S1_SIGMA0_VV_MAX_AGUA_DB.valor
    )
    eff_delta_min = float(
        delta_vv_caida_min_db
        if delta_vv_caida_min_db is not None
        else SUPUESTO_S1_DELTA_VV_CAIDA_MIN_DB.valor
    )
    eff_vv_perm = float(
        vv_agua_permanente_db
        if vv_agua_permanente_db is not None
        else SUPUESTO_S1_VV_AGUA_PERMANENTE_DB.valor
    )
    eff_slope_max = float(
        pendiente_max_pct if pendiente_max_pct is not None else SUPUESTO_S1_PENDIENTE_MAX_AGUA_PCT.valor
    )
    eff_speckle = max(1, int(speckle_px if speckle_px is not None else SUPUESTO_S1_VENTANA_SPECKLE_PX.valor))
    eff_area_min = float(area_min_m2 if area_min_m2 is not None else SUPUESTO_S1_AREA_MIN_AGUA_M2.valor)

    post_filt = _nan_median_speckle_filter(vv_post_db, eff_speckle)
    mask_valid = np.isfinite(post_filt)
    if valid_mask is not None:
        mask_valid = mask_valid & np.asarray(valid_mask, dtype=bool)
    if slope_pct is not None:
        slope_arr = np.asarray(slope_pct, dtype=float)
        mask_valid = mask_valid & np.isfinite(slope_arr) & (slope_arr <= eff_slope_max)

    if vv_dry_median_db is not None:
        dry_filt = _nan_median_speckle_filter(vv_dry_median_db, eff_speckle)
        delta_db = post_filt - dry_filt
        agua_efimera_raw = (
            mask_valid & (post_filt <= eff_vv_max) & np.isfinite(delta_db) & (delta_db <= eff_delta_min)
        )
        agua_permanente_raw = (
            mask_valid & (post_filt <= eff_vv_max) & np.isfinite(dry_filt) & (dry_filt <= eff_vv_perm)
        )
        water_raw = agua_efimera_raw | agua_permanente_raw
        seco_oscuro_mask = (
            mask_valid
            & np.isfinite(dry_filt)
            & (dry_filt <= eff_vv_max)
            & (dry_filt > eff_vv_perm)
            & (~water_raw)
        )
    else:
        agua_efimera_raw = mask_valid & (post_filt <= eff_vv_max)
        agua_permanente_raw = np.zeros_like(mask_valid, dtype=bool)
        water_raw = agua_efimera_raw
        seco_oscuro_mask = np.zeros_like(mask_valid, dtype=bool)

    cell_m2 = max(1.0, float(pixel_size_m) ** 2)
    min_cells = max(1, int(math.ceil(eff_area_min / cell_m2)))
    water_clean = _filter_connected_min_cells(water_raw, min_cells)
    agua_efimera_mask = water_clean & agua_efimera_raw
    agua_permanente_mask = water_clean & agua_permanente_raw & (~agua_efimera_raw)

    n_water_px = int(np.count_nonzero(water_clean))
    water_ha = round((n_water_px * cell_m2) / 10_000.0, 4)
    return {
        "water_mask": water_clean,
        "agua_efimera_mask": agua_efimera_mask,
        "agua_permanente_mask": agua_permanente_mask,
        "seco_oscuro_mask": seco_oscuro_mask,
        "water_pixels": n_water_px,
        "water_area_ha": water_ha,
        "agua_efimera_ha": round((int(np.count_nonzero(agua_efimera_mask)) * cell_m2) / 10_000.0, 4),
        "agua_permanente_ha": round((int(np.count_nonzero(agua_permanente_mask)) * cell_m2) / 10_000.0, 4),
        "seco_oscuro_ha": round((int(np.count_nonzero(seco_oscuro_mask)) * cell_m2) / 10_000.0, 4),
        "water_detected": n_water_px > 0,
        "backscatter_coeff": S1_BACKSCATTER_COEFF,
        "orthorectify": S1_ORTHORECTIFY,
        "dem_instance": S1_DEM_INSTANCE,
        "vv_max_agua_db": eff_vv_max,
        "delta_vv_caida_min_db": eff_delta_min,
        "vv_agua_permanente_db": eff_vv_perm,
        "pendiente_max_agua_pct": eff_slope_max,
    }


def fetch_sentinel1_sigma0_process_api(
    bbox_wgs84: tuple[float, float, float, float],
    scene_datetime_iso: str,
    out_tif: Path,
    *,
    width_px: int | None = None,
    height_px: int | None = None,
    pixel_m: float = S1_PIXEL_SPACING_M,
    timeout_s: float = 60.0,
) -> tuple[Path | None, str | None]:
    """Descarga un recorte GeoTIFF (VV, VH, dataMask) calibrado en SIGMA0_ELLIPSOID vía CDSE Process API."""
    token, auth_err = get_cdse_access_token(timeout_s=min(20.0, timeout_s))
    if token is None:
        return None, auth_err

    calc_w, calc_h = compute_process_api_dimensions(bbox_wgs84, pixel_m=pixel_m)
    eff_w = int(width_px) if width_px is not None else calc_w
    eff_h = int(height_px) if height_px is not None else calc_h

    dt = _parse_iso_utc(scene_datetime_iso)
    t_from = _format_iso_utc(dt - timedelta(minutes=30))
    t_to = _format_iso_utc(dt + timedelta(minutes=30))

    req_body = {
        "input": {
            "bounds": {
                "bbox": [float(x) for x in bbox_wgs84],
                "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
            },
            "data": [
                {
                    "type": S1_COLLECTION,
                    "dataFilter": {
                        "timeRange": {"from": t_from, "to": t_to},
                    },
                    "processing": {
                        "backCoeff": S1_BACKSCATTER_COEFF,
                        "orthorectify": S1_ORTHORECTIFY,
                        "demInstance": S1_DEM_INSTANCE,
                    },
                }
            ],
        },
        "output": {
            "width": eff_w,
            "height": eff_h,
            "responses": [
                {
                    "identifier": "default",
                    "format": {"type": "image/tiff"},
                }
            ],
        },
        "evalscript": S1_EVALSCRIPT_SIGMA0,
    }

    req = urllib.request.Request(
        CDSE_PROCESS_API_URL,
        data=json.dumps(req_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "image/tiff",
            "User-Agent": "Complemento-RotaTerra/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            tiff_bytes = resp.read()
    except urllib.error.HTTPError as err:
        if err.code == 429:
            logger.warning("CDSE Process API devolvió HTTP 429 (cupo/frecuencia excedida).")
            return None, f"{SIN_DATO_SENTINEL1} (HTTP 429 cupo/rate limit CDSE)"
        logger.warning("CDSE Process API devolvió HTTP %s.", err.code)
        return None, f"{SIN_DATO_SENTINEL1} (HTTP {err.code} CDSE Process API)"
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        logger.warning("Error de red en CDSE Process API: %s", type(err).__name__)
        return None, f"{SIN_DATO_SENTINEL1} (error de red CDSE)"

    out_tif.parent.mkdir(parents=True, exist_ok=True)
    out_tif.write_bytes(tiff_bytes)
    return out_tif, None


def build_process_api_scene_grid_loader(
    *,
    bbox_wgs84: tuple[float, float, float, float],
    target_shape: tuple[int, int],
    target_transform: Any,
    target_crs: Any,
    work_dir: Path,
    pixel_m: float = S1_PIXEL_SPACING_M,
    timeout_s: float = 60.0,
) -> tuple[Callable[[dict[str, Any]], tuple[np.ndarray | None, np.ndarray | None, str | None]], dict[str, int]]:
    """Construye un cargador Process API que descarga SIGMA0_ELLIPSOID (VV lineal -> dB) y lo reproyecta a la grilla DEM."""
    import rasterio
    from rasterio.warp import Resampling, reproject

    stats = {"solicitudes_ejecutadas": 0}
    scene_cache: dict[str, tuple[np.ndarray | None, np.ndarray | None, str | None]] = {}

    def _loader(pass_info: dict[str, Any]) -> tuple[np.ndarray | None, np.ndarray | None, str | None]:
        scene_id = str(pass_info.get("id") or pass_info.get("datetime") or "scene")
        if scene_id in scene_cache:
            return scene_cache[scene_id]

        safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in scene_id)
        out_tif = work_dir / f"s1_{safe_name}.tif"
        stats["solicitudes_ejecutadas"] += 1
        tif_path, err = fetch_sentinel1_sigma0_process_api(
            bbox_wgs84,
            str(pass_info["datetime"]),
            out_tif,
            pixel_m=pixel_m,
            timeout_s=timeout_s,
        )
        if tif_path is None:
            res = (None, None, err or SIN_DATO_SENTINEL1)
            scene_cache[scene_id] = res
            return res

        vv_dst = np.full(target_shape, np.nan, dtype=float)
        mask_dst = np.zeros(target_shape, dtype=np.uint8)
        with rasterio.open(tif_path) as src:
            reproject(
                source=rasterio.band(src, 1),
                destination=vv_dst,
                src_transform=src.transform,
                src_crs=src.crs,
                dst_transform=target_transform,
                dst_crs=target_crs,
                resampling=Resampling.bilinear,
                dst_nodata=np.nan,
            )
            if src.count >= 3:
                reproject(
                    source=rasterio.band(src, 3),
                    destination=mask_dst,
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=target_transform,
                    dst_crs=target_crs,
                    resampling=Resampling.nearest,
                    dst_nodata=0,
                )
            else:
                mask_dst = np.isfinite(vv_dst).astype(np.uint8)

        valid_mask = (mask_dst > 0) & np.isfinite(vv_dst) & (vv_dst > 0.0)
        vv_db = np.full(target_shape, np.nan, dtype=float)
        vv_db[valid_mask] = 10.0 * np.log10(np.maximum(vv_dst[valid_mask], 1e-12))

        res = (vv_db, valid_mask, None)
        scene_cache[scene_id] = res
        return res

    return _loader, stats


def evaluate_sentinel1_for_events(
    *,
    bbox_wgs84: tuple[float, float, float, float],
    area_ha: float,
    rain_events: list[dict[str, Any]],
    rem_station: dict[str, Any] | None = None,
    passes_loader: Callable[[tuple[float, float, float, float], str, str], tuple[list[dict[str, Any]], dict[str, Any]]] | None = None,
    scene_grid_loader: Callable[[dict[str, Any]], tuple[np.ndarray | None, np.ndarray | None, str | None]] | None = None,
    slope_pct: np.ndarray | None = None,
    pixel_size_m: float = S1_PIXEL_SPACING_M,
) -> dict[str, Any]:
    """Evalúa evidencia Sentinel-1 en ±48 h para una lista de eventos de lluvia REM con trazabilidad completa."""
    half_h = float(SUPUESTO_S1_VENTANA_HORAS.valor)
    dry_days = int(SUPUESTO_S1_DIAS_BUSQUEDA_BASE_SECA.valor)
    n_dry_target = int(SUPUESTO_S1_ESCENAS_BASE_SECA.valor)

    stac_fn = passes_loader or search_sentinel1_passes
    quota = estimate_cdse_quota_consumption(
        area_ha=area_ha,
        n_event_scenes=1,
        n_dry_baseline_scenes=n_dry_target,
        pixel_m=pixel_size_m,
        bbox_wgs84=bbox_wgs84,
    )

    eventos_eval: list[dict[str, Any]] = []
    stac_queries: list[dict[str, Any]] = []
    event_water_masks: list[np.ndarray] = []
    combined_water_mask: np.ndarray | None = None
    combined_valid_mask: np.ndarray | None = None
    combined_efimera_mask: np.ndarray | None = None
    combined_permanente_mask: np.ndarray | None = None
    combined_seco_oscuro_mask: np.ndarray | None = None
    seco_oscuro_count_grid: np.ndarray | None = None
    permanente_count_grid: np.ndarray | None = None
    efimera_count_grid: np.ndarray | None = None
    valid_image_count_grid: np.ndarray | None = None
    dry_median_samples: list[np.ndarray] = []
    n_con_pasada_48h = 0
    n_con_pasada_post_48h = 0
    n_escenas_cargadas = 0
    any_water_detected: bool | None = None
    motivos_sin_dato: list[str] = []

    for ev in rain_events:
        rain_dt_str = str(ev.get("fecha") or ev.get("datetime") or "")
        if not rain_dt_str:
            continue
        rain_dt = _parse_iso_utc(rain_dt_str if "T" in rain_dt_str else f"{rain_dt_str}T12:00:00Z")
        search_start = _format_iso_utc(rain_dt - timedelta(days=dry_days))
        search_end = _format_iso_utc(rain_dt + timedelta(hours=half_h))

        passes, stac_meta = stac_fn(bbox_wgs84, search_start, search_end)
        stac_queries.append(stac_meta)

        chosen = select_closest_pass_48h(passes, _format_iso_utc(rain_dt), window_hours=half_h)
        dry_passes = select_dry_baseline_passes(passes, _format_iso_utc(rain_dt), n_scenes=n_dry_target, window_hours=half_h)

        if chosen is None:
            eventos_eval.append({
                "fecha_lluvia": ev.get("fecha"),
                "precipitacion_mm": ev.get("precipitacion_mm"),
                "status": "sin_pasada_48h",
                "pasada_elegida": None,
                "n_base_seca": len(dry_passes),
            })
            continue

        n_con_pasada_48h += 1
        if chosen.get("posicion") != "post_lluvia":
            eventos_eval.append({
                "fecha_lluvia": ev.get("fecha"),
                "precipitacion_mm": ev.get("precipitacion_mm"),
                "status": "solo_pasada_previa_48h",
                "pasada_elegida": chosen,
                "n_base_seca": len(dry_passes),
            })
            motivos_sin_dato.append("solo pasada previa en [-48 h, 0]")
            continue

        n_con_pasada_post_48h += 1
        if scene_grid_loader is None:
            token, auth_err = get_cdse_access_token()
            if token is None:
                motivo = auth_err or SIN_DATO_SENTINEL1
                motivos_sin_dato.append(motivo)
                eventos_eval.append({
                    "fecha_lluvia": ev.get("fecha"),
                    "precipitacion_mm": ev.get("precipitacion_mm"),
                    "status": "sin_dato_sentinel1",
                    "motivo": motivo,
                    "pasada_elegida": chosen,
                    "n_base_seca": len(dry_passes),
                })
                continue
            motivo = f"{SIN_DATO_SENTINEL1} (descarga directa sin loader asignado)"
            motivos_sin_dato.append(motivo)
            eventos_eval.append({
                "fecha_lluvia": ev.get("fecha"),
                "precipitacion_mm": ev.get("precipitacion_mm"),
                "status": "sin_dato_sentinel1",
                "motivo": motivo,
                "pasada_elegida": chosen,
                "n_base_seca": len(dry_passes),
            })
            continue

        n_escenas_cargadas += 1
        vv_post_db, valid_post, err_post = scene_grid_loader(chosen)
        if vv_post_db is None or err_post is not None:
            motivo = err_post or SIN_DATO_SENTINEL1
            motivos_sin_dato.append(motivo)
            eventos_eval.append({
                "fecha_lluvia": ev.get("fecha"),
                "precipitacion_mm": ev.get("precipitacion_mm"),
                "status": "sin_dato_sentinel1",
                "motivo": motivo,
                "pasada_elegida": chosen,
                "n_base_seca": len(dry_passes),
            })
            continue

        dry_stacks: list[np.ndarray] = []
        for dp in dry_passes:
            n_escenas_cargadas += 1
            vv_d, _, err_d = scene_grid_loader(dp)
            if vv_d is not None and err_d is None:
                dry_stacks.append(vv_d)
        vv_dry_med = np.nanmedian(np.stack(dry_stacks, axis=0), axis=0) if dry_stacks else None

        det = detect_sentinel1_water_mask(
            vv_post_db,
            vv_dry_median_db=vv_dry_med,
            slope_pct=slope_pct,
            valid_mask=valid_post,
            pixel_size_m=pixel_size_m,
        )
        detected = bool(det["water_detected"])
        ev_mask = np.asarray(det["water_mask"], dtype=bool)
        ev_valid = np.asarray(valid_post, dtype=bool) if valid_post is not None else np.ones_like(ev_mask, dtype=bool)
        ev_efi = np.asarray(det["agua_efimera_mask"], dtype=bool)
        ev_perm = np.asarray(det["agua_permanente_mask"], dtype=bool)
        ev_seco = np.asarray(det["seco_oscuro_mask"], dtype=bool)
        event_water_masks.append(ev_mask)
        combined_water_mask = ev_mask.copy() if combined_water_mask is None else (combined_water_mask | ev_mask)
        combined_valid_mask = ev_valid.copy() if combined_valid_mask is None else (combined_valid_mask | ev_valid)
        combined_efimera_mask = ev_efi.copy() if combined_efimera_mask is None else (combined_efimera_mask | ev_efi)
        combined_permanente_mask = (
            ev_perm.copy() if combined_permanente_mask is None else (combined_permanente_mask | ev_perm)
        )
        combined_seco_oscuro_mask = (
            ev_seco.copy() if combined_seco_oscuro_mask is None else (combined_seco_oscuro_mask | ev_seco)
        )
        seco_oscuro_count_grid = (
            ev_seco.astype(np.int32)
            if seco_oscuro_count_grid is None
            else (seco_oscuro_count_grid + ev_seco.astype(np.int32))
        )
        permanente_count_grid = (
            ev_perm.astype(np.int32)
            if permanente_count_grid is None
            else (permanente_count_grid + ev_perm.astype(np.int32))
        )
        efimera_count_grid = (
            ev_efi.astype(np.int32)
            if efimera_count_grid is None
            else (efimera_count_grid + ev_efi.astype(np.int32))
        )
        valid_image_count_grid = (
            ev_valid.astype(np.int32)
            if valid_image_count_grid is None
            else (valid_image_count_grid + ev_valid.astype(np.int32))
        )
        if vv_dry_med is not None:
            dry_median_samples.append(vv_dry_med)
        any_water_detected = detected if any_water_detected is None else (any_water_detected or detected)
        eventos_eval.append({
            "fecha_lluvia": ev.get("fecha"),
            "precipitacion_mm": ev.get("precipitacion_mm"),
            "status": "ok",
            "water_detected": detected,
            "water_area_ha": det["water_area_ha"],
            "agua_permanente_ha": det["agua_permanente_ha"],
            "agua_efimera_ha": det["agua_efimera_ha"],
            "pasada_elegida": chosen,
            "n_base_seca": len(dry_stacks),
        })

    if any_water_detected is not None:
        status = "ok"
        nota = f"Evaluado Sentinel-1 ({S1_BACKSCATTER_COEFF}, {n_con_pasada_post_48h} evento(s) con pasada +48 h)."
    elif motivos_sin_dato:
        status = "sin_dato_sentinel1"
        nota = motivos_sin_dato[0]
    else:
        status = "sin_pasada_48h"
        nota = f"{SIN_DATO_SENTINEL1} (sin pasada en +48 h para los eventos consultados)"

    pu_consumidos = round(n_escenas_cargadas * float(quota["pu_por_solicitud"]), 4)
    return {
        "status": status,
        "sentinel1_water_detected": any_water_detected,
        "nota": nota,
        "backscatter_coeff": S1_BACKSCATTER_COEFF,
        "orthorectify": S1_ORTHORECTIFY,
        "dem_instance": S1_DEM_INSTANCE,
        "n_eventos_consultados": len(rain_events),
        "n_eventos_con_pasada_48h": n_con_pasada_48h,
        "n_eventos_con_pasada_post_48h": n_con_pasada_post_48h,
        "solicitudes_consumidas": n_escenas_cargadas,
        "pu_consumidos": pu_consumidos,
        "consumo_cuota": quota,
        "rem_estacion": rem_station,
        "rem_atribucion": REM_ATTRIBUTION,
        "stac_consultas": stac_queries,
        "eventos": eventos_eval,
        "event_water_masks": event_water_masks,
        "combined_water_mask": combined_water_mask,
        "combined_valid_mask": combined_valid_mask,
        "combined_efimera_mask": combined_efimera_mask,
        "combined_permanente_mask": combined_permanente_mask,
        "combined_seco_oscuro_mask": combined_seco_oscuro_mask,
        "seco_oscuro_count_grid": seco_oscuro_count_grid,
        "permanente_count_grid": permanente_count_grid,
        "efimera_count_grid": efimera_count_grid,
        "valid_image_count_grid": valid_image_count_grid,
        "vv_dry_median_db": (
            np.nanmedian(np.stack(dry_median_samples, axis=0), axis=0) if dry_median_samples else None
        ),
    }


S1_CAPA_INFORMATIVA_NOTA = (
    "Observación satelital, no validada en campo; no modifica la probabilidad de anegamiento"
)


def is_s1_informative_layer_enabled() -> bool:
    """Feature flag ``S1_CAPA_INFORMATIVA`` (por defecto apagada)."""
    return os.environ.get("S1_CAPA_INFORMATIVA", "").strip().lower() in ("1", "true", "yes", "on")


def build_sentinel1_informative_layer(
    s1_eval: dict[str, Any] | None,
    *,
    force_enable: bool = False,
) -> dict[str, Any]:
    """Construye la capa informativa aparte 'Agua vista por Sentinel-1' sin alterar métricas del lote (D-014)."""
    if not (force_enable or is_s1_informative_layer_enabled()):
        return {
            "habilitada": False,
            "titulo": "Agua vista por Sentinel-1",
            "nota": "Capa informativa Sentinel-1 desactivada (S1_CAPA_INFORMATIVA apagada).",
        }

    if not s1_eval or s1_eval.get("status") != "ok":
        return {
            "habilitada": True,
            "status": "sin_dato",
            "titulo": "Agua vista por Sentinel-1",
            "nota": S1_CAPA_INFORMATIVA_NOTA,
        }

    eventos_ok = [e for e in (s1_eval.get("eventos") or []) if e.get("status") == "ok"]
    ultimo = eventos_ok[-1] if eventos_ok else {}
    pasada = ultimo.get("pasada_elegida") or {}
    rem_st = s1_eval.get("rem_estacion") or {}

    return {
        "habilitada": True,
        "status": "ok",
        "titulo": "Agua vista por Sentinel-1",
        "fecha_pasada": pasada.get("datetime"),
        "lluvia_rem": {
            "estacion": rem_st.get("name") or rem_st.get("nombre"),
            "estacion_id": rem_st.get("id"),
            "mm": ultimo.get("precipitacion_mm"),
            "fecha": ultimo.get("fecha_lluvia"),
            "distancia_km": rem_st.get("distance_km") if rem_st.get("distance_km") is not None else rem_st.get("distancia_km"),
        },
        "clases": {
            "agua_permanente_ha": round(float(ultimo.get("agua_permanente_ha") or 0.0), 4),
            "agua_efimera_ha": round(float(ultimo.get("agua_efimera_ha") or 0.0), 4),
        },
        "nota": S1_CAPA_INFORMATIVA_NOTA,
    }
