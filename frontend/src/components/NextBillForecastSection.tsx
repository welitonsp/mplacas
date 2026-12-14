import { useEffect } from 'react'
import { fetchNextBillForecast } from '../lib/api'
import {
  parseNextBillForecast,
  type ForecastScenario,
  type NextBillForecast,
} from '../lib/dashboard/forecast-contracts'
import { formatCurrency, formatFullDate, formatNumber, formatShortDate, toNumber } from '../lib/format'
import { usePlantResource } from '../hooks/usePlantResource'
import { RetryableError } from './RetryableError'
import { SectionTitle } from './SectionTitle'
import { SummaryTile } from './SummaryTile'

// Próxima fatura (INT-014, ADR-104). Tudo vem pronto do backend; aqui só se
// apresenta. kWh e créditos são os números principais; o valor em reais é
// sempre "estimativa", com a tarifa da última fatura. A previsão do tempo vem
// do Open-Meteo, citado na tela como pede a licença (CC BY 4.0).

const UNAVAILABLE: Record<string, string> = {
  INSUFFICIENT_BILLS: 'Precisamos de pelo menos 3 faturas confirmadas para prever a próxima.',
  SHARE_NOT_CONFIRMED:
    'A fatura não confirma que 100% da geração fica nesta unidade (rateio). Com outras unidades no rateio, a conta teria de somar todas.',
  LATEST_BILL_MISSING:
    'A leitura do medidor passou há mais de 15 dias. Importe a fatura mais recente em Faturas para prever a seguinte.',
  CYCLE_NOT_STARTED: 'O próximo ciclo de leitura ainda não começou.',
  INSUFFICIENT_YIELD_REFERENCE:
    'Faltam dias com a geração medida nos últimos 90 dias para saber quanto a usina rende com o sol.',
  NO_EXPORT_REFERENCE: 'As faturas recentes não trazem quanto da geração foi enviada à rede.',
  WEATHER_UNKNOWN_DAYS: 'Faltam dados de sol para alguns dias do ciclo.',
}

const BILL_UNAVAILABLE: Record<string, string> = {
  TARIFF_MISSING: 'O último ciclo não tem a tarifa da economia; sem ela, o valor em reais fica de fora.',
  WIRE_B_MISSING: 'A fatura não traz o Fio B; o valor em reais fica de fora.',
  WIRE_B_TRANSITION_UNKNOWN:
    'A regra do Fio B para o ano da leitura ainda não foi definida pela ANEEL; o valor em reais fica de fora.',
}

const WARNINGS: Record<string, string> = {
  EXPECTED_READING_PASSED: 'A data prevista da leitura já passou; a previsão vale até a fatura nova chegar.',
  WIRE_B_SHARE_ADJUSTED: 'O Fio B foi ajustado para a fatia do ano da leitura (Lei 14.300).',
  CLIMATOLOGY_UNAVAILABLE_RECENT_WEATHER_USED:
    'Sem histórico de sol desta época do ano; os dias sem previsão usam a média dos últimos 30 dias.',
  WEATHER_FORECAST_UNAVAILABLE:
    'A previsão do tempo não respondeu agora; os próximos dias usam a média de sol da época.',
  CONSUMPTION_NOT_SEASONAL:
    'Ainda não há fatura do mesmo mês do ano passado; o consumo previsto segue a média das últimas faturas.',
  CREDITS_EXPIRING: 'Parte dos seus créditos vence nos próximos 30 dias.',
}

const DAY_SOURCES: [string, string][] = [
  ['MEASURED', 'medidos pelo inversor'],
  ['OBSERVED_WEATHER', 'pelo sol já observado'],
  ['FORECAST_WEATHER', 'pela previsão do tempo'],
  ['CLIMATOLOGY', 'pela média de sol da época'],
  ['RECENT_WEATHER', 'pela média de sol dos últimos 30 dias'],
]

const kwh = (value: string | null) => {
  const numeric = toNumber(value)
  return numeric == null ? '—' : `${formatNumber(numeric, 0)} kWh`
}

// Faixa entre o cenário pessimista e o otimista, na ordem crescente.
function range(
  low: ForecastScenario | null,
  high: ForecastScenario | null,
  pick: (scenario: ForecastScenario) => string | null,
  format: (value: string | null) => string,
): string | null {
  const a = low ? pick(low) : null
  const b = high ? pick(high) : null
  if (a === null || b === null) return null
  const [first, last] = (toNumber(a) ?? 0) <= (toNumber(b) ?? 0) ? [a, b] : [b, a]
  return first === last ? format(first) : `de ${format(first)} a ${format(last)}`
}

