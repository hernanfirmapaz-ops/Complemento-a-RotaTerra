"""Rutas de hidrología estática (Fase 1) y eventos de lluvia + escorrentía NRCS-CN (Fase 2)."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from geoprocessing.rainfall.events import RainfallValidationError
from services.api.app.schemas import (
    AgronomicToolkitIn,
    AgronomicToolkitOut,
    CatalogOut,
    DailyRainfallContextOut,
    FieldObservationIn,
    FieldObservationOut,
    Hydrodynamic2DIn,
    HydrologyOut,
    HydrologyRunIn,
    RainfallEventManualIn,
    RainfallEventOut,
    RainfallLadderOut,
    RunoffRunIn,
    RunoffRunOut,
    RunoffTimelineOut,
    ScenarioComparisonOut,
    SimulateDailyRainIn,
)
from services.api.app.services import hydrology, store

router = APIRouter(prefix="/fields/{field_id}/hydrology", tags=["hydrology"])


@router.get("/catalog", response_model=CatalogOut)
def obtener_catalogo_hidrologico(field_id: str):
    return hydrology.get_hydrology_catalog()


@router.get("", response_model=HydrologyOut)
def obtener_hidrologia_estatica(field_id: str):
    try:
        store.load_field(field_id)
        return store.load_hydrology(field_id)
    except store.NotFound as error:
        raise HTTPException(
            status_code=404,
            detail="El lote no existe o todavía no tiene una corrida de hidrología estática.",
        ) from error


@router.post("/static", response_model=HydrologyOut)
def ejecutar_hidrologia_estatica(field_id: str, payload: HydrologyRunIn | None = None):
    try:
        store.load_field(field_id)
        store.load_terrain(field_id)
    except store.NotFound as error:
        raise HTTPException(
            status_code=404,
            detail="Primero debés cargar el lote y procesar su Modelo Digital de Elevación.",
        ) from error
    params = payload or HydrologyRunIn()
    return hydrology.run_static_hydrology(field_id, params)


@router.get("/rainfall-events", response_model=list[RainfallEventOut])
def listar_eventos_lluvia(field_id: str):
    try:
        store.load_field(field_id)
        return store.list_rainfall_events(field_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.post("/rainfall-events", response_model=RainfallEventOut, status_code=201)
def crear_evento_lluvia_manual(field_id: str, payload: RainfallEventManualIn):
    try:
        return hydrology.create_manual_rainfall_event(field_id, payload)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.post("/rainfall-events/import-csv", response_model=RainfallEventOut, status_code=201)
async def importar_evento_lluvia_csv(
    field_id: str,
    file: UploadFile = File(...),
    name: str = Form("Tormenta CSV"),
    source_type: str = Form("gauge"),
    declared_total_mm: float | None = Form(None),
):
    contenido = await file.read(2 * 1024 * 1024)
    try:
        return hydrology.import_csv_rainfall_event(
            field_id=field_id,
            csv_bytes=contenido,
            name=name,
            source_type=source_type,
            declared_total_mm=declared_total_mm,
        )
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error
    except RainfallValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/rainfall-events/sample", response_model=RainfallEventOut, status_code=201)
def cargar_evento_lluvia_muestra(field_id: str):
    try:
        return hydrology.load_sample_rainfall_event(field_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.get("/runoff-runs", response_model=list[RunoffRunOut])
def listar_corridas_escorrentia(field_id: str):
    try:
        return hydrology.list_runoff_runs(field_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.post("/runoff-runs", response_model=RunoffRunOut, status_code=201)
def ejecutar_corrida_escorrentia(field_id: str, payload: RunoffRunIn):
    try:
        return hydrology.execute_runoff_run(field_id, payload)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/runoff-runs/{run_id}/activate", response_model=RunoffRunOut)
def activar_corrida_escorrentia(field_id: str, run_id: str):
    try:
        return hydrology.activate_runoff_run(field_id, run_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Corrida de escorrentía no encontrada.") from error


@router.get("/compare", response_model=ScenarioComparisonOut)
def comparar_escenarios_escorrentia(
    field_id: str,
    run_a: str | None = Query(None, description="ID de la corrida base A"),
    run_b: str | None = Query(None, description="ID de la corrida comparada B"),
    run_a_id: str | None = Query(None, description="Alias alternativo run_a_id"),
    run_b_id: str | None = Query(None, description="Alias alternativo run_b_id"),
):
    id_a = run_a or run_a_id
    id_b = run_b or run_b_id
    if not id_a or not id_b:
        raise HTTPException(
            status_code=422,
            detail="Se requieren los identificadores de ambas corridas para comparar.",
        )
    try:
        return hydrology.compare_two_runs(field_id, id_a, id_b)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/runoff-runs/{run_id}/timeline", response_model=RunoffTimelineOut)
def obtener_linea_de_tiempo_escorrentia(field_id: str, run_id: str):
    try:
        return hydrology.get_runoff_timeline(field_id, run_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error


@router.post("/runoff-runs/{run_id}/simulate-2d", response_model=RunoffRunOut)
def ejecutar_solver_hidrodinamico_2d(
    field_id: str,
    run_id: str,
    payload: Hydrodynamic2DIn | None = None,
):
    try:
        params = payload or Hydrodynamic2DIn()
        return hydrology.execute_hydrodynamic_2d_on_run(field_id, run_id, params)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/observations", response_model=list[FieldObservationOut])
def listar_observaciones_campo(field_id: str):
    try:
        store.load_field(field_id)
        return store.list_observations(field_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.post("/observations", response_model=FieldObservationOut, status_code=201)
def registrar_observacion_campo(field_id: str, payload: FieldObservationIn):
    try:
        return hydrology.create_field_observation(field_id, payload)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.delete("/observations/{obs_id}", status_code=204)
def eliminar_observacion_campo(field_id: str, obs_id: str):
    try:
        hydrology.delete_field_observation(field_id, obs_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Observación no encontrada.") from error


@router.get("/export/geojson")
def exportar_paquete_geojson(field_id: str):
    try:
        pkg = hydrology.export_analysis_geojson(field_id)
        return JSONResponse(
            content=pkg,
            headers={
                "Content-Disposition": f'attachment; filename="rotaterra_hidrologia_{field_id[:8]}.geojson"'
            },
        )
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.get("/export/report", response_class=HTMLResponse)
def exportar_informe_tecnico_html(field_id: str):
    try:
        html_doc = hydrology.export_technical_report_html(field_id)
        return HTMLResponse(content=html_doc)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.get("/toolkit", response_model=AgronomicToolkitOut)
def obtener_toolkit_agronomico(field_id: str):
    try:
        store.load_field(field_id)
        return hydrology.load_agronomic_toolkit(field_id)
    except store.NotFound as error:
        raise HTTPException(
            status_code=404,
            detail="Todavía no se ejecutó el paquete de herramientas agronómicas para este lote.",
        ) from error


@router.post("/toolkit/run", response_model=AgronomicToolkitOut)
def ejecutar_toolkit_agronomico(
    field_id: str,
    payload: AgronomicToolkitIn | None = None,
):
    try:
        params = payload or AgronomicToolkitIn()
        return hydrology.run_agronomic_toolkit(field_id, params)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/daily-rainfall", response_model=DailyRainfallContextOut)
def obtener_lluvia_diaria_estimada(
    field_id: str,
    date: str | None = Query(None, description="Fecha específica YYYY-MM-DD a consultar"),
):
    """Consulta la lluvia diaria estimada (NASA POWER ~55 km) y estación SMN como referencia geográfica para el lote."""
    try:
        store.load_field(field_id)
        return hydrology.get_field_daily_rainfall(field_id, target_date=date)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail="Lote no encontrado.") from error


@router.post("/daily-rainfall/simulate")
def simular_lluvia_diaria_estimada(
    field_id: str,
    payload: SimulateDailyRainIn,
):
    """Simula la respuesta hidrológica del lote para la lluvia diaria estimada (NASA POWER ~55 km) con referencia SMN."""
    try:
        store.load_field(field_id)
        store.load_terrain(field_id)
        return hydrology.simulate_field_daily_rainfall(
            field_id=field_id,
            date_str=payload.date,
            soil_group=payload.soil_group,
            cover_code=payload.cover_code,
            cover_percent=payload.cover_percent,
            compaction_high=payload.compaction_high,
            soil_source=payload.soil_source,
        )
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/rainfall-ladder", response_model=RainfallLadderOut)
def obtener_escalera_lluvia(
    field_id: str,
    soil_id: str | None = Query(None, description="Grupo hidrológico de suelo (A, B, C, D)"),
    amc: str | None = Query(None, description="Condición de humedad antecedente (dry, medium, wet)"),
    cover_type: str | None = Query(None, description="Código de cobertura vegetal"),
    step_size_mm: int | None = Query(None, description="Paso de milímetros opcional"),
):
    """Retorna la escalera precalculada de respuesta hidrológica (10 a 150 mm) con marcas T2..T50 (Spec 031 / Issue #113)."""
    try:
        store.load_field(field_id)
        return hydrology.get_or_compute_rainfall_ladder(
            field_id=field_id,
            soil_group=soil_id,
            amc=amc,
            cover_code=cover_type,
            step_size_mm=step_size_mm,
        )
    except store.NotFound as error:
        raise HTTPException(
            status_code=404,
            detail=f"Recurso no encontrado: {error}. Debe procesar el terreno y la hidrología estática primero.",
        ) from error
    except Exception as error:
        raise HTTPException(status_code=500, detail=f"Error al calcular la escalera de lluvia: {error}") from error


@router.get("/idf")
def obtener_curvas_idf(field_id: str):
    """Retorna las curvas IDF horarias y de 24 h (T2..T50 con IC 95 % y etiqueta extrapolado) para el lote (#81)."""
    try:
        field = store.load_field(field_id)
        lon, lat = field.get("centroid", (-65.5046, -33.6786))
        from geoprocessing.rainfall.idf import get_rem_idf_for_location

        idf = get_rem_idf_for_location(lon, lat)
        if idf is None:
            return {"status": "sin_datos", "field_id": field_id, "idf": None}
        return {"status": "ok", "field_id": field_id, "idf": idf}
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error


@router.post("/wind-erosion/preload")
def precargar_viento_erosion_eolica(field_id: str):
    """Inicia en segundo plano la precarga en caché de viento horario NASA POWER (~55 km) (#93)."""
    try:
        field = store.load_field(field_id)
        centroid = field.get("centroid")
        if not centroid or len(centroid) < 2:
            raise HTTPException(status_code=409, detail="El lote no posee centroide calculado; procese el lote primero.")
        lon, lat = float(centroid[0]), float(centroid[1])
        from geoprocessing.agronomy.erosion_eolica import start_wind_preload_job

        return {"field_id": field_id, **start_wind_preload_job(lon, lat)}
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error


@router.get("/wind-erosion")
def obtener_erosion_eolica(
    field_id: str,
    crop_code: str = Query("soja_maiz_sd_buena", description="Código de cultivo/manejo para cobertura mínima recomendada"),
    ndvi: float | None = Query(None, description="NDVI medio del lote (solo cobertura verde)"),
    ndti: float | None = Query(None, description="NDTI medio del lote (rastrojo seco SWIR)"),
    declared_residue_pct: float | None = Query(None, description="Cobertura de rastrojo plano declarada (%) si no hay NDTI"),
):
    """Evalúa el riesgo de erosión eólica RWEQ del lote y cobertura mínima recomendada (#93)."""
    import json

    from geoprocessing.supuestos import SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO

    if crop_code not in SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO:
        valid_codes = sorted(SUPUESTOS_RWEQ_COBERTURA_MINIMA_CULTIVO.keys())
        raise HTTPException(
            status_code=422,
            detail=f"crop_code inválido '{crop_code}'. Valores válidos: {valid_codes}",
        )

    try:
        field = store.load_field(field_id)
        centroid = field.get("centroid")
        geometry = field.get("geometry")
        if not centroid or len(centroid) < 2:
            raise HTTPException(status_code=409, detail="El lote no posee centroide calculado; procese el lote primero.")
        if not geometry:
            raise HTTPException(status_code=409, detail="El lote no posee geometría/polígono registrado.")
        lon, lat = float(centroid[0]), float(centroid[1])

        soil_path = store.field_dir(field_id) / "soil.json"
        if not soil_path.exists():
            return {
                "status": "sin_dato_suelo",
                "field_id": field_id,
                "riesgo_eolico": "sin_dato",
                "perdida_temporada_critica_t_ha": None,
                "nota": "Sin soil.json del lote; no se inventa textura por defecto.",
            }
        try:
            soil = json.loads(soil_path.read_text(encoding="utf-8"))
        except Exception:
            return {
                "status": "sin_dato_suelo",
                "field_id": field_id,
                "riesgo_eolico": "sin_dato",
                "perdida_temporada_critica_t_ha": None,
                "nota": "soil.json ilegible; no se inventa textura por defecto.",
            }

        sand = soil.get("sand_pct")
        silt = soil.get("silt_pct")
        clay = soil.get("clay_pct")
        if sand is None or silt is None or clay is None:
            return {
                "status": "sin_dato_suelo",
                "field_id": field_id,
                "riesgo_eolico": "sin_dato",
                "perdida_temporada_critica_t_ha": None,
                "nota": "Falta textura completa (arena/limo/arcilla) en soil.json.",
            }
        om = float(soil["om_pct"]) if soil.get("om_pct") is not None else None

        from geoprocessing.agronomy.erosion_eolica import (
            compute_field_wind_erosion,
            fetch_nasa_power_hourly_climatology,
            get_wind_preload_status,
            start_wind_preload_job,
        )

        wind_data = fetch_nasa_power_hourly_climatology(lon, lat, cache_only=True)
        if wind_data is None:
            preload = get_wind_preload_status(lon, lat)
            if preload.get("status") == "procesando":
                return {
                    "status": "procesando",
                    "field_id": field_id,
                    "riesgo_eolico": "procesando",
                    "perdida_temporada_critica_t_ha": None,
                    "nota": "Precargando climatología horaria de viento NASA POWER en segundo plano.",
                }
            start_wind_preload_job(lon, lat)
            raise HTTPException(
                status_code=409,
                detail="Climatología horaria de viento sin caché local; precarga iniciada en segundo plano.",
            )

        res = compute_field_wind_erosion(
            sand_pct=float(sand),
            silt_pct=float(silt),
            clay_pct=float(clay),
            om_pct=om,
            hourly_by_year_month=wind_data["by_year_month"],
            geometry=geometry,
            ndvi=ndvi,
            ndti=ndti,
            declared_residue_pct=declared_residue_pct,
            crop_code=crop_code,
            expected_years=wind_data.get("anios_esperados"),
            wind_source_label=wind_data["fuente"],
            wind_resolution_label=wind_data["resolucion"],
        )
        return {"field_id": field_id, **res}
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error


@router.get("/monte-carlo")
def obtener_monte_carlo(field_id: str):
    """Retorna el último resultado o estado de la simulación Monte Carlo (#101)."""
    try:
        return hydrology.get_monte_carlo_status(field_id)
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error


@router.post("/monte-carlo")
def ejecutar_monte_carlo(
    field_id: str,
    background_tasks: BackgroundTasks,
    n_realizations: int | None = Query(None, ge=2, le=500, description="Cantidad de realizaciones Monte Carlo"),
    seed: int | None = Query(None, description="Semilla fija opcional para reproducibilidad"),
    precipitation_mm: float | None = Query(None, ge=0.0, le=500.0, description="Lluvia del evento (si se omite usa la última corrida)"),
    cn_ii_base: float | None = Query(None, gt=10.0, lt=100.0, description="CN II base (si se omite usa el de la última corrida)"),
):
    """Ejecuta simulación Monte Carlo (#101) o la agenda en segundo plano si supera 60 s."""
    try:
        return hydrology.run_or_schedule_monte_carlo(
            field_id=field_id,
            n_realizations=n_realizations,
            seed=seed,
            precipitation_mm=precipitation_mm,
            cn_ii_base=cn_ii_base,
            background_tasks=background_tasks,
        )
    except hydrology.MonteCarloPreconditionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except store.NotFound as error:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {error}") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


