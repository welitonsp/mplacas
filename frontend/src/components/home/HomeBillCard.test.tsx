import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { HomeBillCard } from './HomeBillCard'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'

const indicators = {
  estimated_savings_brl: '264.00',
  savings_unavailable_reason: null,
  bill_without_solar_brl: '334.22',
  total_amount_brl: '70.22',
} as unknown as ExecutiveIndicators

function renderCard(overrides: Partial<Record<keyof ExecutiveIndicators, unknown>> = {}, partial = false) {
  return render(
    <MemoryRouter>
      <HomeBillCard indicators={{ ...indicators, ...overrides } as ExecutiveIndicators} referenceMonth="2026-11" partial={partial} />
    </MemoryRouter>,
  )
}

describe('HomeBillCard', () => {
  it('rotula o valor da fatura como "Valor da fatura" (o sistema não sabe se foi paga)', () => {
    renderCard()

    expect(screen.getByRole('heading', { level: 2, name: 'Sua conta de luz em nov/26' })).toBeInTheDocument()
    expect(screen.getByText('Valor da fatura').nextElementSibling?.textContent).toMatch(/70,22/)
    expect(screen.getByText('Sem a usina').nextElementSibling?.textContent).toMatch(/334,22/)
    expect(screen.queryByText(/você pagou/i)).not.toBeInTheDocument()
    expect(screen.getByText('Estimado')).toBeInTheDocument()
    expect(screen.getByText('R$ 264,00')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Ver meu dinheiro/ })).toHaveAttribute('href', '/dashboard/dinheiro')
  })

  it('ciclo parcial diz isso no selo', () => {
    renderCard({}, true)
    expect(screen.getByText('Estimado · ciclo parcial')).toBeInTheDocument()
  })

  it('sem economia calculada: explica, sem número inventado', () => {
    renderCard({ estimated_savings_brl: null })
    expect(screen.getByText('Economia ainda não disponível para este ciclo.')).toBeInTheDocument()
    expect(screen.queryByText(/Diferença de/)).not.toBeInTheDocument()
  })
})
