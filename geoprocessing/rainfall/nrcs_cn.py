"""Modelo de evento NRCS Curve Number (CN), distribución espacial con MFD y comparación de escenarios (SDD §6.4).

Ecuaciones en unidades métricas (SDD §6.4):
    S  = 25400 / CN - 254
    Ia = lambda * S
    Q  = 0                              si P <= Ia
    Q  = (P - Ia)^2 / (P - Ia + S)      si P >  Ia

Advertencia obligatoria (SDD §6.4):
    Este método calcula una profundidad de escorrentía directa de evento (mm); no produce por sí
    solo un hidrograma temporal ni una profundidad instantánea de inundación en cada celda.
    Jamás presentar Q ni la carga acumulada MFD como profundidad física de inundación.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

import numpy as np

from geoprocessing import supuestos
from geoprocessing.agronomy.erosion_usle import (
    COVER_C_FACTOR,
    estimate_mean_soil_loss_usle,
)

SoilGroup = Literal["A", "B", "C", "D"]
AntecedentMoisture = Literal["dry", "medium", "wet"]

# Tabla base de números de curva en condición antecedente media (CN_II) contrastada con USDA NRCS TR-55 (1986) Tablas 2-2b y 2-2c
CN_II_LOOKUP: dict[str, dict[str, any]] = {
    "soja_maiz_sd_buena": {
        "label": "Cultivo anual (Soja / Maíz) en Siembra Directa con rastrojo (>30% cobertura)",
        "values": {"A": 64, "B": 75, "C": 82, "D": 85},
        "tr55_row": "Tabla 2-2b · Row crops — Straight row (SR) + crop residue cover (CR) — Good",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2b: "Row crops, Straight row + crop residue cover (SR+CR), Good" -> A=64, B=75, C=82, D=85. Diferencia según TR-55; no verificada (D-008).',
    },
    "soja_maiz_convencional": {
        "label": "Cultivo anual en hilera con baja cobertura / labranza convencional",
        "values": {"A": 72, "B": 81, "C": 88, "D": 91},
        "tr55_row": "Tabla 2-2b · Row crops — Straight row (SR) — Poor",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2b: "Row crops, Straight row (SR), Poor" -> A=72, B=81, C=88, D=91. Diferencia según TR-55; no verificada (D-008).',
    },
    "trigo_cereal_invierno_sd": {
        "label": "Cereal de invierno / cultivo denso (Trigo / Cebada / Centeno) en Siembra Directa",
        "values": {"A": 60, "B": 72, "C": 80, "D": 84},
        "tr55_row": "Tabla 2-2b · Small grain — Straight row (SR) + crop residue cover (CR) — Good",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2b: "Small grain, Straight row + crop residue cover (SR+CR), Good" -> A=60, B=72, C=80, D=84.',
    },
    "cultivo_cobertura_vicia_centeno": {
        "label": "Cultivo de servicio / cobertura densa activa (Vicia / Centeno / Avena)",
        "values": {
            "A": int(supuestos.SUPUESTO_CN_VICIA_CENTENO_A.valor),
            "B": int(supuestos.SUPUESTO_CN_VICIA_CENTENO_B.valor),
            "C": int(supuestos.SUPUESTO_CN_VICIA_CENTENO_C.valor),
            "D": int(supuestos.SUPUESTO_CN_VICIA_CENTENO_D.valor),
        },
        "tr55_row": None,
        "fuente_referencia": "supuesto calibrable (sin fila equivalente directa en TR-55 Tabla 2-2b para mezcla vicia/centeno).",
    },
    "pastura_pradera_buena": {
        "label": "Pastura consociada / verdeos en buena condición hidrológica",
        "values": {"A": 39, "B": 61, "C": 74, "D": 80},
        "tr55_row": "Tabla 2-2c · Pasture, grassland, or range—continuous forage for grazing — Good",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2c: "Pasture, grassland, or range—continuous forage for grazing, Good (>75% ground cover)" -> A=39, B=61, C=74, D=80.',
    },
    "pastura_sobrepastoreada": {
        "label": "Pastizal / campo natural con pastoreo intenso o compactación superficial",
        "values": {"A": 68, "B": 79, "C": 86, "D": 89},
        "tr55_row": "Tabla 2-2c · Pasture, grassland, or range—continuous forage for grazing — Poor",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2c: "Pasture, grassland, or range—continuous forage for grazing, Poor (<50% ground cover)" -> A=68, B=79, C=86, D=89.',
    },
    "barbecho_con_rastrojo": {
        "label": "Barbecho químico con cobertura de rastrojo conservada",
        "values": {"A": 74, "B": 83, "C": 88, "D": 90},
        "tr55_row": "Tabla 2-2b · Fallow — Crop residue cover (CR) — Good",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2b: "Fallow, Crop residue cover (CR), Good" -> A=74, B=83, C=88, D=90.',
    },
    "barbecho_suelo_desnudo": {
        "label": "Barbecho descubierto / suelo desnudo sin residuos",
        "values": {"A": 77, "B": 86, "C": 91, "D": 94},
        "tr55_row": "Tabla 2-2b · Fallow — Bare soil",
        "fuente_referencia": 'USDA-NRCS TR-55 (1986), Table 2-2b: "Fallow, Bare soil" -> A=77, B=86, C=91, D=94.',
    },
}

TABLE_CN_II = CN_II_LOOKUP


@dataclass
class CnEventResult:
    precipitation_mm: float
    cn_ii_base: float
    cn_effective: float
    antecedent_moisture: AntecedentMoisture
    lambda_ratio: float
    potential_retention_s_mm: float
    initial_abstraction_ia_mm: float
    infiltration_after_ia_f_mm: float
    total_retention_losses_mm: float
    runoff_q_mm: float
    runoff_coefficient: float
    mass_balance_error_mm: float
    runoff_range: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def lookup_cn_ii(
    cover_code: str,
    soil_group: SoilGroup,
    cover_percent: float | None = None,
    compaction_high: bool = False,
) -> tuple[float, list[str]]:
    """Obtiene el CN_II base de la tabla NRCS TR-55 y aplica ajustes desde supuestos.py (sin fallback silencioso)."""
    if cover_code not in CN_II_LOOKUP:
        raise ValueError(f"cobertura_desconocida: '{cover_code}' no figura en CN_II_LOOKUP.")
    entry = CN_II_LOOKUP[cover_code]
    if soil_group not in entry["values"]:
        raise ValueError(f"Grupo hidrológico de suelo desconocido: '{soil_group}'.")
    cn_ii = float(entry["values"][soil_group])
    notes: list[str] = [
        f"CN_II base = {cn_ii:.0f} para grupo hidrológico {soil_group} y cobertura '{entry['label']}'."
    ]
    if cover_code in ("soja_maiz_sd_buena", "soja_maiz_convencional"):
        notes.append("Diferencia según TR-55; no verificada (D-008)")
    if cover_percent is not None:
        umbral_alta = float(supuestos.SUPUESTO_CN_COBERTURA_ALTA_UMBRAL_PCT.valor)
        umbral_baja = float(supuestos.SUPUESTO_CN_COBERTURA_BAJA_UMBRAL_PCT.valor)
        aj_alta = float(supuestos.SUPUESTO_CN_AJUSTE_COBERTURA_ALTA.valor)
        aj_baja = float(supuestos.SUPUESTO_CN_AJUSTE_COBERTURA_BAJA.valor)
        cn_min = float(supuestos.SUPUESTO_CN_MIN_AJUSTADO.valor)
        cn_max_cob = float(supuestos.SUPUESTO_CN_MAX_AJUSTADO_COBERTURA.valor)
        if cover_percent >= umbral_alta:
            cn_ii = max(cn_min, cn_ii + aj_alta)
            notes.append(f"Ajuste {aj_alta:+.0f} puntos en CN_II por alta cobertura superficial ({cover_percent:.0f} %).")
        elif cover_percent < umbral_baja:
            cn_ii = min(cn_max_cob, cn_ii + aj_baja)
            notes.append(f"Ajuste {aj_baja:+.0f} puntos en CN_II por baja cobertura superficial ({cover_percent:.0f} %).")
    if compaction_high:
        aj_comp = float(supuestos.SUPUESTO_CN_AJUSTE_COMPACTACION.valor)
        cn_max_comp = float(supuestos.SUPUESTO_CN_MAX_AJUSTADO_COMPACTACION.valor)
        cn_ii = min(cn_max_comp, cn_ii + aj_comp)
        notes.append(f"Ajuste {aj_comp:+.0f} puntos en CN_II por compactación/huellas declaradas.")
    return round(cn_ii, 2), notes


def adjust_cn_for_amc(cn_ii: float, amc: AntecedentMoisture) -> float:
    """Ajusta CN_II a condición antecedente seca (AMC I) o húmeda (AMC III) según Chow, Maidment & Mays."""
    if not (30.0 <= cn_ii <= 99.0):
        raise ValueError(f"El Número de Curva (CN) debe estar entre 30 y 99 (recibido: {cn_ii}).")
    if amc == "dry":
        cn = (4.2 * cn_ii) / (10.0 - 0.058 * cn_ii)
    elif amc == "wet":
        cn = (23.0 * cn_ii) / (10.0 + 0.13 * cn_ii)
    else:
        cn = cn_ii
    return round(float(np.clip(cn, 30.0, 99.5)), 2)


def compute_cn_lambda_005(cn_020: float) -> float:
    """Convierte CN_0,20 a CN_0,05 según Hawkins et al. (2002), ec. 9 (D-008)."""
    cn_val = float(cn_020)
    if not (0.0 < cn_val < 100.0):
        raise ValueError(f"CN_0,20 debe estar en (0, 100) (recibido: {cn_020}).")
    a = float(supuestos.SUPUESTO_HAWKINS_COEF_A.valor)
    b = float(supuestos.SUPUESTO_HAWKINS_EXP_B.valor)
    cn_005 = 100.0 / (a * ((100.0 / cn_val - 1.0) ** b) + 1.0)
    return round(cn_005, 2)


def _runoff_q_for_cn_and_lambda(precipitation_mm: float, cn_eff: float, lambda_ratio: float) -> float:
    s_mm = (25400.0 / float(cn_eff)) - 254.0
    ia_mm = float(lambda_ratio) * s_mm
    p = float(precipitation_mm)
    if p <= ia_mm:
        return 0.0
    return ((p - ia_mm) ** 2) / (p + (1.0 - float(lambda_ratio)) * s_mm)


def compute_runoff_range_d008(precipitation_mm: float, cn_ii_base: float) -> dict:
    """Calcula el rango de escorrentía directa Q (mm) entre AMC I–III y λ = 0,20 / λ = 0,05 (D-008)."""
    lam_020 = float(supuestos.SUPUESTO_CN_LAMBDA_RATIO.valor)
    lam_005 = float(supuestos.SUPUESTO_CN_LAMBDA_REDUCIDA.valor)

    por_amc: dict[str, tuple[float, float]] = {}
    for amc in ("dry", "medium", "wet"):
        cn_020 = adjust_cn_for_amc(cn_ii_base, amc)
        cn_005 = compute_cn_lambda_005(cn_020)
        q_020 = round(_runoff_q_for_cn_and_lambda(precipitation_mm, cn_020, lam_020), 2)
        q_005 = round(_runoff_q_for_cn_and_lambda(precipitation_mm, cn_005, lam_005), 2)
        por_amc[amc] = (q_020, q_005)

    cn_ii_005 = compute_cn_lambda_005(adjust_cn_for_amc(cn_ii_base, "medium"))
    todas_q = [q for par in por_amc.values() for q in par]
    return {
        "q_min_mm": round(min(todas_q), 2),
        "q_max_mm": round(max(todas_q), 2),
        "amc_i_lambda_020_q_mm": por_amc["dry"][0],
        "amc_i_lambda_005_q_mm": por_amc["dry"][1],
        "amc_ii_lambda_020_q_mm": por_amc["medium"][0],
        "amc_ii_lambda_005_q_mm": por_amc["medium"][1],
        "amc_iii_lambda_020_q_mm": por_amc["wet"][0],
        "amc_iii_lambda_005_q_mm": por_amc["wet"][1],
        "cn_ii_lambda_005": cn_ii_005,
        "nota": "Rango D-008: AMC I–III y λ = 0,20 / 0,05 (Hawkins et al. 2002, ec. 9).",
    }


def compute_nrcs_cn(
    precipitation_mm: float,
    cn_ii_base: float,
    antecedent_moisture: AntecedentMoisture = "medium",
    lambda_ratio: float = 0.2,
) -> CnEventResult:
    """Calcula S, Ia, pérdidas y escorrentía directa Q (mm) según NRCS-CN y verifica el balance P = Ia + F + Q."""
    if precipitation_mm < 0:
        raise ValueError("La precipitación acumulada no puede ser negativa.")
    if not (0.01 <= lambda_ratio <= 0.5):
        raise ValueError("La relación de abstracción inicial (lambda) debe estar entre 0,01 y 0,50.")

    cn_eff = adjust_cn_for_amc(cn_ii_base, antecedent_moisture)
    s_mm = (25400.0 / cn_eff) - 254.0
    ia_mm = lambda_ratio * s_mm

    p = float(precipitation_mm)
    if p <= ia_mm:
        q_mm = 0.0
        ia_used = p
        f_mm = 0.0
    else:
        q_mm = ((p - ia_mm) ** 2) / (p - ia_mm + s_mm)
        ia_used = ia_mm
        f_mm = p - ia_mm - q_mm

    losses_mm = ia_used + f_mm
    balance_err = abs(p - (losses_mm + q_mm))
    coeff = (q_mm / p) if p > 0 else 0.0

    return CnEventResult(
        precipitation_mm=round(p, 2),
        cn_ii_base=round(float(cn_ii_base), 2),
        cn_effective=cn_eff,
        antecedent_moisture=antecedent_moisture,
        lambda_ratio=round(float(lambda_ratio), 3),
        potential_retention_s_mm=round(s_mm, 2),
        initial_abstraction_ia_mm=round(ia_mm, 2),
        infiltration_after_ia_f_mm=round(f_mm, 2),
        total_retention_losses_mm=round(losses_mm, 2),
        runoff_q_mm=round(q_mm, 2),
        runoff_coefficient=round(coeff, 4),
        mass_balance_error_mm=round(balance_err, 8),
        runoff_range=compute_runoff_range_d008(p, cn_ii_base),
    )


def distribute_event_runoff_mfd(
    cn_result: CnEventResult,
    mfd_area_m2: np.ndarray,
    mascara_lote: np.ndarray,
    pixel_size_m: float,
    depression_volume_in_field_m3: float,
    external_inflow_ha: float,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Combina la lluvia efectiva Q (mm) con el enrutamiento topográfico MFD (SDD §6.4).

    Para cada celda válida con área contribuyente `A_mfd` (m²):
    - `cumulative_runoff_m3 = (Q_mm / 1000) * A_mfd` (volumen potencial de escorrentía que converge por la celda),
    - `runoff_load_mm = Q_mm * (A_mfd / A_celda)` (carga acumulada equivalente en mm por celda).

    IMPORTANTE (SDD §6.4): `runoff_load_mm` es un indicador espacial de concentración de escorrentía
    de evento; NO es profundidad de lámina de agua ni altura de inundación.
    """
    q_mm = cn_result.runoff_q_mm
    q_m = q_mm / 1000.0
    cell_area_m2 = float(pixel_size_m * pixel_size_m)
    valid = np.isfinite(mfd_area_m2)

    cumulative_runoff_m3 = np.where(valid, mfd_area_m2 * q_m, np.nan).astype("float32")
    runoff_load_mm = np.where(valid, q_mm * (mfd_area_m2 / cell_area_m2), np.nan).astype("float32")

    in_field_valid = mascara_lote & valid
    field_cells = int(in_field_valid.sum())
    field_area_m2 = field_cells * cell_area_m2

    generated_in_field_m3 = field_area_m2 * q_m
    external_inflow_m3 = (float(external_inflow_ha) * 10_000.0) * q_m
    total_supply_to_field_m3 = generated_in_field_m3 + external_inflow_m3

    # Retención potencial en bajos conservados dentro del lote
    retained_in_depressions_m3 = min(float(depression_volume_in_field_m3), total_supply_to_field_m3)
    net_export_potential_m3 = max(0.0, total_supply_to_field_m3 - retained_in_depressions_m3)

    load_in_field = runoff_load_mm[in_field_valid]
    vol_in_field = cumulative_runoff_m3[in_field_valid]

    # Caudal pico descartado en modelo estático de lámina (requiere hidrograma y tiempo de concentración, #75)
    spatial_summary = {
        "runoff_generated_q_mm": round(q_mm, 2),
        "field_runoff_generated_m3": round(generated_in_field_m3, 1),
        "external_runoff_inflow_m3": round(external_inflow_m3, 1),
        "total_runoff_supply_m3": round(total_supply_to_field_m3, 1),
        "potential_depression_retention_m3": round(retained_in_depressions_m3, 1),
        "net_outflow_potential_m3": round(net_export_potential_m3, 1),
        "peak_discharge_m3_s": None,
        "caudal_pico_m3_s": None,
        "caudal_pico_estado": "descartado: requiere hidrograma (#75)",
        "max_cell_cumulative_runoff_m3": round(float(vol_in_field.max()), 1) if vol_in_field.size else 0.0,
        "max_cell_runoff_load_mm": round(float(load_in_field.max()), 1) if load_in_field.size else 0.0,
        "mean_cell_runoff_load_mm": round(float(load_in_field.mean()), 1) if load_in_field.size else 0.0,
        "high_concentration_area_ha": round(
            float((load_in_field >= max(50.0, 5.0 * q_mm)).sum() * cell_area_m2 / 10_000.0),
            3,
        ) if q_mm > 0 and load_in_field.size else 0.0,
    }
    return runoff_load_mm, cumulative_runoff_m3, spatial_summary


