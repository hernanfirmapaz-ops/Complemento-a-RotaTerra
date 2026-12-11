"""Calcula la matriz de aciertos de bajos contra JRC Global Surface Water y Sentinel-1 (#41)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.hydrology.jrc_validation import (  # noqa: E402
    evaluate_jrc_on_lot,
    evaluate_jrc_on_window,
    format_jrc_markdown_table,
    format_sentinel1_validation_details,
)
from geoprocessing.hydrology.sentinel1 import SIN_DATO_SENTINEL1  # noqa: E402
from geoprocessing.rainfall.rem_sanluis import (  # noqa: E402
    extract_annual_maxima_from_records,
    fetch_and_cache_rem_full_daily_series,
    find_nearest_rem_station,
    load_rem_annual_maxima_station,
)


def _centroid_from_geojson(gj_path: Path) -> tuple[float, float] | None:
    data = json.loads(gj_path.read_text(encoding="utf-8"))
    coords: list[tuple[float, float]] = []

    def _collect(obj: object) -> None:
        if isinstance(obj, list):
            if len(obj) >= 2 and isinstance(obj[0], (int, float)) and isinstance(obj[1], (int, float)):
                coords.append((float(obj[0]), float(obj[1])))
            else:
                for item in obj:
                    _collect(item)

    for feat in data.get("features", [data]):
        geom = feat.get("geometry") if isinstance(feat, dict) else None
        if isinstance(geom, dict):
            _collect(geom.get("coordinates"))
    if not coords:
        return None
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    return ((min(lons) + max(lons)) / 2.0, (min(lats) + max(lats)) / 2.0)


def _load_rem_extremes_2019_2026(lon: float, lat: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    station = find_nearest_rem_station(lon, lat)
    st_id = station["id"]
    rows = load_rem_annual_maxima_station(st_id)
    if not rows:
        try:
            records = fetch_and_cache_rem_full_daily_series(st_id)
            if records:
                rows = extract_annual_maxima_from_records(records)
        except Exception:
            rows = None

    events: list[dict[str, Any]] = []
    for r in rows or []:
        anio = int(r.get("anio") or 0)
        if 2019 <= anio <= 2026 and r.get("fecha"):
            pp = r.get("precipitacion_mm")
            if pp is None:
                pp = r.get("precipitacion_maxima_diaria_mm")
            events.append({
                "anio": anio,
                "fecha": str(r["fecha"]),
                "precipitacion_mm": float(pp) if pp is not None else None,
            })
    return station, events


def main() -> None:
    parser = argparse.ArgumentParser(description="Matriz de aciertos de bajos contra JRC Global Surface Water (#41).")
    parser.add_argument("--copernicus-tif", type=str, default=None, help="GeoTIFF local opcional de Copernicus GLO-30.")
    parser.add_argument("--jrc-tif", type=str, default=None, help="GeoTIFF local opcional de JRC Global Surface Water.")
    args = parser.parse_args()

    has_cdse_creds = bool(os.environ.get("CDSE_CLIENT_ID", "").strip() and os.environ.get("CDSE_CLIENT_SECRET", "").strip())

    lotes_dir = REPO_ROOT / "tests" / "fixtures" / "lotes"
    pares = [
        (lotes_dir / "san_luis_parcela_205.geojson", lotes_dir / "san_luis_parcela_205_dem.tif"),
        (lotes_dir / "san_luis_piedemonte_492.geojson", lotes_dir / "san_luis_piedemonte_492_dem.tif"),
    ]
    results = []
    for gj, tif in pares:
        r = evaluate_jrc_on_lot(gj, tif, conditioning_mode="preserve")
        r["sentinel1_estado"] = SIN_DATO_SENTINEL1
        results.append(r)

    for nombre_ventana in ("san_luis_llanura_jrc_5km.geojson", "san_luis_llanura_centroide_5km.geojson"):
        ventana_llanura = lotes_dir / nombre_ventana
        if not ventana_llanura.exists():
            continue
        centroid = _centroid_from_geojson(ventana_llanura)
        rem_station: dict[str, Any] | None = None
        rain_events: list[dict[str, Any]] = []
        if has_cdse_creds and centroid is not None:
            rem_station, rain_events = _load_rem_extremes_2019_2026(centroid[0], centroid[1])

        r = evaluate_jrc_on_window(
            ventana_llanura,
            conditioning_mode="preserve",
            copernicus_tif=Path(args.copernicus_tif) if args.copernicus_tif else None,
            jrc_tif=Path(args.jrc_tif) if args.jrc_tif else None,
            evaluate_sentinel1=has_cdse_creds,
            rain_events=rain_events,
            rem_station=rem_station,
        )
        if "sentinel1_estado" not in r:
            r["sentinel1_estado"] = SIN_DATO_SENTINEL1
        results.append(r)

    print(format_jrc_markdown_table(results, sentinel1_note=SIN_DATO_SENTINEL1))
    detalles = format_sentinel1_validation_details(results)
    if detalles:
        print()
        print(detalles)


if __name__ == "__main__":
    main()
