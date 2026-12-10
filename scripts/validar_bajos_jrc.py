"""Calcula la matriz de aciertos de bajos contra JRC Global Surface Water en los 2 lotes de prueba (#41)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.hydrology.jrc_validation import (  # noqa: E402
    evaluate_jrc_on_lot,
    evaluate_jrc_on_window,
    format_jrc_markdown_table,
)
from geoprocessing.hydrology.sentinel1 import (  # noqa: E402
    SIN_DATO_SENTINEL1,
    compute_process_api_dimensions,
    get_cdse_access_token,
    search_sentinel1_passes,
)


def _bbox_from_geojson(gj_path: Path) -> tuple[float, float, float, float] | None:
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
    return (min(lons), min(lats), max(lons), max(lats))


def _check_sentinel1_for_window(gj_path: Path, has_cdse_creds: bool) -> str:
    if not has_cdse_creds:
        return SIN_DATO_SENTINEL1
    token, err = get_cdse_access_token()
    if token is None:
        return err or SIN_DATO_SENTINEL1
    bbox = _bbox_from_geojson(gj_path)
    if bbox is None:
        return SIN_DATO_SENTINEL1
    w_px, h_px = compute_process_api_dimensions(bbox)
    passes, _meta = search_sentinel1_passes(bbox, "2024-02-01T00:00:00Z", "2024-02-10T23:59:59Z")
    return f"ok ({len(passes)} escenas STAC, {w_px}x{h_px} px)"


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
        if ventana_llanura.exists():
            r = evaluate_jrc_on_window(
                ventana_llanura,
                conditioning_mode="preserve",
                copernicus_tif=Path(args.copernicus_tif) if args.copernicus_tif else None,
                jrc_tif=Path(args.jrc_tif) if args.jrc_tif else None,
            )
            r["sentinel1_estado"] = _check_sentinel1_for_window(ventana_llanura, has_cdse_creds)
            results.append(r)
    print(format_jrc_markdown_table(results, sentinel1_note=SIN_DATO_SENTINEL1))


if __name__ == "__main__":
    main()
