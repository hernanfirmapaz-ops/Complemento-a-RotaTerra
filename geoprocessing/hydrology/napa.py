"""Lector privado y calibración regional de la base NAPA para F_napa (Refs #40, D-013).

Fuente: Alsina, Nosetto y Jobbágy (2020), Ciencia del Suelo 38(2), enviada por el autor a Hernán el 11/12/2026.

Reglas de privacidad y seguridad:
- El archivo Excel se lee únicamente desde la variable de entorno ``NAPA_XLSX_PATH``.
- Nunca se versionan en el repositorio datos crudos, series temporales ni coordenadas de pozos privados.
- Si ``NAPA_XLSX_PATH`` no está configurada o el archivo no existe, devuelve estado ``"sin_dato"``.
"""

from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.conditioning import priority_flood_fill
from geoprocessing.hydrology.flow import d8_direction_and_accumulation
from geoprocessing.supuestos import (
    SUPUESTO_NAPA_CLASES_DELTA_HAND,
    SUPUESTO_NAPA_DELTA_HAND_UMBRAL_DEM_M,
    SUPUESTO_NAPA_HAND_UMBRAL_CAUCE_HA,
    SUPUESTO_NAPA_MIN_MEDICIONES,
    SUPUESTO_NAPA_RADIO_SITIO_KM,
)

NAPA_REGION_LAT_MIN = -36.6
NAPA_REGION_LAT_MAX = -33.0
NAPA_REGION_LON_MIN = -65.5
NAPA_REGION_LON_MAX = -63.3

NAPA_CITATION = (
    "Alsina, Nosetto y Jobbágy (2020), Ciencia del Suelo 38(2) — "
    "base privada de referencia regional; sin redistribución en crudo (D-013)."
)

_EXCEL_EPOCH = datetime(1899, 12, 30)
_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")


def resolve_napa_xlsx_path(*, read_dotenv: bool = False) -> Path | None:
    """Obtiene la ruta privada de NAPA exclusivamente desde ``NAPA_XLSX_PATH``."""
    raw = os.environ.get("NAPA_XLSX_PATH", "").strip()
    if not raw and read_dotenv:
        env_path = Path(".env")
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s.startswith("NAPA_XLSX_PATH="):
                    raw = s.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not raw:
        return None
    p = Path(raw)
    return p if p.exists() and p.is_file() else None


