import {
  ANOMALY_LEVELS,
  DIAGNOSTIC_SEVERITIES,
  type AnomalyDailyPoint,
  type AnomalyDashboardResponse,
  type AnomalyDiagnostic,
  type AnomalyLevel,
  type AnomalyPeriod,
  type Diagnostic,
  type DiagnosticSeverity,
  type ExecutiveDashboardResponse,
  type ExecutiveTrend,
  type MetricValue,
  type TrendDirection,
  type TrendMetric,
} from './contract-models'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function requireRecord(source: Record<string, unknown>, key: string): Record<string, unknown> {
  const value = source[key]
  if (!isRecord(value)) throw new Error(`Resposta inválida da API: ${key}`)
  return value
}

function requireString(source: Record<string, unknown>, key: string): string {
  const value = source[key]
  if (typeof value !== 'string' || value.trim() === '') {
    throw new Error(`Resposta inválida da API: ${key}`)
  }
  return value
}

function optionalString(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  if (value === null) return null
  if (typeof value === 'string' && value.trim() !== '') return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

function metricValue(source: Record<string, unknown>, key: string): MetricValue {
  const value = source[key]
  if (value === null || typeof value === 'string' || typeof value === 'number') return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

function numberValue(source: Record<string, unknown>, key: string): number {
  const value = source[key]
  if (typeof value === 'number' && Number.isFinite(value)) return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

// Compatibilidade com backend uma versão atrás — campos introduzidos depois de
// um deploy do frontend.
//
// A distinção que estas duas funções preservam é a que importa: **chave ausente
// não é a mesma coisa que valor malformado**. Ausente significa que o servidor
// ainda não conhece o campo (deploy do frontend chegou antes do backend, ou
// rollback do backend) — é estado legítimo e vira indisponibilidade explícita,
// que é como o projeto trata falta de dado em todo lugar. Presente com tipo
// errado continua lançando, porque aí o contrato foi de fato violado.
//
// Sem isso, um frontend novo contra um backend antigo derruba a página inteira
// em vez de esconder um card: `parseAnomalyDashboard` lançaria em toda resposta
// e `ProductionPage` pararia por completo. Mesmo princípio de
// `optionalStringOrMissing` logo abaixo.
function metricValueOrMissing(source: Record<string, unknown>, key: string): MetricValue {
  if (!(key in source) || source[key] === undefined) return null
  return metricValue(source, key)
}

function numberValueOrMissing(
  source: Record<string, unknown>,
  key: string,
  fallback: number
): number {
  if (!(key in source) || source[key] === undefined) return fallback
  return numberValue(source, key)
}

function dateListOrMissing(source: Record<string, unknown>, key: string): string[] | null {
  const value = source[key]
  if (value === undefined) return null
  if (Array.isArray(value) && value.every((item) => typeof item === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item))) return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

function booleanOrMissing(source: Record<string, unknown>, key: string): boolean | null {
  const value = source[key]
  if (value === undefined) return null
  if (typeof value === 'boolean') return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

const TREND_DIRECTIONS: ReadonlySet<string> = new Set(['UP', 'DOWN', 'STABLE'])

function requireDirection(source: Record<string, unknown>, key: string): TrendDirection {
  const value = source[key]
  if (typeof value !== 'string' || !TREND_DIRECTIONS.has(value)) {
    throw new Error(`Resposta inválida da API: ${key}`)
  }
  return value as TrendDirection
}

function parseTrendMetric(source: Record<string, unknown>, key: string): TrendMetric {
  const metric = requireRecord(source, key)
  return {
    absolute_delta: metricValue(metric, 'absolute_delta'),
    percent_delta: metricValue(metric, 'percent_delta'),
    direction: requireDirection(metric, 'direction'),
  }
}

function requireDiagnosticSeverity(source: Record<string, unknown>, key: string): DiagnosticSeverity {
  const value = source[key]
  if (typeof value !== 'string' || !DIAGNOSTIC_SEVERITIES.has(value)) {
    throw new Error(`Resposta inválida da API: ${key}`)
  }
  return value as DiagnosticSeverity
}

function parseDiagnostic(value: unknown): Diagnostic {
  if (!isRecord(value)) throw new Error('Resposta inválida da API: diagnostics')
  return {
    code: requireString(value, 'code'),
    severity: requireDiagnosticSeverity(value, 'severity'),
    message: requireString(value, 'message'),
    recommended_action: requireString(value, 'recommended_action'),
  }
}

function parseDiagnostics(source: Record<string, unknown>): Diagnostic[] {
  const diagnostics = source.diagnostics
  if (!Array.isArray(diagnostics)) throw new Error('Resposta inválida da API: diagnostics')
  return diagnostics.map(parseDiagnostic)
}

function optionalTrend(source: Record<string, unknown>): ExecutiveTrend | null {
  const trend = source.trend
  if (trend === null) return null
  if (!isRecord(trend)) throw new Error('Resposta inválida da API: trend')
  const metrics = requireRecord(trend, 'metrics')
  return {
    current_reference_month: requireString(trend, 'current_reference_month'),
    previous_reference_month: requireString(trend, 'previous_reference_month'),
    metrics: {
      production: parseTrendMetric(metrics, 'production'),
      total_consumption: parseTrendMetric(metrics, 'total_consumption'),
      imported_energy: parseTrendMetric(metrics, 'imported_energy'),
      self_sufficiency_delta_points: metricValue(metrics, 'self_sufficiency_delta_points'),
      health_score_delta: metricValue(metrics, 'health_score_delta'),
    },
    diagnostics: parseDiagnostics(trend),
  }
}

// Tolera a chave ausente (`undefined`) além de `null` — mesmo padrão de
// `photovoltaic-contracts.ts::optionalString`, usado aqui só para
// `expected_unavailable_reason` porque payloads de teste anteriores a este
// campo (e clientes antigos em cache) não o emitem; a chave ausente não deve
// ser tratada como resposta malformada.
function optionalStringOrMissing(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  if (value === undefined || value === null) return null
  if (typeof value === 'string' && value.trim() !== '') return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

// Mesmo padrão de tolerância de `optionalStringOrMissing`/
// `metricValueOrMissing`: chave ausente (backend uma versão atrás, ou
// fixture de teste anterior a este campo) vira `null`; chave presente com
// forma errada (não é um record, ou falta `start_date`/`end_date`) continua
// lançando — o contrato foi de fato violado nesse caso.
function optionalPeriodOrMissing(
  source: Record<string, unknown>,
  key: string
): AnomalyPeriod | null {
  const value = source[key]
  if (value === undefined || value === null) return null
  if (!isRecord(value)) throw new Error(`Resposta inválida da API: ${key}`)
  return {
    start_date: requireString(value, 'start_date'),
    end_date: requireString(value, 'end_date'),
  }
}

// `null` é um valor válido e explícito (sem expectativa pra calcular
// severidade nesse dia/período) — só valores fora do vocabulário conhecido
// (nem `null`, nem um `AnomalyLevel` válido) contam como campo malformado.
function optionalAnomalyLevel(source: Record<string, unknown>, key: string): AnomalyLevel | null {
  const value = source[key]
  if (value === null) return null
  if (typeof value !== 'string' || !ANOMALY_LEVELS.has(value)) {
    throw new Error(`Resposta inválida da API: ${key}`)
  }
  return value as AnomalyLevel
}

// Diferente de `parseDiagnostic`/`parseDiagnostics` (executivo, campo
// `severity`, lança em item malformado): esta validação é tolerante por
// item, não por chamador — ver `parseAnomalyDiagnostics` logo abaixo para o
// porquê (ADR-075, Decisão 4.1).
function isValidAnomalyDiagnostic(value: unknown): value is {
  code: string
  level: AnomalyLevel
  message: string
  recommended_action: string
} {
  if (!isRecord(value)) return false
  const { code, level, message, recommended_action } = value
  return (
    typeof code === 'string' &&
    code.trim() !== '' &&
    typeof level === 'string' &&
    ANOMALY_LEVELS.has(level) &&
    typeof message === 'string' &&
    message.trim() !== '' &&
    typeof recommended_action === 'string' &&
    recommended_action.trim() !== ''
  )
}

// `diagnostics` é um campo aditivo do dia (ADR-075, Decisão 4.1): ausente ou
// não-array vira `[]`, nunca lança — diferente de `daily`, que é estrutural
// (`parseAnomalyDashboard` continua exigindo o array). Um backend antigo, ou
// qualquer mudança aditiva futura no mesmo objeto, não pode derrubar a tela
// inteira por causa de um campo que o cliente só passou a ler agora. Item
// malformado dentro do array é descartado individualmente — o dia sobrevive,
// nunca se inventa `code`/`level`/`message`/`recommended_action` a partir de
// um item incompleto.
function parseAnomalyDiagnostics(source: Record<string, unknown>): AnomalyDiagnostic[] {
  const value = source.diagnostics
  if (!Array.isArray(value)) return []
  const diagnostics: AnomalyDiagnostic[] = []
  for (const item of value) {
    if (!isValidAnomalyDiagnostic(item)) continue
    diagnostics.push({
      code: item.code,
      level: item.level,
      message: item.message,
      recommended_action: item.recommended_action,
    })
  }
  return diagnostics
}

export function parseAnomalyDaily(value: unknown): AnomalyDailyPoint {
  if (!isRecord(value)) throw new Error('Resposta inválida da API: daily')
  return {
    date: requireString(value, 'date'),
    actual_production_kwh: metricValue(value, 'actual_production_kwh'),
    expected_production_kwh: metricValue(value, 'expected_production_kwh'),
    level: optionalAnomalyLevel(value, 'level'),
    diagnostics: parseAnomalyDiagnostics(value),
    deviation_percent: metricValue(value, 'deviation_percent'),
    irradiation_kwh_m2: metricValue(value, 'irradiation_kwh_m2'),
    yield_kwh_per_kwh_m2: metricValueOrMissing(value, 'yield_kwh_per_kwh_m2'),
    yield_deviation_from_median_percent: metricValueOrMissing(value, 'yield_deviation_from_median_percent'),
    temperature_mean_c: metricValueOrMissing(value, 'temperature_mean_c'),
  }
}

export function parseAnomalyDashboard(payload: unknown): AnomalyDashboardResponse {
  if (!isRecord(payload)) throw new Error('Resposta inválida da API.')
  const daily = payload.daily
  if (!Array.isArray(daily)) throw new Error('Resposta inválida da API: daily')
  return {
    plant_id: requireString(payload, 'plant_id'),
    days_analyzed: numberValue(payload, 'days_analyzed'),
    missing_observation_dates: dateListOrMissing(payload, 'missing_observation_dates'),
    partial_observation_dates: dateListOrMissing(payload, 'partial_observation_dates'),
    current_streak_days: numberValue(payload, 'current_streak_days'),
    period: optionalPeriodOrMissing(payload, 'period'),
    worst_level: optionalAnomalyLevel(payload, 'worst_level'),
    expected_unavailable_reason: optionalStringOrMissing(payload, 'expected_unavailable_reason'),
    period_yield_kwh_per_kwh_m2: metricValueOrMissing(payload, 'period_yield_kwh_per_kwh_m2'),
    yield_atypical_threshold_percent: metricValueOrMissing(payload, 'yield_atypical_threshold_percent'),
    period_yield_sample_days: numberValueOrMissing(payload, 'period_yield_sample_days', 0),
    daily: daily.map(parseAnomalyDaily),
  }
}

export function parseExecutiveDashboard(payload: unknown): ExecutiveDashboardResponse {
  if (!isRecord(payload)) throw new Error('Resposta inválida da API.')

  const currentCycle = requireRecord(payload, 'current_cycle')
  const quality = requireRecord(currentCycle, 'quality')
  const indicators = requireRecord(currentCycle, 'indicators')
  const priorityActions = payload.priority_actions

  if (!Array.isArray(priorityActions) || !priorityActions.every((item) => typeof item === 'string')) {
    throw new Error('Resposta inválida da API: priority_actions')
  }

  return {
    plant_id: requireString(payload, 'plant_id'),
    status: requireString(payload, 'status'),
    headline: requireString(payload, 'headline'),
    priority_actions: priorityActions,
    current_cycle: {
      reference_month: requireString(currentCycle, 'reference_month'),
      quality: {
        missing_days: numberValue(quality, 'missing_days'),
        provisional_days: numberValue(quality, 'provisional_days'),
        incomplete_days: numberValue(quality, 'incomplete_days'),
        unavailable_days: numberValue(quality, 'unavailable_days'),
        partial_device_days: quality.partial_device_days === undefined ? null : numberValue(quality, 'partial_device_days'),
        estimated_device_days: quality.estimated_device_days === undefined ? null : numberValue(quality, 'estimated_device_days'),
        unresolved_device_days: quality.unresolved_device_days === undefined ? null : numberValue(quality, 'unresolved_device_days'),
        estimated_device_kwh: metricValueOrMissing(quality, 'estimated_device_kwh'),
      },
      indicators: {
        cycle_production_kwh: metricValue(indicators, 'cycle_production_kwh'),
        imported_kwh: metricValue(indicators, 'imported_kwh'),
        injected_kwh: metricValue(indicators, 'injected_kwh'),
        estimated_self_consumption_kwh: metricValue(indicators, 'estimated_self_consumption_kwh'),
        estimated_total_consumption_kwh: metricValue(indicators, 'estimated_total_consumption_kwh'),
        self_consumption_rate_percent: metricValue(indicators, 'self_consumption_rate_percent'),
        self_sufficiency_rate_percent: metricValue(indicators, 'self_sufficiency_rate_percent'),
        grid_dependency_rate_percent: metricValue(indicators, 'grid_dependency_rate_percent'),
        exported_generation_rate_percent: metricValue(indicators, 'exported_generation_rate_percent'),
        credit_coverage_rate_percent: metricValue(indicators, 'credit_coverage_rate_percent'),
        bill_energy_component_brl: metricValue(indicators, 'bill_energy_component_brl'),
        health_score: metricValue(indicators, 'health_score'),
        technical_health_score: metricValueOrMissing(indicators, 'technical_health_score'),
        data_quality_score: metricValueOrMissing(indicators, 'data_quality_score'),
        energy_balance_consistent: booleanOrMissing(indicators, 'energy_balance_consistent'),
        total_amount_brl: metricValue(indicators, 'total_amount_brl'),
        public_lighting_brl: metricValue(indicators, 'public_lighting_brl'),
        tariff_with_taxes_brl_kwh: metricValue(indicators, 'tariff_with_taxes_brl_kwh'),
        tariff_without_taxes_brl_kwh: metricValue(indicators, 'tariff_without_taxes_brl_kwh'),
        credit_balance_kwh: metricValue(indicators, 'credit_balance_kwh'),
        estimated_savings_brl: metricValue(indicators, 'estimated_savings_brl'),
        savings_unavailable_reason: optionalString(indicators, 'savings_unavailable_reason'),
        compensated_kwh: metricValueOrMissing(indicators, 'compensated_kwh'),
        excess_credit_kwh: metricValueOrMissing(indicators, 'excess_credit_kwh'),
        bill_without_solar_brl: metricValueOrMissing(indicators, 'bill_without_solar_brl'),
        credit_balance_value_brl: metricValueOrMissing(indicators, 'credit_balance_value_brl'),
        modeled_bill_brl: metricValueOrMissing(indicators, 'modeled_bill_brl'),
        bill_model_difference_brl: metricValueOrMissing(indicators, 'bill_model_difference_brl'),
        savings_tariff_brl_kwh: metricValueOrMissing(indicators, 'savings_tariff_brl_kwh'),
        savings_tariff_source: optionalStringOrMissing(indicators, 'savings_tariff_source'),
        flag_tariff_brl_kwh: metricValueOrMissing(indicators, 'flag_tariff_brl_kwh'),
        non_energy_credits_brl: metricValueOrMissing(indicators, 'non_energy_credits_brl'),
        tariff_class: optionalStringOrMissing(indicators, 'tariff_class'),
        tariff_class_presumed: indicators.tariff_class_presumed === true,
      },
      diagnostics: parseDiagnostics(currentCycle),
    },
    trend: optionalTrend(payload),
  }
}
