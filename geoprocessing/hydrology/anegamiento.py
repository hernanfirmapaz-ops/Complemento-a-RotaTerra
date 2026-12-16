"""Evaluación física separada de depresión del terreno vs. bajo anegable (Spec 036, Refs #41, #47).

Distingue:
1. Depresión del terreno (propiedad geométrica pura del relieve: ``depresion_terreno_ha``,
   ``depresion_terreno_m3``, ``depresion_profundidad_max_m``).
2. Bajo anegable (propiedad hidrológica: ``bajos_anegables_ha`` y ``probabilidad_anegamiento``)
   evaluada combinando cuatro señales independientes (``F_agua``, ``F_suelo``, ``F_napa``, ``F_carga``).

Regla obligatoria: si falta cualquier señal, ``probabilidad_anegamiento`` devuelve una banda
(rango min–max) con nota explícita de las señales faltantes y nunca ``"baja"`` cerrada por omisión.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from geoprocessing.supuestos import (
    SUPUESTO_ANEGAMIENTO_CARGA_SATURACION_RATIO,
    SUPUESTO_ANEGAMIENTO_F_AGUA_SIN_S1_TECHO,
    SUPUESTO_ANEGAMIENTO_JRC_SATURACION_PCT,
    SUPUESTO_ANEGAMIENTO_NAPA_PROFUNDA_M,
    SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_M,
    SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_PISO_SUELO,
    SUPUESTO_ANEGAMIENTO_PESO_AGUA,
    SUPUESTO_ANEGAMIENTO_PESO_CARGA,
    SUPUESTO_ANEGAMIENTO_PESO_NAPA,
    SUPUESTO_ANEGAMIENTO_PESO_SUELO,
    SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_A,
    SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_B,
    SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_C,
    SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_D,
    SUPUESTO_ANEGAMIENTO_UMBRAL_BAJA_MAX,
    SUPUESTO_ANEGAMIENTO_UMBRAL_MEDIA_MAX,
    SUPUESTO_JRC_MIN_OCURRENCIA_PCT,
    SUPUESTO_S1_DELTA_PROB_AGUA_PERMANENTE,
    SUPUESTO_S1_DELTA_PROB_SECO_OSCURO,
    SUPUESTO_S1_MIN_LLUVIAS_SECO_OSCURO,
)

NOTA_F_AGUA_PARCIAL_SIN_S1 = "F_agua parcial: sin Sentinel-1"
NOTA_SUELO_JSON_ILEGIBLE = "sin dato (soil.json ilegible)"
_EPS = 1e-6
_EPS_WEIGHT = 1e-9


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _classify_probability_value(prob: float) -> str:
    baja_max = float(SUPUESTO_ANEGAMIENTO_UMBRAL_BAJA_MAX.valor)
    media_max = float(SUPUESTO_ANEGAMIENTO_UMBRAL_MEDIA_MAX.valor)
    if prob < baja_max:
        return "baja"
    if prob < media_max:
        return "media"
    return "alta"


def evaluate_water_signal(
    jrc_occurrence_pct: float | None,
    sentinel1_water_detected: bool | None = None,
    gfm_or_s2_water_detected: bool | None = None,
    sentinel1_note: str | None = None,
    *,
    sentinel1_evidence_class: str | None = None,
    sentinel1_dry_rain_count: int = 0,
) -> dict[str, Any]:
    """Evalúa F_agua combinando JRC histórico y evidencia SAR Sentinel-1 (sin filtrar ni eliminar bajos)."""
    jrc_sat = max(1.0, float(SUPUESTO_ANEGAMIENTO_JRC_SATURACION_PCT.valor))
    sin_s1_techo = float(SUPUESTO_ANEGAMIENTO_F_AGUA_SIN_S1_TECHO.valor)
    min_dry_rains = int(SUPUESTO_S1_MIN_LLUVIAS_SECO_OSCURO.valor)
    delta_perm = float(SUPUESTO_S1_DELTA_PROB_AGUA_PERMANENTE.valor)
    delta_seco = float(SUPUESTO_S1_DELTA_PROB_SECO_OSCURO.valor)

    has_jrc = jrc_occurrence_pct is not None and np.isfinite(float(jrc_occurrence_pct))
    jrc_val = max(0.0, float(jrc_occurrence_pct)) if has_jrc else None
    jrc_score = _clamp01(jrc_val / jrc_sat) if jrc_val is not None else None

    # Etiqueta y ajuste de evidencia Sentinel-1 (evidencia, nunca filtro)
    etiqueta_bajo: str | None = None
    if sentinel1_evidence_class == "agua_permanente":
        etiqueta_bajo = "agua permanente según Sentinel-1"
    elif sentinel1_evidence_class == "agua_efimera":
        etiqueta_bajo = "agua efímera según Sentinel-1"
    elif sentinel1_evidence_class == "seco_oscuro" and int(sentinel1_dry_rain_count) >= min_dry_rains:
        etiqueta_bajo = f"bajo seco según Sentinel-1 ({int(sentinel1_dry_rain_count)} lluvias)"

    if has_jrc and sentinel1_evidence_class == "agua_permanente":
        boosted = _clamp01(float(jrc_score) + delta_perm)
        return {
            "senal": "F_agua",
            "estado": "completo",
            "score_min": round(boosted, 4),
            "score_max": round(boosted, 4),
            "jrc_ocurrencia_pct": round(float(jrc_val), 2),
            "sentinel1_evento_agua": True,
            "sentinel1_clase": "agua_permanente",
            "etiqueta_bajo": etiqueta_bajo,
            "gfm_o_s2_agua": gfm_or_s2_water_detected,
            "nota": sentinel1_note or f"JRC + Sentinel-1 ({etiqueta_bajo}).",
        }

    if has_jrc and sentinel1_evidence_class == "seco_oscuro" and int(sentinel1_dry_rain_count) >= min_dry_rains:
        reduced = _clamp01(float(jrc_score) + delta_seco)
        return {
            "senal": "F_agua",
            "estado": "completo",
            "score_min": round(reduced, 4),
            "score_max": round(reduced, 4),
            "jrc_ocurrencia_pct": round(float(jrc_val), 2),
            "sentinel1_evento_agua": False,
            "sentinel1_clase": "seco_oscuro",
            "sentinel1_lluvias_seco": int(sentinel1_dry_rain_count),
            "etiqueta_bajo": etiqueta_bajo,
            "gfm_o_s2_agua": gfm_or_s2_water_detected,
            "nota": sentinel1_note or f"{etiqueta_bajo}: probabilidad reducida, bajo conservado.",
        }

    if has_jrc and sentinel1_water_detected is not None:
        s1_score = 1.0 if sentinel1_water_detected else 0.0
        gfm_bonus = 1.0 if gfm_or_s2_water_detected else 0.0
        combined = max(float(jrc_score), s1_score, gfm_bonus)
        return {
            "senal": "F_agua",
            "estado": "completo",
            "score_min": round(combined, 4),
            "score_max": round(combined, 4),
            "jrc_ocurrencia_pct": round(float(jrc_val), 2),
            "sentinel1_evento_agua": sentinel1_water_detected,
            "sentinel1_clase": sentinel1_evidence_class,
            "etiqueta_bajo": etiqueta_bajo,
            "gfm_o_s2_agua": gfm_or_s2_water_detected,
            "nota": sentinel1_note or "JRC + Sentinel-1 disponibles.",
        }

    if has_jrc and sentinel1_water_detected is None:
        base = float(jrc_score)
        if gfm_or_s2_water_detected is True:
            base = max(base, 1.0)
        score_max = max(base, sin_s1_techo)
        s1_msg = sentinel1_note or NOTA_F_AGUA_PARCIAL_SIN_S1
        return {
            "senal": "F_agua",
            "estado": "parcial",
            "score_min": round(base, 4),
            "score_max": round(_clamp01(score_max), 4),
            "jrc_ocurrencia_pct": round(float(jrc_val), 2),
            "sentinel1_evento_agua": None,
            "etiqueta_bajo": None,
            "gfm_o_s2_agua": gfm_or_s2_water_detected,
            "nota": f"{s1_msg} (evaluada solo con JRC: {jrc_val:.1f}%).",
        }

    if not has_jrc and sentinel1_water_detected is not None:
        s1_score = 1.0 if sentinel1_water_detected else 0.0
        score_min = s1_score
        score_max = 1.0 if not sentinel1_water_detected else 1.0
        return {
            "senal": "F_agua",
            "estado": "parcial",
            "score_min": round(score_min, 4),
            "score_max": round(score_max, 4),
            "jrc_ocurrencia_pct": None,
            "sentinel1_evento_agua": sentinel1_water_detected,
            "gfm_o_s2_agua": gfm_or_s2_water_detected,
            "nota": "F_agua parcial: sin JRC histórico (solo Sentinel-1).",
        }

    s1_msg = sentinel1_note or NOTA_F_AGUA_PARCIAL_SIN_S1
    return {
        "senal": "F_agua",
        "estado": "sin dato",
        "score_min": 0.0,
        "score_max": 1.0,
        "jrc_ocurrencia_pct": None,
        "sentinel1_evento_agua": None,
        "gfm_o_s2_agua": gfm_or_s2_water_detected,
        "nota": f"{s1_msg}; sin grilla JRC disponible.",
    }


def evaluate_soil_signal(
    soil_group: str | None,
    limiting_layer: bool = False,
    *,
    soil_unreadable: bool = False,
) -> dict[str, Any]:
    """Evalúa F_suelo a partir del grupo hidrológico (A-D) y presencia de tosca/capa limitante."""
    mapping = {
        "A": float(SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_A.valor),
        "B": float(SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_B.valor),
        "C": float(SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_C.valor),
        "D": float(SUPUESTO_ANEGAMIENTO_SUELO_GRUPO_D.valor),
    }
    grp = str(soil_group).strip().upper() if (soil_group and not soil_unreadable) else ""
    if grp not in mapping:
        estado = NOTA_SUELO_JSON_ILEGIBLE if soil_unreadable else "sin dato"
        nota = NOTA_SUELO_JSON_ILEGIBLE if soil_unreadable else "Sin dato de suelo / grupo hidrológico."
        return {
            "senal": "F_suelo",
            "estado": estado,
            "grupo_hidrologico": None,
            "capa_limitante": limiting_layer,
            "score_min": round(mapping["A"], 4),
            "score_max": round(mapping["D"], 4),
            "nota": nota,
        }

    score = mapping[grp]
    nota = f"Grupo hidrológico {grp}."
    if limiting_layer:
        score = max(score, mapping["C"])
        nota = f"Grupo hidrológico {grp} con capa limitante/tosca."
    return {
        "senal": "F_suelo",
        "estado": "completo",
        "grupo_hidrologico": grp,
        "capa_limitante": limiting_layer,
        "score_min": round(score, 4),
        "score_max": round(score, 4),
        "nota": nota,
    }


def evaluate_water_table_signal(
    water_table_depth_m: float | None,
    grace_percentile: float | None = None,
) -> dict[str, Any]:
    """Evalúa F_napa como señal independiente. Sin dato medido queda 'sin dato' (nunca se asume profunda)."""
    if water_table_depth_m is None or not np.isfinite(float(water_table_depth_m)):
        grace_msg = (
            f" GRACE p{float(grace_percentile):.0f} es solo contexto regional (~300 km) y no reemplaza F_napa."
            if grace_percentile is not None and np.isfinite(float(grace_percentile))
            else ""
        )
        return {
            "senal": "F_napa",
            "estado": "sin dato",
            "valor_texto": "sin dato",
            "profundidad_m": None,
            "es_napa_somera": None,
            "grace_contexto_regional_percentil": grace_percentile,
            "score_min": 0.0,
            "score_max": 1.0,
            "nota": f"sin dato de napa freática (no se asume napa profunda).{grace_msg}",
        }

    depth = max(0.0, float(water_table_depth_m))
    somera_m = float(SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_M.valor)
    profunda_m = max(somera_m + 0.1, float(SUPUESTO_ANEGAMIENTO_NAPA_PROFUNDA_M.valor))
    if depth <= somera_m:
        score = 1.0
    elif depth >= profunda_m:
        score = 0.0
    else:
        score = 1.0 - ((depth - somera_m) / (profunda_m - somera_m))
    score = _clamp01(score)
    es_somera = depth <= somera_m
    return {
        "senal": "F_napa",
        "estado": "completo",
        "valor_texto": f"{depth:.2f} m",
        "profundidad_m": round(depth, 2),
        "es_napa_somera": es_somera,
        "grace_contexto_regional_percentil": grace_percentile,
        "score_min": round(score, 4),
        "score_max": round(score, 4),
        "nota": (
            f"Napa somera medida ({depth:.2f} m <= {somera_m:.1f} m): eleva riesgo aun en grupo A."
            if es_somera
            else f"Napa medida a {depth:.2f} m."
        ),
    }


def evaluate_hydrologic_load_signal(
    runoff_supply_m3: float | None,
    depression_volume_m3: float | None,
) -> dict[str, Any]:
    """Evalúa F_carga comparando escorrentía aportada vs. volumen topográfico de cubeta."""
    if runoff_supply_m3 is None or not np.isfinite(float(runoff_supply_m3)):
        return {
            "senal": "F_carga",
            "estado": "sin dato",
            "relacion_aporte_volumen": None,
            "score_min": 0.0,
            "score_max": 1.0,
            "nota": "Sin simulación de evento de lluvia/escurrimiento para evaluar F_carga.",
        }

    supply = max(0.0, float(runoff_supply_m3))
    sat_ratio = max(0.01, float(SUPUESTO_ANEGAMIENTO_CARGA_SATURACION_RATIO.valor))
    if depression_volume_m3 is None or not np.isfinite(float(depression_volume_m3)) or float(depression_volume_m3) <= 0:
        ratio = 0.0 if supply == 0.0 else 1.0
        score = _clamp01(ratio)
        return {
            "senal": "F_carga",
            "estado": "completo",
            "relacion_aporte_volumen": round(ratio, 3),
            "score_min": round(score, 4),
            "score_max": round(score, 4),
            "nota": f"Aporte {supply:.0f} m³ sin volumen topográfico de cubeta cerrado.",
        }

    vol = float(depression_volume_m3)
    ratio = supply / vol
    score = _clamp01(ratio / sat_ratio)
    return {
        "senal": "F_carga",
        "estado": "completo",
        "relacion_aporte_volumen": round(ratio, 3),
        "score_min": round(score, 4),
        "score_max": round(score, 4),
        "nota": f"Carga aportada {supply:.0f} m³ sobre cubeta de {vol:.0f} m³ (relación {ratio:.2f}).",
    }


def compute_ponding_probability(
    *,
    jrc_occurrence_pct: float | None,
    sentinel1_water_detected: bool | None = None,
    sentinel1_note: str | None = None,
    sentinel1_evidence_class: str | None = None,
    sentinel1_dry_rain_count: int = 0,
    gfm_or_s2_water_detected: bool | None = None,
    soil_group: str | None = None,
    limiting_layer: bool = False,
    soil_unreadable: bool = False,
    water_table_depth_m: float | None = None,
    grace_percentile: float | None = None,
    runoff_supply_m3: float | None = None,
    depression_volume_m3: float | None = None,
) -> dict[str, Any]:
    """Combina F_agua, F_suelo, F_napa y F_carga devolviendo banda y señales faltantes si aplica."""
    f_agua = evaluate_water_signal(
        jrc_occurrence_pct=jrc_occurrence_pct,
        sentinel1_water_detected=sentinel1_water_detected,
        gfm_or_s2_water_detected=gfm_or_s2_water_detected,
        sentinel1_note=sentinel1_note,
        sentinel1_evidence_class=sentinel1_evidence_class,
        sentinel1_dry_rain_count=sentinel1_dry_rain_count,
    )
    f_suelo = evaluate_soil_signal(
        soil_group=soil_group,
        limiting_layer=limiting_layer,
        soil_unreadable=soil_unreadable,
    )
    f_napa = evaluate_water_table_signal(
        water_table_depth_m=water_table_depth_m,
        grace_percentile=grace_percentile,
    )
    f_carga = evaluate_hydrologic_load_signal(
        runoff_supply_m3=runoff_supply_m3,
        depression_volume_m3=depression_volume_m3,
    )

    w_agua = float(SUPUESTO_ANEGAMIENTO_PESO_AGUA.valor)
    w_suelo = float(SUPUESTO_ANEGAMIENTO_PESO_SUELO.valor)
    w_napa = float(SUPUESTO_ANEGAMIENTO_PESO_NAPA.valor)
    w_carga = float(SUPUESTO_ANEGAMIENTO_PESO_CARGA.valor)
    w_total = max(_EPS_WEIGHT, w_agua + w_suelo + w_napa + w_carga)

    suelo_min = float(f_suelo["score_min"])
    suelo_max = float(f_suelo["score_max"])
    piso_napa_somera = float(SUPUESTO_ANEGAMIENTO_NAPA_SOMERA_PISO_SUELO.valor)
    if f_napa.get("es_napa_somera") is True:
        # Napa somera medida eleva la restricción efectiva de drenaje aunque el suelo sea grupo A
        suelo_min = max(suelo_min, piso_napa_somera)
        suelo_max = max(suelo_max, piso_napa_somera)
    elif f_napa["estado"] == "sin dato":
        suelo_max = max(suelo_max, piso_napa_somera)

    prob_min = _clamp01(
        (
            w_agua * float(f_agua["score_min"])
            + w_suelo * suelo_min
            + w_napa * float(f_napa["score_min"])
            + w_carga * float(f_carga["score_min"])
        )
        / w_total
    )
    prob_max = _clamp01(
        (
            w_agua * float(f_agua["score_max"])
            + w_suelo * suelo_max
            + w_napa * float(f_napa["score_max"])
            + w_carga * float(f_carga["score_max"])
        )
        / w_total
    )
    if prob_max < prob_min:
        prob_max = prob_min

    faltantes: list[str] = []
    for sig in (f_agua, f_suelo, f_napa, f_carga):
        if sig["estado"] != "completo":
            if sig["senal"] == "F_agua" and sig["estado"] == "parcial":
                faltantes.append(NOTA_F_AGUA_PARCIAL_SIN_S1)
            elif sig["senal"] == "F_napa":
                faltantes.append("F_napa: sin dato")
            else:
                faltantes.append(f"{sig['senal']}: {sig['estado']}")

    es_banda = bool(faltantes) or (prob_max - prob_min > _EPS)
    clase_min = _classify_probability_value(prob_min)
    clase_max = _classify_probability_value(prob_max)

    # Guardia explícita Spec 036: si falta cualquier señal nunca devolver "baja" cerrada
    if faltantes and clase_max == "baja":
        baja_max = float(SUPUESTO_ANEGAMIENTO_UMBRAL_BAJA_MAX.valor)
        prob_max = max(prob_max, baja_max)
        clase_max = "media"

    clase = (
        clase_min
        if (not es_banda and clase_min == clase_max)
        else (f"{clase_min}–{clase_max}" if clase_min != clase_max else clase_min)
    )

    notas_componentes: list[str] = []
    if f_agua.get("sentinel1_evento_agua") is None:
        notas_componentes.append(NOTA_F_AGUA_PARCIAL_SIN_S1)
    if f_napa["estado"] == "sin dato":
        notas_componentes.append("sin dato de napa (no se asume profunda)")
    if f_suelo["estado"] == NOTA_SUELO_JSON_ILEGIBLE:
        notas_componentes.append(f"F_suelo: {NOTA_SUELO_JSON_ILEGIBLE}")
    elif f_suelo["estado"] != "completo":
        notas_componentes.append("sin dato de suelo")
    if f_carga["estado"] == "sin dato":
        notas_componentes.append("sin dato de carga hidrológica")

    nota = (
        f"Banda {prob_min:.2f}–{prob_max:.2f} ({clase}); " + "; ".join(notas_componentes)
        if faltantes
        else f"Evaluación completa ({prob_min:.2f}, {clase})."
    )

    return {
        "prob_min": round(prob_min, 3),
        "prob_max": round(prob_max, 3),
        "prob_puntual": None if es_banda else round(prob_min, 3),
        "clase_min": clase_min,
        "clase_max": clase_max,
        "clase": clase,
        "es_banda": es_banda,
        "senales": {
            "F_agua": f_agua,
            "F_suelo": f_suelo,
            "F_napa": f_napa,
            "F_carga": f_carga,
        },
        "senales_faltantes": faltantes,
        "nota": nota,
    }


def summarize_depressions_vs_waterlogging(
    *,
    depressions_in_field: list[Any],
    jrc_occurrence_grid: np.ndarray | None = None,
    dep_id_grid: np.ndarray | None = None,
    mascara_lote: np.ndarray | None = None,
    soil_group: str | None = None,
    limiting_layer: bool = False,
    soil_unreadable: bool = False,
    water_table_depth_m: float | None = None,
    grace_percentile: float | None = None,
    runoff_supply_m3: float | None = None,
    sentinel1_water_detected: bool | None = None,
    ponded_area_2d_ha: float | None = None,
) -> dict[str, Any]:
    """Separa métricas topográficas de depresiones vs. bajos anegables y probabilidad agregada."""
    def _attr(obj: Any, key: str, default: float = 0.0) -> Any:
        return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)

    depresion_terreno_ha = round(sum(float(_attr(d, "area_ha", 0.0)) for d in depressions_in_field), 4)
    depresion_terreno_m3 = round(sum(float(_attr(d, "volume_m3", 0.0)) for d in depressions_in_field), 1)
    depresion_prof_max_m = (
        round(float(max((float(_attr(d, "max_depth_m", 0.0)) for d in depressions_in_field), default=0.0)), 3)
        if depressions_in_field
        else 0.0
    )

    jrc_ref_pct = float(SUPUESTO_JRC_MIN_OCURRENCIA_PCT.valor)
    has_jrc = jrc_occurrence_grid is not None
    if has_jrc and mascara_lote is not None and jrc_occurrence_grid.shape == mascara_lote.shape:
        jrc_arr = np.asarray(jrc_occurrence_grid, dtype=float)
        valid_lot = mascara_lote & np.isfinite(jrc_arr)
        lot_jrc_max = float(np.max(jrc_arr[valid_lot])) if np.any(valid_lot) else 0.0
    else:
        jrc_arr = None
        lot_jrc_max = None

    depresiones_evaluadas: list[dict[str, Any]] = []
    confirmadas_ha = 0.0
    potenciales_ha = 0.0

    for d in depressions_in_field:
        dep_id = int(_attr(d, "id", 0))
        dep_area = float(_attr(d, "area_ha", 0.0))
        dep_vol = float(_attr(d, "volume_m3", 0.0))

        dep_jrc_max: float | None = lot_jrc_max
        if jrc_arr is not None and dep_id_grid is not None and dep_id > 0:
            d_mask = (dep_id_grid == dep_id) & np.isfinite(jrc_arr)
            if mascara_lote is not None:
                d_mask = d_mask & mascara_lote
            dep_jrc_max = float(np.max(jrc_arr[d_mask])) if np.any(d_mask) else 0.0

        dep_supply_m3 = None
        if runoff_supply_m3 is not None and depresion_terreno_m3 > 0:
            dep_supply_m3 = float(runoff_supply_m3) * (dep_vol / depresion_terreno_m3)
        elif runoff_supply_m3 is not None:
            dep_supply_m3 = float(runoff_supply_m3)

        prob_d = compute_ponding_probability(
            jrc_occurrence_pct=dep_jrc_max,
            sentinel1_water_detected=sentinel1_water_detected,
            soil_group=soil_group,
            limiting_layer=limiting_layer,
            soil_unreadable=soil_unreadable,
            water_table_depth_m=water_table_depth_m,
            grace_percentile=grace_percentile,
            runoff_supply_m3=dep_supply_m3,
            depression_volume_m3=dep_vol,
        )

        jrc_confirma = dep_jrc_max is not None and dep_jrc_max >= jrc_ref_pct
        if prob_d["clase_min"] in ("media", "alta") or jrc_confirma:
            confirmadas_ha += dep_area
        if prob_d["clase_max"] in ("media", "alta"):
            potenciales_ha += dep_area

        depresiones_evaluadas.append(
            {
                "id": dep_id,
                "area_ha": round(dep_area, 4),
                "volume_m3": round(dep_vol, 1),
                "max_depth_m": round(float(_attr(d, "max_depth_m", 0.0)), 3),
                "jrc_max_ocurrencia_pct": round(dep_jrc_max, 2) if dep_jrc_max is not None else None,
                "probabilidad_anegamiento": prob_d,
            }
        )

    prob_lote = compute_ponding_probability(
        jrc_occurrence_pct=lot_jrc_max,
        sentinel1_water_detected=sentinel1_water_detected,
        soil_group=soil_group,
        limiting_layer=limiting_layer,
        soil_unreadable=soil_unreadable,
        water_table_depth_m=water_table_depth_m,
        grace_percentile=grace_percentile,
        runoff_supply_m3=runoff_supply_m3,
        depression_volume_m3=depresion_terreno_m3 if depresion_terreno_m3 > 0 else None,
    )

    if ponded_area_2d_ha is not None:
        bajos_anegables_ha: float | None = round(float(ponded_area_2d_ha), 4)
        rango_min_ha = bajos_anegables_ha
        rango_max_ha = bajos_anegables_ha
    elif not depressions_in_field:
        bajos_anegables_ha = 0.0 if not prob_lote["es_banda"] else None
        rango_min_ha = 0.0
        rango_max_ha = 0.0
    elif not prob_lote["es_banda"]:
        bajos_anegables_ha = round(confirmadas_ha, 4)
        rango_min_ha = bajos_anegables_ha
        rango_max_ha = bajos_anegables_ha
    else:
        # Si faltan señales no se cierra la superficie anegable a 0 por omisión; se reporta banda
        bajos_anegables_ha = None
        rango_min_ha = round(confirmadas_ha, 4)
        rango_max_ha = round(potenciales_ha, 4)

    return {
        "depresion_terreno_ha": depresion_terreno_ha,
        "depresion_terreno_m3": depresion_terreno_m3,
        "depresion_profundidad_max_m": depresion_prof_max_m,
        "bajos_anegables_ha": bajos_anegables_ha,
        "bajos_anegables_rango_min_ha": rango_min_ha,
        "bajos_anegables_rango_max_ha": rango_max_ha,
        "probabilidad_anegamiento": prob_lote,
        "depresiones_evaluadas": depresiones_evaluadas,
    }
