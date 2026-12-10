"""Tests 100 % offline para integración Sentinel-1 (Spec 036, Refs #41)."""

from __future__ import annotations

import io
import json
import logging
import urllib.error
from pathlib import Path

import numpy as np
import pytest

from geoprocessing import supuestos
from geoprocessing.hydrology import sentinel1 as s1
from geoprocessing.hydrology.anegamiento import compute_ponding_probability
from geoprocessing.hydrology.jrc_validation import (
    evaluate_jrc_with_sentinel1_comparison,
    format_jrc_markdown_table,
)
from geoprocessing.rainfall.rem_sanluis import REM_ATTRIBUTION


def test_s1_coeficiente_unico_y_supuestos_declarados():
    assert s1.S1_BACKSCATTER_COEFF == "SIGMA0_ELLIPSOID"
    assert s1.S1_ORTHORECTIFY is True
    assert s1.S1_DEM_INSTANCE == "COPERNICUS_30"
    # No se mezcla SIGMA0_ELLIPSOID con GAMMA0_TERRAIN en el módulo operativo
    src = Path(s1.__file__).read_text(encoding="utf-8")
    assert '"GAMMA0_TERRAIN"' not in src and "'GAMMA0_TERRAIN'" not in src

    assert supuestos.SUPUESTO_S1_SIGMA0_VV_MAX_AGUA_DB.valor == -15.0
    assert "s1_flooding_visualisation" in supuestos.SUPUESTO_S1_SIGMA0_VV_MAX_AGUA_DB.fuente_referencia
    assert supuestos.SUPUESTO_S1_DELTA_VV_CAIDA_MIN_DB.valor == -3.0
    assert supuestos.SUPUESTO_S1_DELTA_VV_CAIDA_MIN_DB.fuente_referencia == "supuesto calibrable sin fuente"
    assert supuestos.SUPUESTO_S1_PENDIENTE_MAX_AGUA_PCT.valor == 5.0
    assert "UN-SPIDER" in supuestos.SUPUESTO_S1_PENDIENTE_MAX_AGUA_PCT.fuente_referencia
    assert supuestos.SUPUESTO_S1_ESCENAS_BASE_SECA.valor == 3


def test_consumo_cuota_cdse_en_solicitudes_y_pu_con_minimo():
    lote_chico = s1.estimate_cdse_quota_consumption(10.0)
    assert lote_chico["solicitudes_process_api"] == 4  # 1 evento + 3 escenas base seca
    assert lote_chico["pu_por_solicitud"] >= 0.005
    assert lote_chico["cuota_mensual_solicitudes"] == 10_000
    assert lote_chico["factor_limitante"] == "solicitudes"

    lote_medio = s1.estimate_cdse_quota_consumption(150.0)
    assert lote_medio["solicitudes_process_api"] == 4
    assert lote_medio["max_eventos_lote_mes_por_solicitudes"] == 2500
    assert lote_medio["factor_limitante"] == "solicitudes"


