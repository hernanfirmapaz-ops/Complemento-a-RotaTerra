"""Tests offline para la matriz de aciertos contra JRC Global Surface Water (Refs #41)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing.dem import sources as dem_sources
from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology import jrc_validation
from geoprocessing.hydrology.jrc_validation import (
    compute_jrc_confusion_matrix,
    evaluate_jrc_on_lot,
    evaluate_jrc_on_window,
    format_jrc_markdown_table,
)


def test_confusion_matrix_aciertos_falsas_alarmas_y_omisiones():
    mascara = np.ones((4, 4), dtype=bool)
    pred = np.zeros((4, 4), dtype=bool)
    jrc = np.zeros((4, 4), dtype=float)

    # 2 aciertos (TP)
    pred[0, 0] = True
    pred[0, 1] = True
    jrc[0, 0] = 50.0
    jrc[0, 1] = 20.0

    # 1 falsa alarma (FP)
    pred[1, 0] = True
    jrc[1, 0] = 0.0

    # 1 omisión (FN)
    jrc[2, 2] = 35.0

    res = compute_jrc_confusion_matrix(pred, jrc, mascara, pixel_size_m=30.0, jrc_min_occurrence_pct=10.0)
    assert res["status"] == "ok"
    assert res["aciertos"] == 2
    assert res["falsas_alarmas"] == 1
    assert res["omisiones"] == 1
    assert res["verdaderos_negativos"] == 12
    assert res["iou"] == pytest.approx(0.5, abs=1e-4)
    assert res["precision"] == pytest.approx(2 / 3, abs=1e-3)
    assert res["recall"] == pytest.approx(2 / 3, abs=1e-3)


def test_evaluate_jrc_en_los_dos_lotes_de_prueba_offline(monkeypatch, tmp_path: Path):
    def _fail_fetch_cop(bbox, destino):
        raise dem_sources.DemSourceError("sin red simulado")

    monkeypatch.setattr(dem_sources, "fetch_copernicus", _fail_fetch_cop)
    monkeypatch.setattr(jrc_validation, "fetch_jrc_occurrence_grid", lambda dem: None)

    lotes_dir = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "lotes"
    pares = [
        (lotes_dir / "san_luis_parcela_205.geojson", lotes_dir / "san_luis_parcela_205_dem.tif"),
        (lotes_dir / "san_luis_piedemonte_492.geojson", lotes_dir / "san_luis_piedemonte_492_dem.tif"),
    ]

    # Sin red debe devolver sin_conexion_jrc sin inventar valores
    sin_red = [evaluate_jrc_on_lot(gj, tif) for gj, tif in pares]
    assert all(r["status"] == "sin_conexion_jrc" for r in sin_red)

    # Con grilla JRC simulada para probar flujo completo en ambos lotes de prueba
    con_jrc = []
    for gj, tif in pares:
        dem = Dem.open(tif)
        jrc_mock = np.zeros_like(dem.z, dtype=float)
        h, w = jrc_mock.shape
        jrc_mock[h // 3 : h // 2, w // 3 : w // 2] = 25.0
        con_jrc.append(evaluate_jrc_on_lot(gj, tif, jrc_grid=jrc_mock))

    assert len(con_jrc) == 2
    assert all(r["status"] == "ok" and r["celdas_evaluadas"] > 0 for r in con_jrc)
    md = format_jrc_markdown_table(con_jrc)
    assert "Aciertos (ha)" in md and "Falsas alarmas (ha)" in md and "Omisiones (ha)" in md
    assert "JRC (Landsat 30 m, mensual) detecta agua que persiste" in md

    # Ventanas 5x5 km de llanura medanosa (elegida con JRC y ciega al centroide) con error de red simulado
    for nombre_v in ("san_luis_llanura_jrc_5km.geojson", "san_luis_llanura_centroide_5km.geojson"):
        ventana_llanura = lotes_dir / nombre_v
        res_win = evaluate_jrc_on_window(ventana_llanura)
        assert res_win["status"] == "sin_conexion_jrc"
        assert res_win["zona"] == "llanura_medanosa"
        assert "sin red simulado" in res_win["motivo"]

    # GeoJSON sin properties.zona debe caer en 'indeterminada', nunca fija en 'llanura_medanosa'
    gj_sin_zona = tmp_path / "sin_zona.geojson"
    gj_sin_zona.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"name": "Ventana sin zona"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[-65.38, -33.98], [-65.34, -33.98], [-65.34, -33.94], [-65.38, -33.94], [-65.38, -33.98]]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res_indet = evaluate_jrc_on_window(gj_sin_zona)
    assert res_indet["status"] == "sin_conexion_jrc"
    assert res_indet["zona"] == "indeterminada"
    assert "motivo" in res_indet


def test_evaluate_jrc_window_con_geotiffs_sinteticos_sin_red(tmp_path: Path):
    gj = tmp_path / "ventana_sintetica.geojson"
    gj.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"name": "Ventana Sintética", "zona": "llanura_medanosa"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[-65.38, -33.98], [-65.34, -33.98], [-65.34, -33.94], [-65.38, -33.94], [-65.38, -33.98]]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # GeoTIFFs sintéticos cubriendo [-65.40, -34.00] a [-65.32, -33.92] en EPSG:4326
    ny, nx = 60, 60
    res_deg = 0.0015
    transform = from_origin(-65.40, -33.92, res_deg, res_deg)

    cop_arr = np.full((ny, nx), 450.0, dtype=np.float32)
    cop_arr[20:32, 20:32] = 447.0  # cubeta de 3.0 m (> 0.88 m)
    cop_tif = tmp_path / "cop_sint.tif"
    with rasterio.open(
        cop_tif, "w", driver="GTiff", height=ny, width=nx, count=1, dtype="float32", crs="EPSG:4326", transform=transform
    ) as dst:
        dst.write(cop_arr, 1)

    jrc_arr = np.zeros((ny, nx), dtype=np.float32)
    jrc_arr[22:30, 22:30] = 45.0  # ocurrencia >= 10 % en el centro de la cubeta
    jrc_tif = tmp_path / "jrc_sint.tif"
    with rasterio.open(
        jrc_tif, "w", driver="GTiff", height=ny, width=nx, count=1, dtype="float32", crs="EPSG:4326", transform=transform
    ) as dst:
        dst.write(jrc_arr, 1)

    res = evaluate_jrc_on_window(
        geojson_path=gj,
        copernicus_tif=cop_tif,
        jrc_tif=jrc_tif,
        conditioning_mode="preserve",
    )
    assert res["status"] == "ok"
    assert res["zona"] == "llanura_medanosa"
    assert res["aciertos"] > 0
    assert res["iou"] > 0.0
    assert res["precision"] is not None and res["recall"] is not None
