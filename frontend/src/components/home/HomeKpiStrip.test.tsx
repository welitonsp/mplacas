import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { HomeKpiStrip } from './HomeKpiStrip'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'
import type { GenerationSummary } from '../../lib/dashboard/home'

const indicators = {
  estimated_savings_brl: '264.00',
  savings_unavailable_reason: null,
  bill_without_solar_brl: '334.22',
  total_amount_brl: '70.22',
} as unknown as ExecutiveIndicators

const summary: GenerationSummary = {
  days: 30,
  measuredDays: 28,
  totalKwh: 400.4,
  averageKwh: 14.3,
  comparedDays: 28,
  percentOfExpected: 96.2,
  belowExpectedDays: 2,
}

const financialReturn = {
  plant_id: 'plant-1',
  investment_amount_brl: '11200.00',
  investment_recorded_on: null,
  commissioned_on: '2025-09-01',
  accumulated_savings_brl: '4260.00',
  average_monthly_savings_brl: '250.00',
  cycles_counted: 12,
  cycles_expected: 12,
  roi_percent: '38.0',
  net_gain_percent: '-62.0',
  investment_recovered: false,
  payback_projection_months: 45,
  unavailable_reason: null,
  payback_unavailable_reason: null,
  calculation_versions: ['0.4.0'],
  includes_pre_correction_cycles: false,
  pre_injection_fix: false,
  bill_tariff_floor: false,
} as unknown as FinancialReturnResponse

function tile(label: RegExp | string) {
  return screen.getAllByTestId('kpi-tile').find((element) => within(element).queryByText(label)) as HTMLElement
}

describe('HomeKpiStrip — faixa de indicadores do Início', () => {
  it('quatro indicadores prontos, cada um com o selo de qualidade do dado', () => {
    render(
      <HomeKpiStrip
        savings={{ state: 'ready', data: { indicators, cycleLabel: 'nov/26', partial: false } }}
        generation={{ state: 'ready', data: summary }}
        financialReturn={{ state: 'ready', data: financialReturn }}
      />,
    )

    expect(screen.getByRole('heading', { level: 2, name: 'Resumo da usina' })).toBeInTheDocument()
    expect(screen.getAllByTestId('kpi-tile')).toHaveLength(4)

    const savings = tile('Economia em nov/26')
    expect(within(savings).getByText('R$ 264,00')).toBeInTheDocument()
    expect(within(savings).getByText('Estimado')).toBeInTheDocument()
    expect(within(savings).getByText('Sem a usina seriam R$ 334,22')).toBeInTheDocument()

    const generation = tile('Geração em 30 dias')
    expect(within(generation).getByText('400')).toBeInTheDocument()
    expect(within(generation).getByText('Medido')).toBeInTheDocument()
    expect(within(generation).getByText('Média de 14,3 kWh por dia · 2 dias sem leitura')).toBeInTheDocument()

    const expected = tile('Comparado ao esperado')
    expect(within(expected).getByText('96%')).toBeInTheDocument()
    expect(within(expected).getByText('Dentro do esperado')).toBeInTheDocument()
    expect(within(expected).getByText('Nos 28 dias com previsão · 2 dias abaixo')).toBeInTheDocument()

    const recovered = tile('Investimento recuperado')
    expect(within(recovered).getByText('38%')).toBeInTheDocument()
    expect(within(recovered).getByText('R$ 4.260,00 de R$ 11.200,00 investidos')).toBeInTheDocument()
  })

  it('carregando: esqueleto com aria-busy, sem número', () => {
    render(
      <HomeKpiStrip savings={{ state: 'loading' }} generation={{ state: 'loading' }} financialReturn={{ state: 'loading' }} />,
    )
    for (const element of screen.getAllByTestId('kpi-tile')) {
      expect(element).toHaveAttribute('aria-busy', 'true')
      expect(within(element).getByText('Carregando')).toBeInTheDocument()
    }
  })

  it('indisponível diz por quê — nunca 0', () => {
    render(
      <HomeKpiStrip
        savings={{ state: 'unavailable', text: 'Aparece depois da primeira fatura' }}
        generation={{ state: 'ready', data: { ...summary, percentOfExpected: null, comparedDays: 0 } }}
        financialReturn={{ state: 'ready', data: { ...financialReturn, unavailable_reason: 'INVESTMENT_NOT_REGISTERED' } as FinancialReturnResponse }}
      />,
    )
    expect(screen.getByText('Aparece depois da primeira fatura')).toBeInTheDocument()
    expect(within(tile('Comparado ao esperado')).getByText('Ainda sem previsão')).toBeInTheDocument()
    expect(within(tile('Investimento recuperado')).getByText(/cadastre o valor investido/)).toBeInTheDocument()
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
  })

  it('retorno estimado em base antiga ou piso de tarifa: selo "Preliminar" e aviso (F-02)', () => {
    render(
      <HomeKpiStrip
        savings={{ state: 'loading' }}
        generation={{ state: 'loading' }}
        financialReturn={{ state: 'ready', data: { ...financialReturn, includes_pre_correction_cycles: true, bill_tariff_floor: true } }}
      />,
    )
    const recovered = tile('Investimento recuperado')
    expect(within(recovered).getByText('Preliminar')).toBeInTheDocument()
    expect(within(recovered).getByText('Estimativa preliminar: veja os avisos em Dinheiro.')).toBeInTheDocument()
  })

  it('investimento já recuperado: selo com o lucro', () => {
    render(
      <HomeKpiStrip
        savings={{ state: 'loading' }}
        generation={{ state: 'loading' }}
        financialReturn={{
          state: 'ready',
          data: { ...financialReturn, roi_percent: '137.8', net_gain_percent: '37.8', investment_recovered: true },
        }}
      />,
    )
    const recovered = tile('Investimento recuperado')
    expect(within(recovered).getByText('138%')).toBeInTheDocument()
    expect(within(recovered).getByText('Lucro de 38%')).toBeInTheDocument()
  })
})
