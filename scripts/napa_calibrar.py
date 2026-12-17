"""Script local de calibración NAPA vs HAND (Copernicus GLO-30) para F_napa (#40, D-013).

Uso local (requiere ``NAPA_XLSX_PATH`` en entorno o ``.env``):
    python scripts/napa_calibrar.py --output-png dist-napa/napa_hand_ajuste.png

Regla de privacidad:
- Nunca imprime ni guarda coordenadas, series temporales crudas ni nombres privados de pozos.
- Solo emite agregados regionales (n, R², coeficientes a/b, residuos y verificación DEM de pares/transectas).
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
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
    cluster_wells_by_site,
    compute_global_pixel_key,
    compute_hand_grid,
    compute_within_site_pairs,
    fit_p50_vs_hand,
    fit_within_site_hand,
    parse_napa_workbook,
    resolve_napa_xlsx_path,
)
from geoprocessing.rainfall.rem_sanluis import haversine_distance_km  # noqa: E402
from geoprocessing.supuestos import SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M  # noqa: E402


def _ensure_copernicus_1deg_tile(tile_name: str, cache_dir: Path) -> Path:
    """Descarga y cachea localmente un único tile de 1° de Copernicus GLO-30 (D-001 + respaldo curl TLS)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    tile_path = cache_dir / f"{tile_name}.tif"
    if tile_path.exists() and tile_path.stat().st_size > 10_000:
        return tile_path

    # Parsear centro aproximado del tile (ej. S35_00_W065_00 -> lat in [-35, -34], lon in [-65, -64])
    parts = tile_name.split("_")
    lat_part, lon_part = parts[0], parts[2]
    lat_n = -int(lat_part[1:]) if lat_part.startswith("S") else int(lat_part[1:])
    lon_w = -int(lon_part[1:]) if lon_part.startswith("W") else int(lon_part[1:])
    bbox_tile = (lon_w + 0.01, lat_n - 0.99, lon_w + 0.99, lat_n - 0.01)

    try:
        dem_sources.fetch_copernicus(bbox_tile, tile_path)
        if tile_path.exists() and tile_path.stat().st_size > 10_000:
            return tile_path
    except dem_sources.DemSourceError:
        pass

    # Respaldo con curl.exe (usa almacén TLS nativo de Windows Schannel con verificación activa)
    url = dem_sources.copernicus_tif_url(tile_name)
    tmp_path = cache_dir / f"{tile_name}.tif.part"
    subprocess.run(["curl.exe", "-fsSL", "--max-time", "120", "-o", str(tmp_path), url], check=True)
    tmp_path.replace(tile_path)
    return tile_path


