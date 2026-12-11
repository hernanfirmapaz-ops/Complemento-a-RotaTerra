import { describe, expect, it } from 'vitest';
import {
  computeWaterMeshDepths,
  detectMobileLightMode,
  elevationToSceneUnits,
  resolveDefaultExaggerationForZone,
  resolveMaxPixelRatio,
  resolveTerrainZoneForExaggeration,
  resolveWaterSubdivision,
} from '../terrain3dUtils';

describe('terrain3dUtils — visor 3D (#33)', () => {
  it('mantiene escala métrica 1:1 real cuando la exageración es 1×', () => {
    const scaleXY = 0.02;
    const zMin = 420;
    const zMax = 450; // 30 m de desnivel
    const baseUnits = elevationToSceneUnits(zMin, zMin, scaleXY, 1);
    const topUnits = elevationToSceneUnits(zMax, zMin, scaleXY, 1);

    expect(baseUnits).toBe(0);
    expect(topUnits).toBeCloseTo(30 * scaleXY, 8);
    expect(elevationToSceneUnits(null, zMin, scaleXY, 3)).toBe(0);
    expect(elevationToSceneUnits(zMax, zMin, scaleXY, 3)).toBeCloseTo(30 * scaleXY * 3, 8);
  });

  it('activa Modo Liviano con viewport de celular (390 px) o pointer coarse', () => {
    expect(detectMobileLightMode(390, false)).toBe(true);
    expect(detectMobileLightMode(1440, true)).toBe(true);
    expect(detectMobileLightMode(1440, false)).toBe(false);
  });

  it('reduce subdivisión de agua y pixel ratio en Modo Liviano', () => {
    expect(resolveWaterSubdivision(true)).toBe(2);
    expect(resolveWaterSubdivision(false)).toBe(4);

    expect(resolveMaxPixelRatio(true, 3)).toBe(1.5);
    expect(resolveMaxPixelRatio(true, 1.25)).toBe(1.25);
    expect(resolveMaxPixelRatio(false, 3)).toBe(2);
  });

  it('spec 036: nunca dibuja agua azul usando sink_depth_m si falta water_depth_m', () => {
    const meshSinAgua = {
      rows: 2,
      cols: 2,
      water_depth_m: null,
      sink_depth_m: [1.2, 0.8, 0.4, 0.0],
    };

    const depths = computeWaterMeshDepths(meshSinAgua as Parameters<typeof computeWaterMeshDepths>[0], true);
    expect(Array.from(depths)).toEqual([0, 0, 0, 0]);

    const meshConAgua = {
      rows: 2,
      cols: 2,
      water_depth_m: [0.35, null, 0, 0.12],
    };
    const depthsWithWater = computeWaterMeshDepths(meshConAgua, true);
    expect(depthsWithWater[0]).toBeCloseTo(0.35, 5);
    expect(depthsWithWater[1]).toBe(0);
    expect(depthsWithWater[2]).toBe(0);
    expect(depthsWithWater[3]).toBeCloseTo(0.12, 5);

    const hidden = computeWaterMeshDepths(meshConAgua, false);
    expect(Array.from(hidden)).toEqual([0, 0, 0, 0]);
  });

  it('selecciona exageración por defecto según zona D-010 (1× sierra, 2× piedemonte, 3,5× llanura)', () => {
    expect(resolveDefaultExaggerationForZone('sierra')).toBe(1);
    expect(resolveDefaultExaggerationForZone('piedemonte')).toBe(2);
    expect(resolveDefaultExaggerationForZone('llanura_medanosa')).toBe(3.5);
    expect(resolveDefaultExaggerationForZone('indeterminada')).toBe(2);
    expect(resolveDefaultExaggerationForZone(null)).toBe(2);

    expect(
      resolveTerrainZoneForExaggeration('llanura_medanosa', [
        { code: 'zona_sierra_menor_precision' },
      ]),
    ).toBe('llanura_medanosa');
    expect(
      resolveTerrainZoneForExaggeration(null, [
        { code: 'zona_sierra_menor_precision' },
      ]),
    ).toBe('sierra');
    expect(resolveTerrainZoneForExaggeration(null, [])).toBeNull();
  });
});
