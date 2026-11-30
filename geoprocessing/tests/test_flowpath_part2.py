"""Pruebas unitarias offline para Spec 032 Parte 2 (#114):
1. Bandera de lote en vía de escurrimiento (topografía + IGN + JRC).
2. Balance fill-and-spill de cubetas vecinas aguas arriba.
3. Caminos / terraplenes y apertura focalizada de alcantarillas (<= 2 celdas).
4. Volumen por tramo del borde y conservación de masa perimetral.
"""

from __future__ import annotations

import numpy as np
import pytest
from shapely.geometry import LineString, box

from geoprocessing.hydrology.flow import d8_direction_and_accumulation
from geoprocessing.hydrology.flowpath import (
    apply_roads_and_culverts,
    compute_perimeter_inflow_by_sector,
    compute_upstream_fill_and_spill,
    detect_lot_in_flowpath,
)


def test_lot_in_flowpath_flag_topografia_ign_y_jrc():
    """Verifica detección de cauce (>= 50 ha), intersección IGN y persistencia JRC."""
    mascara = np.zeros((10, 10), dtype=bool)
    mascara[4:7, 4:7] = True

    # 1. Caso con aporte >= 50 ha cruzando el lote
    area_alta = np.full((10, 10), 20_000.0, dtype=float)  # 2 ha base
    area_alta[5, 4] = 650_000.0  # 65 ha en celda del lote
    slope = np.full((10, 10), 1.2, dtype=float)

    res_alto = detect_lot_in_flowpath(area_m2=area_alta, mascara_lote=mascara, slope_pct=slope, pixel_size_m=30.0)
    assert res_alto["lote_en_via_de_escurrimiento"] is True
    assert res_alto["deteccion_topografica"] is True
    assert res_alto["max_area_aporte_ha"] == pytest.approx(65.0)
    assert res_alto["longitud_cauce_interno_m"] == pytest.approx(30.0)
    assert res_alto["pendiente_media_cauce_pct"] == pytest.approx(1.2)
    assert res_alto["cruce_ign_jrc_estado"] == "sin cruce IGN/JRC"

    # 2. Caso plano con < 10 ha de aporte -> False
    area_baja = np.full((10, 10), 40_000.0, dtype=float)  # 4 ha
    res_bajo = detect_lot_in_flowpath(area_m2=area_baja, mascara_lote=mascara, slope_pct=slope, pixel_size_m=30.0)
    assert res_bajo["lote_en_via_de_escurrimiento"] is False
    assert res_bajo["cauce_ign_coincidente"] is None

    # 3. Cruce con cauce oficial IGN + persistencia JRC
    lot_poly = box(-65.50, -33.68, -65.49, -33.67)
    ign_lines = [
        {
            "type": "Feature",
            "geometry": LineString([(-65.51, -33.675), (-65.48, -33.675)]),
            "properties": {"nombre": "Arroyo Seco"},
        }
    ]
    jrc = np.zeros((10, 10), dtype=float)
    jrc[5, 5] = 45.0

    res_ign = detect_lot_in_flowpath(
        area_m2=area_baja,
        mascara_lote=mascara,
        lot_geom_wgs84=lot_poly,
        ign_hydrography_lines=ign_lines,
        jrc_occurrence_grid=jrc,
    )
    assert res_ign["lote_en_via_de_escurrimiento"] is True
    assert res_ign["cauce_ign_coincidente"] == "Arroyo Seco"
    assert "Arroyo Seco" in (res_ign["alerta_ign"] or "")
    assert res_ign["jrc_max_occurrence_pct"] == pytest.approx(45.0)
    assert res_ign["jrc_water_cells_in_field"] == 1


