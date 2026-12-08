"""Tests offline para Spec 036: separación depresión del terreno vs. bajo anegable (Refs #41, #47)."""

from __future__ import annotations

import types
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geoprocessing.hydrology.anegamiento import (
    NOTA_F_AGUA_PARCIAL_SIN_S1,
    compute_ponding_probability,
    summarize_depressions_vs_waterlogging,
)


def test_hondonada_seca_medanos_suelo_a_sin_jrc_ni_napa_devuelve_banda_nunca_baja_cerrada():
    # Regla Spec 036 §4: sin dato de napa (y/o sin Sentinel-1/carga), aunque suelo=A y JRC=0,
    # nunca se devuelve probabilidad "baja" cerrada sino banda ampliada con señales faltantes.
    res = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=None,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=None,
        depression_volume_m3=25_000.0,
    )
    assert res["es_banda"] is True
    assert res["prob_puntual"] is None
    assert res["clase"] != "baja"
    assert res["clase_max"] in ("media", "alta")
    assert res["prob_max"] > res["prob_min"]
    assert res["senales"]["F_napa"]["valor_texto"] == "sin dato"
    assert NOTA_F_AGUA_PARCIAL_SIN_S1 in res["nota"]
    assert "sin dato de napa" in res["nota"]

    # Incluso con F_carga medida baja (ej. lluvia escasa), si falta F_napa o Sentinel-1 sigue siendo banda
    res_con_carga = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=False,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=0.0,
        depression_volume_m3=25_000.0,
    )
    assert res_con_carga["es_banda"] is True
    assert res_con_carga["clase"] != "baja"
    assert "F_napa: sin dato" in res_con_carga["senales_faltantes"]

    # Recién cuando las 4 señales están completas y desfavorables al anegamiento, puede cerrar en "baja"
    res_completa = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=False,
        soil_group="A",
        water_table_depth_m=8.0,
        runoff_supply_m3=10.0,
        depression_volume_m3=25_000.0,
    )
    assert res_completa["es_banda"] is False
    assert res_completa["clase"] == "baja"
    assert res_completa["prob_puntual"] == res_completa["prob_min"]


def test_napa_somera_medida_eleva_probabilidad_incluso_en_suelo_grupo_a():
    profunda = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=False,
        soil_group="A",
        water_table_depth_m=8.0,
        runoff_supply_m3=5_000.0,
        depression_volume_m3=15_000.0,
    )
    somera = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=False,
        soil_group="A",
        water_table_depth_m=1.0,
        runoff_supply_m3=5_000.0,
        depression_volume_m3=15_000.0,
    )
    assert profunda["clase"] == "baja"
    assert somera["senales"]["F_napa"]["es_napa_somera"] is True
    assert somera["prob_min"] > profunda["prob_min"]
    assert somera["clase_min"] in ("media", "alta")


def test_grace_no_reemplaza_f_napa_sin_dato():
    res = compute_ponding_probability(
        jrc_occurrence_pct=0.0,
        sentinel1_water_detected=False,
        soil_group="A",
        water_table_depth_m=None,
        grace_percentile=85.0,
        runoff_supply_m3=1_000.0,
        depression_volume_m3=10_000.0,
    )
    assert res["senales"]["F_napa"]["estado"] == "sin dato"
    assert res["senales"]["F_napa"]["valor_texto"] == "sin dato"
    assert res["senales"]["F_napa"]["grace_contexto_regional_percentil"] == 85.0
    assert res["es_banda"] is True
    assert res["clase"] != "baja"


