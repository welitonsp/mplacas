// Fixtures de teste compartilhadas entre `DashboardPage.test.tsx` (a suíte
// legada, ainda cobrindo a rota de Visão Geral não migrada) e os testes dos
// módulos já extraídos dela (ADR-072, Etapas 2-4). Cada etapa de migração move
// para cá só o mock do recurso que o módulo correspondente realmente passa a
// usar — nada é adicionado por antecipação para um recurso que nenhum módulo
// migrado ainda consome (`/photovoltaic/summary` para o módulo Técnico, Etapa 2;
// `/energy/executive/latest` e `/energy/financial-return/latest` para o módulo
// Financeiro, Etapa 3; `/energy/anomalies/latest` e
// `/reports/monthly/history` para o módulo Produção, Etapa 4).

// Constrói uma `Response` JSON — mesmo helper usado por todo ponto de mock de
// `../lib/api` na suíte (`DashboardPage.test.tsx` e os testes de módulo).
export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

// Usina única — resposta default de `fetchPlants` para todo teste que não é
// especificamente sobre seleção/múltiplas usinas (`PlantContext` busca
// `/plants` ao montar, ADR-069).
export const singlePlant = {
  id: '00000000-0000-0000-0000-000000000000',
  name: 'Usina de teste',
  installedPowerKwp: null,
}

// Resposta de exemplo para `GET /photovoltaic/summary` com os três blocos
// (performance, baseline, losses) presentes — usada pelo módulo Técnico
// (`TechnicalPage.test.tsx`, ADR-072 Etapa 2) e ainda por
// `DashboardPage.test.tsx`, que continua dependendo deste recurso para
// `expectedProduction` (consumido por `ProductionHistorySection`, dentro do
// módulo Produção, que só migra na Etapa 4).
export const photovoltaicSummaryPayload = {
  plant_id: 'plant-1',
  performance: {
    dc_capacity_kwp: '10.000',
    performance_ratio: '0.8200',
    temperature_corrected_performance_ratio: '0.8500',
    final_yield_kwh_per_kwp: '4.400',
    reporting_availability_ratio: '0.9800',
  },
  performance_unavailable_reason: null,
  baseline: {
    baseline_median_performance_ratio: '0.8000',
    clear_sky_poa_p90_kwh_m2: '5.500',
    degradation_percent: '-1.20',
    annualized_degradation_percent: '-0.60',
    degradation_status: 'STABLE',
  },
  baseline_unavailable_reason: null,
  reference_complete_on: null,
  losses: [
    { category: 'COMMUNICATION', evidence_level: 'NOT_DETECTED', estimated_loss_percent: '0.00', evidence_codes: [], limitation: null },
    { category: 'UNAVAILABILITY', evidence_level: 'NOT_DETECTED', estimated_loss_percent: '0.00', evidence_codes: [], limitation: null },
    { category: 'CLIPPING', evidence_level: 'NOT_DETECTED', estimated_loss_percent: '0.00', evidence_codes: [], limitation: null },
    { category: 'SOILING', evidence_level: 'POSSIBLE', estimated_loss_percent: '1.50', evidence_codes: ['SOILING_TREND'], limitation: null },
    { category: 'SHADING', evidence_level: 'NOT_DETECTED', estimated_loss_percent: '0.00', evidence_codes: [], limitation: null },
    { category: 'TEMPERATURE', evidence_level: 'LIKELY', estimated_loss_percent: '2.30', evidence_codes: ['HIGH_CELL_TEMP'], limitation: null },
    { category: 'DEGRADATION', evidence_level: 'NOT_ASSESSABLE', estimated_loss_percent: null, evidence_codes: [], limitation: 'Baseline insuficiente para isolar degradação.' },
    { category: 'UNEXPLAINED', evidence_level: 'NOT_DETECTED', estimated_loss_percent: '0.00', evidence_codes: [], limitation: null },
  ],
  losses_unavailable_reason: null,
  // ADR-068, seção 3: produção esperada diária calculada e quantizada no
  // backend a partir dos mesmos registros de `performance`/`baseline` acima
  // (10 kWp × 5.5 kWh/m² × 0.80 = 44.000 kWh/dia).
  expected_daily_production_kwh: '44.000',
  expected_daily_production_model_version: 'MPLACAS_EXPECTED_DAILY_PRODUCTION_V1',
  expected_daily_production_nature: 'SEASONAL_CLEAR_SKY_P90_ENVELOPE',
  expected_daily_production_unavailable_reason: null,
}

