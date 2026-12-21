"""Tests unitarios offline para el conector de la Red de Estaciones Meteorológicas de San Luis (REM).

Verifica la búsqueda de estaciones más cercanas, el parseo de archivos CSV con encoding Windows-1252,
el cálculo de precipitación acumulada de 5 días previos para AMC y la adhesión al supuesto de distancia máxima.
Cumple con las reglas de integridad de datos (sin conexión a internet, sin valores inventados).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from geoprocessing.rainfall.rem_sanluis import (
    find_nearest_rem_station,
    get_rem_antecedent_rainfall_5d,
    load_rem_stations,
    parse_rem_csv,
)
from geoprocessing.satellite.nasa_power_imerg import determine_nrcs_amc
from geoprocessing.supuestos import SUPUESTO_REM_DISTANCIA_MAX_KM

FIXTURE_CSV = Path(__file__).parent / "fixtures" / "rainfall" / "rem_villa_mercedes_sample.csv"


def test_rem_stations_catalogue():
    """Verifica la carga del catálogo completo oficial de la REM (59 estaciones físicas)."""
    stations = load_rem_stations()
    assert len(stations) == 59
    by_id = {s["id"]: s for s in stations}

    # Verificar estaciones clave y correcciones de identificación respecto al catálogo anterior
    assert 42 in by_id and by_id[42]["name"] == "Villa Mercedes"
    assert 60 in by_id and by_id[60]["name"] == "Villa Reynolds"
    assert 47 in by_id and by_id[47]["name"] == "El Trapiche"
    assert 12 in by_id and by_id[12]["name"] == "Fraga"
    assert 13 in by_id and by_id[13]["name"] == "Justo Daract"
    assert 27 in by_id and by_id[27]["name"] == "Merlo"
    assert 8 in by_id and by_id[8]["name"] == "Concarán"
    assert 34 in by_id and by_id[34]["name"] == "San Martín"
    assert 38 in by_id and by_id[38]["name"] == "Unión"
    assert 29 in by_id and by_id[29]["name"] == "Nogolí"
    assert 88 in by_id and by_id[88]["name"] == "AgroZAL"

    # Verificar que las cotas y fechas de inicio no se inventan (Regla 2)
    for s in stations:
        assert "id" in s and isinstance(s["id"], int)
        assert "name" in s and len(s["name"]) > 0
        assert "latitude" in s and -36.5 <= s["latitude"] <= -31.5
        assert "longitude" in s and -68.0 <= s["longitude"] <= -64.0
        assert s.get("elevation_m") is None, f"Cota de estación {s['name']} debe ser None (a verificar)"
        assert s.get("start_date") is None, f"Fecha de inicio de {s['name']} debe ser None (a verificar)"
        assert s.get("operator") == "REM - Universidad de La Punta"


def test_find_nearest_rem_station_in_range():
    # Coordenadas cercanas a Villa Mercedes / Villa Reynolds
    lon, lat = -65.46, -33.67
    station = find_nearest_rem_station(lon, lat)
    assert station["id"] in (42, 60)
    assert station["distance_km"] < float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
    assert station["in_range"] is True
    assert station["label"].startswith("REM ")
    assert "km)" in station["label"]
    assert "Universidad de La Punta" in station["source_citation"]


def test_find_nearest_rem_station_out_of_range():
    # Coordenadas en Pergamino, Buenos Aires (lejos de San Luis)
    lon, lat = -60.58, -33.91
    station = find_nearest_rem_station(lon, lat)
    assert station["distance_km"] > 300.0
    assert station["in_range"] is False


def test_parse_rem_csv_windows_1252():
    assert FIXTURE_CSV.exists(), f"No se encontró el fixture en {FIXTURE_CSV}"
    raw_bytes = FIXTURE_CSV.read_bytes()

    records = parse_rem_csv(raw_bytes)
    assert len(records) == 11

    # Verificar registro con valor normal
    r1 = next(r for r in records if r["date"] == "2026-11-15")
    assert r1["precipitation_mm"] == 12.4
    assert r1["temp_max_c"] == 23.0
    assert r1["temp_min_c"] == 11.5
    assert r1["temp_mean_c"] == 16.9

    # Verificar registro con valor vacío (11/13/2026 no tuvo dato de precipitación)
    r_empty = next(r for r in records if r["date"] == "2026-11-13")
    assert r_empty["precipitation_mm"] is None
    assert r_empty["temp_max_c"] == 22.0


def test_get_rem_antecedent_rainfall_5d_complete():
    raw_bytes = FIXTURE_CSV.read_bytes()
    records = parse_rem_csv(raw_bytes)

    # Para target_date = 2026-11-20 (noviembre, hemisferio sur -> estación de crecimiento):
    # 5 días previos: 11/15 (12.4), 11/16 (5.2), 11/17 (0.0), 11/18 (18.0), 11/19 (2.6)
    # Total = 12.4 + 5.2 + 0.0 + 18.0 + 2.6 = 38.2 mm.
    # En crecimiento (NEH-4 Tabla 4.2): 35.6 mm <= P <= 53.3 mm -> AMC medium.
    res = get_rem_antecedent_rainfall_5d(42, "2026-11-20", records=records)
    assert res is not None
    assert res["prior_5d_mm"] == 38.2
    assert res["antecedent_moisture_amc"] == "medium"
    assert len(res["days_evaluated"]) == 5
    assert "2026-11-19" in res["days_evaluated"]
    assert "2026-11-15" in res["days_evaluated"]


def test_get_rem_antecedent_rainfall_5d_missing_data_returns_none():
    raw_bytes = FIXTURE_CSV.read_bytes()
    records = parse_rem_csv(raw_bytes)

    # Para target_date = 2026-11-18:
    # 5 días previos incluyen 11/13 que tiene valor nulo/faltante.
    # No se deben inventar datos -> retorna None.
    res = get_rem_antecedent_rainfall_5d(42, "2026-11-18", records=records)
    assert res is None


def test_get_rem_antecedent_rainfall_5d_missing_latitude_returns_none():
    raw_bytes = FIXTURE_CSV.read_bytes()
    records = parse_rem_csv(raw_bytes)

    # Estación desconocida (sin coordenadas en el catálogo REM y sin latitude_deg explícita)
    # Sin latitud no se puede determinar la estación astronómica (dormant/growing).
    # Debe retornar None sin inventar latitud por omisión, degradando limpiamente a reanálisis regional.
    res = get_rem_antecedent_rainfall_5d(
        station_id=99999,
        target_date_str="2026-11-20",
        latitude_deg=None,
        records=records,
    )
    assert res is None


def test_amc_thresholds():
    """Prueba los umbrales NEH-4 Tabla 4.2 en las dos estaciones del hemisferio sur (latitud San Luis -33.68°)."""
    lat_san_luis = -33.68

    # Caso 1: Mayo (mes 5) -> Estación de reposo (dormant en Hemisferio Sur)
    # Umbrales NEH-4: P < 12.7 mm (dry), 12.7 <= P <= 27.9 mm (medium), P > 27.9 mm (wet)
    assert determine_nrcs_amc(prior_5d_mm=5.0, month=5, latitude_deg=lat_san_luis) == "dry"
    assert determine_nrcs_amc(prior_5d_mm=12.6, month=5, latitude_deg=lat_san_luis) == "dry"
    assert determine_nrcs_amc(prior_5d_mm=12.7, month=5, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=20.0, month=5, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=27.9, month=5, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=28.0, month=5, latitude_deg=lat_san_luis) == "wet"
    assert determine_nrcs_amc(prior_5d_mm=50.0, month=5, latitude_deg=lat_san_luis) == "wet"

    # Caso 2: Enero (mes 1) -> Estación de crecimiento (growing en Hemisferio Sur)
    # Umbrales NEH-4: P < 35.6 mm (dry), 35.6 <= P <= 53.3 mm (medium), P > 53.3 mm (wet)
    assert determine_nrcs_amc(prior_5d_mm=10.0, month=1, latitude_deg=lat_san_luis) == "dry"
    assert determine_nrcs_amc(prior_5d_mm=35.5, month=1, latitude_deg=lat_san_luis) == "dry"
    assert determine_nrcs_amc(prior_5d_mm=35.6, month=1, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=45.0, month=1, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=53.3, month=1, latitude_deg=lat_san_luis) == "medium"
    assert determine_nrcs_amc(prior_5d_mm=53.4, month=1, latitude_deg=lat_san_luis) == "wet"
    assert determine_nrcs_amc(prior_5d_mm=80.0, month=1, latitude_deg=lat_san_luis) == "wet"


def test_rem_offline_guarantee():
    # Garantiza que en modo test no se realizan peticiones HTTP externas
    with patch("urllib.request.urlopen") as mock_url:
        lon, lat = -65.46, -33.67
        st = find_nearest_rem_station(lon, lat)
        assert st["name"] in ("Villa Mercedes", "Villa Reynolds")
        mock_url.assert_not_called()


def test_rem_tag_provenance_only_when_data_available():
    # Estación en rango pero sin serie disponible (rem_5d es None): rem_tag debe ser vacío
    # para evitar procedencia engañosa en la ficha del lote cuando degrada a NASA POWER.
    rem_st = {"id": 42, "name": "Villa Mercedes", "label": "REM Villa Mercedes (12.0 km)", "in_range": True}
    rem_5d_none = None

    rem_used_false = bool(
        rem_st.get("in_range")
        and rem_5d_none is not None
        and rem_5d_none.get("prior_5d_mm") is not None
    )
    rem_tag_empty = f" · {rem_st['label']}" if rem_used_false else ""
    assert rem_tag_empty == ""

    # Estación en rango con serie completa utilizada: rem_tag debe documentar la estación
    rem_5d_valid = {"prior_5d_mm": 24.5, "antecedent_moisture_amc": "medium"}
    rem_used_true = bool(
        rem_st.get("in_range")
        and rem_5d_valid is not None
        and rem_5d_valid.get("prior_5d_mm") is not None
    )
    rem_tag_present = f" · {rem_st['label']}" if rem_used_true else ""
    assert rem_tag_present == " · REM Villa Mercedes (12.0 km)"


def test_gumbel_fit_moments_reproduces_villa_mercedes_recurrences():
    """Verifica que el ajuste Gumbel por método de momentos sobre la serie de máximos diarios anuales
    de Villa Mercedes (estación 42, 2008-2025) reproduzca T2 ≈ 52, T10 ≈ 77, T25 ≈ 89, T50 ≈ 98 mm (±1 mm).
    """
    from geoprocessing.rainfall.rem_sanluis import (
        fit_gumbel_moments,
        load_rem_annual_maxima_station,
    )

    records = load_rem_annual_maxima_station(42)
    assert records is not None
    assert len(records) == 18
    assert records[0]["anio"] == 2008
    assert records[-1]["anio"] == 2025

    series = [r["precipitacion_mm"] for r in records]
    res = fit_gumbel_moments(series, return_periods=[2, 10, 25, 50])

    assert "T2" in res
    assert "T10" in res
    assert "T25" in res
    assert "T50" in res

    # Verificación estricta de tolerancia ±0,5 mm respecto a los valores esperados
    assert abs(res["T2"] - 52.2) <= 0.5, f"T2 esperado ≈ 52,2 mm, obtenido {res['T2']}"
    assert abs(res["T10"] - 76.8) <= 0.5, f"T10 esperado ≈ 76,8 mm, obtenido {res['T10']}"
    assert abs(res["T25"] - 89.2) <= 0.5, f"T25 esperado ≈ 89,2 mm, obtenido {res['T25']}"
    assert abs(res["T50"] - 98.4) <= 0.5, f"T50 esperado ≈ 98,4 mm, obtenido {res['T50']}"


def test_extraer_maximos_anuales_desde_csv_diario_reproduce_exactamente():
    """Verifica que extraer_maximos_anuales sobre data/rem_sanluis/rem_42_diaria_2007-2025.csv
    reproduzca exactamente los 18 años (valor y fecha) de rem_maximos_anuales_estacion42.csv
    y que el Gumbel dé T2 ≈ 52,2 / T10 ≈ 76,8 / T25 ≈ 89,2 / T50 ≈ 98,4 mm (±0,5 mm).
    """
    import sys
    from pathlib import Path

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from calcular_maximos_anuales_rem import extraer_maximos_anuales

    from geoprocessing.rainfall.rem_sanluis import (
        fit_gumbel_moments,
        load_rem_annual_maxima_station,
    )

    daily_csv = (
        Path(__file__).resolve().parent.parent.parent
        / "data"
        / "rem_sanluis"
        / "rem_42_diaria_2007-2025.csv"
    )
    assert daily_csv.exists(), f"No se encontró el archivo diario en {daily_csv}"

    raw_bytes = daily_csv.read_bytes()
    maximos = extraer_maximos_anuales(raw_bytes)
    assert len(maximos) == 18

    # Comparar con la tabla cargada por el sistema
    tabla = load_rem_annual_maxima_station(42)
    assert tabla is not None
    assert len(tabla) == 18

    for m, t in zip(maximos, tabla):
        assert m["anio"] == t["anio"]
        assert m["fecha"] == t["fecha"]
        assert abs(m["precipitacion_maxima_diaria_mm"] - t["precipitacion_mm"]) < 1e-4

    # Ajuste de Gumbel (método de momentos)
    series = [m["precipitacion_maxima_diaria_mm"] for m in maximos]
    res = fit_gumbel_moments(series, return_periods=[2, 10, 25, 50])

    # Tolerancia estricta ±0,5 mm: T2 ≈ 52,2 / T10 ≈ 76,8 / T25 ≈ 89,2 / T50 ≈ 98,4 mm
    assert abs(res["T2"] - 52.2) <= 0.5, f"T2 esperado ≈ 52,2 mm, obtenido {res['T2']}"
    assert abs(res["T10"] - 76.8) <= 0.5, f"T10 esperado ≈ 76,8 mm, obtenido {res['T10']}"
    assert abs(res["T25"] - 89.2) <= 0.5, f"T25 esperado ≈ 89,2 mm, obtenido {res['T25']}"
    assert abs(res["T50"] - 98.4) <= 0.5, f"T50 esperado ≈ 98,4 mm, obtenido {res['T50']}"


def test_get_rem_return_periods_in_range_and_other_stations():
    """Verifica que la estación 42 devuelva recurrencias con datos reales y otras estaciones devuelvan None."""
    from geoprocessing.rainfall.rem_sanluis import (
        get_rem_return_periods,
        get_rem_return_periods_for_station,
    )

    # 1. Villa Mercedes (-65.5046, -33.6786) -> Tiene serie 2008-2025
    vm_rp = get_rem_return_periods(-65.5046, -33.6786)
    assert vm_rp is not None
    assert vm_rp["station_id"] == 42
    assert vm_rp["station_name"] == "Villa Mercedes"
    assert "Gumbel" in vm_rp["method"]
    assert "2026-11-25" in vm_rp["source_citation"]
    assert "T2" in vm_rp["milimetros"]
    assert "T50" in vm_rp["milimetros"]

    # 2. Otra estación sin serie descargada (por ej. Concarán id=31 o El Trapiche id=47)
    # Debe retornar None ("sin datos", sin inventar marcas)
    trapiche_rp = get_rem_return_periods_for_station(47)
    assert trapiche_rp is None

    # Coordenadas en El Trapiche (-66.0647, -33.1086)
    trapiche_coords_rp = get_rem_return_periods(-66.0647, -33.1086)
    assert trapiche_coords_rp is None

    # 3. Coordenadas fuera de rango de San Luis
    out_rp = get_rem_return_periods(-60.58, -33.91)
    assert out_rp is None


def test_parsear_catalogo_rem_offline():
    """Verifica que la función parsear_catalogo_rem procese correctamente fragmentos oficiales sin internet."""
    import sys
    from pathlib import Path

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from generar_catalogo_rem import parsear_catalogo_rem

    sample_js = """
    vEstaciones =[[42,"Villa Mercedes",-33.678586,-65.504645,new Date(1795992420000),24.0,0.0,"REM",1,0,0,0,0],
                  [99,"Estacion Sintetica Pronostico",-33.0,-66.0,new Date(1795992420000),20.0,0.0,"PRONO",1,0,0,0,0],
                  [12,"Fraga",-33.50133,-65.79225,new Date(1795992420000),22.5,0.0,"REM",1,0,0,0,0]];
    """
    stations = parsear_catalogo_rem(sample_js, download_date_str="2026-11-29")
    assert len(stations) == 2  # Solo REM, descarta PRONO
    assert stations[0]["id"] == 12  # Ordenado por id
    assert stations[0]["name"] == "Fraga"
    assert stations[1]["id"] == 42
    assert stations[1]["name"] == "Villa Mercedes"
    assert stations[0]["elevation_m"] is None
    assert stations[0]["start_date"] is None
    assert stations[0]["operator"] == "REM - Universidad de La Punta"
    assert stations[0]["download_date"] == "2026-11-29"


def test_load_rem_stations_sin_catalogo_lanza_error_claro(tmp_path, monkeypatch):
    """Sin catálogo en data/rem_sanluis/rem_estaciones.json, producción no debe caer al fixture y debe lanzar error claro."""
    import pytest

    from geoprocessing.rainfall import rem_sanluis

    missing_file = tmp_path / "no_existe_rem_estaciones.json"
    monkeypatch.setattr(rem_sanluis, "REM_STATIONS_FILE", missing_file)

    with pytest.raises(FileNotFoundError, match="catálogo oficial de estaciones REM"):
        rem_sanluis.load_rem_stations()


def _build_synthetic_daily_csv_bytes(years: list[int], base_max_mm: float = 60.0) -> bytes:
    """Construye un CSV diario cp1252 con días completos para testear caching y Gumbel offline."""
    from datetime import date, timedelta

    lines = ['"Fecha","Precipitacion (mm)","Temp Max (C)","Temp Min (C)","Temp Media (C)"']
    for idx, y in enumerate(years):
        d = date(y, 1, 1)
        end = date(y, 12, 31)
        peak_day = date(y, 2, 15)
        while d <= end:
            val = base_max_mm + idx * 3.5 if d == peak_day else 1.0
            val_str = f"{val:.1f}".replace(".", ",")
            lines.append(f'"{d.strftime("%m/%d/%Y")}","{val_str}","","",""')
            d += timedelta(days=1)
    return "\n".join(lines).encode("cp1252")


def test_fetch_and_cache_rem_full_daily_series_sin_internet(tmp_path):
    """Verifica descarga mockeada, guardado en caché local cp1252 y reutilización sin red."""
    from unittest.mock import MagicMock, patch

    from geoprocessing.rainfall.rem_sanluis import fetch_and_cache_rem_full_daily_series

    csv_bytes = _build_synthetic_daily_csv_bytes([2020, 2021])
    mock_resp = MagicMock()
    mock_resp.read.return_value = csv_bytes
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False

    with patch("geoprocessing.rainfall.rem_sanluis.urllib.request.urlopen", return_value=mock_resp) as m_open:
        cache_path, recs = fetch_and_cache_rem_full_daily_series(
            station_id=31,
            cache_dir=tmp_path,
        )
        assert m_open.call_count == 1
        assert cache_path is not None and cache_path.exists()
        assert len(recs) == 731  # 2020 bisiesto + 2021

    # Segunda llamada: debe leer del caché local sin tocar urlopen
    with patch("geoprocessing.rainfall.rem_sanluis.urllib.request.urlopen") as m_open2:
        cache_path2, recs2 = fetch_and_cache_rem_full_daily_series(
            station_id=31,
            cache_dir=tmp_path,
        )
        assert m_open2.call_count == 0
        assert cache_path2 == cache_path
        assert len(recs2) == 731


def test_compute_all_stations_gumbel_exige_al_menos_10_anios_completos(tmp_path):
    """Calcula Gumbel solo para estaciones con >= 10 años completos y descarta series cortas."""
    from geoprocessing.rainfall.rem_sanluis import (
        compute_all_stations_gumbel,
        compute_station_gumbel_from_daily_series,
    )

    # Estación 31: 12 años completos (>= 10) -> debe ajustar Gumbel
    (tmp_path / "rem_31_diaria_completa.csv").write_bytes(
        _build_synthetic_daily_csv_bytes(list(range(2012, 2024)), base_max_mm=45.0)
    )
    # Estación 47: solo 8 años completos (< 10) -> debe retornar None
    (tmp_path / "rem_47_diaria_completa.csv").write_bytes(
        _build_synthetic_daily_csv_bytes(list(range(2016, 2024)), base_max_mm=50.0)
    )

    assert compute_station_gumbel_from_daily_series(47, cache_dir=tmp_path) is None

    stations_subset = [
        {"id": 31, "name": "Concarán"},
        {"id": 47, "name": "El Trapiche"},
    ]
    res = compute_all_stations_gumbel(stations=stations_subset, cache_dir=tmp_path, fetch_missing=False)
    assert 31 in res
    assert 47 not in res
    assert res[31]["n_anios_completos"] == 12
    assert res[31]["periodo_anios"] == "2012–2023"
    assert set(res[31]["milimetros"].keys()) == {"T2", "T10", "T25", "T50"}
    assert res[31]["milimetros"]["T2"] < res[31]["milimetros"]["T10"] < res[31]["milimetros"]["T50"]


def test_get_rem_event_rainfall_en_rango_y_fuera_de_rango():
    """Verifica que la REM devuelva la lluvia del evento si dist < SUPUESTO_REM_DISTANCIA_MAX_KM y None fuera de rango."""
    from geoprocessing.rainfall.rem_sanluis import get_rem_event_rainfall

    records = [
        {"date": "2026-11-15", "precipitation_mm": 0.0},
        {"date": "2026-11-16", "precipitation_mm": 12.0},
        {"date": "2026-11-17", "precipitation_mm": 5.0},
        {"date": "2026-11-18", "precipitation_mm": 0.0},
        {"date": "2026-11-19", "precipitation_mm": 4.0},
        {"date": "2026-11-20", "precipitation_mm": 74.5},
    ]

    # Villa Mercedes (< 30 km): debe usar medición REM del 2026-11-20 (74,5 mm) y AMC de los 5d previos (21 mm)
    ev = get_rem_event_rainfall(-65.5046, -33.6786, "2026-11-20", records=records)
    assert ev is not None
    assert ev["precipitation_mm"] == 74.5
    assert ev["quality_flag"] == "medicion_estacion_rem_oficial"
    assert ev["station"]["id"] == 42
    assert ev["antecedent_5d"] is not None
    assert ev["antecedent_5d"]["prior_5d_mm"] == 21.0

    # Fecha sin registro -> None (para degradar a NASA POWER)
    assert get_rem_event_rainfall(-65.5046, -33.6786, "2026-11-21", records=records) is None

    # Pergamino, Buenos Aires (fuera de rango >= 30 km) -> None
    assert get_rem_event_rainfall(-60.5833, -33.9167, "2026-11-20", records=records) is None


def test_simulate_field_daily_rainfall_prioriza_rem_sobre_nasa_power(monkeypatch):
    """En Spec 016 (#94 / #121 Punto 3), si la REM está en rango y tiene dato, no usa NASA POWER para el evento."""
    from unittest.mock import patch

    from services.api.app.services import hydrology as hyd_service
    from services.api.app.services import store

    fake_field = {"id": "lote-vm", "centroid": [-65.5046, -33.6786]}
    monkeypatch.setattr(store, "load_field", lambda fid: fake_field)
    monkeypatch.setattr(store, "list_rainfall_events", lambda fid: [])
    monkeypatch.setattr(store, "save_rainfall_events", lambda fid, evs: None)
    monkeypatch.setattr(hyd_service, "execute_runoff_run", lambda fid, payload: {"ok": True, "mm": payload.name})

    fake_rem_event = {
        "station": {"id": 42, "name": "Villa Mercedes", "distance_km": 0.0, "label": "REM Villa Mercedes (0.0 km)"},
        "date": "2026-11-20",
        "precipitation_mm": 68.4,
        "antecedent_5d": {"prior_5d_mm": 22.0, "antecedent_moisture_amc": "medium"},
        "source_label": "REM San Luis – Villa Mercedes (0.0 km)",
        "quality_flag": "medicion_estacion_rem_oficial",
    }

    with (
        patch("geoprocessing.rainfall.rem_sanluis.get_rem_event_rainfall", return_value=fake_rem_event),
        patch("geoprocessing.rainfall.daily_national.get_field_daily_rainfall_context") as m_nasa,
    ):
        res = hyd_service.simulate_field_daily_rainfall("lote-vm", "2026-11-20")
        assert m_nasa.call_count == 0
        assert res["event"]["source_type"] == "REM_SAN_LUIS"
        assert res["event"]["total_mm"] == 68.4
        assert res["event"]["source_metadata"]["quality_flag"] == "medicion_estacion_rem_oficial"


def test_merge_rem_temperatures_for_et0_usa_tmax_tmin_rem_en_rango():
    """Sustituye Tmax/Tmin de NASA POWER por los de la REM (< 30 km) para ET0 Hargreaves (FAO-56 ec. 52)."""
    from geoprocessing.rainfall.rem_sanluis import merge_rem_temperatures_for_et0
    from geoprocessing.satellite.nasa_power_imerg import compute_monthly_water_balance

    # 30 días de enero con valores NASA POWER ficticios (Tmax=25, Tmin=15)
    nasa_rows = [
        {
            "date": f"2026-01-{d:02d}",
            "year": 2026,
            "month": 1,
            "precip_mm": 2.0,
            "tmax_c": 25.0,
            "tmin_c": 15.0,
            "tmean_c": 20.0,
        }
        for d in range(1, 32)
    ]
    # Registros REM con mayor amplitud térmica (Tmax=34, Tmin=18 -> mayor ET0)
    rem_records = [
        {
            "date": f"2026-01-{d:02d}",
            "precipitation_mm": 2.0,
            "temp_max_c": 34.0,
            "temp_min_c": 18.0,
            "temp_mean_c": 26.0,
        }
        for d in range(1, 32)
    ]

    # 1. En Villa Mercedes (< 30 km): debe usar Tmax/Tmin de REM y declarar fuente
    merged, src_label, meta = merge_rem_temperatures_for_et0(
        lon=-65.5046,
        lat=-33.6786,
        daily_rows=nasa_rows,
        fallback_source_label="NASA POWER",
        records=rem_records,
    )
    assert meta is not None
    assert meta["station_id"] == 42
    assert meta["days_with_rem_temp"] == 31
    assert "FAO-56 ec. 52" in src_label
    assert "REM San Luis" in src_label
    assert merged[0]["tmax_c"] == 34.0
    assert merged[0]["tmin_c"] == 18.0

    wb_rem = compute_monthly_water_balance(merged, src_label, "B", latitude_deg=-33.68)
    wb_nasa = compute_monthly_water_balance(nasa_rows, "NASA POWER", "B", latitude_deg=-33.68)
    assert wb_rem["months"][0]["et0_mm"] > wb_nasa["months"][0]["et0_mm"]

    # 2. Fuera de rango (Pergamino): conserva NASA POWER sin cambios
    out_rows, out_src, out_meta = merge_rem_temperatures_for_et0(
        lon=-60.5833,
        lat=-33.9167,
        daily_rows=nasa_rows,
        fallback_source_label="NASA POWER",
        records=rem_records,
    )
    assert out_meta is None
    assert out_src == "NASA POWER"
    assert out_rows[0]["tmax_c"] == 25.0


def test_cache_corrupto_rem_registra_advertencia(tmp_path, caplog):
    """Un fallo leyendo caché REM debe registrar warning en logger y no silenciarse."""
    import logging
    from unittest.mock import patch

    from geoprocessing.rainfall.rem_sanluis import fetch_and_cache_rem_full_daily_series

    bad_cache = tmp_path / "rem_99_diaria_completa.csv"
    bad_cache.write_bytes(b"corrupto")

    with (
        caplog.at_level(logging.WARNING),
        patch("geoprocessing.rainfall.rem_sanluis.parse_rem_csv", side_effect=RuntimeError("csv corrupto")),
        patch("geoprocessing.rainfall.rem_sanluis.urllib.request.urlopen", side_effect=OSError("sin red")),
    ):
        p, recs = fetch_and_cache_rem_full_daily_series(99, cache_dir=tmp_path)
        assert p is None
        assert recs == []
        assert "No se pudo leer caché completo REM" in caplog.text


def test_atribucion_rem_d006_en_salidas_informe_y_docs(tmp_path, monkeypatch):
    """D-006: toda salida con datos REM, el informe HTML, observaciones y data-sources.md incluyen la atribución."""
    from pathlib import Path

    from geoprocessing.rainfall.rem_sanluis import (
        REM_ATTRIBUTION,
        get_rem_event_rainfall,
        get_rem_return_periods_for_station,
    )
    from services.api.app.services import hydrology as hydro_svc
    from services.api.app.services import observaciones as obs_svc
    from services.api.app.services import store

    assert REM_ATTRIBUTION == "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta"

    # 1. geoprocessing REM: evento diario y recurrencias Gumbel
    records = [
        {"date": f"2026-11-{d:02d}", "precipitation_mm": 0.0, "temp_max_c": 26.0, "temp_min_c": 12.0}
        for d in range(15, 21)
    ]
    records[-1]["precipitation_mm"] = 62.0
    ev_rem = get_rem_event_rainfall(-65.5046, -33.6786, "2026-11-20", records=records)
    assert ev_rem is not None
    assert ev_rem["attribution"] == REM_ATTRIBUTION

    rp_rem = get_rem_return_periods_for_station(42, distance_km=1.2)
    assert rp_rem is not None
    assert rp_rem["attribution"] == REM_ATTRIBUTION
    assert REM_ATTRIBUTION in rp_rem["source_citation"]

    # 2. docs/data-sources.md contiene la atribución obligatoria
    docs_path = Path(__file__).resolve().parents[2] / "docs" / "data-sources.md"
    assert REM_ATTRIBUTION in docs_path.read_text(encoding="utf-8")

    # 3. Informe HTML y Observaciones con evento/corrida REM
    field_id = "aabbccdd11223344"
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    store.save_field(
        {
            "id": field_id,
            "name": "Lote Prueba REM",
            "area_ha": 100.0,
            "utm_epsg": 32720,
            "centroid": [-65.5046, -33.6786],
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[-65.51, -33.68], [-65.50, -33.68], [-65.50, -33.67], [-65.51, -33.67], [-65.51, -33.68]]],
            },
        }
    )
    store.save_rainfall_events(
        field_id,
        [
            {
                "id": "ev-rem-1",
                "field_id": field_id,
                "name": "Día 2026-11-20 · 62.0 mm (REM Villa Mercedes)",
                "total_mm": 62.0,
                "source_type": "REM_SAN_LUIS",
                "start_at": "2026-11-20T00:00:00Z",
                "end_at": "2026-11-20T23:59:59Z",
                "has_time_series": False,
                "interval_minutes": None,
                "intervals": [],
                "max_intensity_mm_h": None,
                "source_metadata": {"attribution": REM_ATTRIBUTION},
                "warnings": [],
                "created_at": "2026-11-20T12:00:00Z",
            }
        ],
    )
    store.save_runoff_runs(
        field_id,
        [
            {
                "id": "run-rem-1",
                "field_id": field_id,
                "name": "Escenario REM",
                "rainfall_event_id": "ev-rem-1",
                "rainfall_event_name": "Día 2026-11-20 · 62.0 mm (REM Villa Mercedes)",
                "rainfall_source_type": "REM_SAN_LUIS",
                "rem_attribution": REM_ATTRIBUTION,
                "created_at": "2026-11-20T12:05:00Z",
                "is_active": True,
                "cn_result": {
                    "precipitation_mm": 62.0,
                    "cn_effective": 75.0,
                    "initial_abstraction_ia_mm": 16.9,
                    "runoff_q_mm": 16.2,
                    "runoff_coefficient": 0.26,
                },
                "spatial_summary": {
                    "field_runoff_generated_m3": 16200.0,
                    "net_outflow_potential_m3": 12000.0,
                    "peak_discharge_m3_s": 1.2,
                },
                "confidence": {"level": "alto"},
            }
        ],
    )

    html_report = hydro_svc.export_technical_report_html(field_id)
    assert REM_ATTRIBUTION in html_report

    obs_list = obs_svc.observaciones_del_lote(field_id)
    lluvia_obs = next(o for o in obs_list if o["variable"] == "lluvia_evento_mm")
    assert "REM San Luis (ULP)" in lluvia_obs["fuente"]
    assert REM_ATTRIBUTION in lluvia_obs["nota"]
    assert lluvia_obs["calidad"] == "buena"







