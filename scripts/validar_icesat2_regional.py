#!/usr/bin/env python3
"""Script de validación regional de DEMs (Copernicus GLO-30, GEM-15, NASADEM) contra ICESat-2 ATL08.

Lee un GeoJSON de segmentos ATL08, aplica filtros de calidad (descartando y contabilizando
campos faltantes o segmentos fuera de umbral), exporta el recorte filtrado (CSV y GeoJSON),
calcula sesgo, NMAD, RMSE y LE90 por fuente DEM, zona geomorfológica y cobertura, y genera
el informe `resultado_icesat2.md`.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from geoprocessing.dem.fusion import (  # noqa: E402
    apply_bias_correction_raster,
    build_fusion_cop_gem15_raster,
)
from geoprocessing.dem.icesat2 import (  # noqa: E402
    ATL08Segment,
    build_regional_slope_raster,
    classify_points_by_d010,
    classify_terrain_zone,
    convert_ellipsoidal_to_orthometric_many,
    filter_atl08_segments_with_stats,
    sample_dem_bilinear_many,
)
from geoprocessing.dem.sources import (  # noqa: E402
    copernicus_tile,
    fetch_copernicus,
    fetch_opentopography,
)
from geoprocessing.dem.validation import (  # noqa: E402
    compute_robust_stats,
    spatial_block_cross_validation_arrays,
)
from geoprocessing.supuestos import (  # noqa: E402
    SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M,
    SUPUESTO_ATL08_MAX_SEGMENTOS_VALIDACION,
    SUPUESTO_ATL08_SEMILLA_MUESTREO,
    SUPUESTO_FUSION_PASO_BAJO_RADIO_M,
    SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M,
)


def stratified_sample_segments(
    segments: list[ATL08Segment],
    max_segments: int | None = None,
    seed: int | None = None,
) -> tuple[list[ATL08Segment], dict[str, Any]]:
    """Aplica muestreo aleatorio estratificado por zona geomorfológica si len(segments) > max_segments."""
    import numpy as np

    limit = int(max_segments) if max_segments is not None else int(SUPUESTO_ATL08_MAX_SEGMENTOS_VALIDACION.valor)
    rng_seed = int(seed) if seed is not None else int(SUPUESTO_ATL08_SEMILLA_MUESTREO.valor)
    total = len(segments)
    if limit <= 0 or total <= limit:
        return segments, {"aplicado": False, "total_validos": total, "muestra": total, "seed": rng_seed}

    by_zone: dict[str, list[ATL08Segment]] = {}
    for s in segments:
        z = classify_terrain_zone(slope_pct=s.terrain_slope * 100.0, elevation_m=s.h_te_best_fit_m, lat=s.latitude, lon=s.longitude) or "indeterminada"
        by_zone.setdefault(z, []).append(s)

    rng = np.random.default_rng(rng_seed)
    sampled: list[ATL08Segment] = []
    # Asignación proporcional por zona garantizando al menos 1 si la zona tiene datos
    remaining = limit
    zones = sorted(by_zone.keys())
    for idx, z in enumerate(zones):
        pool = by_zone[z]
        if idx == len(zones) - 1:
            take = min(len(pool), remaining)
        else:
            take = min(len(pool), max(1, int(round(limit * (len(pool) / total)))))
            remaining -= take
        if take >= len(pool):
            sampled.extend(pool)
        elif take > 0:
            chosen_idx = rng.choice(len(pool), size=take, replace=False)
            sampled.extend(pool[int(i)] for i in chosen_idx)

    return sampled, {
        "aplicado": True,
        "total_validos": total,
        "muestra": len(sampled),
        "seed": rng_seed,
        "max_segmentos": limit,
    }


def _export_filtered_segments(segments: list[ATL08Segment], out_dir: Path) -> tuple[Path, Path]:
    """Exporta los segmentos ATL08 filtrados a GeoJSON y CSV en streaming."""
    out_dir.mkdir(parents=True, exist_ok=True)
    geojson_path = out_dir / "recorte_atl08_filtrado.geojson"
    csv_path = out_dir / "recorte_atl08_filtrado.csv"

    with open(geojson_path, "w", encoding="utf-8") as gf:
        gf.write('{"type": "FeatureCollection", "features": [\n')
        for idx, s in enumerate(segments):
            feat = {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [s.longitude, s.latitude]},
                "properties": s.to_dict(),
            }
            if idx > 0:
                gf.write(",\n")
            gf.write(json.dumps(feat, ensure_ascii=False))
        gf.write("\n]}\n")

    fieldnames = [
        "segment_id",
        "latitude",
        "longitude",
        "h_te_best_fit_m",
        "h_te_uncertainty_m",
        "h_canopy_m",
        "cloud_flag_atm",
        "night_flag",
        "terrain_slope",
        "granule_id",
        "acquisition_date",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for s in segments:
            row = {k: getattr(s, k) for k in fieldnames}
            writer.writerow(row)

    return geojson_path, csv_path


def _merge_geotiffs(tif_paths: list[Path], out_tif: Path) -> Path:
    """Combina múltiples GeoTIFFs (incluso de distinta zona UTM/CRS) en un único mosaico."""
    import rasterio
    from rasterio.merge import merge
    from rasterio.vrt import WarpedVRT

    raw_datasets = [rasterio.open(p) for p in tif_paths]
    vrts: list[Any] = []
    try:
        target_crs = raw_datasets[0].crs
        to_merge = []
        for ds in raw_datasets:
            if ds.crs != target_crs:
                vrt = WarpedVRT(ds, crs=target_crs)
                vrts.append(vrt)
                to_merge.append(vrt)
            else:
                to_merge.append(ds)

        mosaic, out_trans = merge(to_merge)
        out_meta = raw_datasets[0].meta.copy()
        out_meta.update({
            "driver": "GTiff",
            "height": mosaic.shape[1],
            "width": mosaic.shape[2],
            "transform": out_trans,
        })
        out_tif.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(out_tif, "w", **out_meta) as dst:
            dst.write(mosaic)
    finally:
        for v in vrts:
            v.close()
        for ds in raw_datasets:
            ds.close()
    return out_tif


def _prepare_copernicus_dem(segments: list[ATL08Segment], cache_dir: Path) -> Path | None:
    """Descarga las teselas Copernicus GLO-30 necesarias para cubrir los segmentos y las fusiona."""
    if not segments:
        return None
    tiles = sorted({copernicus_tile(s.latitude, s.longitude) for s in segments})
    downloaded: list[Path] = []
    for t in tiles:
        # Extraer bbox de la tesela 1x1 desde su nombre (ej. S34_00_W066_00)
        try:
            ns = t[0]
            lat_s = int(t[1:3])
            ew = t[7]
            lon_w = int(t[8:11])
            min_lat = -lat_s if ns == "S" else lat_s
            min_lon = -lon_w if ew == "W" else lon_w
            tile_bbox = (min_lon + 0.001, min_lat + 0.001, min_lon + 0.999, min_lat + 0.999)
            dest = cache_dir / f"cop30_{t}.tif"
            if not dest.exists():
                fetch_copernicus(tile_bbox, dest)
            if dest.exists():
                downloaded.append(dest)
        except Exception:
            continue

    if not downloaded:
        return None
    if len(downloaded) == 1:
        return downloaded[0]
    return _merge_geotiffs(downloaded, cache_dir / "cop30_mosaic.tif")


def _gem15_tile_url(lat: float, lon: float) -> str:
    """Construye la URL pública COG de Google GEM-15 DTM para la celda de 1°x1°."""
    import math

    lat_f = math.floor(lat)
    lon_f = math.floor(lon)
    lat_10 = math.floor(lat / 10.0) * 10
    lon_10 = math.floor(lon / 10.0) * 10
    p_lat = f"m{abs(lat_10)}" if lat_10 < 0 else f"p{lat_10}"
    p_lon = f"m{abs(lon_10)}" if lon_10 < 0 else f"p{lon_10}"
    ew = "w" if lon_f < 0 else "e"
    ns = "s" if lat_f < 0 else "n"
    tile_folder = f"{ew}m{abs(lon_f):02d}{ns}m{abs(lat_f):02d}"
    return f"https://storage.googleapis.com/climate-and-sustainability/gem-15/{p_lat}_{p_lon}/{tile_folder}/dtm/zall/mosaic.tif"


def crop_raster_to_wgs84_bbox(
    src_uri: str | Path,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    dest_path: Path,
) -> bool:
    """Recorta un ráster en cualquier CRS al bbox WGS84 dado sin producir datasets 0x0.

    Transforma el bbox WGS84 al CRS nativo del ráster, intersecta con src.bounds,
    recorta la ventana a los límites válidos de la imagen y retorna False si queda vacía.
    """
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="2"):
        with rasterio.open(str(src_uri)) as src:
            if src.crs and str(src.crs).upper() != "EPSG:4326":
                tx_l, tx_b, tx_r, tx_t = transform_bounds("EPSG:4326", src.crs, min_lon, min_lat, max_lon, max_lat)
            else:
                tx_l, tx_b, tx_r, tx_t = min_lon, min_lat, max_lon, max_lat

            b_left = max(tx_l, src.bounds.left)
            b_bottom = max(tx_b, src.bounds.bottom)
            b_right = min(tx_r, src.bounds.right)
            b_top = min(tx_t, src.bounds.top)
            if b_left >= b_right or b_bottom >= b_top:
                return False

            win = from_bounds(b_left, b_bottom, b_right, b_top, src.transform).round_offsets().round_lengths()
            full_win = Window(0, 0, src.width, src.height)
            try:
                win = win.intersection(full_win)
            except Exception:
                return False

            if win.width < 1 or win.height < 1:
                return False

            data = src.read(1, window=win)
            if data.size == 0 or data.shape[0] < 1 or data.shape[1] < 1:
                return False

            out_meta = src.meta.copy()
            out_meta.update({
                "driver": "GTiff",
                "height": data.shape[0],
                "width": data.shape[1],
                "transform": src.window_transform(win),
            })
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with rasterio.open(dest_path, "w", **out_meta) as dst:
                dst.write(data, 1)
    return True


def _prepare_gem15_dem(segments: list[ATL08Segment], cache_dir: Path) -> tuple[Path | None, str]:
    """Descarga ventanas de las teselas COG públicas de Google GEM-15 DTM sin requerir GEE."""
    if not segments:
        return None, "sin datos (sin segmentos)"
    if os.environ.get("GDAL_HTTP_ENABLED", "").upper() == "NO":
        return None, "sin datos (red deshabilitada)"

    import math

    # Agrupar segmentos por tesela 1°x1° para descargar solo la ventana mínima necesaria
    by_tile: dict[tuple[int, int], list[ATL08Segment]] = {}
    for s in segments:
        by_tile.setdefault((math.floor(s.latitude), math.floor(s.longitude)), []).append(s)

    downloaded: list[Path] = []
    last_err = ""
    for (lat_f, lon_f), tile_segs in sorted(by_tile.items()):
        url = _gem15_tile_url(lat_f + 0.5, lon_f + 0.5)
        dest = cache_dir / f"gem15_{lat_f}_{lon_f}.tif"
        if dest.exists():
            downloaded.append(dest)
            continue
        try:
            lons = [s.longitude for s in tile_segs]
            lats = [s.latitude for s in tile_segs]
            pad = 0.01
            min_lon, max_lon = max(lon_f, min(lons) - pad), min(lon_f + 1.0, max(lons) + pad)
            min_lat, max_lat = max(lat_f, min(lats) - pad), min(lat_f + 1.0, max(lats) + pad)
            ok = crop_raster_to_wgs84_bbox(f"/vsicurl/{url}", min_lon, min_lat, max_lon, max_lat, dest)
            if ok and dest.exists():
                downloaded.append(dest)
        except Exception as exc:
            last_err = str(exc).splitlines()[0][:120]
            continue

    if not downloaded:
        return None, f"sin datos ({last_err or 'teselas GEM-15 sin intersección válida'})"
    if len(downloaded) == 1:
        return downloaded[0], "ok"
    return _merge_geotiffs(downloaded, cache_dir / "gem15_mosaic.tif"), "ok"


def _extract_rasters_from_nasadem_files(files: list[str | Path], unzip_dir: Path) -> list[Path]:
    """Extrae archivos .hgt / .tif desde descargas directas o comprimidos .zip de NASADEM."""
    import zipfile

    unzip_dir.mkdir(parents=True, exist_ok=True)
    rasters: list[Path] = []
    for f in files:
        p = Path(f)
        suf = p.suffix.lower()
        if suf in (".tif", ".hgt") and p.exists():
            rasters.append(p)
        elif suf == ".zip" and p.exists():
            with zipfile.ZipFile(p, "r") as zf:
                for member in zf.namelist():
                    m_low = member.lower()
                    if m_low.endswith(".hgt") or m_low.endswith(".tif"):
                        out_name = Path(member).name
                        target = unzip_dir / out_name
                        if not target.exists():
                            target.write_bytes(zf.read(member))
                        rasters.append(target)
    return rasters


def _prepare_nasadem(segments: list[ATL08Segment], cache_dir: Path) -> tuple[Path | None, str]:
    """Descarga NASADEM vía OpenTopography o NASA Earthdata (descomprimiendo .zip -> .hgt)."""
    if not segments:
        return None, "sin datos (sin segmentos)"
    lons = [s.longitude for s in segments]
    lats = [s.latitude for s in segments]
    bbox = (min(lons) - 0.05, min(lats) - 0.05, max(lons) + 0.05, max(lats) + 0.05)

    # Opción 1: OpenTopography API si está configurada
    if os.environ.get("OPENTOPOGRAPHY_API_KEY"):
        dest = cache_dir / "nasadem_ot.tif"
        try:
            fetch_opentopography(bbox, dest, demtype="NASADEM")
            return dest, "ok"
        except Exception:
            pass

    # Opción 2: NASA Earthdata (NASADEM_HGT v001) con login explícito
    try:
        import earthaccess

        auth = earthaccess.login(strategy="environment")
        if not getattr(auth, "authenticated", False):
            return None, "sin datos (autenticación Earthdata fallida)"

        granules = earthaccess.search_data(short_name="NASADEM_HGT", bounding_box=bbox, count=30)
        if not granules:
            return None, "sin datos (0 gránulos NASADEM_HGT en el bbox)"

        nasa_dir = cache_dir / "nasadem_hgt"
        nasa_dir.mkdir(parents=True, exist_ok=True)
        files = earthaccess.download(granules, local_path=str(nasa_dir))
        rasters = _extract_rasters_from_nasadem_files(files, nasa_dir / "unzipped")
        if len(rasters) == 1:
            return rasters[0], "ok"
        if len(rasters) > 1:
            return _merge_geotiffs(rasters, cache_dir / "nasadem_mosaic.tif"), "ok"
        return None, "sin datos (sin archivos raster en descarga)"
    except Exception as exc:
        motivo = str(exc).splitlines()[0][:120] or exc.__class__.__name__
        return None, f"sin datos ({motivo})"


def _fmt(val: float | int | None, dec: int = 2) -> str:
    if val is None:
        return "—"
    if isinstance(val, int):
        return str(val)
    return f"{val:.{dec}f}".replace(".", ",")


def build_markdown_report(
    stats_filtro: dict[str, int],
    results_by_source: dict[str, dict[str, Any]],
    sampling_info: dict[str, Any] | None = None,
    temporal_info: dict[str, Any] | None = None,
    experiment_results: dict[str, Any] | None = None,
) -> str:
    """Construye el informe resultado_icesat2.md en Markdown."""
    fuera_geoidal_max = max(
        (int(r.get("segmentos_fuera_recorte_geoidal", 0)) for r in results_by_source.values() if isinstance(r, dict)),
        default=0,
    )
    lines = [
        "# Validación Regional ICESat-2 ATL08 (v007)",
        "",
        "## Resumen de segmentos ATL08",
        "",
        f"- **Segmentos leídos**: {stats_filtro['total_entrada']}",
        f"- **Segmentos válidos usados**: {stats_filtro['validos']}",
        f"- **Descartados por campos faltantes**: {stats_filtro['descartados_campos_faltantes']}",
        f"- **Descartados por filtros de calidad ATBD**: {stats_filtro['descartados_calidad']}",
        f"- **Descartados fuera del recorte geoidal**: {fuera_geoidal_max}",
    ]
    if temporal_info:
        if temporal_info.get("rango_fechas"):
            lines.append(f"- **Rango de fechas de adquisición**: {temporal_info['rango_fechas']}")
        if temporal_info.get("segmentos_por_anio_estacion"):
            resumen_ae = "; ".join(
                f"{yr}: (" + ", ".join(f"{est}={cnt}" for est, cnt in sorted(ests.items())) + ")"
                for yr, ests in sorted(temporal_info["segmentos_por_anio_estacion"].items())
            )
            lines.append(f"- **Distribución real por año y estación (HS: DEF verano, MAM otoño, JJA invierno, SON primavera)**: {resumen_ae}")
        elif temporal_info.get("segmentos_por_anio"):
            resumen_anios = ", ".join(f"{k}: {v}" for k, v in sorted(temporal_info["segmentos_por_anio"].items()))
            lines.append(f"- **Distribución por año**: {resumen_anios}")
        missing_years = [str(y) for y in range(2019, 2026) if str(y) not in temporal_info.get("segmentos_por_anio", {})]
        if missing_years:
            lines.append(f"- **Años sin gránulos/segmentos en la descarga**: {', '.join(missing_years)}")
        if temporal_info.get("segmentos_por_anio_estacion") is not None:
            all_seasons = ("verano", "otono", "invierno", "primavera")
            by_ys = temporal_info["segmentos_por_anio_estacion"]
            years_to_check = sorted({str(y) for y in range(2019, 2026)} | set(by_ys.keys()))
            missing_combos: list[str] = []
            for yr in years_to_check:
                yr_ests = by_ys.get(yr, {})
                faltantes = [est for est in all_seasons if yr_ests.get(est, 0) == 0]
                if faltantes:
                    missing_combos.append(f"{yr} ({', '.join(faltantes)})")
            if missing_combos:
                lines.append(f"- **Combinaciones año/estación sin gránulos/segmentos**: {'; '.join(missing_combos)}")
    if sampling_info and sampling_info.get("aplicado"):
        lines.append(
            f"- **Muestreo estratificado por zona**: {sampling_info['muestra']} de {sampling_info['total_validos']} "
            f"segmentos válidos (límite `--max-segmentos {sampling_info['max_segmentos']}`, semilla `{sampling_info['seed']}`)"
        )
    lines.extend([
        "",
        "## Métricas globales por fuente DEM",
        "",
        "| Fuente DEM | Estado | N segmentos | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) | P95 \\|e\\| (m) |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])

    labels = {
        "copernicus_glo30": "Copernicus GLO-30 (EGM2008)",
        "gem15": "Google GEM-15 DTM (EGM96)",
        "nasadem": "NASADEM (EGM96)",
    }

    for src_key in ("copernicus_glo30", "gem15", "nasadem"):
        res = results_by_source.get(src_key, {"status": "sin datos"})
        label = labels.get(src_key, src_key)
        status = res.get("status", "sin datos")
        if status == "ok":
            lines.append(
                f"| {label} | OK | {_fmt(res.get('n_segmentos'), 0)} | "
                f"{_fmt(res.get('sesgo_mediana_m'))} | {_fmt(res.get('nmad_m'))} | "
                f"{_fmt(res.get('error_relieve_rmse_m'))} | {_fmt(res.get('le90_m'))} | "
                f"{_fmt(res.get('p95_abs_m'))} |"
            )
        else:
            lines.append(f"| {label} | {status} | 0 | — | — | — | — | — |")

    lines.extend([
        "",
        "> **Nota sobre GEM-15:** sesgo regional de varios metros documentado por Google (ficha GEM-15 en Earth Engine, ver D-001); comparar NMAD, no sesgo.",
    ])

    lines.extend([
        "",
        "## Desagregación por geomorfología y cobertura",
        "",
    ])

    for src_key in ("copernicus_glo30", "gem15", "nasadem"):
        res = results_by_source.get(src_key, {})
        if res.get("status") != "ok":
            continue
        label = labels.get(src_key, src_key)
        lines.append(f"### {label}")
        lines.append("")
        lines.append("#### Por zona geomorfológica")
        lines.append("")
        lines.append("| Zona | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) | P95 \\|e\\| (m) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for z_key, z_label in (
            ("llanura_medanosa", "Llanura medanosa"),
            ("piedemonte", "Piedemonte"),
            ("sierra", "Sierra"),
        ):
            st = res.get("estratificacion_zona", {}).get(z_key)
            if st:
                lines.append(
                    f"| {z_label} | {st['count']} | {_fmt(st['mediana'])} | "
                    f"{_fmt(st['nmad'])} | {_fmt(st['rmse'])} | {_fmt(st['le90'])} | {_fmt(st.get('p95_abs_m'))} |"
                )
            else:
                lines.append(f"| {z_label} | 0 | — | — | — | — | — |")

        lines.append("")
        lines.append("#### Por cobertura")
        lines.append("")
        lines.append("| Cobertura | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) | P95 \\|e\\| (m) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for c_key, c_label in (
            ("suelo_desnudo", "Suelo desnudo"),
            ("sin_dosel", "Sin dosel (NaN)"),
            ("vegetacion", "Con vegetación"),
        ):
            st = res.get("estratificacion_cobertura", {}).get(c_key)
            if st and st.get("count", 0) > 0:
                lines.append(
                    f"| {c_label} | {st['count']} | {_fmt(st['mediana'])} | "
                    f"{_fmt(st['nmad'])} | {_fmt(st['rmse'])} | {_fmt(st['le90'])} | {_fmt(st.get('p95_abs_m'))} |"
                )
        lines.append("")

    if experiment_results:
        lines.extend([
            "---",
            "",
            "## Experimento de relieve (Refs #20): Variantes A, B y C (100 m y 20 m)",
            "",
            f"- **Radio paso bajo (supuesto calibrable):** {experiment_results.get('lowpass_radius_m', SUPUESTO_FUSION_PASO_BAJO_RADIO_M.valor):.0f} m",
            f"- **Sesgo regional GEM-15 vs ICESat-2 (EGM2008):** {_fmt(experiment_results.get('gem15_bias_egm2008_m'))} m",
            f"- **Capa de cobertura para árboles/construcciones:** {experiment_results.get('cover_layer_note', 'ninguna (solo parte de detalle)')}",
            "",
        ])
        variantes = (
            ("A_copernicus_glo30", "A · Copernicus GLO-30"),
            ("B_gem15_sesgo_corregido", "B · GEM-15 (sesgo corregido)"),
            ("C_fusion_cop_gem15", "C · Fusión (Copernicus paso bajo + detalle GEM-15)"),
        )
        for res_key, res_label in (("100m", "Segmentos 100 m (`h_te_best_fit`)"), ("20m", "Segmentos 20 m (`h_te_best_fit_20m`)")):
            res_dict = experiment_results.get("by_resolution", {}).get(res_key)
            if not res_dict:
                continue
            lines.extend([
                f"### {res_label}",
                "",
                "| Variante | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) |",
                "| :--- | :---: | :---: | :---: | :---: | :---: |",
            ])
            for v_key, v_label in variantes:
                st = res_dict.get(v_key, {})
                if st.get("status") == "ok":
                    lines.append(
                        f"| {v_label} | {st.get('n_segmentos', 0)} | {_fmt(st.get('sesgo_mediana_m'))} | "
                        f"{_fmt(st.get('nmad_m'))} | {_fmt(st.get('error_relieve_rmse_m'))} | {_fmt(st.get('le90_m'))} |"
                    )
                else:
                    lines.append(f"| {v_label} | 0 | — | — | — | — |")

            lines.extend([
                "",
                "#### Por zona geomorfológica",
                "",
                "| Variante | Zona | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ])
            for v_key, v_label in variantes:
                st = res_dict.get(v_key, {})
                if st.get("status") != "ok":
                    continue
                for z_key, z_label in (("llanura_medanosa", "Llanura medanosa"), ("piedemonte", "Piedemonte"), ("sierra", "Sierra")):
                    zst = st.get("estratificacion_zona", {}).get(z_key)
                    if zst and zst.get("count", 0) > 0:
                        lines.append(
                            f"| {v_label} | {z_label} | {zst['count']} | {_fmt(zst['mediana'])} | "
                            f"{_fmt(zst['nmad'])} | {_fmt(zst['rmse'])} | {_fmt(zst['le90'])} |"
                        )

            lines.extend([
                "",
                "#### Por cobertura",
                "",
                "| Variante | Cobertura | N | Sesgo mediana (m) | NMAD (m) | RMSE (m) | LE90 (m) |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ])
            for v_key, v_label in variantes:
                st = res_dict.get(v_key, {})
                if st.get("status") != "ok":
                    continue
                for c_key, c_label in (("suelo_desnudo", "Suelo desnudo"), ("sin_dosel", "Sin dosel (NaN)"), ("vegetacion", "Con vegetación")):
                    cst = st.get("estratificacion_cobertura", {}).get(c_key)
                    if cst and cst.get("count", 0) > 0:
                        lines.append(
                            f"| {v_label} | {c_label} | {cst['count']} | {_fmt(cst['mediana'])} | "
                            f"{_fmt(cst['nmad'])} | {_fmt(cst['rmse'])} | {_fmt(cst['le90'])} |"
                        )
            lines.append("")

    return "\n".join(lines)


def _iter_granule_chunks(
    segments: list[ATL08Segment],
    chunk_size: int = 5000,
) -> list[list[ATL08Segment]]:
    """Agrupa segmentos por gránulo (subdividiendo en bloques <= chunk_size) para acotar memoria."""
    if not segments:
        return []
    eff_chunk = max(1, int(chunk_size))
    by_granule: dict[str, list[ATL08Segment]] = {}
    for seg in segments:
        gid = seg.granule_id or "__sin_granulo__"
        by_granule.setdefault(gid, []).append(seg)

    chunks: list[list[ATL08Segment]] = []
    for gid in sorted(by_granule.keys()):
        grp = by_granule[gid]
        for start in range(0, len(grp), eff_chunk):
            chunks.append(grp[start : start + eff_chunk])
    return chunks


def validate_dem_by_blocks(
    dem_path: Path | str,
    segments: list[ATL08Segment],
    source_dem: str = "copernicus_glo30",
    chunk_size: int = 5000,
    block_size_km: float = 10.0,
    target_geoid: str | None = None,
    regional_slope_tif: Path | str | None = None,
) -> dict[str, Any]:
    """Valida un DEM regional procesando los segmentos por gránulo/bloque sin cargar todo junto."""
    import numpy as np

    src_clean = source_dem.lower()
    if target_geoid is None:
        target_geoid = (
            "EGM96"
            if (("gem" in src_clean or "nasadem" in src_clean) and "corregido" not in src_clean and "fusion" not in src_clean)
            else "EGM2008"
        )
    lomas_max_m = float(SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M.valor)

    if not segments:
        return {
            "status": "sin_segmentos_en_raster",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": 0,
            "segmentos_fuera_recorte_geoidal": 0,
        }

    lons_parts: list[np.ndarray] = []
    lats_parts: list[np.ndarray] = []
    z_dem_parts: list[np.ndarray] = []
    h_parts: list[np.ndarray] = []
    reg_slopes_parts: list[np.ndarray] = []
    canopy_parts: list[np.ndarray] = []
    fuera_recorte_geoidal = 0

    import tempfile

    with tempfile.TemporaryDirectory() as tmp_reg_dir:
        eff_reg_tif = (
            Path(regional_slope_tif)
            if regional_slope_tif is not None
            else build_regional_slope_raster(dem_path, Path(tmp_reg_dir) / "regional_slope.tif")
        )
        for chunk in _iter_granule_chunks(segments, chunk_size=chunk_size):
            lons_arr = np.array([s.longitude for s in chunk], dtype=float)
            lats_arr = np.array([s.latitude for s in chunk], dtype=float)
            h_ellips_arr = np.array([s.h_te_best_fit_m for s in chunk], dtype=float)
            canopy_arr = np.array([s.h_canopy_m for s in chunk], dtype=float)

            z_dem_arr = sample_dem_bilinear_many(dem_path, lons_arr, lats_arr)
            reg_slopes_arr = sample_dem_bilinear_many(eff_reg_tif, lons_arr, lats_arr)
            in_raster_mask = np.isfinite(z_dem_arr)
            h_atl08_arr = np.full(len(chunk), np.nan, dtype=float)
            if np.any(in_raster_mask):
                h_atl08_arr[in_raster_mask] = convert_ellipsoidal_to_orthometric_many(
                    lons=lons_arr[in_raster_mask],
                    lats=lats_arr[in_raster_mask],
                    h_ellips=h_ellips_arr[in_raster_mask],
                    target_geoid=target_geoid,
                )

            fuera_recorte_geoidal += int(np.count_nonzero(in_raster_mask & (~np.isfinite(h_atl08_arr))))
            valid_mask = in_raster_mask & np.isfinite(h_atl08_arr)
            if np.any(valid_mask):
                lons_parts.append(lons_arr[valid_mask])
                lats_parts.append(lats_arr[valid_mask])
                z_dem_parts.append(z_dem_arr[valid_mask])
                h_parts.append(h_atl08_arr[valid_mask])
                reg_slopes_parts.append(reg_slopes_arr[valid_mask])
                canopy_parts.append(canopy_arr[valid_mask])

    if not lons_parts:
        return {
            "status": "sin_segmentos_en_raster",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": 0,
            "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        }

    lons_v = np.concatenate(lons_parts)
    lats_v = np.concatenate(lats_parts)
    z_dem_v = np.concatenate(z_dem_parts)
    h_v = np.concatenate(h_parts)
    reg_slopes_v = np.concatenate(reg_slopes_parts)
    canopy_v = np.concatenate(canopy_parts)

    all_errors = z_dem_v - h_v
    global_stats = compute_robust_stats(all_errors)
    block_cv = spatial_block_cross_validation_arrays(
        lons=lons_v,
        lats=lats_v,
        dem_z=z_dem_v,
        ref_z=h_v,
        block_size_km=block_size_km,
    )

    llanura_mask, piedemonte_mask, sierra_mask = classify_points_by_d010(reg_slopes_v, z_dem_v)
    stats_by_zone: dict[str, dict[str, Any]] = {}
    for z_name, z_mask in (
        ("llanura_medanosa", llanura_mask),
        ("piedemonte", piedemonte_mask),
        ("sierra", sierra_mask),
    ):
        if np.any(z_mask):
            stats_by_zone[z_name] = compute_robust_stats(all_errors[z_mask])

    max_canopy = float(SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M.valor)
    has_canopy = np.isfinite(canopy_v)
    bare_mask = has_canopy & (canopy_v <= max_canopy)
    veg_mask = has_canopy & (canopy_v > max_canopy)
    sin_dosel_mask = ~has_canopy
    stats_by_cover: dict[str, dict[str, Any]] = {}
    if np.any(bare_mask):
        stats_by_cover["suelo_desnudo"] = compute_robust_stats(all_errors[bare_mask])
    if np.any(sin_dosel_mask):
        stats_by_cover["sin_dosel"] = compute_robust_stats(all_errors[sin_dosel_mask])
    if np.any(veg_mask):
        stats_by_cover["vegetacion"] = compute_robust_stats(all_errors[veg_mask])

    rmse = global_stats["rmse"]
    ratio_lomas = round(rmse / lomas_max_m, 2) if lomas_max_m > 0 else 0.0
    return {
        "status": "ok",
        "source_dem": source_dem,
        "target_geoid": target_geoid,
        "n_segmentos": int(all_errors.size),
        "segmentos_descartados_campos_faltantes": 0,
        "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        "error_relieve_rmse_m": rmse,
        "sesgo_mediana_m": global_stats["mediana"],
        "nmad_m": global_stats["nmad"],
        "le90_m": global_stats["le90"],
        "p95_abs_m": global_stats["p95_abs_m"],
        "ratio_error_vs_lomas_1_5m": ratio_lomas,
        "alerta_lomas_medanosas": bool(rmse > lomas_max_m),
        "spatial_block_cv": block_cv,
        "estratificacion_zona": stats_by_zone,
        "estratificacion_cobertura": stats_by_cover,
    }


def _load_and_sample_segments(
    segments_geojson: Path,
    max_segmentos: int | None,
    seed: int | None,
    chunk_size: int,
) -> tuple[list[ATL08Segment], dict[str, int], dict[str, Any]]:
    raw_data = json.loads(segments_geojson.read_text(encoding="utf-8"))
    raw_items = raw_data.get("features", raw_data) if isinstance(raw_data, dict) else raw_data

    eff_chunk = max(1, int(chunk_size))
    valid_segments: list[ATL08Segment] = []
    stats_filtro = {
        "total_entrada": 0,
        "validos": 0,
        "descartados_campos_faltantes": 0,
        "descartados_calidad": 0,
    }
    for start in range(0, len(raw_items), eff_chunk):
        chunk_valid, chunk_stats = filter_atl08_segments_with_stats(
            raw_items[start : start + eff_chunk],
            require_clear_sky=True,
        )
        valid_segments.extend(chunk_valid)
        for k in stats_filtro:
            stats_filtro[k] += chunk_stats[k]
    del raw_data, raw_items

    eval_segments, sampling_info = stratified_sample_segments(
        valid_segments,
        max_segments=max_segmentos,
        seed=seed,
    )
    if eval_segments is not valid_segments:
        del valid_segments
    return eval_segments, stats_filtro, sampling_info


def _filter_common_footprint(
    segments: list[ATL08Segment],
    rasters: list[Path],
    chunk_size: int = 5000,
) -> list[ATL08Segment]:
    """Conserva únicamente los segmentos donde todos los rásteres tienen valor finito."""
    import numpy as np

    if not segments or not rasters:
        return []
    kept: list[ATL08Segment] = []
    for chunk in _iter_granule_chunks(segments, chunk_size=chunk_size):
        lons = np.array([s.longitude for s in chunk], dtype=float)
        lats = np.array([s.latitude for s in chunk], dtype=float)
        mask = np.ones(len(chunk), dtype=bool)
        for rp in rasters:
            vals = sample_dem_bilinear_many(rp, lons, lats)
            mask &= np.isfinite(vals)
        for idx in np.where(mask)[0]:
            kept.append(chunk[int(idx)])
    return kept


def run_relief_experiment(
    cop_path: Path,
    gem_path: Path,
    segments_100m: list[ATL08Segment],
    segments_20m: list[ATL08Segment] | None,
    cache_dir: Path,
    cover_mask_tif: Path | None = None,
    lowpass_radius_m: float | None = None,
    chunk_size: int = 5000,
    regional_slope_tif: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta el experimento de relieve (Refs #20): A (Copernicus), B (GEM-15 corregido) y C (Fusión)."""
    common_100m = _filter_common_footprint(segments_100m, [cop_path, gem_path], chunk_size=chunk_size)
    if not common_100m:
        return {}

    eff_reg_tif = regional_slope_tif or build_regional_slope_raster(
        cop_path, cache_dir / "copernicus_pendiente_regional_d010.tif"
    )
    gem_egm2008 = validate_dem_by_blocks(
        dem_path=gem_path,
        segments=common_100m,
        source_dem="gem15_egm2008",
        chunk_size=chunk_size,
        target_geoid="EGM2008",
        regional_slope_tif=eff_reg_tif,
    )
    raw_bias = gem_egm2008.get("sesgo_mediana_m")
    radius_m = float(
        lowpass_radius_m if lowpass_radius_m is not None else SUPUESTO_FUSION_PASO_BAJO_RADIO_M.valor
    )
    has_measured_bias = raw_bias is not None and math.isfinite(float(raw_bias))

    by_res: dict[str, dict[str, Any]] = {}
    res_inputs: list[tuple[str, list[ATL08Segment]]] = [("100m", common_100m)]
    if segments_20m:
        common_20m = _filter_common_footprint(segments_20m, [cop_path, gem_path], chunk_size=chunk_size)
        if common_20m:
            res_inputs.append(("20m", common_20m))

    if not has_measured_bias:
        discarded_entry = {
            "status": "descartada",
            "calidad": "descartada",
            "sesgo_mediana_m": None,
            "nota": "Sin sesgo medido de GEM-15 contra ICESat-2; no se aplica corrección 0 m ni se genera raster.",
        }
        for res_key, segs in res_inputs:
            by_res[res_key] = {
                "A_copernicus_glo30": validate_dem_by_blocks(
                    dem_path=cop_path, segments=segs, source_dem="copernicus_glo30", chunk_size=chunk_size, target_geoid="EGM2008", regional_slope_tif=eff_reg_tif
                ),
                "B_gem15_sesgo_corregido": dict(discarded_entry),
                "C_fusion_cop_gem15": dict(discarded_entry),
            }
        return {
            "lowpass_radius_m": radius_m,
            "gem15_bias_egm2008_m": None,
            "calidad": "descartada",
            "cover_layer_note": str(cover_mask_tif) if cover_mask_tif else "ninguna (solo parte de detalle)",
            "by_resolution": by_res,
        }

    bias_m = float(raw_bias)
    gem_corr_path = apply_bias_correction_raster(
        gem_tif=gem_path,
        bias_median_m=bias_m,
        out_tif=cache_dir / "gem15_sesgo_corregido.tif",
    )
    fusion_path = build_fusion_cop_gem15_raster(
        cop_tif=cop_path,
        gem_corr_tif=gem_corr_path,
        out_tif=cache_dir / "fusion_cop_gem15.tif",
        lowpass_radius_m=radius_m,
        cover_mask_tif=cover_mask_tif,
    )

    for res_key, segs in res_inputs:
        by_res[res_key] = {
            "A_copernicus_glo30": validate_dem_by_blocks(
                dem_path=cop_path, segments=segs, source_dem="copernicus_glo30", chunk_size=chunk_size, target_geoid="EGM2008", regional_slope_tif=eff_reg_tif
            ),
            "B_gem15_sesgo_corregido": validate_dem_by_blocks(
                dem_path=gem_corr_path, segments=segs, source_dem="gem15_sesgo_corregido", chunk_size=chunk_size, target_geoid="EGM2008", regional_slope_tif=eff_reg_tif
            ),
            "C_fusion_cop_gem15": validate_dem_by_blocks(
                dem_path=fusion_path, segments=segs, source_dem="fusion_cop_gem15", chunk_size=chunk_size, target_geoid="EGM2008", regional_slope_tif=eff_reg_tif
            ),
        }

    return {
        "lowpass_radius_m": radius_m,
        "gem15_bias_egm2008_m": bias_m,
        "cover_layer_note": str(cover_mask_tif) if cover_mask_tif else "ninguna (solo parte de detalle)",
        "by_resolution": by_res,
    }


