"""Tests offline para el experimento de relieve (Refs #20): variantes A, B y C con ATL08 100 m y 20 m."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing.dem.fusion import apply_bias_correction_raster, build_fusion_cop_gem15_raster
from geoprocessing.dem.validation import convert_orthometric_to_ellipsoidal
from scripts.validar_icesat2_regional import run_validation


def _write_geo_tif(path: Path, arr: np.ndarray, origin_lon: float = -65.5, origin_lat: float = -33.5, res_deg: float = 0.0002) -> Path:
    transform = from_origin(origin_lon, origin_lat, res_deg, res_deg)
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


def test_fusion_bias_correction_y_cover_mask(tmp_path: Path):
    cop = np.full((32, 32), 500.0, dtype=np.float32)
    gem = np.full((64, 64), 504.0, dtype=np.float32)
    # Detalle local de 1 m en el centro de GEM-15
    gem[28:36, 28:36] += 1.0

    cop_tif = _write_geo_tif(tmp_path / "cop.tif", cop, res_deg=0.0003)
    gem_tif = _write_geo_tif(tmp_path / "gem.tif", gem, res_deg=0.00015)

    gem_corr_tif = apply_bias_correction_raster(gem_tif, bias_median_m=4.0, out_tif=tmp_path / "gem_corr.tif")
    with rasterio.open(gem_corr_tif) as src:
        arr_corr = src.read(1)
        assert float(np.median(arr_corr)) == pytest.approx(500.0, abs=1e-4)

    # Sin capa de cobertura: conserva tendencia de Copernicus + detalle de GEM-15
    fusion_tif = build_fusion_cop_gem15_raster(
        cop_tif=cop_tif,
        gem_corr_tif=gem_corr_tif,
        out_tif=tmp_path / "fusion.tif",
        lowpass_radius_m=90.0,
    )
    with rasterio.open(fusion_tif) as src:
        f_arr = src.read(1)
        assert float(f_arr[32, 32]) > float(f_arr[5, 5])

    # Con capa de cobertura (árboles/construcciones): en la máscara usa directamente gem_corr
    mask = np.zeros((64, 64), dtype=np.float32)
    mask[10:15, 10:15] = 1.0
    mask_tif = _write_geo_tif(tmp_path / "cover.tif", mask, res_deg=0.00015)
    fusion_cov_tif = build_fusion_cop_gem15_raster(
        cop_tif=cop_tif,
        gem_corr_tif=gem_corr_tif,
        out_tif=tmp_path / "fusion_cov.tif",
        lowpass_radius_m=90.0,
        cover_mask_tif=mask_tif,
    )
    with rasterio.open(fusion_cov_tif) as src, rasterio.open(gem_corr_tif) as gsrc:
        fc_arr = src.read(1)
        gc_arr = gsrc.read(1)
        np.testing.assert_allclose(fc_arr[10:15, 10:15], gc_arr[10:15, 10:15], atol=1e-4)


def test_run_validation_experimento_relieve_100m_y_20m(tmp_path: Path):
    # Grilla sobre San Luis (-65.5 a -65.45 lon, -33.55 a -33.50 lat)
    cop = np.full((40, 40), 500.0, dtype=np.float32)
    gem = np.full((80, 80), 503.5, dtype=np.float32)
    cop_tif = _write_geo_tif(tmp_path / "cop.tif", cop, origin_lon=-65.50, origin_lat=-33.50, res_deg=0.0003)
    gem_tif = _write_geo_tif(tmp_path / "gem.tif", gem, origin_lon=-65.50, origin_lat=-33.50, res_deg=0.00015)
    nasa_tif = _write_geo_tif(tmp_path / "nasa.tif", cop, origin_lon=-65.50, origin_lat=-33.50, res_deg=0.0003)

    features_100m = []
    features_20m = []
    for idx in range(12):
        lon = -65.495 + idx * 0.0006
        lat = -33.505 - idx * 0.0005
        h_ell = float(convert_orthometric_to_ellipsoidal(lon, lat, 500.0, source_geoid="EGM2008"))
        canopy = 0.2 if idx % 2 == 0 else 2.5
        features_100m.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "segment_id": f"gt1l_{idx}",
                    "granule_id": "ATL08_20240101_007.h5",
                    "acquisition_date": "2024-01-01",
                    "cloud_flag_atm": 0,
                    "night_flag": 1,
                    "terrain_slope": 0.005,
                    "h_te_uncertainty_m": 0.3,
                    "h_te_best_fit_m": h_ell,
                    "h_canopy_m": canopy,
                },
            }
        )
        features_20m.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "segment_id": f"gt1l_20m_{idx}",
                    "granule_id": "ATL08_20240101_007.h5",
                    "acquisition_date": "2024-01-01",
                    "cloud_flag_atm": 0,
                    "night_flag": 1,
                    "terrain_slope": 0.005,
                    "h_te_uncertainty_m": 0.3,
                    "latitude_20": lat,
                    "longitude_20": lon,
                    "h_te_best_fit_20m": h_ell,
                    "h_canopy_20m": canopy,
                },
            }
        )

    seg_100 = tmp_path / "seg_100m.geojson"
    seg_20 = tmp_path / "seg_20m.geojson"
    seg_100.write_text(json.dumps({"type": "FeatureCollection", "features": features_100m}), encoding="utf-8")
    seg_20.write_text(json.dumps({"type": "FeatureCollection", "features": features_20m}), encoding="utf-8")

    out_dir = tmp_path / "out"
    res = run_validation(
        segments_geojson=seg_100,
        segments_20m_geojson=seg_20,
        out_dir=out_dir,
        copernicus_tif=cop_tif,
        gem15_tif=gem_tif,
        nasadem_tif=nasa_tif,
    )

    exp = res["experiment_results"]
    assert "100m" in exp["by_resolution"]
    assert "20m" in exp["by_resolution"]
    for rk in ("100m", "20m"):
        for vk in ("A_copernicus_glo30", "B_gem15_sesgo_corregido", "C_fusion_cop_gem15"):
            assert exp["by_resolution"][rk][vk]["status"] == "ok"
            assert exp["by_resolution"][rk][vk]["n_segmentos"] == 12
        assert abs(exp["by_resolution"][rk]["B_gem15_sesgo_corregido"]["sesgo_mediana_m"]) < 0.05

    md = (out_dir / "resultado_icesat2.md").read_text(encoding="utf-8")
    assert "Experimento de relieve (Refs #20): Variantes A, B y C (100 m y 20 m)" in md
    assert "Segmentos 20 m" in md
    assert "B · GEM-15 (sesgo corregido)" in md
    assert "C · Fusión (Copernicus paso bajo + detalle GEM-15)" in md