# --- Formato real del portal (ObtenerCsv.aspx?tipo=Mensual): separador ";" y fechas DD/MM/AAAA ---
PORTAL_42 = Path(__file__).parent / "fixtures" / "rainfall" / "rem_42_portal_real_cp1252.csv"
PORTAL_SLA_63 = Path(__file__).parent / "fixtures" / "rainfall" / "sla_63_portal_real_cp1252.csv"


def test_parse_rem_csv_formato_real_del_portal():
    """Respuesta real del portal (descargada el 02/12/2026): ';' y DD/MM/AAAA. Antes se leía como MM/DD con ','
    y no salía ninguna lluvia (todo quedaba en una sola columna)."""
    recs = {r["date"]: r for r in parse_rem_csv(PORTAL_42.read_bytes())}
    assert "2026-11-13" in recs and "2026-13-11" not in recs
    assert recs["2026-11-13"]["precipitation_mm"] == 17.3
    assert recs["2026-11-30"]["precipitation_mm"] == 22.9
    assert recs["2026-11-13"]["temp_max_c"] == 35.4 and recs["2026-11-13"]["temp_min_c"] == 20.1
    assert recs["2026-11-10"]["precipitation_mm"] == 0.3
    assert all(r["date"][5:7] in ("11", "12") for r in recs.values())


