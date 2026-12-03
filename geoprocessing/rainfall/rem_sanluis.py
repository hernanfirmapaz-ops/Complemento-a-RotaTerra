"""Conector con la Red de Estaciones Meteorológicas de San Luis (REM).

Permite consultar la lista oficial de estaciones de la provincia de San Luis (Universidad
de La Punta · clima.sanluis.gob.ar), encontrar la estación más cercana al lote, descargar
y parsear series diarias en formato CSV (Windows-1252) y calcular la precipitación acumulada
de los 5 días previos para determinar la condición de humedad antecedente (AMC) en lugar
de la estimación satelital/reanálisis regional (~55 km).

Cumple con las reglas de integridad de datos (R2, R4) e Issue #23.
"""

from __future__ import annotations

import calendar
import csv
import io
import json
import logging
import math
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from geoprocessing.satellite.nasa_power_imerg import determine_nrcs_amc
from geoprocessing.supuestos import (
    SUPUESTO_REM_DISTANCIA_MAX_KM,
    SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT,
    SUPUESTO_REM_MIN_ANIOS_COMPLETOS_GUMBEL,
)

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
CACHE_DIR = DATA_DIR / "cache" / "rem_sanluis"
REM_STATIONS_FILE = DATA_DIR / "rem_sanluis" / "rem_estaciones.json"
REM_ATTRIBUTION = "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta"

BASE_URL_CSV = "https://clima.sanluis.gob.ar/ObtenerCsv.aspx"

