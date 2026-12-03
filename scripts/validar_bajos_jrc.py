"""Calcula la matriz de aciertos de bajos contra JRC Global Surface Water en los 2 lotes de prueba (#41)."""

from __future__ import annotations

import argparse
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Matriz de aciertos de bajos contra JRC Global Surface Water (#41).")
    parser.add_argument("--copernicus-tif", type=str, default=None, help="GeoTIFF local opcional de Copernicus GLO-30.")
    parser.add_argument("--jrc-tif", type=str, default=None, help="GeoTIFF local opcional de JRC Global Surface Water.")
    args = parser.parse_args()

    lotes_dir = REPO_ROOT / "tests" / "fixtures" / "lotes"
    pares = [
        (lotes_dir / "san_luis_parcela_205.geojson", lotes_dir / "san_luis_parcela_205_dem.tif"),
        (lotes_dir / "san_luis_piedemonte_492.geojson", lotes_dir / "san_luis_piedemonte_492_dem.tif"),
    ]
    results = [evaluate_jrc_on_lot(gj, tif, conditioning_mode="preserve") for gj, tif in pares]
    for nombre_ventana in ("san_luis_llanura_jrc_5km.geojson", "san_luis_llanura_centroide_5km.geojson"):
        ventana_llanura = lotes_dir / nombre_ventana
        if ventana_llanura.exists():
            results.append(
                evaluate_jrc_on_window(
                    ventana_llanura,
                    conditioning_mode="preserve",
                    copernicus_tif=Path(args.copernicus_tif) if args.copernicus_tif else None,
                    jrc_tif=Path(args.jrc_tif) if args.jrc_tif else None,
                )
            )
    print(format_jrc_markdown_table(results))


if __name__ == "__main__":
    main()
