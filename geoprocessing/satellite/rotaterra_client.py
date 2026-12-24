"""Cliente HTTP de backend para consumir la API de Rotaterra (N4-4-1.2, opción A).

Seguridad:
- La URL y la clave se leen exclusivamente de las variables de entorno
  `ROTATERRA_API_URL` y `ROTATERRA_API_KEY`. Nunca se almacenan en código,
  tests, docs ni logs.
- Los pedidos salen siempre del backend usando el encabezado `X-API-Key`
  (salvo `/salud`, que responde sin clave).
- Si faltan las variables o hay error, nunca se inventan valores: se devuelve
  `calidad="descartada"` y `valor=None` con el motivo en `nota`.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Literal

import httpx

ROTATERRA_MIN_TIMEOUT_SEC = 300.0
ROTATERRA_MAX_DIAS_CONSULTA = 366

CalidadObservacion = Literal["buena", "dudosa", "descartada"]

_ERRORES_HTTP = {
    401: "clave inválida o no autorizada (HTTP 401)",
    404: "satélite o recurso no encontrado (HTTP 404)",
    422: "pedido inválido (HTTP 422)",
    502: "sin datos disponibles en la fuente (HTTP 502)",
    503: "servicio Rotaterra sin configurar o no disponible (HTTP 503)",
}


def _get_rotaterra_config() -> tuple[str | None, str | None]:
    url = (os.environ.get("ROTATERRA_API_URL") or "").strip().rstrip("/")
    key = (os.environ.get("ROTATERRA_API_KEY") or "").strip()
    return (url or None), (key or None)


def _descartada_obs(
    lote_id: str,
    fecha: str,
    variable: str,
    nota: str,
    fuente: str = "Rotaterra",
) -> dict[str, Any]:
    return {
        "lote_id": lote_id,
        "fecha": fecha,
        "variable": variable,
        "valor": None,
        "unidad": "",
        "fuente": fuente[:32],
        "resolucion_m": None,
        "calidad": "descartada",
        "nota": nota,
    }


def _validar_observacion(raw: dict[str, Any]) -> dict[str, Any]:
    calidad = str(raw.get("calidad") or "descartada")
    if calidad not in ("buena", "dudosa", "descartada"):
        calidad = "descartada"
    fuente = str(raw.get("fuente") or "Rotaterra").strip() or "Rotaterra"
    if len(fuente) > 32:
        fuente = fuente[:32]
    nota = str(raw.get("nota") or "").strip()

    raw_fecha = raw.get("fecha")
    fecha_str = str(raw_fecha).strip() if raw_fecha is not None else ""
    if not fecha_str:
        fecha: str | None = None
        calidad = "descartada"
        nota = f"{nota} · sin fecha en la respuesta".strip(" ·") if nota else "sin fecha en la respuesta"
    else:
        fecha = fecha_str

    raw_res = raw.get("resolucion_m")
    resolucion_m = int(raw_res) if raw_res is not None else None

    valor = None if calidad == "descartada" else raw.get("valor")
    if valor is not None:
        valor = float(valor)
    return {
        "lote_id": str(raw.get("lote_id") or ""),
        "fecha": fecha,
        "variable": str(raw.get("variable") or ""),
        "valor": valor,
        "unidad": str(raw.get("unidad") or ""),
        "fuente": fuente,
        "resolucion_m": resolucion_m,
        "calidad": calidad,
        "nota": nota,
    }


def salud(
    timeout_sec: float = 30.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Consulta `GET {ROTATERRA_API_URL}/salud` sin enviar `X-API-Key`."""
    base_url, _ = _get_rotaterra_config()
    if not base_url:
        return {"ok": False, "status": "no_configurada", "detail": "fuente Rotaterra no configurada"}
    try:
        with httpx.Client(timeout=float(timeout_sec), transport=transport) as client:
            resp = client.get(f"{base_url}/salud")
        return {
            "ok": resp.status_code == 200,
            "status_code": resp.status_code,
            "body": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
        }
    except httpx.TimeoutException:
        return {"ok": False, "status": "timeout", "detail": "timeout al consultar /salud de Rotaterra"}
    except Exception as exc:
        return {"ok": False, "status": "error", "detail": f"error de conexión con Rotaterra: {type(exc).__name__}"}


