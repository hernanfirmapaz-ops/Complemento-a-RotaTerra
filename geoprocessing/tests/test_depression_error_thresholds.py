"""Pruebas de umbrales de depresión y encharcamiento según error del DEM (Paso 3 / SDD §6.2).

Verifica:
1. Umbrales de acondicionamiento hidrológico (max_fill_depth_m, max_fill_area_m2, min_depression_depth_m)
   tomados como supuestos metodológicos calibrables desde geoprocessing.supuestos.
2. Clasificación de depresiones: las de profundidad menor al umbral de precisión vertical (1 × NMAD, 1,1 m
   por defecto) se marcan como "no distinguibles del error del DEM", no suman al volumen/área anegable real
   ni se dibujan como bajo real.
3. Advertencia en QualityReport cuando más del 50% de las depresiones detectadas son artefactos potenciales.
4. Registro del modo de condicionamiento aplicado ('breach' o 'fill_small') en informe y parámetros.
"""

from __future__ import annotations

import numpy as np
from rasterio.transform import from_origin

from geoprocessing import supuestos
from geoprocessing.dem.quality import check_depression_artifacts
from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.conditioning import condition_dem


def _make_dem(z: np.ndarray, pixel: float = 10.0) -> Dem:
    ny, nx = z.shape
    transform = from_origin(500_000.0, 6_000_000.0, pixel, pixel)
    return Dem(z=z.astype("float32"), transform=transform, crs="EPSG:32720")


def test_depression_thresholds_defaults_from_supuestos(monkeypatch):
    """Valida D-003: σ_NMAD por zona, k_confianza=1.645, los 3 umbrales, respaldo conservador y edición."""
    assert supuestos.SUPUESTO_DEPRESION_MAX_FILL_DEPTH_M.valor == 0.35
    assert supuestos.SUPUESTO_DEPRESION_MAX_FILL_AREA_M2.valor == 4500.0
    assert supuestos.SUPUESTO_DEPRESION_MIN_DEPTH_M.valor == 0.05
    # Spec 014 conservado aparte (contradicción abierta)
    assert supuestos.SUPUESTO_DEPRESION_ACCURACY_NMAD_M.valor == 1.15
    assert "contradicción abierta" in supuestos.SUPUESTO_DEPRESION_ACCURACY_NMAD_M.fuente_referencia

    # D-003 / D-005: σ_NMAD y k_confianza
    fuente_d003 = (
        "docs/registro-decisiones.md D-003 y D-005; validación ICESat-2 ATL08 v7 vs Copernicus GLO-30 "
        "2019–2025 (corrida 46534757239), issue #20"
    )
    fuente_d012 = "D-012, corrida 48123103059, zona por pendiente regional D-010"

    assert supuestos.SUPUESTO_DEPRESION_K_CONFIANZA.editable is True
    assert supuestos.SUPUESTO_DEPRESION_K_CONFIANZA.fuente_referencia == fuente_d003

    # D-012 actualiza los tres sigmas por zona recalculados con pendiente regional D-010 (sin marca "orientativo" en sierra, N ≈ 11.000)
    for s in (
        supuestos.SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M,
        supuestos.SUPUESTO_DEM_SIGMA_NMAD_PIEDEMONTE_M,
        supuestos.SUPUESTO_DEM_SIGMA_NMAD_SIERRA_M,
    ):
        assert s.editable is True
        assert s.fuente_referencia == fuente_d012
        assert "orientativo" not in s.fuente_referencia.lower()
        assert "orientativo" not in s.motivo.lower()

    assert supuestos.SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M.valor == 0.34
    assert supuestos.SUPUESTO_DEM_SIGMA_NMAD_PIEDEMONTE_M.valor == 0.42
    assert supuestos.SUPUESTO_DEM_SIGMA_NMAD_SIERRA_M.valor == 0.98
    assert supuestos.SUPUESTO_DEPRESION_K_CONFIANZA.valor == 1.645

    # Los tres umbrales derivados por D-012 (k * sqrt(2) * sigma = 0.79 / 0.98 / 2.28 m)
    r_llanura = supuestos.get_depression_threshold_for_zone("llanura_medanosa")
    r_piedemonte = supuestos.get_depression_threshold_for_zone("piedemonte")
    r_sierra = supuestos.get_depression_threshold_for_zone("sierra")
    assert r_llanura["umbral_profundidad_m"] == 0.79
    assert r_piedemonte["umbral_profundidad_m"] == 0.98
    assert r_sierra["umbral_profundidad_m"] == 2.28
    assert r_sierra["nota"] == fuente_d012

    # Respaldo conservador cuando no se puede determinar la zona (D-012: 2.28 m)
    r_indet = supuestos.get_depression_threshold_for_zone(None)
    assert r_indet["zona_indeterminada"] is True
    assert r_indet["umbral_profundidad_m"] == 2.28
    assert "conservador" in str(r_indet["nota"]).lower()

    # Edición del sigma actualiza el umbral calculado y condition_dem
    from dataclasses import replace

    monkeypatch.setattr(
        supuestos,
        "SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M",
        replace(supuestos.SUPUESTO_DEM_SIGMA_NMAD_LLANURA_M, valor=0.50),
    )
    r_edit = supuestos.get_depression_threshold_for_zone("llanura_medanosa")
    assert r_edit["sigma_nmad_m"] == 0.50
    assert r_edit["umbral_profundidad_m"] == 1.16  # 1.645 * sqrt(2) * 0.50 = 1.163 -> 1.16