def _get_run_mean_soil_loss(run: dict) -> tuple[float | None, str | None]:
    """Obtiene o calcula la pérdida media de suelo USLE (t/ha) para una corrida."""
    ero = run.get("erosion_summary") or {}
    if "mean_soil_loss_t_ha" in ero:
        val = ero["mean_soil_loss_t_ha"]
        if val is not None:
            return float(val), None
        return None, ero.get("motivo_descarte") or "USLE descartada: sin datos de textura de suelo"
    if "mean_soil_loss_t_ha" in run:
        val = run["mean_soil_loss_t_ha"]
        if val is not None:
            return float(val), None
        return None, "Sin datos de pérdida de suelo"

    fc = run.get("field_conditions") or {}
    cover_code = fc.get("cover_code") or run.get("cover_code")
    if not cover_code:
        return None, "Sin cobertura declarada (factor C)"
    if cover_code not in COVER_C_FACTOR:
        return None, f"Cobertura '{cover_code}' no reconocida en tabla de factor C USLE"

    ls_mean = (
        run.get("ls_mean_in_field")
        or run.get("ls_mean")
        or (run.get("spatial_summary") or {}).get("ls_mean_in_field")
    )
    if ls_mean is None:
        return None, "Sin factor topográfico de relieve (LS)"

    cn = run.get("cn_result") or {}
    p = float(cn.get("precipitation_mm", 0.0))
    q = float(cn.get("runoff_q_mm", 0.0))
    sand_pct = fc.get("sand_pct") or run.get("sand_pct")
    silt_pct = fc.get("silt_pct") or run.get("silt_pct")
    clay_pct = fc.get("clay_pct") or run.get("clay_pct")
    k_factor = fc.get("k_factor") or run.get("k_factor")
    organic_matter_pct = fc.get("organic_matter_pct") or run.get("organic_matter_pct")

    loss = estimate_mean_soil_loss_usle(
        precipitation_mm=p,
        runoff_q_mm=q,
        cover_code=cover_code,
        ls_mean=float(ls_mean),
        sand_pct=sand_pct,
        silt_pct=silt_pct,
        clay_pct=clay_pct,
        organic_matter_pct=organic_matter_pct,
        k_factor=k_factor,
    )
    if loss is None:
        return None, "Sin datos de textura de suelo (% arena, limo, arcilla) para calcular factor K de Wischmeier"
    return round(loss, 3), None


