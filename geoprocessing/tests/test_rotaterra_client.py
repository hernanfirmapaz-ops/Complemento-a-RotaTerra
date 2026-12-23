"""Tests offline (httpx.MockTransport, fixtures ficticios) para el cliente de Rotaterra (opción A)."""

from __future__ import annotations

import httpx
import pytest

from geoprocessing.satellite import rotaterra_client

# Fixture ficticio (nunca datos de lotes reales)
FIXTURE_POLIGONO_FICTICIO = {
    "type": "Polygon",
    "coordinates": [[[-65.0, -33.0], [-64.99, -33.0], [-64.99, -32.99], [-65.0, -32.99], [-65.0, -33.0]]],
}


def test_variables_faltantes_devuelve_descartada_sin_inventar(monkeypatch):
    monkeypatch.delenv("ROTATERRA_API_URL", raising=False)
    monkeypatch.delenv("ROTATERRA_API_KEY", raising=False)

    res = rotaterra_client.consultar_satelite(
        satelite="GeoINTA",
        poligono_geojson=FIXTURE_POLIGONO_FICTICIO,
        desde="2026-01-01",
        hasta="2026-01-10",
        lote_id="fixture-lote-01",
        variables_esperadas=["suelo_indice_productividad"],
    )
    assert res["status"] == "no_configurada"
    assert res["fuente_usada"] is None
    assert len(res["observaciones"]) == 1
    obs = res["observaciones"][0]
    assert obs["calidad"] == "descartada"
    assert obs["valor"] is None
    assert "fuente Rotaterra no configurada" in obs["nota"]


@pytest.mark.parametrize("status_code", [401, 404, 422, 502, 503])
def test_errores_http_devuelven_descartada_sin_exponer_clave(monkeypatch, status_code: int):
    monkeypatch.setenv("ROTATERRA_API_URL", "https://rotaterra.fixture.invalid")
    monkeypatch.setenv("ROTATERRA_API_KEY", "fixture-secret-key-not-real")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-API-Key") == "fixture-secret-key-not-real"
        return httpx.Response(status_code, json={"detail": "error simulado"})

    res = rotaterra_client.consultar_satelite(
        satelite="SMAP",
        poligono_geojson=FIXTURE_POLIGONO_FICTICIO,
        desde="2026-01-01",
        hasta="2026-01-05",
        lote_id="fixture-lote-02",
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == f"http_{status_code}"
    obs = res["observaciones"][0]
    assert obs["calidad"] == "descartada"
    assert obs["valor"] is None
    assert "fixture-secret-key-not-real" not in obs["nota"]


def test_timeout_devuelve_descartada(monkeypatch):
    monkeypatch.setenv("ROTATERRA_API_URL", "https://rotaterra.fixture.invalid")
    monkeypatch.setenv("ROTATERRA_API_KEY", "fixture-key")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout simulado", request=request)

    res = rotaterra_client.consultar_satelite(
        satelite="HLS",
        poligono_geojson=FIXTURE_POLIGONO_FICTICIO,
        desde="2026-01-01",
        hasta="2026-01-15",
        lote_id="fixture-lote-03",
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "timeout"
    assert res["observaciones"][0]["calidad"] == "descartada"
    assert res["observaciones"][0]["valor"] is None
    assert "timeout" in res["observaciones"][0]["nota"]


def test_respuesta_exitosa_y_salud_y_catastro_fixture(monkeypatch):
    monkeypatch.setenv("ROTATERRA_API_URL", "https://rotaterra.fixture.invalid")
    monkeypatch.setenv("ROTATERRA_API_KEY", "fixture-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/salud":
            assert "X-API-Key" not in request.headers
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/consulta":
            assert request.headers.get("X-API-Key") == "fixture-key"
            return httpx.Response(
                200,
                json={
                    "fuente_usada": "GeoINTA Atlas 1:500k (fixture)",
                    "intentos": [{"fuente": "GeoINTA", "ok": True}],
                    "observaciones": [
                        {
                            "lote_id": "fixture-lote-04",
                            "fecha": "2026-01-10",
                            "variable": "suelo_indice_productividad",
                            "valor": 58.0,
                            "unidad": "indice",
                            "fuente": "GeoINTA Atlas 1:500.000",
                            "resolucion_m": 5000,
                            "calidad": "dudosa",
                            "nota": "fixture ficticio",
                        }
                    ],
                },
            )
        if request.url.path == "/catastro-sl/parcela":
            assert request.headers.get("X-API-Key") == "fixture-key"
            return httpx.Response(200, json={"geometria_lote": FIXTURE_POLIGONO_FICTICIO})
        return httpx.Response(404)

    tr = httpx.MockTransport(handler)
    s_res = rotaterra_client.salud(transport=tr)
    assert s_res["ok"] is True

    c_res = rotaterra_client.consultar_satelite(
        satelite="GeoINTA",
        poligono_geojson=FIXTURE_POLIGONO_FICTICIO,
        desde="2026-01-01",
        hasta="2026-01-10",
        lote_id="fixture-lote-04",
        transport=tr,
    )
    assert c_res["status"] == "ok"
    assert c_res["fuente_usada"] == "GeoINTA Atlas 1:500k (fixture)"
    assert c_res["observaciones"][0]["valor"] == 58.0
    assert len(c_res["observaciones"][0]["fuente"]) <= 32

    cat = rotaterra_client.consultar_parcela_catastro(lat=-33.0, lon=-65.0, transport=tr)
    assert cat["status"] == "ok"
    assert cat["geometria_lote"] == FIXTURE_POLIGONO_FICTICIO
    assert "productor confirma" in cat["aviso_confirmacion"]


def test_observacion_sin_fecha_y_sin_resolucion_no_inventa(monkeypatch):
    monkeypatch.setenv("ROTATERRA_API_URL", "https://rotaterra.example")
    monkeypatch.setenv("ROTATERRA_API_KEY", "fixture-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/consulta":
            return httpx.Response(
                200,
                json={
                    "fuente_usada": "GeoINTA (fixture)",
                    "observaciones": [
                        {
                            "lote_id": "fixture-lote-05",
                            "fecha": None,
                            "variable": "suelo_textura_arena",
                            "valor": 72.0,
                            "unidad": "%",
                            "fuente": "GeoINTA",
                            "resolucion_m": None,
                            "calidad": "buena",
                            "nota": "fixture sin fecha ni resolucion",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    res = rotaterra_client.consultar_satelite(
        satelite="GeoINTA",
        poligono_geojson=FIXTURE_POLIGONO_FICTICIO,
        desde="2026-01-01",
        hasta="2026-01-10",
        lote_id="fixture-lote-05",
        transport=httpx.MockTransport(handler),
    )
    obs = res["observaciones"][0]
    assert obs["fecha"] is None
    assert obs["resolucion_m"] is None
    assert obs["calidad"] == "descartada"
    assert obs["valor"] is None
    assert "sin fecha en la respuesta" in obs["nota"]
