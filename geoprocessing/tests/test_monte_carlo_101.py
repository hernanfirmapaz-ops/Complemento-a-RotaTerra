"""Tests offline de incertidumbre Monte Carlo sobre el DEM y CN D-008 (#101)."""

from __future__ import annotations

import numpy as np
from rasterio.transform import from_origin

from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.monte_carlo import (
    MC_EXPLANATION_TEXT,
    estimate_monte_carlo_runtime_s,
    run_monte_carlo_uncertainty,
)


def _synthetic_dem_with_sink(shape: tuple[int, int] = (24, 24)) -> tuple[Dem, np.ndarray]:
    rows, cols = shape
    r_idx, c_idx = np.indices(shape)
    z = 400.0 + 0.01 * r_idx + 0.01 * c_idx
    # Depresión en el centro
    z[9:15, 9:15] -= 1.2
    dem = Dem(z=z.astype("float32"), transform=from_origin(260000.0, 6260000.0, 30.0, 30.0), crs="EPSG:32720")
    mask = np.zeros(shape, dtype=bool)
    mask[2:-2, 2:-2] = True
    return dem, mask


def test_monte_carlo_semilla_fija_percentiles_y_cn_d008():
    dem, mask = _synthetic_dem_with_sink()

    res1 = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        cn_ii_base=78.0,
        precipitation_mm=80.0,
        n_realizations=8,
        seed=12345,
    )
    res2 = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        cn_ii_base=78.0,
        precipitation_mm=80.0,
        n_realizations=8,
        seed=12345,
    )

    assert res1["status"] == "ok"
    assert res1["explicacion"] == MC_EXPLANATION_TEXT
    assert res1["depresion_terreno_ha"] == res2["depresion_terreno_ha"]
    assert res1["depresion_terreno_m3"] == res2["depresion_terreno_m3"]
    assert res1["escorrentia_q_mm"] == res2["escorrentia_q_mm"]
    np.testing.assert_allclose(
        res1["probabilidad_retencion_pct"],
        res2["probabilidad_retencion_pct"],
        equal_nan=True,
    )

    # P10 <= P50 <= P90 en todas las métricas
    for key in ("depresion_terreno_ha", "depresion_terreno_m3", "escorrentia_q_mm", "volumen_escurrido_m3"):
        band = res1[key]
        assert band["p10"] <= band["p50"] <= band["p90"], f"Banda inválida en {key}: {band}"

    # Rango CN estrictamente dentro de D-008 (AMC I - AMC III)
    cn_info = res1["cn_rango_d008"]
    assert cn_info["cn_i_amc_dry"] <= cn_info["cn_muestreado_min"] <= cn_info["cn_muestreado_max"] <= cn_info["cn_iii_amc_wet"]


def test_monte_carlo_banda_se_ensancha_al_aumentar_sigma():
    dem, mask = _synthetic_dem_with_sink()

    baja = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        sigma_dem_m=0.15,
        cn_ii_base=78.0,
        precipitation_mm=80.0,
        n_realizations=10,
        seed=99,
    )
    alta = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        sigma_dem_m=0.98,
        cn_ii_base=78.0,
        precipitation_mm=80.0,
        n_realizations=10,
        seed=99,
    )

    ancho_baja = baja["depresion_terreno_m3"]["p90"] - baja["depresion_terreno_m3"]["p10"]
    ancho_alta = alta["depresion_terreno_m3"]["p90"] - alta["depresion_terreno_m3"]["p10"]
    assert ancho_alta > ancho_baja


def test_monte_carlo_estimacion_regla_60s_segundo_plano():
    # DEM 5x5 km (200x200 = 40.000 celdas): N=50 supera 60 s -> segundo plano
    est_5km = estimate_monte_carlo_runtime_s(n_cells=40_000, n_realizations=50)
    assert est_5km["tiempo_estimado_total_s"] > 60.0
    assert est_5km["ejecutar_en_segundo_plano"] is True

    # Lote chico: N=10 < 60 s -> síncrono
    est_chico = estimate_monte_carlo_runtime_s(n_cells=2_500, n_realizations=10)
    assert est_chico["tiempo_estimado_total_s"] < 60.0
    assert est_chico["ejecutar_en_segundo_plano"] is False


def test_monte_carlo_dos_lotes_cn_distinto_y_409_sin_corrida(monkeypatch, tmp_path):
    import rasterio
    from starlette.testclient import TestClient

    from services.api.app.main import app
    from services.api.app.services import store
    from tests.e2e.fixtures import import_test_preset_field

    dem, mask = _synthetic_dem_with_sink()
    mc_cn65 = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        cn_ii_base=65.0,
        precipitation_mm=80.0,
        n_realizations=6,
        seed=7,
    )
    mc_cn88 = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mask,
        terrain_zone="llanura_medanosa",
        cn_ii_base=88.0,
        precipitation_mm=80.0,
        n_realizations=6,
        seed=7,
    )
    assert mc_cn65["escorrentia_q_mm"] != mc_cn88["escorrentia_q_mm"]
    assert mc_cn88["escorrentia_q_mm"]["p50"] > mc_cn65["escorrentia_q_mm"]["p50"]

    # Endpoint sin corrida hidrológica previa -> 409 sin default silencioso
    monkeypatch.setenv("ROTATERRA_DATA_DIR", str(tmp_path / "runs"))
    client = TestClient(app)
    f = import_test_preset_field(client, "llanura")
    field_id = f["id"]

    # Guardar terreno y DEM mínimo en store
    f_dir = store.field_dir(field_id)
    with rasterio.open(
        f_dir / "dem_utm.tif",
        "w",
        driver="GTiff",
        height=dem.z.shape[0],
        width=dem.z.shape[1],
        count=1,
        dtype="float32",
        crs=dem.crs,
        transform=dem.transform,
    ) as dst:
        dst.write(dem.z, 1)
    store.save_terrain(field_id, {"field_id": field_id, "quality": {"warnings": []}})

    r_409 = client.post(f"/api/v1/fields/{field_id}/hydrology/monte-carlo?n_realizations=4&seed=7")
    assert r_409.status_code == 409
    assert "CN II" in r_409.json()["detail"]

    # Con corrida hidrológica (CN real = 65) -> usa 65, nunca 78 fijo
    store.save_runoff_runs(
        field_id,
        [
            {
                "id": "run-1",
                "is_active": True,
                "cn_result": {"cn_ii_base": 65.0, "precipitation_mm": 80.0},
            }
        ],
    )
    r_ok = client.post(f"/api/v1/fields/{field_id}/hydrology/monte-carlo?n_realizations=4&seed=7")
    assert r_ok.status_code == 200
    assert r_ok.json()["cn_rango_d008"]["cn_ii_base"] == 65.0
