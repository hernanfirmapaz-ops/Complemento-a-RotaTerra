"""Vías de escurrimiento, fill-and-spill de cubetas vecinas, alcantarillas y flujo perimetral (Spec 032 Parte 2 / Issue #114)."""

from __future__ import annotations

import logging
import math
import os
from typing import Any

import numpy as np
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from geoprocessing.hydrology.flow import D8_TABLE
from geoprocessing.supuestos import (
    SUPUESTO_ALCANTARILLA_ANCHO_MAX_CELDAS,
    SUPUESTO_CAMINO_ALTURA_TERRAPLEN_M,
    SUPUESTO_CAUCE_AREA_APORTE_MIN_HA,
    SUPUESTO_CAUCE_RADIO_PROXIMIDAD_M,
    SUPUESTO_PIPING_PROFUNDIDAD_NAPA_MAX_M,
    SUPUESTO_PIPING_TENSION_CORTE_CRITICA_N_M2,
)

logger = logging.getLogger(__name__)

D8_OFFSETS = {code: (dr, dc) for dr, dc, code, *_ in D8_TABLE}

IGN_WFS_URL = "https://wms.ign.gob.ar/geoserver/ows"
IGN_HYDRO_LAYERS = (
    "ign:lineas_de_aguas_continentales_perenne",
    "ign:lineas_de_aguas_continentales_intermitentes",
)
JRC_OCCURRENCE_BASE_URL = "https://storage.googleapis.com/global-surface-water/downloads2021/occurrence"


def fetch_ign_hydrography_lines(
    bbox_wgs84: tuple[float, float, float, float],
    timeout_sec: float = 10.0,
) -> list[dict[str, Any]] | None:
    """Descarga líneas hidrográficas oficiales del WFS del IGN para el recorte (lote + cuenca).

    Capas verificadas vía GetCapabilities:
    - ign:lineas_de_aguas_continentales_perenne
    - ign:lineas_de_aguas_continentales_intermitentes
    Retorna None si el servicio no responde o falla la red (distinto de [] cuando no hay cauces).
    """
    from geoprocessing.net import client

    min_lon, min_lat, max_lon, max_lat = bbox_wgs84
    features: list[dict[str, Any]] = []
    any_ok = False

    try:
        with client(timeout=timeout_sec) as cl:
            for layer in IGN_HYDRO_LAYERS:
                params = {
                    "service": "WFS",
                    "version": "1.1.0",
                    "request": "GetFeature",
                    "typeName": layer,
                    "outputFormat": "application/json",
                    "srsName": "EPSG:4326",
                    "bbox": f"{min_lon:.6f},{min_lat:.6f},{max_lon:.6f},{max_lat:.6f},EPSG:4326",
                }
                resp = cl.get(IGN_WFS_URL, params=params)
                if resp.status_code == 200:
                    data = resp.json()
                    feats = data.get("features", [])
                    if isinstance(feats, list):
                        features.extend(feats)
                        any_ok = True
                else:
                    logger.warning("IGN WFS (%s) respondió HTTP %s", layer, resp.status_code)
    except Exception as exc:
        logger.warning("No se pudo consultar hidrografía oficial IGN WFS: %s", exc)
        return None

    return features if any_ok else None


def _jrc_tile_name(lon: float, lat: float) -> str:
    """Devuelve el nombre de tesela 10°x10° de JRC Global Surface Water (esquina superior izquierda)."""
    lon_w = math.floor(lon / 10.0) * 10
    lat_n = math.ceil(lat / 10.0) * 10
    ew = "W" if lon_w < 0 else "E"
    ns = "S" if lat_n < 0 else "N"
    return f"occurrence_{abs(lon_w)}{ew}_{abs(lat_n)}{ns}v1_4_2021.tif"


