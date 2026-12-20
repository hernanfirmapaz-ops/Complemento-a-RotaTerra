"""Curvas Intensidad-Duración-Frecuencia (IDF) con datos horarios REM San Luis (#81).

Procesa series horarias oficiales (`tipo=pphora`: acumulado desde `fechaDesde` de cada consulta;
convención `HH:00` = hora anterior declarada como ``SUPUESTO_REM_PPHORA_CONVENCION_HH00``
"supuesto sin fuente" en ``supuestos.py``) de las estaciones
REM #42 (Villa Mercedes), #13 (Justo Daract) y #5 (Batavia), aplicando:
- Regla de >= 20 horas registradas por día (relevamiento REM 02/12).
- Regla del cero falso de D-011 mediante cruce con la serie diaria validada.
- Ajuste Gumbel (EV1, Método de Momentos) con bondad de ajuste Kolmogorov-Smirnov e IC 95 %.
- Regla de extrapolación: T > 2 * n años completos se marca explícitamente como "extrapolado".
- Análisis regional por Índice de Crecida (Dalrymple, 1960) combinando #42, #13 y #5 para
  sostener períodos de retorno largos (T25, T50) en estaciones de registro corto (~8 años).
- Factor empírico de conversión 24 h móviles / diario calendario calculado desde los datos.
"""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from geoprocessing.rainfall.rem_sanluis import (
    DATA_DIR,
    REM_ATTRIBUTION,
    find_nearest_rem_station,
    haversine_distance_km,
    load_rem_stations,
)
from geoprocessing.supuestos import (
    SUPUESTO_IDF_DURACIONES_HORAS,
    SUPUESTO_IDF_FACTOR_MAX_T_REGISTRO,
    SUPUESTO_IDF_PERIODOS_RETORNO,
    SUPUESTO_IDF_Z_IC95,
    SUPUESTO_REM_DISTANCIA_MAX_KM,
    SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT,
    SUPUESTO_REM_MIN_HORAS_DIA,
)

REM_DATA_DIR = DATA_DIR / "rem_sanluis"

REM_HOURLY_FILES: dict[int, tuple[str, str]] = {
    42: ("rem_42_horaria_2007-2026.csv", "rem_42_diaria_2007-2025.csv"),
    13: ("rem_13_horaria_2019-2026.csv", "rem_13_diaria_2019-2026.csv"),
    5: ("rem_5_horaria_2019-2026.csv", "rem_5_diaria_2019-2026.csv"),
}

_EULER_GAMMA = 0.5772156649015329
_GUMBEL_MOM_COEF_A = 1.1396  # Kite (1977) / Chow, Maidment & Mays (1988)
_GUMBEL_MOM_COEF_B = 1.1000


def parse_rem_hourly_csv(
    hourly_csv_path: Path,
    daily_csv_path: Path | None = None,
) -> tuple[list[tuple[datetime, float | None]], dict[str, float | None]]:
    """Lee un CSV horario REM (`pphora` acumulado) y reconstruye la lluvia horaria incremental."""
    daily_valid: dict[str, float | None] = {}
    if daily_csv_path is not None and daily_csv_path.exists():
        with daily_csv_path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                fecha = (row.get("fecha") or "").strip()
                val_str = (row.get("precip_mm") or "").strip()
                if fecha:
                    daily_valid[fecha] = float(val_str) if val_str != "" else None

    raw_rows: list[tuple[datetime, float | None]] = []
    with hourly_csv_path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ts_str = (row.get("fecha_hora") or "").strip()
            val_str = (row.get("precip_mm") or "").strip()
            if not ts_str:
                continue
            dt = datetime.fromisoformat(ts_str)
            val = float(val_str) if val_str != "" else None
            raw_rows.append((dt, val))

    raw_rows.sort(key=lambda item: item[0])

    inc_series: list[tuple[datetime, float | None]] = []
    prev_dt: datetime | None = None
    prev_val: float | None = None
    for dt, val in raw_rows:
        if val is None:
            inc_series.append((dt, None))
            prev_dt = dt
            prev_val = None
            continue
        if prev_val is None or prev_dt is None or (dt - prev_dt) != timedelta(hours=1):
            inc = val if (prev_val is None and dt.hour == 0) else 0.0
        else:
            inc = (val - prev_val) if val >= prev_val else val
        inc_series.append((dt, round(max(0.0, inc), 4)))
        prev_dt = dt
        prev_val = val

    return inc_series, daily_valid