// Resposta de exemplo para `GET /devices/daily-status` (ADR-074, Decisão 3) —
// usada pelo módulo Técnico (`TechnicalPage.test.tsx`, ADR-074 T1c). Dois
// inversores: um reportando com queda de rendimento (DROPPED), outro
// silencioso (`reporting_status: "NOT_REPORTED"`) — exercita simultaneamente
// a Restrição 1 do ADR (o inversor mudo nunca some da resposta) e a "armadilha
// obrigatória" da Decisão 3 (`yield_status` nunca deriva de `dropped` sozinho).
export const deviceDailyStatusPayload = {
  plant_id: 'plant-1',
  observation_date: '2026-08-11',
  observation_date_unavailable_reason: null,
  irradiation_kwh_m2: '4.890',
  irradiation_unavailable_reason: null,
  device_count: 2,
  reporting_device_count: 1,
  device_normal_threshold: '0.85',
  units: {
    production: 'kWh',
    irradiation: 'kWh/m2',
    rendimento: 'kWh/(kWh/m2)',
    relative_to_own_median: 'ratio',
    relative_to_own_median_deviation: 'percent',
  },
  devices: [
    {
      device_id: '11111111-1111-1111-1111-111111111111',
      serial_number: 'SN-1234567890',
      reporting_status: 'REPORTED',
      production_kwh: '12.500',
      last_reported_date: '2026-08-11',
      rendimento: '2.437',
      rendimento_median: '3.390',
      relative_to_own_median: '0.719',
      relative_to_own_median_deviation_percent: '-28.1',
      yield_status: 'DROPPED',
      yield_unavailable_reason: null,
    },
    {
      device_id: '22222222-2222-2222-2222-222222222222',
      serial_number: 'SN-0987654321',
      reporting_status: 'NOT_REPORTED',
      production_kwh: null,
      last_reported_date: '2026-07-28',
      rendimento: null,
      rendimento_median: null,
      relative_to_own_median: null,
      relative_to_own_median_deviation_percent: null,
      yield_status: 'UNKNOWN',
      yield_unavailable_reason: 'NOT_REPORTED',
    },
  ],
  // ADR-106: o inversor que reporta gerou 66% do outro nos últimos 7 dias,
  // perto do normal em dias de sol parecido (68%).
  inverter_comparison: {
    end_date: '2026-08-11',
    unavailable_reason: null,
    reference_device_id: '22222222-2222-2222-2222-222222222222',
    reference_serial_number: 'SN-0987654321',
    recent_days: 7,
    baseline_days: 60,
    change_threshold_points: '12',
    comparisons: [
      {
        device_id: '11111111-1111-1111-1111-111111111111',
        serial_number: 'SN-1234567890',
        recent_ratio_percent: '65.9',
        usual_ratio_percent: '67.5',
        change_points: '-1.6',
        change_status: 'STABLE',
        recent_days_used: 7,
        unavailable_reason: null,
      },
    ],
  },
}

