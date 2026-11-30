"""Validación geodésica de modelos de elevación y análisis fuera de muestra (SDD §5.1, Spec 014, Paso 4).

Implementa:
1. Métricas de dispersión y sesgo robustas según recomendaciones de Höhle & Höhle (2009).
2. Conversión a datum vertical común (EGM2008), tratando el sesgo de GEM-15 como empírico.
3. Validación cruzada fuera de muestra (Leave-One-Out, LOO) con mojones de nivelación geométrica IGN.
4. Exclusión obligatoria de la red topográfica secundaria (con cotas dudosas).
5. Punto de entrada para validación espacial continua contra rásteres de referencia (e.g. MDE IGN 5 m).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pyproj

from geoprocessing.supuestos import (
    SUPUESTO_DEM_DATUM_COMUN_VERTICAL,
    SUPUESTO_DEM_EXCLUIR_RED_TOPOGRAFICA,
    SUPUESTO_DEM_RASTER_REFERENCIA_PATH,
    SUPUESTO_ICESAT2_GRILLA_GEOIDE_DIR,
)

_GEOID_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "geoid"
_TRANSFORMERS_CACHE: dict[str, pyproj.Transformer] = {}


def _get_geoid_transformer(
    geoid: str = "EGM2008",
    direction: str = "ellipsoidal_to_orthometric",
    geoid_dir: Path | str | None = None,
) -> pyproj.Transformer:
    """Inicializa y cachea un transformador pyproj con grillas geoidales locales (.gtx).

    Soporta 'EGM2008' y 'EGM96' con cobertura sobre San Luis y adyacencias (-37° a -31° lat, -68° a -64° lon).
    """
    gdir = Path(geoid_dir).resolve() if geoid_dir is not None else _GEOID_DIR
    if not gdir.exists():
        fallback = Path(str(SUPUESTO_ICESAT2_GRILLA_GEOIDE_DIR.valor)).resolve()
        if fallback.exists():
            gdir = fallback

    geoid_key = geoid.strip().upper()
    if geoid_key in ("EGM2008", "EGM08"):
        grid_name = "egm08_san_luis.gtx"
    elif geoid_key in ("EGM96", "EGM_96"):
        grid_name = "egm96_san_luis.gtx"
    else:
        raise ValueError(f"Modelo geoidal no soportado: '{geoid}'. Opciones válidas: 'EGM2008', 'EGM96'.")

    grid_file = gdir / grid_name
    if not grid_file.exists():
        raise FileNotFoundError(
            f"No se encontró la grilla geoidal obligatoria en {grid_file}. "
            "Ejecute scripts/generar_grillas_geoide.py para generarla."
        )

    # Registrar el directorio de datos en PROJ
    pyproj.datadir.append_data_dir(str(gdir))

    multiplier = -1 if direction == "ellipsoidal_to_orthometric" else 1
    cache_key = f"{grid_name}_{multiplier}"

    if cache_key not in _TRANSFORMERS_CACHE:
        pipeline = (
            f"+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad "
            f"+step +proj=vgridshift +grids={grid_name} +multiplier={multiplier} "
            f"+step +proj=unitconvert +xy_in=rad +xy_out=deg"
        )
        _TRANSFORMERS_CACHE[cache_key] = pyproj.Transformer.from_pipeline(pipeline)

    return _TRANSFORMERS_CACHE[cache_key]


def convert_ellipsoidal_to_orthometric(
    lon: float | list[float] | np.ndarray,
    lat: float | list[float] | np.ndarray,
    h_ellips: float | list[float] | np.ndarray,
    target_geoid: str = "EGM2008",
    geoid_dir: Path | str | None = None,
) -> float | np.ndarray:
    """Convierte alturas elipsoidales WGS84 (h) a cotas ortométricas sobre el geoide (H = h - N).

    Aplica la ondulación geoidal real N(lon, lat) mediante pyproj y recortes .gtx locales.
    """
    trans = _get_geoid_transformer(geoid=target_geoid, direction="ellipsoidal_to_orthometric", geoid_dir=geoid_dir)
    _, _, H_out = trans.transform(lon, lat, h_ellips)

    if isinstance(H_out, np.ndarray):
        if np.any(np.isnan(H_out) | np.isinf(H_out)):
            raise ValueError(
                "Coordenadas fuera del recorte geoidal de San Luis [-68.5°, -63.5° lon; -37.5°, -30.5° lat]."
            )
        return H_out

    if math.isnan(H_out) or math.isinf(H_out):
        raise ValueError(
            f"Coordenadas ({lon}, {lat}) fuera del recorte geoidal de San Luis [-68.5°, -63.5° lon; -37.5°, -30.5° lat]."
        )
    return float(H_out)


def convert_ellipsoidal_to_orthometric_many(
    lons: np.ndarray,
    lats: np.ndarray,
    h_ellips: np.ndarray,
    target_geoid: str = "EGM2008",
    geoid_dir: Path | str | None = None,
) -> np.ndarray:
    """Convierte en bloque un arreglo de alturas elipsoidales WGS84 (h) a ortométricas (H = h - N).

    Utiliza un único Transformer de pyproj sobre arrays numpy. Los puntos fuera del recorte
    geoidal se devuelven como NaN en lugar de interrumpir el proceso.
    """
    lons_arr = np.asarray(lons, dtype=float)
    lats_arr = np.asarray(lats, dtype=float)
    h_arr = np.asarray(h_ellips, dtype=float)
    if lons_arr.size == 0:
        return np.empty(0, dtype=float)

    trans = _get_geoid_transformer(geoid=target_geoid, direction="ellipsoidal_to_orthometric", geoid_dir=geoid_dir)
    _, _, H_out = trans.transform(lons_arr, lats_arr, h_arr)
    H_res = np.asarray(H_out, dtype=float).copy()
    H_res[~np.isfinite(H_res)] = np.nan
    return H_res


def convert_orthometric_to_ellipsoidal(
    lon: float | list[float] | np.ndarray,
    lat: float | list[float] | np.ndarray,
    H_ortho: float | list[float] | np.ndarray,
    source_geoid: str = "EGM2008",
    geoid_dir: Path | str | None = None,
) -> float | np.ndarray:
    """Convierte cotas ortométricas sobre el geoide (H) a alturas elipsoidales WGS84 (h = H + N)."""
    trans = _get_geoid_transformer(geoid=source_geoid, direction="orthometric_to_ellipsoidal", geoid_dir=geoid_dir)
    _, _, h_out = trans.transform(lon, lat, H_ortho)

    if isinstance(h_out, np.ndarray):
        if np.any(np.isnan(h_out) | np.isinf(h_out)):
            raise ValueError(
                "Coordenadas fuera del recorte geoidal de San Luis [-68.5°, -63.5° lon; -37.5°, -30.5° lat]."
            )
        return h_out

    if math.isnan(h_out) or math.isinf(h_out):
        raise ValueError(
            f"Coordenadas ({lon}, {lat}) fuera del recorte geoidal de San Luis [-68.5°, -63.5° lon; -37.5°, -30.5° lat]."
        )
    return float(h_out)


def get_geoid_undulation_m(
    lon: float | list[float] | np.ndarray,
    lat: float | list[float] | np.ndarray,
    geoid: str = "EGM2008",
    geoid_dir: Path | str | None = None,
) -> float | np.ndarray:
    """Calcula la ondulación geoidal N en metros (N = h - H) en las coordenadas dadas."""
    trans = _get_geoid_transformer(geoid=geoid, direction="ellipsoidal_to_orthometric", geoid_dir=geoid_dir)

    # Evaluar con h = 0.0 -> H = 0 - N = -N -> N = -H
    if isinstance(lon, np.ndarray):
        zeros = np.zeros_like(lon, dtype=float)
        _, _, H_out = trans.transform(lon, lat, zeros)
        return -H_out
    elif isinstance(lon, list):
        zeros = [0.0] * len(lon)
        _, _, H_out = trans.transform(lon, lat, zeros)
        return [-val for val in H_out]
    else:
        _, _, H_out = trans.transform(float(lon), float(lat), 0.0)
        return -float(H_out)


def convert_vertical_datum(
    lon: float | list[float] | np.ndarray,
    lat: float | list[float] | np.ndarray,
    z: float | list[float] | np.ndarray,
    source_datum: str,
    target_datum: str,
    geoid_dir: Path | str | None = None,
) -> float | np.ndarray:
    """Conversión analítica real de datum vertical geodésico mediante pyproj y grillas GTX locales.

    Soporta conversiones entre:
    - 'WGS84_ELLIPSOID' (o 'EPSG:4979')
    - 'EGM2008' (Copernicus GLO-30)
    - 'EGM96' (Google GEM-15, NASADEM)
    """
    if source_datum is None or not str(source_datum).strip():
        raise ValueError("Sin datum declarado: 'source_datum' no puede ser nulo o vacío.")
    if target_datum is None or not str(target_datum).strip():
        raise ValueError("Sin datum declarado: 'target_datum' no puede ser nulo o vacío.")

    src = str(source_datum).strip().upper()
    tgt = str(target_datum).strip().upper()

    if src == tgt:
        return z

    # 1. Elipsoide -> Geoide
    if src in ("WGS84_ELLIPSOID", "EPSG:4979", "WGS84"):
        if tgt in ("EGM2008", "EGM08", "EPSG:3855"):
            return convert_ellipsoidal_to_orthometric(lon, lat, z, target_geoid="EGM2008", geoid_dir=geoid_dir)
        elif tgt in ("EGM96", "EPSG:5773"):
            return convert_ellipsoidal_to_orthometric(lon, lat, z, target_geoid="EGM96", geoid_dir=geoid_dir)

    # 2. Geoide -> Elipsoide
    if tgt in ("WGS84_ELLIPSOID", "EPSG:4979", "WGS84"):
        if src in ("EGM2008", "EGM08", "EPSG:3855"):
            return convert_orthometric_to_ellipsoidal(lon, lat, z, source_geoid="EGM2008", geoid_dir=geoid_dir)
        elif src in ("EGM96", "EPSG:5773"):
            return convert_orthometric_to_ellipsoidal(lon, lat, z, source_geoid="EGM96", geoid_dir=geoid_dir)

    # 3. Geoide A -> Elipsoide -> Geoide B
    if src in ("EGM96", "EPSG:5773") and tgt in ("EGM2008", "EGM08", "EPSG:3855"):
        h = convert_orthometric_to_ellipsoidal(lon, lat, z, source_geoid="EGM96", geoid_dir=geoid_dir)
        return convert_ellipsoidal_to_orthometric(lon, lat, h, target_geoid="EGM2008", geoid_dir=geoid_dir)

    if src in ("EGM2008", "EGM08", "EPSG:3855") and tgt in ("EGM96", "EPSG:5773"):
        h = convert_orthometric_to_ellipsoidal(lon, lat, z, source_geoid="EGM2008", geoid_dir=geoid_dir)
        return convert_ellipsoidal_to_orthometric(lon, lat, h, target_geoid="EGM96", geoid_dir=geoid_dir)

    raise ValueError(f"Transformación de datum vertical no soportada: de '{source_datum}' a '{target_datum}'.")


def compute_robust_stats(errors: np.ndarray | list[float]) -> dict[str, float]:
    """Calcula métricas estadísticas robustas (mediana de sesgo, NMAD, RMSE y LE90).

    Referencia: Höhle & Höhle (2009), ISPRS Journal of Photogrammetry and Remote Sensing, 64(4), 398-406.
    """
    err = np.asarray(errors, dtype=float)
    err = err[np.isfinite(err)]
    if err.size == 0:
        return {
            "mediana": 0.0,
            "nmad": 0.0,
            "rmse": 0.0,
            "le90": 0.0,
            "p95_abs_m": 0.0,
            "mean": 0.0,
            "std": 0.0,
            "count": 0,
        }
    med = float(np.median(err))
    abs_err = np.abs(err)
    nmad = float(1.4826 * np.median(np.abs(err - med)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    le90 = float(np.percentile(abs_err, 90))
    p95_abs = float(np.percentile(abs_err, 95))
    mean = float(np.mean(err))
    std = float(np.std(err))
    return {
        "mediana": round(med, 3),
        "nmad": round(nmad, 3),
        "rmse": round(rmse, 3),
        "le90": round(le90, 3),
        "p95_abs_m": round(p95_abs, 3),
        "mean": round(mean, 3),
        "std": round(std, 3),
        "count": int(err.size),
    }


def assume_same_vertical_datum(
    z: np.ndarray | float,
    source_datum: str | None = None,
    target_datum: str | None = None,
) -> np.ndarray | float:
    """Adopta la equivalencia práctica de datum vertical bajo supuesto metodológico declarado.

    IMPORTANTE (Limitación de datum vertical):
    - Esta función NO realiza una transformación analítica de ondulación geoidal de grilla
      (las grillas geoidales locales no se incluyen para mantener la suite 100% offline).
    - Las cotas de los mojones del IGN están referidas al Sistema de Alturas Nacional (IGN),
      NO a EGM2008 ni a EGM96.
    - Copernicus GLO-30 está nativamente en EGM2008 y Google GEM-15 en EGM96.
    - Se adopta el supuesto metodológico declarado (SUPUESTO_DEM_DATUM_DIFERENCIA_DESPRECIABLE)
      de que la diferencia entre modelos geoidales en la zona es despreciable frente al sesgo
      sistemático empírico (+3,1 m en GEM-15) y a la dispersión del sensor (~1,15 m NMAD en Copernicus).

    Regla de integridad:
    - Sin datum declarado explícitamente (`source_datum`), NO se adopta un valor por omisión silencioso
      con patrón 'or', sino que se eleva ValueError.
    """
    if source_datum is None or not str(source_datum).strip():
        raise ValueError(
            "Sin datum declarado: no se puede asumir equivalencia de datum vertical sin 'source_datum'. "
            "Especifique el datum de origen (ej. 'EGM96', 'EGM2008') o descarte la comparación."
        )

    tgt = str(target_datum if target_datum is not None else SUPUESTO_DEM_DATUM_COMUN_VERTICAL.valor).strip().upper()
    src = str(source_datum).strip().upper()
    if src == tgt:
        return z

    return z


def leave_one_out_validation(
    features: list[dict[str, Any]],
    dem_key: str = "cota_gem15_m",
    ign_key: str = "cota_ign_m",
    exclude_topographic: bool | None = None,
) -> dict[str, Any]:
    """Ejecuta validación cruzada fuera de muestra (Leave-One-Out, LOO) sobre una red de mojones IGN.

    Para cada mojón k de los N mojones válidos:
      1. Calibra el sesgo con los N - 1 mojones restantes:
         bias_{-k} = mediana({ z_dem[j] - z_ign[j] : j != k })
      2. Predice y corrige la cota del mojón excluido:
         z_calib[k] = z_dem[k] - bias_{-k}
      3. Mide el error fuera de muestra:
         e_loo[k] = z_calib[k] - z_ign[k] = (z_dem[k] - z_ign[k]) - bias_{-k}

    Reglas de inclusión:
      - Por defecto (SUPUESTO_DEM_EXCLUIR_RED_TOPOGRAFICA = True), la red 'topografica'
        queda excluida de la validación y de la calibración por presentar dispersión
        anómala (NMAD > 3,5 m) y cotas dudosas documentadas (Spec 014 §1.2).
      - Solo participan mojones de 'alta_precision' y 'precision' no marcados como excluidos.
    """
    should_exclude_topo = (
        bool(SUPUESTO_DEM_EXCLUIR_RED_TOPOGRAFICA.valor)
        if exclude_topographic is None
        else bool(exclude_topographic)
    )

    valid_points: list[dict[str, Any]] = []
    excluded_points: list[dict[str, Any]] = []

    for feat in features:
        props = feat.get("properties", feat)
        red = props.get("red")
        is_excl = bool(props.get("excluida", False))

        if should_exclude_topo and red == "topografica":
            excluded_points.append(props)
            continue
        if is_excl:
            excluded_points.append(props)
            continue

        c_dem = props.get(dem_key)
        c_ign = props.get(ign_key)
        if c_dem is not None and c_ign is not None:
            valid_points.append(props)
        else:
            excluded_points.append(props)

    n = len(valid_points)
    if n < 2:
        return {
            "status": "insuficientes_puntos",
            "n_valid": n,
            "n_excluded": len(excluded_points),
            "in_sample": compute_robust_stats(np.array([])),
            "out_of_sample": compute_robust_stats(np.array([])),
            "per_point_loo_errors": [],
        }

    raw_dem = np.array([float(p[dem_key]) for p in valid_points], dtype=float)
    cota_ign = np.array([float(p[ign_key]) for p in valid_points], dtype=float)
    raw_errors = raw_dem - cota_ign

    # 1. Ajuste In-Sample (calibrar con todos y evaluar con todos)
    in_sample_bias = float(np.median(raw_errors))
    in_sample_errors = raw_errors - in_sample_bias
    in_sample_stats = compute_robust_stats(in_sample_errors)

    # 2. Ajuste Out-of-Sample Leave-One-Out (LOO)
    loo_errors = np.zeros(n, dtype=float)
    loo_biases_applied = np.zeros(n, dtype=float)
    per_point_results: list[dict[str, Any]] = []

    for i in range(n):
        # Muestra de calibración: todos los mojones excepto i
        train_errors = np.delete(raw_errors, i)
        calib_bias = float(np.median(train_errors))
        loo_biases_applied[i] = calib_bias

        # Predicción fuera de muestra para el mojón i
        pred_z = raw_dem[i] - calib_bias
        err_loo = float(pred_z - cota_ign[i])
        loo_errors[i] = err_loo

        p = valid_points[i]
        per_point_results.append({
            "nomenclatura": p.get("nomenclatura"),
            "red": p.get("red"),
            "cota_ign_m": float(cota_ign[i]),
            "cota_dem_raw_m": float(raw_dem[i]),
            "calib_bias_loo_m": round(calib_bias, 3),
            "cota_calibrada_loo_m": round(float(pred_z), 3),
            "error_loo_m": round(err_loo, 3),
        })

    out_of_sample_stats = compute_robust_stats(loo_errors)
    raw_stats = compute_robust_stats(raw_errors)

    return {
        "status": "ok",
        "n_valid": n,
        "n_excluded": len(excluded_points),
        "raw_stats": raw_stats,
        "in_sample_stats": in_sample_stats,
        "out_of_sample_stats": out_of_sample_stats,
        "per_point_results": per_point_results,
    }


def validate_dem_against_reference_raster(
    dem_evaluated: np.ndarray | Path | str,
    reference_raster: Path | str | None = None,
    evaluated_transform: Any = None,
    evaluated_crs: str | None = None,
    mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Punto de entrada para validar un DEM contra un ráster de referencia (e.g. MDE IGN 5 m Villa Mercedes 2014).

    Si el archivo de referencia aún no existe en el repositorio (está en proceso de provisión oficial),
    reporta un estado estructurado 'raster_no_disponible' con la ruta esperada sin generar excepciones.

    Si el ráster de referencia existe, calcula la matriz de discrepancia alineada celda a celda
    y reporta las métricas de sesgo, NMAD, RMSE y LE90.
    """
    ref_path_str = reference_raster or str(SUPUESTO_DEM_RASTER_REFERENCIA_PATH.valor)
    ref_path = Path(ref_path_str)

    if not ref_path.exists():
        return {
            "status": "raster_no_disponible",
            "reference_path": str(ref_path),
            "motivo": (
                "El ráster de referencia (MDE IGN 5 m Villa Mercedes 2014) no se encuentra disponible "
                "en la ruta configurada. El punto de entrada queda formalizado para validación continua."
            ),
            "metrics": None,
        }

    import rasterio
    from rasterio.warp import Resampling, reproject

    with rasterio.open(ref_path) as ref_src:
        ref_crs = ref_src.crs
        ref_transform = ref_src.transform
        ref_w, ref_h = ref_src.width, ref_src.height
        ref_data = ref_src.read(1).astype("float32")
        ref_nodata = ref_src.nodata

    if isinstance(dem_evaluated, (str, Path)):
        with rasterio.open(dem_evaluated) as eval_src:
            eval_data = eval_src.read(1).astype("float32")
            eval_transform = eval_src.transform
            eval_crs = eval_src.crs
            eval_nodata = eval_src.nodata
    else:
        if evaluated_crs is None or not str(evaluated_crs).strip():
            raise ValueError("Sin CRS declarado: dem_evaluated como array en memoria requiere 'evaluated_crs'.")
        if evaluated_transform is None:
            raise ValueError("Sin transformación declarada: dem_evaluated como array en memoria requiere 'evaluated_transform'.")
        eval_data = np.asarray(dem_evaluated, dtype="float32")
        eval_transform = evaluated_transform
        eval_crs = evaluated_crs
        eval_nodata = np.nan

    # Reproyectar DEM evaluado a la grilla y resolución del ráster de referencia
    aligned_eval = np.full((ref_h, ref_w), np.nan, dtype="float32")
    reproject(
        source=eval_data,
        destination=aligned_eval,
        src_transform=eval_transform,
        src_crs=eval_crs,
        src_nodata=eval_nodata,
        dst_transform=ref_transform,
        dst_crs=ref_crs,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )

    valid_mask = np.isfinite(aligned_eval) & np.isfinite(ref_data)
    if ref_nodata is not None:
        valid_mask &= (ref_data != ref_nodata)
    if mask is not None:
        valid_mask &= mask

    diff = aligned_eval[valid_mask] - ref_data[valid_mask]
    stats = compute_robust_stats(diff)

    return {
        "status": "ok",
        "reference_path": str(ref_path),
        "valid_cells": int(diff.size),
        "total_cells": int(ref_data.size),
        "coverage_pct": round(float(diff.size) / float(ref_data.size) * 100.0, 2) if ref_data.size else 0.0,
        "metrics": stats,
    }


