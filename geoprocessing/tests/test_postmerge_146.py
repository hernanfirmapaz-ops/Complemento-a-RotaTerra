"""Tests de cierre post-merge #146: cota en zona, validación ICESat-2 y año bisiesto ATL08."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
from rasterio.transform import from_origin

from geoprocessing.dem.icesat2 import ATL08Segment, classify_dem_terrain_zone
from geoprocessing.dem.terrain import Dem
from scripts.descargar_icesat2_atl08 import search_granules_by_year
from scripts.validar_icesat2_regional import validate_dem_by_blocks


def _write_geo_dem(path: Path, z: np.ndarray, lon0: float = -66.0, lat0: float = -33.0, res: float = 0.0005) -> Path:
    transform = from_origin(lon0, lat0, res, res)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=z.shape[0],
        width=z.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(z.astype("float32"), 1)
    return path


def test_lote_llano_a_900m_clasifica_como_piedemonte(tmp_path: Path):
    """#146: un lote completamente llano a 900 m de cota debe clasificarse como piedemonte (no llanura)."""
    z = np.full((60, 60), 900.0, dtype="float32")
    tif = tmp_path / "llano_900m.tif"
    transform = from_origin(500000.0, 6300000.0, 30.0, 30.0)
    with rasterio.open(
        tif,
        "w",
        driver="GTiff",
        height=60,
        width=60,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(z, 1)

    dem = Dem.open(tif)
    mascara = np.ones((60, 60), dtype=bool)
    zona, _diag = classify_dem_terrain_zone(dem=dem, mascara_lote=mascara)
    assert zona == "piedemonte"


def test_validate_dem_by_blocks_cota_900m_y_sin_campo_fijo_en_cero(tmp_path: Path):
    """#146: validate_dem_by_blocks clasifica 900 m llano como piedemonte y no devuelve descartados=0 fijo."""
    z = np.full((40, 40), 900.0, dtype="float32")
    dem_tif = _write_geo_dem(tmp_path / "dem_900m.tif", z)
    reg_slope_tif = _write_geo_dem(tmp_path / "reg_slope.tif", np.full((40, 40), 0.2, dtype="float32"))

    seg = ATL08Segment(
        segment_id=1,
        latitude=-33.01,
        longitude=-65.99,
        h_te_best_fit_m=900.0,
        h_te_uncertainty_m=0.5,
        terrain_slope=0.002,
        h_canopy_m=0.2,
        cloud_flag_atm=0,
        night_flag=1,
    )
    res = validate_dem_by_blocks(
        dem_path=dem_tif,
        segments=[seg],
        source_dem="copernicus_glo30",
        regional_slope_tif=reg_slope_tif,
    )
    assert res["status"] == "ok"
    assert "segmentos_descartados_campos_faltantes" not in res
    assert "piedemonte" in res["estratificacion_zona"]
    assert "llanura_medanosa" not in res["estratificacion_zona"]


def test_search_atl08_granules_incluye_29_febrero_en_bisiesto(monkeypatch):
    """#146: en años bisiestos la búsqueda de DEF incluye hasta el 29 de febrero."""
    calls: list[tuple[str, str]] = []

    class DummyEarthAccess:
        @staticmethod
        def search_data(**kwargs):
            calls.append(kwargs["temporal"])
            return []

    monkeypatch.setitem(sys.modules, "earthaccess", SimpleNamespace(search_data=DummyEarthAccess.search_data))
    search_granules_by_year([-67.0, -35.0, -65.0, -32.0], years=(2024,))
    assert ("2024-01-01", "2024-02-29") in calls