def fetch_jrc_occurrence_grid(
    dem: Any,
    timeout_sec: float = 10.0,
) -> np.ndarray | None:
    """Descarga y reproyecta a la grilla del DEM el ráster de ocurrencia histórica JRC (1984-2021).

    Retorna None si el entorno está sin red (ej. GDAL_HTTP_ENABLED=NO) o la tesela no está accesible.
    """
    if os.environ.get("GDAL_HTTP_ENABLED", "").upper() == "NO":
        return None

    try:
        import rasterio
        from rasterio.transform import array_bounds
        from rasterio.warp import Resampling, reproject

        from geoprocessing.crs import WGS84, to_crs

        left, bottom, right, top = array_bounds(dem.z.shape[0], dem.z.shape[1], dem.transform)
        lons, lats = to_crs([left, right], [bottom, top], dem.crs, WGS84)
        c_lon = 0.5 * (lons[0] + lons[1])
        c_lat = 0.5 * (lats[0] + lats[1])
        tile_url = f"/vsicurl/{JRC_OCCURRENCE_BASE_URL}/{_jrc_tile_name(c_lon, c_lat)}"

        dst = np.full(dem.z.shape, np.nan, dtype=float)
        with rasterio.Env(GDAL_HTTP_TIMEOUT=str(int(timeout_sec)), GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
            with rasterio.open(tile_url) as src:
                reproject(
                    source=rasterio.band(src, 1),
                    destination=dst,
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=dem.transform,
                    dst_crs=dem.crs,
                    resampling=Resampling.nearest,
                    dst_nodata=np.nan,
                )
        return dst
    except Exception as exc:
        logger.warning("No se pudo obtener ocurrencia histórica de agua JRC: %s", exc)
        return None


def _dilate_boolean_mask(mask: np.ndarray, radius_cells: int) -> np.ndarray:
    """Dilata una máscara booleana en vecindad cuadrada de radio `radius_cells` sin dependencias externas."""
    if radius_cells <= 0:
        return mask.copy()
    alto, ancho = mask.shape
    out = mask.copy()
    for dr in range(-radius_cells, radius_cells + 1):
        for dc in range(-radius_cells, radius_cells + 1):
            if dr == 0 and dc == 0:
                continue
            r_src_start = max(0, -dr)
            r_src_end = min(alto, alto - dr)
            c_src_start = max(0, -dc)
            c_src_end = min(ancho, ancho - dc)
            r_dst_start = max(0, dr)
            r_dst_end = min(alto, alto + dr)
            c_dst_start = max(0, dc)
            c_dst_end = min(ancho, ancho + dc)
            out[r_dst_start:r_dst_end, c_dst_start:c_dst_end] |= mask[
                r_src_start:r_src_end, c_src_start:c_src_end
            ]
    return out


def detect_lot_in_flowpath(
    area_m2: np.ndarray,
    mascara_lote: np.ndarray,
    slope_pct: np.ndarray | None = None,
    pixel_size_m: float = 30.0,
    min_area_ha: float | None = None,
    proximity_m: float | None = None,
    lot_geom_wgs84: BaseGeometry | dict[str, Any] | None = None,
    ign_hydrography_lines: list[dict[str, Any]] | None = None,
    jrc_occurrence_grid: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evalúa si el lote está emplazado sobre una vía de escurrimiento concentrada (Spec 032 §3).

    Combina:
    1. Área acumulada topográfica >= SUPUESTO_CAUCE_AREA_APORTE_MIN_HA (50 ha) dentro del lote o <= 60 m.
    2. Cruce opcional con líneas hidrográficas oficiales IGN (`ign:linea_hidrografica`).
    3. Superposición opcional con ocurrencia histórica de agua superficial JRC (1984-2024).
    """
    thr_ha = float(min_area_ha) if min_area_ha is not None else float(SUPUESTO_CAUCE_AREA_APORTE_MIN_HA.valor)
    prox_m = float(proximity_m) if proximity_m is not None else float(SUPUESTO_CAUCE_RADIO_PROXIMIDAD_M.valor)
    radius_cells = max(0, int(round(prox_m / max(1.0, float(pixel_size_m)))))

    area_ha = np.where(np.isfinite(area_m2), area_m2 / 10_000.0, 0.0)
    search_mask = _dilate_boolean_mask(mascara_lote, radius_cells)

    flowpath_cells_search = search_mask & (area_ha >= thr_ha)
    flowpath_cells_in_field = mascara_lote & (area_ha >= thr_ha)

    topo_in_flowpath = bool(np.any(flowpath_cells_search))
    max_area_ha = round(float(area_ha[search_mask].max()), 2) if np.any(search_mask) else 0.0
    n_in_field = int(np.count_nonzero(flowpath_cells_in_field))
    length_in_field_m = round(n_in_field * float(pixel_size_m), 1)

    mean_slope_pct: float | None = None
    if n_in_field > 0 and slope_pct is not None:
        valid_slopes = slope_pct[flowpath_cells_in_field & np.isfinite(slope_pct)]
        if valid_slopes.size > 0:
            mean_slope_pct = round(float(valid_slopes.mean()), 3)

    # Cruce con red hidrográfica IGN (en grados WGS84, 60 m ~ 0.00054 deg)
    cauce_ign_name: str | None = None
    alerta_ign: str | None = None
    if lot_geom_wgs84 is not None and ign_hydrography_lines:
        poly = shape(lot_geom_wgs84) if isinstance(lot_geom_wgs84, dict) else lot_geom_wgs84
        search_poly = poly.buffer(prox_m / 111_000.0)
        for feat in ign_hydrography_lines:
            geom_raw = feat.get("geometry", feat) if isinstance(feat, dict) else feat
            line_geom = shape(geom_raw) if isinstance(geom_raw, dict) else geom_raw
            if search_poly.intersects(line_geom):
                props = feat.get("properties", {}) if isinstance(feat, dict) else {}
                cauce_ign_name = str(
                    props.get("fna")
                    or props.get("nam")
                    or props.get("nombre")
                    or props.get("name")
                    or "Sin nombre"
                )
                alerta_ign = (
                    f"ALERTA: El lote intercepta el cauce hidrológico oficial '{cauce_ign_name}' (IGN)."
                )
                break

    # Persistencia histórica JRC (0..100 %)
    jrc_max_pct: float | None = None
    jrc_cells = 0
    if jrc_occurrence_grid is not None and jrc_occurrence_grid.shape == mascara_lote.shape:
        jrc_in = jrc_occurrence_grid[mascara_lote & np.isfinite(jrc_occurrence_grid)]
        if jrc_in.size > 0:
            jrc_max_pct = round(float(jrc_in.max()), 1)
            jrc_cells = int(np.count_nonzero(jrc_in >= 10.0))

    has_ign = ign_hydrography_lines is not None
    has_jrc = jrc_occurrence_grid is not None
    if has_ign and has_jrc:
        cruce_ign_jrc_estado = "completo"
    elif has_ign or has_jrc:
        cruce_ign_jrc_estado = "parcial (sin JRC)" if has_ign else "parcial (sin IGN)"
    else:
        cruce_ign_jrc_estado = "sin cruce IGN/JRC"

    in_flowpath = topo_in_flowpath or (cauce_ign_name is not None)

    return {
        "lote_en_via_de_escurrimiento": in_flowpath,
        "deteccion_topografica": topo_in_flowpath,
        "umbral_area_aporte_ha": thr_ha,
        "max_area_aporte_ha": max_area_ha,
        "longitud_cauce_interno_m": length_in_field_m,
        "pendiente_media_cauce_pct": mean_slope_pct,
        "cauce_ign_coincidente": cauce_ign_name,
        "alerta_ign": alerta_ign,
        "jrc_max_occurrence_pct": jrc_max_pct,
        "jrc_water_cells_in_field": jrc_cells,
        "cruce_ign_jrc_estado": cruce_ign_jrc_estado,
    }


def compute_upstream_fill_and_spill(
    upstream_depressions: list[Any],
    upstream_runoff_m3: float,
) -> dict[str, Any]:
    """Simula la retención en cascada (fill-and-spill) de cubetas vecinas aguas arriba (Spec 032 §4.1).

    Ordena las cubetas de aguas arriba hacia aguas abajo (mayor a menor cota cuando está disponible)
    y propaga el llenado en cadena: cada cubeta retiene hasta su capacidad y transfiere el excedente
    a la siguiente hasta llegar al lote.
    """
    runoff = max(0.0, float(upstream_runoff_m3))

    parsed: list[tuple[float, float, int | str | None]] = []
    for idx, d in enumerate(upstream_depressions):
        if isinstance(d, dict):
            vol = float(d.get("volume_m3", 0.0))
            elev = d.get("spill_elevation_m", d.get("min_elevation_m"))
            dep_id = d.get("id", idx + 1)
        else:
            vol = float(getattr(d, "volume_m3", 0.0))
            min_el = getattr(d, "min_elevation_m", None)
            max_dp = getattr(d, "max_depth_m", 0.0)
            elev = (float(min_el) + float(max_dp)) if min_el is not None else None
            dep_id = getattr(d, "id", idx + 1)

        if vol > 0.0 and np.isfinite(vol):
            sort_elev = float(elev) if elev is not None and np.isfinite(float(elev)) else -float(idx)
            parsed.append((sort_elev, vol, dep_id))

    # Ordenar de arriba hacia abajo (mayor cota primero)
    parsed.sort(key=lambda item: item[0], reverse=True)

    total_storage = float(sum(v for _, v, _ in parsed))
    remaining_flow = runoff
    retained_total = 0.0
    filled_count = 0
    cascade_detail: list[dict[str, Any]] = []

    for _, vol, dep_id in parsed:
        retained_here = min(remaining_flow, vol)
        spill_here = max(0.0, remaining_flow - vol)
        retained_total += retained_here
        if remaining_flow >= vol:
            filled_count += 1
        cascade_detail.append({
            "id": dep_id,
            "capacidad_m3": round(vol, 1),
            "retenido_m3": round(retained_here, 1),
            "desborde_m3": round(spill_here, 1),
            "colmada": remaining_flow >= vol,
        })
        remaining_flow = spill_here

    spill = remaining_flow
    phase = "llenado" if spill <= 0.0 else "desborde"

    return {
        "fase": phase,
        "cubetas_vecinas_count": len(parsed),
        "cubetas_vecinas_colmadas": filled_count,
        "capacidad_almacenamiento_m3": round(total_storage, 1),
        "escurrimiento_entrante_cubetas_m3": round(runoff, 1),
        "volumen_retenido_cubetas_m3": round(retained_total, 1),
        "volumen_desborde_hacia_lote_m3": round(spill, 1),
        "fraccion_desborde": round(spill / runoff, 4) if runoff > 0.0 else 0.0,
        "detalle_cascada": cascade_detail,
    }


def apply_roads_and_culverts(
    z: np.ndarray,
    road_mask: np.ndarray | None = None,
    culvert_cells: list[tuple[int, int]] | None = None,
    road_embankment_m: float | None = None,
    culvert_cut_m: float | None = None,
    max_culvert_width_cells: int | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Modela terraplenes viales/caminos y aperturas focalizadas de alcantarillas (Spec 032 §5).

    - El camino eleva la cota del terreno en `road_embankment_m` (represando hasta overtopping).
    - Cada alcantarilla ejecuta una apertura focalizada limitada estrictamente a `max_culvert_width_cells`
      (<= 2 celdas por defecto), preservando el albardón lateral.
    """
    emb_m = float(road_embankment_m) if road_embankment_m is not None else float(SUPUESTO_CAMINO_ALTURA_TERRAPLEN_M.valor)
    cut_m = float(culvert_cut_m) if culvert_cut_m is not None else emb_m
    max_w = (
        int(max_culvert_width_cells)
        if max_culvert_width_cells is not None
        else int(SUPUESTO_ALCANTARILLA_ANCHO_MAX_CELDAS.valor)
    )

    z_out = z.astype(float, copy=True)
    alto, ancho = z_out.shape

    road_count = 0
    if road_mask is not None and road_mask.shape == z_out.shape:
        valid_road = road_mask & np.isfinite(z_out)
        z_out[valid_road] += emb_m
        road_count = int(np.count_nonzero(valid_road))

    opened_culverts: list[dict[str, int]] = []
    if culvert_cells:
        # Limitar el ancho de apertura a max_w celdas (ej. 1 celda puntual o 2 adyacentes)
        span = max(1, max_w)
        for r0, c0 in culvert_cells:
            if not (0 <= r0 < alto and 0 <= c0 < ancho) or not np.isfinite(z_out[r0, c0]):
                continue
            # Abrir la celda central y como máximo (span - 1) celda contigua en el eje del cruce
            cells_to_open = [(r0, c0)]
            if span >= 2 and c0 + 1 < ancho and road_mask is not None and road_mask[r0, c0 + 1]:
                cells_to_open.append((r0, c0 + 1))
            elif span >= 2 and r0 + 1 < alto and road_mask is not None and road_mask[r0 + 1, c0]:
                cells_to_open.append((r0 + 1, c0))

            for r, c in cells_to_open[:span]:
                if np.isfinite(z_out[r, c]):
                    z_out[r, c] -= cut_m
            opened_culverts.append({"row": int(r0), "col": int(c0), "width_cells": len(cells_to_open[:span])})

    return z_out, {
        "road_cells_count": road_count,
        "road_embankment_m": emb_m,
        "culverts_opened_count": len(opened_culverts),
        "culvert_cut_m": cut_m,
        "max_culvert_width_cells": max_w,
        "culverts": opened_culverts,
    }


def _classify_perimeter_sector(
    r: int,
    c: int,
    centroid_r: float,
    centroid_c: float,
) -> str:
    """Clasifica una celda del borde del lote en Alambrado Norte/Sur/Este/Oeste."""
    dr = r - centroid_r  # negativo = Norte (fila menor)
    dc = c - centroid_c  # positivo = Este (columna mayor)
    if abs(dr) >= abs(dc):
        return "Alambrado Norte" if dr <= 0 else "Alambrado Sur"
    return "Alambrado Este" if dc >= 0 else "Alambrado Oeste"


def compute_perimeter_inflow_by_sector(
    mascara_lote: np.ndarray,
    d8_code: np.ndarray,
    d8_area_m2: np.ndarray,
    runoff_depth_m: float = 0.03,
    pixel_size_m: float = 30.0,
    dem_transform: Any | None = None,
    dem_crs: Any | None = None,
) -> dict[str, Any]:
    """Calcula el volumen de agua que entra y sale por cada tramo del perímetro del lote (Spec 032 §7).

    Garantiza balance de masa topológico D8: cada celda externa que vierte directamente sobre
    una celda del lote aporta `d8_area_m2[r_out, c_out] * runoff_depth_m`.
    """
    alto, ancho = mascara_lote.shape
    lot_rs, lot_cs = np.nonzero(mascara_lote)
    if lot_rs.size == 0:
        return {
            "volumen_ingresante_externo_m3": 0.0,
            "volumen_saliente_m3": 0.0,
            "volumen_lluvia_directa_lote_m3": 0.0,
            "volumen_por_tramo_borde": {
                "Alambrado Norte": 0.0,
                "Alambrado Sur": 0.0,
                "Alambrado Este": 0.0,
                "Alambrado Oeste": 0.0,
            },
            "puntos_ingreso_perimetro": [],
            "puntos_egreso_perimetro": [],
        }

    centroid_r = float(lot_rs.mean())
    centroid_c = float(lot_cs.mean())
    cell_area_m2 = float(pixel_size_m * pixel_size_m)
    runoff_m = max(0.0, float(runoff_depth_m))

    sector_inflow: dict[str, float] = {
        "Alambrado Norte": 0.0,
        "Alambrado Sur": 0.0,
        "Alambrado Este": 0.0,
        "Alambrado Oeste": 0.0,
    }
    entry_points: list[dict[str, Any]] = []
    exit_points: list[dict[str, Any]] = []

    def _cell_lonlat(row_idx: int, col_idx: int) -> list[float] | None:
        if dem_transform is None or dem_crs is None:
            return None
        try:
            from geoprocessing.crs import WGS84, to_crs

            x, y = dem_transform @ (col_idx + 0.5, row_idx + 0.5)
            lons, lats = to_crs([x], [y], dem_crs, WGS84)
            return [round(float(lats[0]), 6), round(float(lons[0]), 6)]
        except Exception as exc:
            logger.warning("No se pudo proyectar celda (%s, %s) a WGS84: %s", row_idx, col_idx, exc)
            return None

    # 1. Celdas externas que vierten hacia el lote
    ext_rs, ext_cs = np.nonzero(~mascara_lote)
    for r, c in zip(ext_rs.tolist(), ext_cs.tolist()):
        code = int(d8_code[r, c])
        offset = D8_OFFSETS.get(code)
        if offset is None:
            continue
        nr, nc = r + offset[0], c + offset[1]
        if 0 <= nr < alto and 0 <= nc < ancho and mascara_lote[nr, nc]:
            area_ext = float(d8_area_m2[r, c]) if np.isfinite(d8_area_m2[r, c]) else cell_area_m2
            vol_m3 = area_ext * runoff_m
            sector = _classify_perimeter_sector(nr, nc, centroid_r, centroid_c)
            sector_inflow[sector] += vol_m3
            entry_points.append({
                "row": nr,
                "col": nc,
                "sector": sector,
                "area_aporte_ha": round(area_ext / 10_000.0, 2),
                "volumen_m3": round(vol_m3, 1),
                "coordenadas": _cell_lonlat(nr, nc),
            })

    # 2. Celdas del lote que vierten hacia afuera (egreso)
    total_exit_m3 = 0.0
    for r, c in zip(lot_rs.tolist(), lot_cs.tolist()):
        code = int(d8_code[r, c])
        offset = D8_OFFSETS.get(code)
        if offset is None:
            continue
        nr, nc = r + offset[0], c + offset[1]
        if not (0 <= nr < alto and 0 <= nc < ancho) or not mascara_lote[nr, nc]:
            area_out = float(d8_area_m2[r, c]) if np.isfinite(d8_area_m2[r, c]) else cell_area_m2
            vol_out = area_out * runoff_m
            total_exit_m3 += vol_out
            sector = _classify_perimeter_sector(r, c, centroid_r, centroid_c)
            exit_points.append({
                "row": r,
                "col": c,
                "sector": sector,
                "volumen_total_salida_m3": round(vol_out, 1),
                "coordenadas": _cell_lonlat(r, c),
            })

    entry_points.sort(key=lambda x: x["volumen_m3"], reverse=True)
    exit_points.sort(key=lambda x: x["volumen_total_salida_m3"], reverse=True)

    for idx, pt in enumerate(entry_points[:10], start=1):
        pt["id"] = f"IN-{idx:02d}"
    for idx, pt in enumerate(exit_points[:10], start=1):
        pt["id"] = f"OUT-{idx:02d}"

    total_in_m3 = sum(sector_inflow.values())
    direct_rain_m3 = int(lot_rs.size) * cell_area_m2 * runoff_m

    return {
        "volumen_ingresante_externo_m3": round(total_in_m3, 1),
        "volumen_saliente_m3": round(total_exit_m3, 1),
        "volumen_lluvia_directa_lote_m3": round(direct_rain_m3, 1),
        "volumen_por_tramo_borde": {k: round(v, 1) for k, v in sector_inflow.items()},
        "puntos_ingreso_perimetro": entry_points[:10],
        "puntos_egreso_perimetro": exit_points[:10],
    }


def compute_channel_velocity_and_shear_stress(
    depth_m: np.ndarray,
    slope_m_m: np.ndarray,
    channel_mask: np.ndarray | None = None,
    manning_n: float = 0.035,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Calcula velocidad (Manning) y tensión de corte hidráulica en cauces (Spec 032 §6.1).

    - Velocidad: V = (1/n) * h^(2/3) * S^(1/2)
    - Tensión de corte: tau = gamma_w * h * S, con gamma_w = 9810 N/m^3.
    """
    gamma_w = 9810.0
    n_eff = max(0.01, float(manning_n))
    h = np.where(np.isfinite(depth_m) & (depth_m > 0.0), depth_m, 0.0)
    s = np.where(np.isfinite(slope_m_m) & (slope_m_m > 0.0), slope_m_m, 0.0)

    velocity = np.where(h > 0.0, (1.0 / n_eff) * (h ** (2.0 / 3.0)) * np.sqrt(s), 0.0)
    shear_n_m2 = gamma_w * h * s

    eval_mask = (channel_mask & (h > 0.0)) if channel_mask is not None else (h > 0.0)
    if not np.any(eval_mask):
        return velocity, shear_n_m2, {
            "max_velocity_m_s": 0.0,
            "max_shear_stress_n_m2": 0.0,
            "channel_cells_evaluated": 0,
        }

    return velocity, shear_n_m2, {
        "max_velocity_m_s": round(float(velocity[eval_mask].max()), 3),
        "max_shear_stress_n_m2": round(float(shear_n_m2[eval_mask].max()), 2),
        "channel_cells_evaluated": int(np.count_nonzero(eval_mask)),
    }


def assess_new_river_piping_risk(
    max_shear_stress_n_m2: float,
    max_area_aporte_ha: float | None,
    water_table_depth_m: float | None = None,
    is_loess_piedemonte: bool = False,
    critical_shear_n_m2: float | None = None,
    critical_water_table_m: float | None = None,
) -> dict[str, Any]:
    """Evalúa susceptibilidad a formación de 'Ríos Nuevos' por tubificación/piping (Spec 032 §6).

    Vinculada a Issue #40 (napa freática) y Contreras, Santoni & Jobbágy (2013).
    """
    tau_crit = (
        float(critical_shear_n_m2)
        if critical_shear_n_m2 is not None
        else float(SUPUESTO_PIPING_TENSION_CORTE_CRITICA_N_M2.valor)
    )
    napa_crit = (
        float(critical_water_table_m)
        if critical_water_table_m is not None
        else float(SUPUESTO_PIPING_PROFUNDIDAD_NAPA_MAX_M.valor)
    )
    area_crit = float(SUPUESTO_CAUCE_AREA_APORTE_MIN_HA.valor)
    tau = float(max_shear_stress_n_m2)

    if max_area_aporte_ha is None or not math.isfinite(float(max_area_aporte_ha)):
        return {
            "nivel": "sin_dato",
            "motivo": "Sin dato de área de aporte acumulada para evaluar concentración de flujo.",
            "aviso": None,
            "tension_corte_max_n_m2": round(tau, 2),
            "umbral_tension_corte_n_m2": tau_crit,
            "area_aporte_max_ha": None,
            "napa_freatica_m": round(float(water_table_depth_m), 2) if water_table_depth_m is not None else None,
            "umbral_napa_m": napa_crit,
            "referencia_cientifica": "Contreras, Santoni & Jobbágy (2013), Ecohydrology 6(5): 794–805. DOI: 10.1002/eco.1302",
        }

    area = float(max_area_aporte_ha)
    high_shear = tau >= tau_crit
    concentrated_flow = area >= area_crit
    shallow_napa = (water_table_depth_m is not None) and (float(water_table_depth_m) <= napa_crit)

    if high_shear and concentrated_flow and (shallow_napa or is_loess_piedemonte):
        nivel = "alto"
        motivo = (
            f"Escurrimiento concentrado ({area:.1f} ha ≥ {area_crit:.0f} ha) con tensión de corte "
            f"{tau:.1f} N/m² (≥ {tau_crit:.0f} N/m²) en contexto susceptible a tubificación."
        )
        aviso = "Zona de alta susceptibilidad a tubificación y cárcavas súbitas (Río Nuevo / El Morro, Contreras et al. 2013)."
    elif high_shear or (concentrated_flow and (shallow_napa or is_loess_piedemonte)):
        nivel = "medio"
        motivo = (
            f"Presencia parcial de factores de tubificación (tensión máx. {tau:.1f} N/m², "
            f"área de aporte {area:.1f} ha)."
        )
        aviso = None
    else:
        nivel = "bajo"
        motivo = (
            f"Tensión de corte ({tau:.1f} N/m²) y/o concentración de flujo ({area:.1f} ha) "
            "por debajo del umbral orientativo de tubificación."
        )
        aviso = None

    return {
        "nivel": nivel,
        "motivo": motivo,
        "aviso": aviso,
        "tension_corte_max_n_m2": round(tau, 2),
        "umbral_tension_corte_n_m2": tau_crit,
        "area_aporte_max_ha": round(area, 2),
        "napa_freatica_m": round(float(water_table_depth_m), 2) if water_table_depth_m is not None else None,
        "umbral_napa_m": napa_crit,
        "referencia_cientifica": "Contreras, Santoni & Jobbágy (2013), Ecohydrology 6(5): 794–805. DOI: 10.1002/eco.1302",
    }


def evaluate_return_period_amc_scenarios(
    cn_ii_base: float,
    return_periods_mm: dict[str, float],
    field_area_ha: float,
    upstream_external_ha: float = 0.0,
    upstream_depressions: list[Any] | None = None,
    lambda_ratio: float = 0.2,
) -> list[dict[str, Any]]:
    """Evalúa escenarios T2/T10/T25/T50 obligatoriamente en AMC II (media) y AMC III (saturada) (Spec 032 §4.2)."""
    from geoprocessing.rainfall.nrcs_cn import compute_nrcs_cn

    scenarios: list[dict[str, Any]] = []
    deps = upstream_depressions or []

    for period_label, precip_mm in return_periods_mm.items():
        if precip_mm is None or not np.isfinite(float(precip_mm)):
            continue
        p_val = float(precip_mm)
        pair: dict[str, Any] = {"periodo_retorno": period_label, "precipitacion_mm": round(p_val, 1)}

        for amc_key, amc_code in (("amc_ii", "medium"), ("amc_iii", "wet")):
            cn_res = compute_nrcs_cn(
                precipitation_mm=p_val,
                cn_ii_base=cn_ii_base,
                antecedent_moisture=amc_code,  # type: ignore[arg-type]
                lambda_ratio=lambda_ratio,
            )
            q_m = cn_res.runoff_q_mm / 1000.0
            vol_lote_m3 = round(float(field_area_ha) * 10_000.0 * q_m, 1)
            ext_runoff_m3 = float(upstream_external_ha) * 10_000.0 * q_m
            spill_res = compute_upstream_fill_and_spill(deps, ext_runoff_m3) if upstream_external_ha > 0 else None

            pair[amc_key] = {
                "cn_efectivo": round(cn_res.cn_effective, 1),
                "retencion_s_mm": cn_res.potential_retention_s_mm,
                "escorrentia_q_mm": cn_res.runoff_q_mm,
                "volumen_lote_m3": vol_lote_m3,
                "volumen_desborde_externo_m3": spill_res["volumen_desborde_hacia_lote_m3"] if spill_res else 0.0,
            }

        scenarios.append(pair)

    return scenarios
