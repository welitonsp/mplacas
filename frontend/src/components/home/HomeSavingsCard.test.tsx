import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { HomeSavingsCard } from './HomeSavingsCard'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'

const indicators = {
  estimated_savings_brl: '264.00',
  savings_unavailable_reason: null,
  bill_without_solar_brl: '334.22',
  total_amount_brl: '70.22',
} as unknown as ExecutiveIndicators

describe('HomeSavingsCard', () => {
  it('rotula o valor da fatura como "Valor da fatura" (o sistema não sabe se foi paga)', () => {
    render(
      <MemoryRouter>
        <HomeSavingsCard indicators={indicators} referenceMonth="2026-11" financialReturn={null} partial={false} />
      </MemoryRouter>,
    )

    expect(screen.getByText('Valor da fatura').nextElementSibling?.textContent).toMatch(/70,22/)
    expect(screen.queryByText(/você pagou/i)).not.toBeInTheDocument()
    expect(screen.getByText('Estimado')).toBeInTheDocument()
  })

  it('marca o retorno como estimativa quando a economia vem de cálculo antigo ou piso (F-02)', () => {
    const financialReturn = {
      plant_id: 'plant-1',
      investment_amount_brl: '11200.00',
      investment_recorded_on: null,
      commissioned_on: '2025-09-01',
      accumulated_savings_brl: '3000.00',
      average_monthly_savings_brl: '250.00',
      cycles_counted: 12,
      cycles_expected: 12,
      roi_percent: '26.8',
      net_gain_percent: '-73.2',
      investment_recovered: false,
      payback_projection_months: 45,
      unavailable_reason: null,
      payback_unavailable_reason: null,
      calculation_versions: ['0.4.0'],
      includes_pre_correction_cycles: true,
      pre_injection_fix: false,
      bill_tariff_floor: true,
    }
    const { rerender } = render(
      <MemoryRouter>
        <HomeSavingsCard indicators={indicators} referenceMonth="2026-11" financialReturn={financialReturn} partial={false} />
      </MemoryRouter>,
    )
    expect(screen.getByText(/Estimativa preliminar: veja os avisos na aba Dinheiro/)).toBeInTheDocument()

    rerender(
      <MemoryRouter>
        <HomeSavingsCard
          indicators={indicators}
          referenceMonth="2026-11"
          financialReturn={{ ...financialReturn, includes_pre_correction_cycles: false, bill_tariff_floor: false }}
          partial={false}
        />
      </MemoryRouter>,
    )
    expect(screen.queryByText(/Estimativa preliminar/)).toBeNull()
  })
})

