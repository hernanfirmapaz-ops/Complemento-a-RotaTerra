"""Tests offline para erosión eólica RWEQ (#93)."""

from __future__ import annotations

from geoprocessing.agronomy.erosion_eolica import (
    compute_cover_factor_cog,
    compute_field_wind_erosion,
    compute_hourly_wind_factor_wf,
    compute_ndti,
    compute_soil_erodibility_ef,
    compute_surface_crust_scf,
    estimate_green_cover_pct_from_ndvi,
    estimate_residue_cover_pct_from_ndti,
    wind_speed_10m_to_2m,
)


def test_wind_profile_10m_to_2m_and_hourly_vs_daily_mean():
    # FAO-56 Ec. 47: 10 m -> 2 m ~ 0.748
    u2 = wind_speed_10m_to_2m(10.0)
    assert 7.4 < u2 < 7.6

    # El promedio diario (5 m/s -> u2=3.74 < 5.0) daría WF=0,
    # pero con ráfagas horarias > 7 m/s (u2 > 5 m/s) sí detecta viento erosivo.
    hourly_with_gusts = [2.0] * 18 + [14.0] * 6  # promedio = 5.0 m/s
    wf_hourly = compute_hourly_wind_factor_wf(hourly_with_gusts)
    wf_daily_avg = compute_hourly_wind_factor_wf([5.0] * 24)
    assert wf_daily_avg["wf"] == 0.0
    assert wf_hourly["wf"] > 0.0
    assert wf_hourly["horas_sobre_umbral"] == 6


def test_ndti_dry_residue_separated_from_ndvi_green_cover():
    # Rastrojo seco: NDVI bajo (0.14 -> 0 % verde), pero NDTI alto (B11 > B12)
    ndti = compute_ndti(b11_swir1=0.30, b12_swir2=0.18)  # 0.25
    assert ndti == 0.25
    assert estimate_green_cover_pct_from_ndvi(0.14) == 0.0
    assert estimate_residue_cover_pct_from_ndti(ndti) == 100.0


def test_rweq_sandy_bare_vs_covered_and_crop_min_cover():
    # Suelo arenoso (85 % arena, 10 % limo, 5 % arcilla, 1 % MO) tiene mayor EF que franco-arcilloso
    ef_sandy = compute_soil_erodibility_ef(85.0, 10.0, 5.0, om_pct=1.0)
    ef_clay = compute_soil_erodibility_ef(25.0, 35.0, 40.0, om_pct=3.0)
    assert ef_sandy > ef_clay
    assert compute_surface_crust_scf(5.0, 1.0) > compute_surface_crust_scf(40.0, 3.0)
    assert compute_cover_factor_cog(0.0) == 1.0
    assert compute_cover_factor_cog(60.0) < 0.1

    hourly_wind = [4.0] * 12 + [13.0] * 12
    res_bare = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_ws10m_ms=hourly_wind,
        field_length_m=400.0,
        ndvi=0.15,
        ndti=0.0,
        crop_code="mani_o_bajo_rastrojo",
    )
    res_covered = compute_field_wind_erosion(
        sand_pct=85.0,
        silt_pct=10.0,
        clay_pct=5.0,
        om_pct=1.0,
        hourly_ws10m_ms=hourly_wind,
        field_length_m=400.0,
        ndvi=0.15,
        ndti=0.20,
        crop_code="mani_o_bajo_rastrojo",
    )
    assert res_bare["status"] == "ok"
    assert res_bare["perdida_potencial_t_ha_anio"] > res_covered["perdida_potencial_t_ha_anio"]
    assert res_bare["cobertura"]["cobertura_minima_recomendada_pct"] == 60.0
    assert res_bare["cobertura"]["deficit_cobertura_pct"] == 60.0
    assert res_covered["cobertura"]["deficit_cobertura_pct"] == 0.0
    assert "NASA POWER" in res_bare["viento"]["fuente"]
    assert "55 km" in res_bare["viento"]["resolucion"]
    assert "Colazo" in res_bare["calibracion_local"]
