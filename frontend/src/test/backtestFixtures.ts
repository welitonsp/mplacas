// Fixture sintética de `GET /energy/backtest/latest` (INT-014, ADR-103) para as
// capturas e a guarda de rolagem. Números inventados para teste, nunca dados
// de cliente: seis ciclos de produção (um fora por cobertura baixa), economia
// com histórico curto e conferência do modelo de fatura.

function period(month: string, predicted: string | null, actual: string | null, extra: Record<string, unknown> = {}) {
  const included = predicted !== null && actual !== null
  const error = included ? (Number(predicted) - Number(actual)).toFixed(3) : null
  const errorPercent =
    included && Number(actual) !== 0 ? ((Number(error) / Math.abs(Number(actual))) * 100).toFixed(2) : null
  return {
    reference_month: month,
    bill_id: null,
    predicted,
    actual,
    error,
    error_percent: errorPercent,
    included,
    exclusion_reason: included ? null : 'NO_PREDICTION',
    evaluated_days: null,
    cycle_days: null,
    reference_count: null,
    lineage_inputs_sha256: null,
    ...extra,
  }
}

export const backtestAvailablePayload = {
  plant_id: 'plant-1',
  model_version: 'INT_014_V1',
  cycles_evaluated: 6,
  series: [
    {
      key: 'production_kwh',
      unit: 'kWh',
      nature: 'RETROSPECTIVE_SIMULATION',
      method: 'ADR_082_YIELD_PRIOR_30_DAYS',
      actual_nature: 'MEASURED',
      unavailable_reason: null,
      periods: [
        period('2026-04', '472.300', '455.100', { evaluated_days: 29, cycle_days: 30, reference_count: 30 }),
        period('2026-05', '431.900', '440.200', { evaluated_days: 31, cycle_days: 31, reference_count: 30 }),
        period('2026-06', '398.400', '386.000', { evaluated_days: 30, cycle_days: 30, reference_count: 30 }),
        period('2026-07', '120.100', '118.700', {
          evaluated_days: 9,
          cycle_days: 31,
          reference_count: 12,
          included: false,
          exclusion_reason: 'LOW_DAY_COVERAGE',
          error: null,
          error_percent: null,
        }),
        period('2026-08', '455.600', '448.300', { evaluated_days: 31, cycle_days: 31, reference_count: 30 }),
        period('2026-09', '470.200', '462.900', { evaluated_days: 29, cycle_days: 30, reference_count: 30 }),
      ],
      metrics: {
        valid_periods: 5,
        mae: '10.540',
        rmse: '11.022',
        mape_percent: '2.40',
        mape_zero_actual_excluded: 0,
        wape_percent: '2.41',
        bias: '7.180',
        bias_percent: '1.64',
        tendency: 'BALANCED',
      },
    },
    {
      key: 'injected_kwh',
      unit: 'kWh',
      nature: 'UNAVAILABLE',
      method: null,
      actual_nature: null,
      unavailable_reason: 'NO_FORECAST_METHOD',
      periods: [],
      metrics: null,
    },
    {
      key: 'consumption_kwh',
      unit: 'kWh',
      nature: 'UNAVAILABLE',
      method: null,
      actual_nature: null,
      unavailable_reason: 'NO_FORECAST_METHOD',
      periods: [],
      metrics: null,
    },
    {
      key: 'savings_brl',
      unit: 'BRL',
      nature: 'RETROSPECTIVE_SIMULATION',
      method: 'ADR_079_RECENT_AVERAGE',
      actual_nature: 'ESTIMATED',
      unavailable_reason: null,
      periods: [
        period('2026-07', null, '268.40'),
        period('2026-08', '268.40', '281.10', { reference_count: 1 }),
      ],
      metrics: {
        valid_periods: 1,
        mae: '12.70',
        rmse: '12.70',
        mape_percent: '4.52',
        mape_zero_actual_excluded: 0,
        wape_percent: '4.52',
        bias: '-12.70',
        bias_percent: '-4.52',
        tendency: 'INSUFFICIENT_DATA',
      },
    },
    {
      key: 'bill_amount_brl',
      unit: 'BRL',
      nature: 'MODEL_RECONCILIATION',
      method: 'ADR_078_MODELED_BILL',
      actual_nature: 'MEASURED',
      unavailable_reason: null,
      periods: [
        period('2026-08', '71.04', '70.22'),
        period('2026-09', '69.80', '70.22'),
        period('2026-10', '73.10', '72.95'),
      ],
      metrics: {
        valid_periods: 3,
        mae: '0.47',
        rmse: '0.54',
        mape_percent: '0.66',
        mape_zero_actual_excluded: 0,
        wape_percent: '0.66',
        bias: '0.18',
        bias_percent: '0.25',
        tendency: 'BALANCED',
      },
    },
  ],
}
