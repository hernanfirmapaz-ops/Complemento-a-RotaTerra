"""Experimento de fusión y corrección de sesgo entre Copernicus GLO-30 y GEM-15 (Refs #20).

No modifica el DEM por defecto del sistema (D-001 sigue vigente con Copernicus GLO-30).
Variantes del experimento:
- A: Copernicus GLO-30 (EGM2008).
- B: GEM-15 con sesgo regional corregido (mediana contra ICESat-2 en EGM2008).
- C: Fusión: Copernicus paso bajo (radio como supuesto calibrable) + detalle de GEM-15
     (GEM-15 corregido menos su paso bajo), y GEM-15 corregido en árboles/construcciones
     si se provee una capa de cobertura con fuente (si no hay, solo la parte de detalle).
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject
from rasterio.windows import Window

from geoprocessing.supuestos import SUPUESTO_FUSION_PASO_BAJO_RADIO_M


def _gaussian_kernel_1d(sigma: float) -> np.ndarray:
    # Truncado a ±3σ (contiene >99,7 % de la masa gaussiana; radio mínimo 1 px)
    radius = max(1, int(math.ceil(3.0 * float(sigma))))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / max(float(sigma), 1e-6)) ** 2)
    return k / k.sum()


def _separable_gaussian_2d(arr: np.ndarray, sigma_yx: tuple[float, float]) -> np.ndarray:
    ky = _gaussian_kernel_1d(sigma_yx[0])
    kx = _gaussian_kernel_1d(sigma_yx[1])
    ry = len(ky) // 2
    rx = len(kx) // 2

    padded_y = np.pad(arr, ((ry, ry), (0, 0)), mode="edge")
    conv_y = np.zeros_like(arr, dtype=np.float64)
    for idx, w in enumerate(ky):
        conv_y += w * padded_y[idx : idx + arr.shape[0], :]

    padded_x = np.pad(conv_y, ((0, 0), (rx, rx)), mode="edge")
    conv_xy = np.zeros_like(arr, dtype=np.float64)
    for idx, w in enumerate(kx):
        conv_xy += w * padded_x[:, idx : idx + arr.shape[1]]
    return conv_xy


def _normalized_gaussian(arr: np.ndarray, sigma_yx: tuple[float, float]) -> np.ndarray:
    """Filtro gaussiano normalizado que ignora NaNs/nodata en los bordes o huecos."""
    valid = np.isfinite(arr)
    if not np.any(valid):
        return np.full_like(arr, np.nan, dtype=np.float32)
    vals = np.where(valid, arr, 0.0).astype(np.float64)
    weights = valid.astype(np.float64)
    smooth_vals = _separable_gaussian_2d(vals, sigma_yx)
    smooth_w = _separable_gaussian_2d(weights, sigma_yx)
    out = np.full(arr.shape, np.nan, dtype=np.float32)
    ok = valid & (smooth_w > 1e-6)
    out[ok] = (smooth_vals[ok] / smooth_w[ok]).astype(np.float32)
    return out


def _sigma_px_for_raster(src: rasterio.DatasetReader, radius_m: float) -> tuple[float, float]:
    """Convierte radio en metros a sigma en píxeles (y, x) para CRS geográfico o métrico."""
    res_x = abs(float(src.transform.a))
    res_y = abs(float(src.transform.e))
    if src.crs is not None and src.crs.is_geographic:
        b = src.bounds
        lat_mid_rad = math.radians(0.5 * (b.bottom + b.top))
        m_per_deg_y = 111_320.0
        m_per_deg_x = max(111_320.0 * math.cos(lat_mid_rad), 1.0)
        px_m_x = res_x * m_per_deg_x
        px_m_y = res_y * m_per_deg_y
    else:
        px_m_x = res_x
        px_m_y = res_y
    # Piso de 0,5 px en σ para evitar un núcleo degenerado de 1 px cuando el radio < 0,5 px
    sigma_y = max(0.5, float(radius_m) / max(px_m_y, 1e-6))
    sigma_x = max(0.5, float(radius_m) / max(px_m_x, 1e-6))
    return (sigma_y, sigma_x)


def apply_bias_correction_raster(
    gem_tif: Path | str,
    bias_median_m: float,
    out_tif: Path | str,
    block_px: int = 1024,
) -> Path:
    """Genera un GeoTIFF de GEM-15 corregido restando la mediana regional de sesgo (por bloques)."""
    src_path = Path(gem_tif)
    out_path = Path(out_tif)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        nodata = src.nodata
        out_nodata = -9999.0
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
                    win = Window(col, row, w, h)
                    data = src.read(1, window=win).astype(np.float32)
                    valid = np.isfinite(data)
                    if nodata is not None and not np.isnan(nodata):
                        valid &= data != float(nodata)
                    out = np.full(data.shape, out_nodata, dtype=np.float32)
                    out[valid] = (data[valid] - float(bias_median_m)).astype(np.float32)
                    dst.write(out, 1, window=win)
    return out_path


def build_fusion_cop_gem15_raster(
    cop_tif: Path | str,
    gem_corr_tif: Path | str,
    out_tif: Path | str,
    lowpass_radius_m: float | None = None,
    cover_mask_tif: Path | str | None = None,
    block_px: int = 1024,
) -> Path:
    """Construye la variante C (fusión Copernicus paso bajo + detalle GEM-15) por bloques con halo.

    Si `cover_mask_tif` (capa de cobertura con fuente, >0 donde hay árboles/construcciones) es provista,
    en esas celdas usa directamente `gem_corr`; si no hay capa de cobertura, aplica solo la parte de detalle.
    """
    radius_m = float(
        lowpass_radius_m if lowpass_radius_m is not None else SUPUESTO_FUSION_PASO_BAJO_RADIO_M.valor
    )
    cop_path = Path(cop_tif)
    gem_path = Path(gem_corr_tif)
    out_path = Path(out_tif)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(gem_path) as gem_src, rasterio.open(cop_path) as cop_src:
        sigma_y, sigma_x = _sigma_px_for_raster(gem_src, radius_m)
        pad_y = max(2, int(math.ceil(3.0 * sigma_y)))
        pad_x = max(2, int(math.ceil(3.0 * sigma_x)))

        gem_nodata = gem_src.nodata
        cop_nodata = cop_src.nodata
        out_nodata = -9999.0

        profile = gem_src.profile.copy()
        profile.update(
            driver="GTiff",
            dtype="float32",
            nodata=out_nodata,
            compress="DEFLATE",
            BIGTIFF="IF_SAFER",
        )

        cover_src = rasterio.open(cover_mask_tif) if cover_mask_tif is not None else None
        try:
            with rasterio.open(out_path, "w", **profile) as dst:
                for row in range(0, gem_src.height, block_px):
                    h = min(block_px, gem_src.height - row)
                    for col in range(0, gem_src.width, block_px):
                        w = min(block_px, gem_src.width - col)
                        r0 = max(0, row - pad_y)
                        c0 = max(0, col - pad_x)
                        r1 = min(gem_src.height, row + h + pad_y)
                        c1 = min(gem_src.width, col + w + pad_x)
                        ext_win = Window(c0, r0, c1 - c0, r1 - r0)
                        ext_transform = gem_src.window_transform(ext_win)

                        gem_raw = gem_src.read(1, window=ext_win).astype(np.float32)
                        gem_valid = np.isfinite(gem_raw)
                        if gem_nodata is not None and not np.isnan(gem_nodata):
                            gem_valid &= gem_raw != float(gem_nodata)
                        gem_arr = np.where(gem_valid, gem_raw, np.nan).astype(np.float32)

                        cop_arr = np.full(gem_arr.shape, np.nan, dtype=np.float32)
                        reproject(
                            source=rasterio.band(cop_src, 1),
                            destination=cop_arr,
                            src_transform=cop_src.transform,
                            src_crs=cop_src.crs,
                            src_nodata=cop_nodata,
                            dst_transform=ext_transform,
                            dst_crs=gem_src.crs,
                            dst_nodata=np.nan,
                            resampling=Resampling.bilinear,
                        )

                        cop_low = _normalized_gaussian(cop_arr, (sigma_y, sigma_x))
                        gem_low = _normalized_gaussian(gem_arr, (sigma_y, sigma_x))
                        gem_detail = gem_arr - gem_low
                        fusion_ext = cop_low + gem_detail

                        if cover_src is not None:
                            # nodata = -1 (int16) distinto de 0, ya que 0 es una clase válida de cobertura
                            cov_arr = np.full(gem_arr.shape, -1, dtype=np.int16)
                            reproject(
                                source=rasterio.band(cover_src, 1),
                                destination=cov_arr,
                                src_transform=cover_src.transform,
                                src_crs=cover_src.crs,
                                src_nodata=cover_src.nodata,
                                dst_transform=ext_transform,
                                dst_crs=gem_src.crs,
                                dst_nodata=-1,
                                resampling=Resampling.nearest,
                            )
                            cov_mask = (cov_arr > 0) & np.isfinite(gem_arr)
                            fusion_ext = np.where(cov_mask, gem_arr, fusion_ext)

                        iy0 = row - r0
                        ix0 = col - c0
                        inner = fusion_ext[iy0 : iy0 + h, ix0 : ix0 + w]
                        out_block = np.where(np.isfinite(inner), inner, out_nodata).astype(np.float32)
                        dst.write(out_block, 1, window=Window(col, row, w, h))
        finally:
            if cover_src is not None:
                cover_src.close()

    return out_path
