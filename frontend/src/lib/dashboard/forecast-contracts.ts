// Parser de `GET /energy/forecast/latest` (INT-014, ADR-104; ver
// `intelligence/forecast_router.py`). Números chegam como string (`Decimal`) e
// ficam como string: o frontend só apresenta, nunca recalcula a previsão.

export type ForecastScenarioKey = 'pessimistic' | 'likely' | 'optimistic'

export interface ForecastScenario {
  productionKwh: string | null
  injectedKwh: string | null
  gridConsumptionKwh: string | null
  compensatedKwh: string | null
  creditBalanceEndKwh: string | null
  shortfallKwh: string | null
  billEstimateBrl: string | null
}

export interface WeatherAttribution {
  name: string
  url: string
  license: string
}

export interface NextBillForecast {
  modelVersion: string
  available: boolean
  unavailableReasons: string[]
  referenceMonth: string | null
  cycleStart: string | null
  expectedReadingDate: string | null
  cycleDays: number | null
  daysBySource: Record<string, number>
  creditBalanceStartKwh: string | null
  billEstimateUnavailableReason: string | null
  scenarios: Record<ForecastScenarioKey, ForecastScenario | null>
  warnings: string[]
  weatherAttribution: WeatherAttribution
}

type Rec = Record<string, unknown>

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
function strings(source: Rec, key: string): string[] {
  const value = source[key]
  if (value === null || value === undefined) return []
  if (!Array.isArray(value) || value.some((item) => typeof item !== 'string')) fail(key)
  return value as string[]
}

function parseScenario(value: unknown): ForecastScenario | null {
  if (value === null || value === undefined) return null
  if (!isRecord(value)) fail('scenarios')
  return {
    productionKwh: text(value, 'production_kwh'),
    injectedKwh: text(value, 'injected_kwh'),
    gridConsumptionKwh: text(value, 'grid_consumption_kwh'),
    compensatedKwh: text(value, 'compensated_kwh'),
    creditBalanceEndKwh: text(value, 'credit_balance_end_kwh'),
    shortfallKwh: text(value, 'shortfall_kwh'),
    billEstimateBrl: text(value, 'bill_estimate_brl'),
  }
}

function parseDays(value: unknown): Record<string, number> {
  if (value === null || value === undefined) return {}
  if (!isRecord(value)) fail('days_by_source')
  const days: Record<string, number> = {}
  for (const [key, count] of Object.entries(value)) {
    if (typeof count !== 'number' || !Number.isInteger(count) || count < 0) fail('days_by_source')
    days[key] = count
  }
  return days
}

function parseAttribution(value: unknown): WeatherAttribution {
  if (!isRecord(value)) fail('weather_attribution')
  const url = text(value, 'url') ?? fail('weather_attribution.url')
  // Só um link https vai para a tela.
  if (!url.startsWith('https://')) fail('weather_attribution.url')
  return {
    name: text(value, 'name') ?? fail('weather_attribution.name'),
    url,
    license: text(value, 'license') ?? fail('weather_attribution.license'),
  }
}

export function parseNextBillForecast(payload: unknown): NextBillForecast {
  if (!isRecord(payload)) fail('payload')
  if (typeof payload.available !== 'boolean') fail('available')
  const scenarios = payload.scenarios
  if (scenarios !== undefined && scenarios !== null && !isRecord(scenarios)) fail('scenarios')
  const source: Rec = isRecord(scenarios) ? scenarios : {}
  return {
    modelVersion: text(payload, 'model_version') ?? fail('model_version'),
    available: payload.available,
    unavailableReasons: strings(payload, 'unavailable_reasons'),
    referenceMonth: text(payload, 'reference_month'),
    cycleStart: text(payload, 'cycle_start'),
    expectedReadingDate: text(payload, 'expected_reading_date'),
    cycleDays: integer(payload, 'cycle_days'),
    daysBySource: parseDays(payload.days_by_source),
    creditBalanceStartKwh: text(payload, 'credit_balance_start_kwh'),
    billEstimateUnavailableReason: text(payload, 'bill_estimate_unavailable_reason'),
    scenarios: {
      pessimistic: parseScenario(source.pessimistic),
      likely: parseScenario(source.likely),
      optimistic: parseScenario(source.optimistic),
    },
    warnings: strings(payload, 'warnings'),
    weatherAttribution: parseAttribution(payload.weather_attribution),
  }
}
