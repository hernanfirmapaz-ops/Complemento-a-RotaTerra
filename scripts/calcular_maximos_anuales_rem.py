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
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.rainfall.rem_sanluis import extract_annual_maxima_from_csv  # noqa: E402

DEFAULT_INPUT_CSV = REPO_ROOT / "data" / "rem_sanluis" / "rem_42_diaria_2007-2025.csv"
DEFAULT_OUTPUT_CSV = REPO_ROOT / "data" / "rem_sanluis" / "rem_maximos_anuales_estacion42.csv"


def extraer_maximos_anuales(
    raw_content: bytes | str,
    max_missing_pct: float | None = None,
) -> list[dict[str, Any]]:
    """Extrae los máximos diarios anuales de precipitación a partir de registros diarios REM."""
    return extract_annual_maxima_from_csv(raw_content, max_missing_pct=max_missing_pct)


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
