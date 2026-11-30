#!/usr/bin/env python3
"""Generador reproducible de recortes de grilla geoidal (GTX) para San Luis.

Descarga y recorta las grillas geoidales oficiales publicadas por NGA / PROJ:
- EGM2008 (2.5 arc-min, us_nga_egm08_25.tif): para Copernicus GLO-30 y alturas EGM2008.
- EGM96 (15 arc-min, us_nga_egm96_15.tif): para Google GEM-15 y NASADEM.

Genera archivos binarios estándar PROJ GTX (.gtx) con cobertura completa sobre la provincia
de San Luis y margen de 0,5° (-37.5° a -30.5° latitud, -68.5° a -63.5° longitud), permitiendo transformaciones
geodésicas reales elipsoide (WGS84) <-> geoide (ortométrica) mediante pyproj de forma 100% offline.

Uso:
    python scripts/generar_grillas_geoide.py
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.env import Env

REPO_ROOT = Path(__file__).resolve().parent.parent
GEOID_DIR = REPO_ROOT / "data" / "geoid"

BOUNDS_SAN_LUIS = (-68.5, -37.5, -63.5, -30.5)  # (min_lon, min_lat, max_lon, max_lat)

SOURCES: dict[str, dict[str, Any]] = {
    "egm08": {
        "url": "https://cdn.proj.org/us_nga_egm08_25.tif",
        "gtx_filename": "egm08_san_luis.gtx",
        "description": "Recorte EGM2008 (NGA/PROJ) para San Luis",
    },
    "egm96": {
        "url": "https://cdn.proj.org/us_nga_egm96_15.tif",
        "gtx_filename": "egm96_san_luis.gtx",
        "description": "Recorte EGM96 (NGA/PROJ) para San Luis",
    },
}


def guardar_gtx(
    out_path: Path,
    lat_min: float,
    lon_min: float,
    dlat: float,
    dlon: float,
    grid_data: np.ndarray,
) -> None:
    """Escribe una grilla 2D en formato binario PROJ GTX (big-endian).

    La grilla debe estar ordenada de sur a norte (filas) y de oeste a este (columnas).
    """
    nrows, ncols = grid_data.shape
    header = struct.pack(">ddddII", float(lat_min), float(lon_min), float(dlat), float(dlon), int(nrows), int(ncols))
    data_be = np.asarray(grid_data, dtype=">f4")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(header)
        f.write(data_be.tobytes())


def extraer_recorte_geoidal(
    cog_url: str,
    bounds: tuple[float, float, float, float] = BOUNDS_SAN_LUIS,
) -> tuple[float, float, float, float, np.ndarray]:
    """Lee el recorte correspondiente a bounds desde un GeoTIFF COG geodésico."""
    min_lon, min_lat, max_lon, max_lat = bounds

    with Env(GDAL_HTTP_UNSAFESSL="YES"):
        with rasterio.open(cog_url) as ds:
            # Encontrar índices de píxeles
            # Nota: rasterio / transform usa coordenadas de esquina superior izquierda
            r_top, c_left = ds.index(min_lon, max_lat)
            r_bottom, c_right = ds.index(max_lon, min_lat)

            # Asegurar orden correcto de índices de filas
            r_min = min(r_top, r_bottom)
            r_max = max(r_top, r_bottom) + 1
            c_min = min(c_left, c_right)
            c_max = max(c_left, c_right) + 1

            window = rasterio.windows.Window(col_off=c_min, row_off=r_min, width=c_max - c_min, height=r_max - r_min)
            data = ds.read(1, window=window)

            # Coordenadas geográficas exactas de la ventana
            win_transform = ds.window_transform(window)
            dlon = abs(win_transform.a)
            dlat = abs(win_transform.e)

            # En el GeoTIFF las filas van de norte (arriba) a sur (abajo).
            # En GTX PROJ, las filas van de sur a norte (fila 0 = sur).
            # Invertimos el eje vertical:
            data_south_to_north = np.flipud(data)

            # Latitud y longitud de la esquina suroeste
            actual_lon_min = win_transform.c
            actual_lat_min = win_transform.f - (data.shape[0] * dlat)

            return actual_lat_min, actual_lon_min, dlat, dlon, data_south_to_north


def main() -> None:
    GEOID_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Generando recortes geoidales en {GEOID_DIR} ...")

    for key, info in SOURCES.items():
        out_file = GEOID_DIR / info["gtx_filename"]
        print(f"Extrayendo {key} desde {info['url']} ...")
        lat_min, lon_min, dlat, dlon, grid = extraer_recorte_geoidal(info["url"])
        print(f"  Grid {key}: shape={grid.shape}, lat=[{lat_min:.4f}, {lat_min + grid.shape[0]*dlat:.4f}], "
              f"lon=[{lon_min:.4f}, {lon_min + grid.shape[1]*dlon:.4f}], "
              f"N=[{grid.min():.2f} m, {grid.max():.2f} m]")
        guardar_gtx(out_file, lat_min, lon_min, dlat, dlon, grid)
        print(f"  [OK] Guardado {out_file.name} ({out_file.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
