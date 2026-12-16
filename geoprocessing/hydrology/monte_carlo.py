"""Propagación de incertidumbre por simulación Monte Carlo sobre el DEM y CN (D-012 / D-008 / #101).

Combina:
- Perturbación espacialmente correlacionada del relieve ``z`` con ``σ_DEM`` zonal de D-012
  (0,34 m llanura medanosa, 0,42 m piedemonte, 0,98 m sierra / zona indeterminada).
- Muestreo del Número de Curva exclusivamente dentro del rango **AMC I – AMC III de D-008**.
- Corrida hidrológica completa por realización (``condition_dem`` + flujo D8/MFD + escorrentía CN)
  con estimación previa de duración para decidir ejecución en segundo plano (> 60 s).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.conditioning import condition_dem, priority_flood_fill
from geoprocessing.hydrology.flow import d8_direction_and_accumulation, mfd_accumulation
from geoprocessing.rainfall.nrcs_cn import _runoff_q_for_cn_and_lambda, adjust_cn_for_amc
from geoprocessing.supuestos import (
    SUPUESTO_CN_LAMBDA_RATIO,
    SUPUESTO_MC_N_REALIZACIONES,
    SUPUESTO_MC_RADIO_CORRELACION_ESPACIAL_M,
    SUPUESTO_MC_TIEMPO_REF_POR_40K_CELDAS_S,
    SUPUESTO_MC_UMBRAL_SEGUNDO_PLANO_S,
    get_depression_threshold_for_zone,
)

MC_EXPLANATION_TEXT = (
    "Las bandas P10–P90 reflejan la propagación de la incertidumbre vertical del relieve (NMAD D-012) "
    "y del rango de condición antecedente del Número de Curva (AMC I–III, D-008) en N simulaciones: "
    "el 80 % de los escenarios plausibles caen dentro de ese intervalo."
)


def estimate_monte_carlo_runtime_s(
    n_cells: int,
    n_realizations: int | None = None,
) -> dict[str, Any]:
    """Estima la duración de la corrida Monte Carlo completa y decide si pasa a segundo plano (> 60 s)."""
    n_real = max(1, int(n_realizations if n_realizations is not None else SUPUESTO_MC_N_REALIZACIONES.valor))
    ref_40k_s = float(SUPUESTO_MC_TIEMPO_REF_POR_40K_CELDAS_S.valor)
    umbral_s = float(SUPUESTO_MC_UMBRAL_SEGUNDO_PLANO_S.valor)

    s_per_run = ref_40k_s * (max(1, int(n_cells)) / 40_000.0)
    est_total_s = round(s_per_run * n_real, 2)
    return {
        "n_celdas": int(n_cells),
        "n_realizaciones": n_real,
        "tiempo_estimado_por_realizacion_s": round(s_per_run, 3),
        "tiempo_estimado_total_s": est_total_s,
        "umbral_segundo_plano_s": umbral_s,
        "ejecutar_en_segundo_plano": est_total_s > umbral_s,
    }


def _generate_correlated_dem_noise(
    shape: tuple[int, int],
    pixel_size_m: float,
    corr_length_m: float,
    sigma_m: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Genera ruido gaussiano 2D correlacionado espacialmente vía FFT y escalado a ``sigma_m``."""
    if sigma_m <= 0.0:
        return np.zeros(shape, dtype=float)
    white = rng.standard_normal(shape)
    sigma_px = float(corr_length_m) / max(1.0, float(pixel_size_m))
    if sigma_px <= 0.5:
        raw = white
    else:
        fy = np.fft.fftfreq(shape[0])[:, None]
        fx = np.fft.rfftfreq(shape[1])[None, :]
        kernel_ft = np.exp(-2.0 * (math.pi ** 2) * (sigma_px ** 2) * (fx ** 2 + fy ** 2))
        raw = np.fft.irfft2(np.fft.rfft2(white) * kernel_ft, s=shape)

    cur_std = float(np.std(raw))
    if cur_std <= 1e-12:
        return np.zeros(shape, dtype=float)
    return (raw / cur_std) * float(sigma_m)


def sample_cn_within_d008_range(
    cn_ii_base: float,
    rng: np.random.Generator,
) -> tuple[float, float, float]:
    """Muestrea un CN efectivo estrictamente dentro del rango AMC I – AMC III de D-008."""
    cn_i = adjust_cn_for_amc(cn_ii_base, "dry")
    cn_ii = adjust_cn_for_amc(cn_ii_base, "medium")
    cn_iii = adjust_cn_for_amc(cn_ii_base, "wet")
    low = min(cn_i, cn_iii)
    high = max(cn_i, cn_iii)
    mode = min(high, max(low, cn_ii))
    sampled = float(rng.triangular(low, mode, high)) if high > low else mode
    return round(sampled, 2), round(cn_i, 2), round(cn_iii, 2)


def _percentiles_p10_p50_p90(values: list[float], *, decimals: int = 2) -> dict[str, float]:
    arr = np.asarray(values, dtype=float)
    return {
        "p10": round(float(np.percentile(arr, 10)), decimals),
        "p50": round(float(np.percentile(arr, 50)), decimals),
        "p90": round(float(np.percentile(arr, 90)), decimals),
    }