export function ForecastContent({ forecast }: { forecast: NextBillForecast }) {
  const { pessimistic, likely, optimistic } = forecast.scenarios
  if (!forecast.available || likely === null) {
    const reasons = forecast.unavailableReasons.length > 0 ? forecast.unavailableReasons : ['']
    return (
      <div className="rounded-[var(--radius-card)] border border-dashed border-[var(--color-border)] bg-[var(--color-surface)] p-4 text-sm leading-6 text-[var(--color-text-secondary)] sm:p-5">
        <p className="font-medium text-[var(--color-text-primary)]">Ainda não dá para prever a próxima fatura.</p>
        <ul className="mt-1 space-y-1">
          {reasons.map((reason) => (
            <li key={reason}>{UNAVAILABLE[reason] ?? 'Faltam dados para a previsão.'}</li>
          ))}
        </ul>
      </div>
    )
  }

  const shortfall = toNumber(likely.shortfallKwh) ?? 0
  // O pior cenário pode zerar os créditos mesmo quando o provável não zera.
  const worstShortfall = toNumber(pessimistic?.shortfallKwh ?? null) ?? 0
  const creditRange = range(pessimistic, optimistic, (s) => s.creditBalanceEndKwh, kwh)
  const creditNote =
    shortfall > 0
      ? `faltam ${kwh(likely.shortfallKwh)} de crédito`
      : worstShortfall > 0
        ? `no pior cenário, faltam ${kwh(pessimistic?.shortfallKwh ?? null)}`
        : (creditRange ?? 'cenário provável')
  const bill = likely.billEstimateBrl
  const billRange = range(pessimistic, optimistic, (s) => s.billEstimateBrl, formatCurrency)
  const days = DAY_SOURCES.filter(([key]) => (forecast.daysBySource[key] ?? 0) > 0)
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <SummaryTile
          label="Geração prevista no ciclo"
          value={kwh(likely.productionKwh)}
          supportingText={range(pessimistic, optimistic, (s) => s.productionKwh, kwh) ?? 'cenário provável'}
          tone="brand"
        />
        <SummaryTile
          label="Créditos ao fim do ciclo"
          value={kwh(likely.creditBalanceEndKwh)}
          supportingText={creditNote}
          tone={shortfall > 0 || worstShortfall > 0 ? 'warning' : 'success'}
        />
        <SummaryTile
          label="Conta estimada"
          value={bill === null ? '—' : `≈ ${formatCurrency(bill)}`}
          supportingText={bill === null ? 'sem valor em reais' : `estimativa: ${billRange ?? 'cenário provável'}`}
          tone="neutral"
        />
      </div>
      <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">
        Créditos hoje: {kwh(forecast.creditBalanceStartKwh)}. Consumo da rede previsto: {kwh(likely.gridConsumptionKwh)}, dos quais {kwh(likely.compensatedKwh)} pagos
        com créditos.{' '}
        {bill === null
          ? (BILL_UNAVAILABLE[forecast.billEstimateUnavailableReason ?? ''] ?? 'Valor em reais indisponível.')
          : 'O valor em reais usa a tarifa da última fatura, sem bandeira tarifária.'}
      </p>
      {forecast.warnings.map((warning) => (
        <p key={warning} className="text-[13px] leading-5 text-[var(--color-warning-text)]">
          {WARNINGS[warning] ?? 'Há um aviso sobre esta previsão.'}
        </p>
      ))}
      {days.length > 0 && (
        <details className="group">
          <summary className="flex min-h-[44px] cursor-pointer items-center text-[13px] font-semibold text-[var(--color-brand-primary)]">
            Como os {forecast.cycleDays ?? ''} dias do ciclo foram estimados
          </summary>
          <ul className="space-y-1 text-[13px] leading-5 text-[var(--color-text-secondary)]">
            {days.map(([key, label]) => (
              <li key={key}>
                {forecast.daysBySource[key]} {forecast.daysBySource[key] === 1 ? 'dia' : 'dias'} {label}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

export function NextBillForecastSection({
  plantId,
  refreshKey = 0,
  className = 'md:col-span-6 lg:col-span-12',
}: {
  plantId: string
  refreshKey?: number
  className?: string
}) {
  const resource = usePlantResource({
    plantId,
    fetcher: fetchNextBillForecast,
    parse: parseNextBillForecast,
    errorMessage: 'Erro ao buscar a previsão da próxima fatura.',
  })
  // Nova leitura quando a página pede (fatura confirmada, "Atualizar").
  const { refetch } = resource
  useEffect(() => {
    if (refreshKey > 0) refetch()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey])
  const forecast = resource.data
  const attribution = forecast?.weatherAttribution
  return (
    <section className={className} aria-labelledby="next-bill-heading">
      <SectionTitle as="h2" id="next-bill-heading">
        Próxima fatura
      </SectionTitle>
      <p className="-mt-1 mb-3 text-[13px] text-[var(--color-text-secondary)]">
        Estimativa
        {forecast?.available && forecast.cycleStart && forecast.expectedReadingDate
          ? ` · ciclo de ${formatShortDate(forecast.cycleStart)} até a leitura prevista em ${formatFullDate(forecast.expectedReadingDate)}`
          : ''}
      </p>
      {resource.error ? (
        <RetryableError message={resource.error} onRetry={resource.refetch} />
      ) : forecast === null ? (
        <div className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]" aria-hidden="true" />
      ) : (
        <ForecastContent forecast={forecast} />
      )}
      {attribution && (
        <p className="mt-3 text-xs text-[var(--color-text-secondary)]">
          Previsão do tempo:{' '}
          <a href={attribution.url} target="_blank" rel="noreferrer" className="underline">
            {attribution.name}
          </a>{' '}
          ({attribution.license})
        </p>
      )}
    </section>
  )
}