def _sample_dem_and_hand_at_wells(
    wells: list[dict[str, Any]],
    *,
    work_dir: Path,
    cache_dir: Path,
) -> tuple[list[dict[str, Any]], int]:
    """Usa solo los tiles de 1° que contienen pozos y muestrea cota DEM y HAND en ventanas locales."""
    import rasterio
    from pyproj import Transformer
    from rasterio.warp import Resampling, calculate_default_transform, reproject
    from rasterio.windows import from_bounds

    # Identificar tiles de 1° únicos que contienen pozos
    tile_names: set[str] = set()
    for w in wells:
        for t in dem_sources.copernicus_tiles((w["lon"], w["lat"], w["lon"], w["lat"])):
            tile_names.add(t)

    tile_files: dict[str, Path] = {}
    for tname in sorted(tile_names):
        try:
            tile_files[tname] = _ensure_copernicus_1deg_tile(tname, cache_dir)
        except Exception as exc:
            print(f"Advertencia: tile {tname} omitido ({type(exc).__name__})", file=sys.stderr)

    # Agrupar pozos en sub-bloques de 0,10° (~11 km) para calcular HAND local rápido y consistente
    buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for w in wells:
        key = (int(math.floor(w["lat"] * 10.0)), int(math.floor(w["lon"] * 10.0)))
        buckets.setdefault(key, []).append(w)

    enriched: list[dict[str, Any]] = []
    for (ilat, ilon), group in sorted(buckets.items()):
        lats = [g["lat"] for g in group]
        lons = [g["lon"] for g in group]
        minx, miny, maxx, maxy = min(lons) - 0.025, min(lats) - 0.025, max(lons) + 0.025, max(lats) + 0.025
        center_lon = sum(lons) / len(lons)
        center_lat = sum(lats) / len(lats)
        t_cands = dem_sources.copernicus_tiles((center_lon, center_lat, center_lon, center_lat))
        tile_path = tile_files.get(t_cands[0]) if t_cands else None
        if tile_path is None:
            continue

        epsg = utm_epsg(center_lon, center_lat)
        dst_crs = f"EPSG:{epsg}"
        utm_tif = work_dir / f"sub_{ilat}_{ilon}.tif"
        try:
            with rasterio.open(tile_path) as src:
                w_bounds = (
                    max(src.bounds.left, minx),
                    max(src.bounds.bottom, miny),
                    min(src.bounds.right, maxx),
                    min(src.bounds.top, maxy),
                )
                win = from_bounds(*w_bounds, transform=src.transform)
                win_data = src.read(1, window=win)
                win_transform = src.window_transform(win)
                transform, width, height = calculate_default_transform(
                    src.crs, dst_crs, win_data.shape[1], win_data.shape[0], *w_bounds, resolution=30.0
                )
                profile = src.profile.copy()
                profile.update(crs=dst_crs, transform=transform, width=width, height=height, nodata=np.nan)
                with rasterio.open(utm_tif, "w", **profile) as dst:
                    reproject(
                        source=win_data,
                        destination=rasterio.band(dst, 1),
                        src_transform=win_transform,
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
                        enriched.append({
                            **w,
                            "dem_z_m": round(z_v, 2),
                            "hand_m": round(h_v, 2),
                            "dem_pixel_key": compute_global_pixel_key(w["lon"], w["lat"], dst_crs=dst_crs),
                        })
        except Exception as exc:
            print(f"Advertencia: sub-bloque ({ilat},{ilon}) omitido ({type(exc).__name__})", file=sys.stderr)
            continue
    return enriched, len(tile_files)


def validate_pairs_and_transects_against_dem(
    wells_with_dem: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Valida pares INTA (BE, GO, SJ) y transectas El Consuelo verificando orden físico con DEM/HAND."""
    groups: dict[str, list[dict[str, Any]]] = {
        "Par INTA BE": [],
        "Par INTA GO": [],
        "Par INTA SJ": [],
    }
    for w in wells_with_dem:
        st_u = str(w["station"]).strip().upper()
        src_u = str(w.get("source") or "").strip().upper()
        if st_u.startswith("BE-"):
            groups["Par INTA BE"].append(w)
        elif st_u.startswith("GO-"):
            groups["Par INTA GO"].append(w)
        elif st_u.startswith("SJ-"):
            groups["Par INTA SJ"].append(w)
        elif "CONSUELO" in src_u or "CONSUELO" in st_u:
            # Transectas a1-a3, b1-b3, ..., f1-f3 o etiquetas El Consuelo 1-2-3
            t_key = f"Transecta El Consuelo ({st_u[0]})" if len(st_u) >= 2 and st_u[1:].isdigit() else "Transecta El Consuelo"
            groups.setdefault(t_key, []).append(w)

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
            "puntos_ordenados_dem": [
                {
                    "etiqueta": p["station"],
                    "dem_z_m": p["dem_z_m"],
                    "hand_m": p["hand_m"],
                    "p50_m": p["p50_m"],
                }
                for p in ordered
            ],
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


def _compute_distance_to_south_window(wells: list[dict[str, Any]]) -> tuple[float | None, float | None]:
    gj_path = REPO_ROOT / "tests" / "fixtures" / "lotes" / "san_luis_llanura_jrc_5km.geojson"
    if not gj_path.exists() or not wells:
        return None, None
    data = json.loads(gj_path.read_text(encoding="utf-8"))
    ring = data["features"][0]["geometry"]["coordinates"][0]
    lons = [float(p[0]) for p in ring]
    lats = [float(p[1]) for p in ring]
    c_lon, c_lat = (min(lons) + max(lons)) / 2.0, (min(lats) + max(lats)) / 2.0
    d_centroide = min(haversine_distance_km(c_lon, c_lat, w["lon"], w["lat"]) for w in wells)
    d_borde = min(
        haversine_distance_km(float(p[0]), float(p[1]), w["lon"], w["lat"])
        for w in wells
        for p in ring
    )
    return round(d_centroide, 1), round(d_borde, 1)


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
    parser.add_argument(
        "--cache-dir",
        type=str,
        default=str(REPO_ROOT / "data" / "cache" / "copernicus_napa"),
        help="Caché local de tiles 1° Copernicus GLO-30.",
    )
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

    dist_centroide_km, dist_borde_km = _compute_distance_to_south_window(wells_reg)

    with tempfile.TemporaryDirectory() as td:
        enriched, n_tiles = _sample_dem_and_hand_at_wells(
            wells_reg, work_dir=Path(td), cache_dir=Path(args.cache_dir)
        )

    fit = fit_p50_vs_hand([e["hand_m"] for e in enriched], [e["p50_m"] for e in enriched])
    sites = cluster_wells_by_site(enriched)
    pares_excluidos = [p for s in sites for p in s["pares_mismo_pixel"]]
    fit_within_p50 = fit_within_site_hand(sites, y_key="p50_m")
    fit_within_1m = fit_within_site_hand(sites, y_key="pct_menor_1m")
    within_pairs = compute_within_site_pairs(sites)
    pairs = validate_pairs_and_transects_against_dem(enriched)

    sigma_llanura = float(SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M.valor)
    sigma_diff = round(math.sqrt(2.0) * sigma_llanura, 2)

    print("## Calibración regional NAPA vs HAND (reporte agregado, sin datos crudos)")
    print(f"- Fuente: {parsed['citation']}")
    print(f"- Pozos limpios totales (≥ {parsed['min_mediciones']} mediciones con coords): {parsed['n_pozos_limpios']}")
    print(f"- Pozos en región (-36,6..-33,0 / -65,5..-63,3): {parsed['n_pozos_region']}")
    print(f"- Mediciones negativas marcadas como 'agua en superficie': {parsed['n_mediciones_agua_en_superficie']}")
    print(f"- Tiles 1° Copernicus descargados/cacheados: {n_tiles}")
    if p50_all:
        print(
            f"- Resumen regional P50: P10={np.percentile(p50_all, 10):.2f} m · "
            f"P50={np.percentile(p50_all, 50):.2f} m · P90={np.percentile(p50_all, 90):.2f} m"
        )
        print(
            f"- Tiempo promedio con napa somera: <1 m = {np.mean(lt1_all):.1f}% · <2 m = {np.mean(lt2_all):.1f}%"
        )
    if dist_centroide_km is not None:
        print(
            f"- Distancia mínima pozo NAPA a ventana Sur (`san_luis_llanura_jrc_5km.geojson`): "
            f"{dist_centroide_km:.1f} km al centroide ({dist_borde_km:.1f} km al borde más cercano)"
        )
    print(f"- Ajuste global P50_m = a + b * HAND_m: {fit}")
    print(f"- Clústeres de sitio (≤ 5 km): {len(sites)} totales · sitios con ≥2 pozos distintos: {fit_within_p50.get('n_sitios', 0)}")
    print(f"- Grupos/pares promediados por caer en el mismo píxel global 30 m ({len(pares_excluidos)}): {pares_excluidos}")
    print(f"- Modelo con efecto de sitio P50 = a_sitio + b·HAND: {fit_within_p50}")
    print(f"- Modelo con efecto de sitio %<1m = a_sitio + b·HAND: {fit_within_1m}")
    print(f"- Análisis por pares (misma transecta o ≤ 1 km): {within_pairs}")
    print(f"- Referencia error DEM D-012 llanura (σ={sigma_llanura:.2f} m, √2·σ={sigma_diff:.2f} m):")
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
