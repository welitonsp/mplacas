// Parser do contrato de `GET /energy/financial-return/latest` (ADR-067, Decisão
// item 5, "Etapa E — frontend"). Arquivo separado de `contracts.ts` pelo mesmo
// motivo de `photovoltaic-contracts.ts`: vocabulário e forma de indisponibilidade
// próprios, que não se misturam com o contrato de `/energy/executive/latest`.
//
// Todos os valores monetários chegam como string (`Decimal` serializado, ver
// `intelligence/router.py::_serialize_financial_return`) e são convertidos só na
// hora de calcular/formatar, igual ao resto do dashboard.

// Enum único compartilhado entre `unavailable_reason` e
// `payback_unavailable_reason` (ver
// `intelligence/financial_return_service.py::FinancialReturnUnavailableReason`).
// A separação em dois campos no contrato existe justamente para que um ROI válido
// não fique escondido atrás de um payback sem histórico suficiente — ver ADR-067,
// Decisão item 5.
export type FinancialReturnUnavailableReason =
  | 'INVESTMENT_NOT_REGISTERED'
  | 'NO_CONSOLIDATED_SAVINGS'
  | 'INSUFFICIENT_HISTORY'

const FINANCIAL_RETURN_UNAVAILABLE_REASONS: ReadonlySet<string> = new Set([
  'INVESTMENT_NOT_REGISTERED',
  'NO_CONSOLIDATED_SAVINGS',
  'INSUFFICIENT_HISTORY',
])

export interface FinancialReturnResponse {
  plant_id: string
  investment_amount_brl: string | null
  investment_recorded_on: string | null
  commissioned_on: string | null
  accumulated_savings_brl: string | null
  average_monthly_savings_brl: string | null
  cycles_counted: number | null
  cycles_expected: number | null
  roi_percent: string | null
  // (economia acumulada − investimento) ÷ investimento, em %, pronto do backend;
  // negativo enquanto o investimento não voltou.
  net_gain_percent: string | null
  // Economia acumulada ≥ investimento (sem piso de ciclos), calculado no backend.
  investment_recovered: boolean
  payback_projection_months: number | null
  unavailable_reason: FinancialReturnUnavailableReason | null
  payback_unavailable_reason: FinancialReturnUnavailableReason | null
  // Marcas da estimativa, as mesmas do painel do investidor (INT-AUD-2026-12,
  // F-02): a economia somada pode vir de cálculo antigo ou de um piso.
  calculation_versions: string[]
  includes_pre_correction_cycles: boolean
  pre_injection_fix: boolean
  bill_tariff_floor: boolean
}

