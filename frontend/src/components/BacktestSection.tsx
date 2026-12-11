import { fetchBacktest } from "../lib/api";
import {
  parseBacktest,
  type BacktestMetrics,
  type BacktestResponse,
  type BacktestPeriod,
  type BacktestSeries,
  type BacktestTendency,
} from "../lib/dashboard/backtest-contracts";
import {
  formatCurrency,
  formatCycleLabel,
  formatNumber,
  toNumber,
} from "../lib/format";
import { usePlantResource } from "../hooks/usePlantResource";
import { Bullet } from "./charts/Bullet";
import { Sparkline } from "./charts/Sparkline";
import { Card } from "./Card";
import { RetryableError } from "./RetryableError";
import { SectionTitle } from "./SectionTitle";
import { SummaryTile, type SummaryTileTone } from "./SummaryTile";

// "Precisão das estimativas" (INT-014, ADR-103). Tudo vem pronto do backend:
// erro, percentuais e tendência. Aqui só se apresenta. Regras:
// - simulação retrospectiva e conferência de modelo têm rótulos próprios;
//   nenhuma das duas é chamada de "previsão registrada";
// - o que o sistema não sabe prever aparece como indisponível, com o motivo;
// - período fora da conta mostra por quê, nunca um erro zero.

const SERIES_META: Record<string, { title: string; subtitle: string }> = {
  production_kwh: {
    title: "Produção do ciclo",
    subtitle:
      "Simulação retrospectiva: sol de cada dia × rendimento dos 30 dias anteriores, comparada com o que o inversor mediu.",
  },
  savings_brl: {
    title: "Economia do ciclo",
    subtitle:
      "Simulação retrospectiva: média da economia dos 12 meses anteriores (regra do painel do investidor), comparada com a economia estimada do relatório do ciclo.",
  },
  bill_amount_brl: {
    title: "Valor da fatura",
    subtitle:
      "Conferência do modelo, não previsão: a fatura recalculada com as tarifas e as leituras do próprio ciclo, comparada com o valor cobrado.",
  },
};

const UNAVAILABLE_LABEL: Record<string, string> = {
  injected_kwh: "Energia injetada",
  consumption_kwh: "Consumo",
};

const EXCLUSION: Record<string, string> = {
  NO_PREDICTION: "Sem histórico anterior suficiente",
  NO_ACTUAL: "Sem valor apurado no relatório",
  LOW_DAY_COVERAGE: "Poucos dias comparáveis",
  COMMISSIONING_MONTH: "Mês da ligação, fora da conta",
};

const TENDENCY_LABEL: Record<BacktestTendency, string> = {
  OVERESTIMATES: "Superestima",
  UNDERESTIMATES: "Subestima",
  BALANCED: "Equilibrada",
  INSUFFICIENT_DATA: "Dados insuficientes",
};

const TENDENCY_TONE: Record<BacktestTendency, SummaryTileTone> = {
  OVERESTIMATES: "warning",
  UNDERESTIMATES: "warning",
  BALANCED: "success",
  INSUFFICIENT_DATA: "neutral",
};

// Últimos ciclos na tabela; as métricas cobrem todos os que vieram.
const VISIBLE_PERIODS = 12;

function amount(value: string | null, unit: BacktestSeries["unit"]): string {
  if (value === null) return "—";
  if (unit === "BRL") return formatCurrency(value);
  return `${formatNumber(toNumber(value), 1)} kWh`;
}

function signed(value: string | null, unit: BacktestSeries["unit"]): string {
  if (value === null) return "—";
  const sign = value.startsWith("-") ? "−" : toNumber(value) === 0 ? "" : "+";
  return `${sign}${amount(value.replace(/^-/, ""), unit)}`;
}

function percent(value: string | null): string {
  return value === null ? "—" : `${formatNumber(toNumber(value), 1)}%`;
}