def test_oauth2_reusa_token_degrada_en_429_y_sin_credenciales_ni_secretos_en_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    s1.clear_cdse_token_cache()
    secret_id = "cdse-test-client-id-xyz"
    secret_pw = "cdse-super-secret-xyz-999"

    # 1. Sin credenciales -> degrada limpiamente a "sin dato Sentinel-1"
    monkeypatch.delenv("CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("CDSE_CLIENT_SECRET", raising=False)
    tok, err = s1.get_cdse_access_token()
    assert tok is None
    assert err is not None and err.startswith(s1.SIN_DATO_SENTINEL1)

    # 2. Con credenciales: reúso en memoria mientras esté vigente
    monkeypatch.setenv("CDSE_CLIENT_ID", secret_id)
    monkeypatch.setenv("CDSE_CLIENT_SECRET", secret_pw)

    calls = {"n": 0}
    fake_now = {"t": 1000.0}

    class _FakeResp:
        def __init__(self, data: bytes):
            self._data = data

        def read(self) -> bytes:
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=20):
        calls["n"] += 1
        return _FakeResp(json.dumps({"access_token": "tok-abc-secret", "expires_in": 600}).encode("utf-8"))

    monkeypatch.setattr(s1.urllib.request, "urlopen", fake_urlopen)

    t1, e1 = s1.get_cdse_access_token(now_fn=lambda: fake_now["t"])
    t2, e2 = s1.get_cdse_access_token(now_fn=lambda: fake_now["t"] + 120.0)
    assert e1 is None and e2 is None
    assert t1 == "tok-abc-secret" and t2 == "tok-abc-secret"
    assert calls["n"] == 1  # Token reutilizado sin pedir otro

    # Al vencer el token, solicita uno nuevo
    t3, e3 = s1.get_cdse_access_token(now_fn=lambda: fake_now["t"] + 590.0)
    assert e3 is None and t3 == "tok-abc-secret"
    assert calls["n"] == 2

    # 3. HTTP 429 -> degrada sin filtrar secretos en logs
    s1.clear_cdse_token_cache()

    def fake_urlopen_429(req, timeout=20):
        raise urllib.error.HTTPError(
            s1.CDSE_TOKEN_URL,
            429,
            "Too Many Requests",
            {"Retry-After": "30"},
            io.BytesIO(b""),
        )

    monkeypatch.setattr(s1.urllib.request, "urlopen", fake_urlopen_429)
    with caplog.at_level(logging.WARNING):
        t429, err429 = s1.get_cdse_access_token()
    assert t429 is None
    assert err429 is not None and "429" in err429 and s1.SIN_DATO_SENTINEL1 in err429
    assert secret_id not in caplog.text
    assert secret_pw not in caplog.text
    assert "tok-abc-secret" not in caplog.text


def test_eleccion_pasada_48h_ascendente_o_descendente_y_regla_agua_sintetica():
    passes = [
        {"id": "S1A_IW_GRDH_1", "datetime": "2024-01-10T09:30:00Z", "orbit_state": "descending", "polarizations": ["VV", "VH"]},
        {"id": "S1A_IW_GRDH_2", "datetime": "2024-01-22T09:30:00Z", "orbit_state": "descending", "polarizations": ["VV", "VH"]},
        {"id": "S1A_IW_GRDH_3", "datetime": "2024-01-30T23:10:00Z", "orbit_state": "ascending", "polarizations": ["VV", "VH"]},
        {"id": "S1A_IW_GRDH_POST", "datetime": "2024-02-06T09:35:00Z", "orbit_state": "descending", "polarizations": ["VV", "VH"]},
    ]
    chosen = s1.select_closest_pass_48h(passes, "2024-02-04T12:00:00Z")
    assert chosen is not None
    assert chosen["id"] == "S1A_IW_GRDH_POST"
    assert chosen["posicion"] == "post_lluvia"
    assert chosen["orbit_state"] == "descending"

    # Si una ascendente está más cerca en +48 h, también se elige sin distinguir sentido de órbita
    chosen_asc = s1.select_closest_pass_48h(passes, "2024-01-30T12:00:00Z")
    assert chosen_asc is not None
    assert chosen_asc["id"] == "S1A_IW_GRDH_3"
    assert chosen_asc["orbit_state"] == "ascending"

    dry = s1.select_dry_baseline_passes(passes, "2024-02-04T12:00:00Z", n_scenes=3)
    assert len(dry) == 3

    # Grilla sintética 12x12 a 10 m:
    # - Bloque [1:5, 1:5] (16 px = 1600 m² >= 900 m²): bajo efímero (seco -10 dB -> post -18 dB, pendiente 0.5 %) -> AGUA
    # - Bloque [7:11, 1:5]: médano seco siempre oscuro (-17 dB -> -17 dB, delta 0 dB) -> NO agua
    # - Bloque [7:11, 7:11]: caída dB fuerte pero pendiente 12 % (> 5 %) -> descartado
    vv_dry = np.full((12, 12), -10.0, dtype=float)
    vv_dry[7:11, 1:5] = -17.0
    vv_post = np.full((12, 12), -10.0, dtype=float)
    vv_post[1:5, 1:5] = -18.0
    vv_post[7:11, 1:5] = -17.0
    vv_post[7:11, 7:11] = -18.5
    slope = np.full((12, 12), 0.5, dtype=float)
    slope[7:11, 7:11] = 12.0

    det = s1.detect_sentinel1_water_mask(vv_post, vv_dry_median_db=vv_dry, slope_pct=slope, pixel_size_m=10.0)
    assert det["water_detected"] is True
    assert det["water_mask"][2, 2]
    assert not det["water_mask"][8, 2]
    assert not det["water_mask"][8, 8]


