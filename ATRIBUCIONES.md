# Atribuciones y Licencias de Datos de Terceros

Este archivo reúne los textos de atribución y términos de licencia exigidos por cada fuente externa utilizada en **Complemento a RotaTerra** (`docs/registro-decisiones.md` D-007 punto 2).

---

## 1. Copernicus DEM GLO-30

- **Proveedor:** Unión Europea / Agencia Espacial Europea (ESA) / DLR / Airbus Defence and Space GmbH.
- **Licencia:** Copernicus DEM Licence (libre con atribución obligatoria).
- **Texto textual de atribución** (página oficial del Copernicus Data Space, leída el 30/11/2026):
  - Distribución de datos **sin modificar**:
    > "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved"
  - Datos **modificados** (recortes, remuestreo, productos derivados — es el caso del Complemento):
    > "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018"
- **Cita en publicaciones:** https://doi.org/10.5270/ESA-c5d3d65
- **Fuente donde se leyó:**
  - https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM
  - DOI: https://doi.org/10.5270/ESA-c5d3d65

---

## 2. Google GEM-15 DTM v1

- **Proveedor:** Google Research (accedido vía Google Cloud Storage / Google Earth Engine).
- **Licencia:** Creative Commons Attribution 4.0 International (CC BY 4.0) — https://creativecommons.org/licenses/by/4.0/
- **Texto textual de atribución** (sección "Terms of Use" de la ficha de Earth Engine, leída el 30/11/2026):
  > "This dataset is licensed under CC-BY 4.0 and requires the following attribution: "This dataset is produced by Google""
- **Cita:**
  > Batchu, V. V., Neumann, M., Li, T., Allen, B., Zhang, J., & Van Arsdale, C. (2026). GEM-15: Global surface and terrain elevation models (15 meters) from sub-meter optical stereo imagery. EarthArXiv [preprint]. https://doi.org/10.31223/X55N75
- **Fuente donde se leyó:**
  - https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1

---

## 3. ICESat-2 ATL08 v7 (NASA / NSIDC)

- **Proveedor:** NASA National Snow and Ice Data Center Distributed Active Archive Center (NSIDC DAAC).
- **Licencia:** Política de datos abiertos de NASA EOSDIS (uso, redistribución y publicación libres con cita obligatoria; no redistribuir en forma alterada sin permiso explícito de ICESat-2 Science Project Office, NASA/GSFC).
- **Cita del producto (v007):**
  > Neuenschwander, A. L., K. L. Pitts, B. P. Jelley, J. Robbins, J. Markel, S. C. Popescu, R. F. Nelson, D. Harding, D. Pederson, B. Klotz, & R. Sheridan. (2025). *ATLAS/ICESat-2 L3A Land and Vegetation Height, Version 7* (ATL08) [Data Set]. Boulder, Colorado USA. NASA National Snow and Ice Data Center Distributed Active Archive Center. https://doi.org/10.5067/ATLAS/ATL08.007
- **Fuente donde se leyó:**
  - https://doi.org/10.5067/ATLAS/ATL08.007

---

## 4. NASADEM (NASA LP DAAC)

- **Proveedor:** NASA JPL / NASA EOSDIS Land Processes Distributed Active Archive Center (LP DAAC).
- **Licencia:** Política de datos abiertos de NASA EOSDIS (acceso abierto, libre de cargos y sin restricción de uso, modificación o redistribución, con cita obligatoria).
- **Cita del producto:**
  > NASA Jet Propulsion Laboratory (JPL). (2020). *NASADEM Merged DEM Global 1 arc second V001* [Data set]. NASA Land Processes Distributed Active Archive Center. https://doi.org/10.5067/MEaSUREs/NASADEM/NASADEM_HGT.001
- **Fuente donde se leyó:**
  - https://doi.org/10.5067/MEaSUREs/NASADEM/NASADEM_HGT.001

---

## 5. SoilGrids 2.0 (ISRIC)

- **Proveedor:** ISRIC — World Soil Information.
- **Licencia:** Creative Commons Attribution 4.0 International (CC BY 4.0) — https://creativecommons.org/licenses/by/4.0/. Según la FAQ de ISRIC: desde 2019 los productos SoilGrids se distribuyen bajo CC BY 4.0. No hay un texto de atribución fijo publicado: se atribuye a "SoilGrids — ISRIC World Soil Information", con enlace a la licencia.
- **Cita:**
  > Poggio, L., de Sousa, L. M., Batjes, N. H., Heuvelink, G. B. M., Kempen, B., Ribeiro, E., and Rossiter, D. (2021). SoilGrids 2.0: producing soil information for the globe with quantified spatial uncertainty. *SOIL*, 7, 217–240. https://doi.org/10.5194/soil-7-217-2021
- **Fuente donde se leyó:**
  - https://docs.isric.org/globaldata/soilgrids/SoilGrids_faqs_02.html
  - https://www.soilgrids.org
  - https://doi.org/10.5194/soil-7-217-2021

---

## 6. Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta

- **Proveedor:** Universidad de La Punta (ULP), Gobierno de San Luis.
- **Licencia / Permiso:** Uso y redistribución en el repositorio autorizados por la Universidad de La Punta (informado el 30/11/2026; ver `docs/registro-decisiones.md`, D-006).
- **Texto textual de atribución obligatoria (D-006):**
  > "Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta"
- **Fuente donde se leyó:**
  - `docs/registro-decisiones.md` (D-006)
  - Portal REM: http://clima.sanluis.gob.ar/

---

## 7. Esri World Imagery (textura satelital base del visor 2D/3D)

- **Proveedor:** Esri, Vantor, Earthstar Geographics y la comunidad de usuarios GIS (endpoint público de teselas sin clave API; cuando no hay conexión se utiliza únicamente el respaldo procedural local generado a partir del relieve, pendiente y NDVI).
- **Licencia:** Términos de uso de ArcGIS Online / Esri Master Agreement (*a verificar* texto literal completo de licencia).
- **Texto textual de atribución** (campo `copyrightText` del servicio REST oficial leído el 09/12/2026):
  > "Source: Esri, Vantor, Earthstar Geographics, and the GIS User Community"
- **Fuente donde se leyó:**
  - Servicio REST oficial: https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer?f=pjson
  - Endpoint de teselas usado: `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}`