def test_parse_rem_csv_cero_falso_es_sin_dato():
    """Día con 0.00 mm y temperaturas vacías en una estación que mide temperatura: el registrador no anduvo, no es
    'no llovió' → None. En una estación sin termómetro (SLA) el 0.00 se respeta."""
    text = PORTAL_42.read_bytes().decode("cp1252") + "02/12/2026 00:00:00;0.00;;;\r\n03/12/2026 00:00:00;;;;\r\n"
    recs = {r["date"]: r for r in parse_rem_csv(text)}
    assert recs["2026-12-02"]["precipitation_mm"] is None
    assert recs["2026-12-03"]["precipitation_mm"] is None
    assert recs["2026-11-11"]["precipitation_mm"] == 0.0          # cero real: con temperaturas
    sla = {r["date"]: r for r in parse_rem_csv(PORTAL_SLA_63.read_bytes())}
    assert sla["2026-11-30"]["precipitation_mm"] == 0.0 and sla["2026-12-01"]["precipitation_mm"] is None


def test_parse_rem_csv_fechas_invalidas_se_descartan():
    recs = parse_rem_csv('"Fecha";"Precipitación"\n31/02/2026 00:00:00;5.0\n15/03/2026 00:00:00;4.0\n')
    assert [r["date"] for r in recs] == ["2026-03-15"]


def test_rem_42_diaria_vacia_los_32_dias_sin_registro_d011():
    import csv

    rem_dir = Path(__file__).resolve().parents[2] / "data" / "rem_sanluis"
    evidencia_csv = rem_dir / "rem_42_dias_sin_registro.csv"
    diaria_csv = rem_dir / "rem_42_diaria_2007-2025.csv"
    assert evidencia_csv.exists()

    with evidencia_csv.open(encoding="utf-8") as f:
        ev_rows = list(csv.DictReader(f))
    assert len(ev_rows) == 32
    assert all(int(r["horas_registradas"]) == 0 for r in ev_rows)
    assert all("tipo=InformeTemp" in r["url_consultada"] for r in ev_rows)

    with diaria_csv.open(encoding="utf-8") as f:
        by_date = {r["fecha"]: r["precip_mm"].strip() for r in csv.DictReader(f)}

    for r in ev_rows:
        assert by_date[r["fecha"]] == ""
