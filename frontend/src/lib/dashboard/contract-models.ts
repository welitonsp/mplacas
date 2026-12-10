export type MetricValue = string | number | null
export type Severity = 'success' | 'warning' | 'danger' | 'neutral'

export interface CycleQuality {
  missing_days: number
  provisional_days: number
  incomplete_days: number
  unavailable_days: number
  partial_device_days?: number | null
  estimated_device_days?: number | null
  unresolved_device_days?: number | null
  estimated_device_kwh?: MetricValue
}

export interface ExecutiveIndicators {
  cycle_production_kwh: MetricValue
  imported_kwh: MetricValue
  injected_kwh: MetricValue
  estimated_self_consumption_kwh: MetricValue
  estimated_total_consumption_kwh: MetricValue
  self_consumption_rate_percent: MetricValue
  self_sufficiency_rate_percent: MetricValue
  grid_dependency_rate_percent: MetricValue
  exported_generation_rate_percent: MetricValue
  credit_coverage_rate_percent: MetricValue
  bill_energy_component_brl: MetricValue
  health_score: MetricValue
  technical_health_score?: MetricValue
  data_quality_score?: MetricValue
  energy_balance_consistent?: boolean | null
  total_amount_brl: MetricValue
  public_lighting_brl: MetricValue
  tariff_with_taxes_brl_kwh: MetricValue
  tariff_without_taxes_brl_kwh: MetricValue
  credit_balance_kwh: MetricValue
  // `null` quando a fatura do ciclo não tem tarifa registrada — nunca um R$
  // 0,00 fabricado nesse caso. Ver `savings_unavailable_reason` para o motivo
  // explícito (ver intelligence/energy_engine.py::analyze_energy_cycle).
  estimated_savings_brl: MetricValue
  savings_unavailable_reason: string | null
  // "Sua conta com e sem a usina" (calculado no backend, versão de cálculo
  // 0.3.0). `null` quando falta a tarifa ou o backend ainda não emite o campo
  // — nunca um zero fabricado.
  compensated_kwh?: MetricValue
  excess_credit_kwh?: MetricValue
  bill_without_solar_brl?: MetricValue
  credit_balance_value_brl?: MetricValue
  modeled_bill_brl?: MetricValue
  bill_model_difference_brl?: MetricValue
  // Tarifa (com impostos) da conta "sem a usina" e sua origem (ADR-080):
  // 'DISTRIBUTOR_FULL_TARIFF' = tarifa cheia homologada; 'BILL_TARIFF' =
  // preço da fatura, usado só na falta da cheia (subestima em faturas SCEE).
  savings_tariff_brl_kwh?: MetricValue
  savings_tariff_source?: string | null
  // ADR-085: bandeira somada à conta sem a usina; créditos fora da economia.
  flag_tariff_brl_kwh?: MetricValue
  non_energy_credits_brl?: MetricValue
  // ADR-087: classe tarifária da tarifa cheia; presumida em fatura antiga.
  tariff_class?: string | null
  tariff_class_presumed?: boolean
}

// Vocabulário compartilhado com o backend (ver
// intelligence/energy_engine.py::SAVINGS_UNAVAILABLE_TARIFF_NOT_REGISTERED)
// — fatura sem tarifa com impostos, ciclo sem consumo ou ciclo sem nenhum dia
// de produção do inversor (fatura antiga importada). Nunca renderizar R$ 0,00 quando este campo vem
// preenchido; mostrar a mensagem explícita abaixo no lugar do valor.
export function savingsUnavailableMessage(reason: string): string {
  switch (reason) {
    case 'TARIFF_NOT_AVAILABLE':
      return 'Economia estimada ainda não disponível — a fatura deste ciclo não tem a tarifa com impostos registrada.'
    case 'NO_CONSUMPTION_DATA':
      return 'Economia estimada ainda não disponível — ainda não há dado de consumo para este ciclo.'
    case 'INCONSISTENT_ENERGY_BALANCE':
      return 'Economia indisponível — a injeção registrada supera a produção registrada. Confira as leituras.'
    case 'PARTIAL_DEVICE_DATA':
      return 'Economia indisponível — há leituras parciais dos equipamentos neste ciclo.'
    case 'NO_PRODUCTION_DATA':
      return 'Economia estimada ainda não disponível — não há produção do inversor registrada neste ciclo.'
    default:
      return 'Economia estimada ainda não disponível para este ciclo.'
  }
}

// Vocabulário compartilhado com o backend (ver intelligence/energy_engine.py::DiagnosticSeverity).
export type DiagnosticSeverity = 'CRITICAL' | 'WARNING' | 'INFO'
export const DIAGNOSTIC_SEVERITIES: ReadonlySet<string> = new Set(['CRITICAL', 'WARNING', 'INFO'])

