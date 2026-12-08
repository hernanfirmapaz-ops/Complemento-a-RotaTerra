"""Test offline para validar que ICESat-2 estratifique segmentos con criterio D-010 (pendiente regional + cota)."""

from __future__ import annotations

import numpy as np
import rasterio
from rasterio.transform import from_origin

from geoprocessing.dem.icesat2 import ATL08Segment, validate_regional_dem_icesat2
from geoprocessing.dem.validation import convert_orthometric_to_ellipsoidal
from scripts.validar_icesat2_regional import validate_dem_by_blocks


def test_icesat2_segmento_sobre_medano_en_llanura_queda_en_llanura_medanosa(tmp_path):
    # DEM sintético EPSG:32720 (80x80 celdas a 30 m):
    # Cota base ~450 m, pendiente regional muy suave (~0.2%), con un médano local empinado en el centro
    ny, nx = 80, 80
    pixel_m = 30.0
    yy, xx = np.mgrid[0:ny, 0:nx]
    # Médano gaussiano localizado (radio ~90 m, altura 3.5 m) -> pendiente local > 4% pero pendiente regional < 0.5%
    dist2 = ((xx - 40.0) ** 2 + (yy - 40.0) ** 2) / (3.0 ** 2)
    z = (450.0 + 0.06 * xx + 3.5 * np.exp(-dist2)).astype(np.float32)

    tif = tmp_path / "medano_llanura.tif"
    transform = from_origin(260_000.0, 6_250_000.0, pixel_m, pixel_m)
    with rasterio.open(
        tif,
        "w",
        driver="GTiff",
        height=ny,
        width=nx,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(z, 1)

    # Coordenada del centro del médano en WGS84
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:32720", "EPSG:4326", always_xy=True)
    lon_c, lat_c = tr.transform(260_000.0 + 40.5 * pixel_m, 6_250_000.0 - 40.5 * pixel_m)
    z_val = float(z[40, 40])
    h_ell = float(convert_orthometric_to_ellipsoidal(lon_c, lat_c, z_val, source_geoid="EGM2008"))

    # El segmento trae pendiente LOCAL alta (terrain_slope = 0.08 -> 8.0%, que antes iba a 'sierra'),
    # pero la pendiente REGIONAL D-010 del DEM suavizado (1 km) es < 0.50 % y cota < 750 m -> 'llanura_medanosa'.
    seg = ATL08Segment(
        segment_id="seg_medano_1",
        latitude=lat_c,
        longitude=lon_c,
        h_te_best_fit_m=h_ell,
        h_te_uncertainty_m=0.3,
        terrain_slope=0.08,
        h_canopy_m=0.1,
        cloud_flag_atm=0,
        night_flag=1,
        granule_id="ATL08_20240101_007.h5",
    )

    rep_core = validate_regional_dem_icesat2(tif, [seg], source_dem="copernicus_glo30")
    assert rep_core["status"] == "ok"
    assert "llanura_medanosa" in rep_core["estratificacion_zona"]
    assert rep_core["estratificacion_zona"]["llanura_medanosa"]["count"] == 1
    assert "sierra" not in rep_core["estratificacion_zona"]

    rep_script = validate_dem_by_blocks(tif, [seg], source_dem="copernicus_glo30")
    assert rep_script["status"] == "ok"
    assert "llanura_medanosa" in rep_script["estratificacion_zona"]
    assert rep_script["estratificacion_zona"]["llanura_medanosa"]["count"] == 1
    assert "sierra" not in rep_script["estratificacion_zona"]
