import { useState } from 'react'
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { StepNav, type FlowStep } from '../StepNav'
import { LotStep } from '../LotStep'
import { RainStep } from '../RainStep'
import { RainfallSlider } from '../RainfallSlider'
import { ResultStep } from '../ResultStep'
import { HydrologyPanel } from '../../HydrologyPanel'
import type {
  FieldOut,
  HydrologyOut,
  RunoffRunOut,
  AgronomicToolkitOut,
  TerrainOut,
  AntecedentMoisture,
} from '../../../types/api'

// Mocks de datos representativos
const mockField1: FieldOut = {
  id: 'field-1',
  name: 'Lote Norte - San Luis',
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [-66.1, -33.2],
        [-66.08, -33.2],
        [-66.08, -33.18],
        [-66.1, -33.18],
        [-66.1, -33.2],
      ],
    ],
  },
  properties: {},
  area_ha: 145.5,
  declared_area_ha: 145.0,
  utm_epsg: 32719,
  centroid: [-66.09, -33.19],
  bbox: [-66.1, -33.2, -66.08, -33.18],
  warnings: [],
  created_at: '2026-11-20T10:00:00Z',
  source_file: null,
  has_terrain: true,
  has_hydrology: true,
}

const mockField2: FieldOut = {
  id: 'field-2',
  name: 'Lote Sur - Piedemonte',
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [-66.2, -33.4],
        [-66.18, -33.4],
        [-66.18, -33.38],
        [-66.2, -33.38],
        [-66.2, -33.4],
      ],
    ],
  },
  properties: {},
  area_ha: 89.2,
  declared_area_ha: 90.0,
  utm_epsg: 32719,
  centroid: [-66.19, -33.39],
  bbox: [-66.2, -33.4, -66.18, -33.38],
  warnings: [],
  created_at: '2026-11-20T11:00:00Z',
  source_file: null,
  has_terrain: true,
  has_hydrology: true,
}

const mockRun: RunoffRunOut = {
  id: 'run-123',
  field_id: 'field-1',
  name: 'Tormenta 80 mm - Normal',
  rainfall_event_id: 'rain-event-1',
  rainfall_event_name: 'Tormenta 80 mm',
  model: 'SCS-CN-2D',
  processing_version: '1.0.0',
  created_at: '2026-11-20T12:00:00Z',
  is_active: true,
  field_conditions: {},
  cn_result: {
    precipitation_mm: 80,
    cn_ii_base: 75,
    cn_effective: 75,
    antecedent_moisture: 'medium',
    lambda_ratio: 0.2,
    potential_retention_s_mm: 84.67,
    initial_abstraction_ia_mm: 16.93,
    infiltration_after_ia_f_mm: 35.2,
    total_retention_losses_mm: 52.13,
    runoff_q_mm: 27.87,
    runoff_coefficient: 0.348,
    mass_balance_error_mm: 0.0,
  },
  spatial_summary: {
    runoff_generated_q_mm: 27.87,
    field_runoff_generated_m3: 40550,
    external_runoff_inflow_m3: 12000,
    total_runoff_supply_m3: 52550,
    potential_depression_retention_m3: 8500,
    net_outflow_potential_m3: 44050,
    peak_discharge_m3_s: 4.2,
    max_cell_cumulative_runoff_m3: 1200,
    max_cell_runoff_load_mm: 85.0,
    mean_cell_runoff_load_mm: 36.2,
    high_concentration_area_ha: 14.8,
  },
  confidence: {
    level: 'alto',
    score: 0.88,
    reasons: ['Relieve Copernicus 30m validado', 'Suelo INTA GeoINTA confirmado'],
    relief_note: 'DEM satelital sin artefactos',
    soil_note: 'Serie San Ignacio franco arenoso',
    rain_note: 'Tormenta sintética 24h Huff',
  },
  hydrodynamic_2d_summary: {
    manning_n: 0.04,
    ponding_threshold_m: 0.05,
    hydraulic_structures_applied: 0,
    Effective_runoff_input_mm: 27.87,
    infiltration_losses_mm: 0.0,
    max_water_depth_in_field_m: 0.42,
    mean_max_water_depth_in_field_m: 0.08,
    final_retained_water_depth_max_m: 0.35,
    max_velocity_in_field_m_s: 1.15,
    max_unit_discharge_in_field_m2_s: 0.48,
    ponded_area_in_field_ha: 6.4,
    ponded_area_in_field_pct: 4.4,
    ponded_retained_volume_in_field_m3: 7200,
    domain_input_volume_m3: 52550,
    domain_final_storage_m3: 7200,
    domain_boundary_outflow_m3: 45350,
    mass_balance_relative_error: 0.001,
    solver_mode: 'diffusive',
  },
  assumptions_and_notes: [],
  warnings: [],
  limitations: [],
  ponded_area_pct: 4.4,
  field_area_ha: 145.5,
}

