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
    SUPUESTO_JRC_ALTA_OCURRENCIA_PCT,
    SUPUESTO_JRC_MIN_OCURRENCIA_PCT,
    SUPUESTO_REM_DISTANCIA_MAX_KM,
    SUPUESTO_S1_DELTA_PROB_AGUA_PERMANENTE,
    SUPUESTO_S1_DELTA_PROB_SECO_OSCURO,
    SUPUESTO_S1_MIN_LLUVIAS_SECO_OSCURO,
    SUPUESTO_S1_VV_AGUA_PERMANENTE_DB,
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
            "iou": None,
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
    iou = round(tp / union, 4) if union > 0 else None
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
        from geoprocessing.supuestos import is_bajo_cell_mask

        predicted_bajos = is_bajo_cell_mask(sink_depth_m=sink_depth_m, depression_threshold_m=umbral_m)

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
    evaluate_sentinel1: bool = False,
    rain_events: list[dict[str, Any]] | None = None,
    rem_station: dict[str, Any] | None = None,
    passes_loader: Any = None,
    scene_grid_loader: Any = None,
    rem_error: str | None = None,
    output_png_path: Path | None = None,
    output_hist_png_path: Path | None = None,
) -> dict[str, Any]:
    """Evalúa una ventana de validación contra JRC (descargando Copernicus/JRC o usando GeoTIFFs locales) y opcionalmente Sentinel-1."""
    import tempfile

    import rasterio
    from rasterio.errors import RasterioIOError
    from rasterio.warp import Resampling, reproject

    from geoprocessing.dem import sources as dem_sources
    from geoprocessing.dem.prepare import prepare_dem
    from geoprocessing.dem.terrain import slope_aspect
    from geoprocessing.hydrology.sentinel1 import (
        SIN_DATO_SENTINEL1,
        build_process_api_scene_grid_loader,
        evaluate_sentinel1_for_events,
    )
    from geoprocessing.supuestos import get_depression_threshold_for_zone

    lote_name, geom, epsg, (lon_c, lat_c), bounds_wgs84, zona_prop = _load_validation_polygon(geojson_path)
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
        dem_utm: Dem | None = None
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
        res = evaluate_jrc_on_lot(
            geojson_path=geojson_path,
            dem_tif_path=prep.path,
            jrc_grid=jrc_grid,
            jrc_min_occurrence_pct=jrc_min_occurrence_pct,
            conditioning_mode=conditioning_mode,
        )
        if not evaluate_sentinel1 or res.get("status") != "ok":
            return res

        if rem_error and not rain_events:
            s1_estado = f"{SIN_DATO_SENTINEL1} ({rem_error})"
            res["sentinel1_estado"] = s1_estado
            res["sentinel1_detalle"] = {
                "status": "sin_dato_sentinel1",
                "motivo": rem_error,
                "n_eventos_consultados": 0,
                "n_eventos_con_pasada_post_48h": 0,
                "solicitudes_consumidas": 0,
                "pu_consumidos": 0.0,
                "rem_estacion": rem_station,
                "rem_atribucion": None,
                "antes": res,
                "despues": None,
                "desglose_falsas_alarmas": None,
                "validacion_cruzada_efimera": None,
                "stac_consultas": [],
                "centroide": {"lon": lon_c, "lat": lat_c},
            }
            return res

        dem_obj = dem_utm or Dem.open(prep.path)
        mascara = field_mask(geom, epsg, dem_obj.transform, dem_obj.z.shape)
        zona = res["zona"]
        umbral_m = float(res["umbral_d005_m"])
        _, sink_depth_m, _, _ = condition_dem(
            dem=dem_obj,
            mascara_lote=mascara,
            mode=conditioning_mode,
            terrain_zone=zona,
        )
        predicted_bajos = (
            np.zeros_like(sink_depth_m, dtype=bool)
            if conditioning_mode == "fill_all"
            else (np.isfinite(sink_depth_m) & (sink_depth_m >= umbral_m))
        )
        slope_pct, _, _ = slope_aspect(dem_obj.z, dem_obj.pixel, dem_obj.pixel)

        loader_stats: dict[str, int] | None = None
        eff_loader = scene_grid_loader
        if eff_loader is None:
            eff_loader, loader_stats = build_process_api_scene_grid_loader(
                bbox_wgs84=bounds_wgs84,
                target_shape=dem_obj.z.shape,
                target_transform=dem_obj.transform,
                target_crs=dem_obj.crs,
                work_dir=tmp_dir / "s1_scenes",
            )

        area_ha = float(np.count_nonzero(mascara)) * (float(dem_obj.pixel) ** 2) / 10_000.0
        s1_eval = evaluate_sentinel1_for_events(
            bbox_wgs84=bounds_wgs84,
            area_ha=area_ha,
            rain_events=rain_events or [],
            rem_station=rem_station,
            passes_loader=passes_loader,
            scene_grid_loader=eff_loader,
            slope_pct=slope_pct,
            pixel_size_m=float(dem_obj.pixel),
        )
        if loader_stats is not None:
            s1_eval["solicitudes_consumidas"] = int(loader_stats["solicitudes_ejecutadas"])
            s1_eval["pu_consumidos"] = round(
                int(loader_stats["solicitudes_ejecutadas"]) * float(s1_eval["consumo_cuota"]["pu_por_solicitud"]),
                4,
            )

        eval_jrc_grid = jrc_grid if jrc_grid is not None else fetch_jrc_occurrence_grid(dem_obj)
        comp = evaluate_jrc_with_sentinel1_comparison(
            predicted_bajos=predicted_bajos,
            jrc_occurrence_grid=eval_jrc_grid,
            mascara_lote=mascara,
            pixel_size_m=float(dem_obj.pixel),
            jrc_min_occurrence_pct=jrc_min_occurrence_pct,
            sentinel1_water_mask=s1_eval.get("combined_water_mask"),
            sentinel1_valid_mask=s1_eval.get("combined_valid_mask"),
            sentinel1_efimera_mask=s1_eval.get("combined_efimera_mask"),
            sentinel1_permanente_mask=s1_eval.get("combined_permanente_mask"),
            sentinel1_seco_oscuro_mask=s1_eval.get("combined_seco_oscuro_mask"),
            sentinel1_seco_oscuro_count_grid=s1_eval.get("seco_oscuro_count_grid"),
            vv_dry_median_db=s1_eval.get("vv_dry_median_db"),
            sentinel1_event_masks=s1_eval.get("event_water_masks"),
            n_eventos_con_pasada_48h=int(s1_eval.get("n_eventos_con_pasada_post_48h", 0)),
            stac_consultas=s1_eval.get("stac_consultas"),
            rem_estacion=rem_station,
            rem_atribucion=s1_eval.get("rem_atribucion"),
            output_png_path=output_png_path,
            output_hist_png_path=output_hist_png_path,
        )

        n_post = int(s1_eval.get("n_eventos_con_pasada_post_48h", 0))
        if n_post == 0:
            s1_estado = f"{SIN_DATO_SENTINEL1} (0 eventos con pasada +48 h)"
        elif comp.get("status") != "ok":
            s1_estado = str(s1_eval.get("nota") or SIN_DATO_SENTINEL1)
        else:
            s1_estado = f"ok ({n_post}/{s1_eval['n_eventos_consultados']} eventos +48 h)"

        res["sentinel1_estado"] = s1_estado
        res["sentinel1_detalle"] = {
            **comp,
            "n_eventos_consultados": int(s1_eval.get("n_eventos_consultados", 0)),
            "n_eventos_con_pasada_post_48h": n_post,
            "solicitudes_consumidas": int(s1_eval.get("solicitudes_consumidas", 0)),
            "pu_consumidos": float(s1_eval.get("pu_consumidos", 0.0)),
            "consumo_cuota": s1_eval.get("consumo_cuota"),
            "eventos": s1_eval.get("eventos") or [],
            "centroide": {"lon": lon_c, "lat": lat_c},
        }
        return res

    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        return _run_in(work_dir)
    with tempfile.TemporaryDirectory() as td:
        return _run_in(Path(td))


