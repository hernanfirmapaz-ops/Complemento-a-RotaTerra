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
import calendar
import json
import os
import re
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


def _parse_acquisition_date_from_id(granule_id: str) -> str:
    """Extrae YYYY-MM-DD desde el nombre oficial ATL08_YYYYMMDDHHMMSS_..."""
    m = re.search(r"ATL08_(\d{4})(\d{2})(\d{2})", granule_id)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def _season_for_month(month: int) -> str:
    if month in (12, 1, 2):
        return "verano"
    if month in (3, 4, 5):
        return "otono"
    if month in (6, 7, 8):
        return "invierno"
    return "primavera"


def _extract_granule_date(granule: Any) -> str:
    """Extrae YYYY-MM-DD desde metadatos UMM de earthaccess o native-id."""
    try:
        umm = granule.get("umm", {}) if isinstance(granule, dict) else getattr(granule, "umm", {}) or {}
        t_ext = umm.get("TemporalExtent", {}).get("RangeDateTime", {})
        b_dt = str(t_ext.get("BeginningDateTime", ""))
        if len(b_dt) >= 10 and b_dt[4] == "-":
            return b_dt[:10]
    except Exception:
        pass
    try:
        meta = granule.get("meta", {}) if isinstance(granule, dict) else getattr(granule, "meta", {}) or {}
        native_id = str(meta.get("native-id", ""))
        return _parse_acquisition_date_from_id(native_id)
    except Exception:
        return ""


def select_balanced_granules(
    granules: list[Any],
    limit: int,
    per_year_season: int = 2,
    year_min: int = 2019,
    year_max: int = 2025,
) -> tuple[list[Any], dict[str, int]]:
    """Reparte la selección de gránulos entre años (2019-2025) y las 4 estaciones del hemisferio sur."""
    if not granules or limit <= 0:
        return [], {}

    buckets: dict[tuple[int, str], list[Any]] = {}
    for g in granules:
        d_str = _extract_granule_date(g)
        if len(d_str) >= 7:
            try:
                yr = int(d_str[:4])
                mo = int(d_str[5:7])
                if year_min <= yr <= year_max:
                    buckets.setdefault((yr, _season_for_month(mo)), []).append(g)
                    continue
            except ValueError:
                pass

    selected: list[Any] = []
    counts_by_year: dict[str, int] = {}
    seasons_order = ("verano", "otono", "invierno", "primavera")
    years_present = sorted({yr for yr, _ in buckets.keys()})

    # Round-robin intercalando estaciones por año para garantizar cobertura de los 4 trimestres y todos los años
    for round_idx in range(per_year_season):
        for pass_idx in range(len(seasons_order)):
            for yr_idx, yr in enumerate(years_present):
                if len(selected) >= limit:
                    break
                season = seasons_order[(yr_idx + pass_idx) % len(seasons_order)]
                pool = buckets.get((yr, season), [])
                if round_idx < len(pool):
                    selected.append(pool[round_idx])
                    y_key = str(yr)
                    counts_by_year[y_key] = counts_by_year.get(y_key, 0) + 1
            if len(selected) >= limit:
                break
        if len(selected) >= limit:
            break

    # Completar si aún queda cupo
    if len(selected) < limit:
        used_ids = {id(x) for x in selected}
        for g in granules:
            if len(selected) >= limit:
                break
            if id(g) not in used_ids:
                selected.append(g)
                d_str = _extract_granule_date(g)
                y_key = d_str[:4] if len(d_str) >= 4 else "desconocido"
                counts_by_year[y_key] = counts_by_year.get(y_key, 0) + 1

    return selected, dict(sorted(counts_by_year.items()))


