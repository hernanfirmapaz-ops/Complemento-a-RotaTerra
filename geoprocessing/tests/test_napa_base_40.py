"""Tests offline del lector privado NAPA, HAND y validación de pares/transectas (#40, D-013)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from rasterio.transform import from_origin

from geoprocessing.dem.terrain import Dem
from geoprocessing.hydrology.napa import (
    cluster_wells_by_site,
    compute_global_pixel_key,
    compute_hand_grid,
    compute_within_site_pairs,
    excel_serial_to_iso,
    fit_p50_vs_hand,
    fit_within_site_hand,
    load_private_napa_status,
    parse_napa_workbook,
)
from scripts.napa_calibrar import validate_pairs_and_transects_against_dem


def _write_synthetic_napa_xlsx(
    xlsx_path: Path,
    aux_rows: list[list[object]],
    depth_rows: list[list[object]],
) -> Path:
    """Construye un .xlsx mínimo válido en memoria usando solo stdlib zipfile."""

    def _sheet_xml(rows: list[list[object]]) -> str:
        out = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
        ]
        for r_idx, row in enumerate(rows, 1):
            out.append(f'<row r="{r_idx}">')
            for c_idx, val in enumerate(row):
                col_ch = chr(ord("A") + c_idx)
                ref = f"{col_ch}{r_idx}"
                if val is None or val == "":
                    continue
                if isinstance(val, (int, float)):
                    out.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    out.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
            out.append("</row>")
        out.append("</sheetData></worksheet>")
        return "".join(out)

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        '<sheet name="Depth data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Auxilliary data" sheetId="2" r:id="rId2"/>'
        "</sheets></workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(xlsx_path, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", _sheet_xml(depth_rows))
        zf.writestr("xl/worksheets/sheet2.xml", _sheet_xml(aux_rows))
    return xlsx_path


def test_napa_sin_variable_devuelve_sin_dato(monkeypatch):
    monkeypatch.delenv("NAPA_XLSX_PATH", raising=False)
    st = load_private_napa_status(read_dotenv=False)
    assert st["status"] == "sin_dato"
    assert "sin dato" in st["nota"]


def test_napa_fixture_sintetico_limpieza_negativos_y_region(monkeypatch, tmp_path: Path):
    # Serial 43500 ~ 2019-02-04
    assert excel_serial_to_iso(43500) == "2019-02-04"

    aux = [
        ["Province", "Source", "Statioon", "Lat", "Long"],
        ["Córdoba", "INTA", "BE1", -34.5, -64.2],
        [None, None, "BE2", -34.51, -64.21],  # Province y Source heredados hacia abajo
        [None, None, "POZO_CORTA", -34.6, -64.3],  # < 12 mediciones -> se excluye
        [None, None, "POZO_FUERA", -30.0, -60.0],  # fuera de la región
    ]
    depth = [["Estation", "Dates", "Depth (m)"]]
    for i in range(12):
        # Incluye medición negativa -> "agua en superficie" (no se descarta)
        d_val = -0.25 if i == 0 else (0.5 + 0.15 * i)
        depth.append(["BE1", 43500 + i * 30, d_val])
        depth.append(["BE2", 43500 + i * 30, 2.0 + 0.1 * i])
        depth.append(["POZO_FUERA", 43500 + i * 30, 1.5])
    for i in range(5):
        depth.append(["POZO_CORTA", 43500 + i * 30, 1.2])

    xlsx = _write_synthetic_napa_xlsx(tmp_path / "napa_sintetico.xlsx", aux, depth)
    monkeypatch.setenv("NAPA_XLSX_PATH", str(xlsx))

    st = load_private_napa_status(read_dotenv=False)
    assert st["status"] == "ok"
    assert st["n_pozos_limpios"] == 3
    assert st["n_pozos_region"] == 2
    assert st["n_mediciones_agua_en_superficie"] == 1

    parsed = parse_napa_workbook(xlsx)
    be1 = next(w for w in parsed["wells_region"] if w["station"] == "BE1")
    assert be1["province"] == "Córdoba"
    assert be1["source"] == "INTA"
    assert be1["n_mediciones"] == 12
    assert be1["n_agua_en_superficie"] == 1
    assert be1["p10_m"] <= be1["p50_m"] <= be1["p90_m"]
    assert be1["pct_menor_1m"] > 0.0


def test_hand_ajuste_y_validacion_pares_sin_asumir_etiquetas():
    # DEM sintético inclinado hacia el centro (cauce en col 10)
    r_idx, c_idx = np.indices((21, 21))
    z = 100.0 + 0.5 * np.abs(c_idx - 10) + 0.05 * (20 - r_idx)
    dem = Dem(z=z.astype("float32"), transform=from_origin(260000.0, 6260000.0, 30.0, 30.0), crs="EPSG:32720")
    hand = compute_hand_grid(dem, stream_threshold_ha=0.5)
    assert np.nanmin(hand) == 0.0
    assert hand[10, 2] > hand[10, 10]

    fit = fit_p50_vs_hand([0.2, 1.0, 2.5, 4.0], [0.8, 1.5, 2.9, 4.3])
    assert fit["status"] == "ok"
    assert fit["r2"] > 0.99

    # En El Consuelo, aunque "1" esté más abajo en el DEM que "3", el validador ordena por DEM/HAND
    res_pares = validate_pairs_and_transects_against_dem([
        {"station": "El Consuelo 1", "dem_z_m": 120.0, "hand_m": 0.4, "p50_m": 0.9},
        {"station": "El Consuelo 2", "dem_z_m": 121.5, "hand_m": 1.6, "p50_m": 1.8},
        {"station": "El Consuelo 3", "dem_z_m": 123.0, "hand_m": 3.1, "p50_m": 3.0},
    ])
    ec = next(x for x in res_pares if x["grupo"] == "Transecta El Consuelo")
    assert ec["bajo_dem_id"] == "El Consuelo 1"
    assert ec["loma_dem_id"] == "El Consuelo 3"
    assert ec["concordante_napa_mas_somera_en_bajo"] is True


def test_modelo_efecto_sitio_promedia_mismo_pixel_y_estima_b_y_ic95():
    # Sitio 1 (nivel base ~1.0 m) + Sitio 2 (nivel base ~4.0 m) con pendiente positiva
    # Incluye un par en el mismo píxel 30 m ("S1-dup"): su P50 debe promediarse (1.0 y 1.5 -> 1.25)
    wells = [
        {"station": "S1-bajo", "lat": -34.500, "lon": -64.200, "hand_m": 0.0, "p50_m": 1.0, "pct_menor_1m": 50.0, "dem_pixel_key": ("EPSG:32720", 10, 10)},
        {"station": "S1-dup", "lat": -34.5001, "lon": -64.2001, "hand_m": 0.0, "p50_m": 1.5, "pct_menor_1m": 30.0, "dem_pixel_key": ("EPSG:32720", 10, 10)},
        {"station": "S1-loma", "lat": -34.505, "lon": -64.205, "hand_m": 2.0, "p50_m": 2.6, "pct_menor_1m": 10.0, "dem_pixel_key": ("EPSG:32720", 12, 12)},
        {"station": "S2-bajo", "lat": -35.200, "lon": -64.800, "hand_m": 0.2, "p50_m": 4.16, "pct_menor_1m": 20.0, "dem_pixel_key": ("EPSG:32720", 50, 50)},
        {"station": "S2-loma", "lat": -35.208, "lon": -64.808, "hand_m": 1.8, "p50_m": 5.44, "pct_menor_1m": 2.0, "dem_pixel_key": ("EPSG:32720", 54, 54)},
    ]
    sites = cluster_wells_by_site(wells, max_dist_km=5.0)
    assert len(sites) == 2
    assert sites[0]["pares_mismo_pixel"] == ["S1-bajo / S1-dup"]
    merged_well = next(w for w in sites[0]["wells"] if "S1-bajo" in w["station"])
    assert merged_well["p50_m"] == 1.25

    fit_p50 = fit_within_site_hand(sites, y_key="p50_m")
    assert fit_p50["status"] == "ok"
    assert fit_p50["n_sitios"] == 2
    assert fit_p50["n_pozos"] == 4
    assert 0.65 < fit_p50["slope_b"] < 0.85
    assert fit_p50["r2_within"] > 0.95
    assert fit_p50["ic_95"][0] <= fit_p50["slope_b"] <= fit_p50["ic_95"][1]

    fit_1m = fit_within_site_hand(sites, y_key="pct_menor_1m")
    assert fit_1m["status"] == "ok"
    assert fit_1m["slope_b"] < 0.0  # a mayor HAND, menor % del tiempo con napa < 1 m


def test_clave_pixel_global_y_pares_cercanos():
    # Dos pozos separados ~3 km NO comparten píxel; dos pozos a ~5 m SÍ comparten píxel
    k_a = compute_global_pixel_key(-64.50010, -34.50010)
    k_near = compute_global_pixel_key(-64.50005, -34.50010)  # ~4.6 m dentro de la misma celda 30 m
    k_3km = compute_global_pixel_key(-64.50010, -34.52710)   # ~3 km
    assert k_a == k_near
    assert k_a != k_3km

    # Análisis por pares dentro de sitio (<= 1 km o misma transecta)
    sites = [
        {
            "wells": [
                {"station": "P1-bajo", "lat": -34.500, "lon": -64.500, "hand_m": 0.0, "p50_m": 1.0},
                {"station": "P1-loma", "lat": -34.504, "lon": -64.500, "hand_m": 2.0, "p50_m": 3.0},  # ~0.44 km -> incluido
                {"station": "P1-lejos", "lat": -34.525, "lon": -64.500, "hand_m": 4.0, "p50_m": 2.0},  # ~2.8 km -> excluido
            ]
        }
    ]
    pairs_res = compute_within_site_pairs(sites, max_pair_dist_km=1.0)
    assert pairs_res["status"] == "ok"
    assert pairs_res["n_pares"] == 1
    assert pairs_res["mediana_delta_p50_por_m_hand"] == 1.0
