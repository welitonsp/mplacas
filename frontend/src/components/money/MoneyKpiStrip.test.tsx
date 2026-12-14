import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MoneyKpiStrip, type MoneyCycle } from './MoneyKpiStrip'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'

function cycle(overrides: Partial<Record<keyof ExecutiveIndicators, string | number | null>> = {}): MoneyCycle {
  return {
    indicators: {
      estimated_savings_brl: '312.45',
      total_amount_brl: '70.22',
      credit_balance_kwh: '1103.6',
      credit_balance_value_brl: '850.10',
      ...overrides,
    } as unknown as ExecutiveIndicators,
    cycleLabel: 'set/26',
  }
}

function financialReturn(overrides: Partial<FinancialReturnResponse> = {}): FinancialReturnResponse {
  return {
    roi_percent: '38.4',
    unavailable_reason: null,
    ...overrides,
  } as unknown as FinancialReturnResponse
}

function tile(label: string | RegExp) {
  return screen.getByText(label).closest('li') as HTMLElement
}

describe('MoneyKpiStrip', () => {
  it('mostra os quatro números de "quanto ganhei?" com o selo de origem de cada um', () => {
    render(<MoneyKpiStrip cycle={{ state: 'ready', data: cycle() }} financialReturn={{ state: 'ready', data: financialReturn() }} />)

    expect(screen.getAllByTestId('kpi-tile')).toHaveLength(4)
    const savings = tile('Economia em set/26')
    expect(within(savings).getByText(/R\$\s*312,45/)).toBeInTheDocument()
    expect(within(savings).getByText('Estimado')).toBeInTheDocument()

    const bill = tile('Fatura de set/26')
    expect(within(bill).getByText(/R\$\s*70,22/)).toBeInTheDocument()
    expect(within(bill).getByText('Medido na fatura')).toBeInTheDocument()
    expect(within(bill).getByText('Inclui a iluminação pública')).toBeInTheDocument()

    const roi = tile('Já voltou do investimento')
    expect(within(roi).getByText('38%')).toBeInTheDocument()
    expect(within(roi).getByText('Estimado')).toBeInTheDocument()

    const credits = tile('Créditos guardados')
    expect(within(credits).getByText('1.104')).toBeInTheDocument()
    expect(within(credits).getByText(/Valem cerca de R\$\s*850,10/)).toBeInTheDocument()
  })

  it('sem número, cada cartão diz por quê — nunca R$ 0,00 nem 0%', () => {
    render(
      <MoneyKpiStrip
        cycle={{ state: 'ready', data: cycle({ estimated_savings_brl: null, credit_balance_kwh: null }) }}
        financialReturn={{ state: 'ready', data: financialReturn({ roi_percent: null, unavailable_reason: 'INVESTMENT_NOT_REGISTERED' }) }}
      />,
    )

    expect(within(tile('Economia em set/26')).getByText('Ainda não calculada')).toBeInTheDocument()
    expect(within(tile('Já voltou do investimento')).getByText('Falta o valor investido, em Minha usina')).toBeInTheDocument()
    expect(within(tile('Créditos guardados')).getByText('Ainda não lido da fatura')).toBeInTheDocument()
    expect(screen.queryByText(/R\$\s*0,00/)).not.toBeInTheDocument()
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
  })

  it('carregando e falha de leitura: esqueleto acessível e frase do motivo', () => {
    render(
      <MoneyKpiStrip
        cycle={{ state: 'loading' }}
        financialReturn={{ state: 'unavailable', text: 'Não carregou agora' }}
      />,
    )

    const tiles = screen.getAllByTestId('kpi-tile')
    expect(tiles.filter((t) => t.getAttribute('aria-busy') === 'true')).toHaveLength(3)
    expect(within(tile('Já voltou do investimento')).getByText('Não carregou agora')).toBeInTheDocument()
  })
})