def compare_runoff_scenarios(run_a: dict, run_b: dict) -> dict:
    """Compara dos corridas de escorrentía sobre el mismo lote (Escenario Base A vs. Escenario B, CU-04 / SDD-003 §4)."""
    ca, cb = run_a["cn_result"], run_b["cn_result"]
    sa, sb = run_a["spatial_summary"], run_b["spatial_summary"]

    dq_mm = round(cb["runoff_q_mm"] - ca["runoff_q_mm"], 2)
    if ca["runoff_q_mm"] > 0:
        dq_pct = round(100.0 * (cb["runoff_q_mm"] - ca["runoff_q_mm"]) / ca["runoff_q_mm"], 1)
    elif cb["runoff_q_mm"] == 0:
        dq_pct = 0.0
    else:
        # Escenario base sin escorrentía (Q=0) y escenario B con escorrentía
        dq_pct = None

    d_vol_field = round(sb["field_runoff_generated_m3"] - sa["field_runoff_generated_m3"], 1)
    d_outflow = round(sb["net_outflow_potential_m3"] - sa["net_outflow_potential_m3"], 1)

    notes: list[str] = []

    # Superficie anegable: usar únicamente el resultado de la simulación 2D
    h2d_a = run_a.get("hydrodynamic_2d_summary") or {}
    h2d_b = run_b.get("hydrodynamic_2d_summary") or {}

    if "ponded_area_in_field_ha" in h2d_a and "ponded_area_in_field_ha" in h2d_b:
        d_ponded: float | None = round(
            float(h2d_b["ponded_area_in_field_ha"]) - float(h2d_a["ponded_area_in_field_ha"]), 2
        )
    else:
        d_ponded = None
        notes.append("Sin simulación 2D en una de las corridas")

    # Pérdida de suelo USLE calculada mediante módulo de erosión real
    loss_a, reason_a = _get_run_mean_soil_loss(run_a)
    loss_b, reason_b = _get_run_mean_soil_loss(run_b)

    if loss_a is not None and loss_b is not None:
        d_soil: float | None = round(loss_b - loss_a, 2)
        notes.append(
            "Pérdida de suelo USLE: formulación estándar (Wischmeier & Smith 1978, Foster et al. 1981; auditoría punto 4)"
        )
    else:
        d_soil = None
        if reason_a and reason_b and reason_a == reason_b:
            notes.append(f"Pérdida de suelo USLE no disponible: {reason_a}")
        else:
            reasons = [r for r in (reason_a, reason_b) if r]
            if reasons:
                notes.append(f"Pérdida de suelo USLE no disponible ({', '.join(reasons)})")
            else:
                notes.append("Pérdida de suelo USLE no disponible: faltan datos de suelo o relieve")

    # Resumen agronómico explicativo (SDD-003 §4.1)
    name_a = run_a.get("name", "Escenario A")
    name_b = run_b.get("name", "Escenario B")

    soil_phrase = ""
    if d_soil is not None:
        if d_soil < 0:
            soil_phrase = f" y reduce la pérdida de suelo en {abs(d_soil):.1f} t/ha"
        elif d_soil > 0:
            soil_phrase = f" y aumenta el riesgo de erosión en {abs(d_soil):.1f} t/ha"
        else:
            soil_phrase = " sin variación en la pérdida de suelo"

    if d_vol_field < 0:
        pct_str = f" ({dq_pct:.1f}%)" if dq_pct is not None else ""
        summary_text = (
            f"El escenario '{name_b}' retiene {abs(d_vol_field):,.0f} m³ más de agua en el suelo{pct_str}"
            f"{soil_phrase} respecto a '{name_a}'."
        )
    elif d_vol_field > 0:
        pct_str = f" (+{dq_pct:.1f}%)" if dq_pct is not None else ""
        summary_text = (
            f"El escenario '{name_b}' genera {abs(d_vol_field):,.0f} m³ más de escorrentía{pct_str}"
            f"{soil_phrase} respecto a '{name_a}'."
        )
    else:
        soil_extra = ""
        if d_soil is not None:
            if d_soil < 0:
                soil_extra = f", con una reducción de pérdida de suelo de {abs(d_soil):.1f} t/ha respecto a '{name_a}'"
            elif d_soil > 0:
                soil_extra = f", con un aumento de pérdida de suelo de {abs(d_soil):.1f} t/ha respecto a '{name_a}'"
        summary_text = (
            f"Ambos escenarios presentan un volumen de escorrentía idéntico ({sa.get('field_runoff_generated_m3', 0.0):,.0f} m³){soil_extra}."
        )

    return {
        "run_a_id": run_a.get("id", "run_a"),
        "run_a_name": run_a.get("name", "Escenario A"),
        "run_b_id": run_b.get("id", "run_b"),
        "run_b_name": run_b.get("name", "Escenario B"),
        "delta_precipitation_mm": round(cb["precipitation_mm"] - ca["precipitation_mm"], 2),
        "delta_cn_effective": round(cb["cn_effective"] - ca["cn_effective"], 2),
        "delta_initial_abstraction_ia_mm": round(
            cb["initial_abstraction_ia_mm"] - ca["initial_abstraction_ia_mm"], 2
        ),
        "delta_runoff_q_mm": dq_mm,
        "delta_runoff_q_pct": dq_pct,
        "delta_runoff_coefficient": round(cb["runoff_coefficient"] - ca["runoff_coefficient"], 4),
        "delta_field_runoff_generated_m3": d_vol_field,
        "delta_net_outflow_potential_m3": d_outflow,
        "delta_high_concentration_area_ha": round(
            sb["high_concentration_area_ha"] - sa["high_concentration_area_ha"], 3
        ),
        # Campos SDD-003 Spec 003
        "delta_runoff_volume_m3": d_vol_field,
        "delta_runoff_pct": dq_pct,
        "delta_ponded_area_ha": d_ponded,
        "delta_soil_loss_t_ha": d_soil,
        "notes": notes,
        "summary_text": summary_text,
    }
