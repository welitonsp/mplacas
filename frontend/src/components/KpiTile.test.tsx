import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiTile } from './KpiTile'

describe('KpiTile', () => {
  it('a "linha de energia" do topo é só decoração: escondida do leitor de tela, sem texto', () => {
    render(<KpiTile label="Economia em set/26" state="ready" value="R$ 312,45" />)

    const line = screen.getByTestId('kpi-energy-line')
    expect(line).toHaveAttribute('aria-hidden', 'true')
    expect(line).toBeEmptyDOMElement()
    expect(line.getAttribute('style')).toMatch(/var\(--color-energy-solar\).*var\(--color-brand-primary\)/)
  })

  it('os três estados continuam explícitos: carregando, indisponível e pronto', () => {
    const { rerender } = render(<KpiTile label="Créditos" state="loading" />)
    expect(screen.getByTestId('kpi-tile')).toHaveAttribute('aria-busy', 'true')

    rerender(<KpiTile label="Créditos" state="unavailable" unavailableText="Ainda não lido da fatura" />)
    expect(screen.getByText('Ainda não lido da fatura')).toBeInTheDocument()

    rerender(<KpiTile label="Créditos" state="ready" value="1.104" unit="kWh" chip={{ text: 'Medido na fatura', tone: 'neutral' }} />)
    expect(screen.getByText('1.104')).toBeInTheDocument()
    expect(screen.getByText('Medido na fatura')).toBeInTheDocument()
  })
})
