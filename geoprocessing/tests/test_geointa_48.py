"""Tests offline para #48 (GeoINTA vía cliente Rotaterra, contexto 1:500.000 en San Luis)."""

from __future__ import annotations

import httpx

from geoprocessing.soils.geointa import (
    GEOINTA_SAN_LUIS_CONTEXT_NOTE,
    GEOINTA_VARIABLES,
    fetch_geointa_context_for_field,
)

# Fixture ficticio (nunca datos de lotes reales)
FIXTURE_POLIGONO_FICTICIO = {
    "type": "Polygon",
    "coordinates": [[[-65.0, -33.0], [-64.99, -33.0], [-64.99, -32.99], [-65.0, -32.99], [-65.0, -33.0]]],
}


def test_geointa_sin_configurar_no_inventa(monkeypatch):
    monkeypatch.delenv("ROTATERRA_API_URL", raising=False)
    monkeypatch.delenv("ROTATERRA_API_KEY", raising=False)

    res = fetch_geointa_context_for_field(FIXTURE_POLIGONO_FICTICIO, lote_id="fixture-48-01")
    assert res["status"] == "no_configurada"
    assert res["contexto_regional_only"] is True
    assert res["variables"] == {}
    assert len(res["observaciones"]) == len(GEOINTA_VARIABLES)
    assert all(o["calidad"] == "descartada" and o["valor"] is None for o in res["observaciones"])
    assert all("fuente Rotaterra no configurada" in o["nota"] for o in res["observaciones"])


def test_geointa_devuelve_contexto_atlas_500k_fixture(monkeypatch):
    monkeypatch.setenv("ROTATERRA_API_URL", "https://rotaterra.fixture.invalid")
    monkeypatch.setenv("ROTATERRA_API_KEY", "fixture-key")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/consulta"
        return httpx.Response(
            200,
            json={
                "fuente_usada": "GeoINTA Atlas 1:500.000 (fixture)",
                "intentos": [{"fuente": "GeoINTA", "ok": True}],
                "observaciones": [
                    {
                        "lote_id": "fixture-48-02",
                        "fecha": "2026-01-15",
                        "variable": "suelo_indice_productividad",
                        "valor": 52.0,
                        "unidad": "indice",
                        "fuente": "GeoINTA Atlas 1:500.000",
                        "resolucion_m": 5000,
                        "calidad": "dudosa",
                        "nota": "fixture ficticio",
                    },
                    {
                        "lote_id": "fixture-48-02",
                        "fecha": "2026-01-15",
                        "variable": "suelo_textura_arena",
                        "valor": 72.0,
                        "unidad": "%",
                        "fuente": "GeoINTA Atlas 1:500.000",
                        "resolucion_m": 5000,
                        "calidad": "dudosa",
                        "nota": "fixture ficticio",
                    },
                ],
            },
        )

    res = fetch_geointa_context_for_field(
        FIXTURE_POLIGONO_FICTICIO,
        lote_id="fixture-48-02",
        desde="2026-01-01",
        hasta="2026-01-31",
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "ok"
    assert res["contexto_regional_only"] is True
    assert res["escala"] == "1:500.000 (San Luis)"
    assert res["variables"]["suelo_indice_productividad"] == 52.0
    assert all(GEOINTA_SAN_LUIS_CONTEXT_NOTE in o["nota"] for o in res["observaciones"])
    from geoprocessing.soils.geointa import GEOINTA_VARIABLES

    assert all(not v.startswith("cultivo_") for v in GEOINTA_VARIABLES)
