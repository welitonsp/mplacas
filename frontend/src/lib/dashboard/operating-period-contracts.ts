// INT-002 — datas de operação verificadas de cada inversor.
// `GET /plants/{id}/device-operating-periods` e `PATCH .../{device_id}`.
// `active_from` é o primeiro dia em operação (inclusivo); `retired_on` é o
// primeiro dia em que já não opera (EXCLUSIVO). A tela fala em "último dia em
// operação" e converte aqui, num só lugar. Arquivo próprio (e não junto da
// evidência DQ-003) para cada seção sob demanda levar só o seu contrato.

export interface OperatingPeriod {
  deviceId: string
  firstDay: string | null
  lastDay: string | null
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function fail(key: string): never {
  throw new Error(`Resposta inválida da API: ${key}`)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

// Aritmética de calendário em UTC: só datas, sem fuso nem horário de verão.
export function shiftDay(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function nullableIsoDate(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  // `Date.parse` aceita 2026-02-30: exigir que a data volte idêntica.
  if (typeof value !== 'string' || !ISO_DATE.test(value)) fail(key)
  const parsed = new Date(`${value}T00:00:00Z`)
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) fail(key)
  return value
}

export function parseOperatingPeriods(payload: unknown): OperatingPeriod[] {
  if (!Array.isArray(payload)) fail('device_operating_periods')
  return payload.map((raw: unknown) => {
    if (!isRecord(raw)) fail('device_operating_periods[]')
    const deviceId = raw.device_id
    if (typeof deviceId !== 'string' || deviceId.trim() === '') fail('device_id')
    const firstDay = nullableIsoDate(raw, 'active_from')
    const retiredOn = nullableIsoDate(raw, 'retired_on')
    if (retiredOn !== null && (firstDay === null || retiredOn <= firstDay)) fail('retired_on')
    return { deviceId, firstDay, lastDay: retiredOn === null ? null : shiftDay(retiredOn, -1) }
  })
}