def format_jrc_markdown_table(
    results: list[dict[str, Any]],
    *,
    sentinel1_note: str | None = None,
) -> str:
    """Formatea una tabla Markdown con aciertos, falsas alarmas y omisiones contra JRC."""
    include_s1 = sentinel1_note is not None or any("sentinel1_estado" in r for r in results)
    has_despues = any(
        isinstance(r.get("sentinel1_detalle"), dict) and r["sentinel1_detalle"].get("despues") is not None
        for r in results
    )
    s1_header = " Sentinel-1 |" if include_s1 else ""
    s1_align = " :--- |" if include_s1 else ""
    col_sfx = " antes" if include_s1 else ""
    desp_header = (
        " Falsas alarmas después (ha) | IoU después | Precisión después | Recall después |"
        if has_despues
        else ""
    )
    desp_align = " :---: | :---: | :---: | :---: |" if has_despues else ""
    lines = [
        f"| Lote | Zona | Umbral D-012 (m) | Modo | Estado |{s1_header} Celdas | Aciertos{col_sfx} (ha) | Falsas alarmas{col_sfx} (ha) | Omisiones{col_sfx} (ha) | IoU | Precisión | Recall |{desp_header}",
        f"| :--- | :--- | :---: | :--- | :--- |{s1_align} :---: | :---: | :---: | :---: | :---: | :---: | :---: |{desp_align}",
    ]
    for r in results:
        s1_cell = f" {r.get('sentinel1_estado') or sentinel1_note or 'sin dato Sentinel-1'} |" if include_s1 else ""
        if r.get("status") != "ok":
            desp_empty = " — | — | — | — |" if has_despues else ""
            lines.append(
                f"| {r['lote']} | {r['zona']} | {r['umbral_d005_m']:.2f} | {r['modo']} | {r['status']} |{s1_cell} 0 | — | — | — | — | — | — |{desp_empty}"
            )
            continue
        prec = f"{r['precision']:.3f}" if r.get("precision") is not None else "—"
        rec = f"{r['recall']:.3f}" if r.get("recall") is not None else "—"
        desp_cells = ""
        if has_despues:
            det = (r.get("sentinel1_detalle") or {}).get("despues")
            if isinstance(det, dict):
                d_prec = f"{det['precision']:.3f}" if det.get("precision") is not None else "—"
                d_rec = f"{det['recall']:.3f}" if det.get("recall") is not None else "—"
                d_iou = f"{det['iou']:.4f}" if det.get("iou") is not None else "—"
                desp_cells = (
                    f" {det['falsas_alarmas']} ({det['falsas_alarmas_ha']:.2f} ha) |"
                    f" {d_iou} | {d_prec} | {d_rec} |"
                )
            else:
                desp_cells = " — | — | — | — |"
        r_iou = f"{r['iou']:.4f}" if r.get("iou") is not None else "—"
        lines.append(
            f"| {r['lote']} | {r['zona']} | {r['umbral_d005_m']:.2f} | {r['modo']} | ok |{s1_cell} "
            f"{r['celdas_evaluadas']} | {r['aciertos']} ({r['aciertos_ha']:.2f} ha) | "
            f"{r['falsas_alarmas']} ({r['falsas_alarmas_ha']:.2f} ha) | "
            f"{r['omisiones']} ({r['omisiones_ha']:.2f} ha) | {r_iou} | {prec} | {rec} |{desp_cells}"
        )
    lines.extend(["", f"> **Limitación:** {JRC_LIMITATION_NOTE}"])
    return "\n".join(lines)


