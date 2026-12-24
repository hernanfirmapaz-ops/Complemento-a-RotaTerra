import { useState, useEffect } from 'react'
import type {
  AgronomicToolkitOut,
  HydrologyOut,
  MonteCarloOut,
  RunoffRunOut,
  ScenarioComparisonOut,
  TerrainOut,
} from '../../types/api'
import type { AgronomistOverlayMode } from '../TerrainDiorama3D'
import { Metric } from '../ui/Metric'
import { OptionList, type OptionListItem } from '../ui/OptionList'
import { Details } from '../ui/Details'
import { Button } from '../ui/Button'
import { SourceNote } from '../ui/SourceNote'
import { Icon } from '../ui/Icon'
import { formatAmcLabel } from '../../utils/formatters'
import { REM_ATTRIBUTION } from '../../constants/attributions'

interface ResultStepProps {
  stormMm: number
  run: RunoffRunOut | null
  runsList?: RunoffRunOut[]
  hydrology?: HydrologyOut | null
  toolkit: AgronomicToolkitOut | null
  terrain: TerrainOut | null
  field?: { area_ha?: number } | null
  activeOverlay: AgronomistOverlayMode
  onSelectOverlay: (overlay: AgronomistOverlayMode) => void
  onReplayRain: () => void
  onChangeLot: () => void
  onCompareRuns?: (runAId: string, runBId: string) => Promise<ScenarioComparisonOut | null>
  onActivateRun?: (runId: string) => void
  onSimulatePresets?: () => Promise<void>
  monteCarlo?: MonteCarloOut | null
  onRunMonteCarlo?: () => void
  mcLoading?: boolean
  busy: boolean
  className?: string
}

