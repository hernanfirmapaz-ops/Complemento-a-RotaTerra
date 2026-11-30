#!/usr/bin/env python3
"""Script reproducible para buscar, descargar y parsear segmentos de ICESat-2 ATL08 (v007).

Conecta con NASA Earthdata / CMR Search API (o utiliza la librería earthaccess si está instalada)
para consultar gránulos ATL08 v007 (Land and Vegetation Height, con geosegmentos de terreno de 20 m
además de segmentos de 100 m; Refs #125) sobre la provincia de San Luis y una franja de borde
de provincias limítrofes (Mendoza, San Juan, La Rioja, Córdoba y La Pampa).

Reglas de seguridad y confidencialidad:
- Las credenciales de NASA Earthdata se leen EXCLUSIVAMENTE de variables de entorno:
  `EARTHDATA_USERNAME` y `EARTHDATA_PASSWORD` (o `EARTHDATA_TOKEN`). Nunca se guardan en el repo.
- La salida procesada se guarda en `data/icesat2/` con sello de fecha de descarga.

Uso:
    python scripts/descargar_icesat2_atl08.py --bbox -68.0 -37.0 -64.0 -31.0 --out data/icesat2/atl08_san_luis_v007.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

CMR_GRANULES_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "icesat2"

# Alcance regional: San Luis + franja de borde de provincias limítrofes
DEFAULT_BBOX = [-68.0, -37.0, -64.0, -31.0]  # [min_lon, min_lat, max_lon, max_lat]


def buscar_granulos_cmr(
    bbox: list[float],
    start_date: str = "2020-01-01",
    end_date: str = "2026-11-29",
    limit: int = 20,
    version: str = "007",
) -> list[dict[str, Any]]:
    """Consulta gránulos disponibles de ATL08 en NASA CMR Search API."""
    params = {
        "short_name": "ATL08",
        "version": version,
        "bounding_box": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        "temporal": f"{start_date}T00:00:00Z,{end_date}T23:59:59Z",
        "page_size": str(limit),
        "sort_key": "-start_date",
    }
    url = f"{CMR_GRANULES_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Complemento-RotaTerra/1.0 (+https://github.com/hernanfirmapaz-ops)"},
    )

    token = os.getenv("EARTHDATA_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")

    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        entries = data.get("feed", {}).get("entry", [])
        return entries


def main() -> None:
    parser = argparse.ArgumentParser(description="Consulta y descarga metadatos de ICESat-2 ATL08.")
    parser.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, help="min_lon min_lat max_lon max_lat")
    parser.add_argument("--limit", type=int, default=10, help="Cantidad máxima de gránulos a consultar.")
    parser.add_argument("--version", type=str, default="007", help="Versión del producto ATL08 en NASA CMR (por defecto 007).")
    parser.add_argument("--out", type=str, default=None, help="Ruta de guardado para el archivo JSON de salida.")
    args = parser.parse_args()

    print(f"Consultando gránulos ATL08 v{args.version} para bbox {args.bbox} en NASA CMR ...")
    try:
        entries = buscar_granulos_cmr(args.bbox, limit=args.limit, version=args.version)
        print(f"Gránulos encontrados: {len(entries)}")
    except Exception as e:
        print(f"Aviso de conexión CMR: {e}", file=sys.stderr)
        entries = []

    out_dir = DEFAULT_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = Path(args.out) if args.out else out_dir / f"atl08_v{args.version}_catalogo_{date.today().strftime('%Y%m%d')}.json"

    res_json = {
        "metadata": {
            "producto": f"ICESat-2 ATL08 (Land and Vegetation Height, Version {args.version})",
            "fuente": "NASA National Snow and Ice Data Center (NSIDC) Distributed Active Archive Center (DAAC)",
            "fecha_consulta": date.today().isoformat(),
            "bbox_consulta": args.bbox,
            "alcance_geografico": "San Luis y franja de borde de provincias limítrofes",
            "total_granulos": len(entries),
        },
        "granulos": [
            {
                "granule_id": e.get("title"),
                "fecha_inicio": e.get("time_start"),
                "fecha_fin": e.get("time_end"),
                "size_mb": round(float(e.get("granule_size", 0.0)), 1),
                "download_url": next((link["href"] for link in e.get("links", []) if "data#" in link.get("rel", "")), None),
            }
            for e in entries
        ],
    }

    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(res_json, f, indent=2, ensure_ascii=False)
    print(f"Catálogo de gránulos guardado en: {out_file}")


if __name__ == "__main__":
    main()
