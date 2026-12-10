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
