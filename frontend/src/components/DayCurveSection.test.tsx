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
    expect(devices[0].textContent).toBe('NEP-A1 (BDM-2000): pico de 1,5 kW às 12:05, 10,5 kWh, gerando das 05:30 às 18:45.')
    expect(screen.getByRole('img', { name: 'Potência da usina ao longo de 14/12/2026' })).toBeInTheDocument()
  })

  it('avisa a curva com buracos e o inversor sem curva no dia', () => {
    const partial = { ...curve.devices[0], coverage_percent: '69', day_energy_kwh: '15.2' }
    renderSection({ curve: { ...curve, devices: [partial], missing_devices: ['NEP-B2'] } })
    expect(screen.getByTestId('day-curve-device')).toHaveTextContent(
      'A curva soma 69% dos 15,2 kWh registrados no dia, então tem trechos sem leitura.',
    )
    expect(screen.getByTestId('day-curve-missing')).toHaveTextContent(
      'Sem curva de NEP-B2 neste dia, então a linha da usina soma só o outro inversor.',
    )
  })

  it('intervalo de mais de 30 min sem leitura interrompe o traço do inversor', () => {
    const points: [string, number][] = [['10:00', 500], ['10:05', 600], ['11:30', 700], ['11:35', 800]]
    const gappy = { ...curve.devices[0], points }
    renderSection({ curve: { ...curve, devices: [gappy, curve.devices[1]] } })
    const d = screen.getAllByTestId('day-curve-device-line')[0].getAttribute('d') ?? ''
    expect(d.match(/M/g)).toHaveLength(2)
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
    renderSection({ curve: { ...curve, date: null, available_dates: [], devices: [], missing_devices: [], total: { peak_w: null, peak_at: null, points: [] } } })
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
