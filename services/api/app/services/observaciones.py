"""Salida del módulo para Rotaterra en el contrato `Observacion` de N4-4-1.2 (spec 011).

Solo lee resultados ya calculados: no dispara cálculos ni consultas a internet.
Nunca inventa un valor: lo que falta sale con `valor=None`, `calidad="descartada"` y el motivo.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from geoprocessing.rainfall.rem_sanluis import REM_ATTRIBUTION
from services.api.app.services import store

FUENTE_MODELO = "Complemento RotaTerra"  # resultados calculados por este módulo
MAX_FUENTE = 32
GRUPOS = {"A": 1, "B": 2, "C": 3, "D": 4}


def _fecha(texto: str | None) -> str:
    if texto:
        try:
            return datetime.fromisoformat(texto.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            pass
    return date.today().isoformat()


def _fuente(nombre: str | None) -> str:
    nombre = (nombre or FUENTE_MODELO).strip() or FUENTE_MODELO
    return nombre[:MAX_FUENTE]


def _obs(lote_id, fecha, variable, valor, unidad, fuente, resolucion_m, calidad, nota="") -> dict:
    if valor is None:
        calidad = "descartada"
    return {
        "lote_id": lote_id,
        "fecha": fecha,
        "variable": variable,
        "valor": None if valor is None else round(float(valor), 4),
        "unidad": unidad,
        "fuente": _fuente(fuente),
        "resolucion_m": int(round(resolucion_m or 0)),
        "calidad": calidad,
        "nota": nota,
    }


def _cargar(fn, *args):
    try:
        return fn(*args)
    except store.NotFound:
        return None


def _leer_json(ruta) -> dict | None:
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else None


def _elegir_corrida(runs: list[dict], run_id: str | None) -> dict | None:
    if run_id:
        for r in runs:
            if r.get("id") == run_id:
                return r
        raise store.NotFound(f"runoff_run:{run_id}")
    activas = [r for r in runs if r.get("is_active")]
    candidatas = activas or runs
    return max(candidatas, key=lambda r: r.get("created_at", "")) if candidatas else None


def observaciones_del_lote(field_id: str, run_id: str | None = None) -> list[dict]:
    field = store.load_field(field_id)
    lote = field_id
    terreno = _cargar(store.load_terrain, field_id)
    hidro = _cargar(store.load_hydrology, field_id)
    runs = store.list_runoff_runs(field_id)
    corrida = _elegir_corrida(runs, run_id)
    carpeta = store.field_dir(field_id)
    suelo = _leer_json(carpeta / "soil.json")
    toolkit = _leer_json(carpeta / "toolkit.json")

    out: list[dict] = []

    # --- Relieve ---
    fuente_mde = (terreno or {}).get("source", {}).get("source_name")
    res_mde = (terreno or {}).get("quality", {}).get("pixel_size_m") or (terreno or {}).get("source", {}).get(
        "nominal_resolution_m"
    )
    cal_mde = "buena" if res_mde and float(res_mde) <= 5 else "dudosa"
    f_terr = _fecha((terreno or {}).get("processed_at"))
    sin_relieve = "Sin relieve procesado para el lote."
    area = (terreno or {}).get("quality", {}).get("field_area_ha") or field.get("area_ha")
    out.append(_obs(lote, f_terr, "superficie_lote_ha", area, "ha", "Polígono del lote", 0, "buena",
                    "" if area is not None else "Sin superficie calculada."))

    resumen = (hidro or {}).get("summary", {})
    f_hid = _fecha((hidro or {}).get("processed_at"))
    sin_hidro = "Sin hidrología estática calculada para el lote."
    from services.api.app.services.hydrology import (
        SIERRA_LEGACY_WARNING_CODE,
        SIERRA_PRECISION_WARNING,
        SIERRA_WARNING_CODE,
    )

    sierra_aviso = (
        SIERRA_PRECISION_WARNING
        if (resumen.get("depression_threshold_d003") or {}).get("zona") == "sierra"
        or bool(resumen.get("aviso_zona"))
        or any(
            w.get("code") in (SIERRA_WARNING_CODE, SIERRA_LEGACY_WARNING_CODE)
            for w in (terreno or {}).get("quality", {}).get("warnings", [])
        )
        else None
    )
    nota_mde = f"Datum {terreno['quality'].get('vertical_datum')}" if terreno else sin_relieve
    if sierra_aviso and resumen.get("mean_slope_in_field_pct") is not None:
        nota_mde = f"{nota_mde} · {sierra_aviso}"
    out.append(_obs(lote, f_hid, "pendiente_media_pct", resumen.get("mean_slope_in_field_pct"), "%",
                    fuente_mde, res_mde, cal_mde,
                    nota_mde if resumen.get("mean_slope_in_field_pct") is not None else sin_hidro))
    for variable, clave, unidad in (
        ("bajos_area_ha", "total_depression_area_in_field_ha", "ha"),
        ("bajos_volumen_m3", "total_depression_volume_in_field_m3", "m³"),
        ("depresion_terreno_ha", "depresion_terreno_ha", "ha"),
        ("depresion_terreno_m3", "depresion_terreno_m3", "m³"),
        ("depresion_profundidad_max_m", "depresion_profundidad_max_m", "m"),
        ("aporte_externo_ha", "external_inflow_ha", "ha"),
    ):
        valor = resumen.get(clave) if hidro else None
        if valor is None and hidro and clave in ("depresion_terreno_ha", "depresion_terreno_m3", "depresion_profundidad_max_m"):
            fallback_map = {
                "depresion_terreno_ha": "total_depression_area_in_field_ha",
                "depresion_terreno_m3": "total_depression_volume_in_field_m3",
                "depresion_profundidad_max_m": "max_depression_depth_in_field_m",
            }
            valor = resumen.get(fallback_map[clave])
        nota_item = (sierra_aviso or "") if valor is not None else sin_hidro
        out.append(_obs(lote, f_hid, variable, valor, unidad, fuente_mde, res_mde, cal_mde, nota_item))

    # --- Bajo anegable y probabilidad de anegamiento (Spec 036) ---
    prob_obj = (corrida or {}).get("probabilidad_anegamiento") or resumen.get("probabilidad_anegamiento")
    f_aneg = _fecha((corrida or {}).get("created_at")) if corrida else f_hid
    bajos_ha_val = (corrida or {}).get("bajos_anegables_ha")
    if bajos_ha_val is None:
        bajos_ha_val = resumen.get("bajos_anegables_ha")
    r_min_ha = resumen.get("bajos_anegables_rango_min_ha")
    r_max_ha = resumen.get("bajos_anegables_rango_max_ha")
    if bajos_ha_val is not None:
        nota_bajos = (prob_obj or {}).get("nota") or "Bajo anegable confirmado."
        cal_bajos = "dudosa" if (prob_obj or {}).get("es_banda") else cal_mde
    elif hidro:
        rango_txt = (
            f"Rango posible {r_min_ha:.2f}–{r_max_ha:.2f} ha"
            if r_min_ha is not None and r_max_ha is not None
            else "Sin confirmación completa"
        )
        nota_bajos = f"{rango_txt}. {(prob_obj or {}).get('nota') or 'Faltan señales para cerrar área anegable.'}"
        cal_bajos = "descartada"
    else:
        nota_bajos = sin_hidro
        cal_bajos = "descartada"
    out.append(_obs(lote, f_aneg, "bajos_anegables_ha", bajos_ha_val, "ha", FUENTE_MODELO, res_mde, cal_bajos, nota_bajos))

    if prob_obj:
        es_banda = bool(prob_obj.get("es_banda"))
        nota_prob = str(prob_obj.get("nota") or "")
        cal_prob = "dudosa" if es_banda else "buena"
        out.append(_obs(
            lote,
            f_aneg,
            "probabilidad_anegamiento",
            prob_obj.get("prob_puntual"),
            "0-1",
            FUENTE_MODELO,
            res_mde,
            cal_prob if prob_obj.get("prob_puntual") is not None else "descartada",
            nota_prob,
        ))
        out.append(_obs(lote, f_aneg, "probabilidad_anegamiento_min", prob_obj.get("prob_min"), "0-1", FUENTE_MODELO, res_mde, cal_prob, nota_prob))
        out.append(_obs(lote, f_aneg, "probabilidad_anegamiento_max", prob_obj.get("prob_max"), "0-1", FUENTE_MODELO, res_mde, cal_prob, nota_prob))
    else:
        for var_p in ("probabilidad_anegamiento", "probabilidad_anegamiento_min", "probabilidad_anegamiento_max"):
            out.append(_obs(lote, _fecha(None), var_p, None, "0-1", FUENTE_MODELO, 0, "descartada", sin_hidro))

    # --- Suelo (spec 004) ---
    tiene_suelo = bool(suelo and suelo.get("soil_group"))
    cal_suelo = suelo.get("quality", "descartada") if tiene_suelo else "descartada"
    fuente_suelo = suelo.get("source_label", "").split(" · ")[0] if tiene_suelo else "Sin fuente de suelos"
    res_suelo = suelo.get("resolution_m") if tiene_suelo else 0
    nota_suelo = "" if tiene_suelo else "No se consultó o no hay datos de suelo para el lote."
    for variable, clave in (("arcilla_pct", "clay_pct"), ("arena_pct", "sand_pct"), ("limo_pct", "silt_pct")):
        out.append(_obs(lote, _fecha(None), variable, suelo.get(clave) if tiene_suelo else None, "%",
                        fuente_suelo, res_suelo, cal_suelo, nota_suelo))
    grupo = suelo.get("soil_group") if tiene_suelo else None
    out.append(_obs(lote, _fecha(None), "grupo_hidrologico", GRUPOS.get(grupo) if grupo else None, "código 1-4",
                    fuente_suelo, res_suelo, cal_suelo,
                    f"Grupo {grupo} ({suelo.get('texture_class')}); 1=A, 2=B, 3=C, 4=D" if grupo else nota_suelo))

    # --- Corrida de lluvia y escurrimiento ---
    sin_corrida = "Sin corrida de lluvia y escurrimiento para el lote."
    if corrida:
        f_run = _fecha(corrida.get("created_at"))
        cn = corrida.get("cn_result", {})
        esp = corrida.get("spatial_summary", {})
        nivel = (corrida.get("confidence") or {}).get("level")
        cal_run = "buena" if nivel == "alto" else "dudosa"
        eventos = {e.get("id"): e for e in store.list_rainfall_events(field_id)}
        ev_corrida = eventos.get(corrida.get("rainfall_event_id"), {})
        tipo_lluvia = str(ev_corrida.get("source_type") or "")
        nota_run = f"Corrida '{corrida.get('name', '')}' · confianza {nivel or 'sin evaluar'}"
        cal_lluvia = "buena" if tipo_lluvia.lower() in ("gauge", "pluviometro", "local_pluviometer", "rem_san_luis") else "dudosa"
        fuente_lluvia = corrida.get("rainfall_event_name") or FUENTE_MODELO
        nota_lluvia = nota_run
        if tipo_lluvia == "REM_SAN_LUIS" or corrida.get("rem_attribution"):
            rem_attr = corrida.get("rem_attribution") or ev_corrida.get("source_metadata", {}).get("attribution") or REM_ATTRIBUTION
            fuente_lluvia = "REM San Luis (ULP)"
            nota_lluvia = f"{nota_run} · {rem_attr}"
        out.append(_obs(lote, f_run, "lluvia_evento_mm", cn.get("precipitation_mm"), "mm",
                        fuente_lluvia, 0, cal_lluvia, nota_lluvia))
        coef = cn.get("runoff_coefficient")
        rango = cn.get("runoff_range") or {}
        q_min = rango.get("q_min_mm")
        q_max = rango.get("q_max_mm")
        nota_q = nota_run
        if q_min is not None and q_max is not None:
            nota_q = f"{nota_run} · Rango AMC I–III, λ 0,20 / 0,05: {q_min:.2f}–{q_max:.2f} mm"
        out.append(_obs(lote, f_run, "escurrimiento_mm", cn.get("runoff_q_mm"), "mm", FUENTE_MODELO, res_mde, cal_run, nota_q))
        for variable, valor, unidad in (
            ("escurrimiento_rango_min_mm", q_min, "mm"),
            ("escurrimiento_rango_max_mm", q_max, "mm"),
            ("coeficiente_escurrimiento_pct", None if coef is None else coef * 100.0, "%"),
            ("volumen_escurrido_m3", esp.get("field_runoff_generated_m3"), "m³"),
        ):
            out.append(_obs(lote, f_run, variable, valor, unidad, FUENTE_MODELO, res_mde, cal_run if valor is not None else "descartada", nota_q if "rango" in variable else nota_run))
        pico_val = esp.get("caudal_pico_m3_s") if "caudal_pico_m3_s" in esp else esp.get("peak_discharge_m3_s")
        pico_estado = esp.get("caudal_pico_estado") or "descartado: requiere hidrograma (#75)"
        out.append(_obs(lote, f_run, "caudal_pico_m3_s", pico_val, "m³/s", FUENTE_MODELO, res_mde,
                        "descartada" if pico_val is None else cal_run,
                        pico_estado if pico_val is None else nota_run))
        h2d = corrida.get("hydrodynamic_2d_summary") or {}
        encharcada = h2d.get("ponded_area_in_field_ha")
        out.append(_obs(lote, f_run, "area_encharcada_ha", encharcada, "ha", FUENTE_MODELO, res_mde, cal_run,
                        nota_run if encharcada is not None else
                        "La corrida no tiene simulación 2D: el área encharcada no se estima."))
    else:
        for variable, unidad in (("lluvia_evento_mm", "mm"), ("escurrimiento_mm", "mm"),
                                 ("escurrimiento_rango_min_mm", "mm"), ("escurrimiento_rango_max_mm", "mm"),
                                 ("coeficiente_escurrimiento_pct", "%"), ("volumen_escurrido_m3", "m³"),
                                 ("caudal_pico_m3_s", "m³/s"), ("area_encharcada_ha", "ha")):
            out.append(_obs(lote, _fecha(None), variable, None, unidad, FUENTE_MODELO, 0, "descartada", sin_corrida))

    # --- Erosión (USLE por tormenta) ---
    usle = (toolkit or {}).get("erosion_usle") or {}
    perdida = usle.get("mean_soil_loss_t_ha")
    out.append(_obs(lote, _fecha((toolkit or {}).get("processed_at")), "perdida_suelo_t_ha", perdida, "t/ha",
                    "USLE (Wischmeier y Smith)", res_mde, "dudosa",
                    "Pérdida media por la tormenta analizada" if perdida is not None
                    else "Sin herramientas agronómicas calculadas para el lote."))
    return out