// Resposta de exemplo para `GET /energy/executive/latest` — usada pelo módulo
// Financeiro (`FinancialPage.test.tsx`, ADR-072 Etapa 3), que precisa do
// recurso executivo inteiro (não só um endpoint financeiro dedicado) porque
// `FinancialSection` consome `current_cycle.indicators` (ver ADR seção 2).
// Mesmos valores de `DashboardPage.test.tsx::executivePayload` — os dois
// testam o mesmo contrato de resposta.
export const executivePayload = {
  plant_id: 'plant-1',
  status: 'ATTENTION',
  headline: 'Ciclo requer acompanhamento; índice de saúde 70/100.',
  priority_actions: ['Revisar consumo importado'],
  current_cycle: {
    reference_month: '2026-07',
    quality: { missing_days: 0, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 },
    indicators: {
      cycle_production_kwh: 500,
      imported_kwh: 120,
      injected_kwh: 80,
      estimated_self_consumption_kwh: 420,
      estimated_total_consumption_kwh: 540,
      self_consumption_rate_percent: 84,
      self_sufficiency_rate_percent: 77.7,
      grid_dependency_rate_percent: 22.3,
      exported_generation_rate_percent: 16,
      credit_coverage_rate_percent: 100,
      // Consistente com a fórmula real do backend: bill_energy_component_brl
      // = total_amount_brl - public_lighting_brl (ver
      // intelligence/energy_engine.py::analyze_energy_cycle) — 420.71 - 30.21.
      bill_energy_component_brl: 390.5,
      health_score: 70,
      total_amount_brl: 420.71,
      public_lighting_brl: 30.21,
      tariff_with_taxes_brl_kwh: 0.85,
      tariff_without_taxes_brl_kwh: 0.6,
      credit_balance_kwh: 63.98,
      estimated_savings_brl: 120.4,
      savings_unavailable_reason: null,
    },
    diagnostics: [],
  },
  trend: null,
}

// Retorno do investimento indisponível (CAPEX nunca registrado) — resposta
// default de `GET /energy/financial-return/latest` para o módulo Financeiro.
// É justamente este estado (`unavailable_reason: 'INVESTMENT_NOT_REGISTERED'`)
// que faz `FinancialReturnSection` renderizar o formulário de cadastro de CAPEX
// (`CapexRegistrationForm`), exercitado pelo teste de submissão do módulo.
export const financialReturnUnavailablePayload = {
  plant_id: 'plant-1',
  investment_amount_brl: null,
  investment_recorded_on: null,
  commissioned_on: null,
  accumulated_savings_brl: null,
  average_monthly_savings_brl: null,
  cycles_counted: null,
  cycles_expected: null,
  roi_percent: null,
  net_gain_percent: null,
  investment_recovered: false,
  payback_projection_months: null,
  unavailable_reason: 'INVESTMENT_NOT_REGISTERED',
  payback_unavailable_reason: 'INVESTMENT_NOT_REGISTERED',
}

// Resposta de exemplo para `GET /energy/anomalies/latest` — usada pelo módulo
// Produção (`ProductionPage.test.tsx`, ADR-072 Etapa 4) e ainda por
// `DashboardPage.test.tsx`, que continua dependendo deste recurso só para
// `latestDataDate` (consumido pelo `HeroCard`). Dois dias, o mais recente
// (2026-07-30) com produção real abaixo do esperado (`ATTENTION`) — mesmos
// valores usados pelos dois arquivos de teste, que testam o mesmo contrato de
// resposta.
export const anomalyPayload = {
  plant_id: 'plant-1',
  days_analyzed: 3,
  current_streak_days: 2,
  worst_level: 'ATTENTION',
  // Cobre os 3 dias de `days_analyzed`, não só os 2 presentes em `daily`
  // abaixo (`intelligence/router.py::_serialize_anomalies`, `period.
  // start_date`/`end_date` — plano T7b, P2 "dados servidos e descartados").
  period: { start_date: '2026-07-28', end_date: '2026-07-30' },
  expected_unavailable_reason: null,
  // Sem irradiância neste fixture (ambos os dias com `irradiation_kwh_m2:
  // null`), então o backend também não teria como calcular rendimento —
  // `null` nos dois campos de rendimento do período é o mesmo estado real
  // que `GET /energy/anomalies/latest` devolveria (ver
  // `intelligence/anomaly_service.py::_compute_period_yield`). O limiar
  // continua presente mesmo assim: é política fixa, não dado derivado.
  period_yield_kwh_per_kwh_m2: null,
  yield_atypical_threshold_percent: '20',
  // Sem irradiância neste fixture, nenhum dia alimenta o rendimento
  // agregado (mesma razão do `null` acima, ver `PersistedAnomalySummary.
  // period_yield_sample_days`).
  period_yield_sample_days: 0,
  daily: [
    {
      date: '2026-07-29',
      actual_production_kwh: 38,
      expected_production_kwh: 44,
      level: 'ATTENTION',
      deviation_percent: -13.6,
      irradiation_kwh_m2: null,
      yield_kwh_per_kwh_m2: null,
      yield_deviation_from_median_percent: null,
      // Sem leitura de clima persistida neste fixture (mesma razão de
      // `irradiation_kwh_m2: null` acima) — indisponibilidade explícita, não
      // um `0` fabricado.
      temperature_mean_c: null,
    },
    {
      date: '2026-07-30',
      actual_production_kwh: 40,
      expected_production_kwh: 44,
      level: 'NORMAL',
      deviation_percent: -9,
      irradiation_kwh_m2: null,
      yield_kwh_per_kwh_m2: null,
      yield_deviation_from_median_percent: null,
      temperature_mean_c: null,
    },
  ],
}

