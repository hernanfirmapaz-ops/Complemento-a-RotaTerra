"""Tests offline del texto informativo relativo de F_napa por clases de ΔHAND (#40, D-013)."""

from __future__ import annotations

from geoprocessing.hydrology.anegamiento import compute_ponding_probability
from geoprocessing.hydrology.napa import format_f_napa_relative_indicator


def test_f_napa_descarta_menor_a_error_dem_d012():
    res = format_f_napa_relative_indicator(0.35)
    assert res["estado"] == "bajo_error_dem"
    assert res["cierra_banda_spec036"] is False
    assert "0,48 m" in res["texto"]
    assert "D-012" in res["texto"]
    assert "extrapolado" in res["texto"]
    assert "73,3 km" in res["texto"]


def test_f_napa_clases_delta_hand_con_rango_concordancia_y_no_monotonia():
    c1 = format_f_napa_relative_indicator(0.75)
    assert c1["estado"] == "informativo"
    assert c1["clase_delta_hand"] == "0,48–1,0 m"
    assert c1["n_pares"] == 26
    assert c1["mediana_delta_p50_m"] == 0.498
    assert c1["pct_concordantes"] == 61.5
    assert "0,50 m" in c1["texto"]
    assert "−0,58 a 0,83 m" in c1["texto"] or "-0,58 a 0,83 m" in c1["texto"]

    c2 = format_f_napa_relative_indicator(1.45)
    assert c2["clase_delta_hand"] == "1,0–2,0 m"
    assert c2["n_pares"] == 33
    assert c2["mediana_delta_p50_m"] == 0.375
    assert c2["pct_concordantes"] == 72.7
    assert "no es monótona" in c2["texto"]
    assert "extrapolado" in c2["texto"]
    assert "73,3 km" in c2["texto"]

    c3 = format_f_napa_relative_indicator(2.60)
    assert c3["clase_delta_hand"] == "> 2,0 m"
    assert c3["n_pares"] == 20
    assert c3["mediana_delta_p50_m"] == 0.992
    assert c3["pct_concordantes"] == 85.0
    assert "0,99 m" in c3["texto"]


def test_f_napa_informativo_nunca_cierra_banda_spec036():
    base = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=500.0,
        depression_volume_m3=1000.0,
        delta_hand_m=None,
    )
    con_info = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=500.0,
        depression_volume_m3=1000.0,
        delta_hand_m=1.50,
    )
    assert con_info["es_banda"] is True
    assert con_info["prob_puntual"] is None
    assert con_info["prob_min"] == base["prob_min"]
    assert con_info["prob_max"] == base["prob_max"]
    assert con_info["senales"]["F_napa"]["estado"] == "sin dato"
    assert "F_napa: sin dato" in con_info["senales_faltantes"]
    assert con_info["f_napa_informativo"]["cierra_banda_spec036"] is False
    assert con_info["f_napa_informativo"]["clase_delta_hand"] == "1,0–2,0 m"
