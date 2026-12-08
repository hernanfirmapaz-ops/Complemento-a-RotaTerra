"""Tests para #47 (Spec 030): cubetas preservadas (flujo con grilla rellena, almacenamiento original) y definición unificada de 'bajo'."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from geoprocessing import supuestos
from geoprocessing.agronomy.zonation import classify_hydro_agronomic_zones
from tests.e2e.fixtures import synthetic_square_field_geojson, write_closed_depression_dem


def test_definicion_unificada_bajo_usa_umbral_d003_d005_y_encharcamiento():
    z = np.full((5, 5), 100.0, dtype=float)
    slope = np.full((5, 5), 0.3, dtype=float)
    twi = np.full((5, 5), 8.0, dtype=float)
    spi = np.full((5, 5), 0.1, dtype=float)
    mascara = np.ones((5, 5), dtype=bool)

    # Actualizado por D-012: sigma llanura_medanosa = 0.34 m -> umbral = 1.645 * sqrt(2) * 0.34 = 0.79 m
    umbral_llanura = float(supuestos.get_depression_threshold_for_zone("llanura_medanosa")["umbral_profundidad_m"])
    assert umbral_llanura == pytest.approx(0.79, abs=1e-6)

    sink = np.zeros((5, 5), dtype=float)
    # Celda (1,1): depresión 0.50 m (< 0.79 m) -> NO es bajo
    sink[1, 1] = 0.50
    # Celda (2,2): depresión >= 0.79 m -> SÍ es bajo
    sink[2, 2] = umbral_llanura

    water = np.zeros((5, 5), dtype=float)
    # Celda (3,3): sin depresión topográfica, pero lámina >= UMBRAL_ENCHARCAMIENTO_MOTOR_M (0.05 m) -> SÍ es bajo
    water[3, 3] = float(supuestos.UMBRAL_ENCHARCAMIENTO_MOTOR_M.valor)

    zone_grid, _ = classify_hydro_agronomic_zones(
        z=z,
        slope_pct=slope,
        sink_depth_m=sink,
        twi=twi,
        spi=spi,
        mascara_lote=mascara,
        pixel_size_m=30.0,
        max_water_depth_m=water,
        depression_threshold_m=umbral_llanura,
    )

    assert int(zone_grid[1, 1]) != 4
    assert int(zone_grid[2, 2]) == 4
    assert int(zone_grid[3, 3]) == 4


def test_preserve_usa_grilla_rellena_para_flujo_y_original_para_almacenamiento(
    tmp_path: Path,
    monkeypatch,
):
    from services.api.app.main import app
    from services.api.app.services import store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "runs")
    client = TestClient(app)

    gj = json.dumps(synthetic_square_field_geojson()).encode("utf-8")
    r_imp = client.post(
        "/api/v1/fields/import",
        files={"file": ("lote.geojson", gj, "application/geo+json")},
        data={"default_name": "Lote Cubeta 47"},
    )
    assert r_imp.status_code == 201, r_imp.text
    fid = r_imp.json()["fields"][0]["id"]

    dem_path = write_closed_depression_dem(tmp_path / "cubeta.tif")
    with dem_path.open("rb") as fh:
        r_dem = client.post(
            f"/api/v1/fields/{fid}/terrain/process",
            files={"file": ("cubeta.tif", fh, "image/tiff")},
            data={"source_id": "upload", "buffer_m": "300", "source_name": "DEM Sintético Cubeta"},
        )
    assert r_dem.status_code == 200, r_dem.text

    # Default es 'preserve' según Spec 030 / #47
    r = client.post(f"/api/v1/fields/{fid}/hydrology/static", json={})
    assert r.status_code == 200, r.text
    hydro = r.json()
    assert hydro["parameters"]["conditioning_mode_applied"] == "preserve"
    assert hydro["summary"]["depressions_filled_count"] == 0
    assert hydro["summary"]["total_depression_volume_in_field_m3"] > 0.0
    assert hydro["summary"]["mfd_mass_balance_error"] <= 1e-4