def test_depressions_distinguishability_against_vertical_accuracy():
    """Depresiones con profundidad < 1 × NMAD se clasifican como no distinguibles del error."""
    nx, ny = 40, 40
    pixel = 10.0
    # Plano suave con pendiente general hacia el Este
    x = np.arange(nx) * pixel
    xx, _ = np.meshgrid(x, np.arange(ny) * pixel)
    z = (100.0 - 0.01 * xx).astype("float32")

    # Depresión 1: profundidad 0.5 m (< 1.15 m de Copernicus NMAD)
    z[10:15, 10:15] -= 0.50

    # Depresión 2: profundidad 1.8 m (>= 1.15 m, bajo real distinguible)
    z[25:32, 25:32] -= 1.80

    dem = _make_dem(z, pixel=pixel)
    mascara = np.ones((ny, nx), dtype=bool)

    # Ejecutar con precisión vertical de 1.15 m
    z_cond, sink_depth_m, dep_id_grid, depressions = condition_dem(
        dem,
        mascara,
        mode="preserve",
        vertical_accuracy_m=1.15,
    )

    assert len(depressions) == 2
    # Ordenadas por volumen (la de 1.8 m es mayor)
    dep_real = next(d for d in depressions if d.max_depth_m > 1.0)
    dep_art = next(d for d in depressions if d.max_depth_m < 1.0)

    assert dep_real.is_real is True
    assert dep_real.classification == "real"

    assert dep_art.is_real is False
    assert dep_art.classification == "no_distinguible_del_error_dem"


def test_quality_report_warning_when_majority_of_depressions_are_below_error_threshold():
    """Genera QualityWarning con código 'depresiones_artefacto_dem' si > 50% de depresiones son menores al umbral."""
    nx, ny = 50, 50
    pixel = 10.0
    xx, _ = np.meshgrid(np.arange(nx) * pixel, np.arange(ny) * pixel)
    z = (100.0 - 0.01 * xx).astype("float32")

    # Crear 3 depresiones: 2 chicas (0.4 m, 0.6 m) y 1 grande (2.0 m)
    z[5:9, 5:9] -= 0.40
    z[15:19, 15:19] -= 0.60
    z[30:38, 30:38] -= 2.00

    dem = _make_dem(z, pixel=pixel)
    mascara = np.ones((ny, nx), dtype=bool)

    _, _, _, depressions = condition_dem(dem, mascara, mode="preserve", vertical_accuracy_m=1.15)
    assert len(depressions) == 3

    # 2 de 3 (< 1.15 m) -> 66.7% > 50%: debe disparar el warning
    warn = check_depression_artifacts(depressions, vertical_accuracy_m=1.15, source_name="Copernicus DEM GLO-30 (ESA)")
    assert warn is not None
    assert warn.code == "depresiones_artefacto_dem"
    assert warn.level == "advertencia"
    assert "2 depresiones de 3 (<1.15 m) podrían ser artefactos del DEM Copernicus (error vertical ±1.15 m)" in warn.message


def test_quality_report_no_warning_when_minority_are_below_error():
    """No genera advertencia si las depresiones dudosas son <= 50%."""
    nx, ny = 50, 50
    pixel = 10.0
    xx, _ = np.meshgrid(np.arange(nx) * pixel, np.arange(ny) * pixel)
    z = (100.0 - 0.01 * xx).astype("float32")

    # 1 chica (0.4 m) y 2 grandes (1.5 m, 2.0 m)
    z[5:9, 5:9] -= 0.40
    z[15:23, 15:23] -= 1.50
    z[30:38, 30:38] -= 2.00

    dem = _make_dem(z, pixel=pixel)
    mascara = np.ones((ny, nx), dtype=bool)

    _, _, _, depressions = condition_dem(dem, mascara, mode="preserve", vertical_accuracy_m=1.15)
    assert len(depressions) == 3

    # 1 de 3 (< 1.15 m) -> 33.3% <= 50%: no dispara warning
    warn = check_depression_artifacts(depressions, vertical_accuracy_m=1.15, source_name="Copernicus")
    assert warn is None