const mockToolkit: AgronomicToolkitOut = {
  field_id: 'field-1',
  processed_at: '2026-11-20T12:00:00Z',
  parameters: {},
  erosion_usle: {
    r_storm_mj_mm_ha_h: 450.0,
    k_factor: 0.035,
    c_factor: 0.18,
    p_factor: 0.8,
    ls_mean_in_field: 1.85,
    ls_max_in_field: 4.2,
    mean_soil_loss_t_ha: 4.1,
    max_soil_loss_t_ha: 18.2,
    total_field_soil_loss_tons: 596.55,
    gully_initiation_cells: 12,
    gully_risk_area_ha: 2.1,
    erosion_severity: 'moderada',
  },
  water_balance_monthly: {
    source: 'NASA POWER Climatology (1991-2020)',
    available_water_capacity_max_mm: 140.0,
    annual_precipitation_mm: 680.0,
    annual_et0_mm: 1120.0,
    deficit_months_count: 5,
    excess_months_count: 1,
    final_available_water_mm: 85.0,
    final_available_water_pct: 60.7,
    months: [],
  },
  warnings: [],
  limitations: [],
} as unknown as AgronomicToolkitOut

const mockTerrain: TerrainOut = {
  field_id: 'field-1',
  processing_version: '1.0.0',
  processed_at: '2026-11-20T10:05:00Z',
  parameters: {},
  source: {
    source_id: 'copernicus_glo30',
    source_name: 'Copernicus GLO-30 DEM',
    source_url: null,
    license: 'Open Access',
    surface_type: 'DSM',
    nominal_resolution_m: 30,
    vertical_datum: 'EGM96',
    vertical_accuracy_m: 2.5,
    vertical_accuracy_note: 'Global accuracy ~2m',
    acquisition_start: '2011-01-01',
    acquisition_end: '2015-12-31',
    acquisition_method: 'TanDEM-X radar',
  },
  quality: {
    pixel_size_m: 30,
    source_pixel_size_m: [30, 30],
    crs: 'EPSG:32719',
    vertical_datum: 'EGM96',
    vertical_accuracy_m: 2.5,
    surface_type: 'DSM',
    width: 100,
    height: 100,
    buffer_m: 200,
    cells_in_field: 1616,
    cells_in_area: 2500,
    nodata_pct_field: 0,
    nodata_pct_area: 0,
    elevation_field: { min: 610, max: 645, mean: 625, range: 35 },
    elevation_area: { min: 605, max: 650, mean: 624, range: 45 },
    field_area_ha: 145.5,
    warnings: [],
  },
  files: {},
  limitations: [],
}

