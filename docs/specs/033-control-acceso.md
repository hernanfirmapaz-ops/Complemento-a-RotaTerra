# Spec 033 · Control de Acceso, Propiedad de Lotes y Límite de Pedidos (Refs #28)

**Proyecto:** `Complemento-a-RotaTerra`  
**Decisión de base:** `docs/registro-decisiones.md` D-007 punto 7 (*app cerrada: login simple, cada lote con dueño, límite de pedidos*).  
**Alcance:** Solo especificación (sin código en este PR).

---

## 1. Problema y Objetivo

Hoy la API de FastAPI expone todos los endpoints sin autenticación ni aislamiento entre usuarios, lo que bloquea cualquier publicación en un servidor compartido (`#28`). El objetivo es incorporar un control de acceso simple, auditable y sin fricción innecesaria para un proyecto mantenido por una sola persona (`AGENTS.md`).

---

## 2. Requisitos Funcionales

1. **Login simple:**
   - Autenticación por correo/usuario y contraseña (o token de sesión JWT firmado con secreto en variable de entorno `ROTATERRA_AUTH_SECRET`, nunca en código ni en el repo).
   - Endpoints mínimos: `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`.
   - En pruebas automatizadas o desarrollo local explícito puede existir un usuario de prueba sembrado en memoria/fixture, nunca en producción sin credenciales configuradas.
2. **Cada lote con su dueño (`owner_id`):**
   - Todo lote (`field.json` / tabla `fields`) registra `owner_id`.
   - Toda operación de lectura o escritura (`/fields/{id}/...`, `/terrain/...`, `/hydrology/...`, `/scenarios/...`, `/observaciones`) verifica `field.owner_id == current_user.id` (o rol `admin`).
   - Si otro usuario intenta acceder o modificar un lote ajeno, la API responde `403 Forbidden` (o `404` según política de no enumeración) sin filtrar datos del lote.
   - La aplicación no expone lotes de ejemplo ni de muestra (`/fields/sample` eliminado); cada usuario trabaja únicamente con sus propios lotes cargados.
3. **Límite de pedidos (*rate limiting*):**
   - Límite configurable por usuario e IP; al implementar, todos los topes deben declararse como `Supuesto` con nombre en `geoprocessing/supuestos.py` (o en la configuración equivalente de la API), nunca como literales sueltos, y pueden ajustarse por variables de entorno (*supuesto calibrable* hasta medir tráfico real):
     - Lecturas livianas: ej. `60 req/min` (*supuesto calibrable*, declarado como `Supuesto` / config nombrada).
     - Procesamiento pesado (`terrain/process`, `hydrology/static`, `simulate-2d`, `toolkit/run`): ej. `10 req/min` (*supuesto calibrable*, declarado como `Supuesto` / config nombrada).
   - Al superar el límite, la API responde `429 Too Many Requests` con cabecera `Retry-After`.

---

## 3. Criterios de Aceptación (cuando se implemente)

- [ ] Sin token/sesión válida, todos los endpoints de lotes devuelven `401 Unauthorized` (excepto `/api/v1/health` y `/api/v1/auth/login`).
- [ ] Un usuario A no puede leer, simular, exportar ni borrar lotes del usuario B (`403`/`404`).
- [ ] Al superar el umbral de pedidos configurado, la API devuelve `429` con `Retry-After`.
- [ ] Todos los tests pasan offline sin dependencias externas.
