import type { AntecedentMoisture, DailyRainfallContextOut, RainfallLadderOut, SoilOut } from '../../types/api'
import { Button } from '../ui/Button'
import { Segmented } from '../ui/Segmented'
import { Details } from '../ui/Details'
import { SourceNote } from '../ui/SourceNote'
import { RainfallSlider } from './RainfallSlider'
import { REM_ATTRIBUTION } from '../../constants/attributions'

interface RainStepProps {
  stormMm: number
  onSelectMm: (mm: number) => void
  amc: AntecedentMoisture
  onChangeAmc: (amc: AntecedentMoisture) => void
  coverCode: string
  onChangeCoverCode: (cover: string) => void
  dailyRainContext: DailyRainfallContextOut | null
  selectedDate: string
  onChangeSelectedDate: (date: string) => void
  onSimulateDailyDate: (date: string) => void
  onSimulate: () => void
  onBack: () => void
  busy: boolean
  soilInfo?: SoilOut | null
  ladderData?: RainfallLadderOut | null
  loadingLadder?: boolean
  className?: string
}

export function RainStep({
  stormMm,
  onSelectMm,
  amc,
  onChangeAmc,
  coverCode,
  onChangeCoverCode,
  dailyRainContext,
  selectedDate,
  onChangeSelectedDate,
  onSimulateDailyDate,
  onSimulate,
  onBack,
  busy,
  soilInfo = null,
  ladderData = null,
  loadingLadder = false,
  className = '',
}: RainStepProps) {
  const rainOptions = [
    { value: '30', label: 'Conservador 30 mm', sublabel: 'Lluvia suave' },
    { value: '80', label: 'Medio 80 mm', sublabel: 'Lluvia moderada' },
    { value: '130', label: 'Crítico 130 mm', sublabel: 'Lluvia severa' },
  ]

  const idfData = ladderData?.return_periods_station?.idf ?? null
  const idfKeys = ['T2', 'T5', 'T10', 'T25', 'T50'] as const
  const activeIdfKey = idfData
    ? idfKeys.find((k) => {
        const q = idfData.quantiles_24h?.[k]
        return q && Math.abs(Math.round(q.mm) - Math.round(stormMm)) <= 1
      }) ?? null
    : null
  const activeIdfQuantile = activeIdfKey && idfData ? idfData.quantiles_24h?.[activeIdfKey] ?? null : null

  return (
    <div className={`rain-step ${className}`}>
      <div className="step-header">
        <h2 className="step-heading">¿Cuánto llueve?</h2>
        <p className="step-subtext">
          Deslizá la barra de 5 a 150 mm o elegí un acceso rápido para evaluar el escurrimiento y los bajos de retención del lote.
        </p>
      </div>

      {/* Barra de milímetros con escalera precalculada, marcas T2..T50 y curva ha vs mm */}
      <RainfallSlider
        value={stormMm}
        onChange={onSelectMm}
        ladderData={ladderData}
        loadingLadder={loadingLadder}
        disabled={busy}
      />

      <div className="rain-presets-block" style={{ marginTop: '0.5rem' }}>
        <label className="field-label-text" style={{ fontSize: '0.82rem', color: '#64748b' }}>
          Accesos directos recomendados:
        </label>
        <Segmented
          value={String(stormMm)}
          onChange={(val) => onSelectMm(Number(val))}
          options={rainOptions}
          disabled={busy}
        />
      </div>

      {idfData && (
        <div
          className="rain-idf-block"
          data-testid="idf-return-period-selector"
          style={{
            marginTop: '0.75rem',
            padding: '0.65rem 0.75rem',
            borderRadius: '0.5rem',
            border: '1px solid #e2e8f0',
            backgroundColor: '#f8fafc',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.45rem' }}>
            <span style={{ fontSize: '0.82rem', fontWeight: 600, color: '#1e293b' }}>
              Lluvia de diseño IDF (24 h) · {idfData.station_name} ({idfData.distance_km} km)
            </span>
            <span style={{ fontSize: '0.75rem', color: '#475569' }}>
              {idfData.n_local_years} años completos
            </span>
          </div>
          <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
            {idfKeys.map((tKey) => {
              const q = idfData.quantiles_24h?.[tKey]
              if (!q) return null
              const isSelected = activeIdfKey === tKey
              const roundedMm = Math.min(150, Math.max(5, Math.round(q.mm)))
              return (
                <button
                  key={tKey}
                  type="button"
                  disabled={busy}
                  onClick={() => onSelectMm(roundedMm)}
                  data-testid={`idf-btn-${tKey}`}
                  style={{
                    padding: '0.35rem 0.55rem',
                    fontSize: '0.78rem',
                    borderRadius: '0.375rem',
                    border: isSelected ? '1.5px solid #0284c7' : '1px solid #cbd5e1',
                    backgroundColor: isSelected ? '#e0f2fe' : '#ffffff',
                    color: '#0f172a',
                    cursor: busy ? 'not-allowed' : 'pointer',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.3rem',
                  }}
                >
                  <strong>{tKey}</strong>
                  <span>{q.mm.toFixed(1)} mm</span>
                  {q.extrapolado && (
                    <span
                      style={{
                        fontSize: '0.68rem',
                        padding: '0.05rem 0.3rem',
                        borderRadius: '0.25rem',
                        backgroundColor: '#fef3c7',
                        color: '#92400e',
                        fontWeight: 600,
                      }}
                    >
                      extrapolado
                    </span>
                  )}
                </button>
              )
            })}
          </div>
          {activeIdfQuantile && (
            <div style={{ marginTop: '0.45rem', fontSize: '0.76rem', color: '#334155' }}>
              <span>
                IC 95 %: {activeIdfQuantile.ic_95_mm[0].toFixed(1)}–{activeIdfQuantile.ic_95_mm[1].toFixed(1)} mm
                {' '}({activeIdfQuantile.intensidad_mm_h.toFixed(2)} mm/h)
              </span>
              {activeIdfQuantile.extrapolado && (
                <span style={{ marginLeft: '0.45rem', color: '#92400e', fontWeight: 600 }}>
                  · extrapolado (T &gt; 2·n={2 * idfData.n_local_years} años)
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {/* Más opciones técnicas plegadas */}
      <div className="rain-advanced-details">
        <Details
          summary="Más opciones (día real, suelo y manejo)"
          subsummary="Avanzado"
        >
          <div className="rain-advanced-content">
            {/* Día real de lluvia nacional */}
            {dailyRainContext && (
              <div className="rain-daily-box">
                <label className="field-sublabel">
                  Día real de lluvia satelital (NASA POWER ~55 km):
                </label>
                <div className="rain-daily-row">
                  <input
                    type="date"
                    className="ui-input-date"
                    value={selectedDate}
                    onChange={(e) => onChangeSelectedDate(e.target.value)}
                    disabled={busy}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => onSimulateDailyDate(selectedDate)}
                    disabled={busy || !selectedDate}
                  >
                    Simular fecha
                  </Button>
                </div>
                {dailyRainContext.nearest_smn_station && (
                  <span className="rain-smn-ref">
                    Referencia geográfica: Estación SMN {dailyRainContext.nearest_smn_station.name} ({dailyRainContext.nearest_smn_station.distance_km} km)
                  </span>
                )}
                {(dailyRainContext.rem_event_rainfall ||
                  dailyRainContext.nearest_rem_station ||
                  dailyRainContext.rem_attribution) && (
                  <span className="rain-smn-ref" style={{ display: 'block', marginTop: '0.2rem' }}>
                    {dailyRainContext.rem_attribution || REM_ATTRIBUTION}
                  </span>
                )}
              </div>
            )}

            {/* Estado previo del suelo */}
            <div className="rain-field-group">
              <label className="field-sublabel">
                Humedad antecedente en el perfil (AMC):
              </label>
              <select
                className="ui-select"
                value={amc}
                onChange={(e) => onChangeAmc(e.target.value as AntecedentMoisture)}
                disabled={busy}
              >
                <option value="dry">Seco (AMC I) — Suelo sediento, infiltra más</option>
                <option value="medium">Normal (AMC II) — Humedad media de campaña</option>
                <option value="wet">Húmedo (AMC III) — Suelo saturado por lluvias previas</option>
              </select>
            </div>

            {/* Cobertura / Manejo agrícola */}
            <div className="rain-field-group">
              <label className="field-sublabel">
                Manejo del cultivo y rastrojo:
              </label>
              <select
                className="ui-select"
                value={coverCode}
                onChange={(e) => onChangeCoverCode(e.target.value)}
                disabled={busy}
              >
                <option value="soja_maiz_sd_buena">
                  Siembra Directa continua (&gt;30% rastrojo) · Recomendado
                </option>
                <option value="soja_maiz_convencional">
                  Convencional con labranza / baja cobertura
                </option>
                <option value="cultivo_cobertura_vicia_centeno">
                  Cultivo de cobertura denso (Vicia / Centeno)
                </option>
                <option value="pastura_pradera_buena">
                  Pastura consociada perenne
                </option>
                <option value="barbecho_suelo_desnudo">
                  Barbecho limpio / suelo desnudo (alto riesgo)
                </option>
              </select>
            </div>
          </div>
        </Details>
      </div>

      {/* CTA principal */}
      <div className="rain-cta-stack">
        <Button
          variant="primary"
          onClick={onSimulate}
          loading={busy}
          fullWidth
        >
          Simular lluvia de {stormMm} mm
        </Button>
        <Button
          variant="text"
          onClick={onBack}
          disabled={busy}
        >
          ← Cambiar de lote
        </Button>
      </div>

      <div className="step-footer-note">
        <SourceNote
          source={
            soilInfo?.soil_group
              ? `Suelo ${soilInfo.texture_class?.toLowerCase() ?? ''} · grupo ${soilInfo.soil_group}`
              : 'Suelo sin confirmar · grupo B por omisión'
          }
          details={soilInfo?.soil_group ? soilInfo.source_label : 'No se pudo consultar una fuente de suelos'}
        />
        <SourceNote
          source="Curva Número (USDA-NRCS) y flujo MFD"
          details="Escenario hipotético de precipitación acumulada, no un evento medido"
        />
        {(ladderData?.return_periods_station ||
          dailyRainContext?.rem_event_rainfall ||
          dailyRainContext?.nearest_rem_station ||
          dailyRainContext?.rem_attribution) && (
          <SourceNote
            source="REM San Luis"
            details={REM_ATTRIBUTION}
          />
        )}
      </div>
    </div>
  )
}