def test_summarize_separa_depresion_terreno_de_bajo_anegable():
    dep_laguna = types.SimpleNamespace(id=1, area_ha=12.0, volume_m3=8_000.0, max_depth_m=1.4)
    dep_medano = types.SimpleNamespace(id=2, area_ha=54.63, volume_m3=30_000.0, max_depth_m=1.1)

    dep_id_grid = np.zeros((10, 10), dtype=np.int32)
    dep_id_grid[1:3, 1:3] = 1
    dep_id_grid[5:8, 5:8] = 2
    mask = np.ones((10, 10), dtype=bool)
    jrc = np.zeros((10, 10), dtype=float)
    jrc[1:3, 1:3] = 40.0  # Solo la depresión 1 tiene agua persistente en JRC

    # Con señales completas: depresion_terreno_ha incluye las dos cubetas, bajos_anegables_ha solo la de laguna/agua
    res_full = summarize_depressions_vs_waterlogging(
        depressions_in_field=[dep_laguna, dep_medano],
        jrc_occurrence_grid=jrc,
        dep_id_grid=dep_id_grid,
        mascara_lote=mask,
        soil_group="A",
        water_table_depth_m=8.0,
        runoff_supply_m3=500.0,
        sentinel1_water_detected=False,
    )
    assert res_full["depresion_terreno_ha"] == pytest.approx(66.63, abs=1e-4)
    assert res_full["bajos_anegables_ha"] == pytest.approx(12.0, abs=1e-4)
    assert res_full["bajos_anegables_ha"] < res_full["depresion_terreno_ha"]

    # Escenario ventana ciega (66,63 ha sin JRC > 0, sin Sentinel-1, sin napa, sin corrida)
    jrc_cero = np.zeros((10, 10), dtype=float)
    res_ciega = summarize_depressions_vs_waterlogging(
        depressions_in_field=[dep_laguna, dep_medano],
        jrc_occurrence_grid=jrc_cero,
        dep_id_grid=dep_id_grid,
        mascara_lote=mask,
        soil_group="A",
        water_table_depth_m=None,
        runoff_supply_m3=None,
        sentinel1_water_detected=None,
    )
    assert res_ciega["depresion_terreno_ha"] == pytest.approx(66.63, abs=1e-4)
    assert res_ciega["bajos_anegables_ha"] is None
    assert res_ciega["bajos_anegables_rango_min_ha"] == pytest.approx(0.0, abs=1e-4)
    assert res_ciega["bajos_anegables_rango_max_ha"] == pytest.approx(66.63, abs=1e-4)
    assert res_ciega["probabilidad_anegamiento"]["es_banda"] is True


