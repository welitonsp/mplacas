import { KpiTile, type KpiTileProps } from '../KpiTile'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import { savingsUnavailableMessage } from '../../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'
import {
  financialReturnUnavailableMessage,
  isPaybackAlreadyReached,
  isPreliminaryEstimate,
} from '../../lib/dashboard/financial-return-contracts'
import type { GenerationSummary } from '../../lib/dashboard/home'
import { performanceSeverity } from '../../lib/dashboard/visuals'
import { formatCurrency, formatNumber, toNumber } from '../../lib/format'

// Estado de cada recurso como a faixa precisa ver: carregando, falhou (com a
// frase do porquê) ou pronto com o dado.
export type KpiSource<T> = { state: 'loading' } | { state: 'unavailable'; text: string } | { state: 'ready'; data: T }

const PERFORMANCE_CHIP = {
  success: { text: 'Dentro do esperado', tone: 'success' },
  warning: { text: 'Abaixo do esperado', tone: 'warning' },
  danger: { text: 'Bem abaixo do esperado', tone: 'danger' },
} as const

function pluralDays(count: number): string {
  return count === 1 ? '1 dia' : `${count} dias`
}

function savingsTile(
  source: KpiSource<{ indicators: ExecutiveIndicators; cycleLabel: string; partial: boolean }>,
): KpiTileProps {
  if (source.state !== 'ready') {
    return source.state === 'loading'
      ? { label: 'Economia do ciclo', state: 'loading' }
      : { label: 'Economia do ciclo', state: 'unavailable', unavailableText: source.text }
  }
  const { indicators, cycleLabel, partial } = source.data
  const label = `Economia em ${cycleLabel}`
  const savings = toNumber(indicators.estimated_savings_brl)
  if (savings == null) {
    return {
      label,
      state: 'unavailable',
      unavailableText: 'Ainda não calculada',
      foot: indicators.savings_unavailable_reason
        ? savingsUnavailableMessage(indicators.savings_unavailable_reason)
        : 'Economia ainda não disponível para este ciclo.',
    }
  }
  const withoutSolar = toNumber(indicators.bill_without_solar_brl ?? null)
  return {
    label,
    state: 'ready',
    value: formatCurrency(savings),
    valueTone: 'success',
    // A economia combina a fatura com a produção do inversor: é estimada, e
    // um ciclo com dia sem leitura pode estar abaixo do real.
    chip: { text: partial ? 'Estimado · parcial' : 'Estimado', tone: 'neutral' },
    foot: withoutSolar != null ? `Sem a usina seriam ${formatCurrency(withoutSolar)}` : undefined,
  }
}

function generationTile(source: KpiSource<GenerationSummary>): KpiTileProps {
  const label = 'Geração em 30 dias'
  if (source.state === 'loading') return { label, state: 'loading' }
  if (source.state === 'unavailable') return { label, state: 'unavailable', unavailableText: source.text }
  const summary = source.data
  if (summary.measuredDays === 0 || summary.averageKwh == null) {
    return { label, state: 'unavailable', unavailableText: 'Sem leitura nestes dias' }
  }
  const missing = summary.days - summary.measuredDays
  return {
    label,
    state: 'ready',
    value: formatNumber(summary.totalKwh, 0),
    unit: 'kWh',
    chip: { text: 'Medido', tone: 'neutral' },
    foot:
      missing > 0
        ? `Média de ${formatNumber(summary.averageKwh, 1)} kWh por dia · ${pluralDays(missing)} sem leitura`
        : `Média de ${formatNumber(summary.averageKwh, 1)} kWh por dia`,
  }
}

function expectedTile(source: KpiSource<GenerationSummary>): KpiTileProps {
  const label = 'Comparado ao esperado'
  if (source.state === 'loading') return { label, state: 'loading' }
  if (source.state === 'unavailable') return { label, state: 'unavailable', unavailableText: source.text }
  const summary = source.data
  if (summary.percentOfExpected == null) {
    return {
      label,
      state: 'unavailable',
      unavailableText: 'Ainda sem previsão',
      foot: 'A usina ainda não tem uma previsão diária para comparar.',
    }
  }
  // Mesmos limiares do backend (`performanceSeverity`): nenhum limiar novo.
  const chip = PERFORMANCE_CHIP[performanceSeverity(summary.percentOfExpected) as keyof typeof PERFORMANCE_CHIP]
  return {
    label,
    state: 'ready',
    value: `${formatNumber(summary.percentOfExpected, 0)}%`,
    chip,
    foot:
      summary.belowExpectedDays > 0
        ? `Nos ${pluralDays(summary.comparedDays)} com previsão · ${pluralDays(summary.belowExpectedDays)} abaixo`
        : `Nos ${pluralDays(summary.comparedDays)} com previsão`,
  }
}

function returnTile(source: KpiSource<FinancialReturnResponse>): KpiTileProps {
  const label = 'Investimento recuperado'
  if (source.state === 'loading') return { label, state: 'loading' }
  if (source.state === 'unavailable') return { label, state: 'unavailable', unavailableText: source.text }
  const result = source.data
  if (result.unavailable_reason) {
    return {
      label,
      state: 'unavailable',
      unavailableText: 'Ainda não calculado',
      foot: financialReturnUnavailableMessage(result.unavailable_reason),
    }
  }
  const roi = toNumber(result.roi_percent)
  if (roi == null) return { label, state: 'unavailable', unavailableText: 'Ainda não calculado' }
  const netGain = toNumber(result.net_gain_percent)
  const chip = isPreliminaryEstimate(result)
    ? ({ text: 'Preliminar', tone: 'warning' } as const)
    : isPaybackAlreadyReached(result) && netGain != null && netGain > 0
      ? ({ text: `Lucro de ${formatNumber(netGain, 0)}%`, tone: 'success' } as const)
      : undefined
  return {
    label,
    state: 'ready',
    value: `${formatNumber(roi, 0)}%`,
    valueTone: 'brand',
    chip,
    foot: (
      <>
        {`${formatCurrency(result.accumulated_savings_brl)} de ${formatCurrency(result.investment_amount_brl)} investidos`}
        {isPreliminaryEstimate(result) && (
          <span className="block text-[var(--color-warning-text)]">Estimativa preliminar: veja os avisos em Dinheiro.</span>
        )}
      </>
    ),
  }
}

// Faixa de indicadores do Início: 2×2 no celular, 4 lado a lado no computador.
export function HomeKpiStrip({
  savings,
  generation,
  financialReturn,
}: {
  savings: KpiSource<{ indicators: ExecutiveIndicators; cycleLabel: string; partial: boolean }>
  generation: KpiSource<GenerationSummary>
  financialReturn: KpiSource<FinancialReturnResponse>
}) {
  const tiles = [savingsTile(savings), generationTile(generation), expectedTile(generation), returnTile(financialReturn)]
  return (
    <section aria-labelledby="home-kpis-heading">
      <h2 id="home-kpis-heading" className="sr-only">
        Resumo da usina
      </h2>
      <ul className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        {tiles.map((tile) => (
          <li key={tile.label} className="min-w-0">
            <KpiTile {...tile} />
          </li>
        ))}
      </ul>
    </section>
  )
}