// `/photovoltaic/summary` sem baseline sazonal (usina nova: produção real já
// é coletada, mas o primeiro ano de referência ainda não fechou) — usada pelo
// módulo Produção para provar que a busca de anomalias não depende deste
// resultado (ver `ProductionPage.test.tsx`, testes "histórico de produção não
// depende mais do baseline sazonal").
// `GET /maintenance/events` (ADR-107): uma limpeza no primeiro dia do
// histórico diário acima, já com o resultado medido.
export const maintenanceEventsPayload = {
  plant_id: singlePlant.id,
  before_days: 14,
  after_days: 7,
  normal_variation_percent: '15',
  events: [
    {
      id: '8b7f1c2e-4f0a-4c7b-9d65-3a1e2f4b5c6d',
      occurred_on: '2026-07-29',
      kind: 'CLEANING',
      note: 'lavou com água',
      source: 'TELEGRAM',
      effect: {
        status: 'IMPROVED',
        before_days_used: 14,
        after_days_used: 7,
        before_yield: '3.000',
        after_yield: '3.600',
        change_percent: '20.0',
        complete_on: '2026-08-05',
      },
    },
  ],
}

export const fallbackPhotovoltaicSummaryPayload = {
  plant_id: 'plant-1',
  performance: null,
  performance_unavailable_reason: 'NO_PERFORMANCE_RESULTS',
  baseline: null,
  baseline_unavailable_reason: 'REFERENCE_YEAR_INCOMPLETE',
  reference_complete_on: '2027-03-14',
  losses: null,
  losses_unavailable_reason: 'NO_LOSS_ASSESSMENTS',
  expected_daily_production_kwh: null,
  expected_daily_production_model_version: null,
  expected_daily_production_nature: null,
  expected_daily_production_unavailable_reason: 'REFERENCE_YEAR_INCOMPLETE',
}

