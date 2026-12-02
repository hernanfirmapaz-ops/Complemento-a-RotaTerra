"""Tests offline para la matriz de aciertos contra JRC Global Surface Water (Refs #41)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from geoprocessing.dem.terrain import Dem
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


def test_evaluate_jrc_en_los_dos_lotes_de_prueba_offline(monkeypatch):
    monkeypatch.setenv("GDAL_HTTP_ENABLED", "NO")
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

    # Ventana 5x5 km de llanura medanosa (elegida con JRC) sin red devuelve sin_conexion_jrc
    ventana_llanura = lotes_dir / "san_luis_llanura_jrc_5km.geojson"
    assert ventana_llanura.exists()
    res_win = evaluate_jrc_on_window(ventana_llanura)
    assert res_win["status"] == "sin_conexion_jrc"
    assert res_win["zona"] == "llanura_medanosa"