def search_granules_by_year(
    bbox: list[float],
    version: str = "007",
    years: tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024, 2025),
    per_year_count: int = 40,
) -> list[Any]:
    """Consulta gránulos ATL08 por año y por trimestre/estación (DEF, MAM, JJA, SON) para cubrir 2019..2025."""
    import earthaccess

    all_granules: list[Any] = []
    seen_ids: set[str] = set()
    per_season_count = max(5, per_year_count // 4)
    for yr in years:
        feb_last = calendar.monthrange(yr, 2)[1]
        quarters = (
            (f"{yr}-01-01", f"{yr}-02-{feb_last:02d}"),
            (f"{yr}-03-01", f"{yr}-05-31"),
            (f"{yr}-06-01", f"{yr}-08-31"),
            (f"{yr}-09-01", f"{yr}-11-30"),
            (f"{yr}-12-01", f"{yr}-12-31"),
        )
        for t_start, t_end in quarters:
            try:
                batch = earthaccess.search_data(
                    short_name="ATL08",
                    version=version,
                    bounding_box=tuple(bbox),
                    temporal=(t_start, t_end),
                    count=per_season_count,
                )
            except Exception:
                continue
            for g in batch:
                meta = g.get("meta", {}) if isinstance(g, dict) else getattr(g, "meta", {}) or {}
                gid = str(meta.get("native-id") or id(g))
                if gid not in seen_ids:
                    seen_ids.add(gid)
                    all_granules.append(g)
    return all_granules


def _extract_segments_from_h5(
    h5_path: Path,
    bbox: list[float],
    resolution: str = "auto",
) -> list[dict[str, Any]]:
    """Extrae geosegmentos de 20 m (ATL08 v007) y/o segmentos de 100 m dentro del bbox."""
    import h5py
    import numpy as np

    min_lon, min_lat, max_lon, max_lat = bbox
    beams = ("gt1l", "gt1r", "gt2l", "gt2r", "gt3l", "gt3r")
    features: list[dict[str, Any]] = []
    granule_id = h5_path.name
    acq_date = _parse_acquisition_date_from_id(granule_id)

    with h5py.File(h5_path, "r") as f:
        if not acq_date and "ancillary_data" in f and "data_start_utc" in f["ancillary_data"]:
            try:
                raw_utc = f["ancillary_data"]["data_start_utc"][0]
                utc_str = raw_utc.decode("utf-8") if isinstance(raw_utc, bytes) else str(raw_utc)
                if len(utc_str) >= 10:
                    acq_date = utc_str[:10]
            except Exception:
                pass
        for beam in beams:
            if beam not in f or "land_segments" not in f[beam]:
                continue
            ls = f[beam]["land_segments"]
            terrain = ls.get("terrain")
            canopy = ls.get("canopy")
            if terrain is None or "h_te_uncertainty" not in terrain:
                continue

            has_20m = (
                "h_te_best_fit_20m" in terrain
                and ("latitude_20m" in ls or "latitude_20" in ls)
                and ("longitude_20m" in ls or "longitude_20" in ls)
            )
            if resolution == "20m":
                if not has_20m:
                    continue
                use_20m = True
            elif resolution == "100m":
                use_20m = False
            else:
                use_20m = has_20m
            if use_20m:
                lat_arr = np.asarray(ls["latitude_20m" if "latitude_20m" in ls else "latitude_20"])
                lon_arr = np.asarray(ls["longitude_20m" if "longitude_20m" in ls else "longitude_20"])
                h_te_arr = np.asarray(terrain["h_te_best_fit_20m"])
                if canopy is not None and "h_canopy_20m" in canopy:
                    h_can_arr = np.asarray(canopy["h_canopy_20m"])
                elif canopy is not None and "h_canopy" in canopy:
                    h_can_arr = np.asarray(canopy["h_canopy"])
                else:
                    h_can_arr = None
            else:
                if "latitude" not in ls or "longitude" not in ls or "h_te_best_fit" not in terrain:
                    continue
                lat_arr = np.asarray(ls["latitude"])
                lon_arr = np.asarray(ls["longitude"])
                h_te_arr = np.asarray(terrain["h_te_best_fit"])
                h_can_arr = np.asarray(canopy["h_canopy"]) if (canopy is not None and "h_canopy" in canopy) else None

            unc_100 = np.asarray(terrain["h_te_uncertainty"])
            cloud_100 = np.asarray(ls["cloud_flag_atm"]) if "cloud_flag_atm" in ls else None
            night_100 = np.asarray(ls["night_flag"]) if "night_flag" in ls else None
            slope_100 = np.asarray(terrain["terrain_slope"]) if "terrain_slope" in terrain else None
            seg_beg_100 = np.asarray(ls["segment_id_beg"]) if "segment_id_beg" in ls else None

            if cloud_100 is None or night_100 is None or seg_beg_100 is None:
                continue

            # Alinear dimensiones (N, 5) vs (N,)
            if lat_arr.ndim == 2:
                n_sub = lat_arr.shape[1]
                unc_arr = np.repeat(unc_100[:, None], n_sub, axis=1).ravel()
                cloud_arr = np.repeat(cloud_100[:, None], n_sub, axis=1).ravel()
                night_arr = np.repeat(night_100[:, None], n_sub, axis=1).ravel()
                slope_arr = (
                    np.repeat(slope_100[:, None], n_sub, axis=1).ravel()
                    if slope_100 is not None
                    else np.zeros(lat_arr.size, dtype=float)
                )
                seg_ids = np.repeat(seg_beg_100[:, None], n_sub, axis=1)
                sub_idx = np.tile(np.arange(n_sub), (lat_arr.shape[0], 1))
                seg_id_arr = (seg_ids * 10 + sub_idx).ravel()
                if h_can_arr is not None and h_can_arr.ndim == 1:
                    h_can_arr = np.repeat(h_can_arr[:, None], n_sub, axis=1)
                lat_flat = lat_arr.ravel()
                lon_flat = lon_arr.ravel()
                h_te_flat = h_te_arr.ravel()
                h_can_flat = h_can_arr.ravel() if h_can_arr is not None else None
            else:
                lat_flat = lat_arr.ravel()
                lon_flat = lon_arr.ravel()
                h_te_flat = h_te_arr.ravel()
                unc_arr = unc_100.ravel()
                cloud_arr = cloud_100.ravel()
                night_arr = night_100.ravel()
                slope_arr = slope_100.ravel() if slope_100 is not None else np.zeros(lat_flat.size, dtype=float)
                seg_id_arr = seg_beg_100.ravel()
                h_can_flat = h_can_arr.ravel() if h_can_arr is not None else None

            valid_mask = (
                np.isfinite(lat_flat)
                & np.isfinite(lon_flat)
                & np.isfinite(h_te_flat)
                & np.isfinite(unc_arr)
                & (np.abs(h_te_flat) < 1e20)
                & (np.abs(unc_arr) < 1e20)
                & (lon_flat >= min_lon)
                & (lon_flat <= max_lon)
                & (lat_flat >= min_lat)
                & (lat_flat <= max_lat)
            )

            idxs = np.where(valid_mask)[0]
            for i in idxs:
                can_val = None
                if h_can_flat is not None and np.isfinite(h_can_flat[i]) and abs(h_can_flat[i]) < 1e20:
                    can_val = float(h_can_flat[i])
                slope_val = float(slope_arr[i]) if np.isfinite(slope_arr[i]) and abs(slope_arr[i]) < 1e20 else 0.0
                lon_v = float(lon_flat[i])
                lat_v = float(lat_flat[i])
                props: dict[str, Any] = {
                    "segment_id": f"{beam}_{int(seg_id_arr[i])}",
                    "beam": beam,
                    "granule_id": granule_id,
                    "acquisition_date": acq_date,
                    "cloud_flag_atm": int(cloud_arr[i]),
                    "night_flag": int(night_arr[i]),
                    "terrain_slope": slope_val,
                    "h_te_uncertainty_m": float(unc_arr[i]),
                }
                if use_20m:
                    props["latitude_20"] = lat_v
                    props["longitude_20"] = lon_v
                    props["h_te_best_fit_20m"] = float(h_te_flat[i])
                    if can_val is not None:
                        props["h_canopy_20m"] = can_val
                else:
                    props["latitude"] = lat_v
                    props["longitude"] = lon_v
                    props["h_te_best_fit_m"] = float(h_te_flat[i])
                    if can_val is not None:
                        props["h_canopy_m"] = can_val

                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon_v, lat_v]},
                    "properties": props,
                })

    return features


