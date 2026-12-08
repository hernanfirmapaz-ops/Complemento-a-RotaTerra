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
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.transform import rowcol
from shapely.geometry import Point, shape

from geoprocessing.dem.validation import (
    compute_robust_stats,
    convert_ellipsoidal_to_orthometric_many,
    spatial_block_cross_validation_arrays,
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
) -> str | None:
    """Clasifica la unidad morfológica del terreno en San Luis.

    Categorías:
    - 'llanura_medanosa': planicie eólica medanosa central/sur (pendiente < 1,5 %, lomas ≤ 1,5 m).
    - 'piedemonte': rampa de piedemonte y transición serrana (pendiente 1,5 % a 6,0 % o cota 750 a 1100 m).
    - 'sierra': relieve montañoso escarpado (pendiente > 6,0 % o cota > 1100 m).
    - None: zona indeterminada (sin pendiente, cota ni coordenadas).
    """
    s = float(slope_pct) if slope_pct is not None else None
    e = float(elevation_m) if elevation_m is not None else None

    if s is None and e is None and (lat is None or lon is None):
        return None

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


def classify_dem_terrain_zone(
    dem: Any,
    mascara_lote: np.ndarray,
    lat: float | None = None,
    lon: float | None = None,
    radius_m: float | None = None,
) -> tuple[str | None, dict[str, float | None]]:
    """Clasifica la zona geomorfológica del lote usando la PENDIENTE REGIONAL (paso bajo) + cota (D-010).

    La pendiente local de 30 m queda solo como dato informativo en el dict devuelto, porque médanos y
    barrancas inflan la pendiente local en llanura medanosa.
    """
    from geoprocessing.dem.fusion import _normalized_gaussian
    from geoprocessing.dem.terrain import slope_aspect
    from geoprocessing.supuestos import (
        SUPUESTO_ZONA_COTA_LLANURA_MAX_M,
        SUPUESTO_ZONA_COTA_SIERRA_MIN_M,
        SUPUESTO_ZONA_PENDIENTE_REGIONAL_LLANURA_MAX_PCT,
        SUPUESTO_ZONA_PENDIENTE_REGIONAL_RADIO_M,
        SUPUESTO_ZONA_PENDIENTE_REGIONAL_SIERRA_MIN_PCT,
    )

    eff_radius_m = float(
        radius_m if radius_m is not None else SUPUESTO_ZONA_PENDIENTE_REGIONAL_RADIO_M.valor
    )
    sigma_px = max(0.5, eff_radius_m / max(float(dem.pixel), 1e-6))
    z_smooth = _normalized_gaussian(dem.z, (sigma_px, sigma_px))
    pct_reg, _, _ = slope_aspect(z_smooth, dem.pixel, dem.pixel)
    pct_loc, _, _ = slope_aspect(dem.z, dem.pixel, dem.pixel)

    in_f = mascara_lote & np.isfinite(pct_reg) & np.isfinite(dem.z)
    if not np.any(in_f):
        zona_fb = classify_terrain_zone(lat=lat, lon=lon)
        return zona_fb, {
            "pendiente_regional_pct": None,
            "pendiente_local_pct": None,
            "cota_media_m": None,
            "radio_suavizado_m": eff_radius_m,
        }

    pend_reg = float(pct_reg[in_f].mean())
    pend_loc = float(pct_loc[in_f].mean()) if np.any(np.isfinite(pct_loc[in_f])) else None
    cota_m = float(dem.z[in_f].mean())

    s_llanura_max = float(SUPUESTO_ZONA_PENDIENTE_REGIONAL_LLANURA_MAX_PCT.valor)
    s_sierra_min = float(SUPUESTO_ZONA_PENDIENTE_REGIONAL_SIERRA_MIN_PCT.valor)
    e_llanura_max = float(SUPUESTO_ZONA_COTA_LLANURA_MAX_M.valor)
    e_sierra_min = float(SUPUESTO_ZONA_COTA_SIERRA_MIN_M.valor)

    if pend_reg >= s_sierra_min or cota_m >= e_sierra_min:
        zona: str | None = "sierra"
    elif pend_reg >= s_llanura_max or cota_m >= e_llanura_max:
        zona = "piedemonte"
    else:
        zona = "llanura_medanosa"

    return zona, {
        "pendiente_regional_pct": round(pend_reg, 3),
        "pendiente_local_pct": round(pend_loc, 3) if pend_loc is not None else None,
        "cota_media_m": round(cota_m, 1),
        "radio_suavizado_m": eff_radius_m,
    }