def extract_annual_maxima_durations(
    hourly_series: list[tuple[datetime, float | None]],
    daily_valid: dict[str, float | None] | None = None,
    durations_h: tuple[int, ...] | list[int] | None = None,
    min_hours_per_day: int | None = None,
    max_missing_days_pct: float | None = None,
) -> dict[str, Any]:
    """Extrae máximos anuales por duración (1..24 h) y factor empírico 24 h / diario calendario."""
    durs = tuple(durations_h or SUPUESTO_IDF_DURACIONES_HORAS.valor)
    min_h_day = int(min_hours_per_day if min_hours_per_day is not None else SUPUESTO_REM_MIN_HORAS_DIA.valor)
    max_miss_pct = float(
        max_missing_days_pct
        if max_missing_days_pct is not None
        else SUPUESTO_REM_MAX_DIAS_FALTANTES_ANUAL_PCT.valor
    )
    daily_map = daily_valid or {}

    by_day: dict[str, list[float | None]] = defaultdict(list)
    by_year_hourly: dict[int, list[tuple[datetime, float | None]]] = defaultdict(list)
    first_non_empty: str | None = None

    for dt, val in hourly_series:
        if val is not None and first_non_empty is None:
            first_non_empty = dt.isoformat(timespec="seconds")
        by_day[dt.strftime("%Y-%m-%d")].append(val)
        by_year_hourly[dt.year].append((dt, val))

    valid_days_by_year: dict[int, set[str]] = defaultdict(set)
    for day_str, vals in by_day.items():
        non_null_count = sum(1 for v in vals if v is not None)
        if non_null_count < min_h_day:
            continue
        if day_str in daily_map and daily_map[day_str] is None:
            # Regla D-011: cero falso marcado como vacío en la serie diaria
            continue
        valid_days_by_year[int(day_str[:4])].add(day_str)

    complete_years: list[int] = []
    annual_maxima_by_duration: dict[int, list[float]] = {d: [] for d in durs}
    yearly_records: list[dict[str, Any]] = []
    ratios_24h_vs_daily: list[float] = []

    for year in sorted(by_year_hourly.keys()):
        total_days = 366 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 365
        n_valid_days = len(valid_days_by_year.get(year, set()))
        missing_pct = 100.0 * (total_days - n_valid_days) / total_days
        if missing_pct > max_miss_pct:
            continue

        complete_years.append(year)
        y_valid_days = valid_days_by_year[year]
        y_hourly = [
            (dt, val if dt.strftime("%Y-%m-%d") in y_valid_days else None)
            for dt, val in by_year_hourly[year]
        ]

        # Máximo diario calendario (en días válidos)
        max_cal = 0.0
        for day_str in y_valid_days:
            if day_str in daily_map and daily_map[day_str] is not None:
                day_sum = float(daily_map[day_str])  # type: ignore[arg-type]
            else:
                day_sum = sum(v for v in by_day[day_str] if v is not None)
            if day_sum > max_cal:
                max_cal = day_sum

        dur_maxima: dict[int, float] = {}
        n_h = len(y_hourly)
        for d in durs:
            min_valid_in_win = max(1, math.ceil(d * min_h_day / 24))
            best = 0.0
            for idx in range(n_h):
                end_idx = idx + d
                if end_idx > n_h:
                    break
                win = y_hourly[idx:end_idx]
                valid_vals = [v for _, v in win if v is not None]
                if len(valid_vals) >= min_valid_in_win:
                    s = sum(valid_vals)
                    if s > best:
                        best = s
            dur_maxima[d] = round(best, 2)
            annual_maxima_by_duration[d].append(round(best, 2))

        max_24h = dur_maxima.get(24, 0.0)
        ratio = round(max_24h / max_cal, 4) if max_cal > 0 else 1.0
        ratios_24h_vs_daily.append(ratio)
        yearly_records.append(
            {
                "year": year,
                "valid_days": n_valid_days,
                "total_days": total_days,
                "missing_pct": round(missing_pct, 1),
                "max_diario_calendario_mm": round(max_cal, 2),
                "max_24h_movil_mm": round(max_24h, 2),
                "ratio_24h_diario": ratio,
                "maximos_por_duracion_mm": dur_maxima,
            }
        )

    sorted_ratios = sorted(ratios_24h_vs_daily)
    factor_stats = {
        "n_anios": len(ratios_24h_vs_daily),
        "media": round(sum(ratios_24h_vs_daily) / len(ratios_24h_vs_daily), 4) if ratios_24h_vs_daily else None,
        "mediana": round(sorted_ratios[len(sorted_ratios) // 2], 4) if sorted_ratios else None,
        "min": round(min(ratios_24h_vs_daily), 4) if ratios_24h_vs_daily else None,
        "max": round(max(ratios_24h_vs_daily), 4) if ratios_24h_vs_daily else None,
    }

    return {
        "first_non_empty": first_non_empty,
        "complete_years": complete_years,
        "n_complete_years": len(complete_years),
        "annual_maxima_by_duration": annual_maxima_by_duration,
        "yearly_records": yearly_records,
        "factor_24h_vs_diario": factor_stats,
    }


def _kolmogorov_p_value(d_stat: float, n: int) -> float:
    """Calcula el p-valor asintótico de Kolmogorov-Smirnov sin depender de paquetes externos."""
    if n <= 0 or d_stat <= 0:
        return 1.0
    sqrt_n = math.sqrt(n)
    lam = (sqrt_n + 0.12 + 0.11 / sqrt_n) * d_stat
    if lam <= 0:
        return 1.0
    s = 0.0
    for k in range(1, 50):
        term = ((-1) ** (k - 1)) * math.exp(-2.0 * (k * k) * (lam * lam))
        s += term
        if abs(term) < 1e-12:
            break
    return round(max(0.0, min(1.0, 2.0 * s)), 4)


def fit_gumbel_with_ci_and_ks(
    annual_maxima_mm: list[float],
    return_periods: tuple[int, ...] | list[int] | None = None,
    n_years_local: int | None = None,
) -> dict[str, Any]:
    """Ajusta Gumbel (Método de Momentos) con IC 95 %, bondad de ajuste KS y regla T <= 2·n."""
    rps = tuple(return_periods or SUPUESTO_IDF_PERIODOS_RETORNO.valor)
    valid = sorted(float(x) for x in annual_maxima_mm if x is not None and not math.isnan(x) and x > 0)
    n = len(valid)
    if n < 5:
        raise ValueError(f"Se requieren al menos 5 años completos para ajuste Gumbel IDF, se recibieron {n}.")

    mean = sum(valid) / n
    variance = sum((x - mean) ** 2 for x in valid) / (n - 1)
    std = math.sqrt(variance)
    beta = (math.sqrt(6.0) / math.pi) * std
    mu = mean - _EULER_GAMMA * beta

    # Bondad de ajuste Kolmogorov-Smirnov
    d_stat = 0.0
    for idx, x_val in enumerate(valid):
        f_emp = (idx + 1) / n
        f_emp_prev = idx / n
        z = (x_val - mu) / beta if beta > 0 else 0.0
        f_theo = math.exp(-math.exp(-z))
        d_stat = max(d_stat, abs(f_emp - f_theo), abs(f_emp_prev - f_theo))
    ks_p = _kolmogorov_p_value(d_stat, n)

    z_ci = float(SUPUESTO_IDF_Z_IC95.valor)
    max_t_factor = int(SUPUESTO_IDF_FACTOR_MAX_T_REGISTRO.valor)
    n_ref = n_years_local if n_years_local is not None else n

    quantiles: dict[str, dict[str, Any]] = {}
    for t in rps:
        if t <= 1:
            continue
        p = 1.0 - 1.0 / t
        y_t = -math.log(-math.log(p))
        x_t = mu + beta * y_t
        k_t = (math.sqrt(6.0) / math.pi) * (y_t - _EULER_GAMMA)
        se_t = (beta / math.sqrt(n)) * math.sqrt(
            max(0.0, 1.0 + _GUMBEL_MOM_COEF_A * k_t + _GUMBEL_MOM_COEF_B * (k_t ** 2))
        )
        ci_low = max(0.0, x_t - z_ci * se_t)
        ci_high = x_t + z_ci * se_t
        quantiles[f"T{t}"] = {
            "return_period_years": t,
            "mm": round(x_t, 1),
            "ic_95_mm": [round(ci_low, 1), round(ci_high, 1)],
            "se_mm": round(se_t, 2),
            "extrapolado": bool(t > max_t_factor * n_ref),
        }

    return {
        "n_years": n,
        "mean_mm": round(mean, 2),
        "std_mm": round(std, 2),
        "mu": round(mu, 3),
        "beta": round(beta, 3),
        "ks_stat": round(d_stat, 4),
        "ks_p_value": ks_p,
        "quantiles": quantiles,
    }


def compute_station_idf(
    station_id: int,
    data_dir: Path | None = None,
    durations_h: tuple[int, ...] | None = None,
    return_periods: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Calcula estadísticas IDF locales para una estación REM con serie horaria commiteada."""
    base_dir = data_dir or REM_DATA_DIR
    if station_id not in REM_HOURLY_FILES:
        raise ValueError(f"La estación REM {station_id} no posee serie horaria commiteada.")
    h_name, d_name = REM_HOURLY_FILES[station_id]
    h_path = base_dir / h_name
    d_path = base_dir / d_name
    if not h_path.exists():
        raise FileNotFoundError(f"Falta archivo horario REM: {h_path}")

    hourly_series, daily_valid = parse_rem_hourly_csv(h_path, d_path if d_path.exists() else None)
    extracted = extract_annual_maxima_durations(
        hourly_series=hourly_series,
        daily_valid=daily_valid,
        durations_h=durations_h,
    )
    rps = tuple(return_periods or SUPUESTO_IDF_PERIODOS_RETORNO.valor)
    durs = tuple(durations_h or SUPUESTO_IDF_DURACIONES_HORAS.valor)

    by_duration: dict[str, dict[str, Any]] = {}
    for d in durs:
        series = extracted["annual_maxima_by_duration"][d]
        fit = fit_gumbel_with_ci_and_ks(
            series,
            return_periods=rps,
            n_years_local=extracted["n_complete_years"],
        )
        # Agregar intensidad (mm/h) además de lámina (mm)
        intensities = {
            t_key: {
                **q_val,
                "intensidad_mm_h": round(q_val["mm"] / d, 2),
                "ic_95_mm_h": [round(q_val["ic_95_mm"][0] / d, 2), round(q_val["ic_95_mm"][1] / d, 2)],
            }
            for t_key, q_val in fit["quantiles"].items()
        }
        by_duration[f"{d}h"] = {
            **fit,
            "duration_hours": d,
            "quantiles": intensities,
        }

    return {
        "station_id": station_id,
        "first_non_empty": extracted["first_non_empty"],
        "complete_years": extracted["complete_years"],
        "n_complete_years": extracted["n_complete_years"],
        "factor_24h_vs_diario": extracted["factor_24h_vs_diario"],
        "durations": by_duration,
        "annual_maxima_by_duration": extracted["annual_maxima_by_duration"],
    }


def compute_regional_index_flood_idf(
    target_station_id: int,
    station_ids: tuple[int, ...] = (42, 13, 5),
    data_dir: Path | None = None,
    durations_h: tuple[int, ...] | None = None,
    return_periods: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Calcula curvas IDF combinando ajuste local y análisis regional por Índice de Crecida (Dalrymple 1960)."""
    durs = tuple(durations_h or SUPUESTO_IDF_DURACIONES_HORAS.valor)
    rps = tuple(return_periods or SUPUESTO_IDF_PERIODOS_RETORNO.valor)
    max_t_factor = int(SUPUESTO_IDF_FACTOR_MAX_T_REGISTRO.valor)

    local_results = {
        st_id: compute_station_idf(st_id, data_dir=data_dir, durations_h=durs, return_periods=rps)
        for st_id in station_ids
    }
    target = local_results[target_station_id]
    n_local = target["n_complete_years"]

    regional_by_duration: dict[str, dict[str, Any]] = {}
    for d in durs:
        d_key = f"{d}h"
        pooled_normalized: list[float] = []
        station_means: dict[int, float] = {}
        for st_id, st_res in local_results.items():
            series = st_res["annual_maxima_by_duration"][d]
            mu_i = sum(series) / len(series)
            station_means[st_id] = mu_i
            if mu_i > 0:
                pooled_normalized.extend(x / mu_i for x in series)

        reg_fit = fit_gumbel_with_ci_and_ks(
            pooled_normalized,
            return_periods=rps,
            n_years_local=len(pooled_normalized),
        )
        mu_target = station_means[target_station_id]
        local_dur = target["durations"][d_key]

        merged_quantiles: dict[str, dict[str, Any]] = {}
        for t in rps:
            t_key = f"T{t}"
            is_extrapolated_local = bool(t > max_t_factor * n_local)
            # Para T > 2·n_local en estaciones cortas (~8 años), usamos el factor de crecimiento regional
            # escalado por la media índice local (índice de crecida), manteniendo la etiqueta "extrapolado".
            if is_extrapolated_local:
                rq = reg_fit["quantiles"][t_key]
                mm_val = round(rq["mm"] * mu_target, 1)
                ci_low = round(rq["ic_95_mm"][0] * mu_target, 1)
                ci_high = round(rq["ic_95_mm"][1] * mu_target, 1)
                source_method = "regional_indice_crecida"
            else:
                lq = local_dur["quantiles"][t_key]
                mm_val = lq["mm"]
                ci_low, ci_high = lq["ic_95_mm"]
                source_method = "local_gumbel"

            merged_quantiles[t_key] = {
                "return_period_years": t,
                "mm": mm_val,
                "ic_95_mm": [ci_low, ci_high],
                "intensidad_mm_h": round(mm_val / d, 2),
                "ic_95_mm_h": [round(ci_low / d, 2), round(ci_high / d, 2)],
                "extrapolado": is_extrapolated_local,
                "metodo": source_method,
            }

        regional_by_duration[d_key] = {
            "duration_hours": d,
            "n_local_years": n_local,
            "n_regional_station_years": len(pooled_normalized),
            "local_index_flood_mm": round(mu_target, 2),
            "local_ks_stat": local_dur["ks_stat"],
            "local_ks_p_value": local_dur["ks_p_value"],
            "regional_ks_stat": reg_fit["ks_stat"],
            "regional_ks_p_value": reg_fit["ks_p_value"],
            "quantiles": merged_quantiles,
        }

    return {
        "station_id": target_station_id,
        "regional_stations": list(station_ids),
        "n_local_years": n_local,
        "complete_years": target["complete_years"],
        "factor_24h_vs_diario": target["factor_24h_vs_diario"],
        "durations": regional_by_duration,
    }


def get_rem_idf_for_location(
    lon: float,
    lat: float,
    data_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Retorna curvas IDF (24 h y subdiarias) para la estación REM con serie horaria más cercana en rango."""
    max_km = float(SUPUESTO_REM_DISTANCIA_MAX_KM.valor)
    nearest = find_nearest_rem_station(lon, lat)
    stations = load_rem_stations()
    idf_candidates = [s for s in stations if int(s["id"]) in REM_HOURLY_FILES]

    best_station = None
    best_dist = float("inf")
    for st in idf_candidates:
        d = haversine_distance_km(lon, lat, float(st["longitude"]), float(st["latitude"]))
        if d < best_dist:
            best_dist = d
            best_station = st

    if best_station is None or best_dist >= max_km:
        return None

    st_id = int(best_station["id"])
    idf_data = compute_regional_index_flood_idf(target_station_id=st_id, data_dir=data_dir)
    q24 = idf_data["durations"]["24h"]["quantiles"]
    milimetros_24h = {t_key: q_val["mm"] for t_key, q_val in q24.items()}

    return {
        "station_id": st_id,
        "station_name": best_station["name"],
        "distance_km": round(best_dist, 1),
        "nearest_rem_station_name": nearest.get("name"),
        "nearest_rem_distance_km": nearest.get("distance_km"),
        "method": "IDF horaria REM (Gumbel MOM + Índice de Crecida regional #42/#13/#5)",
        "n_local_years": idf_data["n_local_years"],
        "complete_years": idf_data["complete_years"],
        "factor_24h_vs_diario": idf_data["factor_24h_vs_diario"],
        "milimetros_24h": milimetros_24h,
        "quantiles_24h": q24,
        "durations": idf_data["durations"],
        "attribution": REM_ATTRIBUTION,
    }