def consultar_satelite(
    satelite: str,
    poligono_geojson: dict[str, Any],
    desde: str,
    hasta: str,
    lote_id: str | None = None,
    variables_esperadas: list[str] | None = None,
    timeout_sec: float = ROTATERRA_MIN_TIMEOUT_SEC,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Consulta `POST {ROTATERRA_API_URL}/consulta` con `X-API-Key` y timeout >= 5 min."""
    eff_lote = lote_id or ""
    eff_vars = variables_esperadas or [satelite.lower()]
    eff_timeout = max(float(timeout_sec), ROTATERRA_MIN_TIMEOUT_SEC)

    d_desde = date.fromisoformat(desde)
    d_hasta = date.fromisoformat(hasta)
    dias = (d_hasta - d_desde).days
    if dias < 0 or dias > ROTATERRA_MAX_DIAS_CONSULTA:
        raise ValueError(
            f"El rango de consulta debe estar entre 0 y {ROTATERRA_MAX_DIAS_CONSULTA} días (recibido: {dias} días)."
        )

    base_url, api_key = _get_rotaterra_config()
    if not base_url or not api_key:
        nota = "fuente Rotaterra no configurada"
        return {
            "status": "no_configurada",
            "fuente_usada": None,
            "observaciones": [_descartada_obs(eff_lote, hasta, v, nota) for v in eff_vars],
            "intentos": [],
        }

    payload: dict[str, Any] = {
        "satelite": satelite,
        "poligono": poligono_geojson,
        "desde": desde,
        "hasta": hasta,
    }
    if lote_id is not None:
        payload["lote_id"] = lote_id

    try:
        with httpx.Client(timeout=eff_timeout, transport=transport) as client:
            resp = client.post(
                f"{base_url}/consulta",
                json=payload,
                headers={"X-API-Key": api_key},
            )
    except httpx.TimeoutException:
        nota = f"timeout al consultar Rotaterra ({eff_timeout:.0f} s)"
        return {
            "status": "timeout",
            "fuente_usada": None,
            "observaciones": [_descartada_obs(eff_lote, hasta, v, nota) for v in eff_vars],
            "intentos": [],
        }
    except Exception as exc:
        nota = f"error de conexión con Rotaterra ({type(exc).__name__})"
        return {
            "status": "error_conexion",
            "fuente_usada": None,
            "observaciones": [_descartada_obs(eff_lote, hasta, v, nota) for v in eff_vars],
            "intentos": [],
        }

    if resp.status_code != 200:
        motivo = _ERRORES_HTTP.get(resp.status_code, f"error HTTP {resp.status_code}")
        return {
            "status": f"http_{resp.status_code}",
            "status_code": resp.status_code,
            "fuente_usada": None,
            "observaciones": [_descartada_obs(eff_lote, hasta, v, motivo) for v in eff_vars],
            "intentos": [],
        }

    body = resp.json()
    obs_validas = [_validar_observacion(o) for o in (body.get("observaciones") or [])]
    return {
        "status": "ok",
        "fuente_usada": body.get("fuente_usada"),
        "observaciones": obs_validas,
        "intentos": body.get("intentos") or [],
    }


def consultar_parcela_catastro(
    lat: float | None = None,
    lon: float | None = None,
    nomenclatura: str | None = None,
    partida: str | None = None,
    timeout_sec: float = ROTATERRA_MIN_TIMEOUT_SEC,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Consulta `GET {ROTATERRA_API_URL}/catastro-sl/parcela` y advierte que el productor debe confirmar."""
    base_url, api_key = _get_rotaterra_config()
    if not base_url or not api_key:
        return {
            "status": "no_configurada",
            "geometria_lote": None,
            "nota": "fuente Rotaterra no configurada",
        }

    params: dict[str, Any] = {}
    if lat is not None and lon is not None:
        params["lat"] = lat
        params["lon"] = lon
    elif nomenclatura:
        params["nomenclatura"] = nomenclatura
    elif partida:
        params["partida"] = partida
    else:
        raise ValueError("Debe indicar (lat, lon), nomenclatura o partida para consultar catastro.")

    eff_timeout = max(float(timeout_sec), ROTATERRA_MIN_TIMEOUT_SEC)
    try:
        with httpx.Client(timeout=eff_timeout, transport=transport) as client:
            resp = client.get(
                f"{base_url}/catastro-sl/parcela",
                params=params,
                headers={"X-API-Key": api_key},
            )
    except httpx.TimeoutException:
        return {"status": "timeout", "geometria_lote": None, "nota": f"timeout ({eff_timeout:.0f} s)"}
    except Exception as exc:
        return {"status": "error_conexion", "geometria_lote": None, "nota": f"error ({type(exc).__name__})"}

    if resp.status_code != 200:
        motivo = _ERRORES_HTTP.get(resp.status_code, f"error HTTP {resp.status_code}")
        return {"status": f"http_{resp.status_code}", "status_code": resp.status_code, "geometria_lote": None, "nota": motivo}

    body = resp.json()
    return {
        "status": "ok",
        "geometria_lote": body.get("geometria_lote"),
        "aviso_confirmacion": "Una parcela no es un lote de manejo: el productor confirma.",
        "raw": body,
    }