// Histórico de produção por ciclo de faturamento (`GET /reports/monthly/history`,
// ver `lib/dashboard/monthly-history-contracts.ts`) — payload default de
// `fetchMonthlyProductionHistory` para o módulo Produção. 3 ciclos em ordem
// cronológica, o último com uma lacuna de telemetria (`missing_days: 3`) para
// exercitar o selo "dados parciais" no fluxo real do módulo.
export const monthlyHistoryPayload = {
  plant_id: 'plant-1',
  limit: 12,
  cycles_returned: 3,
  cycles: [
    {
      reference_month: '2026-03',
      bill_id: '33333333-3333-3333-3333-333333333333',
      status: 'STABLE',
      production_kwh: '980.00',
      cycle_start: '2026-02-15',
      cycle_end: '2026-03-16',
      grid_injection_kwh: '400',
      imported_kwh: '210',
      self_consumption_kwh: '580.00',
      grid_injection_basis: 'METER',
      distributor: 'EQUATORIAL_GO',
      utility_check: {
        verdict: 'UNVERIFIABLE',
        missing_credits_kwh: null,
        credits_available_kwh: null,
        credits_used_kwh: null,
        credit_balance_kwh: null,
        meter_export_kwh: '400',
        previous_balance_kwh: null,
        export_share_percent: '40.8',
        export_share_baseline_percent: null,
        reasons: ['NO_PREVIOUS_BILL'],
      },
      quality: { missing_days: 0, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 },
    },
    {
      reference_month: '2026-04',
      bill_id: '44444444-4444-4444-4444-444444444444',
      status: 'STABLE',
      production_kwh: '1050.00',
      cycle_start: '2026-03-17',
      cycle_end: '2026-04-15',
      grid_injection_kwh: '430',
      imported_kwh: '200',
      self_consumption_kwh: '620.00',
      grid_injection_basis: 'METER',
      distributor: 'EQUATORIAL_GO',
      utility_check: {
        verdict: 'OK',
        missing_credits_kwh: '0.00',
        credits_available_kwh: '620.00',
        credits_used_kwh: '200.00',
        credit_balance_kwh: '420.00',
        meter_export_kwh: '400',
        previous_balance_kwh: null,
        export_share_percent: '41.0',
        export_share_baseline_percent: null,
        reasons: [],
      },
      quality: { missing_days: 0, provisional_days: 1, incomplete_days: 0, unavailable_days: 0 },
    },
    {
      reference_month: '2026-05',
      bill_id: '55555555-5555-5555-5555-555555555555',
      status: 'STABLE',
      production_kwh: '500.00',
      cycle_start: '2026-04-16',
      cycle_end: '2026-05-15',
      grid_injection_kwh: '190',
      imported_kwh: '260',
      self_consumption_kwh: '310.00',
      grid_injection_basis: 'METER',
      distributor: 'EQUATORIAL_GO',
      utility_check: {
        verdict: 'OK',
        missing_credits_kwh: '0.00',
        credits_available_kwh: '610.00',
        credits_used_kwh: '260.00',
        credit_balance_kwh: '350.00',
        meter_export_kwh: '400',
        previous_balance_kwh: null,
        export_share_percent: '38.0',
        export_share_baseline_percent: null,
        reasons: [],
      },
      quality: { missing_days: 3, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 },
    },
  ],
}

// Histórico com os campos de dinheiro por ciclo (`savings_window` incluso),
// para a "conta, ciclo a ciclo" do módulo Dinheiro. Ordem do backend: do mais
// antigo ao mais novo.
export const cycleLedgerPayload = {
  plant_id: 'plant-1',
  limit: 12,
  cycles_returned: 2,
  cycles: [
    {
      reference_month: '2026-06',
      bill_id: '66666666-6666-6666-6666-666666666666',
      bill_total_amount_brl: '180.50',
      estimated_savings_brl: '250.10',
      savings_unavailable_reason: null,
      savings_tariff_source: 'DISTRIBUTOR_FULL_TARIFF',
      savings_gap_cause: null,
      report_created_at: '2026-07-20T15:00:00+00:00',
      is_commissioning_month: false,
      is_before_commissioning: false,
      superseded_by_rebilling: false,
    },
    {
      reference_month: '2026-07',
      bill_id: '77777777-7777-7777-7777-777777777777',
      bill_total_amount_brl: '210.00',
      estimated_savings_brl: '300.40',
      savings_unavailable_reason: null,
      savings_tariff_source: 'DISTRIBUTOR_FULL_TARIFF',
      savings_gap_cause: null,
      report_created_at: '2026-08-20T15:00:00+00:00',
      is_commissioning_month: false,
      is_before_commissioning: false,
      superseded_by_rebilling: false,
    },
  ],
  savings_window: {
    total_estimated_savings_brl: '550.50',
    cycles_in_window: 2,
    cycles_with_savings: 2,
    cycles_without_savings: 0,
    cycles_excluded_commissioning: 0,
    cycles_superseded_by_rebilling: 0,
    commissioning_known: true,
    first_reference_month: '2026-06',
    last_reference_month: '2026-07',
    cycles_with_bill_tariff: 0,
    cycles_with_outdated_or_partial: 0,
    total_bill_amount_brl: '390.50',
    cycles_with_bill_amount: 2,
  },
}