def format_sentinel1_validation_details(results: list[dict[str, Any]]) -> str:
    """Formatea el detalle por ventana de Sentinel-1 + REM + validación cruzada + STAC JSON (#41)."""
    import json

    blocks: list[str] = []
    for r in results:
        det = r.get("sentinel1_detalle")
        if not isinstance(det, dict):
            continue
        est = det.get("rem_estacion") or {}
        dist_km = est.get("distance_km") if est.get("distance_km") is not None else est.get("distancia_km")
        max_dist_km = float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
        dist_txt = f"{float(dist_km):.1f} km" if isinstance(dist_km, (int, float)) else "—"
        dist_warn = (
            f" ⚠️ Advertencia: supera tope calibrable de {max_dist_km:.0f} km"
            if isinstance(dist_km, (int, float)) and float(dist_km) > max_dist_km
            else ""
        )
        est_nombre = est.get("name") or est.get("nombre") or "sin dato"
        st_txt = f"Estación REM #{est.get('id', '—')} — {est_nombre} ({dist_txt}{dist_warn})"
        cuota = det.get("consumo_cuota") or {}
        sol_cons = det.get("solicitudes_consumidas", 0)
        pu_cons = det.get("pu_consumidos", 0.0)
        lim_sol = cuota.get("cuota_mensual_solicitudes", "—")
        lim_pu = cuota.get("cuota_mensual_pu", "—")
        antes = det.get("antes") or {}
        despues = det.get("despues")
        desglose = det.get("desglose_falsas_alarmas")
        cv = det.get("validacion_cruzada_efimera") or {}

        lines = [
            f"### {r['lote']} (`{r['sentinel1_estado']}`)",
            f"- **Lluvias REM ≥ {det.get('lluvia_min_mm', 30):.0f} mm (2019–2026):** {st_txt} · Atribución: {det.get('rem_atribucion') or 'Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta'}",
            f"- **Eventos REM consultados:** {det.get('n_eventos_consultados', 0)} · **Con pasada válida (+48 h):** {det.get('n_eventos_con_pasada_post_48h', 0)}",
            f"- **Consumo CDSE:** {sol_cons} solicitudes (tope configurable: {lim_sol}/mes) · {pu_cons:.4f} PU (tope configurable: {lim_pu} PU/mes)",
            f"- **Métricas antes (verdad = solo JRC):** falsas alarmas {antes.get('falsas_alarmas_ha', '—')} ha · IoU {antes.get('iou', '—')} · precisión {antes.get('precision', '—')} · recall {antes.get('recall', '—')}",
        ]
        if det.get("motivo"):
            lines.append(f"- **Motivo sin dato:** {det['motivo']}")
        if isinstance(despues, dict):
            lines.append(
                f"- **Métricas después (verdad = solo JRC):** falsas alarmas {despues.get('falsas_alarmas_ha', '—')} ha · IoU {despues.get('iou', '—')} · precisión {despues.get('precision', '—')} · recall {despues.get('recall', '—')}"
            )
        else:
            lines.append("- **Métricas después (verdad = solo JRC):** sin dato Sentinel-1")

        if isinstance(desglose, dict):
            lines.append(
                "- **Desglose de falsas alarmas \"después\":** "
                f"{desglose['ha_descartadas_con_evidencia']:.2f} ha descartadas con evidencia (S1 sin agua) · "
                f"{desglose['ha_siguen_sin_evidencia']:.2f} ha siguen como bajo sin evidencia S1 (no cuentan como mejora) · "
                f"{desglose['ha_siguen_con_agua_s1']:.2f} ha siguen como bajo con agua vista por S1"
            )
        clases_s1 = det.get("desglose_clases_s1")
        if isinstance(clases_s1, dict):
            lines.append(
                "- **Desglose por clase Sentinel-1:** "
                f"agua_permanente {clases_s1['ha_agua_permanente']:.2f} ha · "
                f"agua_efimera {clases_s1['ha_agua_efimera']:.2f} ha · "
                f"seco_oscuro (no agua) {clases_s1['ha_seco_oscuro']:.2f} ha"
            )
        rec_occ = det.get("recall_por_ocurrencia_jrc")
        if isinstance(rec_occ, dict):
            alta = rec_occ.get("alta_ocurrencia") or {}
            baja = rec_occ.get("baja_ocurrencia") or {}
            lines.append(
                f"- **Recall por ocurrencia JRC (corte {rec_occ.get('corte_alta_pct', 50):.0f} %):** "
                f"alta (lagunas, {alta.get('celdas', 0)} px) antes={alta.get('recall_antes', '—')} → después={alta.get('recall_despues', '—')} · "
                f"baja ({baja.get('celdas', 0)} px) antes={baja.get('recall_antes', '—')} → después={baja.get('recall_despues', '—')}"
            )
        hist_vv = det.get("histograma_vv_seco")
        if isinstance(hist_vv, dict) and (hist_vv.get("lagunas_jrc") or hist_vv.get("falsas_alarmas")):
            lag = hist_vv.get("lagunas_jrc") or {}
            fal = hist_vv.get("falsas_alarmas") or {}
            umbral_h = hist_vv.get("umbral_agua_permanente_db", -18.0)
            lines.append(
                f"- **Histograma σ⁰_VV mediana seca (umbral {umbral_h:.1f} dB):** "
                f"lagunas JRC (n={lag.get('n', 0)}): med={lag.get('mediana_db', '—')} dB (P10–P90: {lag.get('p10_db', '—')}..{lag.get('p90_db', '—')}, ≤{umbral_h:.0f} dB: {lag.get('pct_menor_igual_umbral', '—')} %) · "
                f"falsas alarmas (n={fal.get('n', 0)}): med={fal.get('mediana_db', '—')} dB (P10–P90: {fal.get('p10_db', '—')}..{fal.get('p90_db', '—')}, ≤{umbral_h:.0f} dB: {fal.get('pct_menor_igual_umbral', '—')} %)"
            )
        if det.get("brier_score"):
            bs = det["brier_score"]
            lines.append(
                f"- **Calibración probabilística (S1 como evidencia, verdad = solo JRC):** "
                f"Brier antes={bs['antes']} → después={bs['despues']} · "
                f"corte ≥ {bs['umbral_corte_prob']:.2f}: "
                f"precisión={bs['precision_despues']} · recall={bs['recall_despues']}"
            )
            fp_prob = bs.get("falsas_alarmas_prob_media")
            if isinstance(fp_prob, dict):
                lines.append(
                    f"- **Impacto en falsas alarmas (sin eliminarlas):** "
                    f"prob. media antes={fp_prob['antes']} → después={fp_prob['despues']} "
                    f"(Δ={fp_prob['delta']:+.3f}) · etiquetadas \"bajo seco según Sentinel-1 (≥{fp_prob['min_lluvias']} lluvias)\": "
                    f"{fp_prob['ha_etiquetadas_bajo_seco']:.2f} ha"
                )
            curva = bs.get("curva_calibracion") or []
            if curva:
                bins_txt = " | ".join(
                    f"[{b['bin']}]: n={b['n']}, pred={b['prob_media']}, jrc={b['frecuencia_jrc']}"
                    for b in curva
                    if b["n"] > 0
                )
                lines.append(f"- **Curva de calibración (prob. vs JRC):** {bins_txt}")
        if det.get("png_desglose"):
            lines.append(f"- **PNG desglose:** `{Path(str(det['png_desglose'])).name}` (artefacto de la corrida)")
        if det.get("png_histograma_vv"):
            lines.append(f"- **PNG histograma σ⁰_VV:** `{Path(str(det['png_histograma_vv'])).name}` (artefacto de la corrida)")

        if cv.get("status") == "ok":
            lines.append(
                f"- **Validación cruzada efímera (S1 eventos A → S1 eventos B; mide consistencia entre eventos, no exactitud):** "
                f"N_A={cv['n_eventos_A']}, N_B={cv['n_eventos_B']} · aciertos {cv['aciertos_ha']} ha · "
                f"falsas alarmas {cv['falsas_alarmas_ha']} ha · omisiones {cv['omisiones_ha']} ha · "
                f"IoU {cv['iou']} · precisión {cv['precision']} · recall {cv['recall']}"
            )
        else:
            lines.append(
                f"- **Validación cruzada efímera (consistencia entre eventos, no exactitud):** {cv.get('status', 'sin_dato')} "
                f"(N_A={cv.get('n_eventos_A', 0)}, N_B={cv.get('n_eventos_B', 0)})"
            )

        stac_list = det.get("stac_consultas") or []
        if stac_list:
            lines.append("<details><summary>Consultas STAC CDSE (" + str(len(stac_list)) + ")</summary>\n\n```json\n" + json.dumps(stac_list, ensure_ascii=False, indent=2) + "\n```\n</details>")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks)


