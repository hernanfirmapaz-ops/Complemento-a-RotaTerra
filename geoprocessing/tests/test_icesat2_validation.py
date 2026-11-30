"""Pruebas unitarias offline para la validación de DEMs con ICESat-2 ATL08 (Issue #20, Spec 012).

Verifica:
1. Conversión geodésica analítica real elipsoide WGS84 <-> geoide (EGM2008 / EGM96) con pyproj y grillas locales .gtx.
2. Filtros de calidad oficiales del ATBD de ATL08 (incertidumbre de terreno, nubes y canopeo).
3. Validación por lote (lote ± 1 km) con asignación de calidad 'dudosa' si n < 10 segmentos.
4. Validación regional estratificada por cobertura y zona geomorfológica con Spatial Block Cross-Validation.
5. Contraste de error con la altura típica de lomas medanosas (≤ 1,5 m, Hoja 3366-IV pág. 74).
6. Garantía de ejecución 100 % offline (sin peticiones de red).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from shapely.geometry import box

from geoprocessing.dem.icesat2 import (
    ATL08Segment,
    classify_terrain_zone,
    filter_atl08_segments,
    filter_atl08_segments_with_stats,
    load_atl08_fixture,
    validate_lot_dem_icesat2,
    validate_regional_dem_icesat2,
)
from geoprocessing.dem.validation import (
    convert_ellipsoidal_to_orthometric,
    convert_orthometric_to_ellipsoidal,
    convert_vertical_datum,
    get_geoid_undulation_m,
    spatial_block_cross_validation,
)

FIXTURE_ATL08 = Path(__file__).parent / "fixtures" / "dem" / "icesat2_atl08_san_luis_sample.json"
PARCELA_205_DEM = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures" / "lotes" / "san_luis_parcela_205_dem.tif"
PIEDEMONTE_492_DEM = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures" / "lotes" / "san_luis_piedemonte_492_dem.tif"


# ==============================================================================
# 1. Pruebas Geodésicas de Conversión de Datum Vertical (pyproj + recortes GTX)
# ==============================================================================


def test_convert_ellipsoidal_to_orthometric_egm2008_villa_mercedes():
    """Verifica que en Villa Mercedes (-65.5046, -33.6786), la ondulación N de EGM2008 sea ~ +23.45 m."""
    lon, lat = -65.5046, -33.6786
    h_ellips = 530.0

    H_ortho = convert_ellipsoidal_to_orthometric(lon, lat, h_ellips, target_geoid="EGM2008")
    assert isinstance(H_ortho, float)

    # Ondulación esperada N = h - H en Villa Mercedes: entre 23.0 y 24.0 m
    N = h_ellips - H_ortho
    assert 23.0 <= N <= 24.0, f"Ondulación N inesperada en Villa Mercedes: {N:.2f} m"
    assert round(H_ortho, 2) == 506.55


def test_convert_ellipsoidal_to_orthometric_egm96():
    """Verifica que EGM96 dé valores consistentes con la ondulación geoidal de San Luis (~ +23.6 m)."""
    lon, lat = -65.5046, -33.6786
    h_ellips = 530.0

    H_ortho_96 = convert_ellipsoidal_to_orthometric(lon, lat, h_ellips, target_geoid="EGM96")
    N_96 = h_ellips - H_ortho_96
    assert 23.0 <= N_96 <= 24.5, f"Ondulación N EGM96 inesperada: {N_96:.2f} m"

    # Comparar diferencia entre EGM2008 y EGM96 (típicamente < 0.5 m en esta región)
    H_ortho_08 = convert_ellipsoidal_to_orthometric(lon, lat, h_ellips, target_geoid="EGM2008")
    diff = abs(H_ortho_08 - H_ortho_96)
    assert diff < 0.5, f"Diferencia EGM2008 vs EGM96 excesiva: {diff:.3f} m"


def test_convert_orthometric_to_ellipsoidal_roundtrip():
    """Verifica la reversibilidad analítica h -> H -> h (< 1 mm de discrepancia)."""
    lon, lat = -65.70, -33.30
    h_original = 780.500

    H = convert_ellipsoidal_to_orthometric(lon, lat, h_original, target_geoid="EGM2008")
    h_reconstructed = convert_orthometric_to_ellipsoidal(lon, lat, H, source_geoid="EGM2008")

    assert abs(h_original - h_reconstructed) < 0.001


def test_get_geoid_undulation_vectorized():
    """Verifica el cálculo de ondulación N vectorizado para arrays de NumPy."""
    lons = np.array([-65.5, -65.6, -65.7])
    lats = np.array([-33.6, -33.7, -33.8])

    N_arr = get_geoid_undulation_m(lons, lats, geoid="EGM2008")
    assert isinstance(N_arr, np.ndarray)
    assert len(N_arr) == 3
    assert np.all((N_arr >= 20.0) & (N_arr <= 26.0))


def test_convert_vertical_datum_general_interface():
    """Verifica la función general convert_vertical_datum."""
    lon, lat = -65.5, -33.6
    z_ellips = 500.0

    # WGS84_ELLIPSOID -> EGM2008
    z_08 = convert_vertical_datum(lon, lat, z_ellips, "WGS84_ELLIPSOID", "EGM2008")
    assert z_08 < z_ellips

    # EGM2008 -> WGS84_ELLIPSOID
    z_back = convert_vertical_datum(lon, lat, z_08, "EGM2008", "WGS84_ELLIPSOID")
    assert abs(z_back - z_ellips) < 0.001

    # Mismo datum -> retorna idéntico
    assert convert_vertical_datum(lon, lat, 100.0, "EGM2008", "EGM2008") == 100.0

    # Sin datum -> ValueError
    with pytest.raises(ValueError, match="Sin datum declarado"):
        convert_vertical_datum(lon, lat, 100.0, "", "EGM2008")


def test_out_of_bounds_geoid_raises_value_error():
    """Verifica que coordenadas fuera del recorte geoidal de San Luis eleven ValueError."""
    # Buenos Aires Capital (-58.4, -34.6) -> fuera de [-68, -64 lon, -37, -31 lat]
    with pytest.raises(ValueError, match="fuera del recorte geoidal"):
        convert_ellipsoidal_to_orthometric(-58.4, -34.6, 50.0, target_geoid="EGM2008")


# ==============================================================================
# 2. Pruebas de Filtros de Calidad ATBD de ICESat-2 ATL08
# ==============================================================================


def test_filter_atl08_segments_atbd_rules():
    """Verifica que se descarten segmentos con alta incertidumbre o nublados y que soporte v007 20 m."""
    raw_segments = [
        # 1. Válido cielo despejado
        ATL08Segment("s1", -33.30, -65.70, 780.0, h_te_uncertainty_m=0.15, cloud_flag_atm=0, h_canopy_m=0.1),
        # 2. Descartado por alta incertidumbre (25 m > 15 m, umbral calibrable)
        ATL08Segment("s2", -33.30, -65.70, 780.0, h_te_uncertainty_m=25.0, cloud_flag_atm=0, h_canopy_m=0.1),
        # 3. Descartado por nubes (cloud_flag_atm=1)
        ATL08Segment("s3", -33.30, -65.70, 780.0, h_te_uncertainty_m=0.20, cloud_flag_atm=1, h_canopy_m=0.1),
        # 4. Válido con vegetación
        ATL08Segment("s4", -33.30, -65.70, 780.0, h_te_uncertainty_m=0.25, cloud_flag_atm=0, h_canopy_m=2.5),
        # 5. Geosegmento 20 m ATL08 v007 (Refs #125)
        {
            "properties": {
                "segment_id": "v007_20m_1",
                "latitude_20": -33.31,
                "longitude_20": -65.71,
                "h_te_best_fit_20m": 782.4,
                "h_te_uncertainty": 0.18,
                "h_canopy_20m": 0.2,
                "cloud_flag_atm": 0,
                "night_flag": 1,
            }
        },
    ]

    filtered_all = filter_atl08_segments(raw_segments, require_clear_sky=True)
    assert len(filtered_all) == 3
    assert filtered_all[2].h_te_best_fit_m == pytest.approx(782.4)
    assert filtered_all[2].latitude == pytest.approx(-33.31)

    filtered_bare = filter_atl08_segments(raw_segments, require_clear_sky=True, only_bare_ground=True)
    assert len(filtered_bare) == 2
    assert {s.segment_id for s in filtered_bare} == {"s1", "v007_20m_1"}


def test_fixture_muestra_marcado_explicitamente_como_sintetico():
    """Garantiza que el fixture sintético de test no se presente como observaciones reales NASA."""
    data = json.loads(FIXTURE_ATL08.read_text(encoding="utf-8"))
    meta = data["metadata"]
    assert meta.get("sintetico") is True
    assert "SINTÉTICOS" in meta.get("descripcion", "")
    assert "fuente" not in meta
    for feat in data["features"]:
        assert str(feat["properties"]["granule_id"]).startswith("SINTETICO_")


def test_segmento_sin_altura_o_campos_faltantes_descartado_y_contado():
    """Segmentos sin altura (h_te_best_fit) u otros campos obligatorios deben descartarse sin default 0.0 y contarse."""
    seg_sin_altura = {
        "properties": {
            "segment_id": "sin_h",
            "latitude": -33.30,
            "longitude": -65.698,
            "h_te_uncertainty_m": 0.15,
            "cloud_flag_atm": 0,
            "night_flag": 1,
        }
    }
    seg_sin_night = {
        "properties": {
            "segment_id": "sin_night",
            "latitude": -33.30,
            "longitude": -65.698,
            "h_te_best_fit_m": 780.0,
            "h_te_uncertainty_m": 0.15,
            "cloud_flag_atm": 0,
        }
    }
    seg_valido = {
        "properties": {
            "segment_id": "ok_1",
            "latitude": -33.30,
            "longitude": -65.698,
            "h_te_best_fit_m": 780.0,
            "h_te_uncertainty_m": 0.15,
            "h_canopy_m": 0.1,
            "cloud_flag_atm": 0,
            "night_flag": 1,
        }
    }

    validos, stats = filter_atl08_segments_with_stats([seg_sin_altura, seg_sin_night, seg_valido])
    assert len(validos) == 1
    assert validos[0].segment_id == "ok_1"
    assert stats["descartados_campos_faltantes"] == 2

    lot_poly = box(-65.7078, -33.3118, -65.6880, -33.2884)
    rep = validate_lot_dem_icesat2(
        dem_path=PARCELA_205_DEM,
        lot_polygon=lot_poly,
        segments=[seg_sin_altura, seg_valido],
    )
    assert rep["n_segmentos"] == 1
    assert rep["segmentos_descartados_campos_faltantes"] == 1


def test_validar_icesat2_regional_script_offline(tmp_path):
    """Verifica offline la generación de recorte CSV/GeoJSON y resultado_icesat2.md."""
    import sys

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from descargar_icesat2_atl08 import _parse_bbox_arg
    from validar_icesat2_regional import run_validation

    assert _parse_bbox_arg(["-68.0 -37.0 -64.0 -31.0"]) == [-68.0, -37.0, -64.0, -31.0]

    out_dir = tmp_path / "dist-icesat2"
    res = run_validation(
        segments_geojson=FIXTURE_ATL08,
        out_dir=out_dir,
        copernicus_tif=PARCELA_205_DEM,
        gem15_tif=PARCELA_205_DEM,
        nasadem_tif=PARCELA_205_DEM,
    )

    assert Path(res["geojson_out"]).exists()
    assert Path(res["csv_out"]).exists()
    report_path = Path(res["report_path"])
    assert report_path.exists()
    md = report_path.read_text(encoding="utf-8")
    assert "Validación Regional ICESat-2 ATL08" in md
    assert "Copernicus GLO-30" in md
    assert "Google GEM-15 DTM" in md
    assert "NASADEM" in md
    assert "Llanura medanosa" in md
    assert "Suelo desnudo" in md
    assert "Descartados por campos faltantes" in md


def test_segmento_en_menos_31_018_y_fuera_recorte_geoidal_no_corta(monkeypatch):
    """Un segmento en -31,01807 funciona con el margen de 0,5° y cualquier punto fuera del geoide se descarta sin error."""
    # 1. Con las grillas ampliadas (-68.5..-63.5, -37.5..-30.5), (-65.16246, -31.01807) convierte sin error
    h_egm08 = convert_ellipsoidal_to_orthometric(-65.16246, -31.01807, 750.0, target_geoid="EGM2008")
    h_egm96 = convert_ellipsoidal_to_orthometric(-65.16246, -31.01807, 750.0, target_geoid="EGM96")
    assert 700.0 < h_egm08 < 740.0
    assert 700.0 < h_egm96 < 740.0

    # 2. Si un segmento en -31.01807 (o fuera de grilla) cae fuera del recorte geoidal, se descarta y se cuenta
    segs = [
        ATL08Segment("oob_31", -31.01807, -65.16246, 750.0, h_te_uncertainty_m=0.2, cloud_flag_atm=0, night_flag=1),
        ATL08Segment("ok_in", -33.30, -65.698, 780.0, h_te_uncertainty_m=0.2, cloud_flag_atm=0, night_flag=1),
    ]

    from geoprocessing.dem import icesat2 as icesat2_mod

    orig_conv_many = icesat2_mod.convert_ellipsoidal_to_orthometric_many

    def _conv_many_simulado(lons, lats, h_ellips, target_geoid="EGM2008", geoid_dir=None):
        res = orig_conv_many(lons, lats, h_ellips, target_geoid=target_geoid, geoid_dir=geoid_dir)
        res = res.copy()
        res[np.asarray(lats, dtype=float) > -31.1] = np.nan
        return res

    monkeypatch.setattr(icesat2_mod, "convert_ellipsoidal_to_orthometric_many", _conv_many_simulado)
    # Simular que sample_dem_bilinear_many cubre también -31.01807 para ejercitar el descarte geoidal en bloque
    monkeypatch.setattr(
        icesat2_mod,
        "sample_dem_bilinear_many",
        lambda path, lons, lats: np.full(len(lons), 756.0, dtype=float),
    )

    rep = validate_regional_dem_icesat2(
        dem_path=PARCELA_205_DEM,
        segments=segs,
        source_dem="copernicus_glo30",
    )
    assert rep["status"] == "ok"
    assert rep["n_segmentos"] == 1
    assert rep["segmentos_fuera_recorte_geoidal"] == 1


def test_equivalencia_muestreo_y_geoide_en_bloque_vs_punto_a_punto():
    """Verifica que las funciones vectorizadas coincidan (< 1e-6) con las versiones punto a punto."""
    from geoprocessing.dem.icesat2 import sample_dem_bilinear, sample_dem_bilinear_many
    from geoprocessing.dem.validation import (
        convert_ellipsoidal_to_orthometric_many,
        spatial_block_cross_validation_arrays,
    )

    segments = load_atl08_fixture(FIXTURE_ATL08)
    lons = np.array([s.longitude for s in segments], dtype=float)
    lats = np.array([s.latitude for s in segments], dtype=float)
    hs = np.array([s.h_te_best_fit_m for s in segments], dtype=float)

    # 1. Equivalencia sample_dem_bilinear_many vs sample_dem_bilinear
    z_many = sample_dem_bilinear_many(PARCELA_205_DEM, lons, lats)
    for i, s in enumerate(segments):
        z_single = sample_dem_bilinear(PARCELA_205_DEM, s.longitude, s.latitude)
        if z_single is None:
            assert np.isnan(z_many[i])
        else:
            assert abs(float(z_many[i]) - z_single) < 1e-6

    # 2. Equivalencia geoide en bloque vs punto a punto
    h_many = convert_ellipsoidal_to_orthometric_many(lons, lats, hs, target_geoid="EGM2008")
    for i, s in enumerate(segments):
        h_single = convert_ellipsoidal_to_orthometric(s.longitude, s.latitude, s.h_te_best_fit_m, target_geoid="EGM2008")
        assert abs(float(h_many[i]) - h_single) < 1e-6

    # 3. Equivalencia Spatial Block CV en bloque vs diccionario
    in_r = np.isfinite(z_many)
    pts = [
        {
            "longitude": float(lons[i]),
            "latitude": float(lats[i]),
            "cota_dem_m": float(z_many[i]),
            "cota_ref_m": float(h_many[i]),
        }
        for i in np.nonzero(in_r)[0]
    ]
    cv_dict = spatial_block_cross_validation(pts, block_size_km=10.0)
    cv_arr = spatial_block_cross_validation_arrays(lons[in_r], lats[in_r], z_many[in_r], h_many[in_r], block_size_km=10.0)
    assert cv_dict["n_blocks"] == cv_arr["n_blocks"]
    assert abs(cv_dict["block_loo_stats"]["rmse"] - cv_arr["block_loo_stats"]["rmse"]) < 1e-6


def test_muestreo_estratificado_max_segmentos(tmp_path):
    """Verifica que --max-segmentos aplique muestreo estratificado reproducible por zona."""
    import sys

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from validar_icesat2_regional import run_validation

    out_dir = tmp_path / "dist-sampled"
    res = run_validation(
        segments_geojson=FIXTURE_ATL08,
        out_dir=out_dir,
        copernicus_tif=PARCELA_205_DEM,
        max_segmentos=10,
        seed=42,
    )
    assert res["sampling_info"]["aplicado"] is True
    assert res["sampling_info"]["muestra"] == 10
    assert res["sampling_info"]["seed"] == 42
    md = Path(res["report_path"]).read_text(encoding="utf-8")
    assert "--max-segmentos 10" in md
    assert "semilla `42`" in md


def test_h_canopy_nan_no_se_cuenta_como_vegetacion_y_calcula_p95():
    """Segmentos con h_canopy_m=NaN deben ir a 'sin_dosel' (nunca 'vegetacion') y reportar p95_abs_m."""
    segs = [
        ATL08Segment("bare_1", -33.30, -65.698, 780.0, 0.2, h_canopy_m=0.1, cloud_flag_atm=0, night_flag=1),
        ATL08Segment("nan_1", -33.301, -65.698, 780.0, 0.2, h_canopy_m=float("nan"), cloud_flag_atm=0, night_flag=1),
        ATL08Segment("veg_1", -33.302, -65.698, 780.0, 0.2, h_canopy_m=3.2, cloud_flag_atm=0, night_flag=1),
    ]
    rep = validate_regional_dem_icesat2(PARCELA_205_DEM, segs, source_dem="copernicus_glo30")
    assert rep["status"] == "ok"
    assert "p95_abs_m" in rep
    cov = rep["estratificacion_cobertura"]
    assert cov["suelo_desnudo"]["count"] == 1
    assert cov["sin_dosel"]["count"] == 1
    assert cov["vegetacion"]["count"] == 1


def test_select_balanced_granules_y_gem15_url():
    """Verifica distribución de gránulos 2019-2025 por año/estación, parseo de fecha y URL GEM-15."""
    import sys

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from descargar_icesat2_atl08 import _parse_acquisition_date_from_id, select_balanced_granules
    from validar_icesat2_regional import _gem15_tile_url

    assert _parse_acquisition_date_from_id("ATL08_20210715041200_03311208_007_01.h5") == "2021-07-15"
    assert (
        _gem15_tile_url(-33.5, -65.5)
        == "https://storage.googleapis.com/climate-and-sustainability/gem-15/m40_m70/wm66sm34/dtm/zall/mosaic.tif"
    )

    mock_granules = [
        {"meta": {"native-id": f"ATL08_{yr}{mo:02d}15000000_00000000_007_01.h5"}}
        for yr in (2019, 2020, 2021, 2022, 2023, 2024, 2025)
        for mo in (1, 4, 7, 10)
    ]
    sel, by_year = select_balanced_granules(mock_granules, limit=14, per_year_season=2)
    assert len(sel) == 14
    assert len(by_year) == 7  # Todos los años 2019-2025 representados


def test_sample_dem_bilinear_many_sin_runtime_warning(tmp_path):
    """Ventanas con nodata total deben devolver NaN sin emitir RuntimeWarning."""
    import warnings

    import rasterio
    from rasterio.transform import from_origin

    from geoprocessing.dem.icesat2 import sample_dem_bilinear_many

    tif = tmp_path / "all_nan.tif"
    arr = np.full((6, 6), -9999.0, dtype=np.float32)
    arr[0, 0] = 500.0
    with rasterio.open(
        tif,
        "w",
        driver="GTiff",
        height=6,
        width=6,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(-66.0, -33.0, 0.01, 0.01),
        nodata=-9999.0,
    ) as dst:
        dst.write(arr, 1)

    with warnings.catch_warnings(record=True) as rec:
        warnings.simplefilter("always")
        vals = sample_dem_bilinear_many(tif, [-65.965, -65.995], [-33.035, -33.005])
        assert np.isnan(vals[0])
        assert not any("Mean of empty slice" in str(w.message) for w in rec)


def test_gem15_recorte_desplazado_y_utm_sin_error_0x0(tmp_path):
    """Un ráster UTM desplazado o fuera del bbox WGS84 devuelve False sin intentar crear dataset 0x0."""
    import sys

    import rasterio
    from rasterio.transform import from_origin

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from validar_icesat2_regional import crop_raster_to_wgs84_bbox

    # Ráster sintético en EPSG:32720 (San Luis zona 20S: x~250000, y~6310000)
    src_utm = tmp_path / "gem15_utm.tif"
    data = np.full((20, 20), 750.0, dtype=np.float32)
    with rasterio.open(
        src_utm,
        "w",
        driver="GTiff",
        height=20,
        width=20,
        count=1,
        dtype="float32",
        crs="EPSG:32720",
        transform=from_origin(250000.0, 6320000.0, 30.0, 30.0),
    ) as dst:
        dst.write(data, 1)

    # 1. Bbox desplazado sin intersección -> False sin error
    out_empty = tmp_path / "no_intersecta.tif"
    assert crop_raster_to_wgs84_bbox(src_utm, -64.5, -35.5, -64.4, -35.4, out_empty) is False
    assert not out_empty.exists()

    # 2. Bbox WGS84 que sí intersecta el UTM -> recorte válido > 0x0
    out_ok = tmp_path / "si_intersecta.tif"
    assert crop_raster_to_wgs84_bbox(src_utm, -65.70, -33.25, -65.65, -33.20, out_ok) is True
    assert out_ok.exists()


def test_nasadem_descomprime_zip_hgt(tmp_path):
    """Extrae archivos .hgt desde .zip de NASADEM para su lectura."""
    import sys
    import zipfile

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from validar_icesat2_regional import _extract_rasters_from_nasadem_files

    zip_path = tmp_path / "NASADEM_HGT_s34w066.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("s34w066.hgt", b"\x00" * 16)

    rasters = _extract_rasters_from_nasadem_files([zip_path], tmp_path / "unzipped")
    assert len(rasters) == 1
    assert rasters[0].name == "s34w066.hgt"
    assert rasters[0].exists()


def test_search_granules_by_year_cubre_2019_a_2025(monkeypatch):
    """La búsqueda año por año reúne gránulos de 2019 a 2025 antes de balancear."""
    import sys
    from types import SimpleNamespace

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from descargar_icesat2_atl08 import search_granules_by_year, select_balanced_granules

    def _mock_search_data(short_name, version, bounding_box, temporal, count):
        yr = temporal[0][:4]
        return [{"meta": {"native-id": f"ATL08_{yr}0115000000_00000000_007_01.h5"}}]

    monkeypatch.setitem(sys.modules, "earthaccess", SimpleNamespace(search_data=_mock_search_data))
    all_g = search_granules_by_year([-68.0, -37.0, -64.0, -31.0])
    assert len(all_g) == 7
    sel, by_year = select_balanced_granules(all_g, limit=7)
    assert len(sel) == 7
    assert sorted(by_year.keys()) == ["2019", "2020", "2021", "2022", "2023", "2024", "2025"]


def test_estaciones_hemisferio_sur_4_trimestres_y_nota_gem15(tmp_path):
    """Verifica DEF/MAM/JJA/SON en select_balanced_granules, años faltantes y nota GEM-15 en el informe."""
    import sys

    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from descargar_icesat2_atl08 import _season_for_month, select_balanced_granules
    from validar_icesat2_regional import build_markdown_report

    # Hemisferio sur: DEF verano, MAM otoño, JJA invierno, SON primavera
    for m in (12, 1, 2):
        assert _season_for_month(m) == "verano"
    for m in (3, 4, 5):
        assert _season_for_month(m) == "otono"
    for m in (6, 7, 8):
        assert _season_for_month(m) == "invierno"
    for m in (9, 10, 11):
        assert _season_for_month(m) == "primavera"

    # Fechas de los 4 trimestres across 2019..2025 (sin 2023)
    granules = [
        {"meta": {"native-id": f"ATL08_{yr}{mo:02d}15000000_00000000_007_01.h5"}}
        for yr in (2019, 2020, 2021, 2022, 2024, 2025)
        for mo in (1, 4, 7, 10)
    ]
    sel, _ = select_balanced_granules(granules, limit=16, per_year_season=1)
    seasons_selected = {_season_for_month(int(g["meta"]["native-id"][10:12])) for g in sel}
    assert seasons_selected == {"verano", "otono", "invierno", "primavera"}

    # Informe explicita año faltante (2023) y nota GEM-15 D-001
    md = build_markdown_report(
        stats_filtro={"total_entrada": 10, "validos": 10, "descartados_campos_faltantes": 0, "descartados_calidad": 0},
        results_by_source={"copernicus_glo30": {"status": "sin datos"}},
        temporal_info={"rango_fechas": "2019-01-15 a 2025-10-15", "segmentos_por_anio": {"2019": 5, "2025": 5}},
    )
    assert "**Años sin gránulos/segmentos en la descarga**: 2020, 2021, 2022, 2023, 2024" in md
    assert "sesgo regional de varios metros documentado por Google (ficha GEM-15 en Earth Engine, ver D-001); comparar NMAD, no sesgo" in md


def test_classify_terrain_zone():
    """Verifica la estratificación morfológica de San Luis y None sin datos."""
    assert classify_terrain_zone() is None
    assert classify_terrain_zone(lat=-33.6) is None
    assert classify_terrain_zone(slope_pct=0.8, elevation_m=500.0) == "llanura_medanosa"
    assert classify_terrain_zone(slope_pct=3.5, elevation_m=850.0) == "piedemonte"
    assert classify_terrain_zone(slope_pct=12.0, elevation_m=1300.0) == "sierra"
    assert classify_terrain_zone(lat=-33.8, lon=-65.5) == "llanura_medanosa"


def test_validar_por_bloques_y_combinaciones_anio_estacion_faltantes(tmp_path):
    """Procesamiento por bloques produce resultados idénticos y reporta año/estación faltantes."""
    from validar_icesat2_regional import build_markdown_report, run_validation

    out_chunked = tmp_path / "chunked"
    out_single = tmp_path / "single"
    res_chunked = run_validation(
        segments_geojson=FIXTURE_ATL08,
        out_dir=out_chunked,
        copernicus_tif=PARCELA_205_DEM,
        gem15_tif=PARCELA_205_DEM,
        nasadem_tif=PARCELA_205_DEM,
        chunk_size=2,
    )
    res_single = run_validation(
        segments_geojson=FIXTURE_ATL08,
        out_dir=out_single,
        copernicus_tif=PARCELA_205_DEM,
        gem15_tif=PARCELA_205_DEM,
        nasadem_tif=PARCELA_205_DEM,
        chunk_size=10000,
    )
    cop_c = res_chunked["results_by_source"]["copernicus_glo30"]
    cop_s = res_single["results_by_source"]["copernicus_glo30"]
    assert cop_c["status"] == "ok"
    for k in ("n_segmentos", "sesgo_mediana_m", "nmad_m", "error_relieve_rmse_m", "le90_m", "p95_abs_m"):
        assert cop_c[k] == cop_s[k]

    md = build_markdown_report(
        stats_filtro={"total_entrada": 4, "validos": 4, "descartados_campos_faltantes": 0, "descartados_calidad": 0},
        results_by_source={"copernicus_glo30": {"status": "ok", "n_segmentos": 4}},
        temporal_info={
            "rango_fechas": "2023-01-15 a 2023-01-15",
            "segmentos_por_anio": {"2023": 4},
            "segmentos_por_anio_estacion": {"2023": {"verano": 4}},
        },
    )
    assert "**Combinaciones año/estación sin gránulos/segmentos**" in md
    assert "2023 (otono, invierno, primavera)" in md


# ==============================================================================
# 3. Pruebas de Validación por Lote (Lote ± 1 km)
# ==============================================================================


def test_validate_lot_dem_icesat2_parcela_205():
    """Verifica la validación altimétrica por lote en Parcela 205 con la traza de ICESat-2 ATL08."""
    assert FIXTURE_ATL08.exists(), f"No existe el fixture {FIXTURE_ATL08}"
    assert PARCELA_205_DEM.exists(), f"No existe el ráster DEM de prueba {PARCELA_205_DEM}"

    segments = load_atl08_fixture(FIXTURE_ATL08)
    assert len(segments) == 29

    # Polígono envolvente de Parcela 205
    lot_poly = box(-65.7078, -33.3118, -65.6880, -33.2884)

    res = validate_lot_dem_icesat2(
        dem_path=PARCELA_205_DEM,
        lot_polygon=lot_poly,
        segments=segments,
        source_dem="copernicus_glo30",
        buffer_m=1000.0,
        min_segments=10,
    )

    assert res["status"] == "ok"
    assert res["target_geoid"] == "EGM2008"
    assert res["n_segmentos"] == 15  # 15 segmentos en Parcela 205
    assert res["calidad"] == "alta"
    assert res["aviso_calidad"] is None

    # Error RMSE debe ser bajo (< 1,5 m frente a las lomas medanosas)
    rmse = res["error_relieve_rmse_m"]
    assert rmse is not None
    assert 0.2 <= rmse <= 1.0, f"RMSE obtenido inesperado: {rmse} m"

    # Comparación con lomas típicas de 1,5 m (Hoja 3366-IV pág. 74)
    assert res["ratio_error_vs_lomas_1_5m"] < 1.0
    assert res["alerta_lomas_medanosas"] is False

    # Verificar que los detalles de segmentos contienen la conversión geodésica real
    detalles = res["detalles_segmentos"]
    assert len(detalles) == 15
    d0 = detalles[0]
    assert "h_ellipsoidal_wgs84_m" in d0
    assert "undulacion_geoidal_n_m" in d0
    assert "h_ortometrica_icesat2_m" in d0
    assert "cota_dem_m" in d0
    assert "error_delta_z_m" in d0
    assert d0["undulacion_geoidal_n_m"] > 20.0  # N > 20 m en San Luis


def test_validate_lot_dem_icesat2_few_segments_flags_dudosa():
    """Verifica que con menos de 10 segmentos (< SUPUESTO_ATL08_MIN_SEGMENTOS_LOTE), se asigne calidad 'dudosa'."""
    segments = load_atl08_fixture(FIXTURE_ATL08)
    # Filtrar solo 5 segmentos
    sample_5 = [s for s in segments if s.lote_asociado == "parcela_205"][:5]

    lot_poly = box(-65.7078, -33.3118, -65.6880, -33.2884)
    res = validate_lot_dem_icesat2(
        dem_path=PARCELA_205_DEM,
        lot_polygon=lot_poly,
        segments=sample_5,
        source_dem="copernicus_glo30",
        min_segments=10,
    )

    assert res["status"] == "ok"
    assert res["n_segmentos"] == 5
    assert res["calidad"] == "dudosa"
    assert "Muestra limitada" in res["aviso_calidad"]
    assert res["error_relieve_rmse_m"] is not None


def test_validate_lot_dem_icesat2_out_of_reach_returns_sin_segmentos():
    """Verifica que si no hay trazas de ICESat-2 en la vecindad del lote, retorne 'sin_segmentos'."""
    segments = load_atl08_fixture(FIXTURE_ATL08)

    # Lote ficticio en otra zona de San Luis sin segmentos en el fixture
    lot_poly = box(-65.10, -34.50, -65.05, -34.45)
    res = validate_lot_dem_icesat2(
        dem_path=PARCELA_205_DEM,
        lot_polygon=lot_poly,
        segments=segments,
        buffer_m=1000.0,
    )

    assert res["status"] == "sin_segmentos"
    assert res["n_segmentos"] == 0
    assert res["calidad"] == "sin_datos"
    assert res["error_relieve_rmse_m"] is None


# ==============================================================================
# 4. Pruebas de Validación Regional y Spatial Block Cross-Validation
# ==============================================================================


def test_spatial_block_cross_validation():
    """Verifica el funcionamiento del algoritmo de Spatial Block Cross-Validation."""
    points = [
        # Bloque 1
        {"longitude": -65.50, "latitude": -33.50, "cota_dem_m": 502.0, "cota_ref_m": 500.0},
        {"longitude": -65.51, "latitude": -33.51, "cota_dem_m": 502.2, "cota_ref_m": 500.1},
        # Bloque 2
        {"longitude": -65.70, "latitude": -33.70, "cota_dem_m": 603.0, "cota_ref_m": 600.0},
        {"longitude": -65.71, "latitude": -33.71, "cota_dem_m": 603.1, "cota_ref_m": 600.1},
    ]

    cv = spatial_block_cross_validation(points, block_size_km=10.0)
    assert cv["status"] == "ok"
    assert cv["n_valid"] == 4
    assert cv["n_blocks"] >= 2
    assert "block_loo_stats" in cv
    assert "in_sample_stats" in cv


def test_validate_regional_dem_icesat2_piedemonte():
    """Verifica la validación regional y detección del sesgo de canopeo en piedemonte."""
    segments = load_atl08_fixture(FIXTURE_ATL08)
    assert PIEDEMONTE_492_DEM.exists()

    res = validate_regional_dem_icesat2(
        dem_path=PIEDEMONTE_492_DEM,
        segments=segments,
        source_dem="copernicus_glo30",
        block_size_km=5.0,
    )

    assert res["status"] == "ok"
    assert res["n_segmentos"] > 0
    assert res["error_relieve_rmse_m"] is not None
    assert "estratificacion_zona" in res
    assert "estratificacion_cobertura" in res
    assert "spatial_block_cv" in res


# ==============================================================================
# 5. Garantía Offline Estricta
# ==============================================================================


def test_icesat2_offline_guarantee():
    """Garantiza que la validación y transformación geodésica no realicen peticiones de red."""
    with patch("urllib.request.urlopen") as mock_url:
        lon, lat = -65.5046, -33.6786
        h = 530.0

        H = convert_ellipsoidal_to_orthometric(lon, lat, h, target_geoid="EGM2008")
        assert H > 500.0
        mock_url.assert_not_called()
