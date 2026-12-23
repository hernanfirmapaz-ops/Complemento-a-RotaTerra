"""Tests offline para hallazgos post-merge de #169."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing.hydrology.jrc_validation import (
    compute_jrc_confusion_matrix,
    format_jrc_markdown_table,
)
from scripts import validar_icesat2_regional as val_mod


def test_iou_none_when_no_valid_cells_or_zero_union_and_table_dash():
    mask = np.ones((4, 4), dtype=bool)
    empty_jrc = np.full((4, 4), np.nan, dtype=np.float32)
    res_no_valid = compute_jrc_confusion_matrix(
        predicted_bajos=np.zeros((4, 4), dtype=bool),
        jrc_occurrence_grid=empty_jrc,
        mascara_lote=mask,
        pixel_size_m=30.0,
    )
    assert res_no_valid["iou"] is None

    res_zero_union = compute_jrc_confusion_matrix(
        predicted_bajos=np.zeros((4, 4), dtype=bool),
        jrc_occurrence_grid=np.zeros((4, 4), dtype=np.float32),
        mascara_lote=mask,
        pixel_size_m=30.0,
    )
    assert res_zero_union["iou"] is None

    row = {
        "lote": "test_vacio",
        "zona": "llanura_medanosa",
        "umbral_d005_m": 0.79,
        "modo": "preserve",
        "status": "ok",
        **res_zero_union,
    }
    md = format_jrc_markdown_table([row])
    assert "| — |" in md


def test_icesat2_experiment_discards_variant_b_c_when_bias_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cop_tif = tmp_path / "cop.tif"
    gem_tif = tmp_path / "gem.tif"
    reg_tif = tmp_path / "reg.tif"
    transform = from_origin(-65.5, -33.5, 0.001, 0.001)
    for p in (cop_tif, gem_tif, reg_tif):
        with rasterio.open(
            p, "w", driver="GTiff", height=8, width=8, count=1, dtype="float32", crs="EPSG:4326", transform=transform
        ) as dst:
            dst.write(np.full((8, 8), 100.0, dtype=np.float32), 1)

    seg = val_mod.ATL08Segment(
        segment_id=1,
        latitude=-33.504,
        longitude=-65.496,
        h_te_best_fit_m=100.0,
        h_te_uncertainty_m=0.1,
        h_canopy_m=0.0,
        terrain_slope=0.01,
        granule_id="TEST",
        acquisition_date="2024-01-01",
    )
    monkeypatch.setattr(val_mod, "_filter_common_footprint", lambda segs, paths, chunk_size=5000: list(segs))

    def _fake_validate(**kwargs):
        if kwargs.get("source_dem") == "gem15_egm2008":
            return {"status": "sin_datos", "sesgo_mediana_m": None}
        return {"status": "ok", "n_segmentos": 1, "sesgo_mediana_m": 0.0}

    monkeypatch.setattr(val_mod, "validate_dem_by_blocks", _fake_validate)

    out_dir = tmp_path / "cache"
    out_dir.mkdir()
    res = val_mod.run_relief_experiment(
        cop_path=cop_tif,
        gem_path=gem_tif,
        segments_100m=[seg],
        segments_20m=None,
        cache_dir=out_dir,
        regional_slope_tif=reg_tif,
    )
    assert res["gem15_bias_egm2008_m"] is None
    assert res["calidad"] == "descartada"
    assert res["by_resolution"]["100m"]["B_gem15_sesgo_corregido"]["calidad"] == "descartada"
    assert res["by_resolution"]["100m"]["C_fusion_cop_gem15"]["calidad"] == "descartada"
    assert not (out_dir / "gem15_sesgo_corregido.tif").exists()
    assert not (out_dir / "fusion_cop_gem15.tif").exists()