def _compute_binary_confusion_metrics(
    pred: np.ndarray,
    truth: np.ndarray,
    valid: np.ndarray,
    cell_ha: float,
) -> dict[str, Any]:
    p = np.asarray(pred, dtype=bool) & valid
    t = np.asarray(truth, dtype=bool) & valid
    tp = int(np.count_nonzero(p & t))
    fp = int(np.count_nonzero(p & (~t)))
    fn = int(np.count_nonzero((~p) & t))
    tn = int(np.count_nonzero(valid & (~p) & (~t)))
    union = tp + fp + fn
    iou = round(tp / union, 4) if union > 0 else None
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
    return {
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
    }


def _write_rgb_png(out_path: Path, rgb: np.ndarray) -> Path:
    import struct
    import zlib

    ph, pw, _ = rgb.shape
    raw_rows = b"".join(b"\x00" + rgb[r].tobytes() for r in range(ph))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", pw, ph, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw_rows, level=6))
        + _chunk(b"IEND", b"")
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)
    return out_path


def write_sentinel1_breakdown_png(
    out_path: Path,
    *,
    valid_mask: np.ndarray,
    jrc_truth: np.ndarray,
    fp_descartadas_evidencia: np.ndarray,
    fp_sin_evidencia: np.ndarray,
    fp_con_agua_s1: np.ndarray,
    max_dim: int = 320,
) -> Path:
    """Genera un PNG compacto RGB con el desglose de falsas alarmas post Sentinel-1 (sin dependencias extra)."""
    h, w = valid_mask.shape
    rgb = np.full((h, w, 3), (30, 41, 59), dtype=np.uint8)
    rgb[valid_mask] = (226, 232, 240)
    rgb[jrc_truth] = (37, 99, 235)
    rgb[fp_descartadas_evidencia] = (22, 163, 74)
    rgb[fp_sin_evidencia] = (217, 119, 6)
    rgb[fp_con_agua_s1] = (220, 38, 38)

    scale = max(1, min(max_dim // max(1, h), max_dim // max(1, w)))
    if scale > 1:
        rgb = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1)
    elif max(h, w) > max_dim:
        step = max(1, int(np.ceil(max(h, w) / float(max_dim))))
        rgb = rgb[::step, ::step]

    return _write_rgb_png(out_path, rgb)


def write_s1_dry_histogram_png(
    out_path: Path,
    *,
    vv_lagunas: np.ndarray,
    vv_falsas_alarmas: np.ndarray,
    threshold_db: float = -18.0,
) -> Path:
    """Genera un PNG compacto (360×200) comparando el histograma de σ⁰_VV seca en lagunas JRC vs falsas alarmas."""
    width, height = 360, 200
    rgb = np.full((height, width, 3), (15, 23, 42), dtype=np.uint8)
    bins = np.linspace(-30.0, 0.0, 31)  # 30 bins de 1 dB

    h_lag = np.histogram(vv_lagunas, bins=bins)[0].astype(float) if vv_lagunas.size > 0 else np.zeros(30)
    h_fal = np.histogram(vv_falsas_alarmas, bins=bins)[0].astype(float) if vv_falsas_alarmas.size > 0 else np.zeros(30)
    if h_lag.sum() > 0:
        h_lag /= h_lag.sum()
    if h_fal.sum() > 0:
        h_fal /= h_fal.sum()

    max_freq = max(1e-6, float(max(h_lag.max(), h_fal.max())))
    plot_top, plot_bot = 16, height - 20
    plot_h = plot_bot - plot_top
    bin_w = (width - 24) // 30

    for i in range(30):
        x0 = 12 + i * bin_w
        y_lag = int(round((h_lag[i] / max_freq) * plot_h))
        y_fal = int(round((h_fal[i] / max_freq) * plot_h))
        if y_fal > 0:
            rgb[plot_bot - y_fal : plot_bot, x0 : x0 + max(1, bin_w // 2)] = (234, 88, 12)
        if y_lag > 0:
            rgb[plot_bot - y_lag : plot_bot, x0 + max(1, bin_w // 2) : x0 + bin_w - 1] = (59, 130, 246)

    # Línea vertical en el umbral de agua permanente (-18 dB)
    thr_pos = int(round(12 + ((threshold_db - (-30.0)) / 30.0) * (30 * bin_w)))
    thr_pos = max(0, min(width - 2, thr_pos))
    rgb[plot_top:plot_bot, thr_pos : thr_pos + 2] = (250, 204, 21)

    return _write_rgb_png(out_path, rgb)


def _vv_distribution_stats(vals: np.ndarray, threshold_db: float) -> dict[str, Any] | None:
    clean = vals[np.isfinite(vals)]
    if clean.size == 0:
        return None
    return {
        "n": int(clean.size),
        "mediana_db": round(float(np.median(clean)), 2),
        "p10_db": round(float(np.percentile(clean, 10)), 2),
        "p90_db": round(float(np.percentile(clean, 90)), 2),
        "pct_menor_igual_umbral": round(float(np.count_nonzero(clean <= threshold_db)) * 100.0 / float(clean.size), 1),
    }


def evaluate_jrc_with_sentinel1_comparison(
    *,
    predicted_bajos: np.ndarray,
    jrc_occurrence_grid: np.ndarray,
    mascara_lote: np.ndarray,
    pixel_size_m: float = 30.0,
    jrc_min_occurrence_pct: float | None = None,
    sentinel1_water_mask: np.ndarray | None = None,
    sentinel1_valid_mask: np.ndarray | None = None,
    sentinel1_efimera_mask: np.ndarray | None = None,
    sentinel1_permanente_mask: np.ndarray | None = None,
    sentinel1_seco_oscuro_mask: np.ndarray | None = None,
    sentinel1_seco_oscuro_count_grid: np.ndarray | None = None,
    vv_dry_median_db: np.ndarray | None = None,
    predicted_despues: np.ndarray | None = None,
    sentinel1_event_masks: list[np.ndarray] | None = None,
    n_eventos_con_pasada_48h: int = 0,
    stac_consultas: list[dict[str, Any]] | None = None,
    rem_estacion: dict[str, Any] | None = None,
    rem_atribucion: str | None = None,
    output_png_path: Path | None = None,
    output_hist_png_path: Path | None = None,
) -> dict[str, Any]:
    """Compara precisión, recall, IoU y falsas alarmas antes y después de incorporar Sentinel-1 como entrada.

    - Verdad de agua persistente: **solo JRC** (Sentinel-1 nunca integra la verdad).
    - Verdad de anegamiento efímero: validación cruzada por evento (mide consistencia entre eventos,
      no exactitud contra verdad externa).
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
            "desglose_falsas_alarmas": None,
            "desglose_clases_s1": None,
            "recall_por_ocurrencia_jrc": None,
            "histograma_vv_seco": None,
            "validacion_cruzada_efimera": None,
            "stac_consultas": stac_consultas or [],
            "rem_estacion": rem_estacion,
            "rem_atribucion": rem_atribucion,
            "png_desglose": None,
            "png_histograma_vv": None,
        }

    eff_min_occ = (
        float(jrc_min_occurrence_pct)
        if jrc_min_occurrence_pct is not None
        else float(SUPUESTO_JRC_MIN_OCURRENCIA_PCT.valor)
    )
    eff_high_occ = float(SUPUESTO_JRC_ALTA_OCURRENCIA_PCT.valor)
    eff_perm_db = float(SUPUESTO_S1_VV_AGUA_PERMANENTE_DB.valor)

    valid = mascara_lote & np.isfinite(jrc_occurrence_grid)
    jrc_vals = np.asarray(jrc_occurrence_grid, dtype=float)
    # Verdad persistente: exclusivamente JRC
    jrc_truth = (jrc_vals >= eff_min_occ) & valid
    s1_input = np.asarray(sentinel1_water_mask, dtype=bool) & valid
    s1_valid = (np.asarray(sentinel1_valid_mask, dtype=bool) & valid) if sentinel1_valid_mask is not None else valid

    # Entrada del modelo: solo descarta celdas donde S1 tuvo pasada válida y NO vio agua
    if predicted_despues is not None:
        pred_model = np.asarray(predicted_despues, dtype=bool)
    else:
        pred_model = np.asarray(predicted_bajos, dtype=bool) & ((~s1_valid) | s1_input)

    cell_ha = (float(pixel_size_m) ** 2) / 10_000.0
    despues = _compute_binary_confusion_metrics(pred_model, jrc_truth, valid, cell_ha)
    despues["jrc_min_occurrence_pct"] = eff_min_occ
    despues["verdad"] = "solo_jrc"

    pred_b = np.asarray(predicted_bajos, dtype=bool) & valid
    fp_antes_mask = pred_b & (~jrc_truth) & valid
    fp_descartadas_ev = fp_antes_mask & s1_valid & (~s1_input)
    fp_sin_ev = fp_antes_mask & (~s1_valid)
    fp_con_agua_s1 = fp_antes_mask & s1_valid & s1_input

    desglose = {
        "celdas_descartadas_con_evidencia": int(np.count_nonzero(fp_descartadas_ev)),
        "ha_descartadas_con_evidencia": round(int(np.count_nonzero(fp_descartadas_ev)) * cell_ha, 3),
        "celdas_siguen_sin_evidencia": int(np.count_nonzero(fp_sin_ev)),
        "ha_siguen_sin_evidencia": round(int(np.count_nonzero(fp_sin_ev)) * cell_ha, 3),
        "celdas_siguen_con_agua_s1": int(np.count_nonzero(fp_con_agua_s1)),
        "ha_siguen_con_agua_s1": round(int(np.count_nonzero(fp_con_agua_s1)) * cell_ha, 3),
    }

    desglose_clases_s1 = {
        "ha_agua_efimera": round(
            int(np.count_nonzero(np.asarray(sentinel1_efimera_mask, dtype=bool) & valid)) * cell_ha, 3
        )
        if sentinel1_efimera_mask is not None
        else 0.0,
        "ha_agua_permanente": round(
            int(np.count_nonzero(np.asarray(sentinel1_permanente_mask, dtype=bool) & valid)) * cell_ha, 3
        )
        if sentinel1_permanente_mask is not None
        else 0.0,
        "ha_seco_oscuro": round(
            int(np.count_nonzero(np.asarray(sentinel1_seco_oscuro_mask, dtype=bool) & valid)) * cell_ha, 3
        )
        if sentinel1_seco_oscuro_mask is not None
        else 0.0,
    }

    # Recall por separado para JRC alta (>= 50 %) y baja (min_occ .. < 50 %)
    jrc_alta = (jrc_vals >= eff_high_occ) & valid
    jrc_baja = (jrc_vals >= eff_min_occ) & (jrc_vals < eff_high_occ) & valid

    def _recall_subset(sub: np.ndarray, p: np.ndarray) -> float | None:
        n_sub = int(np.count_nonzero(sub))
        return round(int(np.count_nonzero(p & sub)) / n_sub, 4) if n_sub > 0 else None

    recall_por_ocurrencia = {
        "corte_alta_pct": eff_high_occ,
        "alta_ocurrencia": {
            "celdas": int(np.count_nonzero(jrc_alta)),
            "recall_antes": _recall_subset(jrc_alta, pred_b),
            "recall_despues": _recall_subset(jrc_alta, pred_model),
        },
        "baja_ocurrencia": {
            "celdas": int(np.count_nonzero(jrc_baja)),
            "recall_antes": _recall_subset(jrc_baja, pred_b),
            "recall_despues": _recall_subset(jrc_baja, pred_model),
        },
    }

    hist_stats: dict[str, Any] | None = None
    hist_png_written: str | None = None
    if vv_dry_median_db is not None:
        vv_arr = np.asarray(vv_dry_median_db, dtype=float)
        vv_lag = vv_arr[jrc_truth]
        vv_fal = vv_arr[fp_antes_mask]
        hist_stats = {
            "umbral_agua_permanente_db": eff_perm_db,
            "lagunas_jrc": _vv_distribution_stats(vv_lag, eff_perm_db),
            "falsas_alarmas": _vv_distribution_stats(vv_fal, eff_perm_db),
        }
        if output_hist_png_path is not None and (vv_lag.size > 0 or vv_fal.size > 0):
            hist_png_written = str(
                write_s1_dry_histogram_png(
                    output_hist_png_path,
                    vv_lagunas=vv_lag[np.isfinite(vv_lag)],
                    vv_falsas_alarmas=vv_fal[np.isfinite(vv_fal)],
                    threshold_db=eff_perm_db,
                )
            )

    png_written: str | None = None
    if output_png_path is not None:
        png_written = str(
            write_sentinel1_breakdown_png(
                output_png_path,
                valid_mask=valid,
                jrc_truth=jrc_truth,
                fp_descartadas_evidencia=fp_descartadas_ev,
                fp_sin_evidencia=fp_sin_ev,
                fp_con_agua_s1=fp_con_agua_s1,
            )
        )

    # Validación cruzada por evento para anegamiento efímero (A predice -> se evalúa contra B)
    cv_efimera: dict[str, Any]
    if sentinel1_event_masks and len(sentinel1_event_masks) >= 2:
        mid = len(sentinel1_event_masks) // 2
        eventos_a = sentinel1_event_masks[:mid]
        eventos_b = sentinel1_event_masks[mid:]
        mask_a = np.logical_or.reduce([np.asarray(m, dtype=bool) for m in eventos_a]) & valid
        mask_b = np.logical_or.reduce([np.asarray(m, dtype=bool) for m in eventos_b]) & valid
        pred_a = np.asarray(predicted_bajos, dtype=bool) & mask_a
        cv_metrics = _compute_binary_confusion_metrics(pred_a, mask_b, valid, cell_ha)
        cv_efimera = {
            **cv_metrics,
            "n_eventos_A": len(eventos_a),
            "n_eventos_B": len(eventos_b),
            "verdad": "s1_eventos_B_no_usados",
        }
    else:
        n_ev = len(sentinel1_event_masks) if sentinel1_event_masks else 0
        cv_efimera = {
            "status": "insuficientes_eventos",
            "n_eventos_A": n_ev,
            "n_eventos_B": 0,
        }

    # Calibración probabilística (S1 como evidencia, nunca filtro) + Brier score vs JRC
    min_lluvias_seco = int(SUPUESTO_S1_MIN_LLUVIAS_SECO_OSCURO.valor)
    delta_perm = float(SUPUESTO_S1_DELTA_PROB_AGUA_PERMANENTE.valor)
    delta_seco = float(SUPUESTO_S1_DELTA_PROB_SECO_OSCURO.valor)
    prob_antes = np.where(pred_b, 0.55, 0.05)
    prob_despues = prob_antes.copy()

    if sentinel1_seco_oscuro_count_grid is not None:
        seco_n_mask = (np.asarray(sentinel1_seco_oscuro_count_grid, dtype=int) >= min_lluvias_seco) & s1_valid & (~s1_input)
    elif sentinel1_seco_oscuro_mask is not None:
        seco_n_mask = np.asarray(sentinel1_seco_oscuro_mask, dtype=bool) & s1_valid & (~s1_input)
    else:
        seco_n_mask = np.zeros_like(valid, dtype=bool)

    prob_despues = np.where(s1_input & s1_valid, np.clip(prob_antes + delta_perm, 0.0, 1.0), prob_despues)
    prob_despues = np.where(seco_n_mask, np.clip(prob_antes + delta_seco, 0.0, 1.0), prob_despues)

    y_true = jrc_truth[valid].astype(float)
    p_ant_v = prob_antes[valid]
    p_des_v = prob_despues[valid]
    brier_antes = round(float(np.mean((p_ant_v - y_true) ** 2)), 4) if y_true.size > 0 else None
    brier_despues = round(float(np.mean((p_des_v - y_true) ** 2)), 4) if y_true.size > 0 else None

    corte_prob = 0.50
    ev_corte_metrics = _compute_binary_confusion_metrics(prob_despues >= corte_prob, jrc_truth, valid, cell_ha)

    curva_cal: list[dict[str, Any]] = []
    for lo, hi in ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)):
        in_bin = (p_des_v >= lo) & (p_des_v < hi)
        n_b = int(np.count_nonzero(in_bin))
        curva_cal.append({
            "bin": f"{lo:.1f}-{min(1.0, hi):.1f}",
            "n": n_b,
            "prob_media": round(float(np.mean(p_des_v[in_bin])), 3) if n_b > 0 else None,
            "frecuencia_jrc": round(float(np.mean(y_true[in_bin])), 3) if n_b > 0 else None,
        })

    fp_prob_antes = round(float(np.mean(prob_antes[fp_antes_mask])), 4) if np.any(fp_antes_mask) else None
    fp_prob_despues = round(float(np.mean(prob_despues[fp_antes_mask])), 4) if np.any(fp_antes_mask) else None
    fp_prob_delta = (
        round(fp_prob_despues - fp_prob_antes, 4)
        if (fp_prob_antes is not None and fp_prob_despues is not None)
        else None
    )
    brier_report = {
        "antes": brier_antes,
        "despues": brier_despues,
        "umbral_corte_prob": corte_prob,
        "precision_despues": ev_corte_metrics["precision"],
        "recall_despues": ev_corte_metrics["recall"],
        "curva_calibracion": curva_cal,
        "falsas_alarmas_prob_media": {
            "antes": fp_prob_antes,
            "despues": fp_prob_despues,
            "delta": fp_prob_delta,
            "min_lluvias": min_lluvias_seco,
            "ha_etiquetadas_bajo_seco": round(int(np.count_nonzero(fp_antes_mask & seco_n_mask)) * cell_ha, 3),
        },
    }

    return {
        "status": "ok",
        "n_eventos_con_pasada_48h": int(n_eventos_con_pasada_48h),
        "antes": antes,
        "despues": despues,
        "brier_score": brier_report,
        "desglose_falsas_alarmas": desglose,
        "desglose_clases_s1": desglose_clases_s1,
        "recall_por_ocurrencia_jrc": recall_por_ocurrencia,
        "histograma_vv_seco": hist_stats,
        "validacion_cruzada_efimera": cv_efimera,
        "stac_consultas": stac_consultas or [],
        "rem_estacion": rem_estacion,
        "rem_atribucion": rem_atribucion,
        "png_desglose": png_written,
        "png_histograma_vv": hist_png_written,
    }