def run_monte_carlo_uncertainty(
    *,
    dem: Dem,
    mascara_lote: np.ndarray,
    terrain_zone: str | None = None,
    sigma_dem_m: float | None = None,
    cn_ii_base: float = 78.0,
    precipitation_mm: float = 80.0,
    conditioning_mode: str = "preserve",
    n_realizations: int | None = None,
    seed: int | None = None,
    spatial_corr_m: float | None = None,
) -> dict[str, Any]:
    """Ejecuta N realizaciones hidrológicas completas propagando error DEM (D-012) y rango CN (D-008)."""
    d012 = get_depression_threshold_for_zone(terrain_zone)
    eff_sigma = float(sigma_dem_m if sigma_dem_m is not None else d012["sigma_nmad_m"])
    eff_vert_acc = float(d012["umbral_profundidad_m"])
    eff_n = max(2, int(n_realizations if n_realizations is not None else SUPUESTO_MC_N_REALIZACIONES.valor))
    eff_corr = float(
        spatial_corr_m if spatial_corr_m is not None else SUPUESTO_MC_RADIO_CORRELACION_ESPACIAL_M.valor
    )
    lam = float(SUPUESTO_CN_LAMBDA_RATIO.valor)

    rng = np.random.default_rng(seed)
    valid_dem = np.isfinite(dem.z)
    lot_mask = np.asarray(mascara_lote, dtype=bool) & valid_dem
    cell_area_m2 = float(dem.pixel) ** 2
    field_area_m2 = float(np.count_nonzero(lot_mask)) * cell_area_m2

    dep_ha_samples: list[float] = []
    dep_m3_samples: list[float] = []
    q_mm_samples: list[float] = []
    runoff_m3_samples: list[float] = []
    cn_samples: list[float] = []

    retention_hits = np.zeros(dem.z.shape, dtype=np.int32)
    cn_i_ref, cn_iii_ref = adjust_cn_for_amc(cn_ii_base, "dry"), adjust_cn_for_amc(cn_ii_base, "wet")

    for _ in range(eff_n):
        noise = _generate_correlated_dem_noise(dem.z.shape, float(dem.pixel), eff_corr, eff_sigma, rng)
        z_pert = np.where(valid_dem, dem.z.astype(float) + noise, np.nan).astype("float32")
        dem_i = Dem(z=z_pert, transform=dem.transform, crs=dem.crs)

        z_cond, sink_depth_m, dep_id_grid, _ = condition_dem(
            dem=dem_i,
            mascara_lote=lot_mask,
            mode=conditioning_mode,
            vertical_accuracy_m=eff_vert_acc,
            terrain_zone=terrain_zone,
        )
        if conditioning_mode == "preserve" and np.any(dep_id_grid > 0):
            z_filled = priority_flood_fill(z_cond, eps=1e-4)
            z_flow = np.where(dep_id_grid > 0, z_filled, z_cond).astype("float32")
        else:
            z_flow = z_cond

        d8_direction_and_accumulation(z_flow, dem.pixel)
        mfd_accumulation(z_flow, dem.pixel)

        sinks_in_lot = lot_mask & np.isfinite(sink_depth_m) & (sink_depth_m >= eff_vert_acc)
        retention_hits += sinks_in_lot.astype(np.int32)

        dep_area_ha = (float(np.count_nonzero(sinks_in_lot)) * cell_area_m2) / 10_000.0
        dep_vol_m3 = float(np.sum(np.where(sinks_in_lot, sink_depth_m, 0.0))) * cell_area_m2

        cn_eff, _, _ = sample_cn_within_d008_range(cn_ii_base, rng)
        q_mm = _runoff_q_for_cn_and_lambda(float(precipitation_mm), cn_eff, lam)
        runoff_m3 = field_area_m2 * (q_mm / 1000.0)

        dep_ha_samples.append(dep_area_ha)
        dep_m3_samples.append(dep_vol_m3)
        q_mm_samples.append(q_mm)
        runoff_m3_samples.append(runoff_m3)
        cn_samples.append(cn_eff)

    prob_pct_grid = np.where(
        valid_dem,
        np.round((retention_hits.astype(float) / float(eff_n)) * 100.0, 1),
        np.nan,
    )

    return {
        "status": "ok",
        "n_realizaciones": eff_n,
        "seed": seed,
        "zona_terreno": d012["zona"],
        "sigma_dem_m": eff_sigma,
        "radio_correlacion_m": eff_corr,
        "cn_rango_d008": {
            "cn_i_amc_dry": round(cn_i_ref, 2),
            "cn_ii_base": round(float(cn_ii_base), 2),
            "cn_iii_amc_wet": round(cn_iii_ref, 2),
            "cn_muestreado_min": round(min(cn_samples), 2),
            "cn_muestreado_max": round(max(cn_samples), 2),
        },
        "precipitacion_mm": float(precipitation_mm),
        "depresion_terreno_ha": _percentiles_p10_p50_p90(dep_ha_samples, decimals=2),
        "depresion_terreno_m3": _percentiles_p10_p50_p90(dep_m3_samples, decimals=1),
        "escorrentia_q_mm": _percentiles_p10_p50_p90(q_mm_samples, decimals=2),
        "volumen_escurrido_m3": _percentiles_p10_p50_p90(runoff_m3_samples, decimals=1),
        "probabilidad_retencion_pct": prob_pct_grid,
        "explicacion": MC_EXPLANATION_TEXT,
    }
