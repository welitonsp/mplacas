import { Link } from 'react-router'
import type { GenerationDay, GenerationSummary } from '../../lib/dashboard/home'
import { levelLabel, levelSeverity } from '../../lib/dashboard/visuals'
import { formatNumber, formatShortDate } from '../../lib/format'
import { DASHBOARD_PRODUCTION_PATH } from '../../routes'
import { niceAxisMax } from '../charts/ColumnSeries'

// Gráfico principal do Início (padrão de painel 2026-12, regra 4): a geração
// de cada um dos últimos 30 dias, com o esperado do dia como um traço por
// cima da barra. SVG/CSS puro, sem biblioteca (skill `chart-standards`).
//
// Honestidade visual:
// - eixo Y com 0, metade e topo, sempre com a unidade;
// - dia sem leitura é um marcador tracejado fixo, nunca uma barra de 0;
// - a cor só muda quando o PRÓPRIO backend marcou o dia abaixo do esperado
//   (`level`), e a diferença também aparece pela distância entre a barra e o
//   traço do esperado, no resumo em texto e na tabela para leitor de tela.

const PLOT_HEIGHT_PX = 176
const NO_DATA_MARKER_PX = 12

// Cor da barra pelo nível do dia: normal ou sem previsão = cor de produção.
const BAR_CLASS = {
  success: 'bg-[var(--color-energy-solar)]',
  neutral: 'bg-[var(--color-energy-solar)]',
  warning: 'bg-[var(--color-warning)]',
  danger: 'bg-[var(--color-danger)]',
} as const

function dayTitle(day: GenerationDay): string {
  if (day.kwh == null) return `${formatShortDate(day.date)}: sem leitura`
  const expected = day.expectedKwh != null ? ` · esperado ${formatNumber(day.expectedKwh, 1)} kWh` : ''
  return `${formatShortDate(day.date)}: ${formatNumber(day.kwh, 1)} kWh${expected}`
}