def descargar_y_extraer_segmentos(
    bbox: list[float],
    version: str = "007",
    limit: int = 10,
    download_dir: Path | None = None,
    out_20m_file: Path | None = None,
) -> dict[str, Any]:
    """Autentica con earthaccess (strategy='environment'), descarga gránulos ATL08 y extrae segmentos."""
    import earthaccess

    auth = earthaccess.login(strategy="environment")
    if not getattr(auth, "authenticated", False):
        raise RuntimeError("No se pudo autenticar con NASA Earthdata mediante variables de entorno.")

    granules = search_granules_by_year(
        bbox=bbox,
        version=version,
        per_year_count=max(40, limit * 2),
    )
    selected_granules, granulos_por_anio = select_balanced_granules(granules, limit=limit, per_year_season=2)
    granulos_por_anio_estacion: dict[str, dict[str, int]] = {}
    for g in selected_granules:
        d_str = _extract_granule_date(g)
        if len(d_str) >= 7:
            yr_k = d_str[:4]
            try:
                est_k = _season_for_month(int(d_str[5:7]))
            except ValueError:
                est_k = "desconocida"
        else:
            yr_k, est_k = "desconocido", "desconocida"
        granulos_por_anio_estacion.setdefault(yr_k, {})
        granulos_por_anio_estacion[yr_k][est_k] = granulos_por_anio_estacion[yr_k].get(est_k, 0) + 1

    target_dir = download_dir or (DEFAULT_OUT_DIR / "granules")
    target_dir.mkdir(parents=True, exist_ok=True)

    downloaded_files = earthaccess.download(selected_granules, local_path=str(target_dir)) if selected_granules else []
    features: list[dict[str, Any]] = []
    features_20m: list[dict[str, Any]] = []
    primary_res = "100m" if out_20m_file is not None else "auto"
    for fpath in downloaded_files:
        p = Path(fpath)
        if p.exists() and p.suffix in (".h5", ".hdf5"):
            features.extend(_extract_segments_from_h5(p, bbox, resolution=primary_res))
            if out_20m_file is not None:
                features_20m.extend(_extract_segments_from_h5(p, bbox, resolution="20m"))

    dates = sorted({f["properties"]["acquisition_date"] for f in features if f["properties"].get("acquisition_date")})

    if out_20m_file is not None:
        out_20m_file.parent.mkdir(parents=True, exist_ok=True)
        fc_20m = {
            "type": "FeatureCollection",
            "metadata": {
                "producto": f"ICESat-2 ATL08 20m (Version {version})",
                "fuente": "NASA NSIDC DAAC",
                "fecha_descarga": date.today().isoformat(),
                "bbox_consulta": bbox,
                "granulos_descargados": len(downloaded_files),
                "total_segmentos": len(features_20m),
            },
            "features": features_20m,
        }
        with open(out_20m_file, "w", encoding="utf-8") as f20:
            json.dump(fc_20m, f20, indent=2, ensure_ascii=False)
        print(f"Segmentos 20 m extraídos ({len(features_20m)}) guardados en: {out_20m_file}")

    return {
        "type": "FeatureCollection",
        "metadata": {
            "producto": f"ICESat-2 ATL08 (Land and Vegetation Height, Version {version})",
            "fuente": "NASA National Snow and Ice Data Center (NSIDC) Distributed Active Archive Center (DAAC)",
            "fecha_descarga": date.today().isoformat(),
            "bbox_consulta": bbox,
            "alcance_geografico": "San Luis y franja de borde de provincias limítrofes",
            "granulos_descargados": len(downloaded_files),
            "granulos_por_anio": granulos_por_anio,
            "granulos_por_anio_estacion": dict(sorted(granulos_por_anio_estacion.items())),
            "rango_fechas_adquisicion": f"{dates[0]} a {dates[-1]}" if dates else "sin_fecha",
            "total_segmentos": len(features),
        },
        "features": features,
    }


