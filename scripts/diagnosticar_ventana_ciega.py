"""Script reproducible del diagnóstico de depresiones en la ventana ciega (#41, Closes #180).

Calcula área, profundidad máxima y relieve circundante por depresión sobre el DEM,
y opcionalmente cruza con bandas Sentinel-2 L2A (B04, B08, SCL) locales para reportar
NDVI medio y porcentajes reales de clases SCL (4 = vegetación, 5 = no vegetado, 6 = agua).

Uso reproducible (offline con archivos locales):
    PYTHONPATH=. python scripts/diagnosticar_ventana_ciega.py \
        --geojson tests/fixtures/lotes/san_luis_llanura_centroide_5km.geojson \
        --dem-tif <ruta_copernicus_s35_w066.tif> \
        [--s2-b04-tif <B04.tif> --s2-b08-tif <B08.tif> --s2-scl-tif <SCL.tif>]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.warp import Resampling, calculate_default_transform, reproject

from geoprocessing.dem.icesat2 import classify_dem_terrain_zone
from geoprocessing.dem.quality import field_mask
from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.conditioning import condition_dem
from geoprocessing.hydrology.jrc_validation import _load_validation_polygon
from geoprocessing.supuestos import get_depression_threshold_for_zone


def _reproject_to_dem(src_tif: Path, dem: Dem, resampling: Resampling) -> np.ndarray:
    dst = np.full(dem.z.shape, np.nan, dtype=np.float32)
    with rasterio.open(src_tif) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=dst,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=dem.transform,
            dst_crs=dem.crs,
            dst_nodata=np.nan,
            resampling=resampling,
        )
    return dst


def analyze_blind_window(
    *,
    geojson_path: Path,
    dem_tif_path: Path,
    s2_b04_tif: Path | None = None,
    s2_b08_tif: Path | None = None,
    s2_scl_tif: Path | None = None,
    ring_pixels: int = 3,
) -> dict[str, Any]:
    """Ejecuta el diagnóstico reproducible de depresiones, relieve circundante y S2/SCL."""
    lote_name, geom, epsg, (lon_c, lat_c), _, _ = _load_validation_polygon(geojson_path)
    dem = Dem.open(dem_tif_path)
    if dem.crs is not None and rasterio.crs.CRS.from_user_input(dem.crs).is_geographic:
        import tempfile

        dst_crs = f"EPSG:{epsg}"
        with tempfile.TemporaryDirectory() as td:
            utm_path = Path(td) / "dem_utm.tif"
            with rasterio.open(dem_tif_path) as src:
                tr_utm, w_utm, h_utm = calculate_default_transform(
                    src.crs, dst_crs, src.width, src.height, *src.bounds, resolution=30.0
                )
                prof = src.profile.copy()
                prof.update(crs=dst_crs, transform=tr_utm, width=w_utm, height=h_utm)
                with rasterio.open(utm_path, "w", **prof) as dst:
                    reproject(
                        source=rasterio.band(src, 1),
                        destination=rasterio.band(dst, 1),
                        src_transform=src.transform,
                        src_crs=src.crs,
                        dst_transform=tr_utm,
                        dst_crs=dst_crs,
                        resampling=Resampling.bilinear,
                    )
            dem = Dem.open(utm_path)
    mascara = field_mask(geom, epsg, dem.transform, dem.z.shape)
    zona, _ = classify_dem_terrain_zone(dem=dem, mascara_lote=mascara, lat=lat_c, lon=lon_c)
    umbral_m = float(get_depression_threshold_for_zone(zona)["umbral_profundidad_m"])

    _, sink_depth_m, dep_id_grid, deps = condition_dem(
        dem=dem,
        mascara_lote=mascara,
        mode="preserve",
        terrain_zone=zona,
    )

    ndvi_grid: np.ndarray | None = None
    if s2_b04_tif is not None and s2_b08_tif is not None:
        b04 = _reproject_to_dem(s2_b04_tif, dem, Resampling.bilinear)
        b08 = _reproject_to_dem(s2_b08_tif, dem, Resampling.bilinear)
        denom = b08 + b04
        ndvi_grid = np.where(np.abs(denom) > 1e-6, (b08 - b04) / denom, np.nan)

    scl_grid: np.ndarray | None = None
    if s2_scl_tif is not None:
        scl_grid = _reproject_to_dem(s2_scl_tif, dem, Resampling.nearest)

    rows_h, cols_w = dem.z.shape
    dep_rows: list[dict[str, Any]] = []
    for d in deps:
        if not getattr(d, "in_field", True) or float(d.max_depth_m) < umbral_m:
            continue
        d_mask = (dep_id_grid == int(d.id)) & mascara
        if not np.any(d_mask):
            continue
        ys, xs = np.where(d_mask)
        y0, y1 = max(0, int(ys.min()) - ring_pixels), min(rows_h, int(ys.max()) + ring_pixels + 1)
        x0, x1 = max(0, int(xs.min()) - ring_pixels), min(cols_w, int(xs.max()) + ring_pixels + 1)
        ring_z = dem.z[y0:y1, x0:x1]
        dep_z_min = float(np.nanmin(dem.z[d_mask]))
        relieve_circ_m = round(float(np.nanmax(ring_z)) - dep_z_min, 2)

        ndvi_med = None
        if ndvi_grid is not None:
            vals = ndvi_grid[d_mask]
            vals = vals[np.isfinite(vals)]
            if vals.size > 0:
                ndvi_med = round(float(np.median(vals)), 2)

        scl_stats = None
        if scl_grid is not None:
            svals = scl_grid[d_mask]
            svals = svals[np.isfinite(svals)]
            if svals.size > 0:
                tot = float(svals.size)
                scl_stats = {
                    "scl_4_vegetacion_pct": round(100.0 * float(np.count_nonzero(svals == 4)) / tot, 1),
                    "scl_5_no_vegetado_pct": round(100.0 * float(np.count_nonzero(svals == 5)) / tot, 1),
                    "scl_6_agua_pct": round(100.0 * float(np.count_nonzero(svals == 6)) / tot, 1),
                }

        dep_rows.append(
            {
                "id": int(d.id),
                "area_ha": round(float(d.area_ha), 2),
                "prof_max_m": round(float(d.max_depth_m), 2),
                "relieve_circundante_m": relieve_circ_m,
                "ndvi_mediano": ndvi_med,
                "scl": scl_stats,
            }
        )

    return {
        "lote": lote_name,
        "zona": zona or "indeterminada",
        "umbral_m": umbral_m,
        "n_depresiones": len(dep_rows),
        "area_total_ha": round(sum(r["area_ha"] for r in dep_rows), 2),
        "depresiones": dep_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnóstico reproducible de ventana ciega (#41, #180)")
    parser.add_argument(
        "--geojson",
        default="tests/fixtures/lotes/san_luis_llanura_centroide_5km.geojson",
        help="Ruta al GeoJSON de la ventana/lote",
    )
    parser.add_argument("--dem-tif", required=True, help="Ruta al GeoTIFF DEM local")
    parser.add_argument("--s2-b04-tif", default=None, help="Opcional: banda Sentinel-2 B04")
    parser.add_argument("--s2-b08-tif", default=None, help="Opcional: banda Sentinel-2 B08")
    parser.add_argument("--s2-scl-tif", default=None, help="Opcional: banda Sentinel-2 SCL")
    args = parser.parse_args()

    res = analyze_blind_window(
        geojson_path=Path(args.geojson),
        dem_tif_path=Path(args.dem_tif),
        s2_b04_tif=Path(args.s2_b04_tif) if args.s2_b04_tif else None,
        s2_b08_tif=Path(args.s2_b08_tif) if args.s2_b08_tif else None,
        s2_scl_tif=Path(args.s2_scl_tif) if args.s2_scl_tif else None,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