function Indicators({
  metrics,
  unit,
}: {
  metrics: BacktestMetrics;
  unit: BacktestSeries["unit"];
}) {
  const tendency = TENDENCY_LABEL[metrics.tendency];
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <SummaryTile
        label="Erro médio absoluto"
        value={amount(metrics.mae, unit)}
        supportingText={`RMSE ${amount(metrics.rmse, unit)}`}
        tone="brand"
      />
      <SummaryTile
        label="Erro percentual médio"
        value={percent(metrics.mapePercent)}
        supportingText={
          metrics.mapeZeroActualExcluded > 0
            ? `MAPE; ${metrics.mapeZeroActualExcluded} ciclo(s) com real zero fora`
            : "MAPE"
        }
        tone="brand"
      />
      <SummaryTile
        label="Erro ponderado"
        value={percent(metrics.wapePercent)}
        supportingText="WAPE, pesa pelos valores reais"
        tone="brand"
      />
      <SummaryTile
        label="Tendência"
        value={
          metrics.tendency === "OVERESTIMATES" ||
          metrics.tendency === "UNDERESTIMATES"
            ? `${tendency} ${percent(metrics.biasPercent?.replace(/^-/, "") ?? null)}`
            : tendency
        }
        supportingText={`${metrics.validPeriods} ciclo(s) válido(s) · viés ${signed(metrics.bias, unit)}`}
        tone={TENDENCY_TONE[metrics.tendency]}
      />
    </div>
  );
}

// Erro do ciclo. Em tela estreita vai abaixo da barra (na mesma célula), para
// não ficar escondido numa rolagem lateral sem aviso; a partir de `sm` ocupa a
// própria coluna. `hidden` tira a cópia inativa da árvore de acessibilidade.
function ErrorDetail({
  period,
  series,
  errorScale,
}: {
  period: BacktestPeriod;
  series: BacktestSeries;
  errorScale: number;
}) {
  const errorPercent = toNumber(period.errorPercent);
  const reason = period.exclusionReason
    ? (EXCLUSION[period.exclusionReason] ?? period.exclusionReason)
    : null;
  const coverage =
    period.evaluatedDays !== null && period.cycleDays !== null
      ? `${period.evaluatedDays} de ${period.cycleDays} dias comparados`
      : null;
  return period.included ? (
    <>
      <Sparkline
        percentDelta={errorPercent}
        maxAbsPercent={errorScale}
        label={
          errorPercent !== null && errorPercent > 0
            ? "Estimou acima"
            : "Estimou abaixo"
        }
      />
      <span className="mt-1 block text-xs text-gray-500">
        {signed(period.error, series.unit)} ({percent(period.errorPercent)})
        {coverage ? ` · ${coverage}` : ""}
      </span>
    </>
  ) : (
    <span className="text-xs text-gray-500">
      {reason}
      {coverage ? ` · ${coverage}` : ""}
    </span>
  );
}

function PeriodRow({
  period,
  series,
  scaleMax,
  errorScale,
}: {
  period: BacktestPeriod;
  series: BacktestSeries;
  scaleMax: number;
  errorScale: number;
}) {
  const actual = toNumber(period.actual);
  const predicted = toNumber(period.predicted);
  return (
    <tr className="border-t border-[var(--color-border)] align-top">
      <th
        scope="row"
        className="py-2 pr-3 text-left text-sm font-medium text-ink"
      >
        {formatCycleLabel(period.referenceMonth)}
      </th>
      <td className="py-2 pr-3 text-sm">
        {actual !== null ? (
          <Bullet
            value={actual}
            target={predicted}
            max={scaleMax}
            targetLabel="estimado"
            deviationPercent={null}
            valueFormatter={(n) => amount(String(n), series.unit)}
            label={`Real ${amount(period.actual, series.unit)} · estimado ${amount(period.predicted, series.unit)}`}
          />
        ) : (
          <span className="text-gray-500">
            Real {amount(period.actual, series.unit)}
          </span>
        )}
        <div className="mt-2 sm:hidden">
          <ErrorDetail
            period={period}
            series={series}
            errorScale={errorScale}
          />
        </div>
      </td>
      <td className="hidden py-2 text-sm sm:table-cell">
        <ErrorDetail period={period} series={series} errorScale={errorScale} />
      </td>
    </tr>
  );
}

