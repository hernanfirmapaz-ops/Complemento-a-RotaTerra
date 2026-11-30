# Grillas Geoidales Recortadas para San Luis (EGM2008 y EGM96)

Este directorio contiene los recortes geoidales binarios en formato estándar PROJ GTX (`.gtx`) para la provincia de San Luis y zonas limítrofes, generados de forma reproducible mediante `scripts/generar_grillas_geoide.py`:

| Archivo | Modelo Geoidal | Resolución original | Tamaño | Bounding Box (WGS84) | Rango de Ondulación $N$ | Uso |
|---|---|---|---|---|---|---|
| `egm08_san_luis.gtx` | EGM2008 (NGA / PROJ) | 2,5 arc-min (~4,6 km) | 56,3 KB | Lon: [-68,02°, -63,98°]<br>Lat: [-37,02°, -30,98°] | +17,56 m a +28,48 m | Conversión de alturas para Copernicus GLO-30 (nativa EGM2008) |
| `egm96_san_luis.gtx` | EGM96 (NGA / PROJ) | 15 arc-min (~27 km) | 1,7 KB | Lon: [-68,12°, -63,88°]<br>Lat: [-37,12°, -30,88°] | +16,85 m a +28,02 m | Conversión de alturas para Google GEM-15 DTM y NASADEM (nativas EGM96) |

## Fuente Oficial
- EGM2008 COG: `https://cdn.proj.org/us_nga_egm08_25.tif`
- EGM96 COG: `https://cdn.proj.org/us_nga_egm96_15.tif`
- National Geospatial-Intelligence Agency (NGA) / PROJ data repository.

## Conversión Geodésica
$$H_{\text{ortométrica}} = h_{\text{elipsoidal}} - N_{\text{geoide}}$$

En San Luis, la diferencia entre alturas elipsoidales WGS84 y cotas ortométricas sobre el geoide supera los **23 metros** (ej. $N \approx +23,45\text{ m}$ en Villa Mercedes), por lo que **no se acepta** asumir equivalencia directa de datum (`assume_same_vertical_datum`). Estas grillas locales garantizan la conversión exacta mediante `pyproj` de forma 100 % offline.
