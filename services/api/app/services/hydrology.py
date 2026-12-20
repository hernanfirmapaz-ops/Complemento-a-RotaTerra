"""Orquestación del análisis topográfico e hidrología estática de Fase 1 (SDD §6.2–6.3 y §14 Fase 1)."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any

import numpy as np
import rasterio

from geoprocessing import PROCESSING_VERSION
from geoprocessing.agronomy.erosion_usle import (
    compute_usle_erosion_and_gullies,
    design_and_simulate_contour_terraces,
)
from geoprocessing.agronomy.zonation import ZONE_CATALOG, classify_hydro_agronomic_zones
from geoprocessing.dem.quality import field_mask
from geoprocessing.dem.terrain import (
    Dem,
    contours_geojson,
    fit_plane_to_field,
    slope_aspect,
    slope_for_hydrology,
)
from geoprocessing.hydrology.conditioning import condition_dem, is_whitebox_available, priority_flood_fill
from geoprocessing.hydrology.confidence import compute_confidence_indicator
from geoprocessing.hydrology.flow import (
    CODE_TO_LABEL,
    d8_direction_and_accumulation,
    default_stream_threshold_ha,
    extract_drainage_network_and_basins,
    mfd_accumulation,
)
from geoprocessing.hydrology.indices import compute_twi_and_spi
from geoprocessing.hydrology.shallow_water_2d import (
    MANNING_N_BY_COVER,
    run_2d_diffusive_wave_simulation,
)
from geoprocessing.rainfall.events import (
    SOURCE_PRESETS,
    build_event_metadata,
    parse_rainfall_csv,
)
from geoprocessing.rainfall.nrcs_cn import (
    CN_II_LOOKUP,
    compare_runoff_scenarios,
    compute_nrcs_cn,
    distribute_event_runoff_mfd,
    lookup_cn_ii,
)
from geoprocessing.rainfall.timeline import (
    extract_3d_flow_particle_paths,
    simulate_temporal_runoff,
)
from geoprocessing.satellite.nasa_power_imerg import (
    compute_monthly_water_balance,
    compute_ndvi_vigor_monitor,
    evaluate_frost_risk_and_sowing_dates,
    evaluate_real_date_waterlogging_risk,
    fetch_nasa_power_daily_series,
)
from services.api.app.core.config import SAMPLE_DIR
from services.api.app.schemas import (
    AgronomicToolkitIn,
    FieldObservationIn,
    Hydrodynamic2DIn,
    HydrologyRunIn,
    RainfallEventManualIn,
    RunoffRunIn,
)
from services.api.app.services import store

LIMITACIONES_FASE1 = [
    "Fase 1 (Hidrología estática): las direcciones D8, acumulaciones MFD/D8, depresiones y rutas de drenaje "
    "son puramente topográficas (derivadas del DEM). No representan caudales en m³/s, velocidad ni profundidad "
    "de lámina de agua ante una tormenta.",
    "El acondicionamiento selectivo ('fill_small') rellena solo micro-depresiones menores a los umbrales "
    "configurados y conserva los bajos mayores como retenciones reales.",
    "Con un DEM de 30 m (Copernicus GLO-30), las rutas potenciales reflejan el macro-drenaje de la ladera; "
    "alcantarillas, cunetas, bordos, huellas o terrazas no relevadas no están representadas.",
]


SIERRA_PRECISION_WARNING = "Precisión menor que en llanura (NMAD 0,98 m, D-012)"
SIERRA_WARNING_CODE = "zona_sierra_menor_precision"
SIERRA_LEGACY_WARNING_CODE = "zona_sierra_sin_validar"
logger = logging.getLogger(__name__)


def _sync_sierra_warning_in_terrain(
    field_id: str,
    terreno: dict[str, Any],
    *,
    is_sierra: bool = False,
) -> None:
    """Asegura que en sierra (o si ya existe un código de sierra legado) el aviso tenga código y texto D-012."""
    warnings_list = terreno.setdefault("quality", {}).setdefault("warnings", [])
    has_sierra_code = any(
        w.get("code") in (SIERRA_WARNING_CODE, SIERRA_LEGACY_WARNING_CODE) for w in warnings_list
    )
    if not is_sierra and not has_sierra_code:
        return

    changed = False
    found_sierra = False
    updated: list[dict[str, Any]] = []
    for w in warnings_list:
        code = w.get("code")
        if code in (SIERRA_WARNING_CODE, SIERRA_LEGACY_WARNING_CODE):
            if not found_sierra:
                if code != SIERRA_WARNING_CODE or w.get("message") != SIERRA_PRECISION_WARNING:
                    changed = True
                updated.append({
                    "code": SIERRA_WARNING_CODE,
                    "level": w.get("level") or "advertencia",
                    "message": SIERRA_PRECISION_WARNING,
                })
                found_sierra = True
            else:
                changed = True
        else:
            updated.append(w)

    if not found_sierra and is_sierra:
        updated.append({
            "code": SIERRA_WARNING_CODE,
            "level": "advertencia",
            "message": SIERRA_PRECISION_WARNING,
        })
        changed = True

    if changed:
        terreno["quality"]["warnings"] = updated
        store.save_terrain(field_id, terreno)


def compute_ponded_area_pct(ponded_ha: float | None, field_ha: float | None) -> float | None:
    """Calcula el porcentaje de superficie anegable respecto al área total del lote (1 decimal).

    Retorna None si falta el área del lote o el área anegable, o si el área del lote es <= 0.
    """
    if ponded_ha is None or field_ha is None:
        return None
    try:
        p = float(ponded_ha)
        f = float(field_ha)
        if f <= 0:
            return None
        return round((p / f) * 100.0, 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _compute_depression_threshold_for_source(
    dem: Dem,
    mascara: np.ndarray,
    fuente: dict[str, Any],
    quality: dict[str, Any],
) -> tuple[str | None, dict[str, Any], float, bool]:
    """Calcula el umbral de profundidad de depresiones según prioridad local/D-003/LE90 y detecta fuente desconocida."""
    from geoprocessing.dem.icesat2 import classify_dem_terrain_zone
    from geoprocessing.supuestos import (
        SUPUESTO_LE90_A_NMAD_FACTOR,
        get_depression_threshold_for_zone,
    )

    terrain_zone, zona_diag = classify_dem_terrain_zone(dem=dem, mascara_lote=mascara)
    d003_info = get_depression_threshold_for_zone(terrain_zone)
    d003_info["pendiente_regional_pct"] = zona_diag.get("pendiente_regional_pct")
    d003_info["pendiente_local_pct"] = zona_diag.get("pendiente_local_pct")
    k_conf = float(d003_info["k_confianza"])

    src_id_low = str(fuente.get("source_id") or "").strip().lower()
    nmad_local = fuente.get("vertical_nmad_local_m")
    if nmad_local is None:
        nmad_local = quality.get("vertical_nmad_local_m")
    le90_cand = fuente.get("vertical_accuracy_m")
    if le90_cand is None:
        le90_cand = quality.get("vertical_accuracy_m")

    fuente_desconocida = False
    if nmad_local is not None and float(nmad_local) > 0:
        # Prioridad 1: error medido localmente (relieve propio RTK / drone)
        vert_acc = round(k_conf * (2.0 ** 0.5) * float(nmad_local), 2)
        d003_info["fuente_umbral"] = "vertical_nmad_local_m"
        d003_info["umbral_aplicado_m"] = vert_acc
    elif "copernicus" in src_id_low or "cop30" in src_id_low:
        # Prioridad 2: Copernicus GLO-30 -> sigma por zona (D-003)
        vert_acc = float(d003_info["umbral_profundidad_m"])
        d003_info["fuente_umbral"] = "copernicus_sigma_zona_d003"
        d003_info["umbral_aplicado_m"] = vert_acc
    elif not src_id_low:
        # Prioridad 4: fuente desconocida (no asumir Copernicus)
        fuente_desconocida = True
        if le90_cand is not None and float(le90_cand) > 0:
            sigma_est = float(le90_cand) / float(SUPUESTO_LE90_A_NMAD_FACTOR.valor)
            vert_acc = round(k_conf * (2.0 ** 0.5) * sigma_est, 2)
            d003_info["fuente_umbral"] = "le90_fuente_desconocida"
        else:
            conservador_info = get_depression_threshold_for_zone(None)
            vert_acc = float(conservador_info["umbral_profundidad_m"])
            d003_info["fuente_umbral"] = "conservador_fuente_desconocida"
        d003_info["fuente_dem_desconocida"] = True
        d003_info["umbral_aplicado_m"] = vert_acc
    else:
        # Prioridad 3: otra fuente conocida -> LE90/1,645 si existe, si no umbral conservador D-003
        if le90_cand is not None and float(le90_cand) > 0:
            sigma_est = float(le90_cand) / float(SUPUESTO_LE90_A_NMAD_FACTOR.valor)
            vert_acc = round(k_conf * (2.0 ** 0.5) * sigma_est, 2)
            d003_info["fuente_umbral"] = "le90_otra_fuente"
        else:
            conservador_info = get_depression_threshold_for_zone(None)
            vert_acc = float(conservador_info["umbral_profundidad_m"])
            d003_info["fuente_umbral"] = "conservador_sin_le90"
        d003_info["umbral_aplicado_m"] = vert_acc

    return terrain_zone, d003_info, vert_acc, fuente_desconocida


def run_static_hydrology(field_id: str, params: HydrologyRunIn) -> dict:
    field = store.load_field(field_id)
    terreno = store.load_terrain(field_id)
    carpeta = store.field_dir(field_id)
    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)

    burn_lines = (
        [[[float(lon), float(lat)] for lon, lat in line] for line in params.burn_lines]
        if params.burn_lines
        else None
    )

    modo_efectivo = params.conditioning_mode
    aviso_modo: str | None = None
    if modo_efectivo == "breach" and not is_whitebox_available():
        modo_efectivo = "fill_small"
        aviso_modo = (
            "WhiteboxTools no está instalado: en lugar de abrir brechas se rellenaron solo las "
            "depresiones chicas ('fill_small'), conservando los bajos reales."
        )

    fuente = terreno.get("source", {})
    quality = terreno.get("quality", {})
    terrain_zone, d003_info, vert_acc, fuente_desconocida = _compute_depression_threshold_for_source(
        dem=dem,
        mascara=mascara,
        fuente=fuente,
        quality=quality,
    )

    z_cond, sink_depth_m, dep_id_grid, depressions = condition_dem(
        dem=dem,
        mascara_lote=mascara,
        mode=modo_efectivo,
        max_fill_depth_m=params.max_fill_depth_m,
        max_fill_area_m2=params.max_fill_area_m2,
        burn_lines_lonlat=burn_lines,
        burn_depth_m=params.burn_depth_m,
        vertical_accuracy_m=vert_acc,
        terrain_zone=terrain_zone,
    )

    if terrain_zone == "sierra":
        d003_info["aviso"] = SIERRA_PRECISION_WARNING
    _sync_sierra_warning_in_terrain(field_id, terreno, is_sierra=(terrain_zone == "sierra"))

    from geoprocessing.dem.quality import check_depression_artifacts

    dep_warn = check_depression_artifacts(
        depressions=depressions,
        vertical_accuracy_m=vert_acc,
        source_name=fuente.get("source_name") or ("fuente_dem_desconocida" if fuente_desconocida else "Copernicus"),
        terrain_zone=terrain_zone,
    )
    if dep_warn:
        existing_codes = {w.get("code") for w in terreno.get("quality", {}).get("warnings", [])}
        if "depresiones_artefacto_dem" not in existing_codes:
            terreno.setdefault("quality", {}).setdefault("warnings", []).append({
                "code": dep_warn.code,
                "level": dep_warn.level,
                "message": dep_warn.message,
            })
            store.save_terrain(field_id, terreno)

    # Guardar el DEM acondicionado como archivo derivado sin tocar dem_utm.tif ni source/
    cond_path = carpeta / "dem_conditioned_utm.tif"
    with rasterio.open(
        cond_path,
        "w",
        driver="GTiff",
        height=z_cond.shape[0],
        width=z_cond.shape[1],
        count=1,
        dtype="float32",
        crs=dem.crs,
        transform=dem.transform,
        nodata=np.nan,
        compress="deflate",
    ) as dst:
        dst.write(z_cond, 1)
        dst.update_tags(
            DERIVED_FROM="dem_utm.tif",
            CONDITIONING_MODE=params.conditioning_mode,
            CONDITIONING_MODE_APPLIED=modo_efectivo,
            MAX_FILL_DEPTH_M=str(params.max_fill_depth_m),
            MAX_FILL_AREA_M2=str(params.max_fill_area_m2),
        )

    # #47 / Spec 030: en modo 'preserve', la grilla rellena se usa SOLO para dirección de flujo (D8/MFD)
    # en las celdas con depresión real/detectada (dep_id_grid > 0), mientras la grilla original (z_cond)
    # se conserva intacta para el almacenamiento (sin alterar planos horizontales con eps).
    if modo_efectivo == "preserve" and np.any(dep_id_grid > 0):
        z_filled_flow = priority_flood_fill(z_cond, eps=1e-4)
        z_flow = np.where(dep_id_grid > 0, z_filled_flow, z_cond).astype("float32")
    else:
        z_flow = z_cond

    d8_code, d8_az, d8_cells, d8_area_m2 = d8_direction_and_accumulation(z_flow, dem.pixel)

    # Delimitación de cuenca de aporte aguas arriba y dominio activo (Spec 032 §2 / Issue #114)
    from geoprocessing.hydrology.catchment import (
        build_active_catchment_mask,
        trace_upslope_catchment,
    )
    from geoprocessing.supuestos import (
        SUPUESTO_CUENCA_DILATACION_CELDAS,
        SUPUESTO_CUENCA_DOWNSTREAM_BUFFER_M,
        SUPUESTO_CUENCA_MARGEN_MAXIMO_KM,
    )

    buffer_cand = terreno.get("parameters", {}).get("buffer_m")
    if buffer_cand is None:
        margin_km = terreno.get("catchment", {}).get("margin_km")
        if margin_km is not None:
            buffer_val = float(margin_km) * 1000.0
        else:
            # Si falta buffer_m en los metadatos del terreno, se marca la calidad como descartada (Spec 014 / #114)
            terreno.setdefault("quality", {})["calidad"] = "descartada"
            terreno.setdefault("quality", {}).setdefault("warnings", []).append({
                "code": "falta_buffer_terreno",
                "level": "error",
                "message": "Falta el parámetro 'buffer_m' en los metadatos del terreno procesado; calidad marcada como descartada.",
            })
            store.save_terrain(field_id, terreno)
            buffer_val = 0.0
    else:
        buffer_val = float(buffer_cand)

    catchment_res = trace_upslope_catchment(
        d8_code=d8_code,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        current_margin_km=round(buffer_val / 1000.0, 1),
        max_margin_km=float(SUPUESTO_CUENCA_MARGEN_MAXIMO_KM.valor),
    )
    active_mask = build_active_catchment_mask(
        catchment_mask=catchment_res.mask,
        mascara_lote=mascara,
        d8_code=d8_code,
        pixel_size_m=dem.pixel,
        downstream_buffer_m=float(SUPUESTO_CUENCA_DOWNSTREAM_BUFFER_M.valor),
        dilation_cells=int(SUPUESTO_CUENCA_DILATACION_CELDAS.valor),
    )

    mfd_cells, mfd_area_m2, mfd_balance = mfd_accumulation(
        z_flow, dem.pixel, exponent_p=params.mfd_exponent
    )

    threshold_ha = (
        float(params.stream_threshold_ha)
        if params.stream_threshold_ha is not None
        else default_stream_threshold_ha(field["area_ha"], dem.pixel)
    )

    network_geojson, subbasin_grid, outlets_info = extract_drainage_network_and_basins(
        dem=dem,
        mascara_lote=mascara,
        d8_code=d8_code,
        d8_area_m2=d8_area_m2,
        mfd_area_m2=mfd_area_m2,
        threshold_ha=threshold_ha,
        routing_basis=params.routing_basis,
    )

    contours = contours_geojson(dem, interval_m=params.contour_interval_m)

    # Calcular índices topográficos TWI y SPI + Zonificación hidro-agronómica inicial (Fase 5)
    # Pendiente filtrada para mitigar sobrestimación por ruido instrumental en llanura (Spec 014 / Auditoría Relieve)
    pct_grid, _, _ = slope_for_hydrology(dem)
    twi_grid, spi_grid = compute_twi_and_spi(mfd_area_m2, pct_grid, dem.pixel)
    agro_zone_grid, agro_zonation = classify_hydro_agronomic_zones(
        z=dem.z,
        slope_pct=pct_grid,
        sink_depth_m=sink_depth_m,
        twi=twi_grid,
        spi=spi_grid,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        depression_threshold_m=float(d003_info["umbral_profundidad_m"]),
    )

    # Spec 032 Parte 2 (#114): vía de escurrimiento (topografía + IGN + JRC), cubetas vecinas y flujo perimetral
    from rasterio.transform import array_bounds

    from geoprocessing.crs import WGS84, to_crs
    from geoprocessing.hydrology.anegamiento import summarize_depressions_vs_waterlogging
    from geoprocessing.hydrology.flowpath import (
        compute_perimeter_inflow_by_sector,
        detect_lot_in_flowpath,
        fetch_ign_hydrography_lines,
        fetch_jrc_occurrence_grid,
    )

    left, bottom, right, top = array_bounds(dem.z.shape[0], dem.z.shape[1], dem.transform)
    wgs_lons, wgs_lats = to_crs([left, right], [bottom, top], dem.crs, WGS84)
    dem_bbox_wgs84 = (min(wgs_lons), min(wgs_lats), max(wgs_lons), max(wgs_lats))
    ign_lines = fetch_ign_hydrography_lines(dem_bbox_wgs84)
    jrc_grid = fetch_jrc_occurrence_grid(dem)

    # Persistir grillas hidrológicas comprimidas para consulta rápida en malla 3D, inspector y Spec 036
    hydro_npz_kwargs: dict[str, Any] = {
        "z_cond": z_cond,
        "sink_depth_m": sink_depth_m,
        "depression_id": dep_id_grid,
        "d8_code": d8_code,
        "d8_azimuth_deg": d8_az,
        "d8_area_m2": d8_area_m2,
        "mfd_area_m2": mfd_area_m2,
        "subbasin_id": subbasin_grid,
        "twi": twi_grid,
        "spi": spi_grid,
        "agronomic_zone_id": agro_zone_grid,
        "active_mask": active_mask,
        "catchment_mask": catchment_res.mask,
    }
    if jrc_grid is not None and jrc_grid.shape == dem.z.shape:
        hydro_npz_kwargs["jrc_occurrence_pct"] = np.asarray(jrc_grid, dtype="float32")
    np.savez_compressed(carpeta / "hydrology_grids.npz", **hydro_npz_kwargs)

    deps_in_field = [d for d in depressions if d.in_field]
    real_deps_in_field = [d for d in deps_in_field if d.is_real]
    remaining_real_deps_in_field = [d for d in real_deps_in_field if not d.filled_in_run]
    deps_filled = [d for d in depressions if d.filled_in_run]
    mfd_in_field = mfd_area_m2[mascara & np.isfinite(mfd_area_m2)]
    d8_in_field = d8_area_m2[mascara & np.isfinite(d8_area_m2)]

    total_stream_len = sum(
        float(feat["properties"].get("length_m", 0.0)) for feat in network_geojson["features"]
    )
    ext_inflow_ha = sum(float(o["subbasin_external_inflow_ha"]) for o in outlets_info)

    # Pendiente media del lote por plano ajustado (FAO T0231E / Spec 014); la cruda queda de diagnóstico
    plane_res = fit_plane_to_field(dem, mascara)
    pct_raw, _, _ = slope_aspect(dem.z, dem.pixel, dem.pixel)
    raw_in_field = pct_raw[mascara & np.isfinite(pct_raw)]
    raw_mean_slope_in_field_pct = round(float(raw_in_field.mean()), 3) if raw_in_field.size else None
    mean_slope_in_field_pct = plane_res["slope_pct"]

    flowpath_info = detect_lot_in_flowpath(
        area_m2=mfd_area_m2,
        mascara_lote=mascara,
        slope_pct=pct_grid,
        pixel_size_m=dem.pixel,
        lot_geom_wgs84=field.get("geometry"),
        ign_hydrography_lines=ign_lines,
        jrc_occurrence_grid=jrc_grid,
    )
    ext_dep_ids = set(np.unique(dep_id_grid[catchment_res.mask & (~mascara)]).tolist()) - {0}
    upstream_deps = sorted(
        (d for d in depressions if d.id in ext_dep_ids and d.is_real),
        key=lambda d: float(d.min_elevation_m) + float(d.max_depth_m),
        reverse=True,
    )
    upstream_depressions_list = [
        {
            "id": int(d.id),
            "volume_m3": round(float(d.volume_m3), 1),
            "min_elevation_m": round(float(d.min_elevation_m), 3),
            "spill_elevation_m": round(float(d.min_elevation_m) + float(d.max_depth_m), 3),
            "area_ha": round(float(d.area_ha), 4),
        }
        for d in upstream_deps
    ]
    upstream_storage_m3 = round(sum(d.volume_m3 for d in upstream_deps), 1)
    perimeter_ref = compute_perimeter_inflow_by_sector(
        mascara_lote=mascara,
        d8_code=d8_code,
        d8_area_m2=d8_area_m2,
        runoff_depth_m=0.03,
        pixel_size_m=dem.pixel,
        dem_transform=dem.transform,
        dem_crs=dem.crs,
    )

    suelo_path = carpeta / "soil.json"
    suelo_cached = None
    suelo_ilegible = False
    if suelo_path.exists():
        try:
            parsed_soil = json.loads(suelo_path.read_text(encoding="utf-8"))
            if isinstance(parsed_soil, dict):
                suelo_cached = parsed_soil
            else:
                suelo_ilegible = True
                logger.warning(
                    "El archivo soil.json del lote %s (%s) no contiene un objeto JSON válido: %s",
                    field_id,
                    suelo_path,
                    type(parsed_soil).__name__,
                )
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as err:
            suelo_cached = None
            suelo_ilegible = True
            logger.warning("No se pudo leer soil.json del lote %s (%s): %s", field_id, suelo_path, err)
    from geoprocessing.hydrology.napa import compute_hand_grid

    water_table_static = field.get("water_table_depth_m")
    hand_grid_static = compute_hand_grid(dem)
    aneg_static = summarize_depressions_vs_waterlogging(
        depressions_in_field=remaining_real_deps_in_field,
        jrc_occurrence_grid=jrc_grid,
        dep_id_grid=dep_id_grid,
        mascara_lote=mascara,
        soil_group=(suelo_cached or {}).get("soil_group"),
        soil_unreadable=suelo_ilegible,
        water_table_depth_m=float(water_table_static) if water_table_static is not None else None,
        runoff_supply_m3=None,
        hand_grid=hand_grid_static,
        lot_centroid=tuple(field["centroid"]) if field.get("centroid") else None,
    )

    summary = {
        "mean_slope_in_field_pct": mean_slope_in_field_pct,
        "raw_mean_slope_in_field_pct": raw_mean_slope_in_field_pct,
        "plane_fit": plane_res,
        "depressions_count": len(depressions),
        "depressions_in_field_count": len(real_deps_in_field),
        "raw_depressions_in_field_count": len(deps_in_field),
        "real_depressions_in_field_count": len(real_deps_in_field),
        "depressions_filled_count": len(deps_filled),
        "conditioning_mode_applied": modo_efectivo,
        "total_depression_area_in_field_ha": round(sum(d.area_ha for d in remaining_real_deps_in_field), 4),
        "total_depression_volume_in_field_m3": round(sum(d.volume_m3 for d in remaining_real_deps_in_field), 1),
        "max_depression_depth_in_field_m": (
            round(float(max((d.max_depth_m for d in remaining_real_deps_in_field), default=0.0)), 3)
            if remaining_real_deps_in_field
            else 0.0
        ),
        "depresion_terreno_ha": aneg_static["depresion_terreno_ha"],
        "depresion_terreno_m3": aneg_static["depresion_terreno_m3"],
        "depresion_profundidad_max_m": aneg_static["depresion_profundidad_max_m"],
        "bajos_anegables_ha": aneg_static["bajos_anegables_ha"],
        "bajos_anegables_rango_min_ha": aneg_static["bajos_anegables_rango_min_ha"],
        "bajos_anegables_rango_max_ha": aneg_static["bajos_anegables_rango_max_ha"],
        "probabilidad_anegamiento": aneg_static["probabilidad_anegamiento"],
        "max_mfd_area_in_field_ha": round(float(mfd_in_field.max()) / 10_000.0, 3) if mfd_in_field.size else 0.0,
        "max_d8_area_in_field_ha": round(float(d8_in_field.max()) / 10_000.0, 3) if d8_in_field.size else 0.0,
        "stream_segments_count": len(network_geojson["features"]),
        "total_stream_length_m": round(total_stream_len, 1),
        "outlets_count": len(outlets_info),
        "external_inflow_ha": round(ext_inflow_ha, 3),
        "mfd_mass_balance_error": round(float(mfd_balance["relative_error"]), 8),
        "upstream_catchment_truncated": catchment_res.is_truncated,
        "upstream_catchment_margin_km": catchment_res.margin_km,
        "upstream_catchment_touches_border": catchment_res.touches_border,
        "upstream_catchment_total_ha": catchment_res.total_area_ha,
        "upstream_catchment_external_ha": catchment_res.external_area_ha,
        "upstream_catchment_warning": catchment_res.warning,
        "lote_en_via_de_escurrimiento": flowpath_info["lote_en_via_de_escurrimiento"],
        "flowpath_info": flowpath_info,
        "upstream_depressions_count": len(upstream_deps),
        "upstream_depressions_storage_m3": upstream_storage_m3,
        "upstream_depressions": upstream_depressions_list,
        "depression_threshold_d003": d003_info,
        "aviso_zona": SIERRA_PRECISION_WARNING if terrain_zone == "sierra" else None,
        "fuente_dem_desconocida": fuente_desconocida,
        "cuenca_vertiente": {
            "area_total_ha": catchment_res.total_area_ha,
            "area_externa_ha": catchment_res.external_area_ha,
            "area_interna_lote_ha": catchment_res.in_field_area_ha,
            "margen_alcanzado_km": catchment_res.margin_km,
            "cuenca_truncada": catchment_res.is_truncated,
            "lote_en_via_de_escurrimiento": flowpath_info["lote_en_via_de_escurrimiento"],
            "cauce_ign_coincidente": flowpath_info["cauce_ign_coincidente"],
            "capacidad_cubetas_vecinas_m3": upstream_storage_m3,
            "volumen_por_tramo_borde_ref_30mm": perimeter_ref["volumen_por_tramo_borde"],
            "puntos_ingreso_perimetro": perimeter_ref["puntos_ingreso_perimetro"],
            "puntos_egreso_perimetro": perimeter_ref["puntos_egreso_perimetro"],
        },
    }

    avisos = [w["message"] for w in terreno["quality"]["warnings"] if w["level"] in ("critico", "advertencia")]
    from geoprocessing.supuestos import SUPUESTO_PLANE_FIT_R2_MINIMO
    r2_min = float(SUPUESTO_PLANE_FIT_R2_MINIMO.valor)
    if plane_res.get("r_squared") is not None and plane_res["r_squared"] < r2_min:
        avisos.append(
            f"Relieve complejo multiescurrimiento (R² < {r2_min:.2f}); la pendiente del plano describe solo la tendencia macroscópica."
        )
    if aviso_modo:
        avisos.append(aviso_modo)
    if params.conditioning_mode == "fill_all" and deps_in_field:
        avisos.append(
            f"Se rellenaron todas las depresiones ({len(deps_in_field)} dentro del lote) para forzar drenaje "
            "continuo. Si el lote tiene bajos reales que retienen agua, compará con 'fill_small' o 'preserve'."
        )
    if ext_inflow_ha > 0.5:
        avisos.append(
            f"Se detectan ~{ext_inflow_ha:.1f} ha de área contribuyente externa que ingresa al lote desde aguas arriba."
        )
    if catchment_res.warning and catchment_res.warning not in avisos:
        avisos.append(catchment_res.warning)
    if terrain_zone == "sierra" and SIERRA_PRECISION_WARNING not in avisos:
        avisos.append(SIERRA_PRECISION_WARNING)
    if flowpath_info["alerta_ign"]:
        avisos.append(flowpath_info["alerta_ign"])
    elif flowpath_info["lote_en_via_de_escurrimiento"]:
        avisos.append(
            f"Vía de escurrimiento concentrado detectada (área de aporte máx. {flowpath_info['max_area_aporte_ha']:.1f} ha "
            f">= {flowpath_info['umbral_area_aporte_ha']:.0f} ha)."
        )
    if flowpath_info["cruce_ign_jrc_estado"] != "completo":
        avisos.append(f"Cruce hidrográfico externo: {flowpath_info['cruce_ign_jrc_estado']}.")

    hydro_doc = {
        "field_id": field_id,
        "processing_version": PROCESSING_VERSION,
        "processed_at": store.now_iso(),
        "parameters": {
            "conditioning_mode": params.conditioning_mode,
            "conditioning_mode_applied": modo_efectivo,
            "max_fill_depth_m": params.max_fill_depth_m,
            "max_fill_area_m2": params.max_fill_area_m2,
            "mfd_exponent": params.mfd_exponent,
            "stream_threshold_ha": threshold_ha,
            "routing_basis": params.routing_basis,
            "contour_interval_m": contours["interval_m"],
            "burn_lines_count": len(burn_lines) if burn_lines else 0,
            "burn_depth_m": params.burn_depth_m if burn_lines else 0.0,
        },
        "summary": summary,
        "depressions": [d.to_dict() for d in depressions],
        "outlets": outlets_info,
        "drainage_network": network_geojson,
        "contours": contours,
        "agronomic_zonation": agro_zonation,
        "warnings": avisos,
        "limitations": LIMITACIONES_FASE1,
    }
    store.save_hydrology(field_id, hydro_doc)
    load_hydrology_grids.cache_clear()
    return hydro_doc


@lru_cache(maxsize=8)
def load_hydrology_grids(field_id: str, processed_at: str) -> dict[str, np.ndarray]:
    npz_path = store.field_dir(field_id) / "hydrology_grids.npz"
    with np.load(npz_path) as data:
        return {k: data[k] for k in data.files}


def optional_hydrology_grids(field_id: str) -> dict[str, np.ndarray] | None:
    carpeta = store.field_dir(field_id)
    if not (carpeta / "hydrology.json").exists() or not (carpeta / "hydrology_grids.npz").exists():
        return None
    hydro = store.load_hydrology(field_id)
    return load_hydrology_grids(field_id, hydro["processed_at"])


def point_hydrology_attrs(grids: dict[str, np.ndarray], row: int, col: int) -> dict:
    code = int(grids["d8_code"][row, col])
    az = float(grids["d8_azimuth_deg"][row, col])
    d8_m2 = float(grids["d8_area_m2"][row, col])
    mfd_m2 = float(grids["mfd_area_m2"][row, col])
    sink_d = float(grids["sink_depth_m"][row, col])
    dep_id = int(grids["depression_id"][row, col])
    bas_id = int(grids["subbasin_id"][row, col])
    twi_v = float(grids["twi"][row, col]) if "twi" in grids else np.nan
    spi_v = float(grids["spi"][row, col]) if "spi" in grids else np.nan
    zone_id = int(grids["agronomic_zone_id"][row, col]) if "agronomic_zone_id" in grids else 0
    loss_v = float(grids["soil_loss_t_ha"][row, col]) if "soil_loss_t_ha" in grids else np.nan
    ndvi_v = float(grids["ndvi"][row, col]) if "ndvi" in grids else np.nan
    return {
        "sink_depth_m": round(sink_d, 3) if np.isfinite(sink_d) else None,
        "depression_id": dep_id if dep_id > 0 else None,
        "d8_code": code,
        "d8_direction": CODE_TO_LABEL.get(code, "s/d"),
        "d8_azimuth_deg": round(az, 1) if np.isfinite(az) else None,
        "d8_area_m2": round(d8_m2, 1) if np.isfinite(d8_m2) else None,
        "d8_area_ha": round(d8_m2 / 10_000.0, 4) if np.isfinite(d8_m2) else None,
        "mfd_area_m2": round(mfd_m2, 1) if np.isfinite(mfd_m2) else None,
        "mfd_area_ha": round(mfd_m2 / 10_000.0, 4) if np.isfinite(mfd_m2) else None,
        "subbasin_id": bas_id if bas_id > 0 else None,
        "twi": round(twi_v, 2) if np.isfinite(twi_v) else None,
        "spi": round(spi_v, 3) if np.isfinite(spi_v) else None,
        "agronomic_zone_id": zone_id if zone_id > 0 else None,
        "agronomic_zone_label": ZONE_CATALOG[zone_id]["label"] if zone_id in ZONE_CATALOG else None,
        "soil_loss_t_ha": round(loss_v, 3) if np.isfinite(loss_v) else None,
        "ndvi": round(ndvi_v, 3) if np.isfinite(ndvi_v) else None,
    }


LIMITACIONES_FASE2 = [
    "Fase 2 (Modelo de evento NRCS Curve Number + enrutamiento MFD): calcula escorrentía directa "
    "acumulada del evento (Q, en mm) y carga potencial acumulada por celda (runoff_load_mm / m³).",
    "NO representa profundidad instantánea de inundación (water_depth_m), velocidad física (m/s) ni "
    "hidrograma hidrodinámico 2D resuelto (SDD §6.4 y §14 Fase 2).",
    "El Número de Curva (CN) es un parámetro empírico de evento que requiere validación local con "
    "infiltración, textura, cobertura real y observaciones de campo.",
]


def get_hydrology_catalog() -> dict:
    return {
        "covers": [
            {"code": code, "label": info["label"], "cn_ii_by_soil_group": info["values"]}
            for code, info in CN_II_LOOKUP.items()
        ],
        "soil_groups": [
            {"code": "A", "description": "Grupo A — Alta infiltración (arenosos profundos, bien drenados)"},
            {"code": "B", "description": "Grupo B — Infiltración moderada (francos / franco-limosos bien estructurados)"},
            {"code": "C", "description": "Grupo C — Infiltración lenta (franco-arcillosos o con impedancia subsuperficial)"},
            {"code": "D", "description": "Grupo D — Muy baja infiltración (arcillosos expansivos, sódicos o napa somera)"},
        ],
        "antecedent_moisture_options": [
            {"code": "dry", "label": "AMC I — Seca (suelo seco al inicio del evento)"},
            {"code": "medium", "label": "AMC II — Media / Normal (condición de referencia NRCS)"},
            {"code": "wet", "label": "AMC III — Húmeda (lluvias previas recientes / suelo cercano a capacidad de campo)"},
        ],
        "rainfall_sources": [
            {"code": code, **meta} for code, meta in SOURCE_PRESETS.items() if code != "REM_SAN_LUIS"
        ],
    }


def create_manual_rainfall_event(field_id: str, payload: RainfallEventManualIn) -> dict:
    store.load_field(field_id)
    now = store.now_iso()
    start_at = payload.start_at or now
    end_at = payload.end_at or start_at
    meta, warnings = build_event_metadata(
        source_type=payload.source_type,
        total_mm=payload.total_mm,
        start_at=start_at,
        end_at=end_at,
        has_time_series=False,
        interval_minutes=None,
        custom_source_product=payload.source_product,
        custom_spatial_resolution=payload.spatial_resolution,
        quality_flag=payload.quality_flag,
        custom_uncertainty_note=payload.uncertainty_note,
    )
    event = {
        "id": store.new_id(),
        "field_id": field_id,
        "name": payload.name.strip(),
        "total_mm": round(float(payload.total_mm), 2),
        "source_type": payload.source_type,
        "start_at": start_at,
        "end_at": end_at,
        "has_time_series": False,
        "interval_minutes": None,
        "intervals": [],
        "max_intensity_mm_h": None,
        "source_metadata": meta,
        "warnings": warnings,
        "created_at": now,
    }
    events = store.list_rainfall_events(field_id)
    events.insert(0, event)
    store.save_rainfall_events(field_id, events)
    return event


def import_csv_rainfall_event(
    field_id: str,
    csv_bytes: bytes | str,
    name: str,
    source_type: str = "gauge",
    declared_total_mm: float | None = None,
) -> dict:
    store.load_field(field_id)
    rep = parse_rainfall_csv(csv_bytes, declared_total_mm=declared_total_mm)
    now = store.now_iso()
    meta, meta_warnings = build_event_metadata(
        source_type=source_type,
        total_mm=rep.total_mm,
        start_at=rep.start_at,
        end_at=rep.end_at,
        has_time_series=True,
        interval_minutes=rep.interval_minutes,
    )
    event = {
        "id": store.new_id(),
        "field_id": field_id,
        "name": name.strip() or "Tormenta CSV",
        "total_mm": rep.total_mm,
        "source_type": source_type,
        "start_at": rep.start_at,
        "end_at": rep.end_at,
        "has_time_series": True,
        "interval_minutes": rep.interval_minutes,
        "intervals": [iv.to_dict() for iv in rep.intervals],
        "max_intensity_mm_h": rep.max_intensity_mm_h,
        "source_metadata": meta,
        "warnings": rep.warnings + meta_warnings,
        "created_at": now,
    }
    events = store.list_rainfall_events(field_id)
    events.insert(0, event)
    store.save_rainfall_events(field_id, events)
    return event


def load_sample_rainfall_event(field_id: str) -> dict:
    store.load_field(field_id)
    for ev in store.list_rainfall_events(field_id):
        if ev.get("name") == "Tormenta Pluviómetro Local 80 mm (CSV 15 min)":
            return ev
    sample_csv = SAMPLE_DIR / "evento_tormenta_pluvio.csv"
    return import_csv_rainfall_event(
        field_id=field_id,
        csv_bytes=sample_csv.read_bytes(),
        name="Tormenta Pluviómetro Local 80 mm (CSV 15 min)",
        source_type="gauge",
        declared_total_mm=80.0,
    )


def _enrich_run_fields(r: dict, field_ha: float | None) -> dict:
    """Enriquece la corrida con field_area_ha y ponded_area_pct en un único formato estándar."""
    if "field_area_ha" not in r or r["field_area_ha"] is None:
        r["field_area_ha"] = round(field_ha, 1) if field_ha is not None else None
    if "ponded_area_pct" not in r or r["ponded_area_pct"] is None:
        h2d = r.get("hydrodynamic_2d_summary")
        if h2d and "ponded_area_in_field_ha" in h2d:
            r["ponded_area_pct"] = compute_ponded_area_pct(h2d.get("ponded_area_in_field_ha"), field_ha)
        else:
            r["ponded_area_pct"] = None
    return r


def list_runoff_runs(field_id: str) -> list[dict]:
    """Lista las corridas de escurrimiento de un lote con sus campos normalizados."""
    field = store.load_field(field_id)
    field_ha = float(field["area_ha"]) if field.get("area_ha") else None
    runs = store.list_runoff_runs(field_id)
    for r in runs:
        _enrich_run_fields(r, field_ha)
    return runs


def execute_runoff_run(field_id: str, payload: RunoffRunIn) -> dict:
    field = store.load_field(field_id)
    terreno = store.load_terrain(field_id)
    carpeta = store.field_dir(field_id)

    # Si aún no se corrió la hidrología estática de Fase 1, ejecutarla con parámetros por defecto
    if not (carpeta / "hydrology.json").exists() or not (carpeta / "hydrology_grids.npz").exists():
        run_static_hydrology(field_id, HydrologyRunIn())

    hydro = store.load_hydrology(field_id)
    grids = load_hydrology_grids(field_id, hydro["processed_at"])

    events = store.list_rainfall_events(field_id)
    rain_ev = next((e for e in events if e["id"] == payload.rainfall_event_id), None)
    if rain_ev is None:
        raise store.NotFound(f"rainfall_event:{payload.rainfall_event_id}")

    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)

    if payload.custom_cn_ii is not None:
        cn_ii = float(payload.custom_cn_ii)
        notes = [f"CN_II base ingresado manualmente por el usuario: {cn_ii:.1f}."]
    else:
        cn_ii, notes = lookup_cn_ii(
            cover_code=payload.cover_code,
            soil_group=payload.soil_group,
            cover_percent=payload.cover_percent,
            compaction_high=payload.compaction_high,
        )

    cn_res = compute_nrcs_cn(
        precipitation_mm=rain_ev["total_mm"],
        cn_ii_base=cn_ii,
        antecedent_moisture=payload.antecedent_moisture,
        lambda_ratio=payload.lambda_ratio,
    )

    runoff_load_mm, cumulative_runoff_m3, spatial_summary = distribute_event_runoff_mfd(
        cn_result=cn_res,
        mfd_area_m2=grids["mfd_area_m2"],
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        depression_volume_in_field_m3=hydro["summary"]["total_depression_volume_in_field_m3"],
        external_inflow_ha=hydro["summary"]["external_inflow_ha"],
    )

    run_id = store.new_id()
    run_grids_dir = carpeta / "runoff_grids"
    run_grids_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        run_grids_dir / f"{run_id}.npz",
        runoff_load_mm=runoff_load_mm,
        cumulative_runoff_m3=cumulative_runoff_m3,
    )

    cover_label = CN_II_LOOKUP.get(payload.cover_code, {}).get("label", payload.cover_code)
    auto_name = (
        payload.name.strip()
        if payload.name and payload.name.strip()
        else f"{rain_ev['total_mm']:.0f} mm · Suelo {payload.soil_group} · AMC {payload.antecedent_moisture} (CN {cn_res.cn_effective:.0f})"
    )

    _sync_sierra_warning_in_terrain(field_id, terreno, is_sierra=False)
    warnings = list(rain_ev.get("warnings", [])) + [
        w["message"] for w in terreno["quality"]["warnings"] if w["level"] in ("critico", "advertencia")
    ]
    if cn_res.runoff_q_mm == 0.0:
        warnings.append(
            f"La precipitación del evento ({cn_res.precipitation_mm:.1f} mm) no supera la abstracción inicial "
            f"Ia ({cn_res.initial_abstraction_ia_mm:.1f} mm): la escorrentía directa estimada Q es 0,0 mm."
        )

    # Indicador de confianza hidrológica (SDD-003 §3)
    terreno_src = terreno.get("source") or {}
    dem_source_id = terreno_src.get("source_id", "copernicus_glo30")
    dem_res_m = float(terreno_src.get("nominal_resolution_m", 30.0))
    # Pendiente filtrada para mitigar sobrestimación por ruido instrumental (Paso 2 / Spec 014)
    pct_run, _, _ = slope_for_hydrology(dem)
    pendiente_guardada = hydro.get("summary", {}).get("mean_slope_in_field_pct")
    if pendiente_guardada is None:
        pct_run_lote = pct_run[mascara & np.isfinite(pct_run)]
        pendiente_guardada = float(pct_run_lote.mean()) if pct_run_lote.size else None
    mean_slope_val = float(pendiente_guardada) if pendiente_guardada is not None else None
    rain_type = rain_ev.get("source_type", "regional_design")
    confidence_obj = compute_confidence_indicator(
        source_id=dem_source_id,
        resolution_m=dem_res_m,
        mean_slope_pct=mean_slope_val,
        soil_source=payload.soil_source or "default",
        rain_source_type=rain_type,
        upstream_catchment_truncated=bool(hydro.get("summary", {}).get("upstream_catchment_truncated", False)),
    )

    # Textura del suelo si está disponible (SoilGrids 2.0 ya consultado) para cálculo de K por Wischmeier
    sand_p, silt_p, clay_p = None, None, None
    try:
        ruta_suelo = store.field_dir(field_id) / "soil.json"
        if ruta_suelo.exists():
            s_info = json.loads(ruta_suelo.read_text(encoding="utf-8"))
            if s_info and s_info.get("quality") != "descartada":
                sand_p = s_info.get("sand_pct")
                silt_p = s_info.get("silt_pct")
                clay_p = s_info.get("clay_pct")
    except Exception as err:
        warnings.append(f"No se pudieron leer las propiedades de textura de soil.json para el cálculo de K: {err}")

    # Erosión hídrica USLE real para el evento y condiciones del lote
    spi_grid = grids.get("spi")
    if spi_grid is None:
        _, spi_grid = compute_twi_and_spi(grids["mfd_area_m2"], pct_run, dem.pixel)
    _, erosion_summary = compute_usle_erosion_and_gullies(
        mfd_area_m2=grids["mfd_area_m2"],
        slope_pct=pct_run,
        spi=spi_grid,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        precipitation_mm=rain_ev["total_mm"],
        runoff_q_mm=cn_res.runoff_q_mm,
        soil_group=payload.soil_group,
        cover_code=payload.cover_code,
        sand_pct=sand_p,
        silt_pct=silt_p,
        clay_pct=clay_p,
        active_mask=grids.get("active_mask") if "active_mask" in grids else None,
    )

    from geoprocessing.hydrology.flowpath import (
        assess_new_river_piping_risk,
        compute_channel_velocity_and_shear_stress,
        compute_perimeter_inflow_by_sector,
        compute_upstream_fill_and_spill,
        evaluate_return_period_amc_scenarios,
    )
    from geoprocessing.rainfall.rem_sanluis import get_rem_return_periods
    from geoprocessing.supuestos import (
        SUPUESTO_CAUCE_AREA_APORTE_MIN_HA,
        SUPUESTO_PIPING_PENDIENTE_LOESS_MIN_PCT,
    )

    runoff_depth_m = max(0.0, float(cn_res.runoff_q_mm)) / 1000.0
    hydro_summary = hydro.get("summary") or {}
    ext_ha_raw = hydro_summary.get("upstream_catchment_external_ha")
    storage_m3_raw = hydro_summary.get("upstream_depressions_storage_m3")
    upstream_deps_raw = hydro_summary.get("upstream_depressions")

    if ext_ha_raw is None or storage_m3_raw is None or upstream_deps_raw is None:
        fill_and_spill = {
            "status": "descartada",
            "calidad": "descartada",
            "motivo": "Faltan datos de cuenca de aporte externa o lista ordenada de cubetas vecinas en hydrology.json.",
            "volumen_retenido_cubetas_m3": None,
            "volumen_desborde_hacia_lote_m3": None,
        }
    else:
        fill_and_spill = compute_upstream_fill_and_spill(
            upstream_depressions=upstream_deps_raw,
            upstream_runoff_m3=float(ext_ha_raw) * 10_000.0 * runoff_depth_m,
        )
    perimeter_flow = compute_perimeter_inflow_by_sector(
        mascara_lote=mascara,
        d8_code=grids["d8_code"],
        d8_area_m2=grids["d8_area_m2"],
        runoff_depth_m=runoff_depth_m,
        pixel_size_m=dem.pixel,
        dem_transform=dem.transform,
        dem_crs=dem.crs,
    )

    # Spec 032 Parte 3 (#114): velocidad y tensión de corte en cauces, riesgo de ríos nuevos y T2..T50 con AMC III
    cauce_mask = grids["mfd_area_m2"] >= (float(SUPUESTO_CAUCE_AREA_APORTE_MIN_HA.valor) * 10_000.0)
    depth_est_grid = np.where(mascara | cauce_mask, np.maximum(runoff_depth_m, 0.0), 0.0)
    _, _, channel_hydraulics = compute_channel_velocity_and_shear_stress(
        depth_m=depth_est_grid,
        slope_m_m=pct_run / 100.0,
        channel_mask=cauce_mask if np.any(cauce_mask) else mascara,
    )
    flowpath_meta = hydro_summary.get("flowpath_info") or {}
    max_area_raw = flowpath_meta.get("max_area_aporte_ha")
    if max_area_raw is None:
        max_area_raw = hydro_summary.get("max_mfd_area_in_field_ha")
    field_doc = store.load_field(field_id)
    water_table_m = (
        float(payload.water_table_depth_m)
        if payload.water_table_depth_m is not None
        else (
            float(field_doc["water_table_depth_m"])
            if field_doc.get("water_table_depth_m") is not None
            else None
        )
    )
    mean_slope_val = hydro_summary.get("mean_slope_in_field_pct")
    is_piedemonte = (
        mean_slope_val is not None
        and float(mean_slope_val) >= float(SUPUESTO_PIPING_PENDIENTE_LOESS_MIN_PCT.valor)
    )
    riesgo_rios_nuevos = assess_new_river_piping_risk(
        max_shear_stress_n_m2=channel_hydraulics["max_shear_stress_n_m2"],
        max_area_aporte_ha=float(max_area_raw) if max_area_raw is not None else None,
        water_table_depth_m=water_table_m,
        is_loess_piedemonte=is_piedemonte,
    )

    from geoprocessing.hydrology.anegamiento import summarize_depressions_vs_waterlogging

    real_deps_run = [
        d for d in (hydro.get("depressions") or [])
        if d.get("in_field") and d.get("is_real", True) and not d.get("filled_in_run", False)
    ]
    from geoprocessing.hydrology.napa import compute_hand_grid

    hand_grid_run = compute_hand_grid(dem)
    aneg_run = summarize_depressions_vs_waterlogging(
        depressions_in_field=real_deps_run,
        jrc_occurrence_grid=grids["jrc_occurrence_pct"] if "jrc_occurrence_pct" in grids else None,
        dep_id_grid=grids["depression_id"] if "depression_id" in grids else None,
        mascara_lote=mascara,
        soil_group=payload.soil_group,
        water_table_depth_m=water_table_m,
        runoff_supply_m3=float(spatial_summary["total_runoff_supply_m3"]),
        hand_grid=hand_grid_run,
        lot_centroid=tuple(field_doc["centroid"]) if field_doc.get("centroid") else None,
    )

    lon_c, lat_c = field_doc["centroid"]
    rem_rp = get_rem_return_periods(lon_c, lat_c)
    escenarios_retorno_amc = (
        evaluate_return_period_amc_scenarios(
            cn_ii_base=cn_res.cn_ii_base,
            return_periods_mm=rem_rp["milimetros"],
            field_area_ha=field_doc["area_ha"],
            upstream_external_ha=float(ext_ha_raw) if ext_ha_raw is not None else 0.0,
            upstream_depressions=upstream_deps_raw,
            lambda_ratio=payload.lambda_ratio,
        )
        if rem_rp and rem_rp.get("milimetros")
        else []
    )

    run_doc = {
        "id": run_id,
        "field_id": field_id,
        "name": auto_name,
        "rainfall_event_id": rain_ev["id"],
        "rainfall_event_name": rain_ev["name"],
        "rainfall_source_type": rain_ev.get("source_type"),
        "rem_attribution": (
            rem_rp.get("attribution")
            if rem_rp and rem_rp.get("attribution")
            else rain_ev.get("source_metadata", {}).get("attribution")
        ),
        "model": "event_runoff_nrcs_cn_mfd_v1",
        "processing_version": PROCESSING_VERSION,
        "created_at": store.now_iso(),
        "is_active": True,
        "field_conditions": {
            "soil_group": payload.soil_group,
            "cover_code": payload.cover_code,
            "cover_label": cover_label,
            "cover_percent": payload.cover_percent,
            "compaction_high": payload.compaction_high,
            "antecedent_moisture": payload.antecedent_moisture,
            "lambda_ratio": payload.lambda_ratio,
            "custom_cn_ii": payload.custom_cn_ii,
            "water_table_depth_m": water_table_m,
        },
        "cn_result": cn_res.to_dict(),
        "spatial_summary": spatial_summary,
        "erosion_summary": erosion_summary,
        "fill_and_spill": fill_and_spill,
        "perimeter_flow": perimeter_flow,
        "channel_hydraulics": channel_hydraulics,
        "riesgo_rios_nuevos": riesgo_rios_nuevos,
        "escenarios_retorno_amc": escenarios_retorno_amc,
        "ls_mean_in_field": erosion_summary.get("ls_mean_in_field"),
        "depresion_terreno_ha": aneg_run["depresion_terreno_ha"],
        "depresion_terreno_m3": aneg_run["depresion_terreno_m3"],
        "depresion_profundidad_max_m": aneg_run["depresion_profundidad_max_m"],
        "bajos_anegables_ha": aneg_run["bajos_anegables_ha"],
        "probabilidad_anegamiento": aneg_run["probabilidad_anegamiento"],
        "confidence": confidence_obj,
        "assumptions_and_notes": notes + [
            f"Condición de humedad antecedente: {payload.antecedent_moisture} -> CN efectivo = {cn_res.cn_effective:.1f}.",
            f"Retención potencial máxima S = {cn_res.potential_retention_s_mm:.1f} mm; abstracción inicial Ia = {cn_res.initial_abstraction_ia_mm:.1f} mm (λ = {cn_res.lambda_ratio:.2f}).",
            f"Balance de masa del evento: P ({cn_res.precipitation_mm:.2f} mm) = pérdidas Ia+F ({cn_res.total_retention_losses_mm:.2f} mm) + escorrentía directa Q ({cn_res.runoff_q_mm:.2f} mm).",
        ],
        "warnings": warnings,
        "limitations": LIMITACIONES_FASE2,
    }

    field = store.load_field(field_id)
    field_ha = float(field["area_ha"]) if field.get("area_ha") else None
    _enrich_run_fields(run_doc, field_ha)

    runs = store.list_runoff_runs(field_id)
    for r in runs:
        r["is_active"] = False
    runs.insert(0, run_doc)
    store.save_runoff_runs(field_id, runs)
    load_active_runoff_grids.cache_clear()
    return run_doc


def activate_runoff_run(field_id: str, run_id: str) -> dict:
    runs = store.list_runoff_runs(field_id)
    target = None
    for r in runs:
        if r["id"] == run_id:
            r["is_active"] = True
            target = r
        else:
            r["is_active"] = False
    if target is None:
        raise store.NotFound(f"runoff_run:{run_id}")
    field = store.load_field(field_id)
    field_ha = float(field["area_ha"]) if field.get("area_ha") else None
    _enrich_run_fields(target, field_ha)
    store.save_runoff_runs(field_id, runs)
    load_active_runoff_grids.cache_clear()
    return target


def compare_two_runs(field_id: str, run_a_id: str, run_b_id: str) -> dict:
    runs = store.list_runoff_runs(field_id)
    run_a = next((r for r in runs if r["id"] == run_a_id), None)
    run_b = next((r for r in runs if r["id"] == run_b_id), None)
    if run_a is None or run_b is None:
        raise store.NotFound("No se encontraron ambas corridas para comparar.")
    return compare_runoff_scenarios(run_a, run_b)


def execute_standard_scenarios(
    field_id: str,
    soil_group: str = "B",
    cover_code: str = "soja_maiz_sd_buena",
    soil_source: str | None = None,
) -> list[dict]:
    """Ejecuta los 3 escenarios estándar de diseño (Conservador, Medio, Crítico)
    para el lote según Tarea 2.2 / SDD-003.
    """
    store.load_field(field_id)
    presets = [
        {"name": "Conservador (30 mm) · Lluvia suave", "mm": 30.0, "amc": "dry"},
        {"name": "Medio (80 mm) · Tormenta de diseño", "mm": 80.0, "amc": "medium"},
        {"name": "Crítico (130 mm) · Crecida extraordinaria", "mm": 130.0, "amc": "wet"},
    ]
    results = []
    for p in presets:
        ev = create_manual_rainfall_event(
            field_id,
            RainfallEventManualIn(
                name=p["name"],
                total_mm=p["mm"],
                source_type="manual",
            ),
        )
        run = execute_runoff_run(
            field_id,
            RunoffRunIn(
                name=p["name"],
                rainfall_event_id=ev["id"],
                soil_group=soil_group,
                cover_code=cover_code,
                antecedent_moisture=p["amc"],
                soil_source=soil_source,
            ),
        )
        results.append(run)
    # Dejar activo por omisión el escenario de diseño central (Medio 80 mm)
    if len(results) >= 2:
        activate_runoff_run(field_id, results[1]["id"])
        results[1]["is_active"] = True
        results[2]["is_active"] = False
    return results


def execute_hydrodynamic_2d_on_run(
    field_id: str,
    run_id: str,
    params: Hydrodynamic2DIn,
) -> dict:
    """Fase 4 + Fase 5: ejecuta el solver 2D de onda difusiva con ley de Manning sobre un escenario
    de escorrentía y actualiza la zonificación hidro-agronómica de RotaTerra.
    """
    field = store.load_field(field_id)
    carpeta = store.field_dir(field_id)
    runs = store.list_runoff_runs(field_id)
    target = next((r for r in runs if r["id"] == run_id), None)
    if target is None:
        raise store.NotFound(f"runoff_run:{run_id}")

    events = store.list_rainfall_events(field_id)
    rain_ev = next((e for e in events if e["id"] == target["rainfall_event_id"]), None)
    if rain_ev is None:
        raise store.NotFound(f"rainfall_event:{target['rainfall_event_id']}")

    hydro = store.load_hydrology(field_id)
    grids = load_hydrology_grids(field_id, hydro["processed_at"])
    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)

    # Si el evento tiene serie temporal CSV se usan sus intervalos reales; si es acumulado manual
    # se divide en 4 pasos uniformes de 15 min declarando explícitamente el supuesto para el solver 2D
    if rain_ev.get("has_time_series") and rain_ev.get("intervals"):
        intervals = rain_ev["intervals"]
    else:
        q_step = float(rain_ev["total_mm"]) / 4.0
        intervals = [
            {"timestamp": f"Paso {i + 1}", "precipitation_mm": q_step, "interval_minutes": 15}
            for i in range(4)
        ]
        uniform_warn = "El evento de lluvia es manual sin hietograma detallado: la lluvia se aplica de forma uniforme en 4 pasos."
        target.setdefault("warnings", [])
        if uniform_warn not in target["warnings"]:
            target["warnings"].append(uniform_warn)

    cover_code = target["field_conditions"].get("cover_code", "soja_maiz_sd_buena")
    manning_n = (
        float(params.manning_n)
        if params.manning_n is not None
        else MANNING_N_BY_COVER.get(cover_code, 0.10)
    )
    observations = store.list_observations(field_id)

    active_mask = grids.get("active_mask") if "active_mask" in grids else None

    sim2d = run_2d_diffusive_wave_simulation(
        dem=dem,
        z_cond=grids["z_cond"],
        mascara_lote=mascara,
        intervals=intervals,
        cn_ii_base=target["cn_result"]["cn_ii_base"],
        antecedent_moisture=target["field_conditions"]["antecedent_moisture"],
        lambda_ratio=target["field_conditions"]["lambda_ratio"],
        manning_n=manning_n,
        ponding_threshold_m=params.ponding_threshold_m,
        observations=observations,
        recession_minutes=params.recession_minutes,
        active_mask=active_mask,
    )

    pct_grid, _, _ = slope_for_hydrology(dem)
    twi_grid = grids["twi"] if "twi" in grids else compute_twi_and_spi(grids["mfd_area_m2"], pct_grid, dem.pixel)[0]
    spi_grid = grids["spi"] if "spi" in grids else compute_twi_and_spi(grids["mfd_area_m2"], pct_grid, dem.pixel)[1]

    agro_zone_grid, agro_zonation = classify_hydro_agronomic_zones(
        z=dem.z,
        slope_pct=pct_grid,
        sink_depth_m=grids["sink_depth_m"],
        twi=twi_grid,
        spi=spi_grid,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        max_water_depth_m=sim2d["max_water_depth_m"],
        ponding_threshold_m=params.ponding_threshold_m,
        soil_group=target["field_conditions"].get("soil_group", "B"),
        depression_threshold_m=float((hydro.get("d003_umbral_profundidad") or {}).get("umbral_profundidad_m"))
        if (hydro.get("d003_umbral_profundidad") or {}).get("umbral_profundidad_m") is not None
        else None,
    )

    # Guardar water_depth_m y velocity_m_s en el archivo .npz de la corrida
    run_npz = carpeta / "runoff_grids" / f"{run_id}.npz"
    existing_arrays = {}
    if run_npz.exists():
        with np.load(run_npz) as data:
            existing_arrays = {k: data[k] for k in data.files}
    existing_arrays["water_depth_m"] = sim2d["max_water_depth_m"]
    existing_arrays["final_water_depth_m"] = sim2d["final_water_depth_m"]
    existing_arrays["velocity_m_s"] = sim2d["max_velocity_m_s"]
    existing_arrays["agronomic_zone_id"] = agro_zone_grid
    np.savez_compressed(run_npz, **existing_arrays)

    for r in runs:
        r["is_active"] = (r["id"] == run_id)
    field_ha = float(field["area_ha"]) if field.get("area_ha") else None
    ponded_ha = sim2d["summary"].get("ponded_area_in_field_ha")
    pct = compute_ponded_area_pct(ponded_ha, field_ha)
    target["hydrodynamic_2d_summary"] = sim2d["summary"]
    target["agronomic_zonation"] = agro_zonation
    target["ponded_area_pct"] = pct
    target["bajos_anegables_ha"] = round(float(ponded_ha), 4) if ponded_ha is not None else target.get("bajos_anegables_ha")
    target["field_area_ha"] = round(field_ha, 1) if field_ha is not None else None
    store.save_runoff_runs(field_id, runs)
    load_active_runoff_grids.cache_clear()
    return target


def run_agronomic_toolkit(field_id: str, params: AgronomicToolkitIn) -> dict:
    """Ejecuta el paquete de las 8 herramientas complementarias sobre el lote:
    1. Erosión en escurrimiento (USLE + cárcavas)
    2. Balance hídrico mensual del lote (NASA POWER + Agua útil)
    3. Riesgo de anegamiento por fecha con lluvia real
    4. Curvas de nivel y Terrazas (trazado y simulación de freno de agua/erosión)
    5. Calculadora de Siembra y Fertilizante (Tablas INTA)
    6. Comparador de Rotaciones Trienales (3 años lado a lado)
    7. Monitor de Vigor (NDVI Sentinel-2 STAC COG / correlación topográfica)
    8. Riesgo de Heladas y Fechas Seguras de Siembra (NASA POWER T2M_MIN)
    """
    import json

    field = store.load_field(field_id)
    store.load_terrain(field_id)
    carpeta = store.field_dir(field_id)

    if not (carpeta / "hydrology.json").exists() or not (carpeta / "hydrology_grids.npz").exists():
        run_static_hydrology(field_id, HydrologyRunIn())

    hydro = store.load_hydrology(field_id)
    grids = dict(load_hydrology_grids(field_id, hydro["processed_at"]))
    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)
    pct_grid, _, _ = slope_for_hydrology(dem)
    twi_grid = grids["twi"] if "twi" in grids else compute_twi_and_spi(grids["mfd_area_m2"], pct_grid, dem.pixel)[0]
    spi_grid = grids["spi"] if "spi" in grids else compute_twi_and_spi(grids["mfd_area_m2"], pct_grid, dem.pixel)[1]
    zone_grid = grids.get("agronomic_zone_id")
    if zone_grid is None:
        zone_grid, _ = classify_hydro_agronomic_zones(
            dem.z, pct_grid, grids["sink_depth_m"], twi_grid, spi_grid, mascara, dem.pixel
        )

    cn_ii, _ = lookup_cn_ii(params.cover_code, params.soil_group)
    cn_storm = compute_nrcs_cn(params.storm_precipitation_mm, cn_ii, "medium", 0.2)

    sand_p, silt_p, clay_p = None, None, None
    toolkit_warnings: list[str] = []
    try:
        ruta_suelo = store.field_dir(field_id) / "soil.json"
        if ruta_suelo.exists():
            s_info = json.loads(ruta_suelo.read_text(encoding="utf-8"))
            if s_info and s_info.get("quality") != "descartada":
                sand_p = s_info.get("sand_pct")
                silt_p = s_info.get("silt_pct")
                clay_p = s_info.get("clay_pct")
    except Exception as err:
        toolkit_warnings.append(f"No se pudieron leer las propiedades de textura de soil.json para el cálculo de K: {err}")

    # 1. Erosión USLE en escurrimiento y focos de cárcavas
    soil_loss_grid, erosion_summary = compute_usle_erosion_and_gullies(
        mfd_area_m2=grids["mfd_area_m2"],
        slope_pct=pct_grid,
        spi=spi_grid,
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        precipitation_mm=params.storm_precipitation_mm,
        runoff_q_mm=cn_storm.runoff_q_mm,
        soil_group=params.soil_group,
        cover_code=params.cover_code,
        sand_pct=sand_p,
        silt_pct=silt_p,
        clay_pct=clay_p,
        active_mask=grids.get("active_mask") if "active_mask" in grids else None,
    )

    # 4. Curvas de nivel y Terrazas (simulación antes vs. después)
    terraces_sim = design_and_simulate_contour_terraces(
        dem=dem,
        mascara_lote=mascara,
        mfd_area_m2=grids["mfd_area_m2"],
        slope_pct=pct_grid,
        spi=spi_grid,
        precipitation_mm=params.storm_precipitation_mm,
        runoff_q_mm=cn_storm.runoff_q_mm,
        soil_group=params.soil_group,
        cover_code=params.cover_code,
        sand_pct=sand_p,
        silt_pct=silt_p,
        clay_pct=clay_p,
        active_mask=grids.get("active_mask") if "active_mask" in grids else None,
    )

    # 2, 3 y 8. Clima diario NASA POWER + Tmax/Tmin REM (< 30 km) para ET0 Hargreaves (FAO-56 ec. 52)
    lon_c, lat_c = field["centroid"]
    daily_series, climate_source, climate_warnings = fetch_nasa_power_daily_series(lon_c, lat_c, years=3)

    from geoprocessing.rainfall.rem_sanluis import merge_rem_temperatures_for_et0

    daily_for_wb, wb_source_label, rem_temp_meta = merge_rem_temperatures_for_et0(
        lon=lon_c,
        lat=lat_c,
        daily_rows=daily_series,
        fallback_source_label=climate_source,
    )

    water_balance = compute_monthly_water_balance(
        daily_rows=daily_for_wb,
        source_label=wb_source_label,
        soil_group=params.soil_group,
        cover_code=params.cover_code,
        latitude_deg=lat_c,
    )
    if rem_temp_meta is not None:
        water_balance["et0_temperature_source"] = rem_temp_meta

    low_zone_cells = int((mascara & (zone_grid == 4)).sum())
    low_zone_ha = (low_zone_cells * (dem.pixel ** 2)) / 10_000.0
    real_waterlogging = evaluate_real_date_waterlogging_risk(
        daily_rows=daily_series,
        source_label=climate_source,
        soil_group=params.soil_group,
        cover_code=params.cover_code,
        field_area_ha=field["area_ha"],
        low_zone_area_ha=float(low_zone_ha),
        depression_volume_m3=hydro["summary"]["total_depression_volume_in_field_m3"],
        latitude_deg=lat_c,
    )

    frost_risk = evaluate_frost_risk_and_sowing_dates(
        daily_rows=daily_series,
        source_label=climate_source,
    )

    # 7. Monitor de Vigor (NDVI Sentinel-2 L2A STAC COG / correlación topográfica)
    ndvi_res = compute_ndvi_vigor_monitor(
        dem=dem,
        mascara_lote=mascara,
        twi=twi_grid,
        agronomic_zone_id=zone_grid,
        bbox_4326=tuple(field["bbox"]),
    )

    # Guardar grillas soil_loss_t_ha y ndvi dentro de hydrology_grids.npz para visualización 3D
    # Nota API-01: hydrology.json permanece inalterado por el toolkit; no reescribir hydrology.json.
    grids["soil_loss_t_ha"] = soil_loss_grid
    if ndvi_res["grid"] is not None:
        grids["ndvi"] = ndvi_res["grid"]
    elif "ndvi" in grids:
        del grids["ndvi"]
    np.savez_compressed(carpeta / "hydrology_grids.npz", **grids)
    load_hydrology_grids.cache_clear()

    all_warnings = toolkit_warnings + list(climate_warnings)
    if not daily_series:
        all_warnings.append("NASA POWER no disponible: balance hídrico y riesgo climático en modo degradado.")
    if ndvi_res["summary"].get("status") == "unavailable":
        all_warnings.append("Sentinel-2 STAC no disponible o nubosidad excesiva: monitor de vigor en modo degradado.")

    toolkit_doc = {
        "field_id": field_id,
        "processed_at": hydro["processed_at"],
        "parameters": params.model_dump(),
        "erosion_usle": erosion_summary,
        "water_balance_monthly": water_balance,
        "real_waterlogging_by_date": real_waterlogging,
        "contour_terraces": terraces_sim,
        "ndvi_vigor_monitor": ndvi_res["summary"],
        "frost_risk_sowing": frost_risk,
        "warnings": all_warnings,
    }
    (carpeta / "toolkit.json").write_text(
        json.dumps(toolkit_doc, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return toolkit_doc


def load_agronomic_toolkit(field_id: str) -> dict:
    import json

    ruta = store.field_dir(field_id) / "toolkit.json"
    if not ruta.exists():
        raise store.NotFound(f"toolkit:{field_id}")
    return json.loads(ruta.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def load_active_runoff_grids(field_id: str, run_id: str) -> dict[str, np.ndarray] | None:
    npz_path = store.field_dir(field_id) / "runoff_grids" / f"{run_id}.npz"
    if not npz_path.exists():
        return None
    with np.load(npz_path) as data:
        return {k: data[k] for k in data.files}


def optional_active_runoff(field_id: str) -> tuple[dict, dict[str, np.ndarray]] | None:
    runs = store.list_runoff_runs(field_id)
    if not runs:
        return None
    active = next((r for r in runs if r.get("is_active")), runs[0])
    grids = load_active_runoff_grids(field_id, active["id"])
    if grids is None:
        return None
    return active, grids


LIMITACIONES_FASE3 = [
    "Fase 3 (Animación temporal simplificada por intervalos): particiona el hietograma mediante NRCS-CN "
    "incremental y un reservorio de tránsito superficial con balance de masa exacto por intervalo.",
    "Las partículas 3D representan trayectorias topográficas y volumen en tránsito por intervalo; "
    "NO representan velocidad hidrodinámica local en m/s ni altura de inundación 2D (Saint-Venant).",
]

OBSERVATION_LABELS: dict[str, str] = {
    "ponding": "Bajo / Anegamiento observado",
    "erosion": "Cárcava / Surco de erosión",
    "culvert": "Alcantarilla / Obra de paso",
    "channel": "Canal / Cuneta de drenaje",
    "terrace": "Terraza / Bordo de contención",
    "water_depth": "Marca / Medición de nivel de agua",
}


def get_runoff_timeline(field_id: str, run_id: str) -> dict:
    field = store.load_field(field_id)
    carpeta = store.field_dir(field_id)
    runs = store.list_runoff_runs(field_id)
    run_doc = next((r for r in runs if r["id"] == run_id), None)
    if run_doc is None:
        raise store.NotFound(f"runoff_run:{run_id}")

    events = store.list_rainfall_events(field_id)
    rain_ev = next((e for e in events if e["id"] == run_doc["rainfall_event_id"]), None)
    if rain_ev is None:
        raise store.NotFound(f"rainfall_event:{run_doc['rainfall_event_id']}")

    hydro = store.load_hydrology(field_id)
    grids = load_hydrology_grids(field_id, hydro["processed_at"])
    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)

    particle_paths = extract_3d_flow_particle_paths(
        dem=dem,
        d8_code=grids["d8_code"],
        mfd_area_m2=grids["mfd_area_m2"],
        max_paths=45,
    )

    if not rain_ev.get("has_time_series") or not rain_ev.get("intervals"):
        return {
            "run_id": run_doc["id"],
            "run_name": run_doc["name"],
            "rainfall_event_id": rain_ev["id"],
            "rainfall_event_name": rain_ev["name"],
            "has_time_series": False,
            "interval_minutes": None,
            "total_steps": 0,
            "rainfall_steps": 0,
            "recession_steps": 0,
            "routing_coefficient_k": None,
            "peak_step_index": None,
            "peak_transit_lamina_mm": None,
            "peak_transit_volume_m3": None,
            "max_mass_balance_error_mm": None,
            "frames": [],
            "particle_paths": particle_paths,
            "warnings": [
                "El evento de lluvia de este escenario solo tiene precipitación total acumulada (sin hietograma CSV). "
                "Conforme a SDD §4.4, no se inventa una distribución temporal; las partículas muestran únicamente "
                "las trayectorias potenciales de drenaje topográfico."
            ],
            "limitations": LIMITACIONES_FASE3,
        }

    from geoprocessing.dem.terrain import slope_for_hydrology

    pct, _, _ = slope_for_hydrology(dem)
    pct_in_field = pct[mascara & np.isfinite(pct)]
    mean_slope = float(pct_in_field.mean()) if pct_in_field.size else None

    sim = simulate_temporal_runoff(
        intervals=rain_ev["intervals"],
        cn_ii_base=run_doc["cn_result"]["cn_ii_base"],
        antecedent_moisture=run_doc["field_conditions"]["antecedent_moisture"],
        lambda_ratio=run_doc["field_conditions"]["lambda_ratio"],
        mfd_area_m2=grids["mfd_area_m2"],
        mascara_lote=mascara,
        pixel_size_m=dem.pixel,
        mean_slope_pct=mean_slope,
        depression_volume_in_field_m3=hydro["summary"]["total_depression_volume_in_field_m3"],
        external_inflow_ha=hydro["summary"]["external_inflow_ha"],
    )

    return {
        "run_id": run_doc["id"],
        "run_name": run_doc["name"],
        "rainfall_event_id": rain_ev["id"],
        "rainfall_event_name": rain_ev["name"],
        "has_time_series": True,
        "interval_minutes": sim["interval_minutes"],
        "total_steps": sim["total_steps"],
        "rainfall_steps": sim["rainfall_steps"],
        "recession_steps": sim["recession_steps"],
        "routing_coefficient_k": sim["routing_coefficient_k"],
        "peak_step_index": sim["peak_step_index"],
        "peak_transit_lamina_mm": sim["peak_transit_lamina_mm"],
        "peak_transit_volume_m3": sim["peak_transit_volume_m3"],
        "max_mass_balance_error_mm": sim["max_mass_balance_error_mm"],
        "frames": sim["frames"],
        "particle_paths": particle_paths,
        "warnings": list(rain_ev.get("warnings", [])),
        "limitations": LIMITACIONES_FASE3,
    }


def create_field_observation(field_id: str, payload: FieldObservationIn) -> dict:
    store.load_field(field_id)
    carpeta = store.field_dir(field_id)
    elev_m = None
    if (carpeta / "dem_utm.tif").exists():
        from geoprocessing.dem.terrain import point_info

        dem = Dem.open(carpeta / "dem_utm.tif")
        pt = point_info(dem, payload.lon, payload.lat)
        elev_m = pt["elevation_m"]

    now = store.now_iso()
    item = {
        "id": store.new_id(),
        "field_id": field_id,
        "observation_type": payload.observation_type,
        "label": OBSERVATION_LABELS.get(payload.observation_type, payload.observation_type),
        "lon": round(float(payload.lon), 7),
        "lat": round(float(payload.lat), 7),
        "elevation_m": elev_m,
        "notes": payload.notes.strip(),
        "value": payload.value,
        "units": payload.units.strip() if payload.units else None,
        "observed_at": payload.observed_at or now,
        "created_at": now,
    }
    items = store.list_observations(field_id)
    items.insert(0, item)
    store.save_observations(field_id, items)
    return item


def delete_field_observation(field_id: str, obs_id: str) -> None:
    store.load_field(field_id)
    items = store.list_observations(field_id)
    filtered = [it for it in items if it["id"] != obs_id]
    if len(filtered) == len(items):
        raise store.NotFound(f"observation:{obs_id}")
    store.save_observations(field_id, filtered)


def export_analysis_geojson(field_id: str) -> dict:
    """Empaqueta límite del lote, red de drenaje, curvas de nivel, salidas, depresiones y observaciones."""
    field = store.load_field(field_id)
    carpeta = store.field_dir(field_id)
    terreno = store.load_terrain(field_id) if (carpeta / "terrain.json").exists() else None
    hydro = store.load_hydrology(field_id) if (carpeta / "hydrology.json").exists() else None
    runs = store.list_runoff_runs(field_id)
    active_run = next((r for r in runs if r.get("is_active")), runs[0] if runs else None)
    observations = store.list_observations(field_id)

    features: list[dict] = [
        {
            "type": "Feature",
            "properties": {
                "layer": "field_boundary",
                "name": field["name"],
                "area_ha": field["area_ha"],
                "utm_epsg": field["utm_epsg"],
            },
            "geometry": field["geometry"],
        }
    ]

    if hydro:
        for feat in hydro["drainage_network"].get("features", []):
            features.append({
                "type": "Feature",
                "properties": {"layer": "potential_drainage_network", **feat.get("properties", {})},
                "geometry": feat["geometry"],
            })
        for feat in hydro["contours"].get("features", []):
            features.append({
                "type": "Feature",
                "properties": {"layer": "contour_line", **feat.get("properties", {})},
                "geometry": feat["geometry"],
            })
        for dep in hydro.get("depressions", []):
            if dep.get("in_field") and dep.get("is_real", True):
                features.append({
                    "type": "Feature",
                    "properties": {"layer": "depression", **dep},
                    "geometry": {"type": "Point", "coordinates": [dep["centroid_lon"], dep["centroid_lat"]]},
                })
            elif dep.get("in_field"):
                features.append({
                    "type": "Feature",
                    "properties": {"layer": "depression_indistinguishable_from_error", **dep},
                    "geometry": {"type": "Point", "coordinates": [dep["centroid_lon"], dep["centroid_lat"]]},
                })
        for out in hydro.get("outlets", []):
            features.append({
                "type": "Feature",
                "properties": {"layer": "subbasin_outlet", **out},
                "geometry": {"type": "Point", "coordinates": [out["lon"], out["lat"]]},
            })

    for obs in observations:
        features.append({
            "type": "Feature",
            "properties": {"layer": "field_observation", **obs},
            "geometry": {"type": "Point", "coordinates": [obs["lon"], obs["lat"]]},
        })

    return {
        "type": "FeatureCollection",
        "rotaterra_metadata": {
            "exported_at": store.now_iso(),
            "processing_version": PROCESSING_VERSION,
            "field_id": field["id"],
            "field_name": field["name"],
            "area_ha": field["area_ha"],
            "calculation_crs": f"EPSG:{field['utm_epsg']}",
            "dem_source": terreno["source"] if terreno else None,
            "dem_quality": terreno["quality"] if terreno else None,
            "hydrology_parameters": hydro["parameters"] if hydro else None,
            "active_runoff_scenario": {
                "name": active_run["name"],
                "cn_result": active_run["cn_result"],
                "spatial_summary": active_run["spatial_summary"],
            } if active_run else None,
            "limitations": (terreno.get("limitations", []) if terreno else []) + LIMITACIONES_FASE2 + LIMITACIONES_FASE3,
        },
        "features": features,
    }


def export_technical_report_html(field_id: str) -> str:
    """Genera un informe técnico HTML reproducible con metadatos, calidad del DEM, hidrología y limitaciones."""
    import html

    field = store.load_field(field_id)
    carpeta = store.field_dir(field_id)
    terreno = store.load_terrain(field_id) if (carpeta / "terrain.json").exists() else None
    hydro = store.load_hydrology(field_id) if (carpeta / "hydrology.json").exists() else None
    runs = store.list_runoff_runs(field_id)
    events = store.list_rainfall_events(field_id)
    toolkit = (
        json.loads((carpeta / "toolkit.json").read_text(encoding="utf-8"))
        if (carpeta / "toolkit.json").exists()
        else None
    )
    observations = store.list_observations(field_id)

    from geoprocessing.rainfall.rem_sanluis import REM_ATTRIBUTION

    uses_rem = (
        any(
            ev.get("source_type") == "REM_SAN_LUIS"
            or REM_ATTRIBUTION in str(ev.get("source_metadata") or "")
            or REM_ATTRIBUTION in str(ev.get("warnings") or "")
            for ev in events
        )
        or any(
            r.get("rainfall_source_type") == "REM_SAN_LUIS"
            or r.get("rem_attribution")
            or r.get("escenarios_retorno_amc")
            or "REM" in str(r.get("rainfall_event_name") or "")
            for r in runs
        )
        or (
            toolkit is not None
            and (
                (toolkit.get("water_balance_monthly") or {}).get("et0_temperature_source") is not None
                or "REM" in str((toolkit.get("water_balance_monthly") or {}).get("source") or "")
            )
        )
    )
    def esc(v):
        return html.escape(str(v if v is not None else "s/d"))

    rem_attr_html = (
        f'<p class="meta" style="margin-top:8px;"><strong>{esc(REM_ATTRIBUTION)}</strong></p>'
        if uses_rem
        else ""
    )
    rem_warn_li = f"<li>{esc(REM_ATTRIBUTION)}</li>" if uses_rem else ""

    def format_ponded(r: dict, field_ha: float | None) -> str:
        h2d = r.get("hydrodynamic_2d_summary") or {}
        p_ha = h2d.get("ponded_area_in_field_ha")
        pct = compute_ponded_area_pct(p_ha, field_ha)
        if pct is not None and p_ha is not None and field_ha:
            return f"<strong>{pct:.1f}%</strong> ({p_ha:.1f} ha de {round(field_ha)} ha)"
        elif p_ha is not None:
            return f"{p_ha:.1f} ha"
        return "Sin simulación 2D"

    runs_rows = "".join(
        f"<tr><td>{esc(r['name'])}</td><td>{esc(r['rainfall_event_name'])}</td>"
        f"<td>{r['cn_result']['precipitation_mm']:.1f} mm</td>"
        f"<td>{r['cn_result']['cn_effective']:.1f}</td>"
        f"<td>{r['cn_result']['initial_abstraction_ia_mm']:.1f} mm</td>"
        f"<td><strong>{r['cn_result']['runoff_q_mm']:.2f} mm</strong></td>"
        f"<td>{r['spatial_summary']['field_runoff_generated_m3']:.0f} m³</td>"
        f"<td>{r['spatial_summary']['net_outflow_potential_m3']:.0f} m³</td>"
        f"<td>{format_ponded(r, field.get('area_ha'))}</td></tr>"
        for r in runs
    ) or "<tr><td colspan='9'>Sin escenarios de escorrentía ejecutados.</td></tr>"

    obs_rows = "".join(
        f"<tr><td>{esc(o['label'])}</td><td>{o['lat']:.5f}°, {o['lon']:.5f}°</td>"
        f"<td>{esc(o['elevation_m'])} m</td><td>{esc(o['value'])} {esc(o['units'] or '')}</td>"
        f"<td>{esc(o['notes'])}</td></tr>"
        for o in observations
    ) or "<tr><td colspan='5'>Sin observaciones de campo registradas.</td></tr>"

    warnings_items = []
    if terreno:
        warnings_items.extend(w["message"] for w in terreno["quality"]["warnings"])
    if hydro:
        warnings_items.extend(hydro.get("warnings", []))
    warnings_html = "".join(f"<li>{esc(w)}</li>" for w in dict.fromkeys(warnings_items))

    return f"""<!doctype html>
