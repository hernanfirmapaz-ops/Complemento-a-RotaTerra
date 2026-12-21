"""Tests offline para D-009 (Relieve por zona: Copernicus en llanura/piedemonte, variante C en sierra)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing import supuestos
from geoprocessing.dem import sources
from services.api.app.services import store, terrain
from tests.e2e.fixtures import SAMPLE_DIR, synthetic_square_field_geojson


def _write_geo_tif(path: Path, arr: np.ndarray, lon0: float, lat0: float, res_deg: float) -> Path:
    transform = from_origin(lon0, lat0, res_deg, res_deg)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[0],
        width=arr.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(arr.astype(np.float32), 1)
    return path


def test_d009_sierra_aplica_variante_c_y_aviso(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "runs")
    lote_gj = json.loads((SAMPLE_DIR / "san_luis_piedemonte_492.geojson").read_text(encoding="utf-8"))
    feat = lote_gj["features"][0]
    from geoprocessing.fields import parse_field_file

    lote = parse_field_file(json.dumps(feat).encode("utf-8"), filename="sierra.geojson")[0]
    fid = "a1b2c3d4"
    store.save_field(
        {
            "id": fid,
            "name": "Lote Sierra D-009",
            "geometry": lote.geometry,
            "utm_epsg": lote.utm_epsg,
            "area_ha": lote.area_ha,
            "centroid": list(lote.centroid),
        }
    )

    assert supuestos.SUPUESTO_GEM15_SESGO_REGIONAL_SAN_LUIS_M.valor == pytest.approx(3.10, abs=1e-6)
    assert supuestos.SUPUESTO_GEM15_SESGO_REGIONAL_SAN_LUIS_M.fuente_referencia == "Issue #20, corrida 46772783521 (D-009)"

    lon_c, lat_c = lote.centroid
    # Crear grilla Copernicus con pendiente de sierra (> 6 %) y GEM-15 con sesgo +3.10 m
    y_idx, _ = np.mgrid[0:60, 0:60]
    cop_z = (950.0 + y_idx * 20.0).astype(np.float32)
    gem_z = (950.0 + 3.10 + np.repeat(np.repeat(y_idx * 20.0, 2, axis=0), 2, axis=1)).astype(np.float32)

    def fake_fetch_cop(bbox, destino: Path):
        _write_geo_tif(destino, cop_z, lon_c - 0.05, lat_c + 0.05, 0.0018)
        return sources.copernicus_info(None)

    def fake_fetch_gem(bbox, destino: Path):
        return _write_geo_tif(destino, gem_z, lon_c - 0.05, lat_c + 0.05, 0.0009)

    monkeypatch.setattr(sources, "fetch_copernicus", fake_fetch_cop)
    monkeypatch.setattr(sources, "fetch_gem15", fake_fetch_gem)

    res = terrain.process_terrain(fid, sources.COPERNICUS_ID, adaptive_catchment=False, buffer_m=1000.0)
    assert res["parameters"]["terrain_zone"] == "sierra"
    assert res["parameters"]["d009_variante"] == "C_fusion_cop_gem15"
    # Por D-012 (N ≈ 11.000) sierra deja de ser "zona sin validar" y emite aviso de menor precisión respecto a llanura
    assert any(w["code"] == "zona_sierra_menor_precision" for w in res["quality"]["warnings"])
    assert any(w["message"] == "Precisión menor que en llanura (NMAD 0,98 m, D-012)" for w in res["quality"]["warnings"])


def test_d009_llanura_e_indeterminada_mantienen_copernicus_y_umbral_conservador(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "runs")
    from geoprocessing.fields import parse_field_file

    lote = parse_field_file(json.dumps(synthetic_square_field_geojson()).encode("utf-8"), filename="sq.geojson")[0]
    fid = "b2c3d4e5"
    store.save_field(
        {
            "id": fid,
            "name": "Lote Llanura D-009",
            "geometry": lote.geometry,
            "utm_epsg": lote.utm_epsg,
            "area_ha": lote.area_ha,
            "centroid": list(lote.centroid),
        }
    )

    lon_c, lat_c = lote.centroid
    cop_z = np.full((60, 60), 400.0, dtype=np.float32)

    def fake_fetch_cop(bbox, destino: Path):
        _write_geo_tif(destino, cop_z, lon_c - 0.05, lat_c + 0.05, 0.0018)
        return sources.copernicus_info(None)

    gem_called = False

    def fake_fetch_gem(bbox, destino: Path):
        nonlocal gem_called
        gem_called = True
        return None

    monkeypatch.setattr(sources, "fetch_copernicus", fake_fetch_cop)
    monkeypatch.setattr(sources, "fetch_gem15", fake_fetch_gem)

    res = terrain.process_terrain(fid, sources.COPERNICUS_ID, adaptive_catchment=False, buffer_m=1000.0)
    assert res["parameters"]["d009_variante"] == "A_copernicus_glo30"
    assert gem_called is False

    # Zona indeterminada -> umbral conservador actualizado por D-012 (sigma sierra 0.98 m -> 2.28 m)
    indet = supuestos.get_depression_threshold_for_zone(None)
    assert indet["zona_indeterminada"] is True
    assert indet["umbral_profundidad_m"] == pytest.approx(2.28, abs=1e-6)
