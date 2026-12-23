"""Conector de contexto edáfico y de cultivos GeoINTA vía API de Rotaterra (Refs #48).

En San Luis solo existe el Atlas de Suelos 1:500.000: se consume únicamente como
**contexto regional** del lote, nunca como dato por píxel dentro del lote.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

from geoprocessing.satellite.rotaterra_client import consultar_satelite

GEOINTA_VARIABLES = [
    "suelo_textura_arena",
    "suelo_textura_limo",
    "suelo_textura_arcilla",
    "suelo_indice_productividad",
    "suelo_clase_capacidad_uso",
]

# Ventana temporal por defecto (1 año) cuando el llamador no especifica fechas explícitas
GEOINTA_VENTANA_DEFECTO_DIAS = 365

GEOINTA_SAN_LUIS_CONTEXT_NOTE = (
    "En San Luis solo hay Atlas 1:500.000: es contexto regional, no dato por píxel (#48)."
)


def fetch_geointa_context_for_field(
    poligono_geojson: dict[str, Any],
    lote_id: str | None = None,
    desde: str | None = None,
    hasta: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Consulta variables GeoINTA en Rotaterra (N4-4-1.2) y las marca como contexto 1:500.000."""
    hoy = date.today()
    eff_hasta = hasta or hoy.isoformat()
    eff_desde = desde or (hoy - timedelta(days=GEOINTA_VENTANA_DEFECTO_DIAS)).isoformat()

    res = consultar_satelite(
        satelite="GeoINTA",
        poligono_geojson=poligono_geojson,
        desde=eff_desde,
        hasta=eff_hasta,
        lote_id=lote_id,
        variables_esperadas=GEOINTA_VARIABLES,
        transport=transport,
    )

    observaciones: list[dict[str, Any]] = []
    por_variable: dict[str, Any] = {}
    for obs in res.get("observaciones", []):
        obs_ctx = dict(obs)
        nota_prev = obs_ctx.get("nota") or ""
        if GEOINTA_SAN_LUIS_CONTEXT_NOTE not in nota_prev:
            obs_ctx["nota"] = f"{nota_prev} · {GEOINTA_SAN_LUIS_CONTEXT_NOTE}".strip(" ·")
        observaciones.append(obs_ctx)
        if obs_ctx.get("calidad") != "descartada" and obs_ctx.get("valor") is not None:
            por_variable[obs_ctx["variable"]] = obs_ctx["valor"]

    return {
        "status": res.get("status"),
        "fuente_usada": res.get("fuente_usada"),
        "contexto_regional_only": True,
        "escala": "1:500.000 (San Luis)",
        "nota_escala": GEOINTA_SAN_LUIS_CONTEXT_NOTE,
        "variables": por_variable,
        "observaciones": observaciones,
        "intentos": res.get("intentos", []),
    }