def run_validation(
    segments_geojson: Path,
    out_dir: Path,
    copernicus_tif: Path | None = None,
    gem15_tif: Path | None = None,
    nasadem_tif: Path | None = None,
    segments_20m_geojson: Path | None = None,
    cover_mask_tif: Path | None = None,
    max_segmentos: int | None = None,
    seed: int | None = None,
    chunk_size: int = 5000,
) -> dict[str, Any]:
    """Ejecuta el pipeline completo de filtrado, validación multi-DEM por bloques y generación de informe."""
    eff_chunk = max(1, int(chunk_size))
    eval_segments, stats_filtro, sampling_info = _load_and_sample_segments(
        segments_geojson=segments_geojson,
        max_segmentos=max_segmentos,
        seed=seed,
        chunk_size=eff_chunk,
    )
    eval_segments_20m: list[ATL08Segment] | None = None
    if segments_20m_geojson is not None and segments_20m_geojson.exists():
        eval_segments_20m, _, _ = _load_and_sample_segments(
            segments_geojson=segments_20m_geojson,
            max_segmentos=max_segmentos,
            seed=seed,
            chunk_size=eff_chunk,
        )
    geojson_out, csv_out = _export_filtered_segments(eval_segments, out_dir)

    cache_dir = out_dir / "dem_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    results_by_source: dict[str, dict[str, Any]] = {}

    # 1. Copernicus GLO-30 (su pendiente regional D-010 sirve de referencia de zona para todas las fuentes)
    cop_path = copernicus_tif or _prepare_copernicus_dem(eval_segments, cache_dir)
    cop_reg_slope_tif: Path | None = None
    if cop_path and cop_path.exists() and eval_segments:
        cop_reg_slope_tif = build_regional_slope_raster(
            cop_path, cache_dir / "copernicus_pendiente_regional_d010.tif"
        )
        results_by_source["copernicus_glo30"] = validate_dem_by_blocks(
            dem_path=cop_path,
            segments=eval_segments,
            source_dem="copernicus_glo30",
            chunk_size=eff_chunk,
            regional_slope_tif=cop_reg_slope_tif,
        )
    else:
        results_by_source["copernicus_glo30"] = {"status": "sin_datos"}

    # 2. Google GEM-15 DTM (teselas COG públicas en GCS o GeoTIFF local)
    gem_env = os.environ.get("GEM15_DEM_PATH")
    gem_path = gem15_tif or (Path(gem_env) if gem_env else None)
    gem_status = "ok"
    if gem_path is None:
        gem_path, gem_status = _prepare_gem15_dem(eval_segments, cache_dir)
    if gem_path and gem_path.exists() and eval_segments:
        results_by_source["gem15"] = validate_dem_by_blocks(
            dem_path=gem_path,
            segments=eval_segments,
            source_dem="gem15",
            chunk_size=eff_chunk,
            regional_slope_tif=cop_reg_slope_tif,
        )
    else:
        results_by_source["gem15"] = {"status": gem_status}

    # 3. NASADEM (login Earthdata o GeoTIFF local, sin traceback)
    nasa_path = nasadem_tif
    nasa_status = "ok"
    if nasa_path is None:
        nasa_path, nasa_status = _prepare_nasadem(eval_segments, cache_dir)
    if nasa_path and nasa_path.exists() and eval_segments:
        results_by_source["nasadem"] = validate_dem_by_blocks(
            dem_path=nasa_path,
            segments=eval_segments,
            source_dem="nasadem",
            chunk_size=eff_chunk,
            regional_slope_tif=cop_reg_slope_tif,
        )
    else:
        results_by_source["nasadem"] = {"status": nasa_status}

    # Resumen temporal de segmentos evaluados por año y estación
    dates = sorted({s.acquisition_date for s in eval_segments if s.acquisition_date})
    by_year: dict[str, int] = {}
    by_year_season: dict[str, dict[str, int]] = {}
    for s in eval_segments:
        if s.acquisition_date and len(s.acquisition_date) >= 7:
            y = s.acquisition_date[:4]
            by_year[y] = by_year.get(y, 0) + 1
            try:
                mo = int(s.acquisition_date[5:7])
                est = (
                    "verano" if mo in (12, 1, 2)
                    else "otono" if mo in (3, 4, 5)
                    else "invierno" if mo in (6, 7, 8)
                    else "primavera"
                )
            except ValueError:
                est = "desconocida"
            by_year_season.setdefault(y, {})
            by_year_season[y][est] = by_year_season[y].get(est, 0) + 1
    temporal_info = {
        "rango_fechas": f"{dates[0]} a {dates[-1]}" if dates else None,
        "segmentos_por_anio": by_year,
        "segmentos_por_anio_estacion": by_year_season,
    }

    experiment_results: dict[str, Any] = {}
    if cop_path and cop_path.exists() and gem_path and gem_path.exists() and eval_segments:
        experiment_results = run_relief_experiment(
            cop_path=cop_path,
            gem_path=gem_path,
            segments_100m=eval_segments,
            segments_20m=eval_segments_20m,
            cache_dir=cache_dir,
            cover_mask_tif=cover_mask_tif,
            chunk_size=eff_chunk,
            regional_slope_tif=cop_reg_slope_tif,
        )

    report_md = build_markdown_report(
        stats_filtro,
        results_by_source,
        sampling_info=sampling_info,
        temporal_info=temporal_info,
        experiment_results=experiment_results or None,
    )
    report_path = out_dir / "resultado_icesat2.md"
    report_path.write_text(report_md, encoding="utf-8")

    return {
        "stats_filtro": stats_filtro,
        "sampling_info": sampling_info,
        "results_by_source": results_by_source,
        "experiment_results": experiment_results,
        "geojson_out": str(geojson_out),
        "csv_out": str(csv_out),
        "report_path": str(report_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Valida Copernicus GLO-30, GEM-15 y NASADEM con ICESat-2 ATL08.")
    parser.add_argument("--segments", type=str, required=True, help="Ruta al GeoJSON de segmentos ATL08 descargados.")
    parser.add_argument("--segments-20m", type=str, default=None, help="GeoJSON opcional con geosegmentos de 20 m (h_te_best_fit_20m).")
    parser.add_argument("--cover-mask-tif", type=str, default=None, help="GeoTIFF binario opcional de árboles/construcciones con fuente para variante C.")
    parser.add_argument("--out-dir", type=str, default="dist-icesat2", help="Directorio de salida para artefactos e informe.")
    parser.add_argument("--copernicus-tif", type=str, default=None, help="GeoTIFF local opcional de Copernicus GLO-30.")
    parser.add_argument("--gem15-tif", type=str, default=None, help="GeoTIFF local opcional de Google GEM-15 DTM.")
    parser.add_argument("--nasadem-tif", type=str, default=None, help="GeoTIFF local opcional de NASADEM.")
    parser.add_argument(
        "--max-segmentos",
        type=int,
        default=int(SUPUESTO_ATL08_MAX_SEGMENTOS_VALIDACION.valor),
        help="Tope máximo de segmentos a validar mediante muestreo estratificado por zona.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=int(SUPUESTO_ATL08_SEMILLA_MUESTREO.valor),
        help="Semilla fija para el muestreo aleatorio estratificado.",
    )
    args = parser.parse_args()

    out = run_validation(
        segments_geojson=Path(args.segments),
        out_dir=Path(args.out_dir),
        copernicus_tif=Path(args.copernicus_tif) if args.copernicus_tif else None,
        gem15_tif=Path(args.gem15_tif) if args.gem15_tif else None,
        nasadem_tif=Path(args.nasadem_tif) if args.nasadem_tif else None,
        segments_20m_geojson=Path(args.segments_20m) if args.segments_20m else None,
        cover_mask_tif=Path(args.cover_mask_tif) if args.cover_mask_tif else None,
        max_segmentos=args.max_segmentos,
        seed=args.seed,
    )
    print(f"Informe generado: {out['report_path']}")
    print(f"Recorte filtrado: {out['csv_out']} / {out['geojson_out']}")


if __name__ == "__main__":
    main()
