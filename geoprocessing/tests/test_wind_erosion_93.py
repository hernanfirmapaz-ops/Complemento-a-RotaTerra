"""Tests offline para erosión eólica RWEQ (#93)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from fastapi import HTTPException

from geoprocessing.agronomy.erosion_eolica import (
    compute_canopy_slr_c,
    compute_field_length_along_wind,
    compute_field_wind_erosion,
    compute_flat_residue_slr_f,
    compute_ndti,
    compute_period_wind_factor_wf,
    compute_soil_erodibility_ef,
    compute_surface_crust_scf,
    estimate_green_cover_pct_from_ndvi,
    estimate_residue_cover_pct_from_ndti,
    wind_speed_10m_to_2m,
)
from services.api.app.api.routes import hydrology as hydrology_routes


def test_wind_profile_10m_to_2m_and_hand_calculated_period_wf():
    u2 = wind_speed_10m_to_2m(10.0)
    assert 7.4 < u2 < 7.6

    # Cálculo manual para 1 período mensual (31 días) con u10 = 10 m/s constante (24 obs):
    # Wf = sum(u2*(u2 - 5)^2) * (31 / 24) * (1.225 / 9.80665) * 1.0
    expected_wf = 24.0 * u2 * ((u2 - 5.0) ** 2) * (31.0 / 24.0) * (1.225 / 9.80665)
    wf_res = compute_period_wind_factor_wf([10.0] * 24, n_days_in_period=31)
    assert wf_res["status"] == "ok"
    assert abs(wf_res["wf"] - expected_wf) < 0.05

    # Comparación horario con ráfagas vs promedio diario (5 m/s -> u2=3.74 < 5.0 -> WF=0)
    wf_daily_avg = compute_period_wind_factor_wf([5.0] * 24, n_days_in_period=31)
    wf_gusts = compute_period_wind_factor_wf([2.0] * 18 + [14.0] * 6, n_days_in_period=31)
    assert wf_daily_avg["wf"] == 0.0
    assert wf_gusts["wf"] > 0.0


def test_hand_calculated_rweq_period_loss_and_season_sum():
    # Verificación manual de Q_max, s y SL = Q(L)/L * 10 para 1 mes (agosto = 31 días) y 2 meses (agosto + septiembre)
    ws_10 = [10.0] * 24
    wd_0 = [0.0] * 24
    res_1m = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_by_year_month={2024: {8: (ws_10, wd_0)}},
        field_length_m=200.0,
        ndvi=0.15,
        ndti=0.0,
    )
    wf_aug = res_1m["factores"]["wf_acumulado_temporada"]
    ef = res_1m["factores"]["ef"]
    scf = res_1m["factores"]["scf"]
    kp = res_1m["factores"]["k_prima"]
    prod = wf_aug * ef * scf * kp * res_1m["factores"]["cog"]
    q_max = 109.8 * prod
    s_c = 150.71 * (prod ** -0.3711)
    sl_expected = round((q_max * (1.0 - math.exp(-((200.0 / s_c) ** 2))) / 200.0) * 10.0, 2)
    assert abs(res_1m["perdida_temporada_critica_t_ha"] - sl_expected) <= 0.05

    # Sumar agosto + septiembre duplica aproximadamente la pérdida respecto de un solo mes
    res_2m = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_by_year_month={2024: {8: (ws_10, wd_0), 9: (ws_10, wd_0)}},
        field_length_m=200.0,
        ndvi=0.15,
        ndti=0.0,
    )
    assert res_2m["perdida_temporada_critica_t_ha"] > res_1m["perdida_temporada_critica_t_ha"] * 1.8


def test_ndti_dry_residue_separated_from_ndvi_green_cover_and_product_slr():
    ndti = compute_ndti(b11_swir1=0.30, b12_swir2=0.18)  # 0.25
    assert ndti == 0.25
    assert estimate_green_cover_pct_from_ndvi(0.14) == 0.0
    assert estimate_residue_cover_pct_from_ndti(ndti) == 100.0

    slr_f = compute_flat_residue_slr_f(50.0)
    slr_c = compute_canopy_slr_c(50.0)
    assert 0.0 < slr_f < 1.0
    assert 0.0 < slr_c < 1.0


def test_field_length_along_prevailing_wind_direction():
    rect_geom = {
        "type": "Polygon",
        "coordinates": [[
            [-65.505, -33.680],
            [-65.494, -33.680],
            [-65.494, -33.6782],
            [-65.505, -33.6782],
            [-65.505, -33.680],
        ]],
    }
    len_ew = compute_field_length_along_wind(rect_geom, wind_direction_deg=90.0)
    len_ns = compute_field_length_along_wind(rect_geom, wind_direction_deg=0.0)
    assert 900.0 < len_ew < 1150.0
    assert 150.0 < len_ns < 260.0
    assert len_ew > len_ns * 3.0


def test_rweq_empty_yearly_results_and_separate_slr_s_note():
    empty_res = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        hourly_by_year_month={2024: {8: ([], [])}},
        field_length_m=200.0,
    )
    assert empty_res["status"] == "sin_datos_viento"
    assert empty_res["riesgo_eolico"] == "sin_dato"
    assert empty_res["perdida_temporada_critica_t_ha"] is None

    ef_sandy = compute_soil_erodibility_ef(85.0, 10.0, 5.0, om_pct=1.0)
    ef_clay = compute_soil_erodibility_ef(25.0, 35.0, 40.0, om_pct=3.0)
    assert ef_sandy > ef_clay
    assert compute_surface_crust_scf(5.0, 1.0) > compute_surface_crust_scf(40.0, 3.0)

    rect_geom = {
        "type": "Polygon",
        "coordinates": [[
            [-65.505, -33.680],
            [-65.499, -33.680],
            [-65.499, -33.675],
            [-65.505, -33.675],
            [-65.505, -33.680],
        ]],
    }
    hourly_by_year_month = {
        2023: {8: ([4.0] * 12 + [12.0] * 12, [0.0] * 24)},
        2024: {8: ([4.0] * 10 + [14.0] * 14, [0.0] * 24)},
    }

    res_bare = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_by_year_month=hourly_by_year_month,
        geometry=rect_geom,
        ndvi=0.15,
        ndti=0.0,
        crop_code="mani_o_bajo_rastrojo",
    )
    res_covered = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_by_year_month=hourly_by_year_month,
        geometry=rect_geom,
        ndvi=0.55,
        ndti=0.20,
        crop_code="mani_o_bajo_rastrojo",
    )

    assert res_bare["status"] == "ok"
    assert res_bare["perdida_temporada_critica_t_ha"] > res_covered["perdida_temporada_critica_t_ha"]
    assert res_bare["viento"]["anios_evaluados"] == 2
    assert res_bare["factores"]["slr_s"] == 1.0
    assert "rastrojo en pie" in res_bare["factores"]["slr_s_nota"].lower()
    f_cov = res_covered["factores"]
    assert abs(f_cov["cog"] - round(f_cov["slr_f"] * f_cov["slr_s"] * f_cov["slr_c"], 4)) <= 1e-3
    assert res_bare["cobertura"]["deficit_cobertura_pct"] == 60.0
    assert res_covered["cobertura"]["deficit_cobertura_pct"] == 0.0


def test_endpoint_422_crop_code_409_no_cache_and_no_soil_sin_dato(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    field_dir = tmp_path / "lote-sin-suelo"
    field_dir.mkdir(parents=True)
    field_meta = {
        "id": "lote-sin-suelo",
        "centroid": [-65.50, -33.68],
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [-65.505, -33.680], [-65.499, -33.680], [-65.499, -33.675], [-65.505, -33.675], [-65.505, -33.680]
            ]],
        },
    }
    monkeypatch.setattr(hydrology_routes.store, "load_field", lambda fid: field_meta)
    monkeypatch.setattr(hydrology_routes.store, "field_dir", lambda fid: field_dir)

    # 1. crop_code inválido -> 422
    with pytest.raises(HTTPException) as exc_crop:
        hydrology_routes.obtener_erosion_eolica("lote-sin-suelo", crop_code="cultivo_inexistente")
    assert exc_crop.value.status_code == 422

    # 2. Sin soil.json -> sin_dato (nunca un número)
    res = hydrology_routes.obtener_erosion_eolica("lote-sin-suelo", crop_code="soja_maiz_sd_buena")
    assert res["status"] == "sin_dato_suelo"
    assert res["riesgo_eolico"] == "sin_dato"
    assert res["perdida_temporada_critica_t_ha"] is None

    # 3. Con soil.json pero sin caché de viento -> 409 (o procesando), nunca descarga síncrona bloqueante
    (field_dir / "soil.json").write_text(json.dumps({"sand_pct": 80.0, "silt_pct": 12.0, "clay_pct": 8.0}), encoding="utf-8")
    from geoprocessing.agronomy import erosion_eolica as ee_mod

    monkeypatch.setattr(ee_mod, "fetch_nasa_power_hourly_climatology", lambda *a, **kw: None)
    monkeypatch.setattr(ee_mod, "get_wind_preload_status", lambda *a, **kw: {"status": "no_iniciado"})
    monkeypatch.setattr(ee_mod, "start_wind_preload_job", lambda *a, **kw: {"status": "procesando"})
    with pytest.raises(HTTPException) as exc_cache:
        hydrology_routes.obtener_erosion_eolica("lote-sin-suelo", crop_code="soja_maiz_sd_buena")
    assert exc_cache.value.status_code == 409


def test_partial_wind_cache_min_years_and_umbrales_nota(tmp_path: Path):
    from geoprocessing.agronomy.erosion_eolica import fetch_nasa_power_hourly_climatology

    lon, lat = -65.50, -33.68
    cache_dir = tmp_path / "wind_cache"
    cache_dir.mkdir(parents=True)

    def _write_year_cache(y: int) -> None:
        fname = cache_dir / f"np_wind_{round(lon, 2)}_{round(lat, 2)}_{y}0801_{y}1130.json"
        payload = {
            "properties": {
                "parameter": {
                    "WS10M": {f"{y}0801{h:02d}": 10.0 for h in range(24)},
                    "WD10M": {f"{y}0801{h:02d}": 0.0 for h in range(24)},
                }
            }
        }
        fname.write_text(json.dumps(payload), encoding="utf-8")

    # 2 años (< mínimo 3) de 4 esperados -> None (dispara precarga / sin_datos_viento)
    _write_year_cache(2021)
    _write_year_cache(2022)
    assert (
        fetch_nasa_power_hourly_climatology(
            lon, lat, years=[2021, 2022, 2023, 2024], cache_dir=cache_dir, cache_only=True
        )
        is None
    )

    # 3 años (>= mínimo 3) de 4 esperados -> calcula e informa anios_evaluados / anios_esperados y nota
    _write_year_cache(2023)
    clim = fetch_nasa_power_hourly_climatology(
        lon, lat, years=[2021, 2022, 2023, 2024], cache_dir=cache_dir, cache_only=True
    )
    assert clim is not None
    assert clim["anios_disponibles"] == 3
    assert clim["anios_esperados"] == 4

    res = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        hourly_by_year_month=clim["by_year_month"],
        field_length_m=200.0,
        expected_years=clim["anios_esperados"],
    )
    assert res["status"] == "ok"
    assert res["viento"]["anios_evaluados"] == 3
    assert res["viento"]["anios_esperados"] == 4
    assert any("3/4 años evaluados" in n for n in res["notas"])
    assert "mismos valores que la versión anual previa; pasaron a temporada sin recalibrar" in res["umbrales_nota"]