def test_hydrology_vertical_nmad_local_priority_and_unknown_source():
    """Restituye prioridad de vertical_nmad_local_m y marca fuente_dem_desconocida sin asumir Copernicus."""
    from services.api.app.services.hydrology import _compute_depression_threshold_for_source

    nx, ny = 24, 24
    pixel = 30.0
    xx, _ = np.meshgrid(np.arange(nx) * pixel, np.arange(ny) * pixel)
    # Pendiente suave < 1.5 % -> llanura_medanosa (Copernicus sería 0.88 m)
    z = (100.0 - 0.005 * xx).astype("float32")
    dem = _make_dem(z, pixel=pixel)
    mascara = np.ones((ny, nx), dtype=bool)

    # 1. DEM propio RTK/drone con vertical_nmad_local_m = 0.05 m -> 1.645 * sqrt(2) * 0.05 = 0.12 m
    zone1, info1, umb1, desc1 = _compute_depression_threshold_for_source(
        dem, mascara, {"source_id": "copernicus_glo30", "vertical_nmad_local_m": 0.05}, {}
    )
    assert zone1 == "llanura_medanosa"
    assert umb1 == 0.12
    assert info1["fuente_umbral"] == "vertical_nmad_local_m"
    assert desc1 is False

    # 2. Fuente desconocida sin LE90 -> no asume Copernicus (0.79), usa conservador D-012 (2.28) y marca fuente_dem_desconocida
    _, info2, umb2, desc2 = _compute_depression_threshold_for_source(dem, mascara, {}, {})
    assert desc2 is True
    assert info2["fuente_dem_desconocida"] is True
    assert umb2 == 2.28
    assert info2["fuente_umbral"] == "conservador_fuente_desconocida"

    # 3. Fuente desconocida con LE90 = 1.645 -> sigma = 1.0 -> umbral = 2.33 y marca fuente_dem_desconocida
    _, info3, umb3, desc3 = _compute_depression_threshold_for_source(
        dem, mascara, {"vertical_accuracy_m": 1.645}, {}
    )
    assert desc3 is True
    assert info3["fuente_dem_desconocida"] is True
    assert umb3 == 2.33
    assert info3["fuente_umbral"] == "le90_fuente_desconocida"