def test_api_hydrology_runoff_y_observaciones_separan_depresion_y_bajo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from geoprocessing.hydrology import flowpath
    from services.api.app import schemas
    from services.api.app.services import hydrology as hydro_svc
    from services.api.app.services import observaciones as obs_svc
    from services.api.app.services import store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "fields")
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(flowpath, "fetch_jrc_occurrence_grid", lambda dem: np.zeros(dem.z.shape, dtype=np.float32))
    monkeypatch.setattr(flowpath, "fetch_ign_hydrography_lines", lambda bbox: [])

    field_id = "abcdef0123456789"
    fdir = store.field_dir(field_id)
    fdir.mkdir(parents=True, exist_ok=True)

    # DEM UTM con una depresión real > umbral en llanura (cota 450 m, hondonada de 1.5 m)
    ny, nx = 24, 24
    res_m = 30.0
    yy, xx = np.mgrid[0:ny, 0:nx]
    dem_z = (452.0 + 0.02 * xx).astype(np.float32)
    dem_z[8:16, 8:16] = 450.4  # cubeta de 1.6 m (> 0.88 m D-003)
    transform = from_origin(260_000.0, 6_250_000.0, res_m, res_m)
    with rasterio.open(
        fdir / "dem_utm.tif",
        "w",
        driver="GTiff",
        height=ny,
        width=nx,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
        nodata=np.nan,
    ) as dst:
        dst.write(dem_z, 1)

    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:32720", "EPSG:4326", always_xy=True)
    coords_utm = [
        (260_000.0 + 60.0, 6_250_000.0 - 60.0),
        (260_000.0 + (nx - 2) * res_m, 6_250_000.0 - 60.0),
        (260_000.0 + (nx - 2) * res_m, 6_250_000.0 - (ny - 2) * res_m),
        (260_000.0 + 60.0, 6_250_000.0 - (ny - 2) * res_m),
        (260_000.0 + 60.0, 6_250_000.0 - 60.0),
    ]
    ring = [list(tr.transform(x, y)) for x, y in coords_utm]
    geom = {"type": "Polygon", "coordinates": [ring]}
    c_lon = float(np.mean([p[0] for p in ring[:-1]]))
    c_lat = float(np.mean([p[1] for p in ring[:-1]]))

    field_doc = {
        "id": field_id,
        "name": "Lote Médanos Spec 036",
        "area_ha": 40.0,
        "centroid": [c_lon, c_lat],
        "bbox": [min(p[0] for p in ring), min(p[1] for p in ring), max(p[0] for p in ring), max(p[1] for p in ring)],
        "utm_epsg": 32720,
        "geometry": geom,
        "created_at": store.now_iso(),
        "has_terrain": True,
        "has_hydrology": False,
    }
    store.save_field(field_doc)
    store.save_terrain(field_id, {
        "field_id": field_id,
        "processed_at": store.now_iso(),
        "source": {"source_id": "copernicus_glo30", "source_name": "Copernicus GLO-30", "nominal_resolution_m": 30.0},
        "quality": {"pixel_size_m": 30.0, "field_area_ha": 40.0, "vertical_datum": "EGM2008", "warnings": []},
        "parameters": {"buffer_m": 150.0},
    })

    hydro_doc = hydro_svc.run_static_hydrology(field_id, schemas.HydrologyRunIn(conditioning_mode="preserve"))
    summary = hydro_doc["summary"]
    assert summary["depresion_terreno_ha"] > 0.0
    assert summary["depresion_terreno_m3"] > 0.0
    assert summary["depresion_profundidad_max_m"] > 0.8
    assert summary["bajos_anegables_ha"] is None
    assert summary["probabilidad_anegamiento"]["es_banda"] is True
    assert NOTA_F_AGUA_PARCIAL_SIN_S1 in summary["probabilidad_anegamiento"]["nota"]
    assert "sin dato de napa" in summary["probabilidad_anegamiento"]["nota"]

    # Guardar evento sintético y correr sin dato de napa vs con napa somera
    ev_id = "ev_1"
    store.save_rainfall_events(field_id, [{
        "id": ev_id,
        "name": "Tormenta 80 mm",
        "total_mm": 80.0,
        "source_type": "manual",
        "warnings": [],
    }])

    run_sin_napa = hydro_svc.execute_runoff_run(
        field_id,
        schemas.RunoffRunIn(rainfall_event_id=ev_id, soil_group="A"),
    )
    assert run_sin_napa["depresion_terreno_ha"] == summary["depresion_terreno_ha"]
    assert run_sin_napa["probabilidad_anegamiento"]["es_banda"] is True
    assert run_sin_napa["probabilidad_anegamiento"]["senales"]["F_napa"]["valor_texto"] == "sin dato"
    assert run_sin_napa["probabilidad_anegamiento"]["clase"] != "baja"

    run_napa_somera = hydro_svc.execute_runoff_run(
        field_id,
        schemas.RunoffRunIn(rainfall_event_id=ev_id, soil_group="A", water_table_depth_m=1.0),
    )
    assert (
        run_napa_somera["probabilidad_anegamiento"]["prob_min"]
        > run_sin_napa["probabilidad_anegamiento"]["prob_min"]
    )
    assert run_napa_somera["probabilidad_anegamiento"]["senales"]["F_napa"]["es_napa_somera"] is True

    obs = obs_svc.observaciones_del_lote(field_id, run_id=run_sin_napa["id"])
    by_var = {o["variable"]: o for o in obs}
    assert by_var["depresion_terreno_ha"]["valor"] == summary["depresion_terreno_ha"]
    assert by_var["depresion_terreno_m3"]["valor"] == summary["depresion_terreno_m3"]
    assert by_var["depresion_profundidad_max_m"]["valor"] == summary["depresion_profundidad_max_m"]
    assert "bajos_anegables_ha" in by_var
    assert by_var["probabilidad_anegamiento_min"]["valor"] is not None
    assert by_var["probabilidad_anegamiento_max"]["valor"] is not None


