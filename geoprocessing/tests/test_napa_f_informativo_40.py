"""Tests offline del texto informativo relativo de F_napa por clases de ΔHAND (#40, D-013)."""

from __future__ import annotations

import numpy as np

from geoprocessing.hydrology.anegamiento import (
    compute_ponding_probability,
    summarize_depressions_vs_waterlogging,
)
from geoprocessing.hydrology.napa import (
    format_f_napa_relative_indicator,
    nearest_napa_well_distance_km,
)


def test_f_napa_sin_napa_xlsx_no_inventa_distancia_fija(monkeypatch):
    monkeypatch.delenv("NAPA_XLSX_PATH", raising=False)
    assert nearest_napa_well_distance_km(-65.50, -33.68, read_dotenv=False) is None

    res = format_f_napa_relative_indicator(1.45, nearest_well_km=None)
    assert res["estado"] == "informativo"
    assert res["nearest_well_km"] is None
    assert "distancia a pozo NAPA sin dato" in res["texto"]
    assert "73,3" not in res["texto"]


def test_f_napa_descarta_menor_a_error_dem_d012():
    res = format_f_napa_relative_indicator(0.35, nearest_well_km=42.5)
    assert res["estado"] == "bajo_error_dem"
    assert res["cierra_banda_spec036"] is False
    assert "0,48 m" in res["texto"]
    assert "D-012" in res["texto"]
    assert "extrapolado" in res["texto"]
    assert "42,5 km" in res["texto"]


def test_f_napa_clases_delta_hand_con_rango_concordancia_y_no_monotonia():
    c1 = format_f_napa_relative_indicator(0.75, nearest_well_km=60.0)
    assert c1["estado"] == "informativo"
    assert c1["clase_delta_hand"] == "0,48–1,0 m"
    assert c1["n_pares"] == 26
    assert c1["mediana_delta_p50_m"] == 0.498
    assert c1["pct_concordantes"] == 61.5
    assert "0,50 m" in c1["texto"]

    c2 = format_f_napa_relative_indicator(1.45, nearest_well_km=60.0)
    assert c2["clase_delta_hand"] == "1,0–2,0 m"
    assert c2["n_pares"] == 33
    assert c2["mediana_delta_p50_m"] == 0.375
    assert c2["pct_concordantes"] == 72.7
    assert "no es monótona" in c2["texto"]
    assert "60,0 km" in c2["texto"]

    c3 = format_f_napa_relative_indicator(2.60, nearest_well_km=60.0)
    assert c3["clase_delta_hand"] == "> 2,0 m"
    assert c3["n_pares"] == 20
    assert c3["mediana_delta_p50_m"] == 0.992
    assert c3["pct_concordantes"] == 85.0
    assert "0,99 m" in c3["texto"]


def test_summarize_depressions_pasa_delta_hand_y_distancia_sintetica_sin_cerrar_banda():
    # Grilla sintética 10x10 con loma HAND=2.0 m y depresión id=1 con fondo HAND=0.4 m -> ΔHAND=1.6 m
    hand_grid = np.full((10, 10), 2.0, dtype=float)
    hand_grid[4:6, 4:6] = 0.4
    dep_id_grid = np.zeros((10, 10), dtype=int)
    dep_id_grid[4:6, 4:6] = 1
    mascara = np.ones((10, 10), dtype=bool)
    deps = [{"id": 1, "area_ha": 0.36, "volume_m3": 1200.0, "max_depth_m": 0.6}]
    synthetic_wells = [{"lon": -65.00, "lat": -33.68}]  # ~46.5 km de (-65.50, -33.68)

    summary = summarize_depressions_vs_waterlogging(
        depressions_in_field=deps,
        dep_id_grid=dep_id_grid,
        mascara_lote=mascara,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=500.0,
        hand_grid=hand_grid,
        lot_centroid=(-65.50, -33.68),
        napa_wells=synthetic_wells,
    )

    lot_prob = summary["probabilidad_anegamiento"]
    dep_prob = summary["depresiones_evaluadas"][0]["probabilidad_anegamiento"]
    for prob in (lot_prob, dep_prob):
        assert prob["es_banda"] is True
        assert prob["senales"]["F_napa"]["estado"] == "sin dato"
        info = prob["f_napa_informativo"]
        assert info["estado"] == "informativo"
        assert info["cierra_banda_spec036"] is False
        assert info["clase_delta_hand"] == "1,0–2,0 m"
        assert info["delta_hand_m"] == 1.6
        assert 45.0 < info["nearest_well_km"] < 48.0

    # Verificar que compute_ponding_probability con delta_hand_m no cambia la banda
    base = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=500.0,
        depression_volume_m3=1000.0,
    )
    assert base["prob_min"] == compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=500.0,
        depression_volume_m3=1000.0,
        delta_hand_m=1.6,
        nearest_napa_well_km=46.5,
    )["prob_min"]


def test_nearest_napa_well_uses_wells_clean_including_outside_region_box(tmp_path, monkeypatch):
    from geoprocessing.tests.test_napa_base_40 import _write_synthetic_napa_xlsx

    # Pozo 1 dentro del recuadro (-36.6..-33.0, -65.5..-63.3) pero a ~143 km del lote (-65.70, -33.68)
    # Pozo 2 FUERA del recuadro (lon=-65.80 < -65.5) pero a solo ~9.3 km del lote -> debe ganar Pozo 2
    aux = [
        ["Province", "Source", "Statioon", "Lat", "Long"],
        ["Córdoba", "INTA", "POZO_DENTRO", -34.50, -64.50],
        ["San Luis", "INTA", "POZO_FUERA_CERCANO", -33.68, -65.80],
    ]
    depth = [["Estation", "Dates", "Depth (m)"]]
    for st in ("POZO_DENTRO", "POZO_FUERA_CERCANO"):
        for i in range(12):
            depth.append([st, 43500 + i * 30, 2.0])

    xlsx = _write_synthetic_napa_xlsx(tmp_path / "napa_wells_clean.xlsx", aux, depth)
    monkeypatch.setenv("NAPA_XLSX_PATH", str(xlsx))

    dist_km = nearest_napa_well_distance_km(-65.70, -33.68, read_dotenv=False)
    assert dist_km is not None
    assert 8.0 < dist_km < 11.0