// Espelha `PlantFinancialConfigurationView` (`plants/router.py`) — usado tanto
// pelo `GET` quanto pela resposta do `PATCH /plants/{plant_id}/financial-configuration`.
export interface PlantFinancialConfiguration {
  plant_id: string
  investment_amount_brl: string | null
  investment_recorded_on: string | null
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function requireString(source: Record<string, unknown>, key: string): string {
  const value = source[key]
  if (typeof value !== 'string' || value.trim() === '') {
    throw new Error(`Resposta inválida da API: ${key}`)
  }
  return value
}

// Nunca lança para `null`/`undefined` — todos os campos derivados do retorno
// financeiro vêm `null` em algum estado de indisponibilidade legítimo (ver
// ADR-067, Decisão item 5), e o parser precisa aceitar isso sem exceção.
function nullableString(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  if (typeof value === 'string') return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

function nullableNumber(source: Record<string, unknown>, key: string): number | null {
  const value = source[key]
  if (value === null || value === undefined) return null
  if (typeof value === 'number' && Number.isFinite(value)) return value
  throw new Error(`Resposta inválida da API: ${key}`)
}

// Motivo desconhecido vira `null` em vez de lançar — mesmo princípio defensivo de
// `parseBaselineUnavailableReason` em `photovoltaic-contracts.ts`: um backend mais
// novo pode acrescentar um motivo que este frontend ainda não conhece, e a seção
// deve degradar para "sem motivo específico" em vez de quebrar a página inteira.
function parseFinancialReturnUnavailableReason(
  value: unknown
): FinancialReturnUnavailableReason | null {
  if (typeof value === 'string' && FINANCIAL_RETURN_UNAVAILABLE_REASONS.has(value)) {
    return value as FinancialReturnUnavailableReason
  }
  return null
}

export function parseFinancialReturn(payload: unknown): FinancialReturnResponse {
  if (!isRecord(payload)) throw new Error('Resposta inválida da API.')
  return {
    plant_id: requireString(payload, 'plant_id'),
    investment_amount_brl: nullableString(payload, 'investment_amount_brl'),
    investment_recorded_on: nullableString(payload, 'investment_recorded_on'),
    commissioned_on: nullableString(payload, 'commissioned_on'),
    accumulated_savings_brl: nullableString(payload, 'accumulated_savings_brl'),
    average_monthly_savings_brl: nullableString(payload, 'average_monthly_savings_brl'),
    cycles_counted: nullableNumber(payload, 'cycles_counted'),
    cycles_expected: nullableNumber(payload, 'cycles_expected'),
    roi_percent: nullableString(payload, 'roi_percent'),
    net_gain_percent: nullableString(payload, 'net_gain_percent'),
    investment_recovered: payload.investment_recovered === true,
    payback_projection_months: nullableNumber(payload, 'payback_projection_months'),
    unavailable_reason: parseFinancialReturnUnavailableReason(payload.unavailable_reason),
    payback_unavailable_reason: parseFinancialReturnUnavailableReason(
      payload.payback_unavailable_reason
    ),
    // Ausentes (backend anterior ao F-02) viram "sem marca": nunca inventa aviso.
    calculation_versions: Array.isArray(payload.calculation_versions)
      ? payload.calculation_versions.filter((v): v is string => typeof v === 'string')
      : [],
    includes_pre_correction_cycles: payload.includes_pre_correction_cycles === true,
    pre_injection_fix: payload.pre_injection_fix === true,
    bill_tariff_floor: payload.bill_tariff_floor === true,
  }
}

// Marcas que mudam a leitura do ROI (F-02). As frases ficam em
// `savings-estimate.ts`, só nos módulos que as mostram (orçamento de bundle).
export function financialReturnEstimateFlags(result: FinancialReturnResponse): {
  preInjectionFix: boolean
  billTariffFloor: boolean
} {
  if (result.unavailable_reason !== null) return { preInjectionFix: false, billTariffFloor: false }
  return { preInjectionFix: result.pre_injection_fix, billTariffFloor: result.bill_tariff_floor }
}

export function isPreliminaryEstimate(result: FinancialReturnResponse): boolean {
  const flags = financialReturnEstimateFlags(result)
  return flags.preInjectionFix || flags.billTariffFloor
}

export function parseFinancialConfiguration(payload: unknown): PlantFinancialConfiguration {
  if (!isRecord(payload)) throw new Error('Resposta inválida da API.')
  return {
    plant_id: requireString(payload, 'plant_id'),
    investment_amount_brl: nullableString(payload, 'investment_amount_brl'),
    investment_recorded_on: nullableString(payload, 'investment_recorded_on'),
  }
}

// Mesmo princípio de `savingsUnavailableMessage`/`baselineUnavailableMessage`:
// mensagem específica por motivo, nunca um card vazio silencioso. `INSUFFICIENT_HISTORY`
// nunca é o motivo de indisponibilidade do ROI em si (só do payback — ver
// `paybackUnavailableMessage`), mas o `switch` cobre o caso por completude do tipo.
export function financialReturnUnavailableMessage(reason: FinancialReturnUnavailableReason): string {
  switch (reason) {
    case 'INVESTMENT_NOT_REGISTERED':
      return 'Retorno do investimento ainda não disponível — cadastre o valor investido nesta usina para calcular o ROI.'
    case 'NO_CONSOLIDATED_SAVINGS':
      return 'Retorno do investimento ainda não disponível — nenhum ciclo com relatório consolidado tem economia calculada até agora.'
    case 'INSUFFICIENT_HISTORY':
      return 'Retorno do investimento ainda não disponível.'
  }
}

// Mensagem específica para o payback quando o ROI já está disponível mas a
// projeção não (ver ADR-067, Decisão item 5: piso de 6 ciclos consolidados e
// economia média mensal positiva).
export function paybackUnavailableMessage(reason: FinancialReturnUnavailableReason): string {
  switch (reason) {
    case 'INSUFFICIENT_HISTORY':
      return 'Projeção de payback ainda não disponível — são necessários ao menos 6 ciclos com relatório consolidado e economia média mensal positiva.'
    case 'INVESTMENT_NOT_REGISTERED':
    case 'NO_CONSOLIDATED_SAVINGS':
      return 'Projeção de payback ainda não disponível.'
  }
}

// "Já voltou do investimento": campo `investment_recovered` do backend (economia
// acumulada ≥ investimento, sem o piso de 6 ciclos do payback projetado). Antes
// isto era derivado da igualdade `payback_projection_months == cycles_counted`,
// que escondia o fato com menos de 6 ciclos.
export function isPaybackAlreadyReached(result: FinancialReturnResponse): boolean {
  return result.investment_recovered
}

// Cobertura parcial: há menos ciclos consolidados do que meses decorridos desde o
// comissionamento. Quando `cycles_expected` é `null` (usina sem `commissioned_on`),
// a interface não tem base para comparar e não deve fingir cobertura completa nem
// incompleta — por isso este helper só retorna `true` com os dois valores presentes.
export function hasPartialCoverage(result: FinancialReturnResponse): boolean {
  return (
    result.cycles_counted !== null &&
    result.cycles_expected !== null &&
    result.cycles_counted < result.cycles_expected
  )
}

// Sempre diz em quantos ciclos o retorno se baseia (a mesma regra do painel
// "Usina × CDI": só meses posteriores ao da ligação); com cobertura parcial,
// diz também quantos eram esperados.
export function coverageLabel(result: FinancialReturnResponse): string | null {
  if (result.cycles_counted === null) return null
  const unit = result.cycles_counted === 1 ? 'ciclo' : 'ciclos'
  if (hasPartialCoverage(result)) {
    return `Baseado em ${result.cycles_counted} de ${result.cycles_expected} ciclos com relatório consolidado.`
  }
  return `Baseado em ${result.cycles_counted} ${unit} com relatório consolidado.`
}