def spatial_block_cross_validation(
    points: list[dict[str, Any]],
    block_size_km: float = 10.0,
    dem_key: str = "cota_dem_m",
    ref_key: str = "cota_ref_m",
    lon_key: str = "longitude",
    lat_key: str = "latitude",
) -> dict[str, Any]:
    """Ejecuta validación cruzada por bloques espaciales (Spatial Block Cross-Validation).

    Agrupa las observaciones en bloques geográficos de tamaño block_size_km x block_size_km.
    Para cada bloque k:
      1. Calibra el sesgo con los puntos pertenecientes a los restantes bloques (entrenamiento).
      2. Evalúa las predicciones fuera de muestra sobre los puntos del bloque k (test).
    Mitiga el sesgo optimista derivado de la autocorrelación espacial (Roberts et al. 2017).
    """
    valid = []
    for p in points:
        props = p.get("properties", p)
        if (
            props.get(dem_key) is not None
            and props.get(ref_key) is not None
            and props.get(lon_key) is not None
            and props.get(lat_key) is not None
        ):
            valid.append(props)

    if len(valid) < 2:
        return {
            "status": "insuficientes_puntos",
            "n_valid": len(valid),
            "n_blocks": 0,
            "raw_stats": compute_robust_stats(np.array([])),
            "in_sample_stats": compute_robust_stats(np.array([])),
            "block_loo_stats": compute_robust_stats(np.array([])),
        }

    # Asignar bloque espacial por aproximación geodésica local
    lat_mean = float(np.mean([float(p[lat_key]) for p in valid]))
    rad = math.radians(lat_mean)
    deg_lat_km = 110.574
    deg_lon_km = 111.320 * max(0.1, math.cos(rad))

    block_dlat = block_size_km / deg_lat_km
    block_dlon = block_size_km / deg_lon_km

    blocks: dict[tuple[int, int], list[int]] = {}
    for i, p in enumerate(valid):
        b_x = int(math.floor(float(p[lon_key]) / block_dlon))
        b_y = int(math.floor(float(p[lat_key]) / block_dlat))
        blocks.setdefault((b_x, b_y), []).append(i)

    raw_dem = np.array([float(p[dem_key]) for p in valid], dtype=float)
    ref_z = np.array([float(p[ref_key]) for p in valid], dtype=float)
    raw_errors = raw_dem - ref_z

    raw_stats = compute_robust_stats(raw_errors)
    in_sample_bias = float(np.median(raw_errors))
    in_sample_stats = compute_robust_stats(raw_errors - in_sample_bias)

    if len(blocks) < 2:
        return {
            "status": "bloque_unico",
            "n_valid": len(valid),
            "n_blocks": 1,
            "raw_stats": raw_stats,
            "in_sample_stats": in_sample_stats,
            "block_loo_stats": in_sample_stats,
        }

    block_loo_errors = np.zeros(len(valid), dtype=float)
    for _b_coord, test_indices in blocks.items():
        train_mask = np.ones(len(valid), dtype=bool)
        train_mask[test_indices] = False

        if not np.any(train_mask):
            calib_bias = in_sample_bias
        else:
            calib_bias = float(np.median(raw_errors[train_mask]))

        for idx in test_indices:
            pred_z = raw_dem[idx] - calib_bias
            block_loo_errors[idx] = pred_z - ref_z[idx]

    block_loo_stats = compute_robust_stats(block_loo_errors)

    return {
        "status": "ok",
        "n_valid": len(valid),
        "n_blocks": len(blocks),
        "block_size_km": block_size_km,
        "raw_stats": raw_stats,
        "in_sample_stats": in_sample_stats,
        "block_loo_stats": block_loo_stats,
    }


