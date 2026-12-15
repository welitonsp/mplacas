// Parser do contrato de `GET /maintenance/events` (ADR-107) — diário de
// manutenção da usina (limpezas, visitas técnicas) com o resultado de cada
// uma: o aproveitamento do sol nas duas semanas antes contra a semana depois.
//
// Nenhum cálculo acontece aqui: `status`, `change_percent` e `complete_on` já
// vêm prontos do backend (`maintenance/effect.py`). O parser só valida forma
// e as frases só formatam o que veio.

import { formatFullDate, formatNumber, formatShortDate, toNumber } from '../format'

export type MaintenanceKind = 'CLEANING' | 'TECHNICIAN_VISIT' | 'OTHER'

const MAINTENANCE_KINDS: ReadonlySet<string> = new Set(['CLEANING', 'TECHNICIAN_VISIT', 'OTHER'])

export type MaintenanceEffectStatus =
  | 'WAITING'
  | 'NOT_ENOUGH_DATA'
  | 'IMPROVED'
  | 'WORSENED'
  | 'WITHIN_NORMAL'

const EFFECT_STATUSES: ReadonlySet<string> = new Set([
  'WAITING',
  'NOT_ENOUGH_DATA',
  'IMPROVED',
  'WORSENED',
  'WITHIN_NORMAL',
])

export interface MaintenanceEffect {
  status: MaintenanceEffectStatus
  before_days_used: number
  after_days_used: number
  before_yield: string | null
  after_yield: string | null
  // Variação em % do aproveitamento do sol, já arredondada a 0,1 no backend.
  change_percent: string | null
  // Dia em que a semana depois termina (e o resultado sai).
  complete_on: string | null
}

export interface MaintenanceEvent {
  id: string
  // `YYYY-MM-DD`, dia em que o serviço foi feito.
  occurred_on: string
  kind: MaintenanceKind
  note: string | null
  source: string
  effect: MaintenanceEffect
}

export interface MaintenanceEventsResponse {
  plant_id: string
  before_days: number
  after_days: number
  // Até quanto o tempo sozinho costuma mudar o aproveitamento (ex.: "15").
  normal_variation_percent: string
  events: MaintenanceEvent[]
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function invalid(key: string): never {
  throw new Error(`Resposta inválida da API: ${key}`)
}

function requireString(source: Record<string, unknown>, key: string): string {
  const value = source[key]
  if (typeof value !== 'string' || value.trim() === '') invalid(key)
  return value
}

function nullableString(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  if (typeof value === 'string') return value
  invalid(key)
}

function requireCount(source: Record<string, unknown>, key: string): number {
  const value = source[key]
  if (typeof value === 'number' && Number.isInteger(value) && value >= 0) return value
  invalid(key)
}

function requireEnum<T extends string>(
  source: Record<string, unknown>,
  key: string,
  allowed: ReadonlySet<string>,
): T {
  const value = source[key]
  if (typeof value !== 'string' || !allowed.has(value)) invalid(key)
  return value as T
}

function parseEffect(value: unknown): MaintenanceEffect {
  if (!isRecord(value)) invalid('events[].effect')
  return {
    status: requireEnum<MaintenanceEffectStatus>(value, 'status', EFFECT_STATUSES),
    before_days_used: requireCount(value, 'before_days_used'),
    after_days_used: requireCount(value, 'after_days_used'),
    before_yield: nullableString(value, 'before_yield'),
    after_yield: nullableString(value, 'after_yield'),
    change_percent: nullableString(value, 'change_percent'),
    complete_on: nullableString(value, 'complete_on'),
  }
}

function parseEvent(value: unknown): MaintenanceEvent {
  if (!isRecord(value)) invalid('events[]')
  return {
    id: requireString(value, 'id'),
    occurred_on: requireString(value, 'occurred_on'),
    kind: requireEnum<MaintenanceKind>(value, 'kind', MAINTENANCE_KINDS),
    note: nullableString(value, 'note'),
    source: requireString(value, 'source'),
    effect: parseEffect(value.effect),
  }
}

export function parseMaintenanceEvents(payload: unknown): MaintenanceEventsResponse {
  if (!isRecord(payload)) throw new Error('Resposta inválida da API.')
  const events = payload.events
  if (!Array.isArray(events)) invalid('events')
  return {
    plant_id: requireString(payload, 'plant_id'),
    before_days: requireCount(payload, 'before_days'),
    after_days: requireCount(payload, 'after_days'),
    normal_variation_percent: requireString(payload, 'normal_variation_percent'),
    events: events.map(parseEvent),
  }
}

export const MAINTENANCE_KIND_LABEL: Record<MaintenanceKind, string> = {
  CLEANING: 'Limpeza',
  TECHNICIAN_VISIT: 'Visita técnica',
  OTHER: 'Manutenção',
}

// "Limpeza de 01/12/2026 (lavou com água)" — mesmo texto do Telegram.
export function maintenanceHeading(event: MaintenanceEvent): string {
  const base = `${MAINTENANCE_KIND_LABEL[event.kind]} de ${formatFullDate(event.occurred_on)}`
  return event.note ? `${base} (${event.note})` : base
}

// Mesmas frases de `maintenance/messages.py::effect_sentence`, para o painel e
// o Telegram dizerem a mesma coisa sobre a mesma manutenção.
export function maintenanceEffectSentence(effect: MaintenanceEffect, normalVariationPercent: string): string {
  if (effect.status === 'WAITING') {
    const when = effect.complete_on ? ` depois de ${formatShortDate(effect.complete_on)}` : ''
    return `O resultado sai${when}: aí eu comparo a semana depois com as duas semanas antes, já descontando o sol de cada dia.`
  }
  const change = toNumber(effect.change_percent)
  if (change == null) return 'Faltaram dias com leitura completa para medir o efeito.'
  const size = `${formatNumber(Math.abs(change), 0)}%`
  if (effect.status === 'IMPROVED') {
    return `Na semana depois, a usina aproveitou o sol ${size} melhor que nas duas semanas antes.`
  }
  if (effect.status === 'WORSENED') {
    return `Na semana depois, a usina aproveitou o sol ${size} pior que nas duas semanas antes. Vale conferir se algo ficou desligado ou fora do lugar.`
  }
  if (effect.status === 'NOT_ENOUGH_DATA') return 'Faltaram dias com leitura completa para medir o efeito.'
  const direction = change === 0 ? 'ficou igual' : change > 0 ? `subiu ${size}` : `caiu ${size}`
  return `Na semana depois, o aproveitamento do sol ${direction}. O tempo sozinho costuma mudar até ${normalVariationPercent}%, então não dá para dizer que a manutenção mudou a produção.`
}
