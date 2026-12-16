"""Script local de calibración NAPA vs HAND (Copernicus GLO-30) para F_napa (#40, D-013).

Uso local (requiere ``NAPA_XLSX_PATH`` en entorno o ``.env``):
    python scripts/napa_calibrar.py --output-png dist-napa/napa_hand_ajuste.png

Regla de privacidad:
- Nunca imprime ni guarda coordenadas, series crudas ni nombres privados de pozos.
- Solo emite agregados regionales (n, R², coeficientes a/b, residuos y verificación DEM de pares/transectas).
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.crs import utm_epsg  # noqa: E402
from geoprocessing.dem import sources as dem_sources  # noqa: E402
from geoprocessing.dem.terrain import Dem  # noqa: E402
from geoprocessing.hydrology.napa import (  # noqa: E402
    compute_hand_grid,
    fit_p50_vs_hand,
    parse_napa_workbook,
    resolve_napa_xlsx_path,
)
from geoprocessing.rainfall.rem_sanluis import haversine_distance_km  # noqa: E402


def _sample_dem_and_hand_at_wells(
    wells: list[dict[str, Any]],
    *,
    work_dir: Path,
) -> list[dict[str, Any]]:
    """Descarga Copernicus GLO-30 por celdas de ~0,25° y muestrea cota DEM y HAND en cada pozo."""
    import rasterio
    from pyproj import Transformer
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    # Agrupar pozos en celdas de 0.25° para minimizar descargas Copernicus
    buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for w in wells:
        key = (int(math.floor(w["lat"] * 4.0)), int(math.floor(w["lon"] * 4.0)))
        buckets.setdefault(key, []).append(w)

    enriched: list[dict[str, Any]] = []
    for (ilat, ilon), group in sorted(buckets.items()):
        lats = [g["lat"] for g in group]
        lons = [g["lon"] for g in group]
        bbox = (min(lons) - 0.03, min(lats) - 0.03, max(lons) + 0.03, max(lats) + 0.03)
        raw_tif = work_dir / f"cop_{ilat}_{ilon}.tif"
        utm_tif = work_dir / f"cop_utm_{ilat}_{ilon}.tif"
        try:
            dem_sources.fetch_copernicus(bbox, raw_tif)
            epsg = utm_epsg(sum(lons) / len(lons), sum(lats) / len(lats))
            dst_crs = f"EPSG:{epsg}"
            with rasterio.open(raw_tif) as src:
                transform, width, height = calculate_default_transform(
                    src.crs, dst_crs, src.width, src.height, *src.bounds, resolution=30.0
                )
                profile = src.profile.copy()
                profile.update(crs=dst_crs, transform=transform, width=width, height=height, nodata=np.nan)
                with rasterio.open(utm_tif, "w", **profile) as dst:
                    reproject(
                        source=rasterio.band(src, 1),
                        destination=rasterio.band(dst, 1),
                        src_transform=src.transform,
                        src_crs=src.crs,
                        dst_transform=transform,
                        dst_crs=dst_crs,
                        resampling=Resampling.bilinear,
                    )
            dem = Dem.open(utm_tif)
            hand_grid = compute_hand_grid(dem)
            tr = Transformer.from_crs("EPSG:4326", dst_crs, always_xy=True)
            for w in group:
                x_u, y_u = tr.transform(w["lon"], w["lat"])
                col, row = ~dem.transform * (x_u, y_u)
                r_i, c_i = int(round(row)), int(round(col))
                if 0 <= r_i < dem.z.shape[0] and 0 <= c_i < dem.z.shape[1]:
                    z_v = float(dem.z[r_i, c_i])
                    h_v = float(hand_grid[r_i, c_i])
                    if math.isfinite(z_v) and math.isfinite(h_v):
                        enriched.append({**w, "dem_z_m": round(z_v, 2), "hand_m": round(h_v, 2)})
        except Exception as exc:
            print(f"Advertencia: bloque ({ilat},{ilon}) omitido por error DEM ({type(exc).__name__})", file=sys.stderr)
            continue
    return enriched


def validate_pairs_and_transects_against_dem(
    wells_with_dem: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Valida pares INTA (BE, GO, SJ) y transectas El Consuelo verificando orden físico con DEM/HAND."""
    groups: dict[str, list[dict[str, Any]]] = {
        "Par INTA BE": [],
        "Par INTA GO": [],
        "Par INTA SJ": [],
        "Transecta El Consuelo": [],
    }
    for w in wells_with_dem:
        st_u = str(w["station"]).strip().upper()
        if st_u.startswith("BE"):
            groups["Par INTA BE"].append(w)
        elif st_u.startswith("GO"):
            groups["Par INTA GO"].append(w)
        elif st_u.startswith("SJ"):
            groups["Par INTA SJ"].append(w)
        elif "CONSUELO" in st_u or st_u.startswith("EC"):
            groups["Transecta El Consuelo"].append(w)

    summary: list[dict[str, Any]] = []
    for label, items in groups.items():
        if len(items) < 2:
            summary.append({"grupo": label, "n_puntos": len(items), "status": "sin_datos_suficientes"})
            continue
        # Ordenar físicamente por cota DEM / HAND (sin asumir etiqueta 1=loma o 3=bajo)
        ordered = sorted(items, key=lambda x: (x["hand_m"], x["dem_z_m"]))
        low_pt = ordered[0]
        high_pt = ordered[-1]
        delta_z = round(high_pt["dem_z_m"] - low_pt["dem_z_m"], 2)
        delta_hand = round(high_pt["hand_m"] - low_pt["hand_m"], 2)
        delta_p50 = round(high_pt["p50_m"] - low_pt["p50_m"], 3)
        summary.append({
            "grupo": label,
            "n_puntos": len(ordered),
            "status": "ok",
            "bajo_dem_id": low_pt["station"],
            "loma_dem_id": high_pt["station"],
            "delta_z_m": delta_z,
            "delta_hand_m": delta_hand,
            "p50_bajo_m": low_pt["p50_m"],
            "p50_loma_m": high_pt["p50_m"],
            "delta_p50_m": delta_p50,
            "concordante_napa_mas_somera_en_bajo": delta_p50 > 0,
        })
    return summary


