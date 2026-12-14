import type { KpiTileProps } from '../KpiTile'
import { KpiStrip } from '../KpiStrip'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import { savingsUnavailableMessage } from '../../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'
import {
  financialReturnUnavailableMessage,
  isPaybackAlreadyReached,
  isPreliminaryEstimate,
} from '../../lib/dashboard/financial-return-contracts'
import type { GenerationSummary } from '../../lib/dashboard/home'
import { expectedTile, generationTile, type KpiSource } from '../kpi/generationTiles'
import { formatCurrency, formatNumber, toNumber } from '../../lib/format'

export type { KpiSource }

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
  return <KpiStrip id="home-kpis-heading" heading="Resumo da usina" tiles={tiles} />
}
