"""Vías de escurrimiento, fill-and-spill de cubetas vecinas, alcantarillas y flujo perimetral (Spec 032 Parte 2 / Issue #114)."""

from __future__ import annotations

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
)

D8_OFFSETS = {code: (dr, dc) for dr, dc, code, *_ in D8_TABLE}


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
                cauce_ign_name = str(props.get("nombre") or props.get("name") or "Sin nombre")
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
    }


def compute_upstream_fill_and_spill(
    upstream_depressions: list[Any],
    upstream_runoff_m3: float,
) -> dict[str, Any]:
    """Simula la retención en cascada (fill-and-spill) de cubetas vecinas aguas arriba (Spec 032 §4.1).

    - Fase de llenado: si V_runoff <= V_almacenamiento, el aporte hacia el lote es 0.
    - Fase de desborde: el 100 % del excedente (V_runoff - V_almacenamiento) drena aguas abajo.
    """
    runoff = max(0.0, float(upstream_runoff_m3))

    volumes: list[float] = []
    for d in upstream_depressions:
        vol = float(d["volume_m3"] if isinstance(d, dict) else getattr(d, "volume_m3", 0.0))
        if vol > 0.0 and np.isfinite(vol):
            volumes.append(vol)

    total_storage = float(sum(volumes))
    if runoff <= total_storage:
        retained = runoff
        spill = 0.0
        phase = "llenado"
    else:
        retained = total_storage
        spill = runoff - total_storage
        phase = "desborde"

    # Estimar cuántas cubetas se colman en orden creciente de volumen
    filled_count = 0
    rem = runoff
    for v in sorted(volumes):
        if rem >= v:
            filled_count += 1
            rem -= v
        else:
            break

    return {
        "fase": phase,
        "cubetas_vecinas_count": len(volumes),
        "cubetas_vecinas_colmadas": filled_count,
        "capacidad_almacenamiento_m3": round(total_storage, 1),
        "escurrimiento_entrante_cubetas_m3": round(runoff, 1),
        "volumen_retenido_cubetas_m3": round(retained, 1),
        "volumen_desborde_hacia_lote_m3": round(spill, 1),
        "fraccion_desborde": round(spill / runoff, 4) if runoff > 0.0 else 0.0,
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
            from geoprocessing.core.crs import WGS84, to_crs

            x, y = dem_transform * (col_idx + 0.5, row_idx + 0.5)
            lons, lats = to_crs([x], [y], dem_crs, WGS84)
            return [round(float(lats[0]), 6), round(float(lons[0]), 6)]
        except Exception:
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