def _write_aggregate_scatter_png(
    out_path: Path,
    hand_vals: list[float],
    p50_vals: list[float],
    fit: dict[str, Any],
) -> Path:
    import struct
    import zlib

    w, h = 420, 260
    rgb = np.full((h, w, 3), (15, 23, 42), dtype=np.uint8)
    x = np.asarray(hand_vals, dtype=float)
    y = np.asarray(p50_vals, dtype=float)
    if x.size > 0 and y.size > 0:
        x_max = max(1.0, float(np.percentile(x, 98)))
        y_min = min(0.0, float(np.min(y)))
        y_max = max(1.0, float(np.percentile(y, 98)))
        for xv, yv in zip(x, y):
            px = int(round(20 + min(1.0, max(0.0, xv / x_max)) * (w - 40)))
            py = int(round((h - 20) - min(1.0, max(0.0, (yv - y_min) / max(0.1, y_max - y_min))) * (h - 40)))
            rgb[max(0, py - 2) : min(h, py + 3), max(0, px - 2) : min(w, px + 3)] = (56, 189, 248)
        if fit.get("status") == "ok":
            a, b = float(fit["intercept_a"]), float(fit["slope_b"])
            for px in range(20, w - 20):
                xv = ((px - 20) / float(w - 40)) * x_max
                yv = a + b * xv
                py = int(round((h - 20) - min(1.0, max(0.0, (yv - y_min) / max(0.1, y_max - y_min))) * (h - 40)))
                if 0 <= py < h:
                    rgb[max(0, py - 1) : min(h, py + 2), px] = (250, 204, 21)

    raw_rows = b"".join(b"\x00" + rgb[r].tobytes() for r in range(h))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw_rows, 6)) + _chunk(b"IEND", b"")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Calibración regional privada NAPA vs HAND (sin datos crudos).")
    parser.add_argument("--output-png", type=str, default=None, help="PNG agregado opcional (sin coordenadas).")
    args = parser.parse_args()

    xlsx_path = resolve_napa_xlsx_path(read_dotenv=True)
    if xlsx_path is None:
        print("sin dato (NAPA_XLSX_PATH no configurada)")
        return

    parsed = parse_napa_workbook(xlsx_path)
    wells_reg = parsed["wells_region"]
    p50_all = [w["p50_m"] for w in wells_reg]
    lt1_all = [w["pct_menor_1m"] for w in wells_reg]
    lt2_all = [w["pct_menor_2m"] for w in wells_reg]

    # Distancia mínima a ventana Sur (sin imprimir coordenadas del pozo)
    sur_lon, sur_lat = -65.34, -33.90
    min_dist_km = min(
        (haversine_distance_km(sur_lon, sur_lat, w["lon"], w["lat"]) for w in wells_reg),
        default=None,
    )

    print("## Calibración regional NAPA vs HAND (reporte agregado, sin datos crudos)")
    print(f"- Fuente: {parsed['citation']}")
    print(f"- Pozos limpios totales (≥ {parsed['min_mediciones']} mediciones con coords): {parsed['n_pozos_limpios']}")
    print(f"- Pozos en región (-36,6..-33,0 / -65,5..-63,3): {parsed['n_pozos_region']}")
    print(f"- Mediciones negativas marcadas como 'agua en superficie': {parsed['n_mediciones_agua_en_superficie']}")
    if p50_all:
        print(
            f"- Resumen regional P50: P10={np.percentile(p50_all, 10):.2f} m · "
            f"P50={np.percentile(p50_all, 50):.2f} m · P90={np.percentile(p50_all, 90):.2f} m"
        )
        print(
            f"- Tiempo promedio con napa somera: <1 m = {np.mean(lt1_all):.1f}% · <2 m = {np.mean(lt2_all):.1f}%"
        )
    if min_dist_km is not None:
        print(f"- Distancia mínima pozo NAPA a ventana Sur San Luis: {min_dist_km:.1f} km")

    with tempfile.TemporaryDirectory() as td:
        enriched = _sample_dem_and_hand_at_wells(wells_reg, work_dir=Path(td))

    fit = fit_p50_vs_hand([e["hand_m"] for e in enriched], [e["p50_m"] for e in enriched])
    print(f"- Ajuste P50_m = a + b * HAND_m: {fit}")

    pairs = validate_pairs_and_transects_against_dem(enriched)
    print("- Validación pares INTA y transectas (orden verificado por DEM/HAND):")
    for p in pairs:
        print(f"  - {p}")

    if args.output_png and enriched:
        out = _write_aggregate_scatter_png(
            Path(args.output_png),
            [e["hand_m"] for e in enriched],
            [e["p50_m"] for e in enriched],
            fit,
        )
        print(f"- Gráfico agregado guardado en: {out}")


if __name__ == "__main__":
    main()
