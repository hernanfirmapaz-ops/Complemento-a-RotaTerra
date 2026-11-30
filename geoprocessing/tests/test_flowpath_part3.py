"""Pruebas unitarias offline para Spec 032 Parte 3 (#114):
1. Velocidad (Manning) y tensión de corte hidráulica en cauces.
2. Riesgo de ríos nuevos / tubificación (piping) vinculado a napa freática (#40).
3. Escenarios T2/T10/T25/T50 en AMC II vs AMC III con fill-and-spill.
"""

from __future__ import annotations

import numpy as np
import pytest

from geoprocessing.hydrology.flowpath import (
    assess_new_river_piping_risk,
    compute_channel_velocity_and_shear_stress,
    evaluate_return_period_amc_scenarios,
)


def test_channel_velocity_and_shear_stress():
    """Verifica V de Manning y tensión de corte tau = gamma_w * h * S en celdas de cauce."""
    depth = np.array([[0.2, 0.5], [0.0, 0.3]], dtype=float)
    slope = np.array([[0.01, 0.02], [0.01, 0.005]], dtype=float)
    mask = np.array([[True, True], [False, False]], dtype=bool)

    vel, tau, summary = compute_channel_velocity_and_shear_stress(depth, slope, channel_mask=mask, manning_n=0.035)
    # Celda (0, 1): h=0.5 m, S=0.02 -> tau = 9810 * 0.5 * 0.02 = 98.1 N/m2
    assert tau[0, 1] == pytest.approx(98.1)
    assert summary["max_shear_stress_n_m2"] == pytest.approx(98.1)
    expected_v = (1.0 / 0.035) * (0.5 ** (2.0 / 3.0)) * (0.02 ** 0.5)
    assert vel[0, 1] == pytest.approx(expected_v, rel=1e-4)
    assert summary["max_velocity_m_s"] == pytest.approx(expected_v, abs=1e-3)
    assert summary["channel_cells_evaluated"] == 2


def test_assess_new_river_piping_risk():
    """Evalúa niveles alto/medio/bajo de riesgo de ríos nuevos según Spec 032 §6."""
    alto = assess_new_river_piping_risk(
        max_shear_stress_n_m2=18.2,
        max_area_aporte_ha=65.0,
        water_table_depth_m=1.2,
        is_loess_piedemonte=True,
    )
    assert alto["nivel"] == "alto"
    assert "Contreras" in alto["referencia_cientifica"]
    assert alto["aviso"] is not None

    bajo = assess_new_river_piping_risk(
        max_shear_stress_n_m2=4.5,
        max_area_aporte_ha=12.0,
        water_table_depth_m=8.0,
        is_loess_piedemonte=False,
    )
    assert bajo["nivel"] == "bajo"
    assert bajo["aviso"] is None

    sin_dato = assess_new_river_piping_risk(
        max_shear_stress_n_m2=4.5,
        max_area_aporte_ha=None,
    )
    assert sin_dato["nivel"] == "sin_dato"
    assert sin_dato["area_aporte_max_ha"] is None


def test_evaluate_return_period_amc_scenarios_amc_ii_vs_iii():
    """Verifica T2..T50 con AMC II y AMC III obligatorio (escorrentía AMC III > AMC II)."""
    rp = {"T2": 52.2, "T10": 76.8, "T25": 89.2, "T50": 98.4}
    deps = [{"id": 1, "volume_m3": 5000.0, "spill_elevation_m": 105.0}]

    scenarios = evaluate_return_period_amc_scenarios(
        cn_ii_base=75.0,
        return_periods_mm=rp,
        field_area_ha=100.0,
        upstream_external_ha=200.0,
        upstream_depressions=deps,
    )
    assert len(scenarios) == 4
    for sc in scenarios:
        assert sc["amc_iii"]["cn_efectivo"] > sc["amc_ii"]["cn_efectivo"]
        assert sc["amc_iii"]["retencion_s_mm"] < sc["amc_ii"]["retencion_s_mm"]
        assert sc["amc_iii"]["escorrentia_q_mm"] > sc["amc_ii"]["escorrentia_q_mm"]
        assert sc["amc_iii"]["volumen_lote_m3"] > sc["amc_ii"]["volumen_lote_m3"]