// Um diagnóstico é o "porquê" por trás de uma ação prioritária: problema detectado
// (`message`), gravidade (`severity`) e o que fazer a respeito (`recommended_action`).
// `priority_actions` no payload é só a lista deduplicada de `recommended_action` de
// todos os diagnósticos (ver intelligence/executive_service.py::_priority_actions) —
// por isso a UI deve mostrar o diagnóstico completo, não a ação isolada.
export interface Diagnostic {
  code: string
  severity: DiagnosticSeverity
  message: string
  recommended_action: string
}

export interface ExecutiveCycle {
  reference_month: string
  quality: CycleQuality
  indicators: ExecutiveIndicators
  diagnostics: Diagnostic[]
}

export type TrendDirection = 'UP' | 'DOWN' | 'STABLE'

export interface TrendMetric {
  absolute_delta: MetricValue
  percent_delta: MetricValue
  direction: TrendDirection
}

export interface TrendMetrics {
  production: TrendMetric
  total_consumption: TrendMetric
  imported_energy: TrendMetric
  self_sufficiency_delta_points: MetricValue
  health_score_delta: MetricValue
}

export interface ExecutiveTrend {
  current_reference_month: string
  previous_reference_month: string
  metrics: TrendMetrics
  diagnostics: Diagnostic[]
}

export interface ExecutiveDashboardResponse {
  plant_id: string
  status: string
  headline: string
  priority_actions: string[]
  current_cycle: ExecutiveCycle
  trend: ExecutiveTrend | null
}

// Vocabulário compartilhado com o backend (ver intelligence/anomaly_engine.py::AnomalyLevel).
export type AnomalyLevel = 'NORMAL' | 'ATTENTION' | 'ANOMALY' | 'CRITICAL'
export const ANOMALY_LEVELS: ReadonlySet<string> = new Set(['NORMAL', 'ATTENTION', 'ANOMALY', 'CRITICAL'])

// Diagnóstico por dia dentro de `AnomalyDailyPoint.diagnostics` (ADR-075,
// Decisão 4.1) — motor determinístico, mesmo objeto que já alimenta o
// alerta de anomalia por Telegram (`alerts/candidates.py`). Vocabulário
// próprio: aqui é `level` (reusa `AnomalyLevel`/`ANOMALY_LEVELS` acima),
// nunca `severity`/`DiagnosticSeverity` do executivo — as duas taxonomias
// não se misturam (ver `intelligence/router.py::latest_energy_anomalies`,
// `:200-208`, e `intelligence/anomaly_engine.py:134-241` para os 6 códigos
// possíveis).
export interface AnomalyDiagnostic {
  code: string
  level: AnomalyLevel
  message: string
  recommended_action: string
}

export interface AnomalyDailyPoint {
  date: string
  actual_production_kwh: MetricValue
  expected_production_kwh: MetricValue
  // `null` quando não há expectativa disponível pra calcular severidade nesse
  // dia (ex.: usina sem baseline sazonal ainda) — estado legítimo, distinto de
  // campo malformado. Nunca fabricar um nível a partir de um dia sem
  // expectativa (ver `intelligence/anomaly_service.py::analyze_recent_persisted_anomalies`).
  level: AnomalyLevel | null
  // Diagnósticos do dia — hoje sempre 0 ou 1 item (`assessment.diagnostics`
  // é uma tupla de um elemento em todo ramo de `assess_daily_performance`,
  // `anomaly_engine.py:134-241`), mas tratado como lista porque é o que o
  // payload manda. `[]` quando o dia não tem assessment (`level: null`) —
  // mesmo caso, não um erro. Fonte de `episodes.ts::buildAnomalyEpisodes`
  // (ADR-075, Decisão 4.2): agrupa dias consecutivos com o mesmo `code` numa
  // linha do tempo, sem inventar nenhum dado novo.
  diagnostics: AnomalyDiagnostic[]
  deviation_percent: MetricValue
  // Preenchido só quando a usina tem coordenadas configuradas (coleta Open-Meteo
  // ativa). Em qualquer organização nova vem `null` — todo consumidor deste campo
  // precisa tratar ausência sem quebrar (ver YieldCard e overlay de irradiância).
  irradiation_kwh_m2: MetricValue
  // production_kwh / irradiation_kwh_m2 deste dia, já pronto do backend
  // (`intelligence/anomaly_service.py::_compute_period_yield`). `null` só
  // quando não há irradiância positiva nesse dia (sem denominador, sem
  // razão possível). Um dia com produção zero SOB irradiância positiva vem
  // como `0` — real, não fabricado: é a razão perfeitamente definida do
  // pior evento de rendimento possível (apagão sob sol), e precisa
  // continuar aparecendo, não sumir como se não houvesse dado (plano T7b,
  // P1 "dia de produção zero com sol desaparece"). Ver
  // `no-client-computed-yield-deviation.test.ts` para a guarda estática que
  // impede recomputar isto no cliente.
  yield_kwh_per_kwh_m2: MetricValue
  // Desvio percentual deste dia em relação à **mediana rolante dos 30 dias
  // estritamente anteriores a ele** — não em relação à média da janela
  // exibida. Pronto do backend
  // (`intelligence/anomaly_service.py::_trailing_rendimento_medians`).
  //
  // A referência mudou em 2026-08-13 (plano T7b, P1): produção/irradiância
  // horizontal não é estacionária, então uma média de 90 dias carrega 5–15%
  // de deriva sazonal para dentro de um limiar de 20%, o dia julgado entrava
  // na própria referência, e degradação lenta arrastava a referência junto
  // sem nunca aparecer. O campo foi renomeado junto da semântica: manter
  // `from_period` seria um nome que mente.
  //
  // `null` quando o dia não tem rendimento OU quando não há amostras
  // suficientes na janela anterior — indisponibilidade explícita, nunca
  // "normal" por omissão. Ver `no-client-computed-yield-deviation.test.ts`
  // para a guarda que impede recalcular isto no cliente.
  yield_deviation_from_median_percent: MetricValue
  // Temperatura média ambiente do dia (`climate/db_models.py::
  // DailyClimateObservationRecord.temperature_mean_c`), coletada há tempo mas
  // só serializada aqui a partir do plano T7b (P2 "dados servidos e
  // descartados"). Segundo maior direcionador de rendimento depois da
  // geometria solar — transforma um desvio de rendimento de mistério em "dia
  // quente". `null` quando não há leitura de clima para o dia (usina sem
  // coordenadas configuradas, ou dia sem observação persistida) — nunca um
  // `0` fabricado. °C sempre explícito onde exibido.
  temperature_mean_c: MetricValue
}