def spatial_block_cross_validation_arrays(
    lons: np.ndarray,
    lats: np.ndarray,
    dem_z: np.ndarray,
    ref_z: np.ndarray,
    block_size_km: float = 10.0,
) -> dict[str, Any]:
    """Versión vectorizada de Spatial Block Cross-Validation sobre arreglos numpy."""
    lons_a = np.asarray(lons, dtype=float)
    lats_a = np.asarray(lats, dtype=float)
    dem_a = np.asarray(dem_z, dtype=float)
    ref_a = np.asarray(ref_z, dtype=float)

    valid_mask = np.isfinite(lons_a) & np.isfinite(lats_a) & np.isfinite(dem_a) & np.isfinite(ref_a)
    n_valid = int(np.count_nonzero(valid_mask))
    if n_valid < 2:
        return {
            "status": "insuficientes_puntos",
            "n_valid": n_valid,
            "n_blocks": 0,
            "raw_stats": compute_robust_stats(np.array([])),
            "in_sample_stats": compute_robust_stats(np.array([])),
            "block_loo_stats": compute_robust_stats(np.array([])),
        }

    lons_v = lons_a[valid_mask]
    lats_v = lats_a[valid_mask]
    dem_v = dem_a[valid_mask]
    ref_v = ref_a[valid_mask]

    lat_mean = float(np.mean(lats_v))
    deg_lat_km = 110.574
    deg_lon_km = 111.320 * max(0.1, math.cos(math.radians(lat_mean)))
    block_dlat = block_size_km / deg_lat_km
    block_dlon = block_size_km / deg_lon_km

    bx = np.floor(lons_v / block_dlon).astype(np.int64)
    by = np.floor(lats_v / block_dlat).astype(np.int64)
    # Codificar pares (bx, by) en clave única de 64 bits
    block_keys = bx * 1_000_000_000 + by
    _, inv = np.unique(block_keys, return_inverse=True)
    n_blocks = int(inv.max()) + 1

    raw_errors = dem_v - ref_v
    raw_stats = compute_robust_stats(raw_errors)
    in_sample_bias = float(np.median(raw_errors))
    in_sample_stats = compute_robust_stats(raw_errors - in_sample_bias)

    if n_blocks < 2:
        return {
            "status": "bloque_unico",
            "n_valid": n_valid,
            "n_blocks": 1,
            "raw_stats": raw_stats,
            "in_sample_stats": in_sample_stats,
            "block_loo_stats": in_sample_stats,
        }

    block_loo_errors = np.empty(n_valid, dtype=float)
    for b_id in range(n_blocks):
        test_mask = inv == b_id
        train_mask = ~test_mask
        calib_bias = float(np.median(raw_errors[train_mask])) if np.any(train_mask) else in_sample_bias
        block_loo_errors[test_mask] = (dem_v[test_mask] - calib_bias) - ref_v[test_mask]

    block_loo_stats = compute_robust_stats(block_loo_errors)
    return {
        "status": "ok",
        "n_valid": n_valid,
        "n_blocks": n_blocks,
        "block_size_km": block_size_km,
        "raw_stats": raw_stats,
        "in_sample_stats": in_sample_stats,
        "block_loo_stats": block_loo_stats,
    }
