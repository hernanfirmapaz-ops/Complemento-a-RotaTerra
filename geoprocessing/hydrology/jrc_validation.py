"""Matriz de aciertos de bajos contra JRC Global Surface Water (Refs #41, Spec 030 §6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from geoprocessing.crs import utm_epsg
from geoprocessing.dem.icesat2 import classify_dem_terrain_zone
from geoprocessing.dem.quality import field_mask
from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.conditioning import condition_dem
from geoprocessing.hydrology.flowpath import fetch_jrc_occurrence_grid
from geoprocessing.supuestos import (
    SUPUESTO_JRC_MIN_OCURRENCIA_PCT,
    get_depression_threshold_for_zone,
)

JRC_LIMITATION_NOTE = (
    "JRC (Landsat 30 m, mensual) detecta agua que persiste; el encharcamiento de pocos días "
    "tras una lluvia casi nunca queda registrado. La matriz evalúa lagunas y bajos con agua "
    "frecuente, no anegamientos cortos."
)

# Margen en grados (~1 km) para asegurar cobertura completa de bordes al descargar Copernicus para una ventana
JRC_WINDOW_FETCH_MARGIN_DEG = 0.01
# Buffer UTM en metros suficiente para evitar efectos de borde al recortar y preparar el DEM de validación
JRC_WINDOW_UTM_BUFFER_M = 500.0


def compute_jrc_confusion_matrix(
    predicted_bajos: np.ndarray,
    jrc_occurrence_grid: np.ndarray,
    mascara_lote: np.ndarray,
    pixel_size_m: float = 30.0,
    jrc_min_occurrence_pct: float | None = None,
) -> dict[str, Any]:
    """Calcula aciertos (TP), falsas alarmas (FP), omisiones (FN) e IoU dentro del lote."""
    eff_min_occ = (
        float(jrc_min_occurrence_pct)
        if jrc_min_occurrence_pct is not None
        else float(SUPUESTO_JRC_MIN_OCURRENCIA_PCT.valor)
    )
    valid = mascara_lote & np.isfinite(jrc_occurrence_grid)
    total_valid = int(np.count_nonzero(valid))
    if total_valid == 0:
        return {
            "status": "sin_celdas_validas_jrc",
            "celdas_evaluadas": 0,
            "aciertos": 0,
            "falsas_alarmas": 0,
            "omisiones": 0,
            "verdaderos_negativos": 0,
            "aciertos_ha": 0.0,
            "falsas_alarmas_ha": 0.0,
            "omisiones_ha": 0.0,
            "iou": 0.0,
            "precision": None,
            "recall": None,
            "jrc_min_occurrence_pct": eff_min_occ,
        }

    pred = np.asarray(predicted_bajos, dtype=bool) & valid
    obs = (np.asarray(jrc_occurrence_grid, dtype=float) >= eff_min_occ) & valid

    tp = int(np.count_nonzero(pred & obs))
    fp = int(np.count_nonzero(pred & (~obs)))
    fn = int(np.count_nonzero((~pred) & obs))
    tn = int(np.count_nonzero(valid & (~pred) & (~obs)))

    cell_ha = (float(pixel_size_m) ** 2) / 10_000.0
    union = tp + fp + fn
    iou = round(tp / union, 4) if union > 0 else 0.0
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None

    return {
        "status": "ok",
        "celdas_evaluadas": total_valid,
        "aciertos": tp,
        "falsas_alarmas": fp,
        "omisiones": fn,
        "verdaderos_negativos": tn,
        "aciertos_ha": round(tp * cell_ha, 3),
        "falsas_alarmas_ha": round(fp * cell_ha, 3),
        "omisiones_ha": round(fn * cell_ha, 3),
        "iou": iou,
        "precision": precision,
        "recall": recall,
        "jrc_min_occurrence_pct": eff_min_occ,
    }


def _load_validation_polygon(
    geojson_path: Path,
) -> tuple[str, dict, int, tuple[float, float], tuple[float, float, float, float], str | None]:
    """Carga un polígono GeoJSON de lote o ventana regional sin límite de hectáreas."""
    import json

    from shapely.geometry import shape

    data = json.loads(geojson_path.read_text(encoding="utf-8"))
    feat = data["features"][0] if "features" in data else data
    geom = feat["geometry"]
    props = feat.get("properties") or {}
    name = str(props.get("name") or props.get("nombre") or geojson_path.stem)
    zona_prop = str(props["zona"]).strip() if props.get("zona") else None
    g = shape(geom)
    c = g.centroid
    epsg = utm_epsg(c.x, c.y)
    return name, geom, epsg, (float(c.x), float(c.y)), tuple(float(v) for v in g.bounds), zona_prop


def evaluate_jrc_on_lot(
    geojson_path: Path,
    dem_tif_path: Path,
    jrc_grid: np.ndarray | None = None,
    jrc_min_occurrence_pct: float | None = None,
    conditioning_mode: str = "preserve",
) -> dict[str, Any]:
    """Evalúa la matriz de aciertos de los bajos contra JRC sobre un lote de prueba."""
    lote_name, geom, epsg, (lon_c, lat_c), _, _ = _load_validation_polygon(geojson_path)
    dem = Dem.open(dem_tif_path)
    mascara = field_mask(geom, epsg, dem.transform, dem.z.shape)

    zona, _ = classify_dem_terrain_zone(dem=dem, mascara_lote=mascara, lat=lat_c, lon=lon_c)
    umbral_m = float(get_depression_threshold_for_zone(zona)["umbral_profundidad_m"])

    z_cond, sink_depth_m, _, _ = condition_dem(
        dem=dem,
        mascara_lote=mascara,
        mode=conditioning_mode,
        terrain_zone=zona,
    )
    if conditioning_mode == "fill_all":
        predicted_bajos = np.zeros_like(sink_depth_m, dtype=bool)
    else:
        predicted_bajos = np.isfinite(sink_depth_m) & (sink_depth_m >= umbral_m)

    grid = jrc_grid if jrc_grid is not None else fetch_jrc_occurrence_grid(dem)
    if grid is None:
        return {
            "lote": lote_name,
            "zona": zona or "indeterminada",
            "umbral_d005_m": umbral_m,
            "modo": conditioning_mode,
            "status": "sin_conexion_jrc",
        }

    metrics = compute_jrc_confusion_matrix(
        predicted_bajos=predicted_bajos,
        jrc_occurrence_grid=grid,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        jrc_min_occurrence_pct=jrc_min_occurrence_pct,
    )
    return {
        "lote": lote_name,
        "zona": zona or "indeterminada",
        "umbral_d005_m": umbral_m,
        "modo": conditioning_mode,
        **metrics,
    }


def evaluate_jrc_on_window(
    geojson_path: Path,
    work_dir: Path | None = None,
    jrc_min_occurrence_pct: float | None = None,
    conditioning_mode: str = "preserve",
    copernicus_tif: Path | None = None,
    jrc_tif: Path | None = None,
) -> dict[str, Any]:
    """Evalúa una ventana de validación contra JRC (descargando Copernicus/JRC o usando GeoTIFFs locales)."""
    import tempfile

    import rasterio
    from rasterio.errors import RasterioIOError
    from rasterio.warp import Resampling, reproject

    from geoprocessing.dem import sources as dem_sources
    from geoprocessing.dem.prepare import prepare_dem
    from geoprocessing.supuestos import get_depression_threshold_for_zone

    lote_name, geom, epsg, _, bounds_wgs84, zona_prop = _load_validation_polygon(geojson_path)
    minx, miny, maxx, maxy = bounds_wgs84
    bbox = (
        minx - JRC_WINDOW_FETCH_MARGIN_DEG,
        miny - JRC_WINDOW_FETCH_MARGIN_DEG,
        maxx + JRC_WINDOW_FETCH_MARGIN_DEG,
        maxy + JRC_WINDOW_FETCH_MARGIN_DEG,
    )

    def _run_in(tmp_dir: Path) -> dict[str, Any]:
        raw_cop = copernicus_tif or (tmp_dir / "copernicus_window.tif")
        utm_cop = tmp_dir / "copernicus_utm.tif"
        try:
            if copernicus_tif is None:
                dem_sources.fetch_copernicus(bbox, raw_cop)
            prep = prepare_dem(raw_cop, geom, epsg, JRC_WINDOW_UTM_BUFFER_M, utm_cop)
        except (dem_sources.DemSourceError, RasterioIOError, OSError) as exc:
            zona_fallback = zona_prop or "indeterminada"
            umbral_fb = float(get_depression_threshold_for_zone(zona_prop)["umbral_profundidad_m"])
            return {
                "lote": lote_name,
                "zona": zona_fallback,
                "umbral_d005_m": umbral_fb,
                "modo": conditioning_mode,
                "status": "sin_conexion_jrc",
                "motivo": f"Error de descarga o lectura del relieve: {exc}",
            }
        jrc_grid: np.ndarray | None = None
        if jrc_tif is not None:
            dem_utm = Dem.open(prep.path)
            jrc_grid = np.full(dem_utm.z.shape, np.nan, dtype=float)
            with rasterio.open(jrc_tif) as jsrc:
                reproject(
                    source=rasterio.band(jsrc, 1),
                    destination=jrc_grid,
                    src_transform=jsrc.transform,
                    src_crs=jsrc.crs,
                    dst_transform=dem_utm.transform,
                    dst_crs=dem_utm.crs,
                    resampling=Resampling.nearest,
                    dst_nodata=np.nan,
                )
        return evaluate_jrc_on_lot(
            geojson_path=geojson_path,
            dem_tif_path=prep.path,
            jrc_grid=jrc_grid,
            jrc_min_occurrence_pct=jrc_min_occurrence_pct,
            conditioning_mode=conditioning_mode,
        )

    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        return _run_in(work_dir)
    with tempfile.TemporaryDirectory() as td:
        return _run_in(Path(td))


def format_jrc_markdown_table(results: list[dict[str, Any]]) -> str:
    """Formatea una tabla Markdown con aciertos, falsas alarmas y omisiones contra JRC."""
    lines = [
        "| Lote | Zona | Umbral D-005 (m) | Modo | Estado | Celdas | Aciertos (ha) | Falsas alarmas (ha) | Omisiones (ha) | IoU | Precisión | Recall |",
        "| :--- | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in results:
        if r.get("status") != "ok":
            lines.append(
                f"| {r['lote']} | {r['zona']} | {r['umbral_d005_m']:.2f} | {r['modo']} | {r['status']} | 0 | — | — | — | — | — | — |"
            )
            continue
        prec = f"{r['precision']:.3f}" if r.get("precision") is not None else "—"
        rec = f"{r['recall']:.3f}" if r.get("recall") is not None else "—"
        lines.append(
            f"| {r['lote']} | {r['zona']} | {r['umbral_d005_m']:.2f} | {r['modo']} | ok | "
            f"{r['celdas_evaluadas']} | {r['aciertos']} ({r['aciertos_ha']:.2f} ha) | "
            f"{r['falsas_alarmas']} ({r['falsas_alarmas_ha']:.2f} ha) | "
            f"{r['omisiones']} ({r['omisiones_ha']:.2f} ha) | {r['iou']:.4f} | {prec} | {rec} |"
        )
    lines.extend(["", f"> **Limitación:** {JRC_LIMITATION_NOTE}"])
    return "\n".join(lines)


def evaluate_jrc_with_sentinel1_comparison(
    *,
    predicted_bajos: np.ndarray,
    jrc_occurrence_grid: np.ndarray,
    mascara_lote: np.ndarray,
    pixel_size_m: float = 30.0,
    jrc_min_occurrence_pct: float | None = None,
    sentinel1_water_mask: np.ndarray | None = None,
    n_eventos_con_pasada_48h: int = 0,
    stac_consultas: list[dict[str, Any]] | None = None,
    rem_estacion: dict[str, Any] | None = None,
    rem_atribucion: str | None = None,
) -> dict[str, Any]:
    """Compara precisión, recall, IoU y falsas alarmas antes (solo JRC) y después (JRC + Sentinel-1).

    Cuando ``sentinel1_water_mask`` es provisto (tras evaluar ``n_eventos_con_pasada_48h >= 1``),
    las depresiones topográficas sin agua ni en JRC ni en Sentinel-1 (+48 h) se descartan de
    ``predicted_anegables``, conservando las que tienen evidencia en JRC o Sentinel-1.
    """
    antes = compute_jrc_confusion_matrix(
        predicted_bajos=predicted_bajos,
        jrc_occurrence_grid=jrc_occurrence_grid,
        mascara_lote=mascara_lote,
        pixel_size_m=pixel_size_m,
        jrc_min_occurrence_pct=jrc_min_occurrence_pct,
    )

    if sentinel1_water_mask is None or n_eventos_con_pasada_48h <= 0:
        return {
            "status": "sin_dato_sentinel1",
            "n_eventos_con_pasada_48h": int(n_eventos_con_pasada_48h),
            "antes": antes,
            "despues": None,
            "stac_consultas": stac_consultas or [],
            "rem_estacion": rem_estacion,
            "rem_atribucion": rem_atribucion,
        }

    eff_min_occ = (
        float(jrc_min_occurrence_pct)
        if jrc_min_occurrence_pct is not None
        else float(SUPUESTO_JRC_MIN_OCURRENCIA_PCT.valor)
    )
    valid = mascara_lote & np.isfinite(jrc_occurrence_grid)
    jrc_obs = (np.asarray(jrc_occurrence_grid, dtype=float) >= eff_min_occ) & valid
    s1_obs = np.asarray(sentinel1_water_mask, dtype=bool) & valid
    obs_total = jrc_obs | s1_obs

    # Post-filtrado Spec 036: bajo anegable predicho solo donde persiste evidencia (JRC o SAR)
    pred_despues = np.asarray(predicted_bajos, dtype=bool) & obs_total

    tp = int(np.count_nonzero(pred_despues & obs_total))
    fp = int(np.count_nonzero(pred_despues & (~obs_total)))
    fn = int(np.count_nonzero((~pred_despues) & obs_total))
    tn = int(np.count_nonzero(valid & (~pred_despues) & (~obs_total)))

    cell_ha = (float(pixel_size_m) ** 2) / 10_000.0
    union = tp + fp + fn
    iou = round(tp / union, 4) if union > 0 else 0.0
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None

    despues = {
        "status": "ok",
        "celdas_evaluadas": int(np.count_nonzero(valid)),
        "aciertos": tp,
        "falsas_alarmas": fp,
        "omisiones": fn,
        "verdaderos_negativos": tn,
        "aciertos_ha": round(tp * cell_ha, 3),
        "falsas_alarmas_ha": round(fp * cell_ha, 3),
        "omisiones_ha": round(fn * cell_ha, 3),
        "iou": iou,
        "precision": precision,
        "recall": recall,
        "jrc_min_occurrence_pct": eff_min_occ,
    }

    return {
        "status": "ok",
        "n_eventos_con_pasada_48h": int(n_eventos_con_pasada_48h),
        "antes": antes,
        "despues": despues,
        "stac_consultas": stac_consultas or [],
        "rem_estacion": rem_estacion,
        "rem_atribucion": rem_atribucion,
    }
