import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ResultStep } from '../ResultStep';

describe('ResultStep — Monte Carlo P10–P90 (#101)', () => {
  it('muestra valor central + rango P10–P90, mapa de probabilidad opcional y texto explicativo', () => {
    const onRunMonteCarlo = vi.fn();
    render(
      <ResultStep
        stormMm={80}
        run={null}
        toolkit={null}
        terrain={null}
        activeOverlay="waterlogging"
        onSelectOverlay={vi.fn()}
        onReplayRain={vi.fn()}
        onChangeLot={vi.fn()}
        onRunMonteCarlo={onRunMonteCarlo}
        monteCarlo={{
          status: 'ok',
          n_realizaciones: 50,
          rows: 2,
          cols: 2,
          depresion_terreno_ha: { p10: 1.2, p50: 1.8, p90: 2.5 },
          depresion_terreno_m3: { p10: 1200, p50: 1850, p90: 2600 },
          escorrentia_q_mm: { p10: 18.4, p50: 29.1, p90: 41.7 },
          probabilidad_retencion_pct: [10, 65, 80, 0],
          explicacion:
            'Las bandas P10–P90 reflejan la propagación de la incertidumbre vertical del relieve (NMAD D-012) y del rango CN (AMC I–III, D-008).',
        }}
        busy={false}
      />,
    );

    expect(screen.getByText(/P10–P90: 1,20–2,50 ha/)).toBeInTheDocument();
    expect(screen.getByText(/P10–P90: 18,4–41,7 mm/)).toBeInTheDocument();
    expect(screen.getByText(/propagación de la incertidumbre vertical/i)).toBeInTheDocument();

    const checkbox = screen.getByLabelText(/Mapa de probabilidad opcional/i);
    expect(screen.queryByText(/celdas con probabilidad ≥ 50 %/i)).not.toBeInTheDocument();
    fireEvent.click(checkbox);
    expect(screen.getByText(/celdas con probabilidad ≥ 50 %: 2/i)).toBeInTheDocument();
  });
});