// Painel do investidor sem investimento cadastrado — resposta default de
// `GET /energy/investor/latest` (ADR-079) nos testes do módulo Financeiro.
export const investorUnavailablePayload = {
  plant_id: 'plant-1',
  unavailable_reason: 'INVESTMENT_NOT_REGISTERED',
  investment_brl: null,
  commissioned_month: null,
  months_since_commissioning: null,
  cycles_counted: 0,
  calculation_versions: [],
  includes_pre_correction_cycles: false,
  low_confidence_baseline: true,
  indices: { cdi_12m_per_year: null, ipca_12m_per_year: null, as_of_month: null, source: 'Banco Central do Brasil — SGS 4391 (CDI) e 433 (IPCA)' },
  realized: null,
  projection: null,
  premises: null,
}

// Cadastro da usina no formato de REDE (`GET /plants/{id}/setup`), completo e
// sem fatura pendente — a aba Início (ADR-083) o usa só para "Precisa de você".
// Testes de tarefa pendente sobrescrevem `completed`/`pending_bills`.
export const plantSetupCompletePayload = {
  plant_id: singlePlant.id,
  name: singlePlant.name,
  technical: {
    plant_id: singlePlant.id,
    dc_capacity_kwp: '4.680',
    ac_capacity_kw: '4.000',
    array_tilt_degrees: '25.00',
    array_azimuth_degrees: '270.00',
    module_technology: 'MONOCRYSTALLINE_SILICON',
    commissioned_on: '2024-08-01',
    devices: [{ device_id: 'd1', serial_number: 'INV-1', dc_capacity_kwp: null, ac_capacity_kw: null }],
  },
  latitude: '-17.740000',
  longitude: '-48.620000',
  financial: { plant_id: singlePlant.id, investment_amount_brl: '11200.00', investment_recorded_on: null },
  confirmed_bills: 25,
  pending_bills: 0,
  items: ['LOCATION', 'DC_CAPACITY', 'COMMISSIONED_ON', 'ORIENTATION', 'MODULE_TECHNOLOGY', 'INVESTMENT', 'CONFIRMED_BILL'].map(
    (key) => ({ key, done: true }),
  ),
  completed: 7,
  total: 7,
}

// Curva do dia (`GET /day-curve`): sino de 05:30 às 18:45, a cada 5 minutos,
// gerado aqui para o arquivo não carregar centenas de pontos literais.
function bellCurve(peak: number): [string, number][] {
  const points: [string, number][] = []
  for (let minute = 330; minute <= 1125; minute += 5) {
    const x = (minute - 727.5) / 397.5
    const label = `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`
    points.push([label, Math.round(Math.max(0, peak * (1 - x * x)))])
  }
  return points
}

export const dayCurvePayload = {
  plant_id: singlePlant.id,
  date: '2026-12-14',
  available_dates: ['2026-12-14', '2026-12-13'],
  devices: [
    { serial_number: 'NEP-A1', model_name: 'BDM-2000', energy_kwh: '10.512', day_energy_kwh: '10.4',
      coverage_percent: '101', peak_w: 1500, peak_at: '12:05',
      first_at: '05:30', last_at: '18:45', points: bellCurve(1500) },
    { serial_number: 'NEP-B2', model_name: 'BDM-2000', energy_kwh: '9.842', day_energy_kwh: '9.9',
      coverage_percent: '99', peak_w: 1400, peak_at: '12:05',
      first_at: '05:30', last_at: '18:45', points: bellCurve(1400) },
  ],
  missing_devices: [] as string[],
  total: { peak_w: 2900, peak_at: '12:05', points: bellCurve(2900) },
}
