import type { KpiTileProps } from '../KpiTile'
import type { GenerationSummary } from '../../lib/dashboard/home'
import { performanceSeverity } from '../../lib/dashboard/visuals'
import { formatNumber } from '../../lib/format'

// Indicadores de geração usados no Início (30 dias) e em Energia (período
// escolhido). Um só lugar para os textos e para o selo de cada um.

// Estado de cada recurso como a faixa precisa ver: carregando, falhou (com a
// frase do porquê) ou pronto com o dado.
export type KpiSource<T> = { state: 'loading' } | { state: 'unavailable'; text: string } | { state: 'ready'; data: T }

const PERFORMANCE_CHIP = {
  success: { text: 'Dentro do esperado', tone: 'success' },
  warning: { text: 'Abaixo do esperado', tone: 'warning' },
  danger: { text: 'Bem abaixo do esperado', tone: 'danger' },
} as const

export function pluralDays(count: number): string {
  return count === 1 ? '1 dia' : `${count} dias`
}

export function generationTile(source: KpiSource<GenerationSummary>, days = 30): KpiTileProps {
  const label = `Geração em ${days} dias`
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

export function expectedTile(source: KpiSource<GenerationSummary>): KpiTileProps {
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

