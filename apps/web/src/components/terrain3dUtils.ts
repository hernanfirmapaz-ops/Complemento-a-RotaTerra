import type { MeshOut } from '../types/api'

/** Convierte elevación (m) a unidades de escena con relación métrica real 1:1 cuando exaggeration === 1. */
export function elevationToSceneUnits(
  z: number | null,
  zMin: number,
  scaleXY: number,
  exaggeration: number,
): number {
  const val = z === null ? zMin : z
  return (val - zMin) * scaleXY * exaggeration
}

/** Detecta si corresponde activar el Modo Liviano móvil (pantalla táctil coarse o viewport <= 768 px). */
export function detectMobileLightMode(
  viewportWidth?: number,
  coarsePointer?: boolean,
): boolean {
  const width =
    viewportWidth ??
    (typeof window !== 'undefined' ? window.innerWidth : 1440)
  const isCoarse =
    coarsePointer ??
    (typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(pointer: coarse)').matches)
  return Boolean(isCoarse || width <= 768)
}

export function resolveWaterSubdivision(isMobileLightMode: boolean): number {
  return isMobileLightMode ? 2 : 4
}

export function resolveMaxPixelRatio(
  isMobileLightMode: boolean,
  devicePixelRatio?: number,
): number {
  const dpr =
    devicePixelRatio ??
    (typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1)
  return Math.min(dpr, isMobileLightMode ? 1.5 : 2)
}

/**
 * Extrae las profundidades de agua para la malla 3D (Spec 036).
 * Nunca usa ``sink_depth_m`` como espejo de agua azul cuando falta ``water_depth_m``.
 */
export function computeWaterMeshDepths(
  mesh: Pick<MeshOut, 'rows' | 'cols' | 'water_depth_m'>,
  shouldShowWaterMesh: boolean,
): Float32Array {
  const total = mesh.rows * mesh.cols
  const out = new Float32Array(total)
  if (!shouldShowWaterMesh || !mesh.water_depth_m) {
    return out
  }
  for (let i = 0; i < total; i++) {
    out[i] = mesh.water_depth_m[i] ?? 0
  }
  return out
}

export type TerrainZoneD010 =
  | 'sierra'
  | 'piedemonte'
  | 'llanura_medanosa'
  | 'indeterminada'
  | string
  | null
  | undefined

/**
 * Exageración vertical por defecto según zona D-010 (#33):
 * - sierra: 1× (métrica real 1:1)
 * - piedemonte: 2×
 * - llanura_medanosa: 3,5×
 * - indeterminada / sin dato: 2×
 */
export function resolveDefaultExaggerationForZone(zona: TerrainZoneD010): number {
  const z = String(zona ?? '').trim().toLowerCase()
  if (z === 'sierra') return 1
  if (z === 'piedemonte') return 2
  if (z === 'llanura_medanosa' || z === 'llanura') return 3.5
  return 2
}

/**
 * Resuelve la zona D-010 desde el resumen hidrológico o, si aún no corrió,
 * desde las advertencias de terreno (p. ej. `zona_sierra_menor_precision`).
 */
export function resolveTerrainZoneForExaggeration(
  hydrologyZona: unknown,
  terrainWarnings?: Array<{ code?: string | null }> | null,
): TerrainZoneD010 {
  if (typeof hydrologyZona === 'string' && hydrologyZona.trim().length > 0) {
    return hydrologyZona
  }
  const hasSierraWarning = Boolean(
    terrainWarnings?.some(
      (w) =>
        w?.code === 'zona_sierra_menor_precision' ||
        w?.code === 'zona_sierra_sin_validar',
    ),
  )
  return hasSierraWarning ? 'sierra' : null
}

const SIERRA_LEGACY_MARKER = 'Zona sin validar'
const SIERRA_GENERIC_FALLBACK = 'Precisión menor que en llanura (ver detalle en la API)'

/**
 * Devuelve el aviso de zona Sierra provisto por la API (`aviso_zona` o `warning.message`),
 * o un texto genérico sin números fijos cuando falta o trae el texto legado (#157 / #225).
 */
export function resolveSierraWarningText(
  avisoZona?: string | null,
  terrainWarnings?: Array<{ code?: string | null; message?: string | null }> | null,
): string {
  if (typeof avisoZona === 'string' && avisoZona.trim().length > 0 && !avisoZona.includes(SIERRA_LEGACY_MARKER)) {
    return avisoZona
  }
  const warningMsg = terrainWarnings?.find(
    (w) =>
      (w?.code === 'zona_sierra_menor_precision' || w?.code === 'zona_sierra_sin_validar') &&
      typeof w?.message === 'string' &&
      w.message.trim().length > 0 &&
      !w.message.includes(SIERRA_LEGACY_MARKER),
  )?.message
  if (warningMsg) {
    return warningMsg
  }
  return SIERRA_GENERIC_FALLBACK
}