function SeriesCard({ series }: { series: BacktestSeries }) {
  const meta = SERIES_META[series.key];
  const periods = series.periods.slice(-VISIBLE_PERIODS);
  const values = periods
    .flatMap((p) => [toNumber(p.actual), toNumber(p.predicted)])
    .filter((n): n is number => n !== null && Number.isFinite(n));
  const scaleMax = Math.max(1, ...values) * 1.1;
  const errors = periods.map((p) => Math.abs(toNumber(p.errorPercent) ?? 0));
  const errorScale = Math.max(10, ...errors) * 1.2;
  return (
    <Card className="flex flex-col gap-4">
      <div>
        <h3 className="text-base font-semibold text-ink">
          {meta?.title ?? series.key}
        </h3>
        <p className="mt-1 text-sm text-gray-500">{meta?.subtitle}</p>
        {series.actualNature === "ESTIMATED" && (
          <p className="mt-1 text-xs text-gray-500">
            O valor "real" da economia também é uma estimativa: conta sem a
            usina menos o valor cobrado.
          </p>
        )}
      </div>
      {series.metrics && (
        <Indicators metrics={series.metrics} unit={series.unit} />
      )}
      {series.metrics?.tendency === "INSUFFICIENT_DATA" && (
        <p className="text-sm text-gray-600" role="note">
          Dados insuficientes: são necessários ao menos 3 ciclos comparáveis
          para indicar uma tendência.
        </p>
      )}
      {periods.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full sm:min-w-[32rem]">
            <caption className="sr-only">
              {meta?.title}: valor real, estimado e erro por ciclo de
              faturamento
            </caption>
            <thead>
              <tr className="text-left text-xs text-gray-500">
                <th scope="col" className="pb-1 pr-3 font-medium">
                  Ciclo
                </th>
                <th scope="col" className="pb-1 pr-3 font-medium">
                  Real × estimado<span className="sm:hidden"> · erro</span>
                </th>
                <th
                  scope="col"
                  className="hidden pb-1 font-medium sm:table-cell"
                >
                  Erro
                </th>
              </tr>
            </thead>
            <tbody>
              {periods.map((period) => (
                <PeriodRow
                  key={period.referenceMonth}
                  period={period}
                  series={series}
                  scaleMax={scaleMax}
                  errorScale={errorScale}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-gray-500">
          Nenhum ciclo encerrado com fatura confirmada ainda.
        </p>
      )}
    </Card>
  );
}

export function BacktestSection({ plantId }: { plantId: string }) {
  const resource = usePlantResource({
    plantId,
    fetcher: fetchBacktest,
    parse: parseBacktest,
    errorMessage: "Erro ao buscar a precisão das estimativas.",
  });

  if (resource.status === "error") {
    return (
      <RetryableError
        message={resource.error ?? "Erro ao buscar a precisão das estimativas."}
        onRetry={resource.refetch}
        className="mb-6"
      />
    );
  }
  const data = resource.data;
  if (data === null) {
    return (
      <div
        className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]"
        aria-hidden="true"
      />
    );
  }
  return <BacktestContent data={data} />;
}

// Conteúdo separado da leitura: testável sem rede (mesmo padrão de `ExpansionContent`).
export function BacktestContent({ data }: { data: BacktestResponse }) {
  const available = data.series.filter(
    (series) => series.nature !== "UNAVAILABLE",
  );
  const unavailable = data.series.filter(
    (series) => series.nature === "UNAVAILABLE",
  );
  return (
    <section
      className="mb-6 flex flex-col gap-4"
      aria-labelledby="backtest-title"
    >
      <div>
        <SectionTitle as="h2" id="backtest-title">
          Precisão das estimativas
        </SectionTitle>
        <p className="text-sm text-gray-500">
          Quanto os métodos do MPlacas teriam errado nos ciclos já fechados,
          usando só o que se sabia antes de cada período. Diagnóstico apenas:
          nada é recalibrado automaticamente.
        </p>
      </div>
      {available.map((series) => (
        <SeriesCard key={series.key} series={series} />
      ))}
      {unavailable.length > 0 && (
        <p className="text-sm text-gray-500">
          Sem estimativa para comparar:{" "}
          {unavailable
            .map((series) => UNAVAILABLE_LABEL[series.key] ?? series.key)
            .join(" e ")}
          . O MPlacas não tem método que preveja essas grandezas, e nenhum
          número é inventado para preencher.
        </p>
      )}
    </section>
  );
}
