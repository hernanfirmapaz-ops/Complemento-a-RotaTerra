"""Tests offline para erosión eólica RWEQ (#93)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from geoprocessing.agronomy.erosion_eolica import (
    compute_canopy_slr_c,
    compute_field_length_along_wind,
    compute_field_wind_erosion,
    compute_flat_residue_slr_f,
    compute_hourly_wind_factor_wf,
    compute_ndti,
    compute_soil_erodibility_ef,
    compute_surface_crust_scf,
    estimate_green_cover_pct_from_ndvi,
    estimate_residue_cover_pct_from_ndti,
    wind_speed_10m_to_2m,
)
from services.api.app.api.routes import hydrology as hydrology_routes


def test_wind_profile_10m_to_2m_and_hourly_vs_daily_mean():
    u2 = wind_speed_10m_to_2m(10.0)
    assert 7.4 < u2 < 7.6

    hourly_with_gusts = [2.0] * 18 + [14.0] * 6  # promedio = 5.0 m/s
    wf_hourly = compute_hourly_wind_factor_wf(hourly_with_gusts)
    wf_daily_avg = compute_hourly_wind_factor_wf([5.0] * 24)
    assert wf_daily_avg["wf"] == 0.0
    assert wf_hourly["wf"] > 0.0
    assert wf_hourly["horas_sobre_umbral"] == 6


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
    # Rectángulo elongado E-O (~1000 m ancho x ~200 m alto) en San Luis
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


def test_rweq_multiyear_climatology_separate_slr_and_crop_min_cover():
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
    hourly_by_year = {
        2023: ([4.0] * 12 + [12.0] * 12, [0.0] * 24),
        2024: ([4.0] * 10 + [14.0] * 14, [0.0] * 24),
    }

    res_bare = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_by_year=hourly_by_year,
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
        hourly_by_year=hourly_by_year,
        geometry=rect_geom,
        ndvi=0.55,
        ndti=0.20,
        crop_code="mani_o_bajo_rastrojo",
    )

    assert res_bare["status"] == "ok"
    assert res_bare["perdida_potencial_t_ha_anio"] > res_covered["perdida_potencial_t_ha_anio"]
    assert res_bare["viento"]["anios_evaluados"] == 2
    assert len(res_bare["viento"]["resultados_por_anio"]) == 2
    assert res_bare["factores"]["sw"] == 1.0
    assert "conservador" in res_bare["factores"]["sw_nota"].lower()
    # Verificar combinación por producto SLR_f * SLR_s * SLR_c
    f_cov = res_covered["factores"]
    assert abs(f_cov["cog"] - round(f_cov["slr_f"] * f_cov["slr_s"] * f_cov["slr_c"], 4)) <= 1e-3
    assert res_bare["cobertura"]["cobertura_minima_recomendada_pct"] == 60.0
    assert res_bare["cobertura"]["deficit_cobertura_pct"] == 60.0
    assert res_covered["cobertura"]["deficit_cobertura_pct"] == 0.0
    assert "Colazo" in res_bare["calibracion_local"]


def test_endpoint_without_soil_or_geometry_never_invents_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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

    res = hydrology_routes.obtener_erosion_eolica("lote-sin-suelo")
    assert res["status"] == "sin_dato_suelo"
    assert res["riesgo_eolico"] == "sin_dato"
    assert res["perdida_potencial_t_ha_anio"] is None

    # Sin centroide ni geometría -> 409, nunca coordenadas inventadas
    field_no_geom = {"id": "lote-sin-geom"}
    monkeypatch.setattr(hydrology_routes.store, "load_field", lambda fid: field_no_geom)
    with pytest.raises(HTTPException) as exc_info:
        hydrology_routes.obtener_erosion_eolica("lote-sin-geom")
    assert exc_info.value.status_code == 409
    assert json.loads(json.dumps(res))["riesgo_eolico"] == "sin_dato"
