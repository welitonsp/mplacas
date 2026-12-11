// Parser de `GET /energy/backtest/latest` (INT-014, ADR-103; ver
// `intelligence/backtest_router.py`). Números chegam como string (`Decimal`) e
// ficam como string: o frontend só apresenta, nunca calcula erro nem métrica.

export type BacktestNature = 'RETROSPECTIVE_SIMULATION' | 'MODEL_RECONCILIATION' | 'UNAVAILABLE'
export type BacktestTendency = 'OVERESTIMATES' | 'UNDERESTIMATES' | 'BALANCED' | 'INSUFFICIENT_DATA'
export type BacktestSeriesKey =
  | 'production_kwh'
  | 'injected_kwh'
  | 'consumption_kwh'
  | 'savings_brl'
  | 'bill_amount_brl'

export interface BacktestPeriod {
  referenceMonth: string
  predicted: string | null
  actual: string | null
  error: string | null
  errorPercent: string | null
  included: boolean
  exclusionReason: string | null
  evaluatedDays: number | null
  cycleDays: number | null
  referenceCount: number | null
}

export interface BacktestMetrics {
  validPeriods: number
  mae: string | null
  rmse: string | null
  mapePercent: string | null
  mapeZeroActualExcluded: number
  wapePercent: string | null
  bias: string | null
  biasPercent: string | null
  tendency: BacktestTendency
}

export interface BacktestSeries {
  key: BacktestSeriesKey
  unit: 'kWh' | 'BRL'
  nature: BacktestNature
  actualNature: 'MEASURED' | 'ESTIMATED' | null
  unavailableReason: string | null
  periods: BacktestPeriod[]
  metrics: BacktestMetrics | null
}

export interface BacktestResponse {
  modelVersion: string
  cyclesEvaluated: number
  series: BacktestSeries[]
}

type Rec = Record<string, unknown>

const KEYS: readonly BacktestSeriesKey[] = [
  'production_kwh',
  'injected_kwh',
  'consumption_kwh',
  'savings_brl',
  'bill_amount_brl',
]
const NATURES: readonly BacktestNature[] = ['RETROSPECTIVE_SIMULATION', 'MODEL_RECONCILIATION', 'UNAVAILABLE']
const TENDENCIES: readonly BacktestTendency[] = [
  'OVERESTIMATES',
  'UNDERESTIMATES',
  'BALANCED',
  'INSUFFICIENT_DATA',
]

function isRecord(value: unknown): value is Rec {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
function fail(key: string): never {
  throw new Error(`Resposta inválida da API: ${key}`)
}
function text(source: Rec, key: string): string | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  if (typeof value !== 'string') fail(key)
  return value
}
function integer(source: Rec, key: string): number | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  if (typeof value !== 'number' || !Number.isInteger(value)) fail(key)
  return value
}
function oneOf<T extends string>(source: Rec, key: string, allowed: readonly T[]): T {
  const value = source[key]
  if (typeof value !== 'string' || !(allowed as readonly string[]).includes(value)) fail(key)
  return value as T
}

function parsePeriod(value: unknown): BacktestPeriod {
  if (!isRecord(value)) fail('periods')
  const month = text(value, 'reference_month')
  if (month === null) fail('reference_month')
  if (typeof value.included !== 'boolean') fail('included')
  return {
    referenceMonth: month,
    predicted: text(value, 'predicted'),
    actual: text(value, 'actual'),
    error: text(value, 'error'),
    errorPercent: text(value, 'error_percent'),
    included: value.included,
    exclusionReason: text(value, 'exclusion_reason'),
    evaluatedDays: integer(value, 'evaluated_days'),
    cycleDays: integer(value, 'cycle_days'),
    referenceCount: integer(value, 'reference_count'),
  }
}

function parseMetrics(value: unknown): BacktestMetrics | null {
  if (value === null || value === undefined) return null
  if (!isRecord(value)) fail('metrics')
  return {
    validPeriods: integer(value, 'valid_periods') ?? fail('valid_periods'),
    mae: text(value, 'mae'),
    rmse: text(value, 'rmse'),
    mapePercent: text(value, 'mape_percent'),
    mapeZeroActualExcluded: integer(value, 'mape_zero_actual_excluded') ?? 0,
    wapePercent: text(value, 'wape_percent'),
    bias: text(value, 'bias'),
    biasPercent: text(value, 'bias_percent'),
    tendency: oneOf(value, 'tendency', TENDENCIES),
  }
}

function parseSeries(value: unknown): BacktestSeries {
  if (!isRecord(value)) fail('series')
  const unit = value.unit
  if (unit !== 'kWh' && unit !== 'BRL') fail('unit')
  const actualNature = value.actual_nature
  if (actualNature !== null && actualNature !== 'MEASURED' && actualNature !== 'ESTIMATED') {
    fail('actual_nature')
  }
  if (!Array.isArray(value.periods)) fail('periods')
  return {
    key: oneOf(value, 'key', KEYS),
    unit,
    nature: oneOf(value, 'nature', NATURES),
    actualNature,
    unavailableReason: text(value, 'unavailable_reason'),
    periods: value.periods.map(parsePeriod),
    metrics: parseMetrics(value.metrics),
  }
}

export function parseBacktest(payload: unknown): BacktestResponse {
  if (!isRecord(payload)) fail('payload')
  if (!Array.isArray(payload.series)) fail('series')
  return {
    modelVersion: text(payload, 'model_version') ?? fail('model_version'),
    cyclesEvaluated: integer(payload, 'cycles_evaluated') ?? fail('cycles_evaluated'),
    series: payload.series.map(parseSeries),
  }
}
