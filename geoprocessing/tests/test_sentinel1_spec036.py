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
    evaluate_jrc_on_window,
    evaluate_jrc_with_sentinel1_comparison,
    format_jrc_markdown_table,
    format_sentinel1_validation_details,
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
    assert lote_chico["cuota_mensual_solicitudes"] == int(supuestos.SUPUESTO_CDSE_CUPO_MENSUAL_SOLICITUDES.valor)
    assert lote_chico["factor_limitante"] == "solicitudes"

    lote_medio = s1.estimate_cdse_quota_consumption(150.0)
    assert lote_medio["solicitudes_process_api"] == 4
    assert lote_medio["max_eventos_lote_mes_por_solicitudes"] == int(supuestos.SUPUESTO_CDSE_CUPO_MENSUAL_SOLICITUDES.valor) // 4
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


def test_evaluacion_completa_trazabilidad_f_agua_y_comparacion_jrc(monkeypatch: pytest.MonkeyPatch):
    # Sin credenciales y sin loader: degrada a sin dato Sentinel-1 y Spec 036 nunca devuelve "baja" cerrada
    s1.clear_cdse_token_cache()
    monkeypatch.delenv("CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("CDSE_CLIENT_SECRET", raising=False)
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


def test_cupo_cdse_configurable_y_evaluacion_ventana_jrc_s1_offline(monkeypatch, tmp_path: Path):
    import json

    import rasterio
    from rasterio.transform import from_origin

    # Cupo configurable (por defecto 30.000 según supuesto y sobrescribible por env)
    q_default = s1.estimate_cdse_quota_consumption(2500.0)
    assert q_default["cuota_mensual_solicitudes"] == 30000
    assert q_default["cuota_mensual_pu"] == 30000.0

    monkeypatch.setenv("CDSE_CUPO_SOLICITUDES_MES", "45000")
    monkeypatch.setenv("CDSE_CUPO_PU_MES", "50000")
    q_env = s1.estimate_cdse_quota_consumption(2500.0)
    assert q_env["cuota_mensual_solicitudes"] == 45000
    assert q_env["cuota_mensual_pu"] == 50000.0

    # GeoTIFFs sintéticos (Copernicus + JRC) en WGS84 sobre llanura medanosa
    cop_tif = tmp_path / "cop.tif"
    jrc_tif = tmp_path / "jrc.tif"
    gj_path = tmp_path / "ventana.geojson"
    # Polígono ~1.5 km x 1.5 km
    gj_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"name": "Ventana Sintética S1", "zona": "llanura_medanosa"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[
                                [-65.52, -33.82],
                                [-65.50, -33.82],
                                [-65.50, -33.80],
                                [-65.52, -33.80],
                                [-65.52, -33.82],
                            ]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    transform = from_origin(-65.54, -33.78, 0.0003, 0.0003)
    dem_arr = np.full((200, 200), 400.0, dtype=np.float32)
    # Depresión profunda >= 1.5 m en el centro (simula bajo topográfico)
    dem_arr[90:110, 90:110] = 398.0
    jrc_arr = np.zeros((200, 200), dtype=np.float32)
    jrc_arr[90:100, 90:100] = 30.0  # mitad del bajo tiene agua persistente JRC

    for path_tif, arr in ((cop_tif, dem_arr), (jrc_tif, jrc_arr)):
        with rasterio.open(
            path_tif,
            "w",
            driver="GTiff",
            height=200,
            width=200,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=transform,
        ) as dst:
            dst.write(arr, 1)

    # Caso 1: 0 eventos con pasada +48 h -> "sin dato Sentinel-1 (0 eventos con pasada +48 h)", nunca "ok"
    res_0 = evaluate_jrc_on_window(
        gj_path,
        work_dir=tmp_path / "run0",
        copernicus_tif=cop_tif,
        jrc_tif=jrc_tif,
        evaluate_sentinel1=True,
        rain_events=[{"anio": 2024, "fecha": "2024-02-04", "precipitacion_mm": 68.0}],
        rem_station={"id": 42, "nombre": "Villa Mercedes", "distancia_km": 12.3},
        passes_loader=lambda bbox, s, e: ([], {"endpoint": s1.CDSE_STAC_SEARCH_URL, "payload": {"bbox": list(bbox)}, "status": "ok"}),
    )
    assert res_0["sentinel1_estado"] == f"{s1.SIN_DATO_SENTINEL1} (0 eventos con pasada +48 h)"
    md_0 = format_jrc_markdown_table([res_0], sentinel1_note=s1.SIN_DATO_SENTINEL1)
    assert "0 eventos con pasada +48 h" in md_0
    assert "Falsas alarmas después" not in md_0

    # Caso 2: 2 eventos REM con pasada +48 h y N=3 base seca -> métricas antes/después, CV efímera y detalle completo
    def _mock_passes(bbox, start_iso, end_iso):
        # Devuelve 1 escena post-lluvia (+12 h del fin de búsqueda - 36 h) y 3 previas secas
        if "2024-02" in end_iso:
            passes = [
                {"id": "S1A_IW_GRDH_DRY1", "datetime": "2024-01-10T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_DRY2", "datetime": "2024-01-22T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_DRY3", "datetime": "2024-02-01T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_POST1", "datetime": "2024-02-05T09:00:00Z", "polarizations": ["VV", "VH"]},
            ]
        else:
            passes = [
                {"id": "S1A_IW_GRDH_DRY4", "datetime": "2025-01-10T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_DRY5", "datetime": "2025-01-22T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_DRY6", "datetime": "2025-02-01T09:00:00Z", "polarizations": ["VV", "VH"]},
                {"id": "S1A_IW_GRDH_POST2", "datetime": "2025-02-05T09:00:00Z", "polarizations": ["VV", "VH"]},
            ]
        return passes, {"endpoint": s1.CDSE_STAC_SEARCH_URL, "payload": {"datetime": f"{start_iso}/{end_iso}"}, "status": "ok"}

    def _mock_grid_loader(pass_info):
        # Construir grilla compatible con la grilla UTM preparada
        with rasterio.open(tmp_path / "run2" / "copernicus_utm.tif") as src:
            shape = (src.height, src.width)
        valid = np.ones(shape, dtype=bool)
        if "DRY" in pass_info["id"]:
            return np.full(shape, -10.0, dtype=float), valid, None
        vv = np.full(shape, -10.0, dtype=float)
        # Agua post-lluvia en el centro del tile (donde está la depresión)
        h, w = shape
        vv[h // 2 - 12 : h // 2 + 12, w // 2 - 12 : w // 2 + 12] = -20.0
        return vv, valid, None

    res_2 = evaluate_jrc_on_window(
        gj_path,
        work_dir=tmp_path / "run2",
        copernicus_tif=cop_tif,
        jrc_tif=jrc_tif,
        evaluate_sentinel1=True,
        rain_events=[
            {"anio": 2024, "fecha": "2024-02-04", "precipitacion_mm": 68.0},
            {"anio": 2025, "fecha": "2025-02-04", "precipitacion_mm": 72.0},
        ],
        rem_station={"id": 42, "nombre": "Villa Mercedes", "distancia_km": 12.3},
        passes_loader=_mock_passes,
        scene_grid_loader=_mock_grid_loader,
    )
    assert res_2["sentinel1_estado"].startswith("ok (2/2")
    det = res_2["sentinel1_detalle"]
    assert det["solicitudes_consumidas"] == 8  # 2 eventos * (1 post + 3 base seca)
    assert det["validacion_cruzada_efimera"]["n_eventos_A"] == 1
    assert det["validacion_cruzada_efimera"]["n_eventos_B"] == 1
    assert det["despues"]["verdad"] == "solo_jrc"

    md_2 = format_jrc_markdown_table([res_2], sentinel1_note=s1.SIN_DATO_SENTINEL1)
    assert "Falsas alarmas después (ha)" in md_2
    detalle_txt = format_sentinel1_validation_details([res_2])
    assert "Estación REM #42" in detalle_txt
    assert "Validación cruzada efímera" in detalle_txt
    assert "mide consistencia entre eventos, no exactitud" in detalle_txt
    assert "Consultas STAC CDSE" in detalle_txt


def test_rem_series_locales_30mm_desglose_tres_categorias_y_png(tmp_path: Path):
    from geoprocessing.rainfall.rem_sanluis import parse_rem_csv
    from scripts.validar_bajos_jrc import _load_rem_events_2019_2026

    # Verificar regla D-011 sobre CSV con temperaturas (0.00 con temp vacía -> None)
    d011_csv = tmp_path / "rem_99_diaria_2019-2026.csv"
    d011_csv.write_text(
        "fecha,precip_mm,temp_max_c,temp_min_c\n"
        "2024-02-01,0.0,28.0,14.0\n"
        "2024-02-02,0.0,,\n"
        "2024-02-03,42.5,25.0,15.0\n",
        encoding="utf-8",
    )
    recs_d011 = parse_rem_csv(d011_csv.read_bytes())
    assert recs_d011[0]["precipitation_mm"] == 0.0
    assert recs_d011[1]["precipitation_mm"] is None  # cero falso D-011
    assert recs_d011[2]["precipitation_mm"] == 42.5

    # Estaciones #13 (Justo Daract) y #5 (Batavia) existen localmente en data/rem_sanluis sin red y con temperaturas
    st13, ev13, err13 = _load_rem_events_2019_2026(-65.18, -33.86)
    assert err13 is None
    assert int(st13["id"]) == 13
    assert len(ev13) >= 20
    assert all(e["precipitacion_mm"] >= 30.0 and 2019 <= e["anio"] <= 2026 for e in ev13)

    st5, ev5, err5 = _load_rem_events_2019_2026(-65.68, -34.78)
    assert err5 is None
    assert int(st5["id"]) == 5
    assert len(ev5) >= 15

    # Sin archivo en el repo -> motivo explícito, nunca silencio
    _, ev_miss, err_miss = _load_rem_events_2019_2026(-65.18, -33.86, rem_dir=tmp_path)
    assert ev_miss == []
    assert err_miss == "sin serie REM #13 en el repo"

    # Desglose en 3 categorías + PNG + advertencia por distancia > 30 km
    mask = np.ones((10, 10), dtype=bool)
    pred = np.zeros((10, 10), dtype=bool)
    pred[1:3, 1:3] = True  # laguna JRC (4 px)
    pred[4:6, 4:6] = True  # FP 1: S1 valid + no water -> descartada con evidencia (4 px)
    pred[7:9, 1:3] = True  # FP 2: S1 no valid -> sigue sin evidencia (4 px, NO mejora)
    pred[7:9, 7:9] = True  # FP 3: S1 valid + water -> sigue con agua S1 (4 px)

    jrc = np.zeros((10, 10), dtype=float)
    jrc[1:3, 1:3] = 30.0

    s1_valid = np.ones((10, 10), dtype=bool)
    s1_valid[7:9, 1:3] = False  # sin pasada válida en FP 2

    s1_water = np.zeros((10, 10), dtype=bool)
    s1_water[1:3, 1:3] = True
    s1_water[7:9, 7:9] = True

    png_out = tmp_path / "desglose.png"
    comp = evaluate_jrc_with_sentinel1_comparison(
        predicted_bajos=pred,
        jrc_occurrence_grid=jrc,
        mascara_lote=mask,
        pixel_size_m=30.0,
        sentinel1_water_mask=s1_water,
        sentinel1_valid_mask=s1_valid,
        n_eventos_con_pasada_48h=2,
        rem_estacion={"id": 13, "name": "Justo Daract", "distance_km": 42.5},
        output_png_path=png_out,
    )
    desg = comp["desglose_falsas_alarmas"]
    assert desg["celdas_descartadas_con_evidencia"] == 4
    assert desg["celdas_siguen_sin_evidencia"] == 4
    assert desg["celdas_siguen_con_agua_s1"] == 4
    # Las celdas sin evidencia NO se descartan: quedan FP 2 + FP 3 = 8 celdas
    assert comp["despues"]["falsas_alarmas"] == 8
    assert png_out.exists()
    assert png_out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    detalle = format_sentinel1_validation_details([
        {
            "lote": "ventana_prueba",
            "sentinel1_estado": "ok (2/2 eventos +48 h)",
            "sentinel1_detalle": {
                **comp,
                "n_eventos_consultados": 2,
                "n_eventos_con_pasada_post_48h": 2,
                "solicitudes_consumidas": 8,
                "pu_consumidos": 0.04,
                "consumo_cuota": {"cuota_mensual_solicitudes": 30000, "cuota_mensual_pu": 30000.0},
            },
        }
    ])
    assert "Advertencia: supera tope calibrable de 30 km" in detalle
    assert "no cuentan como mejora" in detalle


def test_regla_tres_clases_laguna_permanente_arena_seca_y_bajo_efimero(tmp_path: Path):
    shape = (12, 12)
    valid = np.ones(shape, dtype=bool)
    slope = np.full(shape, 1.0, dtype=float)

    # 1. Laguna permanente: mediana seca -21 dB, post -20 dB (sin caída Δ <= -3 dB) -> detectada como agua_permanente
    dry_perm = np.full(shape, -10.0, dtype=float)
    post_perm = np.full(shape, -10.0, dtype=float)
    dry_perm[2:6, 2:6] = -21.0
    post_perm[2:6, 2:6] = -20.0
    det_perm = s1.detect_sentinel1_water_mask(
        post_perm, vv_dry_median_db=dry_perm, slope_pct=slope, valid_mask=valid, pixel_size_m=10.0
    )
    assert det_perm["water_detected"] is True
    assert np.count_nonzero(det_perm["agua_permanente_mask"][2:6, 2:6]) >= 9
    assert det_perm["agua_permanente_ha"] > 0

    # 2. Arena seca oscura: mediana seca -16 dB (por encima de -18 dB), post -16 dB (sin caída) -> NO es agua
    dry_sand = np.full(shape, -10.0, dtype=float)
    post_sand = np.full(shape, -10.0, dtype=float)
    dry_sand[2:6, 2:6] = -16.0
    post_sand[2:6, 2:6] = -16.0
    det_sand = s1.detect_sentinel1_water_mask(
        post_sand, vv_dry_median_db=dry_sand, slope_pct=slope, valid_mask=valid, pixel_size_m=10.0
    )
    assert det_sand["water_detected"] is False
    assert np.count_nonzero(det_sand["seco_oscuro_mask"][2:6, 2:6]) >= 9

    # 3. Bajo efímero: mediana seca -10 dB, post -19 dB (Δ = -9 <= -3 dB) -> detectado como agua_efimera
    dry_efi = np.full(shape, -10.0, dtype=float)
    post_efi = np.full(shape, -10.0, dtype=float)
    post_efi[2:6, 2:6] = -19.0
    det_efi = s1.detect_sentinel1_water_mask(
        post_efi, vv_dry_median_db=dry_efi, slope_pct=slope, valid_mask=valid, pixel_size_m=10.0
    )
    assert det_efi["water_detected"] is True
    assert np.count_nonzero(det_efi["agua_efimera_mask"][2:6, 2:6]) >= 9

    # 4. Recall por ocurrencia JRC (alta >= 50 % vs baja 10-50 %) + histograma VV PNG
    jrc = np.zeros(shape, dtype=float)
    jrc[2:4, 2:4] = 80.0  # alta ocurrencia (4 px)
    jrc[6:8, 2:4] = 20.0  # baja ocurrencia (4 px)
    pred = np.zeros(shape, dtype=bool)
    pred[2:4, 2:4] = True
    pred[6:8, 2:4] = True
    pred[6:8, 6:8] = True  # falsa alarma
    s1_w = np.zeros(shape, dtype=bool)
    s1_w[2:4, 2:4] = True  # laguna permanente detectada
    vv_dry_grid = np.full(shape, -12.0, dtype=float)
    vv_dry_grid[2:4, 2:4] = -21.0
    vv_dry_grid[6:8, 2:4] = -21.0
    vv_dry_grid[6:8, 6:8] = -13.0

    hist_png = tmp_path / "hist_vv.png"
    comp = evaluate_jrc_with_sentinel1_comparison(
        predicted_bajos=pred,
        jrc_occurrence_grid=jrc,
        mascara_lote=valid,
        pixel_size_m=30.0,
        sentinel1_water_mask=s1_w,
        sentinel1_efimera_mask=np.zeros(shape, dtype=bool),
        sentinel1_permanente_mask=s1_w,
        sentinel1_seco_oscuro_mask=np.zeros(shape, dtype=bool),
        vv_dry_median_db=vv_dry_grid,
        n_eventos_con_pasada_48h=2,
        output_hist_png_path=hist_png,
    )
    rec = comp["recall_por_ocurrencia_jrc"]
    assert rec["alta_ocurrencia"]["recall_antes"] == 1.0
    assert rec["alta_ocurrencia"]["recall_despues"] == 1.0
    assert rec["baja_ocurrencia"]["recall_antes"] == 1.0
    assert rec["baja_ocurrencia"]["recall_despues"] == 0.0
    assert comp["histograma_vv_seco"]["lagunas_jrc"]["mediana_db"] == -21.0
    assert comp["histograma_vv_seco"]["falsas_alarmas"]["mediana_db"] == -13.0
    assert hist_png.exists() and hist_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_sentinel1_como_evidencia_f_agua_brier_y_calibracion(monkeypatch):
    from geoprocessing.hydrology.anegamiento import compute_ponding_probability, evaluate_water_signal

    # D-014: F_agua y probabilidad de anegamiento son IDÉNTICAS con y sin capa informativa Sentinel-1
    f_sin_s1 = evaluate_water_signal(jrc_occurrence_pct=20.0, sentinel1_water_detected=None)
    p_sin_s1 = compute_ponding_probability(jrc_occurrence_pct=20.0, sentinel1_water_detected=None, soil_group="A")
    assert f_sin_s1["score_min"] == 0.8
    assert p_sin_s1["es_banda"] is True

    # Capa informativa detrás de S1_CAPA_INFORMATIVA (apagada por defecto)
    monkeypatch.delenv("S1_CAPA_INFORMATIVA", raising=False)
    assert s1.is_s1_informative_layer_enabled() is False
    capa_off = s1.build_sentinel1_informative_layer({"status": "ok", "eventos": []})
    assert capa_off["habilitada"] is False

    monkeypatch.setenv("S1_CAPA_INFORMATIVA", "1")
    assert s1.is_s1_informative_layer_enabled() is True
    capa_on = s1.build_sentinel1_informative_layer({
        "status": "ok",
        "rem_estacion": {"id": 5, "name": "Batavia", "distance_km": 18.4},
        "eventos": [
            {
                "status": "ok",
                "fecha_lluvia": "2024-02-04",
                "precipitacion_mm": 68.0,
                "agua_permanente_ha": 12.5,
                "agua_efimera_ha": 3.2,
                "pasada_elegida": {"datetime": "2024-02-05T09:00:00Z"},
            }
        ],
    })
    assert capa_on["habilitada"] is True
    assert capa_on["titulo"] == "Agua vista por Sentinel-1"
    assert capa_on["fecha_pasada"] == "2024-02-05T09:00:00Z"
    assert capa_on["lluvia_rem"]["estacion"] == "Batavia"
    assert capa_on["lluvia_rem"]["mm"] == 68.0
    assert capa_on["lluvia_rem"]["distancia_km"] == 18.4
    assert capa_on["clases"]["agua_permanente_ha"] == 12.5
    assert capa_on["clases"]["agua_efimera_ha"] == 3.2
    assert capa_on["nota"] == "Observación satelital, no validada en campo; no modifica la probabilidad de anegamiento"
    # La probabilidad del lote no cambia con la capa informativa activa
    p_con_capa = compute_ponding_probability(jrc_occurrence_pct=20.0, sentinel1_water_detected=None, soil_group="A")
    assert p_con_capa["prob_min"] == p_sin_s1["prob_min"]
    assert p_con_capa["prob_max"] == p_sin_s1["prob_max"]

    # 4. Brier score, curva de calibración y caída de prob. media en falsas alarmas sin eliminarlas
    shape = (10, 10)
    mask = np.ones(shape, dtype=bool)
    pred = np.zeros(shape, dtype=bool)
    pred[1:3, 1:3] = True  # laguna JRC
    pred[6:9, 6:9] = True  # falsa alarma (9 px)
    jrc = np.zeros(shape, dtype=float)
    jrc[1:3, 1:3] = 40.0

    s1_w = np.zeros(shape, dtype=bool)
    s1_w[1:3, 1:3] = True
    seco_cnt = np.zeros(shape, dtype=int)
    seco_cnt[6:9, 6:9] = 3  # visto seco_oscuro en 3 lluvias

    comp = evaluate_jrc_with_sentinel1_comparison(
        predicted_bajos=pred,
        jrc_occurrence_grid=jrc,
        mascara_lote=mask,
        pixel_size_m=30.0,
        sentinel1_water_mask=s1_w,
        sentinel1_seco_oscuro_mask=seco_cnt >= 2,
        sentinel1_seco_oscuro_count_grid=seco_cnt,
        n_eventos_con_pasada_48h=3,
    )
    bs = comp["brier_score"]
    assert bs["despues"] < bs["antes"]
    assert bs["falsas_alarmas_prob_media"]["delta"] < 0
    assert bs["falsas_alarmas_prob_media"]["ha_etiquetadas_bajo_seco"] > 0
    assert len(bs["curva_calibracion"]) == 5

    txt = format_sentinel1_validation_details([
        {
            "lote": "centroide",
            "sentinel1_estado": "ok (3/3 eventos +48 h)",
            "sentinel1_detalle": {
                **comp,
                "n_eventos_consultados": 3,
                "n_eventos_con_pasada_post_48h": 3,
                "solicitudes_consumidas": 12,
                "pu_consumidos": 0.06,
                "consumo_cuota": {"cuota_mensual_solicitudes": 30000, "cuota_mensual_pu": 30000.0},
            },
        }
    ])
    assert "Brier antes=" in txt
    assert "Curva de calibración" in txt
    assert "bajo seco según Sentinel-1" in txt