# Catálogo completo oficial de 59 estaciones meteorológicas de la Red de Estaciones Meteorológicas (REM) de San Luis.
# Fuente oficial: Red de Estaciones Meteorológicas (REM), Universidad de La Punta (ULP), Gobierno de San Luis.
# URL oficial: https://clima.sanluis.gob.ar/InfoEstaciones.aspx
# Fecha de descarga: 2026-11-29. Generado de forma reproducible mediante scripts/generar_catalogo_rem.py.
#
# Nota de verificación:
# - Coordenadas (latitud y longitud): extraídas directamente de vEstaciones en InfoEstaciones.aspx (cp1252, sistema "REM").
# - Cotas de elevación (elevation_m) y fechas de inicio (start_date): no se encuentran publicadas explícitamente en el
#   portal web de la REM (InfoEstaciones.aspx ni Index.aspx ni Estacion.aspx); se registran como None (a verificar)
#   para evitar datos inventados (Regla 2).
REM_STATIONS: list[dict[str, Any]] = [
    {
        "id": 1,
        "name": "Alto Pelado",
        "latitude": -33.83756,
        "longitude": -66.13864,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 2,
        "name": "Anchorena",
        "latitude": -35.6731,
        "longitude": -65.42411,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 3,
        "name": "Bajada Nueva",
        "latitude": -35.16846,
        "longitude": -66.49468,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 4,
        "name": "Baldecito",
        "latitude": -32.34821,
        "longitude": -66.20278,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 5,
        "name": "Batavia",
        "latitude": -34.77845,
        "longitude": -65.68851,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 6,
        "name": "Beazley",
        "latitude": -33.75676,
        "longitude": -66.64833,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 7,
        "name": "Buena Esperanza",
        "latitude": -34.75682,
        "longitude": -65.25261,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 8,
        "name": "Concarán",
        "latitude": -32.55445,
        "longitude": -65.24881,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 9,
        "name": "Desaguadero",
        "latitude": -33.40499,
        "longitude": -67.1494,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 10,
        "name": "El Amago",
        "latitude": -32.72055,
        "longitude": -66.1628,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 12,
        "name": "Fraga",
        "latitude": -33.50133,
        "longitude": -65.79225,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 13,
        "name": "Justo Daract",
        "latitude": -33.85085,
        "longitude": -65.17382,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 14,
        "name": "La Angelina",
        "latitude": -34.36133,
        "longitude": -65.32747,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 15,
        "name": "La Calera",
        "latitude": -32.87713,
        "longitude": -66.84113,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 16,
        "name": "La Cumbre",
        "latitude": -33.34238,
        "longitude": -66.12125,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 17,
        "name": "La Esquina",
        "latitude": -33.14587,
        "longitude": -65.37258,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 19,
        "name": "La Punilla",
        "latitude": -33.14373,
        "longitude": -65.0837,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 20,
        "name": "La Punta",
        "latitude": -33.15642,
        "longitude": -66.31473,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 21,
        "name": "La Toma",
        "latitude": -33.05243,
        "longitude": -65.61933,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 22,
        "name": "La Tranca",
        "latitude": -32.33969,
        "longitude": -67.2662,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 23,
        "name": "Lafinur",
        "latitude": -32.05826,
        "longitude": -65.34197,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 26,
        "name": "Martín de Loyola",
        "latitude": -35.71217,
        "longitude": -66.35322,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 27,
        "name": "Merlo",
        "latitude": -32.33348,
        "longitude": -65.01432,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 28,
        "name": "Naschel",
        "latitude": -32.91946,
        "longitude": -65.37194,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 29,
        "name": "Nogolí",
        "latitude": -32.9188,
        "longitude": -66.32607,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 30,
        "name": "Nueva Galia",
        "latitude": -35.11305,
        "longitude": -65.25683,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 31,
        "name": "Paso Grande",
        "latitude": -32.87672,
        "longitude": -65.63421,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 32,
        "name": "San Francisco",
        "latitude": -32.60059,
        "longitude": -66.12823,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 34,
        "name": "San Martín",
        "latitude": -32.41002,
        "longitude": -65.67489,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 35,
        "name": "Santa Rosa",
        "latitude": -32.34359,
        "longitude": -65.20872,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 36,
        "name": "San Miguel",
        "latitude": -32.14099,
        "longitude": -65.81574,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 37,
        "name": "Tilisarao",
        "latitude": -32.73375,
        "longitude": -65.29536,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 38,
        "name": "Unión",
        "latitude": -35.1546,
        "longitude": -65.94489,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 39,
        "name": "Villa de Praga",
        "latitude": -32.53259,
        "longitude": -65.64681,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 40,
        "name": "Villa Gral. Roca",
        "latitude": -32.66487,
        "longitude": -66.45049,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 41,
        "name": "Villa Larca",
        "latitude": -32.61817,
        "longitude": -64.98036,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 42,
        "name": "Villa Mercedes",
        "latitude": -33.678586,
        "longitude": -65.504645,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 43,
        "name": "Zanjitas",
        "latitude": -33.80497,
        "longitude": -66.41587,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 44,
        "name": "Navia",
        "latitude": -34.77453,
        "longitude": -66.5858,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 45,
        "name": "Valle de Pancanta",
        "latitude": -32.87029,
        "longitude": -66.10596,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 46,
        "name": "San Luis Rural",
        "latitude": -33.33604,
        "longitude": -66.43529,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 47,
        "name": "El Trapiche",
        "latitude": -33.102925,
        "longitude": -66.057381,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 48,
        "name": "Merlo Alto",
        "latitude": -32.35308,
        "longitude": -64.96828,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 49,
        "name": "Coronel Alzogaray",
        "latitude": -33.46051,
        "longitude": -65.42903,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 50,
        "name": "La Botija",
        "latitude": -32.23766,
        "longitude": -66.57863,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 51,
        "name": "Potrero de los Funes",
        "latitude": -33.23122,
        "longitude": -66.22822,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 52,
        "name": "Soven",
        "latitude": -34.17522,
        "longitude": -65.33552,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 53,
        "name": "Quebrada de las Higueritas",
        "latitude": -32.39472,
        "longitude": -65.91894,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 54,
        "name": "Los Coros",
        "latitude": -33.63525,
        "longitude": -66.51341,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 55,
        "name": "Estancia Grande",
        "latitude": -33.19227,
        "longitude": -66.13736,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 56,
        "name": "Las Chacras",
        "latitude": -33.26172,
        "longitude": -66.24302,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 58,
        "name": "Aeropuerto San Luis",
        "latitude": -33.275921,
        "longitude": -66.353356,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 59,
        "name": "Aeropuerto Valle del Conlara",
        "latitude": -32.378914,
        "longitude": -65.180141,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 60,
        "name": "Villa Reynolds",
        "latitude": -33.725452,
        "longitude": -65.385817,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 85,
        "name": "Donovan",
        "latitude": -33.337614,
        "longitude": -66.232069,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 86,
        "name": "Varela",
        "latitude": -34.1225,
        "longitude": -66.463889,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 87,
        "name": "La Florida - Dique",
        "latitude": -33.1142,
        "longitude": -66.0041,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 88,
        "name": "AgroZAL",
        "latitude": -33.645064,
        "longitude": -65.379406,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
    {
        "id": 89,
        "name": "Filo-Merlo",
        "latitude": -32.3775,
        "longitude": -64.925833,
        "elevation_m": None,  # a verificar (no publicado en InfoEstaciones ni Index.aspx)
        "start_date": None,  # a verificar (no publicado en el portal)
        "operator": "REM - Universidad de La Punta",
        "download_date": "2026-11-29",
    },
]


def haversine_distance_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Calcula la distancia geodésica en kilómetros entre dos coordenadas WGS84."""
    rad = math.pi / 180.0
    dlat = (lat2 - lat1) * rad
    dlon = (lon2 - lon1) * rad
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(dlon / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return 6371.0 * c


def load_rem_stations(stations_file: Path | str | None = None) -> list[dict[str, Any]]:
    """Carga el catálogo completo oficial de estaciones REM desde data/rem_sanluis/rem_estaciones.json.

    No recurre a fixtures de tests ni a listas de respaldo silenciosas en producción:
    si el archivo de catálogo no existe o está vacío/corrupto, lanza un error explícito.
    """
    target_path = Path(stations_file) if stations_file is not None else REM_STATIONS_FILE
    if not target_path.exists():
        raise FileNotFoundError(
            f"No se encontró el catálogo oficial de estaciones REM en '{target_path}'. "
            "Ejecutá 'python scripts/generar_catalogo_rem.py' para generarlo."
        )

    try:
        with open(target_path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        raise ValueError(f"Error al leer el catálogo de estaciones REM en '{target_path}': {exc}") from exc

    if not isinstance(data, list) or len(data) == 0:
        raise ValueError(f"El catálogo de estaciones REM en '{target_path}' está vacío o no es una lista válida.")

    return data


def find_nearest_rem_station(lon: float, lat: float) -> dict[str, Any]:
    """Encuentra la estación REM más cercana a las coordenadas dadas del lote."""
    stations = load_rem_stations()
    best_station = stations[0]
    best_dist = float("inf")

    for s in stations:
        d = haversine_distance_km(lon, lat, float(s["longitude"]), float(s["latitude"]))
        if d < best_dist:
            best_dist = d
            best_station = s

    out = dict(best_station)
    dist_km = round(best_dist, 1)
    out["distance_km"] = dist_km
    out["in_range"] = dist_km <= float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
    out["label"] = f"REM {best_station['name']} ({dist_km} km)"
    out["source_citation"] = "Red de Estaciones Meteorológicas – Universidad de La Punta, Gobierno de San Luis"
    return out


def _iso(y: int, m: int, d: int) -> str | None:
    """YYYY-MM-DD solo si la fecha existe (descarta 31/02, mes 13, etc.)."""
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _parse_rem_date(date_str: str, day_first: bool = True) -> str | None:
    """Fecha del CSV → YYYY-MM-DD. El portal de la REM usa DD/MM/AAAA hh:mm:ss (day_first=True);
    también acepta MM/DD/AAAA (day_first=False) y AAAA-MM-DD. Devuelve None si la fecha no existe."""
    cleaned = date_str.strip().strip('"')
    if not cleaned:
        return None
    token = cleaned.split(" ")[0]
    parts = token.split("/")
    if len(parts) == 3:
        try:
            a, b, y = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            return None
        return _iso(y, b, a) if day_first else _iso(y, a, b)
    parts_iso = token.split("-")
    if len(parts_iso) == 3:
        try:
            return _iso(int(parts_iso[0]), int(parts_iso[1]), int(parts_iso[2]))
        except ValueError:
            return None
    return None


def _day_first(date_cells: list[str]) -> bool:
    """Orden de las fechas con barras: si algún primer número pasa de 12 es DD/MM; si algún segundo pasa de 12 es
    MM/DD; si no se puede saber, DD/MM (formato del portal clima.sanluis.gob.ar)."""
    for cell in date_cells:
        parts = cell.strip().strip('"').split(" ")[0].split("/")
        if len(parts) != 3:
            continue
        try:
            a, b = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        if a > 12:
            return True
        if b > 12:
            return False
    return True


def parse_rem_csv(content: bytes | str) -> list[dict[str, Any]]:
    """Parsea el CSV de clima.sanluis.gob.ar (Windows-1252 / cp1252).

    Formato real del portal (ObtenerCsv.aspx?tipo=Mensual, verificado 02/12/2026): separador ";", fechas
    DD/MM/AAAA hh:mm:ss, decimales con punto, columnas "Fecha";"Precipitación";"Temp Max";"Temp Min";"Temp Med".
    También acepta "," (archivos normalizados del repo, fechas ISO).

    Cero falso: si la estación mide temperatura (alguna fila trae temperaturas) y un día tiene 0.00 mm con TODAS las
    temperaturas vacías, el registrador no anduvo ese día → precipitation_mm = None (no es "no llovió").

    Retorna una lista de diccionarios con claves:
    - 'date': str (YYYY-MM-DD)
    - 'precipitation_mm': float | None
    - 'temp_max_c': float | None
    - 'temp_min_c': float | None
    - 'temp_mean_c': float | None
    """
    if isinstance(content, bytes):
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")
    else:
        text = content
    text = text.lstrip("\ufeff")
    first_line = text.split("\n", 1)[0]
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","

    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        return []

    # Identificar índices de columnas (la primera coincidencia de cada tipo)
    header = [h.strip().strip('"').lower() for h in rows[0]]

    def _col(*keys: str) -> int:
        return next((i for i, col in enumerate(header) if any(k in col for k in keys)), -1)

    idx_fecha = _col("fecha")
    idx_pp = _col("precip", "lluvia")
    idx_tmax = _col("max")
    idx_tmin = _col("min")
    idx_tmed = _col("med")
    if idx_fecha == -1:
        return []

    data_rows = [r for r in rows[1:] if r and len(r) > idx_fecha]
    day_first = _day_first([r[idx_fecha] for r in data_rows])
    temp_idx = [i for i in (idx_tmax, idx_tmin, idx_tmed) if i != -1]

    def _to_float(row: list[str], idx: int) -> float | None:
        if idx == -1 or idx >= len(row):
            return None
        val = row[idx].strip().strip('"').replace(",", ".")
        if not val or val == "-" or val.lower() in ("s/d", "null"):
            return None
        try:
            return float(val)
        except ValueError:
            return None

    measures_temp = any(_to_float(r, i) is not None for r in data_rows for i in temp_idx)

    by_date: dict[str, dict[str, Any]] = {}
    for row in data_rows:
        d_str = _parse_rem_date(row[idx_fecha], day_first=day_first)
        if not d_str:
            continue
        rec = {
            "date": d_str,
            "precipitation_mm": _to_float(row, idx_pp),
            "temp_max_c": _to_float(row, idx_tmax),
            "temp_min_c": _to_float(row, idx_tmin),
            "temp_mean_c": _to_float(row, idx_tmed),
        }
        if (measures_temp and rec["precipitation_mm"] == 0.0
                and all(_to_float(row, i) is None for i in temp_idx)):
            rec["precipitation_mm"] = None   # cero falso: día sin registros
        by_date[d_str] = rec                  # fecha repetida: vale la última

    # Ordenar por fecha cronológica ascendente
    return [by_date[k] for k in sorted(by_date)]


def fetch_rem_daily_series(
    station_id: int | str,
    start_date: str,
    end_date: str,
    cache_dir: Path | None = None,
    timeout_sec: int = 15,
) -> list[dict[str, Any]]:
    """Descarga o recupera desde caché la serie diaria de una estación REM para un rango de fechas.

    Formatos de fecha aceptados: YYYY-MM-DD o AAAAMMDD.
    """
    cdir = cache_dir or CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)

    # Normalizar a AAAAMMDD para la URL del endpoint ASP.NET
    s_clean = start_date.replace("-", "")
    e_clean = end_date.replace("-", "")
    cache_file = cdir / f"rem_{station_id}_{s_clean}_{e_clean}.csv"

    if cache_file.exists():
        try:
            return parse_rem_csv(cache_file.read_bytes())
        except Exception as exc:
            logger.warning("No se pudo leer caché diario REM %s: %s", cache_file, exc)

    # Consulta HTTP
    url = f"{BASE_URL_CSV}?tipo=Mensual&estacion={station_id}&fechaDesde={s_clean}&fechahasta={e_clean}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "RotaTerra-Agro/1.0 (Contacto agrometeorologico)",
                "Accept": "text/csv, application/csv",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            content = resp.read()
            cache_file.write_bytes(content)
            return parse_rem_csv(content)
    except (urllib.error.URLError, TimeoutError, OSError):
        return []


def get_rem_antecedent_rainfall_5d(
    station_id: int | str,
    target_date_str: str,
    latitude_deg: float | None = None,
    records: list[dict[str, Any]] | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Calcula la precipitación acumulada de los 5 días estrictamente previos a target_date.

    Determina la condición de humedad antecedente (AMC) mediante determine_nrcs_amc()
    según USDA-SCS NEH-4 Tabla 4.2 diferenciando estación de reposo y crecimiento según
    el mes calendario y la latitud (hemisferio).

    Si falta el dato de alguno de los 5 días previos o la serie no está disponible,
    retorna None cumpliendo estrictamente la regla de integridad de datos (sin valores inventados).
    """
    try:
        target_dt = datetime.strptime(target_date_str, "%Y-%m-%d")
    except ValueError:
        return None

    # Determinar los 5 días previos: [d-5, d-4, d-3, d-2, d-1]
    prior_days = [(target_dt - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(1, 6)]
    min_date = prior_days[-1]
    max_date = prior_days[0]

    if records is None:
        records = fetch_rem_daily_series(
            station_id=station_id,
            start_date=min_date,
            end_date=max_date,
            cache_dir=cache_dir,
        )

    if not records:
        return None

    by_date = {r["date"]: r["precipitation_mm"] for r in records}

    total_5d = 0.0
    for day in prior_days:
        pp = by_date.get(day)
        if pp is None:
            # Falta dato en al menos uno de los 5 días previos
            return None
        total_5d += pp

    if latitude_deg is not None:
        lat = float(latitude_deg)
    else:
        stations = load_rem_stations()
        st_match = next((s for s in stations if str(s.get("id")) == str(station_id)), None)
        if st_match is not None and st_match.get("latitude") is not None:
            lat = float(st_match["latitude"])
        else:
            # Sin latitud verificada no se puede clasificar la condición agronómica (reposo vs crecimiento).
            # No inventar valores por omisión -> retorna None para degradar limpiamente a reanálisis regional.
            return None

    amc = determine_nrcs_amc(
        prior_5d_mm=total_5d,
        month=target_dt.month,
        latitude_deg=lat,
    )
    return {
        "station_id": int(station_id),
        "target_date": target_date_str,
        "prior_5d_mm": round(total_5d, 1),
        "antecedent_moisture_amc": amc,
        "days_evaluated": prior_days,
        "quality_flag": "medicion_estacion_rem_oficial",
        "attribution": REM_ATTRIBUTION,
    }


def get_rem_event_rainfall(
    lon: float,
    lat: float,
    target_date_str: str,
    records: list[dict[str, Any]] | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Obtiene la lluvia medida por la estación REM más cercana para la fecha elegida.

    Prioridad para Spec 016 (#94 / #121 Punto 3): si la estación REM está a menos de
    SUPUESTO_REM_DISTANCIA_MAX_KM y posee medición válida para target_date_str,
    retorna el registro oficial (junto con su AMC 5d si está completo); si está fuera
    de rango o falta el dato de ese día, retorna None para degradar a NASA POWER.
    """
    try:
        target_dt = datetime.strptime(target_date_str, "%Y-%m-%d")
    except ValueError:
        return None

    rem_st = find_nearest_rem_station(lon, lat)
    max_km = float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
    if float(rem_st.get("distance_km", float("inf"))) >= max_km:
        return None

    if records is None:
        min_date = (target_dt - timedelta(days=5)).strftime("%Y-%m-%d")
        records = fetch_rem_daily_series(
            station_id=rem_st["id"],
            start_date=min_date,
            end_date=target_date_str,
            cache_dir=cache_dir,
        )

    if not records:
        return None

    day_rec = next((r for r in records if r.get("date") == target_date_str), None)
    if day_rec is None or day_rec.get("precipitation_mm") is None:
        return None

    pp_mm = round(float(day_rec["precipitation_mm"]), 2)
    rem_5d = get_rem_antecedent_rainfall_5d(
        station_id=rem_st["id"],
        target_date_str=target_date_str,
        latitude_deg=float(rem_st["latitude"]) if rem_st.get("latitude") is not None else lat,
        records=records,
        cache_dir=cache_dir,
    )

    return {
        "station": rem_st,
        "date": target_date_str,
        "precipitation_mm": pp_mm,
        "antecedent_5d": rem_5d,
        "source_label": f"REM San Luis – {rem_st['name']} ({rem_st['distance_km']} km)",
        "quality_flag": "medicion_estacion_rem_oficial",
        "attribution": REM_ATTRIBUTION,
    }


def merge_rem_temperatures_for_et0(
    lon: float,
    lat: float,
    daily_rows: list[dict[str, Any]],
    fallback_source_label: str,
    records: list[dict[str, Any]] | None = None,
    cache_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], str, dict[str, Any] | None]:
    """Sustituye Tmax/Tmin (y Tmean) de NASA POWER por mediciones REM para ET0 Hargreaves (FAO-56 ec. 52).

    Aplica únicamente cuando la estación REM más cercana está a menos de SUPUESTO_REM_DISTANCIA_MAX_KM
    y posee registros válidos (temp_max_c >= temp_min_c). Devuelve (filas_actualizadas, fuente_et0, meta).
    """
    if not daily_rows:
        return daily_rows, fallback_source_label, None

    rem_st = find_nearest_rem_station(lon, lat)
    max_km = float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
    if float(rem_st.get("distance_km", float("inf"))) >= max_km:
        return daily_rows, fallback_source_label, None

    if records is None:
        dates = [str(r["date"]) for r in daily_rows if r.get("date")]
        if not dates:
            return daily_rows, fallback_source_label, None
        records = fetch_rem_daily_series(
            station_id=rem_st["id"],
            start_date=min(dates),
            end_date=max(dates),
            cache_dir=cache_dir,
        )

    if not records:
        return daily_rows, fallback_source_label, None

    rem_by_date = {r["date"]: r for r in records if r.get("date")}
    merged: list[dict[str, Any]] = []
    days_replaced = 0

    for row in daily_rows:
        new_row = dict(row)
        rem_rec = rem_by_date.get(str(row.get("date")))
        if rem_rec is not None:
            tmax = rem_rec.get("temp_max_c")
            tmin = rem_rec.get("temp_min_c")
            if (
                tmax is not None
                and tmin is not None
                and math.isfinite(float(tmax))
                and math.isfinite(float(tmin))
                and float(tmax) >= float(tmin)
            ):
                tmean_raw = rem_rec.get("temp_mean_c")
                tmean = (
                    float(tmean_raw)
                    if (tmean_raw is not None and math.isfinite(float(tmean_raw)))
                    else (float(tmax) + float(tmin)) / 2.0
                )
                new_row["tmax_c"] = float(tmax)
                new_row["tmin_c"] = float(tmin)
                new_row["tmean_c"] = tmean
                new_row["temp_source"] = f"REM {rem_st['name']}"
                days_replaced += 1
        merged.append(new_row)

    if days_replaced == 0:
        return daily_rows, fallback_source_label, None

    et0_source_label = (
        f"ET0 Hargreaves (FAO-56 ec. 52) con Tmax/Tmin REM San Luis – {rem_st['name']} "
        f"({rem_st['distance_km']} km, {days_replaced}/{len(daily_rows)} días) · {REM_ATTRIBUTION}; "
        f"lluvia y faltantes: {fallback_source_label}"
    )
    meta = {
        "station_id": int(rem_st["id"]),
        "station_name": rem_st["name"],
        "distance_km": rem_st["distance_km"],
        "days_with_rem_temp": days_replaced,
        "total_days": len(daily_rows),
        "formula": "Hargreaves-Samani (FAO-56, ec. 52)",
        "attribution": REM_ATTRIBUTION,
    }
    return merged, et0_source_label, meta


def fit_gumbel_moments(
    annual_maxima_mm: list[float],
    return_periods: list[int] | None = None,
) -> dict[str, float]:
    """Ajusta una distribución de Gumbel (Tipo I / EV1) por el Método de Momentos (Gumbel 1958).

    Dada una serie de máximos diarios anuales de precipitación en milímetros:
    - Media muestral: x_bar = sum(x) / N
    - Desviación estándar muestral (con N - 1 grados de libertad): s = sqrt(sum((x - x_bar)^2) / (N - 1))
    - Parámetro de escala beta = (sqrt(6) / pi) * s
    - Constante de Euler-Mascheroni gamma = 0.5772156649
    - Parámetro de posición mu = x_bar - gamma * beta
    - Para un período de retorno T (años):
        Probabilidad de no excedencia: p = 1 - 1/T
        Variable reducida: y_T = -ln(-ln(p))
        Magnitud estimada: x_T = mu + beta * y_T

    Retorna un diccionario con claves como 'T2', 'T10', 'T25', 'T50' redondeadas a 1 decimal.
    """
    if return_periods is None:
        return_periods = [2, 10, 25, 50]

    valid = [float(x) for x in annual_maxima_mm if x is not None and not math.isnan(x) and x > 0]
    n = len(valid)
    if n < 5:
        raise ValueError(f"Se requieren al menos 5 años de datos para ajuste Gumbel, se recibieron {n}.")

    mean = sum(valid) / n
    variance = sum((x - mean) ** 2 for x in valid) / (n - 1)
    std = math.sqrt(variance)

    euler_gamma = 0.5772156649015329
    beta = (math.sqrt(6.0) / math.pi) * std
    mu = mean - euler_gamma * beta

    out: dict[str, float] = {}
    for t in return_periods:
        if t <= 1:
            continue
        p = 1.0 - 1.0 / t
        y_t = -math.log(-math.log(p))
        x_t = mu + beta * y_t
        out[f"T{t}"] = round(x_t, 1)

    return out


def load_rem_annual_maxima_station(
    station_id: int | str,
    file_path: Path | None = None,
) -> list[dict[str, Any]] | None:
    """Carga los máximos diarios anuales de precipitación para una estación REM.

    En producción lee exclusivamente de data/rem_sanluis/rem_maximos_anuales_estacion{id}.csv.
    Actualmente solo la estación 42 (Villa Mercedes) cuenta con la serie histórica
    empírica (2008-2025) verificada y descargada.
    Para otras estaciones retorna None (sin datos inventados).
    """
    st_id = str(station_id).strip()
    target_path = file_path or (DATA_DIR / "rem_sanluis" / f"rem_maximos_anuales_estacion{st_id}.csv")

    if not target_path.exists():
        return None

    try:
        content = target_path.read_bytes().decode("cp1252")
    except Exception:
        return None

    rows = []
    reader = csv.reader(io.StringIO(content))
    for r in reader:
        if not r or r[0].startswith("#") or "anio" in r[0].lower() or "año" in r[0].lower():
            continue
        try:
            anio = int(r[0].strip())
            fecha = r[1].strip() if len(r) > 1 else ""
            pp = float(r[2].strip().replace(",", ".")) if len(r) > 2 else float(r[1].strip().replace(",", "."))
            rows.append({"anio": anio, "fecha": fecha, "precipitacion_mm": pp})
        except (ValueError, IndexError):
            continue

    return rows if rows else None


def extract_annual_maxima_from_records(
    records: list[dict[str, Any]],
    max_missing_pct: float | None = None,
) -> list[dict[str, Any]]:
    """Extrae máximos diarios anuales de precipitación a partir de registros diarios parseados.

    Descarta años calendario con porcentaje de días faltantes superior a max_missing_pct
    (por defecto SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT = 10 %).
    """
    if not records:
        return []

    threshold_missing = (
        float(max_missing_pct)
        if max_missing_pct is not None
        else float(SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT.valor)
    )

    by_year: dict[int, list[dict[str, Any]]] = {}
    for r in records:
        dt = datetime.strptime(r["date"], "%Y-%m-%d")
        by_year.setdefault(dt.year, []).append(r)

    results: list[dict[str, Any]] = []
    for year in sorted(by_year.keys()):
        year_recs = by_year[year]
        days_in_year = 366 if calendar.isleap(year) else 365
        valid_days = [r for r in year_recs if r.get("precipitation_mm") is not None]
        missing_days = days_in_year - len(valid_days)
        missing_pct = (missing_days / days_in_year) * 100.0

        if missing_pct > threshold_missing or not valid_days:
            continue

        max_rec = max(valid_days, key=lambda x: float(x["precipitation_mm"]))
        results.append({
            "anio": year,
            "fecha": max_rec["date"],
            "precipitacion_maxima_diaria_mm": float(max_rec["precipitation_mm"]),
            "dias_validos": len(valid_days),
            "faltantes_pct": round(missing_pct, 1),
        })

    return results


def extract_annual_maxima_from_csv(
    raw_content: bytes | str,
    max_missing_pct: float | None = None,
) -> list[dict[str, Any]]:
    """Extrae máximos diarios anuales directamente desde un CSV crudo REM."""
    records = parse_rem_csv(raw_content)
    return extract_annual_maxima_from_records(records, max_missing_pct=max_missing_pct)


def fetch_and_cache_rem_full_daily_series(
    station_id: int | str,
    start_date: str = "2007-01-01",
    end_date: str | None = None,
    cache_dir: Path | None = None,
    timeout_sec: int = 30,
    force_refresh: bool = False,
) -> tuple[Path | None, list[dict[str, Any]]]:
    """Descarga y guarda en caché local la serie diaria completa de una estación REM.

    Si ya existe en caché (rem_{id}_diaria_completa.csv o archivo histórico en data/rem_sanluis/),
    la reutiliza sin realizar peticiones de red salvo que force_refresh=True.
    Retorna (ruta_archivo_cache, lista_de_registros).
    """
    st_id = str(station_id).strip()
    cdir = cache_dir or CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    cache_file = cdir / f"rem_{st_id}_diaria_completa.csv"

    if not force_refresh and cache_file.exists():
        try:
            recs = parse_rem_csv(cache_file.read_bytes())
            if recs:
                return cache_file, recs
        except Exception as exc:
            logger.warning("No se pudo leer caché completo REM %s: %s", cache_file, exc)

    # También revisar si existe serie diaria consolidada en data/rem_sanluis/
    if not force_refresh:
        rem_dir = DATA_DIR / "rem_sanluis"
        if rem_dir.exists():
            for p in sorted(rem_dir.glob(f"rem_{st_id}_diaria_*.csv")):
                try:
                    recs = parse_rem_csv(p.read_bytes())
                    if recs:
                        return p, recs
                except Exception as exc:
                    logger.warning("No se pudo leer archivo histórico REM %s: %s", p, exc)
                    continue

    e_str = end_date or date.today().isoformat()
    s_clean = start_date.replace("-", "")
    e_clean = e_str.replace("-", "")
    url = f"{BASE_URL_CSV}?tipo=Mensual&estacion={st_id}&fechaDesde={s_clean}&fechahasta={e_clean}"

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "RotaTerra-Agro/1.0 (Contacto agrometeorologico)",
                "Accept": "text/csv, application/csv",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            content = resp.read()
        records = parse_rem_csv(content)
        if not records:
            return None, []
        cache_file.write_bytes(content)
        return cache_file, records
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, []


def compute_station_gumbel_from_daily_series(
    station_id: int | str,
    records: list[dict[str, Any]] | None = None,
    raw_content: bytes | str | None = None,
    cache_dir: Path | None = None,
    min_years: int | None = None,
    return_periods: list[int] | None = None,
    fetch_missing: bool = False,
    station_name: str | None = None,
    distance_km: float = 0.0,
) -> dict[str, Any] | None:
    """Calcula máximos anuales y ajuste de Gumbel (EV1) para una estación REM.

    Requiere al menos min_years años calendario completos (por defecto
    SUPUESTO_REM_MIN_ANIOS_COMPLETOS_GUMBEL = 10). Si no alcanza el mínimo de años
    o no hay serie disponible, retorna None.
    """
    min_req = int(min_years) if min_years is not None else int(SUPUESTO_REM_MIN_ANIOS_COMPLETOS_GUMBEL.valor)

    if records is None and raw_content is not None:
        records = parse_rem_csv(raw_content)

    source_file: Path | None = None
    if records is None:
        st_id = str(station_id).strip()
        cdir = cache_dir or CACHE_DIR
        cache_file = cdir / f"rem_{st_id}_diaria_completa.csv"
        if cache_file.exists():
            source_file = cache_file
            records = parse_rem_csv(cache_file.read_bytes())
        else:
            rem_dir = DATA_DIR / "rem_sanluis"
            if rem_dir.exists():
                for p in sorted(rem_dir.glob(f"rem_{st_id}_diaria_*.csv")):
                    source_file = p
                    records = parse_rem_csv(p.read_bytes())
                    break
        if records is None and fetch_missing:
            source_file, records = fetch_and_cache_rem_full_daily_series(
                station_id=station_id,
                cache_dir=cache_dir,
            )

    if not records:
        return None

    annual_maxima = extract_annual_maxima_from_records(records)
    if len(annual_maxima) < min_req:
        return None

    series_pp = [m["precipitacion_maxima_diaria_mm"] for m in annual_maxima]
    milimetros = fit_gumbel_moments(series_pp, return_periods=return_periods or [2, 10, 25, 50])

    if station_name is None:
        try:
            stations = load_rem_stations()
            st_match = next((s for s in stations if str(s.get("id")) == str(station_id)), None)
            station_name = st_match["name"] if st_match else f"Estación {station_id}"
        except FileNotFoundError:
            station_name = f"Estación {station_id}"

    start_y = annual_maxima[0]["anio"]
    end_y = annual_maxima[-1]["anio"]
    return {
        "station_id": int(station_id),
        "station_name": station_name,
        "distance_km": round(distance_km, 1),
        "method": "Gumbel (Método de Momentos)",
        "n_anios_completos": len(annual_maxima),
        "periodo_anios": f"{start_y}–{end_y}",
        "milimetros": milimetros,
        "maximos_anuales": annual_maxima,
        "cache_path": str(source_file) if source_file else None,
        "attribution": REM_ATTRIBUTION,
        "source_citation": (
            f"{REM_ATTRIBUTION}. "
            f"Ajuste Gumbel sobre {len(annual_maxima)} años completos ({start_y}–{end_y})."
        ),
    }


def compute_all_stations_gumbel(
    stations: list[dict[str, Any]] | None = None,
    cache_dir: Path | None = None,
    min_years: int | None = None,
    fetch_missing: bool = False,
) -> dict[int, dict[str, Any]]:
    """Calcula el ajuste de Gumbel para todas las estaciones REM que posean ≥ 10 años completos."""
    st_list = stations if stations is not None else load_rem_stations()
    results: dict[int, dict[str, Any]] = {}
    for st in st_list:
        st_id = int(st["id"])
        res = compute_station_gumbel_from_daily_series(
            station_id=st_id,
            cache_dir=cache_dir,
            min_years=min_years,
            fetch_missing=fetch_missing,
            station_name=st.get("name"),
        )
        if res is not None:
            results[st_id] = res
    return results


def get_rem_return_periods_for_station(
    station_id: int | str,
    distance_km: float = 0.0,
) -> dict[str, Any] | None:
    """Calcula las recurrencias T2..T50 para una estación REM si posee serie histórica observada.

    Prioriza la tabla consolidada de máximos anuales (rem_maximos_anuales_estacion{id}.csv)
    y luego cualquier serie diaria completa en caché con al menos 10 años completos.
    Si no se dispone de la serie histórica empírica de la estación, retorna None ("sin datos").
    """
    rows = load_rem_annual_maxima_station(station_id)
    if not rows:
        return compute_station_gumbel_from_daily_series(
            station_id=station_id,
            distance_km=distance_km,
            fetch_missing=False,
        )

    stations = load_rem_stations()
    st_match = next((s for s in stations if str(s.get("id")) == str(station_id)), None)
    st_name = st_match["name"] if st_match else f"Estación {station_id}"

    series_pp = [r["precipitacion_mm"] for r in rows]
    milimetros = fit_gumbel_moments(series_pp, return_periods=[2, 10, 25, 50])

    return {
        "station_id": int(station_id),
        "station_name": st_name,
        "distance_km": round(distance_km, 1),
        "method": "Gumbel (Método de Momentos)",
        "milimetros": milimetros,
        "attribution": REM_ATTRIBUTION,
        "source_citation": (
            f"{REM_ATTRIBUTION}. "
            f"Ajuste Gumbel sobre serie observada de {len(series_pp)} años ({rows[0]['anio']}–{rows[-1]['anio']}). "
            f"Descarga oficial: 2026-11-25."
        ),
    }


def get_rem_return_periods(lon: float, lat: float) -> dict[str, Any] | None:
    """Determina los períodos de retorno REM para las coordenadas del lote si hay estación cercana con serie observada.

    Si la estación más cercana no está en rango (< 40 km) o no posee serie anual descargada, retorna None.
    """
    nearest = find_nearest_rem_station(lon, lat)
    if not nearest.get("in_range"):
        return None

    st_id = nearest["id"]
    return get_rem_return_periods_for_station(st_id, distance_km=nearest["distance_km"])