// Recorte de calendário que o backend efetivamente analisou
// (`intelligence/router.py::_serialize_anomalies`, `period.start_date`/
// `end_date`) — SEMPRE presente no payload real, mas tratado como campo
// tolerante (`optionalPeriodOrMissing` abaixo) pelo mesmo motivo de
// `expected_unavailable_reason`: é a primeira vez que o frontend o lê, então
// um backend uma versão atrás (ou um fixture de teste anterior a este plano)
// não pode derrubar o parse inteiro por não emiti-lo ainda.
//
// Diferente de `AnomalyDashboardResponse.period_yield_sample_days`: este é o
// intervalo de calendário PEDIDO (`days` da query, até 90), não quantos
// desses dias tinham produção e irradiância suficientes para entrar no
// rendimento agregado — os dois números divergem sempre que algum dia do
// intervalo não qualifica (mesma distinção que motivou T7b P1).
export interface AnomalyPeriod {
  start_date: string
  end_date: string
}

export interface AnomalyDashboardResponse {
  plant_id: string
  days_analyzed: number
  missing_observation_dates?: string[] | null
  partial_observation_dates?: string[] | null
  current_streak_days: number
  // `null` só quando o backend ainda não emite o campo (compat retroativa) —
  // ver comentário de `AnomalyPeriod` acima.
  period: AnomalyPeriod | null
  // `null` quando nenhum dia do período teve expectativa disponível pra
  // calcular severidade (ver `expected_unavailable_reason` abaixo) — não é o
  // mesmo caso de "sem dado nenhum" (esse continua sendo 404, ver
  // `AnomalyFetchError`).
  worst_level: AnomalyLevel | null
  // Motivo pelo qual a produção esperada não está disponível pra este
  // período (mesmo vocabulário de `BaselineUnavailableReason`, ver
  // `photovoltaic-contracts.ts` — `resolve_expected_daily_production` reusa
  // `_derive_baseline_unavailable_reason` no backend). `null` = expectativa
  // disponível.
  expected_unavailable_reason: string | null
  // Rendimento agregado do período (produção total ÷ irradiância total dos
  // dias com ambos disponíveis) — `null` quando nenhum dia do recorte
  // qualifica. Ver comentário de `AnomalyDailyPoint.yield_kwh_per_kwh_m2`
  // para a fórmula e a distinção em relação à mediana histórica por
  // inversor (`device-contracts.ts::rendimento_median`).
  period_yield_kwh_per_kwh_m2: MetricValue
  // Limiar fixo de severidade (%) que marca um dia como "rendimento
  // atípico" em relação ao rendimento do período — sempre presente, mesmo
  // quando `period_yield_kwh_per_kwh_m2` é `null` (é política, não dado
  // derivado; mesmo padrão de `device-contracts.ts::device_normal_threshold`).
  yield_atypical_threshold_percent: MetricValue
  // Quantos dias de `daily` realmente alimentaram `period_yield_kwh_per_kwh_m2`
  // (produção E irradiância positivas nesse dia) — deliberadamente
  // DIFERENTE de `days_analyzed` (todo dia com linha de produção
  // persistida, mesmo sem irradiância). Rotular o rendimento do período com
  // `days_analyzed` afirma ter varrido dias que na verdade não entraram na
  // conta (plano T7b, P1 "o rótulo usa a contagem errada" —
  // `intelligence/anomaly_service.py::PersistedAnomalySummary.
  // period_yield_sample_days`). `YieldCard` deve rotular com este campo,
  // nunca com `days_analyzed`.
  period_yield_sample_days: number
  daily: AnomalyDailyPoint[]
}

