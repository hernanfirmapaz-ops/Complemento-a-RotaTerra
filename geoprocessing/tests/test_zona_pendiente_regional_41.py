"""Tests offline de aceptación para D-010 (clasificación de zona por pendiente regional 1 km + cota)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing.dem.icesat2 import classify_dem_terrain_zone
from geoprocessing.dem.quality import field_mask
from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.jrc_validation import _load_validation_polygon


def _build_synthetic_dem(tmp_path: Path, name: str, z: np.ndarray, pixel_m: float = 30.0) -> tuple[Dem, np.ndarray]:
    tif = tmp_path / f"{name}.tif"
    transform = from_origin(250_000.0, 6_250_000.0, pixel_m, pixel_m)
    with rasterio.open(
        tif,
        "w",
        driver="GTiff",
        height=z.shape[0],
        width=z.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(z.astype(np.float32), 1)
    dem = Dem.open(tif)
    mascara = np.ones(z.shape, dtype=bool)
    return dem, mascara


def test_d010_sayape_y_centroide_medanos_dan_llanura_medanosa(tmp_path: Path):
    # Relieve sintético de llanura medanosa con médanos/barrancas locales (> 2.5 % local) pero pendiente regional < 0.5 % y cota ~450 m
    ny, nx = 80, 80
    yy, xx = np.mgrid[0:ny, 0:nx]
    # Tendencia regional suave (~0.2 %): 496 m + 0.002 * 30 * xx; ondas de médanos de +-1.5 m cada ~180 m (6 px)
    z_sayape = 496.0 + 0.06 * xx + 1.5 * np.sin(2.0 * np.pi * xx / 6.0)
    dem_s, mask_s = _build_synthetic_dem(tmp_path, "sayape_sint", z_sayape)
    zona_s, diag_s = classify_dem_terrain_zone(dem_s, mask_s)
    assert zona_s == "llanura_medanosa"
    assert diag_s["pendiente_local_pct"] > 1.5  # médanos inflan pendiente local
    assert diag_s["pendiente_regional_pct"] < 0.5

    z_cent = 407.0 + 0.05 * xx + 0.8 * np.sin(2.0 * np.pi * yy / 6.0)
    dem_c, mask_c = _build_synthetic_dem(tmp_path, "centroide_sint", z_cent)
    zona_c, diag_c = classify_dem_terrain_zone(dem_c, mask_c)
    assert zona_c == "llanura_medanosa"
    assert diag_c["pendiente_regional_pct"] < 0.5


def test_d010_parcela_205_y_trapiche_492_en_fixtures_reales():
    lotes_dir = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "lotes"

    # Parcela 205 -> piedemonte
    _, geom_205, epsg_205, (lon_205, lat_205), _, _ = _load_validation_polygon(
        lotes_dir / "san_luis_parcela_205.geojson"
    )
    dem_205 = Dem.open(lotes_dir / "san_luis_parcela_205_dem.tif")
    mask_205 = field_mask(geom_205, epsg_205, dem_205.transform, dem_205.z.shape)
    zona_205, diag_205 = classify_dem_terrain_zone(dem_205, mask_205, lat=lat_205, lon=lon_205)
    assert zona_205 == "piedemonte"
    assert diag_205["cota_media_m"] == pytest.approx(767.8, abs=5.0)

    # El Trapiche #492 -> sierra
    _, geom_492, epsg_492, (lon_492, lat_492), _, _ = _load_validation_polygon(
        lotes_dir / "san_luis_piedemonte_492.geojson"
    )
    dem_492 = Dem.open(lotes_dir / "san_luis_piedemonte_492_dem.tif")
    mask_492 = field_mask(geom_492, epsg_492, dem_492.transform, dem_492.z.shape)
    zona_492, diag_492 = classify_dem_terrain_zone(dem_492, mask_492, lat=lat_492, lon=lon_492)
    assert zona_492 == "sierra"
    assert diag_492["cota_media_m"] >= 1000.0