def test_evaluacion_completa_trazabilidad_f_agua_y_comparacion_jrc():
    # Sin credenciales y sin loader: degrada a sin dato Sentinel-1 y Spec 036 nunca devuelve "baja" cerrada
    eval_sin_cred = s1.evaluate_sentinel1_for_events(
        bbox_wgs84=(-65.88, -34.79, -65.82, -34.73),
        area_ha=120.0,
        rain_events=[{"fecha": "2024-02-04", "precipitacion_mm": 68.0}],
        rem_station={"id": 42, "nombre": "Villa Mercedes"},
        passes_loader=lambda bbox, t0, t1: (
            [{"id": "S1A_IW_GRDH_POST", "datetime": "2024-02-06T09:35:00Z", "orbit_state": "descending", "polarizations": ["VV", "VH"]}],
            {"endpoint": s1.CDSE_STAC_SEARCH_URL, "payload": {"collections": ["sentinel-1-grd"], "bbox": list(bbox), "datetime": f"{t0}/{t1}"}, "status": "ok"},
        ),
        scene_grid_loader=None,
    )
    assert eval_sin_cred["sentinel1_water_detected"] is None
    assert eval_sin_cred["rem_atribucion"] == REM_ATTRIBUTION
    assert len(eval_sin_cred["stac_consultas"]) == 1

    prob_sin_s1 = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=eval_sin_cred["sentinel1_water_detected"],
        sentinel1_note=eval_sin_cred["nota"],
        soil_group="A",
        water_table_depth_m=8.0,
        runoff_supply_m3=10.0,
        depression_volume_m3=10_000.0,
    )
    assert prob_sin_s1["es_banda"] is True
    assert prob_sin_s1["clase"] != "baja"
    assert s1.SIN_DATO_SENTINEL1 in prob_sin_s1["senales"]["F_agua"]["nota"]

    # Comparación JRC antes vs después (verdad persistente = solo JRC; S1 solo como entrada)
    mask = np.ones((10, 10), dtype=bool)
    pred = np.zeros((10, 10), dtype=bool)
    pred[1:3, 1:3] = True  # laguna real (4 px)
    pred[6:9, 6:9] = True  # hondonada seca sin agua en ninguna fuente (9 px)
    jrc = np.zeros((10, 10), dtype=float)
    jrc[1:3, 1:3] = 30.0  # solo la laguna tiene JRC >= 10 %

    # Caso A: S1 detecta agua en la laguna y no en la hondonada seca -> bajan falsas alarmas sin perder recall
    s1_mask = np.zeros((10, 10), dtype=bool)
    s1_mask[1:3, 1:3] = True
    ev_a = np.zeros((10, 10), dtype=bool)
    ev_a[1:3, 1:3] = True
    ev_a[4:6, 4:6] = True  # bajo efímero visto en evento A
    ev_b = np.zeros((10, 10), dtype=bool)
    ev_b[4:6, 4:6] = True  # bajo efímero visto también en evento B (verdad cruzada no usada en pred)
    pred_con_efimero = pred.copy()
    pred_con_efimero[4:6, 4:6] = True

    comp = evaluate_jrc_with_sentinel1_comparison(
        predicted_bajos=pred_con_efimero,
        jrc_occurrence_grid=jrc,
        mascara_lote=mask,
        pixel_size_m=30.0,
        sentinel1_water_mask=s1_mask,
        sentinel1_event_masks=[ev_a, ev_b],
        n_eventos_con_pasada_48h=2,
        stac_consultas=eval_sin_cred["stac_consultas"],
        rem_estacion={"id": 42, "nombre": "Villa Mercedes"},
        rem_atribucion=REM_ATTRIBUTION,
    )
    assert comp["n_eventos_con_pasada_48h"] == 2
    assert comp["antes"]["recall"] == 1.0
    assert comp["antes"]["falsas_alarmas"] == 13  # 9 seca + 4 efímero no persistente en JRC
    assert comp["despues"]["verdad"] == "solo_jrc"
    assert comp["despues"]["recall"] == 1.0  # No pierde recall contra verdad JRC
    assert comp["despues"]["falsas_alarmas"] == 0
    assert comp["despues"]["precision"] > comp["antes"]["precision"]
    assert comp["despues"]["iou"] > comp["antes"]["iou"]
    assert comp["validacion_cruzada_efimera"]["status"] == "ok"
    assert comp["validacion_cruzada_efimera"]["n_eventos_A"] == 1
    assert comp["validacion_cruzada_efimera"]["n_eventos_B"] == 1
    assert comp["validacion_cruzada_efimera"]["aciertos"] == 4

    # Test obligatorio: predicción que marca un bajo seco sin agua en ninguna fuente -> falsas alarmas "después" > 0
    s1_vacio = np.zeros((10, 10), dtype=bool)
    comp_seco = evaluate_jrc_with_sentinel1_comparison(
        predicted_bajos=pred,
        predicted_despues=pred,  # marca la hondonada seca [6:9, 6:9] sin agua en JRC ni S1
        jrc_occurrence_grid=jrc,
        mascara_lote=mask,
        pixel_size_m=30.0,
        sentinel1_water_mask=s1_vacio,
        n_eventos_con_pasada_48h=1,
    )
    assert comp_seco["despues"]["falsas_alarmas"] == 9
    assert comp_seco["despues"]["falsas_alarmas"] > 0


