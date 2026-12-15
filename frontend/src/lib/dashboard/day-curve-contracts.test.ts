import { describe, expect, it } from 'vitest'
import { minuteOfDay, parseDayCurve } from './day-curve-contracts'
import { dayCurvePayload } from '../../test/dashboardFixtures'

describe('parseDayCurve', () => {
  it('aceita a resposta da API e mantém os pontos como vieram', () => {
    const curve = parseDayCurve(dayCurvePayload)
    expect(curve.date).toBe('2026-12-14')
    expect(curve.devices.map((d) => d.serial_number)).toEqual(['NEP-A1', 'NEP-B2'])
    expect(curve.devices[0].points[0]).toEqual(['05:30', 0])
    expect(curve.total.peak_w).toBe(2900)
    expect(curve.devices[0].coverage_percent).toBe('101')
    expect(curve.missing_devices).toEqual([])
  })

  it('aceita usina ainda sem curva e lacunas na soma', () => {
    const empty = { plant_id: 'p', date: null, available_dates: [], devices: [], total: { peak_w: null, peak_at: null, points: [] } }
    expect(parseDayCurve(empty).date).toBeNull()
    const gap = { ...empty, date: '2026-12-14', available_dates: ['2026-12-14'], total: { peak_w: 5, peak_at: '10:00', points: [['10:00', 5], ['10:05', null]] } }
    expect(parseDayCurve(gap).total.points[1]).toEqual(['10:05', null])
  })

  it.each([
    ['data fora do formato', { date: '14/12/2026' }],
    ['horário inválido', { total: { peak_w: 1, peak_at: '25:00', points: [] } }],
    ['potência negativa', { total: { peak_w: -1, peak_at: null, points: [] } }],
    ['inversor sem número de série', { devices: [{ ...dayCurvePayload.devices[0], serial_number: '' }] }],
    ['energia não numérica', { devices: [{ ...dayCurvePayload.devices[0], energy_kwh: 'muito' }] }],
    ['cobertura não numérica', { devices: [{ ...dayCurvePayload.devices[0], coverage_percent: 'x' }] }],
    ['inversor faltante sem nome', { missing_devices: [3] }],
  ])('recusa %s', (_name, patch) => {
    expect(() => parseDayCurve({ ...dayCurvePayload, ...patch })).toThrow(/Resposta inválida/)
  })

  it('converte o rótulo do horário em minuto do dia', () => {
    expect(minuteOfDay('05:30')).toBe(330)
    expect(minuteOfDay('18:45')).toBe(1125)
  })
})