describe('Flujo Lote -> Lluvia -> Resultado', () => {
  describe('Paso 1: StepNav (barra de progreso y navegación)', () => {
    it('muestra los tres pasos ordenados', () => {
      render(
        <StepNav
          currentStep="lote"
          completedSteps={[]}
          onSelectStep={vi.fn()}
        />,
      )

      expect(screen.getByText('1. Lote')).toBeInTheDocument()
      expect(screen.getByText('2. Lluvia')).toBeInTheDocument()
      expect(screen.getByText('3. Resultado')).toBeInTheDocument()
    })

    it('marca el paso activo con aria-current="step"', () => {
      render(
        <StepNav
          currentStep="lluvia"
          completedSteps={['lote']}
          onSelectStep={vi.fn()}
        />,
      )

      const activeBtn = screen.getByRole('button', { name: /2\. Lluvia/i })
      expect(activeBtn).toHaveAttribute('aria-current', 'step')
    })

    it('permite hacer clic en pasos completados pero no en pendientes', () => {
      const handleSelect = vi.fn()
      render(
        <StepNav
          currentStep="lluvia"
          completedSteps={['lote']}
          onSelectStep={handleSelect}
        />,
      )

      const loteBtn = screen.getByRole('button', { name: /1\. Lote/i })
      const resultadoBtn = screen.getByRole('button', { name: /3\. Resultado/i })

      expect(loteBtn).not.toBeDisabled()
      expect(resultadoBtn).toBeDisabled()

      fireEvent.click(loteBtn)
      expect(handleSelect).toHaveBeenCalledWith('lote')

      fireEvent.click(resultadoBtn)
      expect(handleSelect).not.toHaveBeenCalledWith('resultado')
    })

    it('muestra resúmenes de lote, lluvia y resultado si están provistos', () => {
      render(
        <StepNav
          currentStep="resultado"
          completedSteps={['lote', 'lluvia']}
          onSelectStep={vi.fn()}
          lotSummary="145 ha"
          rainSummary="80 mm"
          resultSummary="35% escurrimiento"
        />,
      )

      expect(screen.getByText('145 ha')).toBeInTheDocument()
      expect(screen.getByText('80 mm')).toBeInTheDocument()
      expect(screen.getByText('35% escurrimiento')).toBeInTheDocument()
    })
  })

  describe('Paso 1: LotStep (selección o carga de lote)', () => {
    it('renderiza la lista de lotes disponibles', () => {
      render(
        <LotStep
          fields={[mockField1, mockField2]}
          activeField={mockField1}
          onSelectField={vi.fn()}
          onOpenDrawer={vi.fn()}
          onFileUpload={vi.fn()}
          onContinue={vi.fn()}
          busy={false}
        />,
      )

      // Aparece en la lista de lotes analizados
      expect(screen.getAllByText('Lote Norte - San Luis').length).toBeGreaterThanOrEqual(1)
      expect(screen.getByText('Lote Sur - Piedemonte')).toBeInTheDocument()
      expect(screen.getAllByText(/145\.5 ha/i).length).toBeGreaterThanOrEqual(1)
    })

    it('llama a onSelectField cuando el usuario elige otro lote', () => {
      const onSelect = vi.fn()
      render(
        <LotStep
          fields={[mockField1, mockField2]}
          activeField={mockField1}
          onSelectField={onSelect}
          onOpenDrawer={vi.fn()}
          onFileUpload={vi.fn()}
          onContinue={vi.fn()}
          busy={false}
        />,
      )

      const field2Btn = screen.getByRole('button', { name: /Lote Sur - Piedemonte/i })
      fireEvent.click(field2Btn)
      expect(onSelect).toHaveBeenCalledWith('field-2')
    })

    it('llama a onOpenDrawer al hacer clic en "Dibujar en el mapa satelital"', () => {
      const onOpenDrawer = vi.fn()
      render(
        <LotStep
          fields={[mockField1]}
          activeField={mockField1}
          onSelectField={vi.fn()}
          onOpenDrawer={onOpenDrawer}
          onFileUpload={vi.fn()}
          onContinue={vi.fn()}
          busy={false}
        />,
      )

      const drawBtn = screen.getByRole('button', { name: /Dibujar en el mapa satelital/i })
      fireEvent.click(drawBtn)
      expect(onOpenDrawer).toHaveBeenCalledTimes(1)
    })

    it('llama a onContinue cuando se presiona "Continuar a Lluvia →"', () => {
      const onContinue = vi.fn()
      render(
        <LotStep
          fields={[mockField1]}
          activeField={mockField1}
          onSelectField={vi.fn()}
          onOpenDrawer={vi.fn()}
          onFileUpload={vi.fn()}
          onContinue={onContinue}
          busy={false}
        />,
      )

      const continueBtn = screen.getByRole('button', { name: /Continuar a Lluvia/i })
      fireEvent.click(continueBtn)
      expect(onContinue).toHaveBeenCalledTimes(1)
    })

    it('deshabilita botones de acción cuando busy=true', () => {
      render(
        <LotStep
          fields={[mockField1]}
          activeField={mockField1}
          onSelectField={vi.fn()}
          onOpenDrawer={vi.fn()}
          onFileUpload={vi.fn()}
          onContinue={vi.fn()}
          busy={true}
        />,
      )

      expect(screen.getByRole('button', { name: /Dibujar en el mapa satelital/i })).toBeDisabled()
      expect(screen.getByRole('button', { name: /Continuar a Lluvia/i })).toBeDisabled()
    })
  })

  describe('Paso 2: RainStep (configuración de la lluvia)', () => {
    it('muestra los 3 escenarios predeterminados de lluvia (30, 80, 130 mm)', () => {
      render(
        <RainStep
          stormMm={80}
          onSelectMm={vi.fn()}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={vi.fn()}
          onBack={vi.fn()}
          busy={false}
        />,
      )

      expect(screen.getByText(/Conservador 30 mm/i)).toBeInTheDocument()
      expect(screen.getByText(/Medio 80 mm/i)).toBeInTheDocument()
      expect(screen.getByText(/Crítico 130 mm/i)).toBeInTheDocument()
    })

    it('llama a onSelectMm al cambiar el escenario de milímetros', () => {
      const onSelectMm = vi.fn()
      render(
        <RainStep
          stormMm={80}
          onSelectMm={onSelectMm}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={vi.fn()}
          onBack={vi.fn()}
          busy={false}
        />,
      )

      const opt130 = screen.getByRole('button', { name: /Crítico 130 mm/i })
      fireEvent.click(opt130)
      expect(onSelectMm).toHaveBeenCalledWith(130)
    })

    it('llama a onSimulate al presionar "Simular lluvia de ..."', () => {
      const onSimulate = vi.fn()
      render(
        <RainStep
          stormMm={80}
          onSelectMm={vi.fn()}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={onSimulate}
          onBack={vi.fn()}
          busy={false}
        />,
      )

      const simBtn = screen.getByRole('button', { name: /Simular lluvia de 80 mm/i })
      fireEvent.click(simBtn)
      expect(onSimulate).toHaveBeenCalledTimes(1)
    })

    it('llama a onBack al presionar "Cambiar de lote"', () => {
      const onBack = vi.fn()
      render(
        <RainStep
          stormMm={80}
          onSelectMm={vi.fn()}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={vi.fn()}
          onBack={onBack}
          busy={false}
        />,
      )

      const backBtn = screen.getByRole('button', { name: /Cambiar de lote/i })
      fireEvent.click(backBtn)
      expect(onBack).toHaveBeenCalledTimes(1)
    })

    it('integra RainfallSlider con entrada numérica sincronizada y formato con coma decimal', () => {
      const onSelectMm = vi.fn()
      render(
        <RainfallSlider
          value={60}
          onChange={onSelectMm}
        />,
      )

      const numberInput = screen.getByRole('textbox')
      expect(numberInput).toHaveValue('60')

      // Cambiamos el valor mediante el input numérico
      fireEvent.change(numberInput, { target: { value: '75,5' } })
      expect(onSelectMm).toHaveBeenCalledWith(75.5)
    })

    it('muestra marcas T2 a T50 de la REM citando estrictamente "en un día"', () => {
      const mockLadder: any = {
        field_id: 'field-1',
        status: 'ok',
        parameters: {
          soil_id: 'B',
          amc: 'medium',
          cover_type: 'soja_maiz_sd_buena',
          cn_base: 70,
        },
        benchmark_timing_ms: 25.0,
        step_size_mm: 10,
        critical_ponding_threshold_mm: 50.0,
        ladder: [
          { precipitation_mm: 10, ponded_area_ha: 0.0, ponded_area_pct: 0.0, outflow_volume_m3: 0.0, soil_loss_t_ha_yr: 0.0 },
          { precipitation_mm: 50, ponded_area_ha: 1.2, ponded_area_pct: 0.8, outflow_volume_m3: 9400.0, soil_loss_t_ha_yr: 0.2 },
          { precipitation_mm: 100, ponded_area_ha: 4.8, ponded_area_pct: 3.3, outflow_volume_m3: 50900.0, soil_loss_t_ha_yr: 0.8 },
        ],
        return_periods_station: {
          station_id: 42,
          station_name: 'REM San Luis · Villa Mercedes',
          distance_km: 14.5,
          method: 'Gumbel 2008–2025 (precipitación máxima diaria, "en un día")',
          milimetros: {
            T2: 52.1,
            T10: 76.8,
            T25: 88.9,
            T50: 98.4,
          },
          source_citation: 'Red de Estaciones Meteorológicas (REM) de San Luis. Ajuste Gumbel 2008–2025.',
        },
      }

      render(
        <RainfallSlider
          value={50}
          onChange={vi.fn()}
          ladderData={mockLadder}
        />,
      )

      expect(screen.getByText('T2')).toBeInTheDocument()
      expect(screen.getByText('T10')).toBeInTheDocument()
      expect(screen.getByText('T25')).toBeInTheDocument()
      expect(screen.getByText('T50')).toBeInTheDocument()

      // Hover sobre T2 para desplegar el tooltip explicativo con fuente
      fireEvent.mouseEnter(screen.getByText('T2'))

      expect(screen.getByText(/Villa Mercedes/i)).toBeInTheDocument()
      expect(screen.getByText(/en un día/i)).toBeInTheDocument()
      expect(screen.queryByText(/en 24 h/i)).toBeNull()
      expect(screen.getByText(/Umbral crítico de anegamiento/i)).toBeInTheDocument()
      expect(screen.getByText(/P ≈ 50 mm/i)).toBeInTheDocument()
    })

    it('muestra "—" cuando no hay anegamiento máximo (sin "|| 1") y texto descriptivo si no hay umbral crítico', () => {
      const mockLadderFlat: any = {
        field_id: 'field-flat',
        status: 'ready',
        parameters: { soil_id: 'B', amc: 'medium', cover_type: 'soja_maiz_sd_buena', cn_base: 70 },
        benchmark_timing_ms: 20.0,
        step_size_mm: 10,
        critical_ponding_threshold_mm: null,
        ladder: [
          { precipitation_mm: 10, ponded_area_ha: 0.0, ponded_area_pct: 0.0, outflow_volume_m3: 0.0, soil_loss_t_ha_yr: null },
          { precipitation_mm: 50, ponded_area_ha: 0.0, ponded_area_pct: 0.0, outflow_volume_m3: 1000.0, soil_loss_t_ha_yr: null },
          { precipitation_mm: 100, ponded_area_ha: 0.0, ponded_area_pct: 0.0, outflow_volume_m3: 5000.0, soil_loss_t_ha_yr: null },
        ],
        return_periods_station: null,
      }

      render(
        <RainfallSlider
          value={50}
          onChange={vi.fn()}
          ladderData={mockLadderFlat}
        />,
      )

      expect(screen.getByText(/0.*ha anegadas \(—\)/i)).toBeInTheDocument()
      expect(screen.getByText(/Sin umbral crítico de saturación evidente/i)).toBeInTheDocument()
    })

    it('muestra selector IDF T2..T50 con estación, distancia, IC 95 % y etiqueta extrapolado (#81)', () => {
      const onSelectMm = vi.fn()
      const mockLadderWithIdf: any = {
        field_id: 'field-idf',
        status: 'ready',
        parameters: { soil_id: 'B', amc: 'medium', cover_type: 'soja_maiz_sd_buena', cn_base: 70 },
        benchmark_timing_ms: 20.0,
        step_size_mm: 10,
        critical_ponding_threshold_mm: null,
        ladder: [
          { precipitation_mm: 10, ponded_area_ha: 0.0, ponded_area_pct: 0.0, outflow_volume_m3: 0.0, soil_loss_t_ha_yr: null },
          { precipitation_mm: 80, ponded_area_ha: 1.5, ponded_area_pct: 1.0, outflow_volume_m3: 4500.0, soil_loss_t_ha_yr: null },
        ],
        return_periods_station: {
          station_id: 13,
          station_name: 'Justo Daract',
          distance_km: 18.2,
          method: 'IDF horaria REM',
          milimetros: { T2: 65.1, T5: 80.5, T10: 90.8, T25: 103.5, T50: 113.0 },
          idf: {
            station_id: 13,
            station_name: 'Justo Daract',
            distance_km: 18.2,
            method: 'IDF horaria REM',
            n_local_years: 8,
            complete_years: [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026],
            milimetros_24h: { T2: 65.1, T5: 80.5, T10: 90.8, T25: 103.5, T50: 113.0 },
            quantiles_24h: {
              T2: { return_period_years: 2, mm: 65.1, ic_95_mm: [52.0, 78.2], intensidad_mm_h: 2.71, ic_95_mm_h: [2.17, 3.26], extrapolado: false },
              T5: { return_period_years: 5, mm: 80.5, ic_95_mm: [61.0, 100.0], intensidad_mm_h: 3.35, ic_95_mm_h: [2.54, 4.17], extrapolado: false },
              T10: { return_period_years: 10, mm: 90.8, ic_95_mm: [66.5, 115.1], intensidad_mm_h: 3.78, ic_95_mm_h: [2.77, 4.80], extrapolado: false },
              T25: { return_period_years: 25, mm: 103.5, ic_95_mm: [74.0, 133.0], intensidad_mm_h: 4.31, ic_95_mm_h: [3.08, 5.54], extrapolado: true },
              T50: { return_period_years: 50, mm: 113.0, ic_95_mm: [79.0, 147.0], intensidad_mm_h: 4.71, ic_95_mm_h: [3.29, 6.13], extrapolado: true },
            },
          },
        },
      }

      render(
        <RainStep
          stormMm={80}
          onSelectMm={onSelectMm}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={vi.fn()}
          onBack={vi.fn()}
          busy={false}
          ladderData={mockLadderWithIdf}
        />,
      )

      const selector = screen.getByTestId('idf-return-period-selector')
      expect(selector).toBeInTheDocument()
      expect(selector).toHaveTextContent('Justo Daract (18.2 km)')
      expect(selector).toHaveTextContent('IC 95 %: 61.0–100.0 mm')
      expect(screen.getAllByText('extrapolado').length).toBe(2)

      fireEvent.click(screen.getByTestId('idf-btn-T10'))
      expect(onSelectMm).toHaveBeenCalledWith(91)
    })
  })

  describe('Paso 3: ResultStep (presentación de resultados y métricas)', () => {
    it('muestra las métricas clave de escurrimiento, anegamiento y erosión', () => {
      render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )

      // Escurrimiento 35%
      expect(screen.getByText('35')).toBeInTheDocument()
      expect(screen.getByText('Escurre fuera del lote')).toBeInTheDocument()

      // Anegamiento: 4,4 % principal, 6,4 ha de 146 ha debajo (Issue #85)
      expect(screen.getByText('4,4')).toBeInTheDocument()
      expect(screen.getByText('Superficie anegable')).toBeInTheDocument()
      expect(screen.getByText('6,4 ha de 146 ha')).toBeInTheDocument()

      // Erosión USLE 4.1 t/ha
      expect(screen.getByText('4.1')).toBeInTheDocument()
      expect(screen.getByText('Pérdida de suelo')).toBeInTheDocument()
    })

    it('muestra nivel de confianza del resultado', () => {
      render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )

      expect(screen.getByText(/Indicador de confianza: Alto/i)).toBeInTheDocument()
    })

    it('permite cambiar la capa activa del visor 3D', () => {
      const onSelectOverlay = vi.fn()
      render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={onSelectOverlay}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )

      // Clic en la capa de erosión
      const erosionLayer = screen.getByText('Pérdida de suelo y cárcavas')
      fireEvent.click(erosionLayer)
      expect(onSelectOverlay).toHaveBeenCalledWith('erosion')
    })

    it('llama a onChangeLot y onReplayRain en los botones de acción', () => {
      const onChangeLot = vi.fn()
      const onReplayRain = vi.fn()
      render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={onReplayRain}
          onChangeLot={onChangeLot}
          busy={false}
        />,
      )

      fireEvent.click(screen.getByRole('button', { name: /Cambiar de lote/i }))
      expect(onChangeLot).toHaveBeenCalledTimes(1)

      fireEvent.click(screen.getByRole('button', { name: /Probar otra lluvia/i }))
      expect(onReplayRain).toHaveBeenCalledTimes(1)
    })

    it('maneja datos nulos sin fallar (modo sin simulación)', () => {
      render(
        <ResultStep
          stormMm={80}
          run={null}
          runsList={[]}
          toolkit={null}
          terrain={null}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )

      // Valores nulos renderizan guiones o fallback
      expect(screen.getByText('Superficie anegable')).toBeInTheDocument()
      expect(screen.getByText('Escurre fuera del lote')).toBeInTheDocument()
      expect(screen.getByText('Pérdida de suelo')).toBeInTheDocument()
      expect(screen.getAllByText('Sin dato').length).toBeGreaterThanOrEqual(1)
    })

    it('separa Depresión del terreno de Bajo anegable y muestra banda + señales faltantes (Spec 036)', () => {
      const runWithBand: RunoffRunOut = {
        ...mockRun,
        depresion_terreno_ha: 66.63,
        depresion_terreno_m3: 48000,
        depresion_profundidad_max_m: 1.45,
        bajos_anegables_ha: null,
        hydrodynamic_2d_summary: undefined,
        probabilidad_anegamiento: {
          prob_min: 0.05,
          prob_max: 0.45,
          prob_puntual: null,
          clase: 'baja–media',
          es_banda: true,
          senales_faltantes: ['F_agua parcial: sin Sentinel-1', 'F_napa: sin dato'],
          nota: 'Banda 0.05–0.45 (baja–media); F_agua parcial: sin Sentinel-1; sin dato de napa (no se asume profunda)',
          senales: { F_napa: { valor_texto: 'sin dato' } },
        },
      }

      render(
        <ResultStep
          stormMm={80}
          run={runWithBand}
          runsList={[runWithBand]}
          toolkit={null}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )

      expect(screen.getByText('Depresión del terreno (topográfico)')).toBeInTheDocument()
      expect(screen.getByText('Bajo anegable (hidrológico)')).toBeInTheDocument()
      expect(screen.getByText(/66,63 ha/)).toBeInTheDocument()
      expect(screen.getByText(/baja–media \(5–45 %\)/)).toBeInTheDocument()
      expect(screen.getByText(/Napa: sin dato/)).toBeInTheDocument()
      expect(screen.getByText(/F_agua parcial: sin Sentinel-1/)).toBeInTheDocument()
    })
  })

  describe('Integración: Flujo completo interactivo (Lote -> Lluvia -> Resultado)', () => {
    function SimulatedAppFlow() {
      const [step, setStep] = useState<FlowStep>('lote')
      const [completed, setCompleted] = useState<FlowStep[]>([])
      const [activeField, setActiveField] = useState<FieldOut | null>(mockField1)
      const [stormMm, setStormMm] = useState<number>(80)
      const [amc, setAmc] = useState<AntecedentMoisture>('medium')
      const [coverCode, setCoverCode] = useState<string>('soja_maiz_sd_buena')
      const [run, setRun] = useState<RunoffRunOut | null>(null)

      const handleContinueLot = () => {
        if (!completed.includes('lote')) {
          setCompleted([...completed, 'lote'])
        }
        setStep('lluvia')
      }

      const handleSimulate = () => {
        if (!completed.includes('lluvia')) {
          setCompleted([...completed, 'lluvia'])
        }
        setRun(mockRun)
        setStep('resultado')
      }

      const handleBackToLot = () => setStep('lote')
      const handleReplayRain = () => setStep('lluvia')

      return (
        <div data-testid="app-flow-container">
          <StepNav
            currentStep={step}
            completedSteps={completed}
            onSelectStep={setStep}
            lotSummary={activeField ? `${Math.round(activeField.area_ha)} ha` : null}
            rainSummary={`${stormMm} mm`}
            resultSummary={run ? `${Math.round(run.cn_result.runoff_coefficient * 100)}% escurrimiento` : null}
          />

          {step === 'lote' && (
            <LotStep
              fields={[mockField1, mockField2]}
              activeField={activeField}
              onSelectField={(id) => {
                const found = [mockField1, mockField2].find((f) => f.id === id) ?? null
                setActiveField(found)
              }}
              onOpenDrawer={vi.fn()}
              onFileUpload={vi.fn()}
              onContinue={handleContinueLot}
              busy={false}
            />
          )}

          {step === 'lluvia' && (
            <RainStep
              stormMm={stormMm}
              onSelectMm={setStormMm}
              amc={amc}
              onChangeAmc={setAmc}
              coverCode={coverCode}
              onChangeCoverCode={setCoverCode}
              dailyRainContext={null}
              selectedDate=""
              onChangeSelectedDate={vi.fn()}
              onSimulateDailyDate={vi.fn()}
              onSimulate={handleSimulate}
              onBack={handleBackToLot}
              busy={false}
            />
          )}

          {step === 'resultado' && (
            <ResultStep
              stormMm={stormMm}
              run={run}
              runsList={run ? [run] : []}
              toolkit={mockToolkit}
              terrain={mockTerrain}
              activeOverlay="waterlogging"
              onSelectOverlay={vi.fn()}
              onReplayRain={handleReplayRain}
              onChangeLot={handleBackToLot}
              busy={false}
            />
          )}
        </div>
      )
    }

    it('navega de punta a punta: lote seleccionado -> lluvia elegida -> simulación -> resultado visible', () => {
      render(<SimulatedAppFlow />)

      // 1. Iniciamos en paso "lote": vemos título y botón de continuar
      expect(screen.getByText('Elegí tu lote')).toBeInTheDocument()
      expect(screen.getAllByText('Lote Norte - San Luis').length).toBeGreaterThanOrEqual(1)

      const btnContinuarLluvia = screen.getByRole('button', { name: /Continuar a Lluvia/i })
      fireEvent.click(btnContinuarLluvia)

      // 2. Pasamos a paso "lluvia": vemos opciones de precipitación
      expect(screen.getByText('¿Cuánto llueve?')).toBeInTheDocument()
      expect(screen.getByText(/Medio 80 mm/i)).toBeInTheDocument()

      // Cambiamos a lluvia de 130 mm
      const opt130 = screen.getByRole('button', { name: /Crítico 130 mm/i })
      fireEvent.click(opt130)

      // Hacemos clic en simular
      const btnSimular = screen.getByRole('button', { name: /Simular lluvia de 130 mm/i })
      fireEvent.click(btnSimular)

      // 3. Pasamos a paso "resultado": vemos las métricas y capas
      expect(screen.getByText(/Qué pasó con 130 mm/i)).toBeInTheDocument()
      expect(screen.getByText('35')).toBeInTheDocument()
      expect(screen.getByText('4,4')).toBeInTheDocument()
      expect(screen.getByText('6,4 ha de 146 ha')).toBeInTheDocument()

      // 4. Volver a lluvia con "Probar otra lluvia"
      const btnProbarOtra = screen.getByRole('button', { name: /Probar otra lluvia/i })
      fireEvent.click(btnProbarOtra)
      expect(screen.getByText('¿Cuánto llueve?')).toBeInTheDocument()

      // 5. Volver a lote con StepNav
      const navLoteBtn = screen.getByRole('button', { name: /1\. Lote/i })
      fireEvent.click(navLoteBtn)
      expect(screen.getByText('Elegí tu lote')).toBeInTheDocument()
    })

    it('muestra atribución obligatoria REM (D-006) cuando se usan datos REM en lluvia y resultados', () => {
      const remAttr = 'Datos: Red de Estaciones Meteorológicas (REM) de San Luis — Universidad de La Punta'
      const ladderConRem = {
        field_id: 'field-1',
        status: 'ok',
        parameters: { soil_id: 'B', amc: 'medium', cover_type: 'soja_maiz_sd_buena', cn_base: 75 },
        benchmark_timing_ms: 10,
        step_size_mm: 10,
        critical_ponding_threshold_mm: 80,
        return_periods_station: {
          station_id: 42,
          station_name: 'Villa Mercedes',
          distance_km: 1.5,
          method: 'Gumbel',
          milimetros: { T2: 52.2, T10: 76.8, T25: 89.2, T50: 98.4 },
          attribution: remAttr,
        },
        ladder: [
          { precipitation_mm: 30, ponded_area_ha: 0.5, ponded_area_pct: 0.3, outflow_volume_m3: 100, soil_loss_t_ha_yr: 1.0 },
          { precipitation_mm: 80, ponded_area_ha: 3.0, ponded_area_pct: 2.0, outflow_volume_m3: 1200, soil_loss_t_ha_yr: 3.5 },
        ],
      }

      const { unmount } = render(
        <RainStep
          stormMm={80}
          onSelectMm={vi.fn()}
          amc="medium"
          onChangeAmc={vi.fn()}
          coverCode="soja_maiz_sd_buena"
          onChangeCoverCode={vi.fn()}
          dailyRainContext={null}
          selectedDate=""
          onChangeSelectedDate={vi.fn()}
          onSimulateDailyDate={vi.fn()}
          onSimulate={vi.fn()}
          onBack={vi.fn()}
          ladderData={ladderConRem}
          busy={false}
        />,
      )
      expect(screen.getAllByText(remAttr).length).toBeGreaterThanOrEqual(1)
      unmount()

      const remRun = {
        ...mockRun,
        rainfall_source_type: 'REM_SAN_LUIS',
        rem_attribution: remAttr,
      }
      render(
        <ResultStep
          stormMm={80}
          run={remRun}
          runsList={[remRun]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )
      expect(screen.getAllByText(remAttr).length).toBeGreaterThanOrEqual(1)
    })

    it('muestra confianza "Sin evaluar" sin datos y caudal pico descartado (#75) en ResultStep', () => {
      const runSinConfianzaNiPico = {
        ...mockRun,
        confidence: null,
        spatial_summary: {
          ...mockRun.spatial_summary,
          peak_discharge_m3_s: null,
          caudal_pico_m3_s: null,
          caudal_pico_estado: 'descartado: requiere hidrograma (#75)',
        },
      }
      render(
        <ResultStep
          stormMm={80}
          run={runSinConfianzaNiPico}
          runsList={[runSinConfianzaNiPico]}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )
      expect(screen.getByText(/Indicador de confianza:\s*Sin evaluar/i)).toBeInTheDocument()
      expect(screen.getByText('descartado: requiere hidrograma (#75)')).toBeInTheDocument()
    })

    it('muestra únicamente el aviso nuevo de menor precisión en Sierra (D-012) en ResultStep', () => {
      // Actualizado por D-012: sierra se detecta por código o aviso_zona y muestra el aviso NMAD 0,98 m
      const avisoSierra = 'Precisión menor que en llanura (NMAD 0,98 m, D-012)'
      const terrainSierra: TerrainOut = {
        ...mockTerrain,
        quality: {
          ...mockTerrain.quality,
          warnings: [{ code: 'zona_sierra_menor_precision', level: 'advertencia', message: avisoSierra }],
        },
      }
      const { container } = render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={terrainSierra}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )
      const banner = container.querySelector('.sierra-precision-banner')
      expect(banner).not.toBeNull()
      expect(banner).toHaveTextContent('⚠️ Aviso: Precisión menor que en llanura (NMAD 0,98 m, D-012)')
      expect(container.textContent).not.toContain('Zona sin validar')
    })

    it('con código de sierra y mensaje viejo muestra el cartel con el texto vigente D-012 y nunca "Zona sin validar"', () => {
      // Lote de sierra procesado antes de D-012: tanto con zona_sierra_sin_validar como con zona_sierra_menor_precision
      // y mensaje viejo, el cartel debe aparecer siempre con el texto nuevo y jamás mostrar "Zona sin validar".
      const avisoViejo = 'Zona sin validar (D-005: N=1.080, NMAD 2,09 m)'
      for (const code of ['zona_sierra_sin_validar', 'zona_sierra_menor_precision']) {
        const terrainLegado: TerrainOut = {
          ...mockTerrain,
          quality: {
            ...mockTerrain.quality,
            warnings: [{ code, level: 'advertencia', message: avisoViejo }],
          },
        }
        const { container, unmount } = render(
          <ResultStep
            stormMm={80}
            run={{ ...mockRun, warnings: [avisoViejo] }}
            runsList={[mockRun]}
            toolkit={mockToolkit}
            terrain={terrainLegado}
            activeOverlay="waterlogging"
            onSelectOverlay={vi.fn()}
            onReplayRain={vi.fn()}
            onChangeLot={vi.fn()}
            busy={false}
          />,
        )
        const banner = container.querySelector('.sierra-precision-banner')
        expect(banner).not.toBeNull()
        expect(banner).toHaveTextContent('⚠️ Aviso: Precisión menor que en llanura (ver detalle en la API)')
        expect(container.textContent).not.toContain('Zona sin validar')
        expect(banner?.textContent).not.toContain('0,98')
        unmount()
      }

      // También en HydrologyPanel cuando aviso_zona guardado trae el mensaje viejo
      const hydroLegado = {
        field_id: 'field-1',
        processing_version: '1.0.0',
        processed_at: '2026-11-20T10:05:00Z',
        parameters: {},
        summary: {
          depressions_count: 0,
          depressions_in_field_count: 0,
          depressions_filled_count: 0,
          total_depression_area_in_field_ha: 0,
          total_depression_volume_in_field_m3: 0,
          max_depression_depth_in_field_m: 0,
          max_mfd_area_in_field_ha: 1.0,
          max_d8_area_in_field_ha: 1.0,
          stream_segments_count: 0,
          total_stream_length_m: 0,
          outlets_count: 1,
          external_inflow_ha: 0,
          mfd_mass_balance_error: 0,
          aviso_zona: avisoViejo,
        },
        depressions: [],
        outlets: [],
        drainage_network: { type: 'FeatureCollection', features: [] },
        contours: { type: 'FeatureCollection', interval_m: 2, features: [] },
        warnings: [avisoViejo],
        limitations: [],
      } as HydrologyOut

      const { container: panelContainer } = render(
        <HydrologyPanel hasTerrain={true} hydrology={hydroLegado} busy={false} onRun={vi.fn()} />,
      )
      expect(panelContainer).toHaveTextContent('Precisión menor que en llanura (ver detalle en la API)')
      expect(panelContainer.textContent).not.toContain('Zona sin validar')
      expect(panelContainer.textContent).not.toContain('0,98')
    })

    it('un lote de llanura no muestra el cartel de sierra', () => {
      const hydroLlanura = {
        field_id: 'field-1',
        processing_version: '1.0.0',
        processed_at: '2026-12-08T10:00:00Z',
        parameters: {},
        summary: {
          depressions_count: 1,
          depressions_in_field_count: 1,
          depressions_filled_count: 0,
          total_depression_area_in_field_ha: 1.2,
          total_depression_volume_in_field_m3: 450,
          max_depression_depth_in_field_m: 0.9,
          max_mfd_area_in_field_ha: 2.5,
          max_d8_area_in_field_ha: 2.1,
          stream_segments_count: 0,
          total_stream_length_m: 0,
          outlets_count: 1,
          external_inflow_ha: 0,
          mfd_mass_balance_error: 0,
          aviso_zona: null,
          depression_threshold_d003: { zona: 'llanura_medanosa' },
        },
        depressions: [],
        outlets: [],
        drainage_network: { type: 'FeatureCollection', features: [] },
        contours: { type: 'FeatureCollection', interval_m: 1, features: [] },
        warnings: [],
        limitations: [],
      } as HydrologyOut

      const { container } = render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          hydrology={hydroLlanura}
          toolkit={mockToolkit}
          terrain={mockTerrain}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )
      expect(container.querySelector('.sierra-precision-banner')).toBeNull()
      expect(container.textContent).not.toContain('Precisión menor que en llanura')
      expect(container.textContent).not.toContain('Zona sin validar')

      const { container: panelContainer } = render(
        <HydrologyPanel hasTerrain={true} hydrology={hydroLlanura} busy={false} onRun={vi.fn()} />,
      )
      expect(panelContainer.textContent).not.toContain('Precisión menor que en llanura')
    })

    it('muestra el texto de la API en el aviso de sierra sin números fijos en frontend (#157)', () => {
      const avisoApi = 'Aviso desde API (calibración vigente)'
      const terrainApi: TerrainOut = {
        ...mockTerrain,
        quality: {
          ...mockTerrain.quality,
          warnings: [{ code: 'zona_sierra_menor_precision', level: 'advertencia', message: avisoApi }],
        },
      }
      const { container } = render(
        <ResultStep
          stormMm={80}
          run={mockRun}
          runsList={[mockRun]}
          toolkit={mockToolkit}
          terrain={terrainApi}
          activeOverlay="waterlogging"
          onSelectOverlay={vi.fn()}
          onReplayRain={vi.fn()}
          onChangeLot={vi.fn()}
          busy={false}
        />,
      )
      const banner = container.querySelector('.sierra-precision-banner')
      expect(banner).not.toBeNull()
      expect(banner).toHaveTextContent(avisoApi)
      expect(container.textContent).not.toContain('2,09')
      expect(container.textContent).not.toContain('1.080')
    })
  })
})