export function ResultStep({
  stormMm,
  run,
  runsList = [],
  hydrology = null,
  toolkit,
  terrain,
  field: _field,
  activeOverlay,
  onSelectOverlay,
  onReplayRain,
  onChangeLot,
  onCompareRuns,
  onActivateRun,
  onSimulatePresets,
  monteCarlo = null,
  onRunMonteCarlo,
  mcLoading = false,
  busy,
  className = '',
}: ResultStepProps) {
  const [showMcProbMap, setShowMcProbMap] = useState(false)
  const [showConfidenceDetails, setShowConfidenceDetails] = useState(false)
  const [showCompare, setShowCompare] = useState(false)
  const [compareA, setCompareA] = useState<string>('')
  const [compareB, setCompareB] = useState<string>('')
  const [comparison, setComparison] = useState<ScenarioComparisonOut | null>(null)
  const [comparing, setComparing] = useState(false)

  // Indicador de confianza (SDD-003 §3; sin dato -> "sin evaluar", nunca "Medio")
  const confidence = run?.confidence
  const confLevel = confidence?.level ?? 'sin_evaluar'
  const confScore = confidence?.score !== null && confidence?.score !== undefined ? Math.round(confidence.score * 100) : null

  // Cálculo de métricas
  const runoffCoeff = run?.cn_result?.runoff_coefficient ?? null
  const runoffPct = runoffCoeff !== null ? Math.round(runoffCoeff * 100) : null

  // Estimación de porcentaje y hectáreas anegadas calculadas por la API (Issue #85)
  const pondedPct = run?.ponded_area_pct ?? null
  const floodedHa =
    run?.hydrodynamic_2d_summary?.ponded_area_in_field_ha ?? null
  const totalFieldHa = run?.field_area_ha ?? null

  const pondedCaption =
    floodedHa !== null && totalFieldHa !== null
      ? `${floodedHa.toFixed(1).replace('.', ',')} ha de ${Math.round(totalFieldHa)} ha`
      : floodedHa !== null
        ? `${floodedHa.toFixed(1).replace('.', ',')} ha`
        : 'Sin simulación 2D'

  const waterloggingMeta =
    pondedPct !== null && floodedHa !== null && totalFieldHa !== null
      ? `${pondedPct.toFixed(1).replace('.', ',')} % · ${floodedHa.toFixed(1).replace('.', ',')} ha`
      : floodedHa !== null
        ? `${floodedHa.toFixed(1).replace('.', ',')} ha`
        : 'Sin dato'

  // Pérdida de suelo USLE estimada en t/ha
  const soilLossAvg = toolkit?.erosion_usle?.mean_soil_loss_t_ha ?? null

  const extInflowM3 = run?.spatial_summary?.external_runoff_inflow_m3 ?? 0
  const fieldGeneratedM3 = run?.spatial_summary?.field_runoff_generated_m3 ?? 0

  const runoffCaption = extInflowM3 > 0
    ? `${Math.round(fieldGeneratedM3).toLocaleString('es-AR')} m³ lote + ${Math.round(extInflowM3).toLocaleString('es-AR')} m³ cuenca vecina`
    : run ? `${Math.round(fieldGeneratedM3).toLocaleString('es-AR')} m³ agua` : 'Sin simulación'

  // Separación Spec 036: Depresión del terreno (topográfico) vs. Bajo anegable (hidrológico)
  const depTerrenoHa =
    run?.depresion_terreno_ha ??
    hydrology?.summary?.depresion_terreno_ha ??
    hydrology?.summary?.total_depression_area_in_field_ha ??
    null
  const depTerrenoM3 =
    run?.depresion_terreno_m3 ??
    hydrology?.summary?.depresion_terreno_m3 ??
    hydrology?.summary?.total_depression_volume_in_field_m3 ??
    null
  const depProfMaxM =
    run?.depresion_profundidad_max_m ??
    hydrology?.summary?.depresion_profundidad_max_m ??
    hydrology?.summary?.max_depression_depth_in_field_m ??
    null
  const bajosAnegablesHa =
    run?.bajos_anegables_ha ??
    hydrology?.summary?.bajos_anegables_ha ??
    floodedHa ??
    null
  const bajosRangoMinHa = hydrology?.summary?.bajos_anegables_rango_min_ha ?? null
  const bajosRangoMaxHa = hydrology?.summary?.bajos_anegables_rango_max_ha ?? null
  const probAneg = (run?.probabilidad_anegamiento ??
    hydrology?.summary?.probabilidad_anegamiento ??
    null) as {
    prob_min?: number
    prob_max?: number
    prob_puntual?: number | null
    clase?: string
    es_banda?: boolean
    senales_faltantes?: string[]
    nota?: string
    senales?: {
      F_napa?: { valor_texto?: string }
    }
  } | null

  // Opciones de capas en el visor 3D
  const layerOptions: OptionListItem[] = [
    {
      id: 'waterlogging',
      title: 'Dónde se encharca',
      subtitle: 'Lámina de agua acumulada en bajos y microrelieves',
      meta: waterloggingMeta,
      icon: 'droplet',
      selected: activeOverlay === 'waterlogging',
    },
    {
      id: 'satellite_water',
      title: 'Por dónde escurre',
      subtitle: 'Líneas y cañadones de concentración de flujo',
      meta: runoffPct !== null ? `${runoffPct}% escurre` : 'Sin dato',
      icon: 'compass',
      selected: activeOverlay === 'satellite_water',
    },
    {
      id: 'erosion',
      title: 'Pérdida de suelo y cárcavas',
      subtitle: 'Riesgo de erosión hídrica superficial (USLE)',
      meta: soilLossAvg !== null ? `${soilLossAvg.toFixed(1)} t/ha` : 'Sin dato',
      icon: 'alert-circle',
      selected: activeOverlay === 'erosion',
    },
    {
      id: 'environments',
      title: 'Ambientes y relieve natural',
      subtitle: 'Lomas altas, medias lomas y bajos de drenaje',
      icon: 'layers',
      selected: activeOverlay === 'environments',
    },
  ]

  // Configuración de comparación entre dos corridas
  const availableRuns = runsList.length > 0 ? runsList : (run ? [run] : [])
  const effCompareA = compareA || run?.id || availableRuns[0]?.id || ''
  const effCompareB = compareB || (availableRuns.find((r) => r.id !== effCompareA)?.id ?? availableRuns[1]?.id ?? '')

  useEffect(() => {
    if (showCompare && effCompareA && effCompareB && effCompareA !== effCompareB && onCompareRuns) {
      let active = true
      setComparing(true)
      onCompareRuns(effCompareA, effCompareB)
        .then((res) => {
          if (active) setComparison(res)
        })
        .finally(() => {
          if (active) setComparing(false)
        })
      return () => {
        active = false
      }
    } else {
      setComparison(null)
    }
  }, [showCompare, effCompareA, effCompareB, onCompareRuns])

  return (
    <div className={`result-step ${className}`}>
      {/* Encabezado con Indicador de Confianza (SDD-003 §3) */}
      <div className="result-header-with-confidence">
        <div className="step-header">
          <h2 className="step-heading">Qué pasó con {stormMm} mm</h2>
          <p className="step-subtext">
            Resultados de escurrimiento superficial, retención en bajos y balance hídrico para tu lote.
          </p>
        </div>

        <div className="confidence-chip-container">
          <button
            type="button"
            className={`confidence-chip confidence-chip-${confLevel}`}
            onClick={() => setShowConfidenceDetails(!showConfidenceDetails)}
            aria-expanded={showConfidenceDetails}
          >
            <span className="confidence-chip-dot" />
            <span className="confidence-chip-text">
              Indicador de confianza:{' '}
              {confLevel === 'alto'
                ? 'Alto'
                : confLevel === 'medio'
                  ? 'Medio'
                  : confLevel === 'bajo'
                    ? 'Bajo'
                    : 'Sin evaluar'}{' '}
              · DEM {terrain?.source?.nominal_resolution_m ?? 30} m
            </span>
            <Icon name={showConfidenceDetails ? 'chevron-up' : 'chevron-down'} size={14} />
          </button>

          {showConfidenceDetails && (
            <div className="confidence-panel">
              <div className="confidence-panel-header">
                Fundamento técnico del cálculo ({confScore !== null ? `${confScore}%` : 'Sin evaluar'}):
              </div>
              <ul className="confidence-reasons-list">
                {(confidence?.reasons ?? ['Sin corrida o datos suficientes para evaluar confianza.']).map((reason, idx) => (
                  <li key={idx}>{reason}</li>
                ))}
              </ul>
              <div className="confidence-notes-row">
                <div><strong>Relieve:</strong> {confidence?.relief_note ?? 'Sin evaluar'}</div>
                <div><strong>Suelo:</strong> {confidence?.soil_note ?? 'Sin evaluar'}</div>
                <div><strong>Lluvia:</strong> {confidence?.rain_note ?? 'Sin evaluar'}</div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Aviso prominente de cuenca truncada (Spec 032 §2.1 / Issue #114) */}
      {(terrain?.quality?.warnings?.some((w) => w.code === 'cuenca_truncada') ||
        confidence?.reasons?.some((r) => r.toLowerCase().includes('truncada'))) && (
        <div
          className="alert alert-advertencia cuenca-truncada-banner"
          style={{
            margin: '10px 0 14px 0',
            padding: '10px 14px',
            borderRadius: '8px',
            background: 'rgba(217, 119, 6, 0.12)',
            border: '1px solid var(--amber, #d97706)',
            color: 'var(--ink, #1f2937)',
            fontSize: '13px',
            lineHeight: 1.4,
          }}
        >
          <strong>⚠️ Aviso:</strong> Cuenca de aporte externa truncada a 10 km: el caudal y volumen calculados representan un piso mínimo.
        </div>
      )}

      {/* Aviso de zona Sierra detectado por código o aviso_zona no nulo (D-012) */}
      {(Boolean(hydrology?.summary?.aviso_zona) ||
        (hydrology?.summary?.depression_threshold_d003 as { zona?: string } | null)?.zona ===
          'sierra' ||
        Boolean(
          terrain?.quality?.warnings?.some(
            (w) =>
              w.code === 'zona_sierra_menor_precision' ||
              w.code === 'zona_sierra_sin_validar',
          ),
        )) && (
        <div
          className="alert alert-advertencia sierra-precision-banner"
          style={{
            margin: '10px 0 14px 0',
            padding: '10px 14px',
            borderRadius: '8px',
            background: 'rgba(217, 119, 6, 0.12)',
            border: '1px solid var(--amber, #d97706)',
            color: 'var(--ink, #1f2937)',
            fontSize: '13px',
            lineHeight: 1.4,
          }}
        >
          <strong>⚠️ Aviso:</strong> Precisión menor que en llanura (NMAD 0,98 m, D-012)
        </div>
      )}

      {/* 3 Métricas destacadas */}
      <div className="result-metrics-grid">
        <Metric
          value={
            pondedPct !== null
              ? pondedPct.toFixed(1).replace('.', ',')
              : 'Sin dato'
          }
          unit={pondedPct !== null ? '%' : undefined}
          label="Superficie anegable"
          caption={pondedCaption}
        />

        <Metric
          value={runoffPct !== null ? runoffPct : 'Sin dato'}
          unit={runoffPct !== null ? '%' : undefined}
          label="Escurre fuera del lote"
          caption={runoffCaption}
        />

        <Metric
          value={soilLossAvg !== null ? soilLossAvg.toFixed(1) : 'Sin dato'}
          unit={soilLossAvg !== null ? 't/ha' : undefined}
          label="Pérdida de suelo"
          caption={soilLossAvg !== null ? 'Erosión estimada por USLE' : 'Sin estimación de erosión USLE'}
        />
      </div>

      {/* Separación Depresión del terreno vs. Bajo anegable (Spec 036) */}
      {(depTerrenoHa !== null || probAneg !== null) && (
        <div
          className="depresion-vs-anegable-card"
          style={{
            margin: '10px 0 14px 0',
            padding: '10px 12px',
            borderRadius: '8px',
            border: '1px solid var(--border, #e2e8f0)',
            background: 'var(--surface-subtle, #f8fafc)',
            fontSize: '12.5px',
            lineHeight: 1.45,
          }}
        >
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
            <div>
              <div style={{ fontWeight: 600, color: 'var(--ink, #0f172a)' }}>
                Depresión del terreno (topográfico)
              </div>
              <div>
                {depTerrenoHa !== null
                  ? `${depTerrenoHa.toFixed(2).replace('.', ',')} ha · ${Math.round(depTerrenoM3 ?? 0).toLocaleString('es-AR')} m³`
                  : 'Sin dato'}
                {depProfMaxM !== null ? ` · máx. ${depProfMaxM.toFixed(2).replace('.', ',')} m` : ''}
              </div>
            </div>
            <div>
              <div style={{ fontWeight: 600, color: 'var(--ink, #0f172a)' }}>
                Bajo anegable (hidrológico)
              </div>
              <div>
                {bajosAnegablesHa !== null
                  ? `${bajosAnegablesHa.toFixed(2).replace('.', ',')} ha`
                  : bajosRangoMinHa !== null && bajosRangoMaxHa !== null
                    ? `${bajosRangoMinHa.toFixed(2).replace('.', ',')}–${bajosRangoMaxHa.toFixed(2).replace('.', ',')} ha (banda)`
                    : 'Sin confirmación completa'}
              </div>
            </div>
          </div>
          <div
            className="depresion-vs-anegable-nota"
            style={{ marginTop: '6px', color: 'var(--ink-2, #475569)', fontSize: '11.5px' }}
          >
            La <strong>depresión del terreno</strong> mide solo los pozos cerrados del relieve, donde
            el agua no tiene salida. El <strong>bajo anegable</strong> mide dónde se junta agua con esta
            lluvia, aunque después drene. Por eso pueden diferir
            {depTerrenoHa !== null && depTerrenoHa === 0 ? ': este lote no tiene pozos cerrados a esta resolución.' : '.'}
          </div>
          {probAneg && (
            <div style={{ marginTop: '8px', paddingTop: '6px', borderTop: '1px solid var(--border, #e2e8f0)' }}>
              <strong>Probabilidad de anegamiento:</strong>{' '}
              <span>
                {probAneg.clase ?? 'banda'}
                {probAneg.prob_min !== undefined && probAneg.prob_max !== undefined
                  ? probAneg.es_banda
                    ? ` (${Math.round(probAneg.prob_min * 100)}–${Math.round(probAneg.prob_max * 100)} %)`
                    : ` (${Math.round(probAneg.prob_min * 100)} %)`
                  : ''}
              </span>
              {probAneg.senales?.F_napa?.valor_texto && (
                <span> · Napa: {probAneg.senales.F_napa.valor_texto}</span>
              )}
              {probAneg.nota && (
                <div style={{ color: '#475569', marginTop: '2px' }}>{probAneg.nota}</div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Incertidumbre Monte Carlo (P10–P90, mapa de probabilidad opcional y explicación, #101) */}
      {(monteCarlo || onRunMonteCarlo) && (
        <div
          className="monte-carlo-card"
          style={{
            margin: '10px 0 14px 0',
            padding: '10px 12px',
            borderRadius: '8px',
            border: '1px solid var(--border, #e2e8f0)',
            background: 'var(--surface-subtle, #f8fafc)',
            fontSize: '12.5px',
            lineHeight: 1.45,
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <strong>Incertidumbre del relieve y CN (Monte Carlo)</strong>
            {onRunMonteCarlo && (
              <Button
                variant="secondary"
                onClick={onRunMonteCarlo}
                disabled={mcLoading || monteCarlo?.status === 'running'}
              >
                {mcLoading || monteCarlo?.status === 'running'
                  ? 'Calculando en segundo plano…'
                  : monteCarlo?.status === 'ok'
                    ? 'Recalcular P10–P90'
                    : 'Calcular rango P10–P90'}
              </Button>
            )}
          </div>

          {monteCarlo?.status === 'ok' && (
            <div style={{ marginTop: '8px' }}>
              {monteCarlo.depresion_terreno_ha && (
                <div>
                  <strong>Área de bajos:</strong>{' '}
                  {monteCarlo.depresion_terreno_ha.p50.toFixed(2).replace('.', ',')} ha{' '}
                  <span className="mc-band-range">
                    (P10–P90: {monteCarlo.depresion_terreno_ha.p10.toFixed(2).replace('.', ',')}–
                    {monteCarlo.depresion_terreno_ha.p90.toFixed(2).replace('.', ',')} ha)
                  </span>
                </div>
              )}
              {monteCarlo.depresion_terreno_m3 && (
                <div>
                  <strong>Volumen retenido:</strong>{' '}
                  {Math.round(monteCarlo.depresion_terreno_m3.p50).toLocaleString('es-AR')} m³{' '}
                  <span className="mc-band-range">
                    (P10–P90: {Math.round(monteCarlo.depresion_terreno_m3.p10).toLocaleString('es-AR')}–
                    {Math.round(monteCarlo.depresion_terreno_m3.p90).toLocaleString('es-AR')} m³)
                  </span>
                </div>
              )}
              {monteCarlo.escorrentia_q_mm && (
                <div>
                  <strong>Escorrentía (CN D-008):</strong>{' '}
                  {monteCarlo.escorrentia_q_mm.p50.toFixed(1).replace('.', ',')} mm{' '}
                  <span className="mc-band-range">
                    (P10–P90: {monteCarlo.escorrentia_q_mm.p10.toFixed(1).replace('.', ',')}–
                    {monteCarlo.escorrentia_q_mm.p90.toFixed(1).replace('.', ',')} mm)
                  </span>
                </div>
              )}

              {Array.isArray(monteCarlo.probabilidad_retencion_pct) &&
                monteCarlo.probabilidad_retencion_pct.length > 0 && (
                  <div style={{ marginTop: '6px' }}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={showMcProbMap}
                        onChange={() => setShowMcProbMap((v) => !v)}
                      />
                      <span>Mapa de probabilidad opcional (0–100 %)</span>
                    </label>
                    {showMcProbMap && (
                      <div
                        className="mc-prob-map-summary"
                        style={{
                          marginTop: '6px',
                          padding: '6px 8px',
                          borderRadius: '6px',
                          background: 'rgba(15, 23, 42, 0.05)',
                          fontSize: '12px',
                        }}
                      >
                        Grilla {monteCarlo.rows}×{monteCarlo.cols} · celdas con probabilidad ≥ 50 %:{' '}
                        {monteCarlo.probabilidad_retencion_pct.filter((v) => v !== null && v >= 50).length} ·
                        máxima observada:{' '}
                        {Math.max(
                          0,
                          ...monteCarlo.probabilidad_retencion_pct.filter(
                            (v): v is number => v !== null,
                          ),
                        ).toFixed(0)}{' '}
                        %
                      </div>
                    )}
                  </div>
                )}

              <p className="mc-explanation-text" style={{ margin: '6px 0 0 0', color: '#475569', fontSize: '12px' }}>
                {monteCarlo.explicacion ??
                  'Las bandas P10–P90 resumen la propagación de la incertidumbre vertical del relieve (D-012) y del rango CN AMC I–III (D-008): el 80 % de los escenarios plausibles caen en ese rango.'}
              </p>
            </div>
          )}
        </div>
      )}

      {/* Selector de capas visuales */}
      <div className="result-layers-section">
        <label className="field-label-text">Explorar en el visor 3D:</label>
        <OptionList
          items={layerOptions}
          onSelect={(item) => onSelectOverlay(item.id as AgronomistOverlayMode)}
        />
      </div>

      {/* Comparador de escenarios lado a lado (SDD-003 §4) */}
      <div className="result-compare-section">
        <Button
          variant="secondary"
          onClick={() => setShowCompare(!showCompare)}
          icon="sliders"
          fullWidth
        >
          {showCompare ? 'Ocultar comparador de escenarios' : 'Comparar con otro manejo o lluvia'}
        </Button>

        {showCompare && (
          <div className="scenario-compare-panel">
            <div className="compare-selectors-grid">
              <div className="compare-select-field">
                <label className="compare-field-label">Escenario Base (A):</label>
                <select
                  className="ui-select"
                  value={effCompareA}
                  onChange={(e) => setCompareA(e.target.value)}
                  disabled={busy || comparing}
                >
                  {availableRuns.map((r) => (
                    <option key={`a-${r.id}`} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="compare-select-field">
                <label className="compare-field-label">Comparar con (B):</label>
                <select
                  className="ui-select"
                  value={effCompareB}
                  onChange={(e) => setCompareB(e.target.value)}
                  disabled={busy || comparing}
                >
                  {availableRuns.map((r) => (
                    <option key={`b-${r.id}`} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {comparing && (
              <div style={{ fontSize: 12, color: 'var(--ink-2)', textAlign: 'center', padding: '6px 0' }}>
                Calculando diferencias hidrológicas...
              </div>
            )}

            {comparison && !comparing && (
              <>
                <div className="compare-deltas-grid">
                  <div className="compare-delta-card">
                    <span className="delta-label">Δ Superficie anegable</span>
                    {comparison.delta_ponded_area_ha !== null && comparison.delta_ponded_area_ha !== undefined ? (
                      <span className={`delta-val ${comparison.delta_ponded_area_ha < 0 ? 'is-negative' : comparison.delta_ponded_area_ha > 0 ? 'is-positive' : ''}`}>
                        {comparison.delta_ponded_area_ha > 0 ? `+${comparison.delta_ponded_area_ha}` : comparison.delta_ponded_area_ha} ha
                      </span>
                    ) : (
                      <>
                        <span className="delta-val is-muted">Sin dato</span>
                        <span className="delta-subval">Sin simulación 2D</span>
                      </>
                    )}
                  </div>

                  <div className="compare-delta-card">
                    <span className="delta-label">Δ Escurrimiento fuera</span>
                    {comparison.delta_runoff_pct !== null && comparison.delta_runoff_pct !== undefined ? (
                      <>
                        <span className={`delta-val ${comparison.delta_runoff_pct < 0 ? 'is-negative' : comparison.delta_runoff_pct > 0 ? 'is-positive' : ''}`}>
                          {comparison.delta_runoff_pct > 0 ? `+${comparison.delta_runoff_pct}` : comparison.delta_runoff_pct} %
                        </span>
                        {comparison.delta_runoff_volume_m3 !== undefined && (
                          <span className="delta-subval">
                            {(comparison.delta_runoff_volume_m3 ?? 0) > 0 ? `+${Math.round(comparison.delta_runoff_volume_m3).toLocaleString('es-AR')}` : Math.round(comparison.delta_runoff_volume_m3).toLocaleString('es-AR')} m³
                          </span>
                        )}
                      </>
                    ) : (
                      <>
                        <span className={`delta-val ${(comparison.delta_runoff_volume_m3 ?? 0) < 0 ? 'is-negative' : (comparison.delta_runoff_volume_m3 ?? 0) > 0 ? 'is-positive' : ''}`}>
                          {(comparison.delta_runoff_volume_m3 ?? 0) > 0
                            ? `+${Math.round(comparison.delta_runoff_volume_m3 ?? 0).toLocaleString('es-AR')} m³`
                            : `${Math.round(comparison.delta_runoff_volume_m3 ?? 0).toLocaleString('es-AR')} m³`}
                        </span>
                        <span className="delta-subval">base 0 mm</span>
                      </>
                    )}
                  </div>

                  <div className="compare-delta-card">
                    <span className="delta-label">Δ Pérdida de suelo</span>
                    {comparison.delta_soil_loss_t_ha !== null && comparison.delta_soil_loss_t_ha !== undefined ? (
                      <span className={`delta-val ${comparison.delta_soil_loss_t_ha < 0 ? 'is-negative' : comparison.delta_soil_loss_t_ha > 0 ? 'is-positive' : ''}`}>
                        {comparison.delta_soil_loss_t_ha > 0 ? `+${comparison.delta_soil_loss_t_ha}` : comparison.delta_soil_loss_t_ha} t/ha
                      </span>
                    ) : (
                      <>
                        <span className="delta-val is-muted">Sin dato</span>
                        <span className="delta-subval">Sin datos USLE</span>
                      </>
                    )}
                  </div>
                </div>

                {comparison.summary_text && (
                  <div className="compare-summary-box">
                    {comparison.summary_text}
                  </div>
                )}

                {comparison.notes && comparison.notes.length > 0 && (
                  <div className="compare-notes-list" style={{ fontSize: 11, color: 'var(--ink-2)', marginTop: 6, lineHeight: 1.4 }}>
                    {comparison.notes.map((note, idx) => (
                      <div key={idx} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ opacity: 0.7 }}>•</span>
                        <span>{note}</span>
                      </div>
                    ))}
                  </div>
                )}

                {onActivateRun && (
                  effCompareB && effCompareB !== run?.id ? (
                    <Button
                      variant="text"
                      size="sm"
                      onClick={() => onActivateRun(effCompareB)}
                      disabled={busy}
                    >
                      Ver escenario B en el visor 3D →
                    </Button>
                  ) : effCompareA && effCompareA !== run?.id ? (
                    <Button
                      variant="text"
                      size="sm"
                      onClick={() => onActivateRun(effCompareA)}
                      disabled={busy}
                    >
                      Ver escenario A en el visor 3D →
                    </Button>
                  ) : null
                )}
              </>
            )}

            {effCompareA === effCompareB && (
              <div style={{ fontSize: 11.5, color: 'var(--ink-3)', textAlign: 'center' }}>
                Elegí dos escenarios diferentes para ver las diferencias numéricas.
              </div>
            )}

            {onSimulatePresets && (
              <div className="compare-presets-cta">
                <Button
                  variant="secondary"
                  size="sm"
                  fullWidth
                  onClick={onSimulatePresets}
                  disabled={busy || comparing}
                >
                  Generar escenarios estándar (30, 80 y 130 mm)
                </Button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Detalles técnicos plegables con caudales y láminas */}
      <div className="result-details-accordion">
        <Details
          summary="Ver detalles técnicos del cálculo"
          subsummary="CN, Manning, caudales y láminas"
        >
          <div className="result-tech-table">
            <div className="tech-row">
              <span>Curva Número (CN):</span>
              <strong>{run?.cn_result?.cn_effective ?? 'Sin dato'}</strong>
            </div>
            <div className="tech-row">
              <span>Lámina de escorrentía directa Q:</span>
              <strong>{run?.cn_result?.runoff_q_mm !== undefined && run?.cn_result?.runoff_q_mm !== null ? `${run.cn_result.runoff_q_mm.toFixed(1)} mm` : 'Sin dato'}</strong>
            </div>
            {run?.cn_result?.runoff_range && (
              <div className="tech-row">
                <span>Rango de escurrimiento (AMC I–III, λ 0,20 / 0,05):</span>
                <strong>
                  {`${run.cn_result.runoff_range.q_min_mm.toFixed(1)} – ${run.cn_result.runoff_range.q_max_mm.toFixed(1)} mm`}
                </strong>
              </div>
            )}
            <div className="tech-row">
              <span>Caudal pico estimado:</span>
              <strong>
                {run?.spatial_summary?.caudal_pico_m3_s !== undefined &&
                run?.spatial_summary?.caudal_pico_m3_s !== null
                  ? `${run.spatial_summary.caudal_pico_m3_s.toFixed(2)} m³/s`
                  : run?.spatial_summary?.peak_discharge_m3_s !== undefined &&
                      run?.spatial_summary?.peak_discharge_m3_s !== null
                    ? `${run.spatial_summary.peak_discharge_m3_s.toFixed(2)} m³/s`
                    : (run?.spatial_summary?.caudal_pico_estado ?? 'descartado: requiere hidrograma (#75)')}
              </strong>
            </div>
            {extInflowM3 > 0 && (
              <div className="tech-row">
                <span>Aporte cuenca externa (buffer):</span>
                <strong>{Math.round(extInflowM3).toLocaleString('es-AR')} m³</strong>
              </div>
            )}
            <div className="tech-row">
              <span>Humedad Antecedente (AMC):</span>
              <strong>{formatAmcLabel(run?.cn_result?.antecedent_moisture)}</strong>
            </div>
            <div className="tech-row">
              <span>Resolución DEM:</span>
              <strong>{terrain?.source?.nominal_resolution_m ?? 30} m ({terrain?.source?.source_id === 'copernicus_glo30' ? 'Copernicus GLO-30' : 'Relieve local'})</strong>
            </div>
            <div className="tech-row">
              <span>Enrutamiento:</span>
              <strong>Freeman MFD (exponente 1.1)</strong>
            </div>
          </div>
        </Details>

        <Details
          summary="Fuentes y límites de los datos"
          subsummary="Transparencia"
        >
          <div className="result-sources-content">
            <SourceNote
              source="Copernicus GLO-30"
              details="Resolución 30 m · Precisión vertical ±2 m"
              disclaimer="Agencia Espacial Europea (ESA)"
            />
            <SourceNote
              source="NASA POWER"
              details="Cuadrícula ~55 km · Precipitaciones diarias históricas"
            />
            <SourceNote
              source="Servicio Meteorológico Nacional (SMN)"
              details="Referencia geográfica de estación provincial"
            />
            {(run?.rem_attribution ||
              run?.rainfall_source_type === 'REM_SAN_LUIS' ||
              (run?.rainfall_event_name ?? '').includes('REM') ||
              toolkit?.water_balance_monthly?.et0_temperature_source ||
              (toolkit?.water_balance_monthly?.source ?? '').includes('REM')) && (
              <SourceNote
                source="REM San Luis"
                details={run?.rem_attribution || REM_ATTRIBUTION}
              />
            )}
            <SourceNote
              isNotice
              source=""
              disclaimer="Aviso legal: los resultados son modelos matemáticos para soporte a la toma de decisiones y no constituyen garantía hidrológica ante eventos extraordinarios."
            />
          </div>
        </Details>
      </div>

      {(run?.rem_attribution ||
        run?.rainfall_source_type === 'REM_SAN_LUIS' ||
        (run?.rainfall_event_name ?? '').includes('REM') ||
        toolkit?.water_balance_monthly?.et0_temperature_source ||
        (toolkit?.water_balance_monthly?.source ?? '').includes('REM')) && (
        <div style={{ fontSize: '0.75rem', color: '#475569', marginTop: '0.4rem' }}>
          {run?.rem_attribution || REM_ATTRIBUTION}
        </div>
      )}

      {/* Acciones para continuar o cambiar */}
      <div className="result-footer-actions">
        <Button
          variant="primary"
          onClick={onReplayRain}
          disabled={busy}
          fullWidth
        >
          Probar otra lluvia
        </Button>
        <Button
          variant="text"
          onClick={onChangeLot}
          disabled={busy}
        >
          ← Cambiar de lote
        </Button>
      </div>
    </div>
  )
}