def excel_serial_to_iso(value: Any) -> str | None:
    """Convierte un serial numérico de Excel (sistema 1900) o fecha ISO a ``YYYY-MM-DD``."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, (int, float)) and np.isfinite(float(value)):
        days = float(value)
        if days <= 0:
            return None
        return (_EXCEL_EPOCH + timedelta(days=days)).date().isoformat()
    s = str(value).strip()
    if not s:
        return None
    try:
        days = float(s.replace(",", "."))
        if days > 1000:
            return (_EXCEL_EPOCH + timedelta(days=days)).date().isoformat()
    except ValueError:
        pass
    return s[:10]


def _col_letters_to_idx(letters: str) -> int:
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xlsx_sheets_stdlib(xlsx_path: Path) -> dict[str, list[list[Any]]]:
    """Lector XLSX liviano usando solo ``zipfile`` + ``xml.etree.ElementTree`` (sin openpyxl requerido)."""
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    with zipfile.ZipFile(xlsx_path, "r") as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{ns_main}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{ns_main}}}t")]
                shared.append("".join(parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target: dict[str, str] = {}
        for rel in rels_root:
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "").lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            rid_to_target[rid] = target

        sheets_out: dict[str, list[list[Any]]] = {}
        for sheet_el in wb_root.iter(f"{{{ns_main}}}sheet"):
            sname = sheet_el.attrib.get("name", "")
            rid = sheet_el.attrib.get(f"{{{ns_rel}}}id", "")
            target = rid_to_target.get(rid, "")
            if not target or target not in names:
                continue

            s_root = ET.fromstring(zf.read(target))
            rows_out: list[list[Any]] = []
            for row_el in s_root.iter(f"{{{ns_main}}}row"):
                row_vals: dict[int, Any] = {}
                max_col = -1
                for c_el in row_el.findall(f"{{{ns_main}}}c"):
                    ref = c_el.attrib.get("r", "")
                    m = _CELL_REF_RE.match(ref)
                    col_i = _col_letters_to_idx(m.group(1)) if m else (max_col + 1)
                    max_col = max(max_col, col_i)
                    ctype = c_el.attrib.get("t", "")
                    val: Any = None
                    if ctype == "inlineStr":
                        is_el = c_el.find(f"{{{ns_main}}}is")
                        if is_el is not None:
                            val = "".join(t.text or "" for t in is_el.iter(f"{{{ns_main}}}t"))
                    else:
                        v_el = c_el.find(f"{{{ns_main}}}v")
                        if v_el is not None and v_el.text is not None:
                            raw_t = v_el.text
                            if ctype == "s":
                                si_idx = int(raw_t)
                                val = shared[si_idx] if 0 <= si_idx < len(shared) else ""
                            elif ctype in ("str", "b"):
                                val = raw_t
                            else:
                                try:
                                    val = float(raw_t)
                                except ValueError:
                                    val = raw_t
                    row_vals[col_i] = val
                if max_col >= 0:
                    rows_out.append([row_vals.get(i) for i in range(max_col + 1)])
            sheets_out[sname] = rows_out
    return sheets_out


def _to_float_or_none(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip().replace(",", ".")
    if not s:
        return None
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def parse_napa_workbook(
    xlsx_path: Path,
    *,
    min_measurements: int | None = None,
    lat_bounds: tuple[float, float] = (NAPA_REGION_LAT_MIN, NAPA_REGION_LAT_MAX),
    lon_bounds: tuple[float, float] = (NAPA_REGION_LON_MIN, NAPA_REGION_LON_MAX),
) -> dict[str, Any]:
    """Lee, limpia y resume la base NAPA privada por pozo sin exponer datos al repositorio."""
    eff_min = int(min_measurements if min_measurements is not None else SUPUESTO_NAPA_MIN_MEDICIONES.valor)
    sheets = _read_xlsx_sheets_stdlib(xlsx_path)

    if "Depth data" not in sheets or "Auxilliary data" not in sheets:
        raise ValueError("El archivo NAPA debe contener las hojas 'Depth data' y 'Auxilliary data'.")

    aux_rows = sheets["Auxilliary data"]
    aux_hdr = [str(c or "").strip().lower() for c in aux_rows[0]]

    def _find_col(hdr: list[str], *candidates: str) -> int:
        for cand in candidates:
            c_low = cand.lower()
            for i, h in enumerate(hdr):
                if c_low in h:
                    return i
        return -1

    i_prov = _find_col(aux_hdr, "province")
    i_src = _find_col(aux_hdr, "source")
    i_stat_aux = _find_col(aux_hdr, "statioon", "station", "estation")
    i_lat = _find_col(aux_hdr, "lat")
    i_lon = _find_col(aux_hdr, "long", "lon")

    if min(i_stat_aux, i_lat, i_lon) < 0:
        raise ValueError("Faltan columnas esperadas (Statioon, Lat, Long) en 'Auxilliary data'.")

    wells_meta: dict[str, dict[str, Any]] = {}
    last_prov = ""
    last_src = ""
    for row in aux_rows[1:]:
        if i_prov >= 0 and i_prov < len(row) and row[i_prov] is not None and str(row[i_prov]).strip():
            last_prov = str(row[i_prov]).strip()
        if i_src >= 0 and i_src < len(row) and row[i_src] is not None and str(row[i_src]).strip():
            last_src = str(row[i_src]).strip()
        st_raw = row[i_stat_aux] if i_stat_aux < len(row) else None
        st_id = str(st_raw or "").strip()
        if not st_id:
            continue
        lat_v = _to_float_or_none(row[i_lat] if i_lat < len(row) else None)
        lon_v = _to_float_or_none(row[i_lon] if i_lon < len(row) else None)
        if lat_v is None or lon_v is None:
            continue
        wells_meta[st_id] = {
            "station": st_id,
            "province": last_prov,
            "source": last_src,
            "lat": lat_v,
            "lon": lon_v,
        }

    depth_rows = sheets["Depth data"]
    d_hdr = [str(c or "").strip().lower() for c in depth_rows[0]]
    i_est = _find_col(d_hdr, "estation", "station", "statioon")
    i_date = _find_col(d_hdr, "date")
    i_depth = _find_col(d_hdr, "depth")
    if min(i_est, i_date, i_depth) < 0:
        raise ValueError("Faltan columnas esperadas (Estation, Dates, Depth (m)) en 'Depth data'.")

    series_by_well: dict[str, list[dict[str, Any]]] = {}
    n_negative_surface = 0
    for row in depth_rows[1:]:
        st_id = str(row[i_est] if i_est < len(row) else "" or "").strip()
        if not st_id:
            continue
        depth_v = _to_float_or_none(row[i_depth] if i_depth < len(row) else None)
        if depth_v is None:
            continue
        iso_date = excel_serial_to_iso(row[i_date] if i_date < len(row) else None)
        is_surface = depth_v < 0.0
        if is_surface:
            n_negative_surface += 1
        series_by_well.setdefault(st_id, []).append({
            "date": iso_date,
            "depth_m": depth_v,
            "agua_en_superficie": is_surface,
        })

    wells_clean: list[dict[str, Any]] = []
    wells_region: list[dict[str, Any]] = []
    lat_lo, lat_hi = min(lat_bounds), max(lat_bounds)
    lon_lo, lon_hi = min(lon_bounds), max(lon_bounds)

    for st_id, meta in wells_meta.items():
        obs = series_by_well.get(st_id, [])
        if len(obs) < eff_min:
            continue
        depths = np.asarray([o["depth_m"] for o in obs], dtype=float)
        dates = sorted([o["date"] for o in obs if o.get("date")])
        n_surf = int(sum(1 for o in obs if o["agua_en_superficie"]))
        summary = {
            **meta,
            "n_mediciones": int(len(obs)),
            "n_agua_en_superficie": n_surf,
            "p10_m": round(float(np.percentile(depths, 10)), 3),
            "p50_m": round(float(np.percentile(depths, 50)), 3),
            "p90_m": round(float(np.percentile(depths, 90)), 3),
            "pct_menor_1m": round(float(np.count_nonzero(depths < 1.0)) * 100.0 / float(len(obs)), 1),
            "pct_menor_2m": round(float(np.count_nonzero(depths < 2.0)) * 100.0 / float(len(obs)), 1),
            "fecha_min": dates[0] if dates else None,
            "fecha_max": dates[-1] if dates else None,
        }
        wells_clean.append(summary)
        if lat_lo <= meta["lat"] <= lat_hi and lon_lo <= meta["lon"] <= lon_hi:
            wells_region.append(summary)

    return {
        "status": "ok",
        "citation": NAPA_CITATION,
        "min_mediciones": eff_min,
        "n_pozos_aux_con_coords": len(wells_meta),
        "n_pozos_limpios": len(wells_clean),
        "n_pozos_region": len(wells_region),
        "n_mediciones_agua_en_superficie": n_negative_surface,
        "region_bounds": {"lat": [lat_lo, lat_hi], "lon": [lon_lo, lon_hi]},
        "wells_clean": wells_clean,
        "wells_region": wells_region,
    }


def load_private_napa_status(*, read_dotenv: bool = False) -> dict[str, Any]:
    """Devuelve estado seguro de disponibilidad NAPA (``sin_dato`` si falta ``NAPA_XLSX_PATH``)."""
    xlsx_path = resolve_napa_xlsx_path(read_dotenv=read_dotenv)
    if xlsx_path is None:
        return {
            "status": "sin_dato",
            "nota": "sin dato (variable NAPA_XLSX_PATH no configurada)",
        }
    parsed = parse_napa_workbook(xlsx_path)
    return {
        "status": "ok",
        "n_pozos_limpios": parsed["n_pozos_limpios"],
        "n_pozos_region": parsed["n_pozos_region"],
        "n_mediciones_agua_en_superficie": parsed["n_mediciones_agua_en_superficie"],
        "citation": NAPA_CITATION,
    }


# D8 codes (geoprocessing/hydrology/flow.py): 1=E,2=SE,4=S,8=SW,16=W,32=NW,64=N,128=NE
_D8_OFFSETS: dict[int, tuple[int, int]] = {
    1: (0, 1),
    2: (1, 1),
    4: (1, 0),
    8: (1, -1),
    16: (0, -1),
    32: (-1, -1),
    64: (-1, 0),
    128: (-1, 1),
}


def compute_hand_grid(
    dem: Dem,
    *,
    stream_threshold_ha: float | None = None,
) -> np.ndarray:
    """Calcula HAND (Height Above Nearest Drainage, m) trazando D8 hacia el cauce más cercano."""
    eff_thr_ha = float(
        stream_threshold_ha if stream_threshold_ha is not None else SUPUESTO_NAPA_HAND_UMBRAL_CAUCE_HA.valor
    )
    z_orig = dem.z.astype(float)
    z_fill = priority_flood_fill(dem.z, eps=1e-4)
    d8_code, _, _, d8_area_m2 = d8_direction_and_accumulation(z_fill, dem.pixel)

    streams = np.isfinite(z_orig) & (d8_area_m2 >= eff_thr_ha * 10_000.0)
    rows, cols = z_orig.shape
    hand = np.full((rows, cols), np.nan, dtype=float)
    nearest_stream_z = np.full((rows, cols), np.nan, dtype=float)
    nearest_stream_z[streams] = z_orig[streams]

    for r in range(rows):
        for c in range(cols):
            if not np.isfinite(z_orig[r, c]):
                continue
            if np.isfinite(nearest_stream_z[r, c]):
                hand[r, c] = max(0.0, z_orig[r, c] - nearest_stream_z[r, c])
                continue
            path: list[tuple[int, int]] = []
            cr, cc = r, c
            found_z: float | None = None
            seen: set[tuple[int, int]] = set()
            while (cr, cc) not in seen:
                seen.add((cr, cc))
                path.append((cr, cc))
                if np.isfinite(nearest_stream_z[cr, cc]):
                    found_z = float(nearest_stream_z[cr, cc])
                    break
                code = int(d8_code[cr, cc])
                step = _D8_OFFSETS.get(code)
                if step is None:
                    found_z = float(z_orig[cr, cc])
                    break
                nr, nc = cr + step[0], cc + step[1]
                if not (0 <= nr < rows and 0 <= nc < cols) or not np.isfinite(z_orig[nr, nc]):
                    found_z = float(z_orig[cr, cc])
                    break
                cr, cc = nr, nc
            if found_z is not None:
                for pr, pc in path:
                    nearest_stream_z[pr, pc] = found_z
                    hand[pr, pc] = max(0.0, z_orig[pr, pc] - found_z)
    return hand


def fit_p50_vs_hand(hand_values: list[float], p50_values: list[float]) -> dict[str, Any]:
    """Ajuste lineal OLS de la mediana de napa ``P50 (m)`` en función de ``HAND (m)``."""
    x = np.asarray(hand_values, dtype=float)
    y = np.asarray(p50_values, dtype=float)
    valid = np.isfinite(x) & np.isfinite(y)
    xv = x[valid]
    yv = y[valid]
    n = int(xv.size)
    if n < 3 or float(np.std(xv)) <= 1e-9:
        return {"status": "insuficiente", "n": n, "r2": None, "intercept_a": None, "slope_b": None}

    slope_b, intercept_a = np.polyfit(xv, yv, 1)
    y_hat = intercept_a + slope_b * xv
    resid = yv - y_hat
    ss_res = float(np.sum(resid ** 2))
    ss_tot = float(np.sum((yv - np.mean(yv)) ** 2))
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0
    rmse = float(np.sqrt(np.mean(resid ** 2)))
    return {
        "status": "ok",
        "n": n,
        "intercept_a": round(float(intercept_a), 4),
        "slope_b": round(float(slope_b), 4),
        "r2": round(float(r2), 4),
        "rmse_m": round(rmse, 4),
        "residuos": {
            "min_m": round(float(np.min(resid)), 3),
            "p50_m": round(float(np.median(resid)), 3),
            "max_m": round(float(np.max(resid)), 3),
            "std_m": round(float(np.std(resid)), 3),
        },
    }


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def compute_global_pixel_key(
    lon: float,
    lat: float,
    *,
    dst_crs: str = "EPSG:32720",
    pixel_size_m: float = 30.0,
) -> tuple[str, int, int]:
    """Clave global de píxel de 30 m en grilla proyectada común (evita colisiones por recorte local)."""
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:4326", dst_crs, always_xy=True)
    x_u, y_u = tr.transform(lon, lat)
    return (dst_crs, math.floor(x_u / pixel_size_m), math.floor(y_u / pixel_size_m))


def cluster_wells_by_site(
    wells: list[dict[str, Any]],
    *,
    max_dist_km: float | None = None,
) -> list[dict[str, Any]]:
    """Agrupa pozos por cercanía (<= ``max_dist_km``, 5 km) y promedia los que comparten píxel 30 m."""
    eff_dist = float(max_dist_km if max_dist_km is not None else SUPUESTO_NAPA_RADIO_SITIO_KM.valor)
    n = len(wells)
    visited = [False] * n
    clusters: list[dict[str, Any]] = []

    for i in range(n):
        if visited[i]:
            continue
        queue = [i]
        visited[i] = True
        comp: list[dict[str, Any]] = []
        while queue:
            cur = queue.pop(0)
            w_cur = wells[cur]
            comp.append(w_cur)
            for j in range(n):
                if not visited[j]:
                    w_j = wells[j]
                    if _haversine_km(w_cur["lon"], w_cur["lat"], w_j["lon"], w_j["lat"]) <= eff_dist:
                        visited[j] = True
                        queue.append(j)

        # Agrupar pozos que caen realmente en el mismo píxel global de 30 m y promediar su P50
        by_pixel: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        no_pixel: list[dict[str, Any]] = []
        for w in comp:
            px_key = w.get("dem_pixel_key")
            if px_key is None:
                no_pixel.append(w)
            else:
                by_pixel.setdefault(px_key, []).append(w)

        distinct_wells: list[dict[str, Any]] = list(no_pixel)
        same_pixel_pairs: list[str] = []
        for px_key, grp in by_pixel.items():
            if len(grp) == 1:
                distinct_wells.append(grp[0])
                continue
            same_pixel_pairs.append(" / ".join(str(g["station"]) for g in grp))
            merged = dict(grp[0])
            merged["station"] = " + ".join(str(g["station"]) for g in grp)
            merged["p50_m"] = round(sum(float(g["p50_m"]) for g in grp) / len(grp), 3)
            for opt_k in ("pct_menor_1m", "pct_menor_2m", "hand_m", "dem_z_m"):
                vals = [float(g[opt_k]) for g in grp if g.get(opt_k) is not None]
                if vals:
                    merged[opt_k] = round(sum(vals) / len(vals), 3)
            distinct_wells.append(merged)

        sources = sorted({str(w.get("source") or "").strip() for w in comp if w.get("source")})
        clusters.append({
            "sitio_id": len(clusters) + 1,
            "sources": sources,
            "n_pozos_bruto": len(comp),
            "n_pozos_distintos": len(distinct_wells),
            "pares_mismo_pixel": same_pixel_pairs,
            "wells": distinct_wells,
        })
    return clusters


def _transect_group_key(w: dict[str, Any]) -> str | None:
    st_u = str(w.get("station") or "").strip().upper()
    src_u = str(w.get("source") or "").strip().upper()
    for prefix in ("BE-", "GO-", "SJ-"):
        if st_u.startswith(prefix):
            return prefix
    if "CONSUELO" in src_u or "CONSUELO" in st_u:
        if len(st_u) >= 2 and st_u[1:].isdigit():
            return f"CONSUELO_{st_u[0]}"
    return None


def compute_within_site_pairs(
    sites: list[dict[str, Any]],
    *,
    max_pair_dist_km: float = 1.0,
) -> dict[str, Any]:
    """Calcula ΔP50 vs ΔHAND solo en pares de una misma transecta o separados por <= 1 km."""
    pair_rows: list[dict[str, Any]] = []
    for site in sites:
        ws = [w for w in site.get("wells", []) if w.get("hand_m") is not None and w.get("p50_m") is not None]
        for idx_a in range(len(ws)):
            for idx_b in range(idx_a + 1, len(ws)):
                wa, wb = ws[idx_a], ws[idx_b]
                dist_km = _haversine_km(wa["lon"], wa["lat"], wb["lon"], wb["lat"])
                ta, tb = _transect_group_key(wa), _transect_group_key(wb)
                same_transect = (ta is not None and ta == tb)
                if not same_transect and dist_km > max_pair_dist_km:
                    continue
                ha, hb = float(wa["hand_m"]), float(wb["hand_m"])
                if abs(hb - ha) <= 1e-6:
                    continue
                if ha < hb:
                    low_w, high_w = wa, wb
                else:
                    low_w, high_w = wb, wa
                d_hand = float(high_w["hand_m"]) - float(low_w["hand_m"])
                d_p50 = float(high_w["p50_m"]) - float(low_w["p50_m"])
                pair_rows.append({
                    "bajo": str(low_w["station"]),
                    "loma": str(high_w["station"]),
                    "dist_km": round(dist_km, 3),
                    "misma_transecta": same_transect,
                    "delta_hand_m": round(d_hand, 2),
                    "delta_p50_m": round(d_p50, 3),
                    "delta_p50_por_m_hand": round(d_p50 / d_hand, 3),
                })

    if not pair_rows:
        return {"status": "insuficiente", "n_pares": 0}

    slopes = sorted(p["delta_p50_por_m_hand"] for p in pair_rows)
    deltas = sorted(p["delta_p50_m"] for p in pair_rows)
    concordantes = sum(1 for p in pair_rows if p["delta_p50_m"] > 0)
    return {
        "status": "ok",
        "n_pares": len(pair_rows),
        "pares_concordantes": concordantes,
        "pct_concordantes": round(100.0 * concordantes / len(pair_rows), 1),
        "mediana_delta_p50_por_m_hand": round(float(np.median(slopes)), 3),
        "rango_delta_p50_por_m_hand": [slopes[0], slopes[-1]],
        "mediana_delta_p50_m": round(float(np.median(deltas)), 3),
        "rango_delta_p50_m": [deltas[0], deltas[-1]],
    }


def fit_within_site_hand(
    sites: list[dict[str, Any]],
    *,
    y_key: str = "p50_m",
) -> dict[str, Any]:
    """Modelo con efecto de sitio ``Y = a_sitio + b · HAND`` (regresión fija dentro de sitio + IC 95 %)."""
    x_tildes: list[np.ndarray] = []
    y_tildes: list[np.ndarray] = []
    n_sites_used = 0
    n_wells_used = 0

    for site in sites:
        ws = [w for w in site.get("wells", []) if w.get("hand_m") is not None and w.get(y_key) is not None]
        if len(ws) < 2:
            continue
        xs = np.asarray([float(w["hand_m"]) for w in ws], dtype=float)
        ys = np.asarray([float(w[y_key]) for w in ws], dtype=float)
        if float(np.std(xs)) <= 1e-9:
            continue
        x_tildes.append(xs - float(np.mean(xs)))
        y_tildes.append(ys - float(np.mean(ys)))
        n_sites_used += 1
        n_wells_used += len(ws)

    if n_sites_used == 0 or n_wells_used < n_sites_used + 2:
        return {
            "status": "insuficiente",
            "y_key": y_key,
            "n_pozos": n_wells_used,
            "n_sitios": n_sites_used,
            "slope_b": None,
            "ic_95": None,
            "r2_within": None,
        }

    xt = np.concatenate(x_tildes)
    yt = np.concatenate(y_tildes)
    sxx = float(np.sum(xt ** 2))
    if sxx <= 1e-12:
        return {
            "status": "insuficiente",
            "y_key": y_key,
            "n_pozos": n_wells_used,
            "n_sitios": n_sites_used,
            "slope_b": None,
            "ic_95": None,
            "r2_within": None,
        }

    b = float(np.sum(xt * yt)) / sxx
    resid = yt - b * xt
    df = max(1, n_wells_used - n_sites_used - 1)
    se_b = math.sqrt((float(np.sum(resid ** 2)) / float(df)) / sxx)
    # t_critico conservador (1.96 para df grande, ~2.09 para df~20, aproximado vía Cornish-Fisher)
    t_crit = 1.96 + (2.372 / max(1, df))
    ci_lo = b - t_crit * se_b
    ci_hi = b + t_crit * se_b
    syy = float(np.sum(yt ** 2))
    r2_within = (1.0 - float(np.sum(resid ** 2)) / syy) if syy > 0 else 0.0

    return {
        "status": "ok",
        "y_key": y_key,
        "n_pozos": n_wells_used,
        "n_sitios": n_sites_used,
        "slope_b": round(b, 4),
        "se_b": round(se_b, 4),
        "ic_95": [round(ci_lo, 4), round(ci_hi, 4)],
        "r2_within": round(r2_within, 4),
        "rmse": round(float(np.sqrt(np.mean(resid ** 2))), 4),
    }


def _fmt_es_num(val: float, decimals: int = 2) -> str:
    return f"{val:.{decimals}f}".replace(".", ",")


_NAPA_WELL_COORDS_CACHE: dict[tuple[str, float], list[tuple[float, float]]] = {}


def nearest_napa_well_distance_km(
    lon: float,
    lat: float,
    *,
    wells: list[dict[str, Any]] | None = None,
    read_dotenv: bool = False,
) -> float | None:
    """Calcula la distancia (km) al pozo NAPA más cercano desde ``NAPA_XLSX_PATH`` (o ``wells`` en tests).

    Si ``NAPA_XLSX_PATH`` no está configurada ni se pasan pozos sintéticos, retorna ``None`` (nunca fija).
    """
    coords: list[tuple[float, float]] = []
    if wells is not None:
        coords = [
            (float(w["lon"]), float(w["lat"]))
            for w in wells
            if w.get("lon") is not None and w.get("lat") is not None
        ]
    else:
        xlsx_path = resolve_napa_xlsx_path(read_dotenv=read_dotenv)
        if xlsx_path is None:
            return None
        cache_key = (str(xlsx_path), xlsx_path.stat().st_mtime)
        if cache_key not in _NAPA_WELL_COORDS_CACHE:
            parsed = parse_napa_workbook(xlsx_path)
            _NAPA_WELL_COORDS_CACHE[cache_key] = [
                (float(w["lon"]), float(w["lat"])) for w in parsed.get("wells_region", [])
            ]
        coords = _NAPA_WELL_COORDS_CACHE[cache_key]

    if not coords:
        return None
    return round(min(_haversine_km(float(lon), float(lat), w_lon, w_lat) for w_lon, w_lat in coords), 1)


def format_f_napa_relative_indicator(
    delta_hand_m: float | None,
    *,
    nearest_well_km: float | None = None,
) -> dict[str, Any]:
    """Genera el texto informativo relativo de F_napa por lote según clases de ΔHAND (#40, D-013).

    Nunca cierra la banda de incertidumbre de la spec 036 (``cierra_banda_spec036 = False``).
    """
    if nearest_well_km is not None and math.isfinite(float(nearest_well_km)):
        extrap_tag = f"extrapolado — pozo NAPA más cercano a {_fmt_es_num(float(nearest_well_km), 1)} km del lote (D-013)"
    else:
        extrap_tag = "extrapolado — distancia a pozo NAPA sin dato (NAPA_XLSX_PATH no configurada, D-013)"
    if delta_hand_m is None or not math.isfinite(float(delta_hand_m)):
        return {
            "estado": "sin_dato",
            "cierra_banda_spec036": False,
            "delta_hand_m": None,
            "clase_delta_hand": None,
            "nearest_well_km": round(float(nearest_well_km), 1) if nearest_well_km is not None else None,
            "texto": f"sin dato de desnivel HAND en el lote; {extrap_tag}.",
        }

    dh = max(0.0, float(delta_hand_m))
    umbral_dem = float(SUPUESTO_NAPA_DELTA_HAND_UMBRAL_DEM_M.valor)
    if dh < umbral_dem:
        return {
            "estado": "bajo_error_dem",
            "cierra_banda_spec036": False,
            "delta_hand_m": round(dh, 2),
            "clase_delta_hand": f"< {_fmt_es_num(umbral_dem, 2)} m",
            "nearest_well_km": round(float(nearest_well_km), 1) if nearest_well_km is not None else None,
            "texto": (
                f"desnivel menor al error del DEM ({_fmt_es_num(umbral_dem, 2)} m, D-012); "
                f"no se puede inferir diferencia de napa respecto de la loma; {extrap_tag}."
            ),
        }

    clases = SUPUESTO_NAPA_CLASES_DELTA_HAND.valor
    matched = None
    for row in clases:
        lo = float(row["min_m"])
        hi = row["max_m"]
        if dh >= lo and (hi is None or dh < float(hi)):
            matched = row
            break
    if matched is None:
        matched = clases[-1]

    med_str = _fmt_es_num(float(matched["mediana_m"]), 2)
    p25_str = _fmt_es_num(float(matched["p25_m"]), 2)
    p75_str = _fmt_es_num(float(matched["p75_m"]), 2)
    conc_str = _fmt_es_num(float(matched["pct_concordantes"]), 1)
    clase_str = str(matched["clase"])
    n_pares = int(matched["n_pares"])

    texto = (
        f"en bajos {clase_str} m por debajo de la loma, la napa suele estar {med_str} m más arriba "
        f"(rango P25–P75: {p25_str} a {p75_str} m), según {n_pares} pares de la región "
        f"({conc_str} % concordantes; la clase 1,0–2,0 m presenta mediana menor que 0,48–1,0 m "
        f"—no es monótona—, por lo que se informa el rango completo y el % concordantes, no solo la mediana); "
        f"{extrap_tag}."
    )
    return {
        "estado": "informativo",
        "cierra_banda_spec036": False,
        "delta_hand_m": round(dh, 2),
        "clase_delta_hand": f"{clase_str} m",
        "n_pares": n_pares,
        "mediana_delta_p50_m": float(matched["mediana_m"]),
        "p25_m": float(matched["p25_m"]),
        "p75_m": float(matched["p75_m"]),
        "pct_concordantes": float(matched["pct_concordantes"]),
        "nearest_well_km": round(float(nearest_well_km), 1) if nearest_well_km is not None else None,
        "texto": texto,
    }