def classify_points_by_d010(
    regional_slope_pct: np.ndarray,
    elevation_m: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Clasifica arreglos de puntos en (llanura, piedemonte, sierra) según D-010 (supuestos.py)."""
    from geoprocessing.supuestos import (
        SUPUESTO_ZONA_COTA_LLANURA_MAX_M,
        SUPUESTO_ZONA_COTA_SIERRA_MIN_M,
        SUPUESTO_ZONA_PENDIENTE_REGIONAL_LLANURA_MAX_PCT,
        SUPUESTO_ZONA_PENDIENTE_REGIONAL_SIERRA_MIN_PCT,
    )

    reg_s = np.asarray(regional_slope_pct, dtype=float)
    elev = np.asarray(elevation_m, dtype=float)
    valid = np.isfinite(reg_s) & np.isfinite(elev)

    s_llanura_max = float(SUPUESTO_ZONA_PENDIENTE_REGIONAL_LLANURA_MAX_PCT.valor)
    s_sierra_min = float(SUPUESTO_ZONA_PENDIENTE_REGIONAL_SIERRA_MIN_PCT.valor)
    e_llanura_max = float(SUPUESTO_ZONA_COTA_LLANURA_MAX_M.valor)
    e_sierra_min = float(SUPUESTO_ZONA_COTA_SIERRA_MIN_M.valor)

    sierra_mask = valid & ((reg_s >= s_sierra_min) | (elev >= e_sierra_min))
    piedemonte_mask = valid & (~sierra_mask) & ((reg_s >= s_llanura_max) | (elev >= e_llanura_max))
    llanura_mask = valid & (~sierra_mask) & (~piedemonte_mask)
    return llanura_mask, piedemonte_mask, sierra_mask


def build_regional_slope_raster(
    dem_path: Path | str,
    out_tif: Path | str,
    radius_m: float | None = None,
    block_px: int = 1024,
) -> Path:
    """Genera un GeoTIFF de pendiente regional (%) suavizada con paso bajo D-010 procesando por bloques."""
    import rasterio
    from rasterio.windows import Window

    from geoprocessing.dem.fusion import _normalized_gaussian, _sigma_px_for_raster
    from geoprocessing.supuestos import SUPUESTO_ZONA_PENDIENTE_REGIONAL_RADIO_M

    eff_radius_m = float(
        radius_m if radius_m is not None else SUPUESTO_ZONA_PENDIENTE_REGIONAL_RADIO_M.valor
    )
    src_path = Path(dem_path)
    out_path = Path(out_tif)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(src_path) as src:
        sigma_y, sigma_x = _sigma_px_for_raster(src, eff_radius_m)
        pad_y = max(2, int(math.ceil(3.0 * sigma_y)) + 1)
        pad_x = max(2, int(math.ceil(3.0 * sigma_x)) + 1)

        res_x = abs(float(src.transform.a))
        res_y = abs(float(src.transform.e))
        if src.crs is not None and src.crs.is_geographic:
            b = src.bounds
            lat_mid_rad = math.radians(0.5 * (b.bottom + b.top))
            px_m_y = res_y * 111_320.0
            px_m_x = max(res_x * 111_320.0 * math.cos(lat_mid_rad), 1.0)
        else:
            px_m_x = res_x
            px_m_y = res_y

        nodata = src.nodata
        out_nodata = -9999.0
        profile = src.profile.copy()
        profile.update(
            driver="GTiff",
            dtype="float32",
            nodata=out_nodata,
            compress="DEFLATE",
            BIGTIFF="IF_SAFER",
        )
        with rasterio.open(out_path, "w", **profile) as dst:
            for row in range(0, src.height, block_px):
                h = min(block_px, src.height - row)
                for col in range(0, src.width, block_px):
                    w = min(block_px, src.width - col)
                    r0 = max(0, row - pad_y)
                    c0 = max(0, col - pad_x)
                    r1 = min(src.height, row + h + pad_y)
                    c1 = min(src.width, col + w + pad_x)
                    win_ext = Window(c0, r0, c1 - c0, r1 - r0)
                    raw = src.read(1, window=win_ext).astype(np.float32)
                    valid = np.isfinite(raw)
                    if nodata is not None and not np.isnan(nodata):
                        valid &= raw != float(nodata)
                    arr = np.where(valid, raw, np.nan).astype(np.float32)
                    z_smooth = _normalized_gaussian(arr, (sigma_y, sigma_x))
                    if z_smooth.shape[0] >= 2 and z_smooth.shape[1] >= 2:
                        dz_dy, dz_dx = np.gradient(z_smooth.astype(np.float64), px_m_y, px_m_x)
                        reg_pct_ext = (np.hypot(dz_dx, dz_dy) * 100.0).astype(np.float32)
                    else:
                        reg_pct_ext = np.zeros_like(z_smooth, dtype=np.float32)
                    reg_pct_ext = np.where(valid & np.isfinite(reg_pct_ext), reg_pct_ext, np.nan)
                    iy0 = row - r0
                    ix0 = col - c0
                    inner = reg_pct_ext[iy0 : iy0 + h, ix0 : ix0 + w]
                    out_block = np.where(np.isfinite(inner), inner, out_nodata).astype(np.float32)
                    dst.write(out_block, 1, window=Window(col, row, w, h))

    return out_path


def sample_dem_bilinear_many(
    dem_path: Path | str,
    lons: np.ndarray | list[float],
    lats: np.ndarray | list[float],
) -> np.ndarray:
    """Muestrea un ráster DEM en bloque mediante interpolación bilineal sobre arreglos numpy.

    Abre el ráster una única vez, transforma todas las coordenadas con un único pyproj.Transformer,
    lee únicamente la ventana mínima necesaria y realiza la interpolación bilineal vectorizada.
    Devuelve np.nan para coordenadas fuera del ráster o celdas nodata.
    """
    import pyproj

    lons_arr = np.asarray(lons, dtype=float)
    lats_arr = np.asarray(lats, dtype=float)
    n = lons_arr.size
    out = np.full(n, np.nan, dtype=float)
    if n == 0:
        return out

    with rasterio.open(dem_path) as src:
        if src.crs != "EPSG:4326":
            transformer = pyproj.Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            xs, ys = transformer.transform(lons_arr, lats_arr)
            xs = np.asarray(xs, dtype=float)
            ys = np.asarray(ys, dtype=float)
        else:
            xs = lons_arr
            ys = lats_arr

        b = src.bounds
        in_bounds = (
            np.isfinite(xs)
            & np.isfinite(ys)
            & (xs >= b.left)
            & (xs <= b.right)
            & (ys >= b.bottom)
            & (ys <= b.top)
        )
        if not np.any(in_bounds):
            return out

        idx_in = np.nonzero(in_bounds)[0]
        xs_in = xs[idx_in]
        ys_in = ys[idx_in]

        inv_trans = ~src.transform
        cols_cont = inv_trans.a * xs_in + inv_trans.b * ys_in + inv_trans.c
        rows_cont = inv_trans.d * xs_in + inv_trans.e * ys_in + inv_trans.f

        c0_all = np.floor(cols_cont).astype(np.int64)
        r0_all = np.floor(rows_cont).astype(np.int64)

        # Ventana mínima que cubre todos los puntos válidos + 1 celda de margen para bilineal
        r_min = max(0, int(r0_all.min()) - 1)
        c_min = max(0, int(c0_all.min()) - 1)
        r_max = min(src.height, int(r0_all.max()) + 3)
        c_max = min(src.width, int(c0_all.max()) + 3)
        if r_min >= r_max or c_min >= c_max:
            return out

        def _sample_window(sub_idx: np.ndarray) -> np.ndarray:
            sr0_all = r0_all[sub_idx]
            sc0_all = c0_all[sub_idx]
            sr_min = max(0, int(sr0_all.min()) - 1)
            sc_min = max(0, int(sc0_all.min()) - 1)
            sr_max = min(src.height, int(sr0_all.max()) + 3)
            sc_max = min(src.width, int(sc0_all.max()) + 3)

            data = src.read(1, window=((sr_min, sr_max), (sc_min, sc_max))).astype(float)
            if src.nodata is not None:
                data[data == src.nodata] = np.nan

            r0_loc = sr0_all - sr_min
            c0_loc = sc0_all - sc_min
            r1_loc = r0_loc + 1
            c1_loc = c0_loc + 1

            interior = (sc0_all >= 0) & (sr0_all >= 0) & ((sc0_all + 1) < src.width) & ((sr0_all + 1) < src.height)
            vals = np.full(sub_idx.size, np.nan, dtype=float)

            # 1. Puntos interiores (ventana 2x2 completa)
            if np.any(interior):
                ii = np.nonzero(interior)[0]
                ri0, ci0 = r0_loc[ii], c0_loc[ii]
                ri1, ci1 = r1_loc[ii], c1_loc[ii]
                z00 = data[ri0, ci0]
                z01 = data[ri0, ci1]
                z10 = data[ri1, ci0]
                z11 = data[ri1, ci1]

                all_ok = np.isfinite(z00) & np.isfinite(z01) & np.isfinite(z10) & np.isfinite(z11)
                fc = cols_cont[sub_idx[ii]] - sc0_all[ii]
                fr = rows_cont[sub_idx[ii]] - sr0_all[ii]

                interp = (z00 * (1.0 - fc) + z01 * fc) * (1.0 - fr) + (z10 * (1.0 - fc) + z11 * fc) * fr
                vals_int = np.where(all_ok, interp, np.nan)

                partial = ~all_ok
                if np.any(partial):
                    p_idx = np.nonzero(partial)[0]
                    stack = np.vstack([z00[p_idx], z01[p_idx], z10[p_idx], z11[p_idx]])
                    has_any = np.any(np.isfinite(stack), axis=0)
                    if np.any(has_any):
                        vals_int[p_idx[has_any]] = np.nanmean(stack[:, has_any], axis=0)

                vals[ii] = vals_int

            # 2. Puntos en el borde del ráster -> píxel más cercano (misma semántica que rowcol)
            border = ~interior
            if np.any(border):
                bi = np.nonzero(border)[0]
                r_idx, c_idx = rowcol(src.transform, xs_in[sub_idx[bi]], ys_in[sub_idx[bi]])
                r_arr = np.asarray(r_idx, dtype=np.int64)
                c_arr = np.asarray(c_idx, dtype=np.int64)
                ok_b = (r_arr >= 0) & (r_arr < src.height) & (c_arr >= 0) & (c_arr < src.width)
                if np.any(ok_b):
                    ob = np.nonzero(ok_b)[0]
                    vals[bi[ob]] = data[r_arr[ob] - sr_min, c_arr[ob] - sc_min]

            return vals

        if (r_max - r_min) * (c_max - c_min) <= 4_000_000:
            all_sub = np.arange(idx_in.size, dtype=np.int64)
            out[idx_in] = _sample_window(all_sub)
        else:
            # Procesar por teselas de 1024x1024 píxeles para evitar leer el ráster completo en RAM
            tile_size = 1024
            tile_r = r0_all // tile_size
            tile_c = c0_all // tile_size
            tile_keys = tile_r * 1_000_000 + tile_c
            order = np.argsort(tile_keys, kind="mergesort")
            sorted_keys = tile_keys[order]
            splits = np.flatnonzero(np.diff(sorted_keys)) + 1
            starts = np.concatenate(([0], splits))
            ends = np.concatenate((splits, [sorted_keys.size]))
            vals_all = np.full(idx_in.size, np.nan, dtype=float)
            for s_i, e_i in zip(starts, ends):
                sub = order[s_i:e_i]
                vals_all[sub] = _sample_window(sub)
            out[idx_in] = vals_all

    return out


def sample_dem_bilinear(dem_path: Path | str, lon: float, lat: float) -> float | None:
    """Muestrea un ráster DEM mediante interpolación bilineal en coordenadas geográficas WGS84."""
    val = float(sample_dem_bilinear_many(dem_path, np.array([lon]), np.array([lat]))[0])
    return val if np.isfinite(val) else None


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

    # Procesar puntos en bloque: muestreo bilineal vectorizado + conversión de datum vertical en bloque
    lons_arr = np.array([s.longitude for s in in_lot_segments], dtype=float)
    lats_arr = np.array([s.latitude for s in in_lot_segments], dtype=float)
    h_ellips_arr = np.array([s.h_te_best_fit_m for s in in_lot_segments], dtype=float)
    canopy_arr = np.array([s.h_canopy_m for s in in_lot_segments], dtype=float)

    z_dem_arr = sample_dem_bilinear_many(dem_path, lons_arr, lats_arr)
    in_raster_mask = np.isfinite(z_dem_arr)
    H_atl08_arr = np.full(len(in_lot_segments), np.nan, dtype=float)
    if np.any(in_raster_mask):
        H_atl08_arr[in_raster_mask] = convert_ellipsoidal_to_orthometric_many(
            lons=lons_arr[in_raster_mask],
            lats=lats_arr[in_raster_mask],
            h_ellips=h_ellips_arr[in_raster_mask],
            target_geoid=target_geoid,
        )

    fuera_recorte_geoidal = int(np.count_nonzero(in_raster_mask & (~np.isfinite(H_atl08_arr))))
    valid_mask = in_raster_mask & np.isfinite(H_atl08_arr)

    if not np.any(valid_mask):
        return {
            "status": "sin_interseccion_raster",
            "source_dem": source_dem,
            "n_segmentos": n_found,
            "segmentos_descartados_campos_faltantes": descartados_faltantes,
            "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
            "calidad": "dudosa",
            "error_relieve_rmse_m": None,
        }

    valid_indices = np.nonzero(valid_mask)[0]
    errors_arr = z_dem_arr[valid_indices] - H_atl08_arr[valid_indices]
    max_canopy = float(SUPUESTO_ATL08_MAX_CANOPY_SUELO_DESNUDO_M.valor)
    canopy_v = canopy_arr[valid_indices]
    has_canopy = np.isfinite(canopy_v)
    is_bare_arr = has_canopy & (canopy_v <= max_canopy)
    is_veg_arr = has_canopy & (canopy_v > max_canopy)
    is_sin_dosel_arr = ~has_canopy

    bare_errors_arr = errors_arr[is_bare_arr]
    veg_errors_arr = errors_arr[is_veg_arr]
    sin_dosel_errors_arr = errors_arr[is_sin_dosel_arr]

    eval_details: list[dict[str, Any]] = []
    for k, idx in enumerate(valid_indices.tolist()):
        s = in_lot_segments[idx]
        H_val = float(H_atl08_arr[idx])
        z_val = float(z_dem_arr[idx])
        delta_z = float(errors_arr[k])
        undulation_n = s.h_te_best_fit_m - H_val
        if is_sin_dosel_arr[k]:
            cob_label = "sin_dosel"
        elif is_bare_arr[k]:
            cob_label = "suelo_desnudo"
        else:
            cob_label = "vegetacion"
        eval_details.append({
            "segment_id": s.segment_id,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "h_ellipsoidal_wgs84_m": round(s.h_te_best_fit_m, 2),
            "undulacion_geoidal_n_m": round(undulation_n, 2),
            "h_ortometrica_icesat2_m": round(H_val, 2),
            "cota_dem_m": round(z_val, 2),
            "error_delta_z_m": round(delta_z, 2),
            "h_canopy_m": round(s.h_canopy_m, 2) if np.isfinite(s.h_canopy_m) else None,
            "h_te_uncertainty_m": round(s.h_te_uncertainty_m, 2),
            "tipo_cobertura": cob_label,
        })

    stats = compute_robust_stats(errors_arr)
    rmse = stats["rmse"]
    mediana = stats["mediana"]
    nmad = stats["nmad"]
    le90 = stats["le90"]
    p95_abs = stats["p95_abs_m"]

    ratio_lomas = round(rmse / lomas_max_m, 2) if lomas_max_m > 0 else 0.0

    if errors_arr.size < min_seg:
        calidad = "dudosa"
        aviso_calidad = (
            f"Muestra limitada ({errors_arr.size} segmentos < {min_seg}): calidad catalogada como 'dudosa'. "
            "El error se informa con carácter indicativo."
        )
    else:
        calidad = "alta" if rmse <= lomas_max_m else "media"
        aviso_calidad = None

    stats_bare = compute_robust_stats(bare_errors_arr) if bare_errors_arr.size > 0 else None
    stats_veg = compute_robust_stats(veg_errors_arr) if veg_errors_arr.size > 0 else None
    stats_sin_dosel = compute_robust_stats(sin_dosel_errors_arr) if sin_dosel_errors_arr.size > 0 else None

    return {
        "status": "ok",
        "source_dem": source_dem,
        "target_geoid": target_geoid,
        "n_segmentos": int(errors_arr.size),
        "segmentos_descartados_campos_faltantes": descartados_faltantes,
        "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        "calidad": calidad,
        "aviso_calidad": aviso_calidad,
        "error_relieve_rmse_m": rmse,
        "sesgo_mediana_m": mediana,
        "nmad_m": nmad,
        "le90_m": le90,
        "p95_abs_m": p95_abs,
        "ratio_error_vs_lomas_1_5m": ratio_lomas,
        "alerta_lomas_medanosas": bool(rmse > lomas_max_m),
        "estratificacion_cobertura": {
            "suelo_desnudo": stats_bare,
            "sin_dosel": stats_sin_dosel,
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
    regional_slope_tif: Path | str | None = None,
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

    if not quality_filtered:
        return {
            "status": "sin_segmentos_en_raster",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": descartados_faltantes,
            "segmentos_fuera_recorte_geoidal": 0,
        }

    lons_arr = np.array([s.longitude for s in quality_filtered], dtype=float)
    lats_arr = np.array([s.latitude for s in quality_filtered], dtype=float)
    h_ellips_arr = np.array([s.h_te_best_fit_m for s in quality_filtered], dtype=float)
    canopy_arr = np.array([s.h_canopy_m for s in quality_filtered], dtype=float)

    z_dem_arr = sample_dem_bilinear_many(dem_path, lons_arr, lats_arr)
    in_raster_mask = np.isfinite(z_dem_arr)
    H_atl08_arr = np.full(len(quality_filtered), np.nan, dtype=float)
    if np.any(in_raster_mask):
        H_atl08_arr[in_raster_mask] = convert_ellipsoidal_to_orthometric_many(
            lons=lons_arr[in_raster_mask],
            lats=lats_arr[in_raster_mask],
            h_ellips=h_ellips_arr[in_raster_mask],
            target_geoid=target_geoid,
        )

    fuera_recorte_geoidal = int(np.count_nonzero(in_raster_mask & (~np.isfinite(H_atl08_arr))))
    valid_mask = in_raster_mask & np.isfinite(H_atl08_arr)

    if not np.any(valid_mask):
        return {
            "status": "sin_segmentos_en_raster",
            "source_dem": source_dem,
            "target_geoid": target_geoid,
            "n_segmentos": 0,
            "segmentos_descartados_campos_faltantes": descartados_faltantes,
            "segmentos_fuera_recorte_geoidal": fuera_recorte_geoidal,
        }

    lons_v = lons_arr[valid_mask]
    lats_v = lats_arr[valid_mask]
    z_dem_v = z_dem_arr[valid_mask]
    H_v = H_atl08_arr[valid_mask]
    canopy_v = canopy_arr[valid_mask]

    all_errors = z_dem_v - H_v
    global_stats = compute_robust_stats(all_errors)

    # Spatial Block Cross-Validation vectorizada
    block_cv = spatial_block_cross_validation_arrays(
        lons=lons_v,
        lats=lats_v,
        dem_z=z_dem_v,
        ref_z=H_v,
        block_size_km=block_size_km,
    )

    # Estratificación por zona geomorfológica según D-010 (pendiente regional del DEM suavizado + cota)
    import tempfile

    if regional_slope_tif is not None:
        reg_slopes_v = sample_dem_bilinear_many(regional_slope_tif, lons_v, lats_v)
    else:
        with tempfile.TemporaryDirectory() as td:
            tmp_reg = build_regional_slope_raster(dem_path, Path(td) / "regional_slope.tif")
            reg_slopes_v = sample_dem_bilinear_many(tmp_reg, lons_v, lats_v)

    llanura_mask, piedemonte_mask, sierra_mask = classify_points_by_d010(reg_slopes_v, z_dem_v)

    stats_by_zone: dict[str, dict[str, Any]] = {}
    for z_name, z_mask in (
        ("llanura_medanosa", llanura_mask),
        ("piedemonte", piedemonte_mask),
        ("sierra", sierra_mask),
    ):
        if np.any(z_mask):
            stats_by_zone[z_name] = compute_robust_stats(all_errors[z_mask])

    # Estratificación por cobertura en numpy: NaN -> sin_dosel (nunca vegetación)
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
        "segmentos_descartados_campos_faltantes": descartados_faltantes,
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
