import type { AnomalyDailyPoint } from '../lib/dashboard/contracts'
import { formatNumber, formatShortDate, toNumber } from '../lib/format'
import type { MaintenanceEvent } from '../lib/dashboard/maintenance-contracts'
import { maintenanceEffectSentence, maintenanceHeading } from '../lib/dashboard/maintenance-contracts'
import { SEVERITY_DOT, SEVERITY_TEXT, levelLabel, levelSeverity } from '../lib/dashboard/visuals'

// Texto acessível do dia ativo: quando `expected_production_kwh` é `null`
// (sem expectativa disponível pra esse dia), a frase NÃO pode dizer "0 kWh
// esperados" nem citar um nível — isso fabricaria um valor e uma severidade
// que o backend explicitamente não calculou (ver `AnomalyDailyPoint.level`).
// Quando o valor existe, é o esperado para o sol daquele dia.
export function buildDayValueText(day: AnomalyDailyPoint): string {
  const actualText = `${formatNumber(toNumber(day.actual_production_kwh) ?? 0)} kWh produzidos`
  const expected = toNumber(day.expected_production_kwh)
  if (expected == null || day.level === null) return `${formatShortDate(day.date)}: ${actualText}.`
  return `${formatShortDate(day.date)}: ${actualText}. Esperado para o sol do dia: ${formatNumber(
    expected
  )} kWh. Nível: ${levelLabel(day.level)}.`
}

export function ProductionHistoryDayDetail({
  activeDay,
  activeSeverity,
  activeAverageDeltaPercent,
  activeAverageDeltaTone,
  activeIrradiation,
  activeYieldValue,
  activeYieldDeviationPercent,
  activeTemperature,
  activeMaintenance = [],
  normalVariationPercent = null,
}: {
  activeDay: AnomalyDailyPoint
  activeSeverity: ReturnType<typeof levelSeverity>
  activeAverageDeltaPercent: number | null
  activeAverageDeltaTone: string
  activeIrradiation: number | null
  activeYieldValue: number | null
  activeYieldDeviationPercent: number | null
  activeTemperature: number | null
  // Manutenções registradas no dia ativo (ADR-107), com o resultado.
  activeMaintenance?: MaintenanceEvent[]
  normalVariationPercent?: string | null
}) {
  return (
    <div
      className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl bg-[var(--color-surface-sunken)] px-4 py-3 text-[13px] text-[var(--color-text-secondary)]"
      aria-live="polite"
    >
      <span className="inline-flex rounded-full bg-[var(--color-brand-primary-light)] px-2.5 py-1 font-semibold text-[var(--color-brand-primary)]">
        {formatShortDate(activeDay.date)}
      </span>
      <span>
        Real:{' '}
        <strong className="text-gray-900 tabular-nums">
          {formatNumber(activeDay.actual_production_kwh)} kWh
        </strong>
      </span>
      {/* O esperado é do próprio dia (sol do dia × rendimento dos 30 dias
          anteriores), então aparece aqui. Sem nível calculado pelo backend
          não há esperado a mostrar. A média da janela exibida é um escalar do
          recorte inteiro e fica só no rótulo da linha ("Média N"). */}
      {activeDay.expected_production_kwh != null && activeDay.level !== null && (
        <span>
          Esperado:{' '}
          <strong className="text-gray-900 tabular-nums">
            {formatNumber(activeDay.expected_production_kwh)} kWh
          </strong>
        </span>
      )}
      {activeDay.deviation_percent != null && (
        <span className={`tabular-nums ${SEVERITY_TEXT[activeSeverity]}`}>
          Desvio: {formatNumber(activeDay.deviation_percent, 1)}%
        </span>
      )}
      {activeAverageDeltaPercent != null && (
        <span className={`tabular-nums ${activeAverageDeltaTone}`}>
          Vs. média: {activeAverageDeltaPercent > 0 ? '+' : ''}
          {formatNumber(activeAverageDeltaPercent, 0)}%
        </span>
      )}
      <span className={`inline-flex items-center gap-1 font-medium ${SEVERITY_TEXT[activeSeverity]}`}>
        <span className={`h-1.5 w-1.5 rounded-full ${SEVERITY_DOT[activeSeverity]}`} />
        {levelLabel(activeDay.level)}
      </span>
      {activeIrradiation != null && (
        <span>
          Irradiância:{' '}
          <strong className="text-[var(--color-data-secondary)] tabular-nums">
            {formatNumber(activeIrradiation, 2)} kWh/m²
          </strong>
        </span>
      )}
      {activeYieldValue != null && (
        <span>
          Rendimento:{' '}
          <strong className="text-[var(--color-data-secondary)] tabular-nums">
            {formatNumber(activeYieldValue, 2)} kWh por kWh/m²
          </strong>{' '}
          {activeYieldDeviationPercent != null && (
            <span className="text-gray-500 tabular-nums">
              ({activeYieldDeviationPercent > 0 ? '+' : ''}
              {formatNumber(activeYieldDeviationPercent, 0)}% vs. mediana dos 30 dias
              anteriores)
            </span>
          )}
        </span>
      )}
      {activeTemperature != null && (
        <span>
          Temperatura média:{' '}
          <strong className="text-gray-900 tabular-nums">
            {formatNumber(activeTemperature, 1)} °C
          </strong>
        </span>
      )}
      {normalVariationPercent != null &&
        activeMaintenance.map((event) => (
        <p
          key={event.id}
          data-testid="production-history-maintenance-detail"
          className="basis-full border-t border-[var(--color-border)] pt-2 text-[var(--color-text-primary)]"
        >
          <strong className="font-semibold">{maintenanceHeading(event)}:</strong>{' '}
          {maintenanceEffectSentence(event.effect, normalVariationPercent)}
        </p>
      ))}
    </div>
  )
}