def test_sierra_aviso_fijo_en_api_y_observacion(tmp_path, monkeypatch):
    """Por D-012 la sierra deja de ser 'Zona sin validar' y pasa a 'Precisión menor que en llanura (NMAD 0,98 m, D-012)'."""
    import json

    from fastapi.testclient import TestClient

    from geoprocessing.dem.terrain import Dem
    from services.api.app.main import app
    from services.api.app.services import observaciones as obs_svc
    from services.api.app.services import store

    aviso_esperado = "Precisión menor que en llanura (NMAD 0,98 m, D-012)"
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)

    # Crear DEM con pendiente > 6 % (10 % hacia el este) para clasificar como 'sierra'
    nx, ny = 30, 30
    pixel = 30.0
    xx, _ = np.meshgrid(np.arange(nx) * pixel, np.arange(ny) * pixel)
    z = (1200.0 - 0.10 * xx).astype("float32")
    transform = from_origin(260_000.0, 6_340_000.0, pixel, pixel)
    dem_obj = Dem(z=z, transform=transform, crs="EPSG:32720")

    import rasterio

    field_id = "1122334455667788"
    fdir = store.field_dir(field_id)
    fdir.mkdir(parents=True, exist_ok=True)
    dem_path = fdir / "dem_utm.tif"
    with rasterio.open(
        dem_path,
        "w",
        driver="GTiff",
        height=ny,
        width=nx,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
    ) as dst:
        dst.write(dem_obj.z, 1)

    # Polígono dentro del ráster en WGS84 (obtenido reproyectando bounds internos)
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:32720", "EPSG:4326", always_xy=True)
    minx, miny = tr.transform(260_150.0, 6_339_250.0)
    maxx, maxy = tr.transform(260_750.0, 6_339_850.0)
    cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0

    store.save_field(
        {
            "id": field_id,
            "name": "Lote Sierra Prueba",
            "area_ha": 36.0,
            "utm_epsg": 32720,
            "centroid": [cx, cy],
            "bbox": [minx, miny, maxx, maxy],
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[minx, miny], [maxx, miny], [maxx, maxy], [minx, maxy], [minx, miny]]],
            },
            "created_at": store.now_iso(),
        }
    )
    store.save_terrain(
        field_id,
        {
            "field_id": field_id,
            "processed_at": store.now_iso(),
            "source": {
                "source_id": "copernicus_glo30",
                "source_name": "Copernicus GLO-30",
                "surface_type": "DSM",
                "nominal_resolution_m": 30.0,
                "vertical_datum": "EGM2008",
                "vertical_accuracy_m": 4.0,
            },
            "quality": {
                "pixel_size_m": 30.0,
                "vertical_datum": "EGM2008",
                "warnings": [],
            },
        },
    )

    client = TestClient(app)
    r = client.post(f"/api/v1/fields/{field_id}/hydrology/static", json={})
    assert r.status_code == 200, r.text
    hydro = r.json()
    assert hydro["summary"]["depression_threshold_d003"]["zona"] == "sierra"
    assert hydro["summary"]["aviso_zona"] == aviso_esperado
    assert aviso_esperado in hydro["warnings"]

    # También en Observacion
    obs_list = obs_svc.observaciones_del_lote(field_id)
    pend_obs = next(o for o in obs_list if o["variable"] == "pendiente_media_pct")
    assert aviso_esperado in pend_obs["nota"]

    # También propagado a terrain.json
    terr_saved = json.loads((fdir / "terrain.json").read_text(encoding="utf-8"))
    assert any(aviso_esperado in w["message"] for w in terr_saved["quality"]["warnings"])

    # Si terrain.json tenía el warning de sierra con mensaje viejo (ya sea con código legado o con el nuevo),
    # después de correr hidrología estática se reemplaza por código zona_sierra_menor_precision y el mensaje nuevo D-012.
    for old_code in ("zona_sierra_sin_validar", "zona_sierra_menor_precision"):
        terr_old = json.loads((fdir / "terrain.json").read_text(encoding="utf-8"))
        terr_old["quality"]["warnings"] = [
            {"code": old_code, "level": "advertencia", "message": "Mensaje legado previo a D-012"}
        ]
        store.save_terrain(field_id, terr_old)

        r_mig = client.post(f"/api/v1/fields/{field_id}/hydrology/static", json={})
        assert r_mig.status_code == 200, r_mig.text
        hydro_mig = r_mig.json()
        assert hydro_mig["summary"]["aviso_zona"] == aviso_esperado
        assert aviso_esperado in hydro_mig["warnings"]
        assert "Mensaje legado previo a D-012" not in hydro_mig["warnings"]

        terr_after = json.loads((fdir / "terrain.json").read_text(encoding="utf-8"))
        sierra_warns = [
            w for w in terr_after["quality"]["warnings"]
            if w["code"] in ("zona_sierra_menor_precision", "zona_sierra_sin_validar")
        ]
        assert len(sierra_warns) == 1
        assert sierra_warns[0]["code"] == "zona_sierra_menor_precision"
        assert sierra_warns[0]["message"] == aviso_esperado

    # Un lote de llanura no recibe aviso de sierra
    field_llanura = "8877665544332211"
    fdir_ll = store.field_dir(field_llanura)
    fdir_ll.mkdir(parents=True, exist_ok=True)
    z_ll = (420.0 - 0.002 * xx).astype("float32")
    with rasterio.open(
        fdir_ll / "dem_utm.tif",
        "w",
        driver="GTiff",
        height=ny,
        width=nx,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=transform,
    ) as dst:
        dst.write(z_ll, 1)
    store.save_field(
        {
            "id": field_llanura,
            "name": "Lote Llanura Prueba",
            "area_ha": 36.0,
            "utm_epsg": 32720,
            "centroid": [cx, cy],
            "bbox": [minx, miny, maxx, maxy],
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[minx, miny], [maxx, miny], [maxx, maxy], [minx, maxy], [minx, miny]]],
            },
            "created_at": store.now_iso(),
        }
    )
    store.save_terrain(
        field_llanura,
        {
            "field_id": field_llanura,
            "processed_at": store.now_iso(),
            "source": {
                "source_id": "copernicus_glo30",
                "source_name": "Copernicus GLO-30",
                "surface_type": "DSM",
                "nominal_resolution_m": 30.0,
                "vertical_datum": "EGM2008",
                "vertical_accuracy_m": 4.0,
            },
            "quality": {
                "pixel_size_m": 30.0,
                "vertical_datum": "EGM2008",
                "warnings": [],
            },
        },
    )
    r_ll = client.post(f"/api/v1/fields/{field_llanura}/hydrology/static", json={})
    assert r_ll.status_code == 200, r_ll.text
    hydro_ll = r_ll.json()
    assert hydro_ll["summary"]["depression_threshold_d003"]["zona"] == "llanura_medanosa"
    assert hydro_ll["summary"]["aviso_zona"] is None
    assert aviso_esperado not in hydro_ll["warnings"]
