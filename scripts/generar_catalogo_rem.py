#!/usr/bin/env python3
"""Script reproducible para generar el catálogo oficial completo de estaciones de la REM San Luis.

Descarga o parsea la información oficial de estaciones meteorológicas publicada por la
Red de Estaciones Meteorológicas (REM), Universidad de La Punta (ULP), Gobierno de San Luis
en https://clima.sanluis.gob.ar/InfoEstaciones.aspx (codificada en Windows-1252).

Filtra exclusivamente las estaciones físicas pertenecientes al sistema REM (descartando
sistemas sintéticos como 'PRONO' o 'SLA'), extrae identificador, nombre con acentuación
correcta, latitud y longitud oficiales, y marca los campos no publicados (cota de elevación
y fecha de inicio de operaciones) como 'a verificar' / None para evitar datos inventados (Regla 2).

Uso:
    python scripts/generar_catalogo_rem.py --out data/rem_sanluis/rem_estaciones.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

URL_INFO_ESTACIONES = "https://clima.sanluis.gob.ar/InfoEstaciones.aspx"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "data" / "rem_sanluis" / "rem_estaciones.json"
DEFAULT_FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "geoprocessing"
    / "tests"
    / "fixtures"
    / "rainfall"
    / "rem_estaciones_fixture.json"
)


def parsear_catalogo_rem(
    raw_content: bytes | str,
    download_date_str: str | None = None,
) -> list[dict[str, Any]]:
    """Parsea el contenido de InfoEstaciones.aspx (Windows-1252) y extrae las estaciones REM."""
    if isinstance(raw_content, bytes):
        text = raw_content.decode("cp1252", errors="replace")
    else:
        text = raw_content

    # El script define:
    # vEstaciones =[[id,"Nombre",lat,lon,new Date(...),temp,prec,"SISTEMA",...], ...]
    pattern = re.compile(
        r'\[\s*(\d+)\s*,\s*"([^"]+)"\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*[^,]+,\s*[^,]+,\s*[^,]+,\s*"([^"]+)"'
    )
    matches = pattern.findall(text)
    if not matches:
        return []

    today_str = download_date_str or date.today().isoformat()
    stations: list[dict[str, Any]] = []

    for m in matches:
        st_id = int(m[0])
        name = m[1].strip()
        lat = float(m[2])
        lon = float(m[3])
        sistema = m[4].strip()

        # Solo estaciones físicas de la red REM
        if sistema != "REM":
            continue

        stations.append({
            "id": st_id,
            "name": name,
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
            "start_date": None,  # a verificar (no publicado en el portal)
            "operator": "REM - Universidad de La Punta",
            "download_date": today_str,
            "system": sistema,
        })

    # Ordenar por id de estación
    stations.sort(key=lambda x: x["id"])
    return stations


def descargar_info_estaciones(url: str = URL_INFO_ESTACIONES) -> bytes:
    """Descarga el contenido crudo de InfoEstaciones.aspx con User-Agent."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Complemento-RotaTerra/1.0 (+https://github.com/hernanfirmapaz-ops)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera el catálogo oficial de estaciones de la REM San Luis.")
    parser.add_argument("--url", type=str, default=URL_INFO_ESTACIONES, help="URL de InfoEstaciones.aspx.")
    parser.add_argument("--html", type=str, default=None, help="Ruta a archivo HTML local previamente descargado.")
    parser.add_argument("--out", type=str, default=str(DEFAULT_OUT), help="Ruta del JSON de salida.")
    parser.add_argument("--fixture", type=str, default=str(DEFAULT_FIXTURE), help="Ruta de copia para fixture de tests.")
    args = parser.parse_args()

    if args.html:
        html_path = Path(args.html)
        if not html_path.exists():
            print(f"Error: no existe el archivo local {html_path}", file=sys.stderr)
            sys.exit(1)
        raw_bytes = html_path.read_bytes()
    else:
        print(f"Descargando catálogo desde {args.url} ...")
        raw_bytes = descargar_info_estaciones(args.url)

    stations = parsear_catalogo_rem(raw_bytes, download_date_str="2026-11-29")
    print(f"Estaciones REM oficiales extraídas: {len(stations)}")

    if len(stations) < 50:
        print(f"Error: Se esperaban al menos 50 estaciones REM, encontradas {len(stations)}", file=sys.stderr)
        sys.exit(1)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(stations, f, indent=2, ensure_ascii=False)
    print(f"Catálogo guardado en: {out_path}")

    # Guardar también en la ruta alternativa data/rem_estaciones.json si difiere
    alt_out = out_path.parent.parent / "rem_estaciones.json"
    if alt_out != out_path:
        with open(alt_out, "w", encoding="utf-8") as f:
            json.dump(stations, f, indent=2, ensure_ascii=False)
        print(f"Catálogo guardado en: {alt_out}")

    if args.fixture:
        fixture_path = Path(args.fixture)
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        with open(fixture_path, "w", encoding="utf-8") as f:
            json.dump(stations, f, indent=2, ensure_ascii=False)
        print(f"Fixture de test actualizado en: {fixture_path}")


if __name__ == "__main__":
    main()