export interface FetchState {
  data: ExecutiveDashboardResponse | null
  loading: boolean
  error: string | null
  lastUpdated: Date | null
}

// `NOT_FOUND` = ainda não há dado diário coletado para o período pedido (404 —
// não é uma falha do sistema, é um estado esperado para usina nova/sem backfill).
// `SERVER_ERROR` = 5xx ou falha de rede — aí sim algo quebrou e vale oferecer retry.
export type AnomalyFetchError = 'NOT_FOUND' | 'SERVER_ERROR'

export interface AnomalyFetchState {
  data: AnomalyDashboardResponse | null
  loading: boolean
  error: AnomalyFetchError | null
}

// Classifica o status HTTP de `/energy/anomalies/latest` em uma mensagem de estado
// distinta — nunca trata 404 (sem dado ainda) e 5xx/rede (algo quebrou) como a
// mesma coisa. 401 retorna `null` porque `apiFetch` já tentou refresh e, se ainda
// assim falhou, o usuário está sendo deslogado (não é um estado a comunicar aqui).
export function classifyAnomalyErrorStatus(status: number): AnomalyFetchError | null {
  if (status === 401) return null
  if (status === 404) return 'NOT_FOUND'
  return 'SERVER_ERROR'
}

// `/energy/executive/latest` responde 404 em dois casos distintos, separados
// só pelo `detail` do corpo (`intelligence/router.py`): "confirmed bill not
// found for plant" (`EnergyCycleNotFoundError`: usina existe, mas ainda não tem
// fatura confirmada — estado esperado) e "plant not found" (usina fora do
// escopo ou inexistente — erro de verdade). Qualquer outro 404 (rota
// desconhecida, detail ausente) também é erro: só o texto exato vale como
// "ainda sem fatura".
export const NO_CONFIRMED_BILL_DETAIL = 'confirmed bill not found for plant'
export const NO_CYCLE = 'NO_CYCLE'

export function classifyExecutiveFailure(
  failure: { kind: string; status?: number; detail?: string },
  errorMessage: string,
): string {
  if (failure.kind === 'http' && failure.status === 404 && failure.detail === NO_CONFIRMED_BILL_DETAIL) {
    return NO_CYCLE
  }
  return errorMessage
}

// Mais crítico primeiro — mesma ordem de gravidade usada no backend para decidir o
// `status` executivo (ver intelligence/executive_service.py::_status_for_cycle).
const DIAGNOSTIC_SEVERITY_ORDER: Record<DiagnosticSeverity, number> = {
  CRITICAL: 0,
  WARNING: 1,
  INFO: 2,
}

// Combina os diagnósticos do ciclo atual com os da tendência (quando houver) e
// ordena por gravidade — a mesma lista de onde `priority_actions` é derivada no
// backend (ver intelligence/executive_service.py::_priority_actions), mas mantendo
// o problema e a severidade junto da ação, não só a ação isolada.
export function combineDiagnostics(dashboard: ExecutiveDashboardResponse): Diagnostic[] {
  const all = [...dashboard.current_cycle.diagnostics, ...(dashboard.trend?.diagnostics ?? [])]
  return [...all].sort(
    (a, b) => DIAGNOSTIC_SEVERITY_ORDER[a.severity] - DIAGNOSTIC_SEVERITY_ORDER[b.severity],
  )
}

// Data (ISO `YYYY-MM-DD`) do último dia com produção diária realmente coletada
// (`actual_production_kwh` não nulo) no payload de anomalias — usado para mostrar
// o frescor real do dado em vez da hora em que o navegador fez o fetch. `daily`
// vem em ordem cronológica ascendente (ver `intelligence/anomaly_service.py`).
export function latestNonNullProductionDate(daily: readonly AnomalyDailyPoint[]): string | null {
  for (let i = daily.length - 1; i >= 0; i -= 1) {
    if (daily[i].actual_production_kwh != null) return daily[i].date
  }
  return null
}