def test_process_api_dimensiones_10m_desde_bbox_y_tabla_d012():
    # Ventana ~5 km x 5 km en San Luis -> ~500x500 px a 10 m (no 256x256 fijo)
    bbox_5km = (-65.5, -33.8, -65.446, -33.755)
    w, h = s1.compute_process_api_dimensions(bbox_5km)
    assert 450 <= w <= 550
    assert 450 <= h <= 550
    assert (w, h) != (256, 256)

    # Tope declarado para bboxes enormes
    w_big, h_big = s1.compute_process_api_dimensions((-66.0, -34.0, -65.0, -33.0))
    assert max(w_big, h_big) == s1.CDSE_PROCESS_MAX_DIM_PX

    quota = s1.estimate_cdse_quota_consumption(2500.0, bbox_wgs84=bbox_5km)
    assert quota["width_px"] == w
    assert quota["height_px"] == h
    assert quota["tope_dim_px"] == s1.CDSE_PROCESS_MAX_DIM_PX

    md = format_jrc_markdown_table(
        [
            {
                "lote": "ventana_centroide",
                "zona": "llanura_medanosa",
                "umbral_d005_m": 0.79,
                "modo": "preserve",
                "status": "ok",
                "sentinel1_estado": s1.SIN_DATO_SENTINEL1,
                "celdas_evaluadas": 1000,
                "aciertos": 10,
                "aciertos_ha": 0.9,
                "falsas_alarmas": 853,
                "falsas_alarmas_ha": 76.8,
                "omisiones": 1,
                "omisiones_ha": 0.09,
                "iou": 0.01,
                "precision": 0.012,
                "recall": 0.943,
            }
        ],
        sentinel1_note=s1.SIN_DATO_SENTINEL1,
    )
    assert "Umbral D-012 (m)" in md
    assert "Umbral D-005" not in md
    assert s1.SIN_DATO_SENTINEL1 in md
    assert "Aciertos antes (ha)" in md
