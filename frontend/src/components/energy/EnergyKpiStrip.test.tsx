import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { EnergyKpiStrip, type EnergyCycle } from './EnergyKpiStrip'
import type { CycleQuality, ExecutiveIndicators } from '../../lib/dashboard/contracts'
import type { GenerationSummary } from '../../lib/dashboard/home'

const summary: GenerationSummary = {
  days: 7,
  measuredDays: 7,
  totalKwh: 98.4,
  averageKwh: 14.06,
  comparedDays: 7,
  percentOfExpected: 101.4,
  belowExpectedDays: 0,
}

const fullQuality = { missing_days: 0, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 } as unknown as CycleQuality

function cycle(overrides: Partial<Record<keyof ExecutiveIndicators, string | null>> = {}, quality = fullQuality): EnergyCycle {
  return {
    indicators: {
      self_sufficiency_rate_percent: '41.5',
      estimated_total_consumption_kwh: '390',
      injected_kwh: '235',
      cycle_production_kwh: '400',
      ...overrides,
    } as unknown as ExecutiveIndicators,
    quality,
    cycleLabel: 'set/2026',
  }
}

function tile(label: RegExp) {
  return screen.getByText(label).closest('li') as HTMLElement
}

describe('EnergyKpiStrip', () => {
  it('mostra os quatro indicadores com o selo de origem de cada um', () => {
    render(<EnergyKpiStrip generation={{ state: 'ready', data: summary }} periodDays={7} cycle={{ state: 'ready', data: cycle() }} />)

    expect(screen.getAllByRole('listitem')).toHaveLength(4)
    expect(within(tile(/Geração em 7 dias/)).getByText('Medido')).toBeInTheDocument()
    expect(within(tile(/Consumo coberto pelo sol em set\/2026/)).getByText('42%')).toBeInTheDocument()
    expect(within(tile(/Consumo coberto pelo sol/)).getByText('Estimado')).toBeInTheDocument()
    expect(within(tile(/Enviada à rede em set\/2026/)).getByText('Medido na fatura')).toBeInTheDocument()
    expect(within(tile(/Enviada à rede/)).getByText('Das 400 kWh geradas no ciclo')).toBeInTheDocument()
  })

  it('avisa quando o ciclo tem dias de produção faltando', () => {
    const partial = { ...fullQuality, missing_days: 2 } as unknown as CycleQuality
    render(
      <EnergyKpiStrip generation={{ state: 'ready', data: summary }} periodDays={7} cycle={{ state: 'ready', data: cycle({}, partial) }} />,
    )
    expect(screen.getByText('Das 400 kWh geradas no ciclo (dias faltando)')).toBeInTheDocument()
  })

  it('sem fatura confirmada, os indicadores do ciclo dizem por quê em vez de mostrar zero', () => {
    render(
      <EnergyKpiStrip
        generation={{ state: 'ready', data: summary }}
        periodDays={30}
        cycle={{ state: 'unavailable', text: 'Aparece depois da primeira fatura' }}
      />,
    )
    expect(screen.getAllByText('Aparece depois da primeira fatura')).toHaveLength(2)
    expect(screen.getByText(/Geração em 30 dias/)).toBeInTheDocument()
  })

  it('valor ausente no ciclo vira frase explícita', () => {
    render(
      <EnergyKpiStrip
        generation={{ state: 'loading' }}
        periodDays={7}
        cycle={{ state: 'ready', data: cycle({ injected_kwh: null, self_sufficiency_rate_percent: null }) }}
      />,
    )
    expect(screen.getByText('Ainda não informada na fatura')).toBeInTheDocument()
    expect(screen.getByText('Ainda não calculado')).toBeInTheDocument()
  })
})
