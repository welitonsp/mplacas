// Fixture sintética de `GET /energy/forecast/latest` (INT-014, ADR-104) para as
// capturas e a guarda de rolagem. Números inventados para teste, nunca dados
// de cliente: ciclo de 31 dias, 11 medidos, 16 pela previsão do tempo.

function scenario(production: string, injected: string, balance: string, bill: string) {
  return {
    production_kwh: production,
    injected_kwh: injected,
    grid_consumption_kwh: '310.000',
    compensated_kwh: '310.000',
    credit_balance_end_kwh: balance,
    shortfall_kwh: '0.000',
    bill_estimate_brl: bill,
  }
}

export const forecastAvailablePayload = {
  plant_id: 'plant-1',
  model_version: 'INT_014_FORECAST_V1',
  nature: 'ESTIMATED',
  available: true,
  unavailable_reasons: [],
  reference_month: '2026-11',
  cycle_start: '2026-11-21',
  expected_reading_date: '2026-12-21',
  cycle_days: 31,
  days_by_source: { MEASURED: 11, OBSERVED_WEATHER: 0, FORECAST_WEATHER: 16, CLIMATOLOGY: 4, RECENT_WEATHER: 0 },
  yield_kwh_per_kwh_m2: '2.410',
  yield_reference_days: 30,
  export_fraction: '0.6200',
  export_reference_cycles: 3,
  consumption_method: 'SEASONAL_WITH_TREND',
  grid_daily_kwh: '10.000',
  credit_balance_start_kwh: '1240.000',
  bill_estimate_unavailable_reason: null,
  wire_b_tariff_used_brl_kwh: '0.1180',
  scenarios: {
    pessimistic: scenario('512.000', '317.440', '1247.440', '98.70'),
    likely: scenario('561.000', '347.820', '1277.820', '98.70'),
    optimistic: scenario('604.000', '374.480', '1304.480', '98.70'),
  },
  warnings: [],
  weather_attribution: { name: 'Open-Meteo', url: 'https://open-meteo.com/', license: 'CC BY 4.0' },
}

export const forecastUnavailablePayload = {
  ...forecastAvailablePayload,
  available: false,
  unavailable_reasons: ['INSUFFICIENT_BILLS'],
  cycle_start: null,
  expected_reading_date: null,
  cycle_days: null,
  days_by_source: {},
  scenarios: { pessimistic: null, likely: null, optimistic: null },
}
