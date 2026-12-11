"""Verificación E2E del Visor 3D natural (#33).

Valida sin red ni asserts de FPS en CI:
1. En escritorio (1440×900): `data-light-mode="false"`, `data-metric-scale-1x="1:1"`,
   atribución visible de Esri World Imagery y sin errores de JS ni scroll horizontal.
2. En celular (390×844, `has_touch=True`): `Modo Liviano` activo (`data-light-mode="true"`
   y badge con "Modo Liviano"), cambio de exageración vertical a `1×` (`data-exaggeration="1"`
   y badge "(métrica 1:1)"), captura en `tmp_path` y sin scroll horizontal.

Requiere la app servida en `ROTATERRA_URL` (por omisión http://127.0.0.1:8000).
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Page, expect, sync_playwright

BASE_URL = os.environ.get("ROTATERRA_URL", "http://127.0.0.1:8000")
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "lotes"
DEM_TIF = FIXTURES / "san_luis_piedemonte_492_dem.tif"
STEP_TIMEOUT_MS = 120_000

# PNG 1×1 transparente para mantener las pruebas 100 % offline ante tiles externos.
PNG_1X1_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


@pytest.fixture(scope="module")
def lote_con_relieve() -> str:
    """Lote de prueba con DEM de fixture ya procesado (idempotente, sin red)."""
    lote_path = FIXTURES / "san_luis_piedemonte_492.geojson"
    with httpx.Client(base_url=BASE_URL, timeout=120) as api:
        with open(lote_path, "rb") as fh:
            resp = api.post(
                "/api/v1/fields/import",
                files={"file": (lote_path.name, fh, "application/geo+json")},
                data={"default_name": "Lote Piedemonte El Trapiche #492 (San Luis)"},
            )
        resp.raise_for_status()
        campo = resp.json()["fields"][0]
        if not campo.get("has_terrain"):
            with open(DEM_TIF, "rb") as dem:
                proc = api.post(
                    f"/api/v1/fields/{campo['id']}/terrain/process",
                    data={
                        "source_id": "upload",
                        "buffer_m": "300",
                        "source_name": "Fixture DEM de prueba (san_luis_piedemonte_492_dem.tif)",
                        "surface_type": "DSM",
                    },
                    files={"file": (DEM_TIF.name, dem, "image/tiff")},
                )
            proc.raise_for_status()
        return campo["name"]


def _preparar_rutas_offline(page: Page) -> None:
    page.route(
        re.compile(r"https://(server\.arcgisonline\.com|basemaps\.cartocdn\.com|tile\.openstreetmap\.org)/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG_1X1_BYTES),
    )


def test_visor_3d_escala_metrica_y_modo_liviano_movil(
    lote_con_relieve: str,
    tmp_path: Path,
) -> None:
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-webgl", "--disable-3d-apis"],
        )

        # 1. Escritorio (1440×900)
        desktop_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = desktop_ctx.new_page()
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        _preparar_rutas_offline(page)

        page.goto(BASE_URL, wait_until="networkidle")
        page.locator(".lot-card-item", has_text=lote_con_relieve).first.click()

        diorama = page.locator(".diorama-wrapper").first
        expect(diorama).to_be_visible(timeout=STEP_TIMEOUT_MS)
        expect(diorama).to_have_attribute("data-light-mode", "false")
        expect(diorama).to_have_attribute("data-metric-scale-1x", "1:1")

        atribucion = page.locator(".diorama-imagery-attribution").first
        expect(atribucion).to_be_visible()
        expect(atribucion).to_contain_text("Esri")

        doc_overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert not doc_overflow, "Scroll horizontal inesperado en escritorio"
        desktop_ctx.close()

        # 2. Celular (390×844, pointer coarse / touch)
        mobile_ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            has_touch=True,
            is_mobile=True,
        )
        m_page = mobile_ctx.new_page()
        m_page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        _preparar_rutas_offline(m_page)

        m_page.goto(BASE_URL, wait_until="networkidle")
        m_page.locator(".lot-card-item", has_text=lote_con_relieve).first.click()

        m_diorama = m_page.locator(".diorama-wrapper").first
        expect(m_diorama).to_be_visible(timeout=STEP_TIMEOUT_MS)
        expect(m_diorama).to_have_attribute("data-light-mode", "true")
        expect(m_diorama).to_have_attribute("data-metric-scale-1x", "1:1")

        badge = m_page.locator(".diorama-smoothing-badge").first
        expect(badge).to_contain_text("Modo Liviano")

        # Cambiar exageración vertical a 1× (métrica 1:1)
        m_page.get_by_role("button", name="Ajustes de vista").click()
        relief_select = m_page.locator("select.diorama-relief-select").first
        expect(relief_select).to_be_visible()
        relief_select.select_option("1")

        expect(m_diorama).to_have_attribute("data-exaggeration", "1")
        expect(badge).to_contain_text("métrica 1:1")

        captura = tmp_path / "visor3d_mobile.png"
        m_page.screenshot(path=str(captura))
        assert captura.exists() and captura.stat().st_size > 0

        m_doc_overflow = m_page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert not m_doc_overflow, "Scroll horizontal inesperado en celular"
        mobile_ctx.close()
        browser.close()

    assert not page_errors, f"Errores JS no capturados en Visor 3D: {page_errors}"
