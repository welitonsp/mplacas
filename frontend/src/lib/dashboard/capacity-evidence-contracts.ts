// DQ-003 — evidência temporal da potência AC comprovada de um inversor
// (`GET/POST /plants/{plant_id}/devices/{device_id}/capacity-evidence`, #364).
//
// `valid_until` é EXCLUSIVO no backend (o primeiro dia em que a evidência já não
// vale). A tela fala em "último dia de vigência" e converte nos dois sentidos
// aqui, num só lugar, para nunca errar um dia.

export interface CapacityEvidence {
  id: string
  deviceId: string
  validFrom: string // AAAA-MM-DD, primeiro dia
  lastDay: string // AAAA-MM-DD, último dia (inclusive)
  maxAcOutputKw: string
  evidenceRef: string
  timezone: string
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function fail(key: string): never {
  throw new Error(`Resposta inválida da API: ${key}`)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function text(source: Record<string, unknown>, key: string): string {
  const value = source[key]
  if (typeof value !== 'string' || value.trim() === '') fail(key)
  return value
}

function isoDate(source: Record<string, unknown>, key: string): string {
  const value = text(source, key)
  // `Date.parse` aceita 2026-02-30 (vira 02/03): exigir que a data volte igual.
  const parsed = new Date(`${value}T00:00:00Z`)
  if (!ISO_DATE.test(value) || Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) {
    fail(key)
  }
  return value
}

function positiveDecimal(source: Record<string, unknown>, key: string): string {
  const value = source[key]
  const raw = typeof value === 'number' ? String(value) : value
  if (typeof raw !== 'string' || !/^\d+(\.\d+)?$/.test(raw) || !(Number(raw) > 0)) fail(key)
  return raw
}

// Aritmética de calendário em UTC: só datas, sem fuso nem horário de verão.
export function shiftIsoDate(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

export function parseCapacityEvidence(payload: unknown): CapacityEvidence {
  if (!isRecord(payload)) fail('capacity_evidence')
  const validFrom = isoDate(payload, 'valid_from')
  const validUntil = isoDate(payload, 'valid_until')
  if (validUntil <= validFrom) fail('valid_until')
  return {
    id: text(payload, 'id'),
    deviceId: text(payload, 'device_id'),
    validFrom,
    lastDay: shiftIsoDate(validUntil, -1),
    maxAcOutputKw: positiveDecimal(payload, 'max_ac_output_kw'),
    evidenceRef: text(payload, 'evidence_ref'),
    timezone: text(payload, 'timezone'),
  }
}

export function parseCapacityEvidenceList(payload: unknown): CapacityEvidence[] {
  if (!Array.isArray(payload)) fail('capacity_evidence')
  return payload.map(parseCapacityEvidence).sort((a, b) => a.validFrom.localeCompare(b.validFrom))
}

// Primeira evidência existente que cruza [firstDay, lastDay] (ambos inclusive).
// O backend continua sendo a autoridade (409); isto só avisa antes de enviar.
export function overlappingEvidence(
  existing: readonly CapacityEvidence[],
  firstDay: string,
  lastDay: string,
): CapacityEvidence | null {
  return existing.find((item) => item.validFrom <= lastDay && item.lastDay >= firstDay) ?? null
}