export function HomeGenerationCard({
  window,
  summary,
}: {
  window: readonly GenerationDay[]
  summary: GenerationSummary
}) {
  const first = window[0]?.date
  const last = window[window.length - 1]?.date
  const peak = Math.max(0, ...window.map((day) => Math.max(day.kwh ?? 0, day.expectedKwh ?? 0)))
  const axisMax = peak > 0 ? niceAxisMax(peak) : 1
  const hasExpected = window.some((day) => day.expectedKwh != null)
  const hasMissing = window.some((day) => day.kwh == null)
  const hasBelow = summary.belowExpectedDays > 0
  const pct = (value: number) => `${Math.min(100, (value / axisMax) * 100)}%`

  const ariaSummary =
    first && last
      ? `Geração diária de ${formatShortDate(first)} a ${formatShortDate(last)}: ${formatNumber(summary.totalKwh, 0)} kWh em ${
          summary.measuredDays
        } dias com leitura` +
        (summary.days - summary.measuredDays > 0 ? `, ${summary.days - summary.measuredDays} dias sem leitura` : '') +
        (hasBelow ? `, ${summary.belowExpectedDays} abaixo do esperado` : '') +
        '. A tabela a seguir tem o valor de cada dia.'
      : 'Geração diária'

  return (
    <section
      aria-labelledby="home-generation-heading"
      className="flex h-full flex-col gap-4 rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-[var(--shadow-card)] sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 id="home-generation-heading" className="font-display text-lg font-semibold text-[var(--color-text-primary)]">
            Geração dos últimos 30 dias
          </h2>
          <p className="mt-0.5 text-[13px] leading-5 text-[var(--color-text-secondary)]">
            {first && last ? `De ${formatShortDate(first)} a ${formatShortDate(last)}. ` : ''}
            {hasExpected ? 'Cada barra é um dia; o traço é o que a usina deveria gerar.' : 'Cada barra é um dia.'}
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-[var(--color-gray-100)] px-2 py-0.5 text-xs font-semibold text-[var(--color-chart-reference)]">
          Medido
        </span>
      </div>

      {summary.measuredDays === 0 ? (
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">Ainda sem produção diária registrada nestes dias.</p>
      ) : (
        <>
          <div role="img" aria-label={ariaSummary} className="flex gap-2">
            {/* Eixo Y: topo, metade e zero, com a unidade uma vez. */}
            <div
              aria-hidden="true"
              className="flex w-9 shrink-0 flex-col justify-between text-right text-xs tabular-nums text-[var(--color-text-secondary)]"
              style={{ height: PLOT_HEIGHT_PX }}
            >
              <span className="-translate-y-1/2">{formatNumber(axisMax, 0)}</span>
              <span>{formatNumber(axisMax / 2, 0)}</span>
              <span className="translate-y-1/2">0</span>
            </div>
            <div className="min-w-0 flex-1" aria-hidden="true">
              <div className="relative" style={{ height: PLOT_HEIGHT_PX }}>
                <span className="absolute inset-x-0 top-0 border-t border-[var(--color-chart-grid)]" />
                <span className="absolute inset-x-0 top-1/2 border-t border-[var(--color-chart-grid)]" />
                <span className="absolute inset-x-0 bottom-0 border-t border-[var(--color-border)]" />
                <div className="absolute inset-0 flex items-end gap-[2px] sm:gap-1">
                  {window.map((day) => (
                    <div key={day.date} title={dayTitle(day)} className="relative flex h-full min-w-0 flex-1 items-end justify-center">
                      {day.kwh == null ? (
                        <span
                          data-testid="home-generation-gap"
                          className="w-full max-w-4 rounded-sm border border-dashed border-[var(--color-gray-400)]"
                          style={{ height: NO_DATA_MARKER_PX }}
                        />
                      ) : (
                        <span
                          data-testid="home-generation-bar"
                          data-level={day.level ?? 'NONE'}
                          className={`w-full max-w-4 rounded-t-sm ${BAR_CLASS[levelSeverity(day.level)]}`}
                          style={{ height: `max(2px, ${pct(day.kwh)})` }}
                        />
                      )}
                      {day.expectedKwh != null && (
                        <span
                          className="absolute left-1/2 w-[calc(100%+2px)] max-w-5 -translate-x-1/2 border-t-2 border-dashed border-[var(--color-text-primary)]"
                          style={{ bottom: pct(day.expectedKwh) }}
                        />
                      )}
                    </div>
                  ))}
                </div>
              </div>
              {/* Datas a cada 7 dias, contando a partir do último dia. */}
              <div className="mt-1.5 flex h-4 gap-[2px] sm:gap-1">
                {window.map((day, index) => (
                  <div key={day.date} className="relative min-w-0 flex-1">
                    {(window.length - 1 - index) % 7 === 0 && (
                      <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-xs tabular-nums text-[var(--color-text-secondary)]">
                        {formatShortDate(day.date)}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>

          <table className="sr-only">
            <caption>Geração por dia, em kWh</caption>
            <thead>
              <tr>
                <th scope="col">Dia</th>
                <th scope="col">Gerou</th>
                <th scope="col">Esperado</th>
                <th scope="col">Situação</th>
              </tr>
            </thead>
            <tbody>
              {window.map((day) => (
                <tr key={day.date}>
                  <th scope="row">{formatShortDate(day.date)}</th>
                  <td>{day.kwh == null ? 'Sem leitura' : `${formatNumber(day.kwh, 1)} kWh`}</td>
                  <td>{day.expectedKwh == null ? 'Sem previsão' : `${formatNumber(day.expectedKwh, 1)} kWh`}</td>
                  <td>{day.kwh == null ? '' : levelLabel(day.level)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <ul aria-hidden="true" className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-[var(--color-text-secondary)]">
            <li className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[var(--color-energy-solar)]" />
              Gerou
            </li>
            {hasBelow && (
              <li className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-[var(--color-warning)]" />
                Abaixo do esperado
              </li>
            )}
            {hasExpected && (
              <li className="flex items-center gap-1.5">
                <span className="w-3.5 border-t-2 border-dashed border-[var(--color-text-primary)]" />
                Esperado
              </li>
            )}
            {hasMissing && (
              <li className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm border border-dashed border-[var(--color-gray-400)]" />
                Sem leitura do inversor
              </li>
            )}
          </ul>
        </>
      )}

      <Link
        to={DASHBOARD_PRODUCTION_PATH}
        className="mt-auto inline-flex min-h-[44px] items-center gap-1 self-start rounded text-sm font-semibold text-[var(--color-brand-primary)] hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
      >
        Ver minha energia <span aria-hidden="true">→</span>
      </Link>
    </section>
  )
}
