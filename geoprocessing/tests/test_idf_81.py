"""Tests offline para curvas IDF horarias REM San Luis (#81)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from geoprocessing.rainfall.idf import (
    REM_DATA_DIR,
    compute_regional_index_flood_idf,
    compute_station_idf,
    extract_annual_maxima_durations,
    fit_gumbel_with_ci_and_ks,
    get_rem_idf_for_location,
    parse_rem_hourly_csv,
)


def test_parse_rem_hourly_csv_reconstructs_cumulative_pphora(tmp_path: Path):
    h_csv = tmp_path / "hourly.csv"
    h_csv.write_text(
        "fecha_hora,precip_mm\n"
        "2024-02-04T00:00:00,0.00\n"
        "2024-02-04T01:00:00,10.00\n"
        "2024-02-04T02:00:00,25.50\n"
        "2024-02-04T03:00:00,0.00\n"
        "2024-02-04T04:00:00,4.00\n",
        encoding="utf-8",
    )
    inc, _ = parse_rem_hourly_csv(h_csv)
    vals = [v for _, v in inc]
    assert vals == [0.0, 10.0, 15.5, 0.0, 4.0]


def test_extract_annual_maxima_applies_20h_and_d011_rules():
    # Construir 1 año completo (2023) con un día válido de 24 h (lluvia 50 mm)
    # y un día con solo 10 h (< 20 h) con lluvia 99 mm (debe ignorarse),
    # además de un día marcado como D-011 None (debe ignorarse).
    start = datetime(2023, 1, 1, 0, 0, 0)
    series: list[tuple[datetime, float | None]] = []
    daily_valid: dict[str, float | None] = {}
    for day_idx in range(365):
        day_dt = start + timedelta(days=day_idx)
        day_str = day_dt.strftime("%Y-%m-%d")
        if day_idx == 10:
            # Día con solo 10 horas válidas -> excluido por < 20 h
            daily_valid[day_str] = 99.0
            for h in range(24):
                series.append((day_dt + timedelta(hours=h), 9.9 if h < 10 else None))
        elif day_idx == 20:
            # Día marcado como cero falso D-011 -> excluido
            daily_valid[day_str] = None
            for h in range(24):
                series.append((day_dt + timedelta(hours=h), 0.0))
        elif day_idx == 30:
            # Día válido de 24 h con pico de 50 mm en 2 h
            daily_valid[day_str] = 50.0
            for h in range(24):
                val = 25.0 if h in (5, 6) else 0.0
                series.append((day_dt + timedelta(hours=h), val))
        else:
            daily_valid[day_str] = 0.0
            for h in range(24):
                series.append((day_dt + timedelta(hours=h), 0.0))

    res = extract_annual_maxima_durations(series, daily_valid=daily_valid, durations_h=(1, 2, 24))
    assert res["complete_years"] == [2023]
    assert res["annual_maxima_by_duration"][1] == [25.0]
    assert res["annual_maxima_by_duration"][2] == [50.0]
    assert res["annual_maxima_by_duration"][24] == [50.0]


def test_fit_gumbel_with_ci_ks_and_extrapolation_rule():
    # 8 años completos -> 2*n = 16 -> T2, T5, T10 no extrapolados; T25 y T50 sí extrapolados
    sample = [42.0, 48.0, 55.0, 61.0, 67.0, 74.0, 82.0, 91.0]
    fit = fit_gumbel_with_ci_and_ks(sample, return_periods=(2, 5, 10, 25, 50), n_years_local=8)
    assert 0.0 <= fit["ks_stat"] <= 1.0
    assert 0.0 <= fit["ks_p_value"] <= 1.0
    q = fit["quantiles"]
    assert q["T2"]["extrapolado"] is False
    assert q["T10"]["extrapolado"] is False
    assert q["T25"]["extrapolado"] is True
    assert q["T50"]["extrapolado"] is True
    for key in ("T2", "T5", "T10", "T25", "T50"):
        low, high = q[key]["ic_95_mm"]
        assert low <= q[key]["mm"] <= high


def test_committed_rem_hourly_fixtures_idf_and_regional_index_flood():
    assert (REM_DATA_DIR / "rem_42_horaria_2007-2026.csv").exists()
    assert (REM_DATA_DIR / "rem_13_horaria_2019-2026.csv").exists()
    assert (REM_DATA_DIR / "rem_5_horaria_2019-2026.csv").exists()

    st42 = compute_station_idf(42)
    assert st42["n_complete_years"] == 18
    assert st42["durations"]["24h"]["quantiles"]["T25"]["extrapolado"] is False
    assert st42["durations"]["24h"]["quantiles"]["T50"]["extrapolado"] is True
    assert st42["factor_24h_vs_diario"]["media"] > 1.0

    # Estación corta (#13 Justo Daract, 8 años) usa índice de crecida regional para T25/T50
    reg13 = compute_regional_index_flood_idf(target_station_id=13)
    assert reg13["n_local_years"] == 8
    q24_13 = reg13["durations"]["24h"]["quantiles"]
    assert q24_13["T10"]["metodo"] == "local_gumbel"
    assert q24_13["T10"]["extrapolado"] is False
    assert q24_13["T25"]["metodo"] == "regional_indice_crecida"
    assert q24_13["T25"]["extrapolado"] is True
    assert q24_13["T50"]["extrapolado"] is True

    # Consulta geográfica cerca de Villa Mercedes (#42)
    loc = get_rem_idf_for_location(-65.50, -33.68)
    assert loc is not None
    assert loc["station_id"] == 42
    assert set(loc["milimetros_24h"].keys()) == {"T2", "T5", "T10", "T25", "T50"}