<html lang="es-AR">
<head>
<meta charset="utf-8" />
<title>Informe Técnico Hidrológico — {esc(field['name'])}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; color: #0f172a; margin: 28px; line-height: 1.45; }}
  h1 {{ font-size: 1.4rem; margin-bottom: 4px; color: #065f46; }}
  h2 {{ font-size: 1.05rem; margin-top: 22px; border-bottom: 2px solid #cbd5e1; padding-bottom: 4px; }}
  .meta {{ font-size: 0.85rem; color: #475569; margin-bottom: 16px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 0.84rem; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #f1f5f9; }}
  .warn {{ background: #fffbeb; border-left: 4px solid #f59e0b; padding: 10px 14px; font-size: 0.84rem; margin-top: 12px; }}
</style>
</head>
<body>
  <h1>RotaTerra — Informe Técnico Topográfico e Hidrológico por Lote</h1>
  <div class="meta">
    Lote: <strong>{esc(field['name'])}</strong> · Superficie UTM: <strong>{field['area_ha']:.2f} ha</strong>
    · CRS métrico de cálculo: <strong>EPSG:{field['utm_epsg']}</strong>
    · Versión de motor: <code>{esc(PROCESSING_VERSION)}</code>
    · Generado: {esc(store.now_iso())}
  </div>

  <h2>1. Fuente y Calidad del Modelo Digital de Elevación (MDE)</h2>
  {f'''<table>
    <tr><th>Fuente</th><td>{esc(terreno['source']['source_name'])} ({esc(terreno['source']['surface_type'])})</td>
        <th>Resolución</th><td>{terreno['quality']['pixel_size_m']:.1f} m/píxel ({terreno['quality']['cells_in_field']} celdas en lote)</td></tr>
    <tr><th>Datum vertical</th><td>{esc(terreno['source']['vertical_datum'])}</td>
        <th>Precisión vertical declarada</th><td>±{esc(terreno['source']['vertical_accuracy_m'])} m</td></tr>
    <tr><th>Período de adquisición</th><td>{esc(terreno['source']['acquisition_start'])} a {esc(terreno['source']['acquisition_end'])}</td>
        <th>Rango de cotas en lote</th><td>{esc(terreno['quality']['elevation_field']['min'])} – {esc(terreno['quality']['elevation_field']['max'])} m s.n.m. (Δ {esc(terreno['quality']['elevation_field']['range'])} m)</td></tr>
  </table>''' if terreno else '<p>Sin MDE procesado.</p>'}

  <h2>2. Hidrología Estática (Acondicionamiento, D8, MFD, Depresiones y Cuencas)</h2>
  {f'''<table>
    <tr><th>Modo acondicionamiento</th><td>{esc(hydro['parameters'].get('conditioning_mode_applied', hydro['parameters']['conditioning_mode']))}{f" (solicitado: {esc(hydro['parameters']['conditioning_mode'])})" if hydro['parameters'].get('conditioning_mode_applied') and hydro['parameters'].get('conditioning_mode_applied') != hydro['parameters']['conditioning_mode'] else ""}</td>
        <th>Umbral red de drenaje</th><td>{esc(hydro['parameters']['stream_threshold_ha'])} ha ({esc(hydro['parameters']['routing_basis'])})</td></tr>
    <tr><th>Depresiones en lote</th><td>{hydro['summary']['depressions_in_field_count']} ({hydro['summary']['total_depression_area_in_field_ha']:.2f} ha · {hydro['summary']['total_depression_volume_in_field_m3']:.0f} m³)</td>
        <th>Aporte externo al lote</th><td>{hydro['summary']['external_inflow_ha']:.2f} ha</td></tr>
    <tr><th>Área contribuyente máx. MFD</th><td>{hydro['summary']['max_mfd_area_in_field_ha']:.2f} ha</td>
        <th>Error balance masa MFD</th><td>{hydro['summary']['mfd_mass_balance_error']:.6f}</td></tr>
  </table>''' if hydro else '<p>Sin corrida de hidrología estática.</p>'}

  <h2>3. Escenarios de Lluvia y Escorrentía Estimada (NRCS Curve Number + MFD)</h2>
  <table>
    <thead>
      <tr><th>Escenario</th><th>Evento lluvia</th><th>P</th><th>CN ef.</th><th>Ia</th><th>Escorrentía Q</th><th>Vol. generado lote</th><th>Salida neta pot.</th><th>Superficie anegable</th></tr>
    </thead>
    <tbody>{runs_rows}</tbody>
  </table>
  {rem_attr_html}

  <h2>4. Observaciones Reales de Campo y Estructuras Relevadas (CU-06)</h2>
  <table>
    <thead>
      <tr><th>Tipo</th><th>Coordenadas</th><th>Cota DEM</th><th>Medición</th><th>Notas</th></tr>
    </thead>
    <tbody>{obs_rows}</tbody>
  </table>

  <div class="warn">
    <strong>Advertencias técnicas, supuestos y limitaciones obligatorias (SDD §1.1, §5.2 y §6.4):</strong>
    <ul>
      {warnings_html}
      {rem_warn_li}
      <li>La escorrentía directa Q (mm) y la carga acumulada MFD no representan profundidad física de inundación ni reemplazan un estudio hidráulico 2D calibrado con mediciones locales.</li>
    </ul>
  </div>
</body>
</html>"""


def get_field_daily_rainfall(field_id: str, target_date: str | None = None) -> dict:
    """Obtiene el contexto climático diario para el lote, priorizando REM San Luis (< 30 km)
    para la fecha elegida y degradando a NASA POWER (~55 km), informando la estación SMN
    más cercana únicamente como referencia geográfica.
    """
    from geoprocessing.rainfall.daily_national import get_field_daily_rainfall_context
    from geoprocessing.rainfall.rem_sanluis import (
        REM_ATTRIBUTION,
        find_nearest_rem_station,
        get_rem_event_rainfall,
    )

    field = store.load_field(field_id)
    lon, lat = field["centroid"]
    ctx = get_field_daily_rainfall_context(lon, lat, target_date=target_date)

    rem_st = find_nearest_rem_station(lon, lat)
    if rem_st.get("in_range"):
        ctx["nearest_rem_station"] = rem_st
        ctx["rem_attribution"] = REM_ATTRIBUTION
        check_date = target_date or (ctx.get("selected_day") or {}).get("date")
        if check_date:
            rem_ev = get_rem_event_rainfall(lon, lat, check_date)
            if rem_ev is not None:
                ctx["rem_event_rainfall"] = rem_ev

    return ctx


def simulate_field_daily_rainfall(
    field_id: str,
    date_str: str,
    soil_group: str = "B",
    cover_code: str = "soja_maiz_sd_buena",
    cover_percent: float | None = 60.0,
    compaction_high: bool = False,
    soil_source: str | None = None,
) -> dict:
    """Simula la escorrentía y respuesta hidrológica para la lluvia de la fecha elegida.

    Prioriza la medición oficial de la REM San Luis si la estación más cercana está a menos
    de SUPUESTO_REM_DISTANCIA_MAX_KM; de lo contrario, degrada a NASA POWER (~55 km).
    """
    from geoprocessing.rainfall.daily_national import (
        find_nearest_smn_station,
        get_field_daily_rainfall_context,
    )
    from geoprocessing.rainfall.rem_sanluis import (
        REM_ATTRIBUTION,
        find_nearest_rem_station,
        get_rem_antecedent_rainfall_5d,
        get_rem_event_rainfall,
    )

    field = store.load_field(field_id)
    lon, lat = field["centroid"]

    # 1. Prioridad Spec 016 (#94 / #121 Punto 3): REM primero si está a < SUPUESTO_REM_DISTANCIA_MAX_KM
    rem_event = get_rem_event_rainfall(lon, lat, date_str)
    if rem_event is not None:
        rem_st = rem_event["station"]
        smn = find_nearest_smn_station(lon, lat)
        p_mm = float(rem_event["precipitation_mm"])
        rem_5d = rem_event.get("antecedent_5d")

        if rem_5d is not None and rem_5d.get("prior_5d_mm") is not None:
            amc_to_use = rem_5d["antecedent_moisture_amc"]
            amc_note = (
                f"Humedad antecedente 5d: {rem_5d['prior_5d_mm']:.1f} mm ({amc_to_use.upper()}) "
                f"medida por {rem_st['label']}."
            )
        else:
            nasa_ctx = get_field_daily_rainfall_context(lon, lat, target_date=date_str)
            nasa_day = nasa_ctx.get("selected_day")
            if nasa_day:
                amc_to_use = nasa_day["antecedent_moisture_amc"]
                amc_note = f"Humedad antecedente 5d: {nasa_day['prior_5d_rain_mm']:.1f} mm ({amc_to_use.upper()}) [NASA POWER]."
            else:
                amc_to_use = "medium"
                amc_note = "Humedad antecedente 5d: sin serie completa previa (asume AMC II medio)."

        ctx = {
            "status": "available",
            "source_label": rem_event["source_label"],
            "rem_attribution": REM_ATTRIBUTION,
            "nearest_smn_station": smn,
            "nearest_rem_station": rem_st,
            "rem_event_rainfall": rem_event,
            "selected_day": {
                "date": date_str,
                "precipitation_mm": p_mm,
                "antecedent_moisture_amc": amc_to_use,
                "source": rem_event["source_label"],
                "attribution": REM_ATTRIBUTION,
                "quality_flag": "medicion_estacion_rem_oficial",
            },
        }
        day = ctx["selected_day"]
        event_name = f"Día {date_str} · {p_mm:.1f} mm ({rem_st['label']} · Ref. SMN {smn['name']} a {smn['distance_km']} km)"
        source_type = "REM_SAN_LUIS"
        meta, warnings = build_event_metadata(
            source_type=source_type,
            total_mm=max(0.1, p_mm),
            start_at=f"{date_str}T00:00:00Z",
            end_at=f"{date_str}T23:59:59Z",
            has_time_series=False,
            interval_minutes=None,
            custom_source_product=rem_event["source_label"],
            custom_spatial_resolution=f"Estación puntual a {rem_st['distance_km']} km",
            quality_flag="medicion_estacion_rem_oficial",
            custom_uncertainty_note=(
                f"{REM_ATTRIBUTION}. "
                f"Precipitación diaria medida por {rem_st['label']} (< 30 km). "
                f"Estación SMN más cercana (referencia): {smn['name']} ({smn['distance_km']} km). "
                f"{amc_note}"
            ),
        )
    else:
        # 2. Fallback a NASA POWER (~55 km)
        ctx = get_field_daily_rainfall_context(lon, lat, target_date=date_str)
        if not ctx.get("selected_day"):
            raise ValueError(
                f"No se encontraron registros de precipitación diaria para la fecha '{date_str}'."
            )

        day = ctx["selected_day"]
        smn = ctx["nearest_smn_station"]
        p_mm = float(day["precipitation_mm"])

        rem_st = find_nearest_rem_station(lon, lat)
        amc_to_use = day["antecedent_moisture_amc"]
        amc_note = f"Humedad antecedente 5d: {day['prior_5d_rain_mm']:.1f} mm ({amc_to_use.upper()}) [NASA POWER]."

        rem_used = False
        if rem_st.get("in_range"):
            rem_5d = get_rem_antecedent_rainfall_5d(rem_st["id"], day["date"], latitude_deg=lat)
            if rem_5d is not None and rem_5d.get("prior_5d_mm") is not None:
                amc_to_use = rem_5d["antecedent_moisture_amc"]
                amc_note = (
                    f"Humedad antecedente 5d: {rem_5d['prior_5d_mm']:.1f} mm ({amc_to_use.upper()}) "
                    f"medida por {rem_st['label']}."
                )
                ctx["nearest_rem_station"] = rem_st
                ctx["rem_antecedent_moisture"] = rem_5d
                ctx["rem_attribution"] = REM_ATTRIBUTION
                rem_used = True

        rem_tag = f" · {rem_st['label']}" if rem_used else ""
        rem_note_prefix = f"{REM_ATTRIBUTION}. " if rem_used else ""
        event_name = (
            f"Día {day['date']} · {p_mm:.1f} mm (NASA POWER{rem_tag} · Ref. SMN {smn['name']} a {smn['distance_km']} km)"
        )
        source_type = "NASA_POWER"
        meta, warnings = build_event_metadata(
            source_type=source_type,
            total_mm=max(0.1, p_mm),
            start_at=f"{day['date']}T00:00:00Z",
            end_at=f"{day['date']}T23:59:59Z",
            has_time_series=False,
            interval_minutes=None,
            custom_source_product="NASA POWER (MERRA-2 / GPCP · ~55 km)",
            custom_spatial_resolution="0,5° (~55 km)",
            quality_flag="modelo_reanalisis_regional",
            custom_uncertainty_note=(
                f"{rem_note_prefix}"
                f"Lluvia regional estimada (~55 km), no es la medición de su campo. "
                f"Estación SMN más cercana (referencia, sin datos conectados): {smn['name']} ({smn['distance_km']} km). "
                f"{amc_note}"
            ),
        )

    now = store.now_iso()
    event = {
        "id": store.new_id(),
        "field_id": field_id,
        "name": event_name,
        "total_mm": round(p_mm, 2),
        "source_type": source_type,
        "start_at": f"{day['date']}T00:00:00Z",
        "end_at": f"{day['date']}T23:59:59Z",
        "has_time_series": False,
        "interval_minutes": None,
        "intervals": [],
        "max_intensity_mm_h": None,
        "source_metadata": meta,
        "warnings": warnings,
        "created_at": now,
    }
    events = store.list_rainfall_events(field_id)
    events.insert(0, event)
    store.save_rainfall_events(field_id, events)

    # Crear y ejecutar la corrida de escorrentía con la humedad antecedente real del día
    runoff_payload = RunoffRunIn(
        name=f"Lluvia diaria {day['date']} ({p_mm:.1f} mm · AMC {amc_to_use.upper()})",
        rainfall_event_id=event["id"],
        soil_group=soil_group,
        cover_code=cover_code,
        cover_percent=cover_percent,
        compaction_high=compaction_high,
        antecedent_moisture=amc_to_use,
        lambda_ratio=0.2,
        soil_source=soil_source,
    )
    runoff_res = execute_runoff_run(field_id, runoff_payload)

    return {
        "context": ctx,
        "event": event,
        "runoff_run": runoff_res,
    }


def get_or_compute_rainfall_ladder(
    field_id: str,
    soil_group: str | None = None,
    amc: str | None = None,
    cover_code: str | None = None,
    step_size_mm: int | None = None,
) -> dict[str, Any]:
    """Obtiene o computa la escalera precalculada de respuesta hidrológica (Spec 031 / Issue #113)."""
    field = store.load_field(field_id)
    _terreno = store.load_terrain(field_id)
    hydro = store.load_hydrology(field_id)
    grids = load_hydrology_grids(field_id, hydro["processed_at"])

    carpeta = store.field_dir(field_id)
    dem = Dem.open(carpeta / "dem_utm.tif")
    mascara = field_mask(field["geometry"], field["utm_epsg"], dem.transform, dem.z.shape)
    pct_grid, _, _ = slope_for_hydrology(dem)
    spi_grid = grids["spi"]
    mfd_area = grids["mfd_area_m2"]
    active_mask = grids.get("active_mask")

    # Validar resumen hidrológico estático
    if "summary" not in hydro or not hydro["summary"]:
        raise ValueError(
            f"El lote '{field_id}' no posee resumen hidrológico estático procesado (requiere ejecución previa de hidrología estática)."
        )
    summary = hydro["summary"]
    if "total_depression_volume_in_field_m3" not in summary:
        raise ValueError(
            f"El resumen hidrológico del lote '{field_id}' no contiene métricas de retención en depresiones."
        )

    dep_vol = float(summary["total_depression_volume_in_field_m3"])
    dep_area = float(summary["total_depression_area_in_field_ha"])
    ext_inflow = float(summary["external_inflow_ha"])

    # Leer textura de suelo si existe
    sand_p, silt_p, clay_p = None, None, None
    s_info = store.load_soil(field_id)
    effective_soil_group = soil_group
    if s_info and s_info.get("quality") != "descartada":
        sand_p = s_info.get("sand_pct")
        silt_p = s_info.get("silt_pct")
        clay_p = s_info.get("clay_pct")
        if not effective_soil_group and s_info.get("soil_group"):
            effective_soil_group = s_info.get("soil_group")

    if not effective_soil_group:
        # Sin suelo asignado o derivado no se puede calcular CN de forma físicamente confiable
        return {
            "field_id": field_id,
            "status": "sin_datos",
            "parameters": {
                "soil_id": None,
                "amc": amc,
                "cover_type": cover_code,
                "cn_base": None,
            },
            "benchmark_timing_ms": 0.0,
            "step_size_mm": step_size_mm or 10,
            "critical_ponding_threshold_mm": None,
            "return_periods_station": None,
            "ladder": [],
            "from_cache": False,
        }

    from geoprocessing.supuestos import (
        SUPUESTO_ESCALERA_AMC_DEFECTO,
        SUPUESTO_ESCALERA_COBERTURA_DEFECTO,
    )

    final_soil = effective_soil_group
    used_default_amc = amc is None
    final_amc = amc or str(SUPUESTO_ESCALERA_AMC_DEFECTO.valor)

    used_default_cover = cover_code is None
    final_cover = cover_code or str(SUPUESTO_ESCALERA_COBERTURA_DEFECTO.valor)

    from geoprocessing.rainfall.ladder import compute_rainfall_ladder

    ladder_dict = compute_rainfall_ladder(
        field_id=field_id,
        mascara_lote=mascara,
        mfd_area_m2=mfd_area,
        slope_pct=pct_grid,
        spi=spi_grid,
        pixel_size_m=dem.pixel,
        depression_volume_in_field_m3=dep_vol,
        depression_area_in_field_ha=dep_area,
        external_inflow_ha=ext_inflow,
        soil_group=final_soil,
        cover_code=final_cover,
        amc=final_amc,
        sand_pct=sand_p,
        silt_pct=silt_p,
        clay_pct=clay_p,
        active_mask=active_mask,
        step_size_override_mm=step_size_mm,
    )

    ladder_dict["parameters"]["used_default_amc"] = used_default_amc
    ladder_dict["parameters"]["used_default_cover"] = used_default_cover

    from geoprocessing.rainfall.idf import get_rem_idf_for_location
    from geoprocessing.rainfall.rem_sanluis import get_rem_return_periods

    lon, lat = field.get("centroid", (-65.5046, -33.6786))
    rp_station = get_rem_return_periods(lon, lat)
    idf_station = get_rem_idf_for_location(lon, lat)
    if rp_station is not None and idf_station is not None:
        rp_station["idf"] = idf_station
    elif rp_station is None and idf_station is not None:
        rp_station = {
            "station_id": idf_station["station_id"],
            "station_name": idf_station["station_name"],
            "distance_km": idf_station["distance_km"],
            "method": idf_station["method"],
            "milimetros": idf_station["milimetros_24h"],
            "attribution": idf_station["attribution"],
            "source_citation": (
                f"{idf_station['attribution']}. "
                f"{idf_station['method']} ({idf_station['n_local_years']} años completos locales)."
            ),
            "idf": idf_station,
        }
    ladder_dict["return_periods_station"] = rp_station
    return ladder_dict


class MonteCarloPreconditionError(ValueError):
    """Error de precondición (409) cuando el lote no tiene corrida hidrológica previa para Monte Carlo."""


def _monte_carlo_path(field_id: str):
    return store.field_dir(field_id) / "monte_carlo.json"


def get_monte_carlo_status(field_id: str) -> dict[str, Any]:
    """Devuelve el último resultado o estado de Monte Carlo guardado para el lote (#101)."""
    import json

    store.load_field(field_id)
    p = _monte_carlo_path(field_id)
    if not p.exists():
        return {"status": "no_calculado", "field_id": field_id}
    return json.loads(p.read_text(encoding="utf-8"))


def _execute_and_save_monte_carlo(
    field_id: str,
    *,
    n_realizations: int | None,
    seed: int | None,
    precipitation_mm: float,
    cn_ii_base: float,
) -> dict[str, Any]:
    import json

    from geoprocessing.crs import utm_epsg
    from geoprocessing.dem.icesat2 import classify_dem_terrain_zone
    from geoprocessing.hydrology.monte_carlo import (
        estimate_monte_carlo_runtime_s,
        run_monte_carlo_uncertainty,
    )

    field = store.load_field(field_id)
    store.load_terrain(field_id)
    dem_path = store.field_dir(field_id) / "dem_utm.tif"
    if not dem_path.exists():
        raise store.NotFound("dem_utm.tif")

    dem = Dem.open(dem_path)
    epsg = utm_epsg(*field["centroid"])
    mascara = field_mask(field["geometry"], epsg, dem.transform, dem.z.shape)

    zona: str | None = None
    try:
        hydro = store.load_hydrology(field_id)
        zona = ((hydro.get("summary") or {}).get("depression_threshold_d003") or {}).get("zona")
    except store.NotFound:
        zona = None
    if not zona:
        zona, _ = classify_dem_terrain_zone(dem=dem, mascara_lote=mascara)

    est = estimate_monte_carlo_runtime_s(dem.z.size, n_realizations)
    mc_raw = run_monte_carlo_uncertainty(
        dem=dem,
        mascara_lote=mascara,
        terrain_zone=zona,
        cn_ii_base=cn_ii_base,
        precipitation_mm=precipitation_mm,
        n_realizations=n_realizations,
        seed=seed,
    )
    prob_grid = mc_raw.pop("probabilidad_retencion_pct")
    payload = {
        **mc_raw,
        "field_id": field_id,
        "estimacion": est,
        "rows": int(prob_grid.shape[0]),
        "cols": int(prob_grid.shape[1]),
        "probabilidad_retencion_pct": [
            None if not np.isfinite(v) else float(v) for v in prob_grid.ravel()
        ],
    }
    _monte_carlo_path(field_id).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def run_or_schedule_monte_carlo(
    field_id: str,
    *,
    n_realizations: int | None = None,
    seed: int | None = None,
    precipitation_mm: float | None = None,
    cn_ii_base: float | None = None,
    background_tasks: Any = None,
) -> dict[str, Any]:
    """Ejecuta Monte Carlo (#101) usando el CN II real y lluvia de la última corrida hidrológica (409 si falta)."""
    import json

    from geoprocessing.hydrology.monte_carlo import estimate_monte_carlo_runtime_s

    store.load_field(field_id)
    store.load_terrain(field_id)
    dem_path = store.field_dir(field_id) / "dem_utm.tif"
    if not dem_path.exists():
        raise store.NotFound("dem_utm.tif")

    runs = store.list_runoff_runs(field_id)
    active_run = next((r for r in runs if r.get("is_active")), None) or (runs[-1] if runs else None)
    if active_run is None:
        raise MonteCarloPreconditionError(
            "El lote no tiene ninguna corrida hidrológica ejecutada. Corré primero una lluvia para obtener el CN II real del lote."
        )
    cn_res = active_run.get("cn_result") or {}
    real_cn = cn_res.get("cn_ii_base")
    real_pp = cn_res.get("precipitation_mm")
    if real_cn is None or real_pp is None:
        raise MonteCarloPreconditionError(
            "La última corrida hidrológica no registra CN II o precipitación válidos para Monte Carlo."
        )

    eff_cn = float(cn_ii_base) if cn_ii_base is not None else float(real_cn)
    eff_pp = float(precipitation_mm) if precipitation_mm is not None else float(real_pp)

    dem = Dem.open(dem_path)
    est = estimate_monte_carlo_runtime_s(dem.z.size, n_realizations)

    if est["ejecutar_en_segundo_plano"] and background_tasks is not None:
        running_doc = {
            "status": "running",
            "field_id": field_id,
            "estimacion": est,
        }
        _monte_carlo_path(field_id).write_text(json.dumps(running_doc, ensure_ascii=False), encoding="utf-8")
        background_tasks.add_task(
            _execute_and_save_monte_carlo,
            field_id,
            n_realizations=n_realizations,
            seed=seed,
            precipitation_mm=eff_pp,
            cn_ii_base=eff_cn,
        )
        return running_doc

    return _execute_and_save_monte_carlo(
        field_id,
        n_realizations=n_realizations,
        seed=seed,
        precipitation_mm=eff_pp,
        cn_ii_base=eff_cn,
    )

