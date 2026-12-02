"""Calcula la matriz de aciertos de bajos contra JRC Global Surface Water en los 2 lotes de prueba (#41)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.hydrology.jrc_validation import (  # noqa: E402
    evaluate_jrc_on_lot,
    format_jrc_markdown_table,
)


def main() -> None:
    lotes_dir = REPO_ROOT / "tests" / "fixtures" / "lotes"
    pares = [
        (lotes_dir / "san_luis_parcela_205.geojson", lotes_dir / "san_luis_parcela_205_dem.tif"),
        (lotes_dir / "san_luis_piedemonte_492.geojson", lotes_dir / "san_luis_piedemonte_492_dem.tif"),
    ]
    results = [evaluate_jrc_on_lot(gj, tif, conditioning_mode="preserve") for gj, tif in pares]
    print(format_jrc_markdown_table(results))


if __name__ == "__main__":
    main()
