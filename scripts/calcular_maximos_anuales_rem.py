#!/usr/bin/env python3
"""Script reproducible para calcular máximos diarios anuales de precipitación desde series crudas REM.

Descarga o lee un archivo CSV crudo de la Red de Estaciones Meteorológicas (REM)
exportado desde clima.sanluis.gob.ar (ObtenerCsv.aspx?tipo=Mensual o tipo=Diario),
evalúa la integridad temporal de cada año calendario (descartando años con > 10 % de días faltantes
según SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT), extrae el máximo diario anual con su fecha exacta
y genera el archivo consolidado listo para ajuste de distribución de Gumbel (EV1).

Uso:
    python scripts/calcular_maximos_anuales_rem.py
"""

from __future__ import annotations

import argparse
import calendar
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.rainfall.rem_sanluis import parse_rem_csv  # noqa: E402
from geoprocessing.supuestos import SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT  # noqa: E402

DEFAULT_INPUT_CSV = REPO_ROOT / "data" / "rem_sanluis" / "rem_42_diaria_2007-2025.csv"
DEFAULT_OUTPUT_CSV = REPO_ROOT / "data" / "rem_sanluis" / "rem_maximos_anuales_estacion42.csv"


def extraer_maximos_anuales(
    raw_content: bytes | str,
    max_missing_pct: float | None = None,
) -> list[dict[str, Any]]:
    """Extrae los máximos diarios anuales de precipitación a partir de registros diarios REM.

    Descarta años con porcentaje de datos faltantes superior al umbral establecido.
    """
    threshold_missing = (
        max_missing_pct
        if max_missing_pct is not None
        else float(SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT.valor)
    )

    records = parse_rem_csv(raw_content)
    if not records:
        return []

    # Agrupar registros por año
    by_year: dict[int, list[dict[str, Any]]] = {}
    for r in records:
        dt = datetime.strptime(r["date"], "%Y-%m-%d")
        by_year.setdefault(dt.year, []).append(r)

    results: list[dict[str, Any]] = []

    for year in sorted(by_year.keys()):
        year_recs = by_year[year]
        days_in_year = 366 if calendar.isleap(year) else 365

        # Contabilizar días con medición válida
        valid_days = [r for r in year_recs if r.get("precipitation_mm") is not None]
        missing_days = days_in_year - len(valid_days)
        missing_pct = (missing_days / days_in_year) * 100.0

        if missing_pct > threshold_missing:
            # Año incompleto: se descarta para no subestimar extremos
            continue

        # Encontrar el día de precipitación máxima
        max_rec = max(valid_days, key=lambda x: float(x["precipitation_mm"]))
        results.append({
            "anio": year,
            "fecha": max_rec["date"],
            "precipitacion_maxima_diaria_mm": float(max_rec["precipitation_mm"]),
            "dias_validos": len(valid_days),
            "faltantes_pct": round(missing_pct, 1),
        })

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Calcula máximos diarios anuales de series REM.")
    parser.add_argument(
        "--csv",
        type=str,
        default=str(DEFAULT_INPUT_CSV),
        help="Ruta al CSV diario descargado de la REM (por defecto data/rem_sanluis/rem_42_diaria_2007-2025.csv).",
    )
    parser.add_argument("--station-id", type=int, default=42, help="Número de estación REM.")
    parser.add_argument("--station-name", type=str, default="Villa Mercedes", help="Nombre de estación.")
    parser.add_argument(
        "--out",
        type=str,
        default=str(DEFAULT_OUTPUT_CSV),
        help="Ruta del archivo CSV de salida (por defecto data/rem_sanluis/rem_maximos_anuales_estacion42.csv).",
    )
    args = parser.parse_args()

    in_path = Path(args.csv)
    if not in_path.exists():
        print(f"Error: No existe el archivo {in_path}", file=sys.stderr)
        sys.exit(1)

    raw_bytes = in_path.read_bytes()
    maximos = extraer_maximos_anuales(raw_bytes)

    if not maximos:
        print("No se encontraron años completos para procesar.", file=sys.stderr)
        sys.exit(1)

    out_lines = [
        "# Fuente: Red de Estaciones Meteorologicas (REM) - Universidad de La Punta, San Luis",
        "# Procedencia: serie diaria descargada el 22/11/2026 (data/rem_sanluis/rem_42_diaria_2007-2025.csv); máximos calculados con scripts/calcular_maximos_anuales_rem.py",
        f"# Estacion: {args.station_id} - {args.station_name} (lat: -33.6786, lon: -65.5046)",
        f"# Serie: Maximos diarios anuales de precipitacion observada ({maximos[0]['anio']}-{maximos[-1]['anio']})",
        "# Fecha de descarga: 2026-11-22",
        "anio,fecha,precipitacion_maxima_diaria_mm",
    ]

    for m in maximos:
        out_lines.append(f"{m['anio']},{m['fecha']},{m['precipitacion_maxima_diaria_mm']:.1f}")

    csv_text = "\n".join(out_lines) + "\n"

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(csv_text, encoding="utf-8")
        print(f"[OK] Guardado archivo en {out_p} ({len(maximos)} años procesados)")
    else:
        print(csv_text)


if __name__ == "__main__":
    main()
