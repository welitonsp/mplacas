import type { KpiTileProps } from '../KpiTile'
import { KpiStrip } from '../KpiStrip'
import { expectedTile, generationTile, type KpiSource } from '../kpi/generationTiles'
import type { CycleQuality, ExecutiveIndicators } from '../../lib/dashboard/contracts'
import type { GenerationSummary } from '../../lib/dashboard/home'
import { hasIncompleteDailyProduction } from '../EnergyProductionSection'
import { formatNumber, toNumber } from '../../lib/format'

export type EnergyCycle = { indicators: ExecutiveIndicators; quality: CycleQuality; cycleLabel: string }

// Autossuficiência vem pronta do motor (consumo da casa é estimado: a
// distribuidora só mede o que entra e sai da rede), por isso o selo Estimado.
function selfSufficiencyTile(source: KpiSource<EnergyCycle>): KpiTileProps {
  if (source.state !== 'ready') {
    return source.state === 'loading'
      ? { label: 'Consumo coberto pelo sol', state: 'loading' }
      : { label: 'Consumo coberto pelo sol', state: 'unavailable', unavailableText: source.text }
  }
  const { indicators, cycleLabel } = source.data
  const label = `Consumo coberto pelo sol em ${cycleLabel}`
  const rate = toNumber(indicators.self_sufficiency_rate_percent)
  if (rate == null) {
    return { label, state: 'unavailable', unavailableText: 'Ainda não calculado' }
  }
  const consumption = toNumber(indicators.estimated_total_consumption_kwh)
  return {
    label,
    state: 'ready',
    value: `${formatNumber(rate, 0)}%`,
    chip: { text: 'Estimado', tone: 'neutral' },
    foot: consumption != null ? `De ${formatNumber(consumption, 0)} kWh consumidos pela casa` : undefined,
  }
}

// Enviada à rede: medida pela distribuidora na fatura (vira crédito).
function injectedTile(source: KpiSource<EnergyCycle>): KpiTileProps {
  if (source.state !== 'ready') {
    return source.state === 'loading'
      ? { label: 'Enviada à rede', state: 'loading' }
      : { label: 'Enviada à rede', state: 'unavailable', unavailableText: source.text }
  }
  const { indicators, quality, cycleLabel } = source.data
  const label = `Enviada à rede em ${cycleLabel}`
  const injected = toNumber(indicators.injected_kwh)
  if (injected == null) {
    return { label, state: 'unavailable', unavailableText: 'Ainda não informada na fatura' }
  }
  const production = toNumber(indicators.cycle_production_kwh)
  const partial = hasIncompleteDailyProduction(quality)
  return {
    label,
    state: 'ready',
    value: formatNumber(injected, 0),
    unit: 'kWh',
    chip: { text: 'Medido na fatura', tone: 'neutral' },
    foot:
      production != null
        ? `Das ${formatNumber(production, 0)} kWh geradas no ciclo${partial ? ' (dias faltando)' : ''}`
        : undefined,
  }
}

// Faixa de indicadores de Energia (padrão de painel 2026-12, regra 3): dois
// números do período escolhido no gráfico (medidos dia a dia) e dois do ciclo
// da última fatura (casa × rede).
export function EnergyKpiStrip({
  generation,
  periodDays,
  cycle,
}: {
  generation: KpiSource<GenerationSummary>
  periodDays: number
  cycle: KpiSource<EnergyCycle>
}) {
  const tiles: KpiTileProps[] = [
    generationTile(generation, periodDays),
    expectedTile(generation),
    selfSufficiencyTile(cycle),
    injectedTile(cycle),
  ]
  return <KpiStrip id="energy-kpis-heading" heading="Resumo da energia" tiles={tiles} />
}