def test_soil_json_corrupto_emite_log_warning_y_f_suelo_ilegible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    import logging

    from geoprocessing.hydrology import flowpath
    from services.api.app import schemas
    from services.api.app.services import hydrology as hydro_svc
    from services.api.app.services import store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "fields_corrupt")
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(flowpath, "fetch_jrc_occurrence_grid", lambda dem: np.zeros(dem.z.shape, dtype=np.float32))
    monkeypatch.setattr(flowpath, "fetch_ign_hydrography_lines", lambda bbox: [])

    field_id = "fedcba9876543210"
    fdir = store.field_dir(field_id)
    fdir.mkdir(parents=True, exist_ok=True)

    ny, nx = 20, 20
    res_m = 30.0
    _, xx = np.mgrid[0:ny, 0:nx]
    dem_z = (452.0 + 0.02 * xx).astype(np.float32)
    dem_z[6:14, 6:14] = 450.2
    transform = from_origin(260_000.0, 6_250_000.0, res_m, res_m)
    with rasterio.open(
        fdir / "dem_utm.tif",
        "w",
        driver="GTiff",
        height=ny,
        width=nx,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
        nodata=np.nan,
    ) as dst:
        dst.write(dem_z, 1)

    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:32720", "EPSG:4326", always_xy=True)
    coords_utm = [
        (260_000.0 + 60.0, 6_250_000.0 - 60.0),
        (260_000.0 + (nx - 2) * res_m, 6_250_000.0 - 60.0),
        (260_000.0 + (nx - 2) * res_m, 6_250_000.0 - (ny - 2) * res_m),
        (260_000.0 + 60.0, 6_250_000.0 - (ny - 2) * res_m),
        (260_000.0 + 60.0, 6_250_000.0 - 60.0),
    ]
    ring = [list(tr.transform(x, y)) for x, y in coords_utm]
    c_lon = float(np.mean([p[0] for p in ring[:-1]]))
    c_lat = float(np.mean([p[1] for p in ring[:-1]]))

    store.save_field({
        "id": field_id,
        "name": "Lote Soil Corrupto",
        "area_ha": 25.0,
        "centroid": [c_lon, c_lat],
        "bbox": [min(p[0] for p in ring), min(p[1] for p in ring), max(p[0] for p in ring), max(p[1] for p in ring)],
        "utm_epsg": 32720,
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "created_at": store.now_iso(),
        "has_terrain": True,
        "has_hydrology": False,
    })
    store.save_terrain(field_id, {
        "field_id": field_id,
        "processed_at": store.now_iso(),
        "source": {"source_id": "copernicus_glo30", "source_name": "Copernicus GLO-30", "nominal_resolution_m": 30.0},
        "quality": {"pixel_size_m": 30.0, "field_area_ha": 25.0, "vertical_datum": "EGM2008", "warnings": []},
        "parameters": {"buffer_m": 150.0},
    })

    # Escribir soil.json corrupto
    (fdir / "soil.json").write_text("{corrupto_json_sin_cerrar", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        hydro_doc = hydro_svc.run_static_hydrology(field_id, schemas.HydrologyRunIn(conditioning_mode="preserve"))

    assert any("soil.json" in rec.message and field_id in rec.message for rec in caplog.records)
    prob = hydro_doc["summary"]["probabilidad_anegamiento"]
    assert prob["senales"]["F_suelo"]["estado"] == "sin dato (soil.json ilegible)"
    assert prob["senales"]["F_suelo"]["nota"] == "sin dato (soil.json ilegible)"
    assert "F_suelo: sin dato (soil.json ilegible)" in prob["senales_faltantes"]
    assert "sin dato (soil.json ilegible)" in prob["nota"]
    assert prob["es_banda"] is True
    assert prob["clase"] != "baja"
