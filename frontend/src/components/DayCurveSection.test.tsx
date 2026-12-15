import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { DayCurveSection, formatPower } from './DayCurveSection'
import { parseDayCurve } from '../lib/dashboard/day-curve-contracts'
import { dayCurvePayload } from '../test/dashboardFixtures'

const curve = parseDayCurve(dayCurvePayload)

function renderSection(overrides: Partial<Parameters<typeof DayCurveSection>[0]> = {}) {
  const props = { curve, loading: false, error: null, onRetry: vi.fn(), onSelectDate: vi.fn(), ...overrides }
  render(<DayCurveSection {...props} />)
  return props
}

describe('DayCurveSection', () => {
  it('mostra o pico da usina, uma linha por inversor e a soma', () => {
    renderSection()
    expect(screen.getByTestId('day-curve-summary')).toHaveTextContent('Pico da usina: 2,9 kW às 12:05.')
    expect(screen.getByTestId('day-curve-total-line')).toBeInTheDocument()
    expect(screen.getAllByTestId('day-curve-device-line')).toHaveLength(2)
    const devices = screen.getAllByTestId('day-curve-device')
    expect(devices[0]).toHaveTextContent('NEP-A1 (BDM-2000): pico de 1,5 kW às 12:05, 10,5 kWh, gerando das 05:30 às 18:45.')
    expect(screen.getByRole('img', { name: 'Potência da usina ao longo de 14/12/2026' })).toBeInTheDocument()
  })

  it('com um inversor só, desenha só a linha da usina', () => {
    renderSection({ curve: { ...curve, devices: [curve.devices[0]] } })
    expect(screen.queryAllByTestId('day-curve-device-line')).toHaveLength(0)
    expect(screen.queryByText('Usina inteira')).not.toBeInTheDocument()
  })

  it('o seletor lista os dias com curva e avisa a troca', () => {
    const props = renderSection()
    const select = screen.getByLabelText('Dia')
    expect(Array.from((select as HTMLSelectElement).options).map((o) => o.textContent)).toEqual(['14/12/2026', '13/12/2026'])
    fireEvent.change(select, { target: { value: '2026-12-13' } })
    expect(props.onSelectDate).toHaveBeenCalledWith('2026-12-13')
  })

  it('usina sem nenhuma curva ainda explica quando aparece', () => {
    renderSection({ curve: { ...curve, date: null, available_dates: [], devices: [], total: { peak_w: null, peak_at: null, points: [] } } })
    expect(screen.getByText('A curva do dia aparece depois da próxima coleta das 6h07.')).toBeInTheDocument()
  })

  it('erro mostra a opção de tentar de novo', () => {
    const props = renderSection({ curve: null, error: 'Não foi possível ler a curva do dia.' })
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(props.onRetry).toHaveBeenCalled()
  })

  it('formata potência em W abaixo de 1 kW', () => {
    expect(formatPower(850)).toBe('850 W')
    expect(formatPower(2900)).toBe('2,9 kW')
    expect(formatPower(null)).toBe('—')
  })
})
