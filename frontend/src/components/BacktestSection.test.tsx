import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { BacktestContent } from "./BacktestSection";
import { parseBacktest } from "../lib/dashboard/backtest-contracts";

function period(month: string, overrides: Record<string, unknown> = {}) {
  return {
    reference_month: month,
    bill_id: null,
    predicted: "110.000",
    actual: "100.000",
    error: "10.000",
    error_percent: "10.00",
    included: true,
    exclusion_reason: null,
    evaluated_days: 30,
    cycle_days: 31,
    reference_count: 30,
    lineage_inputs_sha256: null,
    ...overrides,
  };
}

const metrics = {
  valid_periods: 3,
  mae: "40.000",
  rmse: "58.310",
  mape_percent: "10.00",
  mape_zero_actual_excluded: 1,
  wape_percent: "60.00",
  bias: "33.333",
  bias_percent: "50.00",
  tendency: "OVERESTIMATES",
};

const payload = {
  plant_id: "p",
  model_version: "INT_014_V1",
  cycles_evaluated: 3,
  series: [
    {
      key: "production_kwh",
      unit: "kWh",
      nature: "RETROSPECTIVE_SIMULATION",
      method: "ADR_082_YIELD_PRIOR_30_DAYS",
      actual_nature: "MEASURED",
      unavailable_reason: null,
      periods: [
        period("2026-03"),
        period("2026-04", {
          included: false,
          exclusion_reason: "LOW_DAY_COVERAGE",
          error: null,
          error_percent: null,
          evaluated_days: 9,
        }),
      ],
      metrics,
    },
    {
      key: "injected_kwh",
      unit: "kWh",
      nature: "UNAVAILABLE",
      method: null,
      actual_nature: null,
      unavailable_reason: "NO_FORECAST_METHOD",
      periods: [],
      metrics: null,
    },
    {
      key: "consumption_kwh",
      unit: "kWh",
      nature: "UNAVAILABLE",
      method: null,
      actual_nature: null,
      unavailable_reason: "NO_FORECAST_METHOD",
      periods: [],
      metrics: null,
    },
    {
      key: "savings_brl",
      unit: "BRL",
      nature: "RETROSPECTIVE_SIMULATION",
      method: "ADR_079_RECENT_AVERAGE",
      actual_nature: "ESTIMATED",
      unavailable_reason: null,
      periods: [
        period("2026-03", {
          predicted: null,
          actual: "120.00",
          error: null,
          error_percent: null,
          included: false,
          exclusion_reason: "NO_PREDICTION",
          evaluated_days: null,
          cycle_days: null,
        }),
      ],
      metrics: {
        ...metrics,
        valid_periods: 0,
        tendency: "INSUFFICIENT_DATA",
        mae: null,
        bias: null,
      },
    },
    {
      key: "bill_amount_brl",
      unit: "BRL",
      nature: "MODEL_RECONCILIATION",
      method: "ADR_078_MODELED_BILL",
      actual_nature: "MEASURED",
      unavailable_reason: null,
      periods: [],
      metrics: { ...metrics, valid_periods: 0, tendency: "INSUFFICIENT_DATA" },
    },
  ],
};

describe("BacktestContent", () => {
  it("shows consolidated indicators and the tendency the backend computed", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    expect(
      screen.getByRole("heading", { name: "Precisão das estimativas" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Superestima 50%").length).toBeGreaterThan(0);
    expect(
      screen.getAllByText("MAPE; 1 ciclo(s) com real zero fora").length,
    ).toBeGreaterThan(0);
  });

  it("labels the bill comparison as a model check, never a forecast", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    expect(
      screen.getByText(/Conferência do modelo, não previsão/),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/Simulação retrospectiva/).length).toBe(2);
  });

  it("explains excluded cycles instead of showing a zero error", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    const table = screen.getByRole("table", { name: /Produção do ciclo/ });
    // Duas cópias por responsividade (só uma é exibida por vez; ver o teste de layout).
    expect(
      within(table).getAllByText(
        /Poucos dias comparáveis · 9 de 31 dias comparados/,
      ),
    ).toHaveLength(2);
    expect(
      screen.getAllByText(/Sem histórico anterior suficiente/),
    ).toHaveLength(2);
  });

  // Captura móvel do #362: com a tabela em largura mínima fixa, a coluna de erro
  // ficava fora da tela, numa rolagem lateral sem aviso. Em tela estreita o erro
  // vai abaixo da barra; a coluna própria só existe a partir de `sm`.
  it("keeps the error visible on narrow screens instead of a hidden third column", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    const table = screen.getByRole("table", { name: /Produção do ciclo/ });
    expect(table.className).not.toMatch(/(^|\s)min-w-/);
    expect(table.className).toMatch(/sm:min-w-/);
    const copies = within(table).getAllByText(
      /Poucos dias comparáveis · 9 de 31 dias comparados/,
    );
    const narrow = copies.filter((el) => el.closest(".sm\\:hidden"));
    const wide = copies.filter((el) =>
      el.closest("td")?.classList.contains("sm:table-cell"),
    );
    expect(narrow).toHaveLength(1);
    expect(wide).toHaveLength(1);
    expect(wide[0].closest("td")?.classList.contains("hidden")).toBe(true);
    const errorHeader = within(table).getByRole("columnheader", {
      name: "Erro",
    });
    expect(errorHeader.classList.contains("hidden")).toBe(true);
  });

  it("flags insufficient data and quantities with no forecast method", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    expect(
      screen.getAllByText(
        /Dados insuficientes: são necessários ao menos 3 ciclos/,
      ).length,
    ).toBe(2);
    expect(
      screen.getByText(
        /Sem estimativa para comparar: Energia injetada e Consumo/,
      ),
    ).toBeInTheDocument();
  });

  it("marks the realized savings as an estimate", () => {
    render(<BacktestContent data={parseBacktest(payload)} />);

    expect(
      screen.getByText(/O valor "real" da economia também é uma estimativa/),
    ).toBeInTheDocument();
  });
});

describe("parseBacktest", () => {
  it("rejects malformed payloads", () => {
    expect(() => parseBacktest(null)).toThrow("Resposta inválida da API");
    expect(() =>
      parseBacktest({
        ...payload,
        series: [{ ...payload.series[0], unit: "MWh" }],
      }),
    ).toThrow("unit");
    expect(() =>
      parseBacktest({
        ...payload,
        series: [
          { ...payload.series[0], metrics: { ...metrics, tendency: "X" } },
        ],
      }),
    ).toThrow("tendency");
    expect(() =>
      parseBacktest({
        ...payload,
        series: [
          { ...payload.series[0], periods: [{ reference_month: "2026-01" }] },
        ],
      }),
    ).toThrow("included");
  });

  it("keeps decimals as text and null metrics as null", () => {
    const parsed = parseBacktest(payload);

    expect(parsed.series[0].metrics?.mae).toBe("40.000");
    expect(parsed.series[1].metrics).toBeNull();
    expect(parsed.series[0].periods[1].exclusionReason).toBe(
      "LOW_DAY_COVERAGE",
    );
  });
});
