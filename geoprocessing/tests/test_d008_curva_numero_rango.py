"""Tests unitarios y de integración para D-008 (Curva Número, Hawkins 2002 λ=0,05 y rango AMC)."""

from __future__ import annotations

import pytest

from geoprocessing.rainfall.nrcs_cn import (
    compute_cn_lambda_005,
    compute_nrcs_cn,
    compute_runoff_range_d008,
    lookup_cn_ii,
)
from services.api.app.services import observaciones as obs_svc
from services.api.app.services import store


@pytest.mark.parametrize("cover_code", ["soja_maiz_sd_buena", "soja_maiz_convencional"])
def test_lookup_cn_ii_incluye_nota_d008_labranza(cover_code: str):
    _, notes = lookup_cn_ii(cover_code, "B")
    assert any("Diferencia según TR-55; no verificada (D-008)" in n for n in notes)


def test_hawkins_2002_cn_005_y_escorrentia_calculada_a_mano():
    # Cálculo a mano para CN_0,20 = 75:
    # CN_0,05 = 100 / (1.879 * (100/75 - 1)^1.15 + 1) = 65.31
    cn_005 = compute_cn_lambda_005(75.0)
    assert cn_005 == pytest.approx(65.31, abs=0.01)

    # Para P = 80 mm: S_0,05 = 25400/65.31 - 254 = 134.9144 mm;
    # Q = (80 - 0.05*134.9144)^2 / (80 + 0.95*134.9144) = 25.78 mm
    rango_80 = compute_runoff_range_d008(80.0, 75.0)
    assert rango_80["cn_ii_lambda_005"] == pytest.approx(65.31, abs=0.01)
    assert rango_80["amc_ii_lambda_005_q_mm"] == pytest.approx(25.78, abs=0.05)
    assert rango_80["amc_ii_lambda_020_q_mm"] == pytest.approx(26.92, abs=0.05)
    assert rango_80["q_min_mm"] == min(
        rango_80["amc_i_lambda_020_q_mm"],
        rango_80["amc_i_lambda_005_q_mm"],
        rango_80["amc_ii_lambda_020_q_mm"],
        rango_80["amc_ii_lambda_005_q_mm"],
        rango_80["amc_iii_lambda_020_q_mm"],
        rango_80["amc_iii_lambda_005_q_mm"],
    )
    assert rango_80["q_max_mm"] == max(
        rango_80["amc_i_lambda_020_q_mm"],
        rango_80["amc_i_lambda_005_q_mm"],
        rango_80["amc_ii_lambda_020_q_mm"],
        rango_80["amc_ii_lambda_005_q_mm"],
        rango_80["amc_iii_lambda_020_q_mm"],
        rango_80["amc_iii_lambda_005_q_mm"],
    )

    # Para P = 20 mm (tormenta chica): λ=0,05 da mayor escorrentía (1.19 mm) que λ=0,20 (0.11 mm)
    rango_20 = compute_runoff_range_d008(20.0, 75.0)
    assert rango_20["amc_ii_lambda_005_q_mm"] == pytest.approx(1.19, abs=0.05)
    assert rango_20["amc_ii_lambda_020_q_mm"] == pytest.approx(0.11, abs=0.05)
    assert rango_20["amc_ii_lambda_005_q_mm"] > rango_20["amc_ii_lambda_020_q_mm"]


def test_hawkins_2002_cn_005_sin_clip_artificial():
    # Para CN_0,20 = 30: 100 / (1.879 * (100/30 - 1)^1.15 + 1) = 16.74 (< 30, sin recorte artificial)
    assert compute_cn_lambda_005(30.0) == pytest.approx(16.74, abs=0.01)


def test_observaciones_expone_rango_escurrimiento_d008(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    fid = "a1b2c3d4"
    fdir = store.field_dir(fid)
    fdir.mkdir(parents=True, exist_ok=True)
    store.save_field(
        {
            "id": fid,
            "name": "Lote D-008",
            "area_ha": 100.0,
            "utm_epsg": 32720,
            "centroid": [-65.5, -33.6],
            "geometry": {"type": "Polygon", "coordinates": [[[-65.5, -33.6], [-65.49, -33.6], [-65.49, -33.59], [-65.5, -33.59], [-65.5, -33.6]]]},
        }
    )
    cn_res = compute_nrcs_cn(80.0, 75.0, "medium", 0.2)
    store.save_runoff_runs(
        fid,
        [
            {
                "id": "run-1",
                "field_id": fid,
                "name": "Corrida D-008",
                "rainfall_event_id": "ev-1",
                "rainfall_event_name": "Lluvia 80 mm",
                "is_active": True,
                "created_at": "2026-12-01T12:00:00Z",
                "cn_result": cn_res.to_dict(),
                "spatial_summary": {"field_runoff_generated_m3": 26920.0},
                "confidence": {"level": "medio"},
            }
        ],
    )
    obs = obs_svc.observaciones_del_lote(fid)
    por_var = {o["variable"]: o for o in obs}
    assert "escurrimiento_rango_min_mm" in por_var
    assert "escurrimiento_rango_max_mm" in por_var
    assert por_var["escurrimiento_rango_min_mm"]["valor"] == cn_res.runoff_range["q_min_mm"]
    assert por_var["escurrimiento_rango_max_mm"]["valor"] == cn_res.runoff_range["q_max_mm"]
    assert "AMC I–III" in por_var["escurrimiento_mm"]["nota"]