def _parse_bbox_arg(raw_bbox: list[str] | list[float]) -> list[float]:
    """Parsea --bbox tanto si llega como 4 argumentos como si llega en una sola cadena con espacios."""
    tokens: list[str] = []
    for item in raw_bbox:
        tokens.extend(str(item).split())
    if len(tokens) != 4:
        raise ValueError(f"--bbox requiere exactamente 4 valores (min_lon min_lat max_lon max_lat), recibidos: {tokens}")
    return [float(t) for t in tokens]


def main() -> None:
    parser = argparse.ArgumentParser(description="Consulta y descarga metadatos o segmentos de ICESat-2 ATL08.")
    parser.add_argument("--bbox", nargs="+", default=DEFAULT_BBOX, help="min_lon min_lat max_lon max_lat")
    parser.add_argument("--limit", type=int, default=10, help="Cantidad máxima de gránulos a consultar/descargar.")
    parser.add_argument("--version", type=str, default="007", help="Versión del producto ATL08 en NASA CMR (por defecto 007).")
    parser.add_argument("--download-segments", action="store_true", help="Descargar gránulos HDF5 vía earthaccess y extraer segmentos GeoJSON.")
    parser.add_argument("--out", type=str, default=None, help="Ruta de guardado para el archivo JSON de salida.")
    parser.add_argument("--out-20m", type=str, default=None, help="Ruta opcional para guardar segmentos de 20 m (h_te_best_fit_20m).")
    args = parser.parse_args()

    bbox = _parse_bbox_arg(args.bbox)
    out_dir = DEFAULT_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.download_segments:
        out_file = Path(args.out) if args.out else out_dir / f"atl08_v{args.version}_segmentos_{date.today().strftime('%Y%m%d')}.geojson"
        out_20m_file = Path(args.out_20m) if args.out_20m else None
        print(f"Descargando hasta {args.limit} gránulos ATL08 v{args.version} para bbox {bbox} ...")
        res_geojson = descargar_y_extraer_segmentos(
            bbox=bbox,
            version=args.version,
            limit=args.limit,
            out_20m_file=out_20m_file,
        )
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(res_geojson, f, indent=2, ensure_ascii=False)
        print(f"Segmentos extraídos ({res_geojson['metadata']['total_segmentos']}) guardados en: {out_file}")
        return

    print(f"Consultando gránulos ATL08 v{args.version} para bbox {bbox} en NASA CMR ...")
    try:
        entries = buscar_granulos_cmr(bbox, limit=args.limit, version=args.version)
        print(f"Gránulos encontrados: {len(entries)}")
    except Exception as e:
        print(f"Aviso de conexión CMR: {e}", file=sys.stderr)
        entries = []

    out_file = Path(args.out) if args.out else out_dir / f"atl08_v{args.version}_catalogo_{date.today().strftime('%Y%m%d')}.json"

    res_json = {
        "metadata": {
            "producto": f"ICESat-2 ATL08 (Land and Vegetation Height, Version {args.version})",
            "fuente": "NASA National Snow and Ice Data Center (NSIDC) Distributed Active Archive Center (DAAC)",
            "fecha_consulta": date.today().isoformat(),
            "bbox_consulta": bbox,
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
