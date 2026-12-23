import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ForecastContent } from "./NextBillForecastSection";
import { parseNextBillForecast } from "../lib/dashboard/forecast-contracts";

function scenario(overrides: Record<string, unknown> = {}) {
  return {
    production_kwh: "417.000",
    injected_kwh: "250.200",
    grid_consumption_kwh: "300.000",
    compensated_kwh: "300.000",
    credit_balance_end_kwh: "950.200",
    shortfall_kwh: "0.000",
    bill_estimate_brl: "112.40",
    ...overrides,
  };
}

const attribution = { name: "Open-Meteo", url: "https://open-meteo.com/", license: "CC BY 4.0" };

const payload = {
  plant_id: "p",
  model_version: "INT_014_FORECAST_V2",
  nature: "ESTIMATED",
  available: true,
  unavailable_reasons: [],
  reference_month: "2026-07",
  cycle_start: "2026-07-01",
  expected_reading_date: "2026-07-31",
  cycle_days: 31,
  days_by_source: { MEASURED: 11, FORECAST_WEATHER: 16, CLIMATOLOGY: 4, OBSERVED_WEATHER: 0 },
  yield_kwh_per_kwh_m2: "2.500",
  yield_reference_days: 30,
  export_fraction: "0.6000",
  export_reference_cycles: 3,
  consumption_method: "RECENT_AVERAGE",
  grid_daily_kwh: "9.677",
  credit_balance_start_kwh: "1000.000",
  bill_estimate_unavailable_reason: null,
  wire_b_tariff_used_brl_kwh: "0.12",
  scenarios: {
    pessimistic: scenario({ production_kwh: "380.000", bill_estimate_brl: "118.90" }),
    likely: scenario(),
    optimistic: scenario({ production_kwh: "450.000", bill_estimate_brl: "108.10" }),
  },
  warnings: ["CREDITS_EXPIRING"],
  weather_attribution: attribution,
};

describe("parseNextBillForecast", () => {
  it("mantém os números como texto e lê os cenários", () => {
    const forecast = parseNextBillForecast(payload);
    expect(forecast.available).toBe(true);
    expect(forecast.scenarios.likely?.productionKwh).toBe("417.000");
    expect(forecast.daysBySource.MEASURED).toBe(11);
    expect(forecast.weatherAttribution.name).toBe("Open-Meteo");
  });

  it("recusa número fora de texto e link sem https", () => {
    expect(() =>
      parseNextBillForecast({ ...payload, scenarios: { likely: scenario({ production_kwh: 417 }) } }),
    ).toThrow(/production_kwh/);
    expect(() =>
      parseNextBillForecast({ ...payload, weather_attribution: { ...attribution, url: "http://x" } }),
    ).toThrow(/weather_attribution/);
    expect(() => parseNextBillForecast({ ...payload, available: "sim" })).toThrow(/available/);
  });

  it("aceita previsão indisponível sem cenários", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      available: false,
      unavailable_reasons: ["INSUFFICIENT_BILLS"],
      scenarios: { pessimistic: null, likely: null, optimistic: null },
      days_by_source: {},
    });
    expect(forecast.scenarios.likely).toBeNull();
    expect(forecast.unavailableReasons).toEqual(["INSUFFICIENT_BILLS"]);
  });
});

describe("ForecastContent", () => {
  it("mostra kWh, créditos e a conta como estimativa", () => {
    render(<ForecastContent forecast={parseNextBillForecast(payload)} />);
    expect(screen.getByText("Geração prevista no ciclo")).toBeInTheDocument();
    expect(screen.getByText(/417\s*kWh/)).toBeInTheDocument();
    expect(screen.getByText(/de 380\s*kWh a 450\s*kWh/)).toBeInTheDocument();
    expect(screen.getByText(/Créditos hoje: 1\.000\s*kWh/)).toBeInTheDocument();
    expect(screen.getByText(/estimativa: de R\$\s*108,10 a R\$\s*118,90/)).toBeInTheDocument();
    expect(screen.getByText(/créditos vence nos próximos 30 dias/)).toBeInTheDocument();
    expect(screen.getByText("11 dias medidos pelo inversor")).toBeInTheDocument();
    expect(screen.getByText("16 dias pela previsão do tempo")).toBeInTheDocument();
    expect(screen.queryByText(/pelo sol já observado/)).not.toBeInTheDocument();
  });

  it("avisa quando os créditos não cobrem o consumo", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      scenarios: { ...payload.scenarios, likely: scenario({ shortfall_kwh: "42.000", credit_balance_end_kwh: "0.000" }) },
    });
    render(<ForecastContent forecast={forecast} />);
    expect(screen.getByText(/faltam 42\s*kWh de crédito/)).toBeInTheDocument();
  });

  it("mostra a faixa de créditos e o risco do pior cenário", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      scenarios: {
        pessimistic: scenario({ shortfall_kwh: "15.000", credit_balance_end_kwh: "0.000" }),
        likely: scenario({ credit_balance_end_kwh: "120.000" }),
        optimistic: scenario({ credit_balance_end_kwh: "260.000" }),
      },
    });
    render(<ForecastContent forecast={forecast} />);
    expect(screen.getByText(/no pior cenário, faltam 15\s*kWh/)).toBeInTheDocument();
  });

  it("mostra a faixa de créditos quando nenhum cenário zera", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      scenarios: {
        pessimistic: scenario({ credit_balance_end_kwh: "900.000" }),
        likely: scenario(),
        optimistic: scenario({ credit_balance_end_kwh: "1010.000" }),
      },
    });
    render(<ForecastContent forecast={forecast} />);
    expect(screen.getByText(/de 900\s*kWh a 1\.010\s*kWh/)).toBeInTheDocument();
  });

  it("explica por que o valor em reais ficou de fora", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      bill_estimate_unavailable_reason: "WIRE_B_MISSING",
      scenarios: {
        pessimistic: scenario({ bill_estimate_brl: null }),
        likely: scenario({ bill_estimate_brl: null }),
        optimistic: scenario({ bill_estimate_brl: null }),
      },
    });
    render(<ForecastContent forecast={forecast} />);
    expect(screen.getByText("sem valor em reais")).toBeInTheDocument();
    expect(screen.getByText(/não traz o Fio B/)).toBeInTheDocument();
  });

  it("explica o rateio quando a previsão fica indisponível", () => {
    const forecast = parseNextBillForecast({
      ...payload,
      available: false,
      unavailable_reasons: ["SHARE_NOT_CONFIRMED"],
      scenarios: { pessimistic: null, likely: null, optimistic: null },
    });
    render(<ForecastContent forecast={forecast} />);
    expect(screen.getByText("Ainda não dá para prever a próxima fatura.")).toBeInTheDocument();
    expect(screen.getByText(/100% da geração fica nesta unidade/)).toBeInTheDocument();
  });
});
