"""Validación altimétrica de modelos digitales de elevación con ICESat-2 ATL08 (Issue #20, Spec 012, Refs #125).

Implementa:
1. Ingesta y filtrado de calidad estricto de geosegmentos de terreno de 20 m (ATL08 v007, #125)
   y segmentos de 100 m de ICESat-2 ATL08 según el ATBD (Neuenschwander et al.; secciones sin verificar).
2. Conversión geodésica analítica real de datum vertical (WGS84 elipsoidal a EGM2008 / EGM96)
   mediante pyproj y recortes .gtx locales en data/geoid/ (100 % offline).
3. Validación a dos niveles:
   - Por lote: trazas que cruzan el lote ± 1 km (SUPUESTO_ATL08_BUFFER_LOTE_M), con alerta
     calidad: "dudosa" si hay menos de 10 segmentos (SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE).
   - Regional (San Luis y franja de borde de provincias limítrofes): análisis comparativo de
     Copernicus GLO-30, Google GEM-15 DTM y NASADEM, con validación cruzada por bloques espaciales
     (Spatial Block Cross-Validation).
4. Estratificación por cobertura (suelo desnudo vs. vegetación) y por geomorfología
   (llanura medanosa, piedemonte, sierra), contrastando el error con las lomas eólicas
   típicas de ≤ 1,5 m (SEGEMAR Boletín 348 pág. 74).
5. Salidas estandarizadas: error_relieve_rmse_m para RotaTerra y NMAD regional por fuente
   para el umbral de depresiones (#105).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.transform import rowcol
from shapely.geometry import Point, shape

from geoprocessing.dem.validation import (
    compute_robust_stats,
    convert_ellipsoidal_to_orthometric,
    spatial_block_cross_validation,
)
from geoprocessing.supuestos import (
    SUPUESTO_ATL08_BUFFER_LOTE_M,
    SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M,
    SUPUESTO_ATL08_MAX_INCERTIDUMBRE_TERRENO_M,
    SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE,
    SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M,
)


@dataclass
class ATL08Segment:
    """Segmento / geosegmento de ICESat-2 ATL08 (v007 20 m o estándar 100 m).

    Campos del producto ATL08 (Neuenschwander et al., ATBD ATL08; secciones sin verificar):
    - segment_id: identificador secuencial a lo largo de la traza.
    - latitude: latitud geodésica del centroide (WGS84, grados; soporta latitude_20 en v007).
    - longitude: longitud geodésica del centroide (WGS84, grados; soporta longitude_20 en v007).
    - h_te_best_fit_m: altura de terreno ajustada sobre el elipsoide WGS84 (soporta h_te_best_fit_20m en v007).
    - h_te_uncertainty_m: incertidumbre estimada de la altura de terreno (h_te_uncertainty; ATBD sección y ec. sin verificar).
    - h_canopy_m: altura de vegetación relativa percentil 98 (h_canopy; ATBD sección sin verificar).
    - cloud_flag_atm: bandera de confianza de nubes (0 = cielo despejado; ATBD sección sin verificar).
    - night_flag: 1 = pase nocturno, 0 = pase diurno.
    - terrain_slope: pendiente a lo largo de la traza (adimensional/radianes).
    - granule_id: nombre del archivo HDF5 de origen.
    - acquisition_date: fecha de adquisición (YYYY-MM-DD).
    """

    segment_id: int | str
    latitude: float
    longitude: float
    h_te_best_fit_m: float
    h_te_uncertainty_m: float
    h_canopy_m: float = 0.0
    cloud_flag_atm: int = 0
    night_flag: int = 1
    terrain_slope: float = 0.0
    granule_id: str = ""
    acquisition_date: str = ""
    lote_asociado: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _first_present(props: dict[str, Any], *keys: str) -> Any:
    """Devuelve el primer valor no nulo presente en props para las claves dadas, o None."""
    for k in keys:
        if k in props and props[k] is not None:
            return props[k]
    return None


def _parse_atl08_segment(item: dict[str, Any] | ATL08Segment) -> ATL08Segment | None:
    """Parsea un segmento ATL08 sin valores por omisión silenciosos para campos obligatorios.

    Si falta cualquiera de los campos esenciales (segment_id, latitude, longitude,
    h_te_best_fit_m, h_te_uncertainty_m, cloud_flag_atm, night_flag) o no son finitos,
    devuelve None para que el segmento sea descartado y contabilizado.
    """
    if isinstance(item, ATL08Segment):
        return item

    if not isinstance(item, dict):
        return None

    props = item.get("properties", item)
    if not isinstance(props, dict):
        return None

    geom = item.get("geometry")
    coords = geom.get("coordinates", [None, None]) if isinstance(geom, dict) else [None, None]
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        coords = [None, None]

    seg_id = _first_present(props, "segment_id", "id")
    lat_raw = _first_present(props, "latitude_20", "latitude", "lat")
    if lat_raw is None:
        lat_raw = coords[1]
    lon_raw = _first_present(props, "longitude_20", "longitude", "lon")
    if lon_raw is None:
        lon_raw = coords[0]

    h_te_raw = _first_present(props, "h_te_best_fit_20m", "h_te_best_fit_m", "h_te_bestfit", "cota_wgs84_m")
    unc_raw = _first_present(props, "h_te_uncertainty_m", "h_te_uncertainty")
    cloud_raw = _first_present(props, "cloud_flag_atm")
    night_raw = _first_present(props, "night_flag")

    if any(v is None for v in (seg_id, lat_raw, lon_raw, h_te_raw, unc_raw, cloud_raw, night_raw)):
        return None

    canopy_raw = _first_present(props, "h_canopy_20m", "h_canopy_m", "h_canopy")
    slope_raw = _first_present(props, "terrain_slope")

    try:
        lat = float(lat_raw)
        lon = float(lon_raw)
        h_te = float(h_te_raw)
        unc = float(unc_raw)
        cloud = int(cloud_raw)
        night = int(night_raw)
        canopy = float(canopy_raw) if canopy_raw is not None else float("nan")
        slope = float(slope_raw) if slope_raw is not None else 0.0
    except (TypeError, ValueError):
        return None

    if not (np.isfinite(lat) and np.isfinite(lon) and np.isfinite(h_te) and np.isfinite(unc)):
        return None

    return ATL08Segment(
        segment_id=seg_id,
        latitude=lat,
        longitude=lon,
        h_te_best_fit_m=h_te,
        h_te_uncertainty_m=unc,
        h_canopy_m=canopy,
        cloud_flag_atm=cloud,
        night_flag=night,
        terrain_slope=slope,
        granule_id=str(props.get("granule_id") or ""),
        acquisition_date=str(props.get("acquisition_date") or ""),
        lote_asociado=str(props.get("lote_asociado") or ""),
    )


def filter_atl08_segments_with_stats(
    segments: list[dict[str, Any] | ATL08Segment],
    max_uncertainty_m: float | None = None,
    require_clear_sky: bool = True,
    only_bare_ground: bool = False,
    require_night: bool = False,
) -> tuple[list[ATL08Segment], dict[str, int]]:
    """Filtra segmentos ATL08 y devuelve (segmentos_validos, conteo_descartes).

    Si falta cualquiera de los campos obligatorios al parsear, el segmento se descarta
    y se contabiliza en 'descartados_campos_faltantes'.
    """
    max_unc = (
        float(max_uncertainty_m)
        if max_uncertainty_m is not None
        else float(SUPUESTO_ATL08_MAX_INCERTIDUMBRE_TERRENO_M.valor)
    )
    max_canopy = float(SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M.valor)

    filtered: list[ATL08Segment] = []
    descartados_faltantes = 0
    descartados_calidad = 0

    for item in segments:
        seg = _parse_atl08_segment(item)
        if seg is None:
            descartados_faltantes += 1
            continue

        # Filtro 1: Validez numérica y elipsoidal finita
        if not np.isfinite(seg.h_te_best_fit_m) or seg.h_te_best_fit_m <= -100.0 or seg.h_te_best_fit_m >= 9000.0:
            descartados_calidad += 1
            continue

        # Filtro 2: Incertidumbre del terreno (h_te_uncertainty; ATBD sección sin verificar)
        if seg.h_te_uncertainty_m > max_unc or not np.isfinite(seg.h_te_uncertainty_m):
            descartados_calidad += 1
            continue

        # Filtro 3: Bandera atmosférica de nubes (cloud_flag_atm; ATBD sección sin verificar)
        if require_clear_sky and seg.cloud_flag_atm != 0:
            descartados_calidad += 1
            continue

        # Filtro 4: Condición nocturna (night_flag)
        if require_night and seg.night_flag != 1:
            descartados_calidad += 1
            continue

        # Filtro 5: Suelo desnudo (h_canopy; ATBD sección sin verificar)
        if only_bare_ground and (not np.isfinite(seg.h_canopy_m) or seg.h_canopy_m > max_canopy):
            descartados_calidad += 1
            continue

        filtered.append(seg)

    stats = {
        "total_entrada": len(segments),
        "descartados_campos_faltantes": descartados_faltantes,
        "descartados_calidad": descartados_calidad,
        "validos": len(filtered),
    }
    return filtered, stats


def filter_atl08_segments(
    segments: list[dict[str, Any] | ATL08Segment],
    max_uncertainty_m: float | None = None,
    require_clear_sky: bool = True,
    only_bare_ground: bool = False,
    require_night: bool = False,
) -> list[ATL08Segment]:
    """Aplica filtros de calidad del producto ATL08 (ATBD Neuenschwander et al.; secciones sin verificar).

    - Incertidumbre de terreno: h_te_uncertainty <= max_uncertainty_m (umbral calibrable).
    - Nubes: cloud_flag_atm == 0 (cielo despejado sin scattering).
    - Suelo desnudo: h_canopy <= max_canopy (umbral calibrable).
    - Condición nocturna: night_flag == 1 (menor ruido de fondo solar).
    Soporta geosegmentos de 20 m de ATL08 v007 (h_te_best_fit_20m, latitude_20, longitude_20)
    y segmentos estándar de 100 m. Descarta segmentos con campos obligatorios faltantes.
    """
    filtered, _ = filter_atl08_segments_with_stats(
        segments=segments,
        max_uncertainty_m=max_uncertainty_m,
        require_clear_sky=require_clear_sky,
        only_bare_ground=only_bare_ground,
        require_night=require_night,
    )
    return filtered


def classify_terrain_zone(
    slope_pct: float | None = None,
    elevation_m: float | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> str:
    """Clasifica la unidad morfológica del terreno en San Luis.

    Categorías:
    - 'llanura_medanosa': planicie eólica medanosa central/sur (pendiente < 1,5 %, lomas ≤ 1,5 m).
    - 'piedemonte': rampa de piedemonte y transición serrana (pendiente 1,5 % a 6,0 % o cota 750 a 1100 m).
    - 'sierra': relieve montañoso escarpado (pendiente > 6,0 % o cota > 1100 m).
    """
    s = float(slope_pct) if slope_pct is not None else None
    e = float(elevation_m) if elevation_m is not None else None

    if s is not None:
        if s > 6.0:
            return "sierra"
        elif s >= 1.5:
            return "piedemonte"
        else:
            return "llanura_medanosa"

    if e is not None:
        if e > 1100.0:
            return "sierra"
        elif e >= 750.0:
            return "piedemonte"
        else:
            return "llanura_medanosa"

    # Clasificación geográfica aproximada si no hay pendiente ni cota
    if lat is not None and lon is not None:
        if lat > -33.2 and lon < -65.9:
            return "sierra"
        elif lat > -33.5:
            return "piedemonte"

    return "llanura_medanosa"


def sample_dem_bilinear(dem_path: Path | str, lon: float, lat: float) -> float | None:
    """Muestrea un ráster DEM mediante interpolación bilineal en coordenadas geográficas WGS84."""
    import pyproj

    with rasterio.open(dem_path) as src:
        # Reproyectar (lon, lat) WGS84 al CRS del DEM si difiere
        if src.crs != "EPSG:4326":
            transformer = pyproj.Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            x, y = transformer.transform(lon, lat)
        else:
            x, y = lon, lat

        # Verificar si cae dentro de los límites del ráster
        b = src.bounds
        if not (b.left <= x <= b.right and b.bottom <= y <= b.top):
            return None

        # Coordenadas continuas de fila y columna
        # transform: x = a*col + b*row + c ; y = d*col + e*row + f
        inv_trans = ~src.transform
        col_cont, row_cont = inv_trans @ (x, y)

        c0 = int(np.floor(col_cont))
        r0 = int(np.floor(row_cont))
        c1 = c0 + 1
        r1 = r0 + 1

        if c0 < 0 or r0 < 0 or c1 >= src.width or r1 >= src.height:
            # En el borde: tomar el píxel más cercano
            r_idx, c_idx = rowcol(src.transform, x, y)
            if 0 <= r_idx < src.height and 0 <= c_idx < src.width:
                val = float(src.read(1, window=((r_idx, r_idx + 1), (c_idx, c_idx + 1)))[0, 0])
                return val if np.isfinite(val) and val != src.nodata else None
            return None

        # Leer ventana de 2x2 celdas
        window = ((r0, r1 + 1), (c0, c1 + 1))
        data = src.read(1, window=window).astype(float)
        if src.nodata is not None:
            data[data == src.nodata] = np.nan

        if np.any(np.isnan(data)):
            # Caída a celda válida más cercana
            valid = data[np.isfinite(data)]
            return float(np.mean(valid)) if valid.size > 0 else None

        # Pesos bilineales
        fc = col_cont - c0
        fr = row_cont - r0

        top = data[0, 0] * (1.0 - fc) + data[0, 1] * fc
        bottom = data[1, 0] * (1.0 - fc) + data[1, 1] * fc
        interpolated = top * (1.0 - fr) + bottom * fr

        return float(interpolated)


def validate_lot_dem_icesat2(
    dem_path: Path | str,
    lot_polygon: dict[str, Any] | Any,
    segments: list[dict[str, Any] | ATL08Segment],
    source_dem: str = "copernicus_glo30",
    buffer_m: float | None = None,
    min_segments: int | None = None,
) -> dict[str, Any]:
    """Ejecuta la validación altimétrica por lote frente a trazas de ICESat-2 ATL08.

    1. Filtra segmentos que caen dentro del lote bufferizado (± 1 km según SUPUESTO_ATL08_BUFFER_LOTE_M).
    2. Aplica filtros de calidad ATBD (incertidumbre y nubes).
    3. Convierte las alturas elipsoidales WGS84 de ATL08 a cotas ortométricas sobre el geoide
       nativamente correspondiente al DEM:
       - Copernicus GLO-30: EGM2008
       - Google GEM-15 DTM / NASADEM: EGM96
    4. Muestrea el DEM en cada coordenada mediante interpolación bilineal.
    5. Computa métricas robustas de error: sesgo (mediana), NMAD, RMSE y LE90.
    6. Asigna calidad:
       - 'dudosa': menos de 10 segmentos (SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE).
       - 'alta': >= 10 segmentos y RMSE <= 1,5 m (dentro de la cota de lomas medanosas).
       - 'media': >= 10 segmentos y RMSE > 1,5 m.
    """
    buf_m = float(buffer_m) if buffer_m is not None else float(SUPUESTO_ATL08_BUFFER_LOTE_M.valor)
    min_seg = int(min_segments) if min_segments is not None else int(SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE.valor)
    lomas_max_m = float(SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M.valor)

    # Determinar geoide de destino según el DEM evaluado
    src_clean = source_dem.lower()
    if "copernicus" in src_clean:
        target_geoid = "EGM2008"
    elif "gem" in src_clean or "nasadem" in src_clean:
        target_geoid = "EGM96"
    else:
        target_geoid = "EGM2008"

    # Preparar geometría del lote bufferizada
    poly = shape(lot_polygon) if isinstance(lot_polygon, dict) else lot_polygon
    # 1 grado latitud ~ 111.000 m -> buffer aproximado en grados
    deg_buffer = buf_m / 111000.0
    search_geom = poly.buffer(deg_buffer)

    # Filtrar calidad ATBD y contabilizar segmentos descartados por campos faltantes
    quality_filtered, stats_filtro = filter_atl08_segments_with_stats(segments, require_clear_sky=True)
    descartados_faltantes = stats_filtro["descartados_campos_faltantes"]

    # Filtrar espacialmente dentro del buffer
    in_lot_segments: list[ATL08Segment] = []
    for s in quality_filtered:
        pt = Point(s.longitude, s.latitude)
        if search_geom.contains(pt):
            in_lot_segments.append(s)

    n_found = len(in_lot_segments)

    if n_found == 0:
        return {
            "status": "sin_segmentos",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": descartados_faltantes,
            "calidad": "sin_datos",
            "error_relieve_rmse_m": None,
            "sesgo_mediana_m": None,
            "nmad_m": None,
            "le90_m": None,
            "ratio_error_vs_lomas_1_5m": None,
            "aviso": f"No se encontraron trazas de ICESat-2 ATL08 en el lote ni en su entorno de {int(buf_m)} m.",
        }

    # Procesar puntos: muestreo bilineal + conversión de datum vertical
    eval_details: list[dict[str, Any]] = []
    errors: list[float] = []
    bare_errors: list[float] = []
    veg_errors: list[float] = []
    fuera_recorte_geoidal = 0

    for s in in_lot_segments:
        z_dem = sample_dem_bilinear(dem_path, s.longitude, s.latitude)
        if z_dem is None:
            continue

        # Conversión elipsoide WGS84 -> geoide
        try:
            H_atl08 = convert_ellipsoidal_to_orthometric(
                lon=s.longitude,
                lat=s.latitude,
                h_ellips=s.h_te_best_fit_m,
                target_geoid=target_geoid,
            )
        except ValueError:
            fuera_recorte_geoidal += 1
            continue
        undulation_n = s.h_te_best_fit_m - H_atl08

        # Residuo: DEM - ICESat-2 ortométrico
        delta_z = z_dem - H_atl08
        errors.append(delta_z)

        is_bare = s.h_canopy_m <= float(SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M.valor)
        if is_bare:
            bare_errors.append(delta_z)
        else:
            veg_errors.append(delta_z)

        eval_details.append({
            "segment_id": s.segment_id,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "h_ellipsoidal_wgs84_m": round(s.h_te_best_fit_m, 2),
            "undulacion_geoidal_n_m": round(undulation_n, 2),
            "h_ortometrica_icesat2_m": round(H_atl08, 2),
            "cota_dem_m": round(z_dem, 2),
            "error_delta_z_m": round(delta_z, 2),
            "h_canopy_m": round(s.h_canopy_m, 2),
            "h_te_uncertainty_m": round(s.h_te_uncertainty_m, 2),
            "tipo_cobertura": "suelo_desnudo" if is_bare else "vegetacion",
        })

    if not errors:
        return {
            "status": "sin_interseccion_raster",
            "source_dem": source_dem,
            "n_segmentos": n_found,
            "calidad": "dudosa",
            "error_relieve_rmse_m": None,
        }

    stats = compute_robust_stats(np.array(errors))
    rmse = stats["rmse"]
    mediana = stats["mediana"]
    nmad = stats["nmad"]
    le90 = stats["le90"]

    ratio_lomas = round(rmse / lomas_max_m, 2) if lomas_max_m > 0 else 0.0

    if len(errors) < min_seg:
        calidad = "dudosa"
        aviso_calidad = (
            f"Muestra limitada ({len(errors)} segmentos < {min_seg}): calidad catalogada como 'dudosa'. "
            "El error se informa con carácter indicativo."
        )
    else:
        calidad = "alta" if rmse <= lomas_max_m else "media"
        aviso_calidad = None

    stats_bare = compute_robust_stats(np.array(bare_errors)) if bare_errors else None
    stats_veg = compute_robust_stats(np.array(veg_errors)) if veg_errors else None

    return {
        "status": "ok",
        "source_dem": source_dem,
        "target_geoid": target_geoid,
        "n_segmentos": len(errors),
        "segmentos_descartados_campos_faltantes": descartados_faltantes,
        "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        "calidad": calidad,
        "aviso_calidad": aviso_calidad,
        "error_relieve_rmse_m": rmse,
        "sesgo_mediana_m": mediana,
        "nmad_m": nmad,
        "le90_m": le90,
        "ratio_error_vs_lomas_1_5m": ratio_lomas,
        "alerta_lomas_medanosas": bool(rmse > lomas_max_m),
        "estratificacion_cobertura": {
            "suelo_desnudo": stats_bare,
            "vegetacion": stats_veg,
            "sesgo_dsm_canopeo_m": round(stats_veg["mediana"] - stats_bare["mediana"], 3)
            if (stats_veg and stats_bare and stats_veg["count"] and stats_bare["count"])
            else None,
        },
        "detalles_segmentos": eval_details,
    }


def validate_regional_dem_icesat2(
    dem_path: Path | str,
    segments: list[dict[str, Any] | ATL08Segment],
    source_dem: str = "copernicus_glo30",
    block_size_km: float = 10.0,
) -> dict[str, Any]:
    """Ejecuta la validación altimétrica regional de un DEM frente a ICESat-2 ATL08.

    Estratifica por zona geomorfológica (llanura medanosa, piedemonte, sierra)
    y por cobertura (suelo desnudo vs vegetación), aplicando Spatial Block Cross-Validation.
    """
    src_clean = source_dem.lower()
    target_geoid = "EGM96" if ("gem" in src_clean or "nasadem" in src_clean) else "EGM2008"
    lomas_max_m = float(SUPUESTO_RELIEVE_LOMAS_MEDANOSAS_MAX_M.valor)

    quality_filtered, stats_filtro = filter_atl08_segments_with_stats(segments, require_clear_sky=True)
    descartados_faltantes = stats_filtro["descartados_campos_faltantes"]

    evaluated_points: list[dict[str, Any]] = []
    by_zone: dict[str, list[float]] = {
        "llanura_medanosa": [],
        "piedemonte": [],
        "sierra": [],
    }
    by_cover: dict[str, list[float]] = {
        "suelo_desnudo": [],
        "vegetacion": [],
    }

    fuera_recorte_geoidal = 0
    for s in quality_filtered:
        z_dem = sample_dem_bilinear(dem_path, s.longitude, s.latitude)
        if z_dem is None:
            continue

        try:
            H_atl08 = convert_ellipsoidal_to_orthometric(
                lon=s.longitude,
                lat=s.latitude,
                h_ellips=s.h_te_best_fit_m,
                target_geoid=target_geoid,
            )
        except ValueError:
            fuera_recorte_geoidal += 1
            continue
        err = z_dem - H_atl08

        # Zona geomorfológica
        zone = classify_terrain_zone(slope_pct=s.terrain_slope * 100.0, elevation_m=H_atl08, lat=s.latitude, lon=s.longitude)
        by_zone.setdefault(zone, []).append(err)

        # Cobertura
        is_bare = s.h_canopy_m <= float(SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M.valor)
        cover = "suelo_desnudo" if is_bare else "vegetacion"
        by_cover[cover].append(err)

        evaluated_points.append({
            "segment_id": s.segment_id,
            "longitude": s.longitude,
            "latitude": s.latitude,
            "cota_dem_m": z_dem,
            "cota_ref_m": H_atl08,
            "error_m": err,
            "zona": zone,
            "cobertura": cover,
        })

    if not evaluated_points:
        return {
            "status": "sin_segmentos_en_raster",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": descartados_faltantes,
            "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        }

    all_errors = np.array([p["error_m"] for p in evaluated_points], dtype=float)
    global_stats = compute_robust_stats(all_errors)

    # Spatial Block Cross-Validation
    block_cv = spatial_block_cross_validation(
        evaluated_points,
        block_size_km=block_size_km,
        dem_key="cota_dem_m",
        ref_key="cota_ref_m",
    )

    stats_by_zone = {z: compute_robust_stats(np.array(errs)) for z, errs in by_zone.items() if errs}
    stats_by_cover = {c: compute_robust_stats(np.array(errs)) for c, errs in by_cover.items() if errs}

    rmse = global_stats["rmse"]
    ratio_lomas = round(rmse / lomas_max_m, 2) if lomas_max_m > 0 else 0.0

    return {
        "status": "ok",
        "source_dem": source_dem,
        "target_geoid": target_geoid,
        "n_segmentos": len(evaluated_points),
        "segmentos_descartados_campos_faltantes": descartados_faltantes,
        "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        "error_relieve_rmse_m": rmse,
        "sesgo_mediana_m": global_stats["mediana"],
        "nmad_m": global_stats["nmad"],
        "le90_m": global_stats["le90"],
        "ratio_error_vs_lomas_1_5m": ratio_lomas,
        "alerta_lomas_medanosas": bool(rmse > lomas_max_m),
        "spatial_block_cv": block_cv,
        "estratificacion_zona": stats_by_zone,
        "estratificacion_cobertura": stats_by_cover,
    }


def load_atl08_fixture(fixture_path: Path | str) -> list[ATL08Segment]:
    """Carga segmentos ATL08 desde un archivo GeoJSON o JSON local (sin internet)."""
    p = Path(fixture_path)
    if not p.exists():
        raise FileNotFoundError(f"No existe el archivo de fixture ATL08 en {p}")

    with open(p, encoding="utf-8") as f:
        data = json.load(f)

    raw_items = data.get("features", data) if isinstance(data, dict) else data
    segments: list[ATL08Segment] = []

    for item in raw_items:
        seg = _parse_atl08_segment(item)
        if seg is not None:
            segments.append(seg)

    return segments
