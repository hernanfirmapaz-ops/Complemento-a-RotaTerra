"""Tests offline del script reproducible de diagnóstico de ventana ciega (#41, #180)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

from scripts.diagnosticar_ventana_ciega import analyze_blind_window


def test_analyze_blind_window_offline_with_synthetic_dem_and_s2(tmp_path: Path):
    gj_path = tmp_path / "lote.geojson"
    gj = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "ventana_sintetica"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [-65.850, -34.760],
                        [-65.840, -34.760],
                        [-65.840, -34.750],
                        [-65.850, -34.750],
                        [-65.850, -34.760],
                    ]],
                },
            }
        ],
    }
    gj_path.write_text(json.dumps(gj), encoding="utf-8")

    # Proyectar esquina a EPSG:32720 (UTM 20S, 30 m) para que la prueba corra en < 1 s
    tr = Transformer.from_crs("EPSG:4326", "EPSG:32720", always_xy=True)
    x0, y1 = tr.transform(-65.852, -34.748)
    transform = from_origin(x0, y1, 30.0, 30.0)

    z = np.full((40, 40), 200.0, dtype=np.float32)
    z[16:24, 16:24] = 197.5

    dem_tif = tmp_path / "dem.tif"
    b04_tif = tmp_path / "b04.tif"
    b08_tif = tmp_path / "b08.tif"
    scl_tif = tmp_path / "scl.tif"

    for path, arr, dtype in (
        (dem_tif, z, "float32"),
        (b04_tif, np.full((40, 40), 0.15, dtype=np.float32), "float32"),
        (b08_tif, np.full((40, 40), 0.27, dtype=np.float32), "float32"),  # NDVI = (0.27-0.15)/0.42 ≈ 0.29
        (scl_tif, np.full((40, 40), 5, dtype=np.uint8), "uint8"),  # SCL 5 = no vegetado
    ):
        with rasterio.open(
            path, "w", driver="GTiff", height=40, width=40, count=1, dtype=dtype, crs="EPSG:32720", transform=transform
        ) as dst:
            dst.write(arr, 1)

    res = analyze_blind_window(
        geojson_path=gj_path,
        dem_tif_path=dem_tif,
        s2_b04_tif=b04_tif,
        s2_b08_tif=b08_tif,
        s2_scl_tif=scl_tif,
    )
    assert res["n_depresiones"] == 1
    dep = res["depresiones"][0]
    assert dep["prof_max_m"] >= 2.0
    assert dep["relieve_circundante_m"] >= 2.0
    assert abs(dep["ndvi_mediano"] - 0.29) <= 0.02
    assert dep["scl"]["scl_5_no_vegetado_pct"] == 100.0
    assert dep["scl"]["scl_6_agua_pct"] == 0.0