def test_upstream_fill_and_spill():
    """Balance fill-and-spill en cadena ordenada de arriba hacia abajo (5000 m3 totales)."""
    cubetas = [
        {"id": "baja", "volume_m3": 3000.0, "spill_elevation_m": 102.0},
        {"id": "alta", "volume_m3": 2000.0, "spill_elevation_m": 110.0},
    ]  # 5000 m3 totales; 'alta' (110 m) debe llenarse antes que 'baja' (102 m)

    # Lluvia chica: 3000 m3 -> llena 'alta' (2000 m3) y aporta 1000 m3 a 'baja', aporte al lote = 0
    r_chica = compute_upstream_fill_and_spill(cubetas, upstream_runoff_m3=3000.0)
    assert r_chica["fase"] == "llenado"
    assert r_chica["capacidad_almacenamiento_m3"] == 5000.0
    assert r_chica["volumen_retenido_cubetas_m3"] == 3000.0
    assert r_chica["volumen_desborde_hacia_lote_m3"] == 0.0
    assert r_chica["cubetas_vecinas_colmadas"] == 1
    assert r_chica["detalle_cascada"][0]["id"] == "alta"
    assert r_chica["detalle_cascada"][0]["colmada"] is True
    assert r_chica["detalle_cascada"][1]["id"] == "baja"
    assert r_chica["detalle_cascada"][1]["retenido_m3"] == 1000.0

    # Lluvia grande: 8000 m3 -> retiene 5000 m3 y transfiere 3000 m3
    r_grande = compute_upstream_fill_and_spill(cubetas, upstream_runoff_m3=8000.0)
    assert r_grande["fase"] == "desborde"
    assert r_grande["volumen_retenido_cubetas_m3"] == 5000.0
    assert r_grande["volumen_desborde_hacia_lote_m3"] == 3000.0
    assert r_grande["cubetas_vecinas_colmadas"] == 2


def test_apply_roads_and_culverts():
    """El camino eleva el terraplén y la alcantarilla abre como máximo 2 celdas preservando el albardón lateral."""
    z = np.full((8, 8), 100.0, dtype=float)
    road_mask = np.zeros((8, 8), dtype=bool)
    road_mask[3, :] = True  # Camino horizontal en fila 3

    z_mod, info = apply_roads_and_culverts(
        z=z,
        road_mask=road_mask,
        culvert_cells=[(3, 4)],
        road_embankment_m=0.6,
        culvert_cut_m=0.6,
        max_culvert_width_cells=2,
    )
    assert info["road_cells_count"] == 8
    assert info["culverts_opened_count"] == 1
    # Celdas de alcantarilla abiertas vuelven a cota base 100.0
    assert z_mod[3, 4] == pytest.approx(100.0)
    assert z_mod[3, 5] == pytest.approx(100.0)
    # Albardón lateral preservado a 100.6 m
    assert z_mod[3, 2] == pytest.approx(100.6)
    assert z_mod[3, 6] == pytest.approx(100.6)


def test_perimeter_inflow_by_sector_and_mass_conservation():
    """Verifica volumen por tramo del borde y conservación exacta de masa perimetral."""
    # Plano inclinado puro hacia el Sur (cada fila baja 1 m)
    rows, cols = 10, 10
    z = np.zeros((rows, cols), dtype=float)
    for r in range(rows):
        z[r, :] = 100.0 - r * 1.0

    d8_code, _, _, d8_area_m2 = d8_direction_and_accumulation(z, pixel_size_m=30.0)

    mascara = np.zeros((rows, cols), dtype=bool)
    mascara[3:7, 3:7] = True  # Lote 4x4 celdas en el centro

    res = compute_perimeter_inflow_by_sector(
        mascara_lote=mascara,
        d8_code=d8_code,
        d8_area_m2=d8_area_m2,
        runoff_depth_m=0.05,  # 50 mm escorrentía efectiva
        pixel_size_m=30.0,
    )

    # Todo el aporte externo entra por el Alambrado Norte (filas 0..2)
    assert res["volumen_por_tramo_borde"]["Alambrado Norte"] > 0.0
    assert res["volumen_por_tramo_borde"]["Alambrado Sur"] == 0.0
    assert len(res["puntos_ingreso_perimetro"]) >= 1
    assert len(res["puntos_egreso_perimetro"]) >= 1
    assert res["puntos_ingreso_perimetro"][0]["id"] == "IN-01"

    # Conservación exacta de masa: V_externo_entrante + V_lluvia_directa_lote == V_saliente
    v_total_entrada = res["volumen_ingresante_externo_m3"] + res["volumen_lluvia_directa_lote_m3"]
    assert res["volumen_saliente_m3"] == pytest.approx(v_total_entrada, rel=1e-4)
