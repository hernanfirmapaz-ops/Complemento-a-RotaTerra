"""Tests unitarios y de integración para el módulo de Precipitación Diaria Estimada (NASA POWER + Ref SMN)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from geoprocessing.rainfall.daily_national import (
    determine_amc_from_prior_rain,
    find_nearest_smn_station,
    get_field_daily_rainfall_context,
    haversine_distance_km,
)
from services.api.app.main import app
from services.api.app.services import store


def test_haversine_distance():
    # Buenos Aires (-34.60, -58.38) a Córdoba (-31.42, -64.18) ~ 645 km
    d = haversine_distance_km(-58.38, -34.60, -64.18, -31.42)
    assert 600 < d < 700


def test_find_nearest_smn_station():
    # Coordenadas de San Luis capital
    st_sl = find_nearest_smn_station(-66.35, -33.26)
    assert "SAN LUIS" in st_sl["name"] or "REYNOLDS" in st_sl["name"]
    assert st_sl["distance_km"] < 50.0
    assert "Estación SMN más cercana (referencia, sin datos conectados):" in st_sl["reference_label"]

    # Coordenadas de Marcos Juárez, Córdoba
    st_mj = find_nearest_smn_station(-62.15, -32.66)
    assert "MARCOS JUAREZ" in st_mj["name"]
    assert st_mj["distance_km"] < 15.0
    assert "Estación SMN más cercana (referencia, sin datos conectados):" in st_mj["reference_label"]


def test_determine_amc_from_prior_rain():
    assert determine_amc_from_prior_rain(5.0) == "dry"
    assert determine_amc_from_prior_rain(14.9) == "dry"
    assert determine_amc_from_prior_rain(15.0) == "medium"
    assert determine_amc_from_prior_rain(38.0) == "medium"
    assert determine_amc_from_prior_rain(38.1) == "wet"
    assert determine_amc_from_prior_rain(120.0) == "wet"


def _mock_nasa_power_rows() -> list[dict]:
    return [
        {"date": "2024-02-01", "year": 2024, "month": 2, "precip_mm": 0.0, "tmin_c": 16.0, "tmax_c": 30.0, "tmean_c": 23.0},
        {"date": "2024-02-02", "year": 2024, "month": 2, "precip_mm": 12.5, "tmin_c": 17.0, "tmax_c": 28.0, "tmean_c": 22.5},
        {"date": "2024-02-03", "year": 2024, "month": 2, "precip_mm": 28.0, "tmin_c": 16.5, "tmax_c": 26.0, "tmean_c": 21.25},
        {"date": "2024-02-04", "year": 2024, "month": 2, "precip_mm": 0.0, "tmin_c": 15.0, "tmax_c": 29.0, "tmean_c": 22.0},
    ]


def test_get_field_daily_rainfall_context(monkeypatch: pytest.MonkeyPatch):
    from geoprocessing.satellite import nasa_power_imerg

    monkeypatch.setattr(
        nasa_power_imerg,
        "fetch_nasa_power_daily_series",
        lambda *_args, **_kwargs: (_mock_nasa_power_rows(), "NASA POWER mock", None),
    )
    # Coordenadas de prueba en zona agrícola
    ctx = get_field_daily_rainfall_context(-65.98, -33.25, limit_rainy_days=10)
    assert ctx["status"] in ("available", "unavailable")
    assert "nearest_smn_station" in ctx
    assert ctx["nearest_smn_station"]["name"] != ""
    assert "Estación SMN más cercana (referencia, sin datos conectados):" in ctx["nearest_smn_station"]["reference_label"]

    if ctx["status"] == "available":
        assert ctx["selected_day"] is not None
        assert "precipitation_mm" in ctx["selected_day"]
        assert "antecedent_moisture_amc" in ctx["selected_day"]
        assert ctx["selected_day"]["quality_flag"] == "modelo_reanalisis_regional"
        assert "NASA POWER" in ctx["selected_day"]["source"]
        assert "SAOCOM" not in ctx["selected_day"].get("satellite_provider", "")
        assert "observed_official_daily" != ctx["selected_day"]["quality_flag"]
        assert "Lluvia regional estimada" in ctx["limitation_note"]


def test_rain_source_and_quality_provenance(monkeypatch: pytest.MonkeyPatch):
    """Verifica que la fuente y calidad de la serie coinciden exactamente con el proveedor real (NASA POWER)."""
    from geoprocessing.satellite import nasa_power_imerg

    monkeypatch.setattr(
        nasa_power_imerg,
        "fetch_nasa_power_daily_series",
        lambda *_args, **_kwargs: (_mock_nasa_power_rows(), "NASA POWER mock", None),
    )
    ctx = get_field_daily_rainfall_context(-60.58, -33.91, limit_rainy_days=5)
    assert ctx["status"] in ("available", "unavailable")
    if ctx["status"] == "available":
        assert "NASA POWER" in ctx["source_label"]
        for day in ctx["recent_rainy_days"]:
            assert day["quality_flag"] == "modelo_reanalisis_regional"
            assert day["quality_flag"] != "observed_official_daily"
            assert "NASA POWER" in day["source"]
            assert "SAOCOM" not in day.get("satellite_provider", "")
            assert "SAOCOM" not in day["source"]


def test_api_daily_rainfall_endpoints(monkeypatch: pytest.MonkeyPatch):
    from geoprocessing.rainfall import rem_sanluis
    from geoprocessing.satellite import nasa_power_imerg

    monkeypatch.setattr(
        nasa_power_imerg,
        "fetch_nasa_power_daily_series",
        lambda *_args, **_kwargs: (_mock_nasa_power_rows(), "NASA POWER mock", None),
    )
    monkeypatch.setattr(rem_sanluis, "fetch_rem_daily_series", lambda *_args, **_kwargs: [])
    fields = [f for f in store.list_fields() if (store.DATA_DIR / f["id"] / "hydrology.json").exists()]
    if not fields:
        pytest.skip("No hay lotes con hidrología procesada para probar la API.")

    f_id = fields[0]["id"]
    client = TestClient(app)

    # 1. GET daily rainfall context
    r_get = client.get(f"/api/v1/fields/{f_id}/hydrology/daily-rainfall")
    assert r_get.status_code == 200
    data = r_get.json()
    assert "nearest_smn_station" in data
    assert "name" in data["nearest_smn_station"]
    assert "distance_km" in data["nearest_smn_station"]
    assert "reference_label" in data["nearest_smn_station"]

    # 2. POST simulate daily rain
    if data.get("selected_day"):
        day_date = data["selected_day"]["date"]
        payload = {
            "date": day_date,
            "soil_group": "B",
            "cover_code": "soja_maiz_sd_buena",
            "cover_percent": 60.0,
            "compaction_high": False,
        }
        r_post = client.post(f"/api/v1/fields/{f_id}/hydrology/daily-rainfall/simulate", json=payload)
        assert r_post.status_code == 200
        res = r_post.json()
        assert "event" in res
        assert "runoff_run" in res
        assert res["runoff_run"]["is_active"] is True
        assert res["event"]["source_type"] == "NASA_POWER"
        assert res["event"]["total_mm"] >= 0.0
        assert res["event"]["source_metadata"]["quality_flag"] == "modelo_reanalisis_regional"
        assert "SAOCOM" not in json.dumps(res)
        assert "observed_official_daily" not in json.dumps(res)
