"""Guardia automática contra literales numéricos de negocio sin pasar por supuestos.py (Auditoría 30/11)."""

from __future__ import annotations

import ast
from pathlib import Path

GEOPROCESSING_DIR = Path(__file__).resolve().parents[1]

# Constantes triviales de indexación, aritmética básica, redondeo o porcentajes
TRIVIAL_LITERALS: set[int | float] = {
    -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 24, 30, 50, 60, 90, 100, 180, 255, 360, 365, 1000, 10000,
    -1.0, 0.0, 1.0, 2.0, 0.5, 0.25, 0.1, 0.2, 0.01, 0.001, 10.0, 100.0, 1000.0, 10000.0,
}

# Lista blanca estricta de constantes físicas, geodésicas y de conversión de unidades estándar
PHYSICAL_AND_CONVERSION_WHITELIST: set[int | float] = {
    9.81,       # aceleración gravitatoria (m/s^2)
    9.80665,    # gravedad estándar (m/s^2)
    254.0,      # conversión pulgadas -> mm * 10 (NRCS-CN S = 25400/CN - 254)
    25400.0,    # conversión pulgadas -> mm * 1000 (NRCS-CN)
    1.4826,     # factor de consistencia normal para MAD -> NMAD (Höhle & Höhle 2009)
    111000.0,   # metros aproximados por grado de latitud
    111320.0,   # metros aproximados por grado en el ecuador
    6371.0,     # radio medio terrestre (km)
    6371000.0,  # radio medio terrestre (m)
    86400.0,    # segundos por día
    3600.0,     # segundos por hora
    3.6,        # factor de conversión m/s <-> km/h
    365.25,     # días por año juliano
    0.0023,     # coeficiente Hargreaves-Samani (FAO-56 ec. 52)
    17.8,       # offset térmico Hargreaves-Samani (FAO-56 ec. 52)
    0.409,      # declinación solar FAO-56
    0.082,      # constante solar G_sc FAO-56 (MJ m^-2 min^-1)
    4.2,        # coeficiente Chow, Maidment & Mays AMC I
    0.058,      # coeficiente Chow, Maidment & Mays AMC I
    23.0,       # coeficiente Chow, Maidment & Mays AMC III
    0.13,       # coeficiente Chow, Maidment & Mays AMC III
    99.0,       # cota física máxima CN
    99.5,       # cota física máxima CN ajustado
}

ALLOWED_LITERALS = TRIVIAL_LITERALS | PHYSICAL_AND_CONVERSION_WHITELIST

# Módulos bajo auditoría estricta inmediata (todos sus umbrales/pesos de negocio viven en supuestos.py)
STRICT_AUDIT_MODULES = (
    GEOPROCESSING_DIR / "agronomy" / "zonation.py",
    GEOPROCESSING_DIR / "rainfall" / "nrcs_cn.py",
    GEOPROCESSING_DIR / "hydrology" / "confidence.py",
)

# Literales históricos de negocio prohibidos en funciones si no vienen de supuestos.py
BANNED_BUSINESS_LITERALS_IN_FUNCTIONS: dict[Path, set[int | float]] = {
    GEOPROCESSING_DIR / "agronomy" / "zonation.py": {0.08, 65, 82, 85, 0.6, 1.2, 22.0},
    GEOPROCESSING_DIR / "rainfall" / "nrcs_cn.py": {0.65, 75.0, 70, 35.0, 96.0, 97.0},
    GEOPROCESSING_DIR / "hydrology" / "confidence.py": {0.40, 0.30, 0.80, 0.55, 0.60, 0.3, 2.5},
}


def _find_unallowed_function_literals(py_path: Path, allowed: set[int | float]) -> list[tuple[int, str, int | float]]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    findings: list[tuple[int, str, int | float]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if (
                    isinstance(sub, ast.Constant)
                    and isinstance(sub.value, (int, float))
                    and not isinstance(sub.value, bool)
                    and sub.value not in allowed
                ):
                    findings.append((sub.lineno, node.name, sub.value))
    return findings


def test_geoprocessing_funciones_sin_literales_de_negocio_fuera_de_supuestos():
    """Falla si una función auditada de geoprocessing/ usa un literal numérico de negocio fuera de supuestos.py."""
    # 1. En los módulos auditados (zonation, nrcs_cn, confidence), no debe aparecer ningún literal fuera de lista blanca
    # (en confidence.py se toleran los puntajes internos normalizados de relieve 0.95/0.35/0.70 hasta su parametrización).
    confidence_internal_scores = {0.95, 0.35, 0.7}
    for mod_path in STRICT_AUDIT_MODULES:
        allowed = set(ALLOWED_LITERALS)
        if mod_path.name == "confidence.py":
            allowed |= confidence_internal_scores
        hits = _find_unallowed_function_literals(mod_path, allowed)
        assert not hits, f"Literales numéricos no declarados en {mod_path.name}: {hits}"

    # 2. Verificar que los literales de negocio explícitamente auditados no reaparezcan en sus funciones
    for mod_path, banned_set in BANNED_BUSINESS_LITERALS_IN_FUNCTIONS.items():
        tree = ast.parse(mod_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(node):
                    if (
                        isinstance(sub, ast.Constant)
                        and isinstance(sub.value, (int, float))
                        and not isinstance(sub.value, bool)
                        and sub.value in banned_set
                    ):
                        raise AssertionError(
                            f"Literal de negocio prohibido {sub.value} en {mod_path.name}:{sub.lineno} ({node.name}); "
                            "debe leerse desde geoprocessing/supuestos.py."
                        )
